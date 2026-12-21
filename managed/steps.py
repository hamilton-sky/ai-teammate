"""The managed connector's steps. Each workflow job calls one of these through `python -m managed`.

Workspace layout (WORK, outside any checkout of this controller):
    target/    the target checkout, on ai/<feature>
    private/   raw evidence, task, manifest and history bundle (encrypted when sealed)
"""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import ci, checkpoint, contract, engine, lineage, policy
from .contract import ContractError, require

SECRET_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "APP_PRIVATE_KEY", "CHECKPOINT_KEY", "TEAMMATE_APP_PRIVATE_KEY",
              "ACTIONS_RUNTIME_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_URL")
REPORTS = ("outcome.json", "retro.json", "retro.md")
SESSION_MARGIN = 10  # minutes kept free beyond one session's drive minutes, for reports and the seal
LABEL = re.compile(r"[A-Za-z0-9_.-]{1,64}")
DECIDED = "<!-- ai-teammate: decided without you -->"


class Job:
    """Trusted inputs of one dispatch, read once from the environment."""

    def __init__(self, env=None, work=None, launcher="claude"):
        env = dict(os.environ if env is None else env)
        self.env = env
        self.operation = env["OPERATION"]
        self.owner = env["GITHUB_REPOSITORY_OWNER"]
        self.name = env["TARGET_NAME"]
        self.repository = f"{self.owner}/{self.name}"
        self.feature = env["FEATURE"]
        require(policy.FEATURE.fullmatch(self.feature), "feature must be lowercase letters, digits and dashes")
        self.branch = "ai/" + self.feature
        self.prior = env.get("PRIOR_RUN", "")
        self.approval = env.get("APPROVAL", "")
        self.reviewed = env.get("REVIEWED", "")
        self.run_id = env["GITHUB_RUN_ID"]
        self.controller = env["GITHUB_SHA"]
        self.work = Path(work or env["MANAGED_WORK"]).resolve()
        self.target = self.work / "target"
        self.private = self.work / "private"
        self.results = self.private / str(self.run_id)
        self.launcher = launcher
        policy.require_no_legacy_settings(env)
        self.policy = policy.load(self.owner, self.name, Path(env.get("MANAGED_TARGETS", policy.TARGETS)))
        profile = engine.load_profile(env.get("MANAGED_ENGINE_PROFILE", engine.PROFILE))
        self.engine_id = {"version": profile["version"], "sha256": profile["sha256"]}
        self.profile = profile

    def engine(self):
        return engine.Engine(self.profile["executable"], self.profile["version"], env=self.clean_env())

    def clean_env(self):
        """The producer's environment: no GitHub credentials, plus the reviewed engine policy."""
        env = {k: v for k, v in self.env.items() if k not in SECRET_ENV and not k.startswith(policy.ENGINE_PREFIXES)}
        env.update(self.policy["engine"])
        # TODO(Q1): 0.75.11 took FLOW_PRIVATE_DIAGNOSTICS=<private folder> to keep raw agent output outside the
        # target tree. 0.76.0 turns it into a `run --ci` argument whose name is not known yet: add it to
        # engine.run_args and REQUIRED_OPTIONS once confirmed. Until then this branch must not be merged.
        return env

    def saved(self):
        return json.loads((self.private / "manifest.json").read_text())


def output(env, **values):
    path = env.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as handle:
            for key, value in values.items():
                require("\n" not in str(value), "multi-line output")
                handle.write(f"{key}={value}\n")


# ------------------------------------------------------------------ validate (no secrets, no checkout)

def validate(job, runs=None):
    """Inputs, operator, policy and newest-run lineage. Runs before any credential is used."""
    lineage.require_inputs(job.operation, job.prior, job.approval, job.reviewed)
    env = job.env
    require(env.get("GITHUB_REF") == "refs/heads/main", "managed runs start from this repo's main only")
    require(env.get("GITHUB_ACTOR") == job.owner == env.get("GITHUB_TRIGGERING_ACTOR"), "only the owner may operate")
    require(env.get("GITHUB_RUN_ATTEMPT") == "1", "never rerun a managed job; dispatch a new one")
    if job.operation == "plan":
        task = env.get("TASK", "")
        require(task.strip() and len(task) <= 20000 and "\0" not in task, "a task is required for plan")
    else:
        require(not env.get("TASK"), "only plan takes a task; later steps reuse the saved one")
        require(runs is not None, "prior run lineage is required")
        lineage.require_latest(runs, prior_run=job.prior, current_run=job.run_id, repository=job.repository,
                               feature=job.feature, controller=job.controller, owner=job.owner)
    output(env, repository=job.repository, name=job.name, base=job.policy["base"],
           node=job.policy["node"], has_setup=str(bool(job.policy["setup"])).lower())


# ------------------------------------------------------------------ restore

def restore(job, identity, archive):
    """Open the prior checkpoint, check its lineage and rebuild the exact commit and state."""
    unpacked = job.work / "restored"
    saved = checkpoint.open_archive(archive=archive, identity=identity, into=unpacked)
    lineage.require_continuation(saved, operation=job.operation, prior_run=job.prior, controller=job.controller,
                                 repository=job.repository, feature=job.feature, engine=job.engine_id,
                                 approval=job.approval, quick_publication=job.policy["quick_publication"])
    checkpoint.restore_history(unpacked=unpacked, target=job.target, saved=saved, branch=job.branch)
    require(not job.private.exists(), "unexpected private folder")
    (unpacked / "private").rename(job.private)
    task = (job.private / "task.txt").read_text()
    require(lineage.task_digest(task) == saved["task_sha256"], "saved task differs from its digest")
    return saved


# ------------------------------------------------------------------ produce (plan, approve, resume)

def produce(job, clock=time.time):
    """Run the engine until it needs someone. Returns the controller decision; never retries a stop.

    After a time or ticket handoff (approve and resume only) the same job resumes the same delivery, one more
    attempt per session, while the policy's max_sessions and the job's time allow. Otherwise the job ends with
    the handoff and a dispatched resume continues from its checkpoint, as before.
    """
    operation = job.operation
    decision = session(job, operation)
    job.sessions, job.loop_end = 1, ""
    while decision == contract.HANDOFF and operation != "plan":
        job.loop_end = more_time(job, clock)
        if job.loop_end:
            break
        # Keep this session's evidence; the newest session always lives in private/<run>.
        job.results.rename(job.private / f"{job.run_id}-session-{job.sessions}")
        decision = session(job, "resume")
        job.sessions += 1
    return decision


def more_time(job, clock):
    """Empty when another session fits, else why the job ends with the handoff."""
    if job.sessions >= job.policy["max_sessions"]:
        return f"max_sessions ({job.policy['max_sessions']}) reached"
    deadline = job.env.get("MANAGED_DEADLINE", "")
    if deadline:
        require(re.fullmatch(r"[0-9]{1,12}", deadline), "MANAGED_DEADLINE is epoch seconds")
        need = (int(job.policy["engine"].get("SKYWRIGHTS_DRIVE_MINUTES", "60")) + SESSION_MARGIN) * 60
        if int(deadline) - clock() < need:
            return "not enough job time left for another session"
    return ""


def session(job, operation):
    """One engine session (plan, approve or resume) with its evidence, reports, review and manifest."""
    eng = job.engine()
    eng.preflight()
    require(checkpoint.clean(job.target), "dirty checkout")
    head = checkpoint.git(job.target, "rev-parse", "HEAD")
    previous = None
    if operation == "plan":
        require(not job.private.exists(), "plan starts without private state")
        job.private.mkdir(mode=0o700)
        task = job.env["TASK"]
        (job.private / "task.txt").write_text(task)
        baseline = head
        require(checkpoint.git(job.target, "rev-parse", "--abbrev-ref", "HEAD") == job.branch, "not on the work branch")
    else:
        previous = job.saved()
        task = (job.private / "task.txt").read_text()
        baseline = previous["baseline"]
        require(previous["head"] == head, "restored head differs from the checkpoint")
    job.results.mkdir(parents=True)
    env = job.clean_env()
    if operation == "resume":
        rc = eng.capture(job.results, "doctor.txt", ["doctor", job.feature, "--portable"], job.target, env)
        require(rc == 0, "portable checkpoint validation failed")
        args = engine.run_args(job.feature, resume=True, launcher=job.launcher)
    else:
        approve = job.approval if operation == "approve" else None
        args = engine.run_args(job.feature, task=task, approve=approve, launcher=job.launcher)
    decision, result = contract.STOP, None
    try:
        rc = eng.capture(job.results, "result.json", args, job.target, env)
        head = checkpoint.git(job.target, "rev-parse", "HEAD")
        result = contract.check(contract.parse((job.results / "result.json").read_bytes()),
                                process_exit=rc, feature=job.feature, head=head)
        decision = contract.classify(result)
        if previous:
            require_same_delivery(result, previous, baseline)
            if decision not in (contract.COMPLETE, contract.HANDOFF):
                decision = contract.STOP  # a re-requested approval or question needs a fresh plan
        elif decision not in (contract.APPROVAL, contract.CLARIFY, contract.QUICK):
            decision = contract.STOP
        if operation == "plan" and decision == contract.APPROVAL:
            require(result.get("reviewed_revision") == baseline, "plan was reviewed at another revision")
        if decision == contract.QUICK:
            quick_files(job, result, baseline)
    except ContractError as error:
        (job.results / "controller-error.txt").write_text(str(error))
        decision = contract.STOP
    finally:
        reports(job, eng, env, result)
        write_review(job, result, decision, task, baseline)
        head = checkpoint.git(job.target, "rev-parse", "HEAD")
        (job.private / "manifest.json").write_text(json.dumps(lineage.manifest(
            run=job.run_id, prior=job.prior, controller=job.controller, repository=job.repository,
            feature=job.feature, base=job.policy["base"], baseline=baseline, head=head,
            operation=operation, task=task, engine=job.engine_id, decision=decision, result=result,
            clean=checkpoint.clean(job.target)), sort_keys=True))
    return decision


def require_same_delivery(result, previous, baseline):
    """Approval and resume continue the same delivery with the next attempt."""
    saved = previous["result"]
    require(result["delivery_id"] == saved["delivery_id"], "delivery identity changed")
    require(result["attempt"] == saved["attempt"] + 1, "attempt did not advance by one")
    require(result.get("delivery_base") in (None, baseline), "delivery baseline changed")
    if previous["operation"] != "plan":
        for key in ("approval_digest", "approved_scope"):
            require(result.get(key) == saved[key], f"{key} changed during the delivery")


def quick_files(job, result, baseline):
    names = checkpoint.git(job.target, "diff", "--name-only", baseline, result["outcome"]["revision"]).splitlines()
    (job.results / "quick-files.json").write_text(json.dumps(sorted(names)))


def reports(job, eng, env, result):
    """Strict Retro in both formats with exits, and the engine's per-attempt exports."""
    for fmt, name in (("json", "retro.json"), ("markdown", "retro.md")):
        eng.capture(job.results, name, ["retro", job.feature, "--strict", "--format", fmt], job.target, env)
    folder = (result or {}).get("reports")
    if isinstance(folder, str) and re.fullmatch(r"\.skywrights/state/exports/[0-9a-f]{16,64}/[0-9]{1,6}", folder):
        source = job.target / folder
        if source.is_dir():
            shutil.copytree(source, job.results / "exports", symlinks=False)


def unattended(job, result):
    """What agents decided in place of a person: the product owner's assumptions and plan repairs.

    The engine lists them in its result file; 0.75.11 kept them only in the driver's result, which `run --ci`
    names in `driver_result` inside its own state folder (Q8: confirm where 0.76.0 puts them).
    """
    found = {key: result.get(key) for key in ("assumptions", "repairs")}
    pointer = result.get("driver_result")
    if not all(isinstance(v, list) for v in found.values()) and isinstance(pointer, str) and re.fullmatch(
            r"\.skywrights/state/result-" + re.escape(job.feature) + r"\.json", pointer):
        path = job.target / pointer
        try:
            driver = json.loads(path.read_text()) if path.is_file() and not path.is_symlink() else {}
        except ValueError:
            driver = {}
        found = {key: found[key] if isinstance(found[key], list) else driver.get(key) for key in found}
    return {key: [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
            for key, value in found.items()}


def write_review(job, result, decision, task, baseline):
    """What the operator reviews before approving: task, baseline, digest, policy, tickets, commands."""
    result = result or {}
    draft = job.target / ".skywrights" / "state" / "draft" / job.feature / "commands.md"
    review = {
        "decision": decision,
        "repository": job.repository,
        "feature": job.feature,
        "task": task,
        "baseline": baseline,
        "approval_digest": result.get("approval_digest"),
        "approved_scope": result.get("approved_scope"),
        "execution_policy": result.get("execution_policy"),
        "obligations": result.get("obligations"),
        "engine_settings": job.policy["engine"],
        "commands": draft.read_text() if draft.is_file() else None,
        "status": result.get("status"),
        "exit_code": result.get("exit_code"),
        "reason": result.get("reason"),
        "next_action": result.get("next_action"),
        **unattended(job, result),
    }
    (job.results / "review.json").write_text(json.dumps(review, indent=2, sort_keys=True))


def summary(decision, result_file, sessions=1, loop_end=""):
    """Public, minimal: no task text, findings, prompts, questions or agent replies."""
    try:
        result = json.loads(Path(result_file).read_text())
    except (OSError, ValueError):
        result = {}
    try:
        decided = json.loads(Path(result_file).with_name("review.json").read_text())
    except (OSError, ValueError):
        decided = {}
    lines = [f"Controller decision: **{decision}**"]
    for key in ("status", "exit_code", "attempt", "approval_digest"):
        if isinstance(result.get(key), (str, int)) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", str(result[key])):
            lines.append(f"- {key}: `{result[key]}`")
    if sessions > 1 or loop_end:
        lines.append(f"- engine sessions in this job: `{sessions}`")
    if loop_end:
        lines.append(f"- auto-resume ended: {loop_end}")
    for key, label in (("assumptions", "answered by the product owner"), ("repairs", "plan repairs")):
        items = decided.get(key)
        if isinstance(items, list) and items:
            tickets = sorted({str(i.get("ticket")) for i in items if isinstance(i, dict)
                              and LABEL.fullmatch(str(i.get("ticket")))})
            where = f" (tickets {', '.join(tickets)})" if tickets else ""
            lines.append(f"- {label}: `{len(items)}`{where}. Read them in the private review and the draft.")
    return "\n".join(lines) + "\n"


def publish_inputs(job, decision):
    """What the same run's publish jobs need when the policy publishes a complete delivery by itself."""
    if decision != contract.COMPLETE or not job.policy["auto_publish"]:
        return {"publish": "false", "approval": "", "reviewed": ""}
    saved = job.saved()
    result = json.loads((job.results / "result.json").read_text())
    reviewed = " ".join([saved["head"], result["delivery_id"], str(result["attempt"]),
                         *(result.get("approved_scope") or [])])
    parse_reviewed(reviewed)
    return {"publish": "true", "approval": result["approval_digest"], "reviewed": reviewed}


def decided_text(review):
    """Markdown for the draft: what agents decided in place of a person, or empty."""
    clip = lambda value, n: " ".join(str(value or "").split())[:n]  # noqa: E731
    rows = []
    for item in review.get("assumptions") or []:
        if isinstance(item, dict):
            rows.append(f"- Ticket {clip(item.get('ticket'), 20)}: asked \"{clip(item.get('question'), 300)}\". "
                        f"Product owner: {clip(item.get('answer'), 600)}")
    for item in review.get("repairs") or []:
        if isinstance(item, dict):
            rows.append(f"- Ticket {clip(item.get('ticket'), 20)}: plan repaired. {clip(item.get('why'), 300)}")
    if not rows:
        return ""
    return "\n".join([DECIDED, "## Decided without you", "",
                      "This delivery ran unattended. Check these before you mark the draft ready.", "", *rows])


# ------------------------------------------------------------------ verify (no write credentials)

def parse_reviewed(text):
    parts = text.split()
    require(len(parts) >= 3, "reviewed is: REVISION DELIVERY_ID ATTEMPT [TICKET ...]")
    revision, delivery, attempt, *tickets = parts
    require(contract.SHA.fullmatch(revision) and re.fullmatch(r"[0-9a-f]{16,64}", delivery)
            and re.fullmatch(r"[1-9][0-9]{0,5}", attempt), "malformed reviewed inputs")
    require(all(re.fullmatch(r"[0-9]{1,4}", t) for t in tickets) and len(set(tickets)) == len(tickets),
            "tickets are distinct numbers")
    return revision, delivery, int(attempt), tickets


def verify(job):
    """Independent expectations, path policy and the engine's verify-only receipt."""
    saved = job.saved()
    revision, delivery, attempt, tickets = parse_reviewed(job.reviewed)
    head = checkpoint.git(job.target, "rev-parse", "HEAD")
    require(revision == head == saved["head"], "reviewed revision differs from the checkpoint")
    result_dir = job.private / saved["run"]
    result_file = result_dir / "result.json"
    run_exit = engine.read_exit(result_dir, "result.json")
    result = contract.check(contract.parse(result_file.read_bytes()), process_exit=run_exit,
                            feature=job.feature, head=head)
    decision = contract.classify(result)
    require(decision == saved["decision"], "saved decision differs from the producer record")
    require(result["delivery_id"] == delivery and result["attempt"] == attempt, "reviewed delivery or attempt differs")
    for name in REPORTS:
        require((result_dir / "exports" / name).is_file(), f"missing report {name}; promotion stops")
    for name in ("retro.json", "retro.md"):
        require(engine.read_exit(result_dir, name) == 0 and (result_dir / name).stat().st_size, "strict Retro failed")
    retro = json.loads((result_dir / "retro.json").read_text())
    require(all(retro.get(k) == result[k] for k in ("feature", "delivery_id", "attempt", "status"))
            and retro.get("revision") == head, "Retro disagrees with the producer")
    baseline = saved["baseline"]
    changed = checkpoint.git(job.target, "log", "--no-renames", "--format=", "--name-only", f"{baseline}..HEAD")
    names = sorted({n for n in changed.splitlines() if n})
    plan_folder = f"plans/{job.feature}/"
    bad = [n for n in names if not (policy.allowed(n, job.policy["paths"]) or
                                    (decision == contract.COMPLETE and n.startswith(plan_folder)))]
    require(not bad, f"changes outside the approved paths: {bad[:5]}")
    require(not checkpoint.git(job.target, "rev-list", "--merges", f"{baseline}..HEAD"), "unexpected merge commit")
    if decision == contract.QUICK:
        require(job.policy["quick_publication"], "Quick results are not published by default")
        files = json.loads((result_dir / "quick-files.json").read_text())
        require(not tickets and files == names, "Quick files differ from the history")
        args = engine.publish_args(job.feature, delivery_id=delivery, attempt=attempt, revision=head,
                                   baseline=baseline, result_file=result_file, run_exit=run_exit, quick_files=files)
    else:
        require(decision == contract.COMPLETE, "only a verified complete delivery is published")
        require(sorted(tickets) == sorted(result.get("approved_scope") or []), "list every approved ticket")
        args = engine.publish_args(job.feature, delivery_id=delivery, attempt=attempt, revision=head,
                                   baseline=baseline, result_file=result_file, run_exit=run_exit,
                                   approval=job.approval, tickets=tickets)
    eng = job.engine()
    eng.preflight()
    env = job.clean_env()
    rc = eng.capture(job.work / "verify", "receipt.json", args, job.target, env)
    receipt = contract.parse((job.work / "verify" / "receipt.json").read_bytes()) if rc == 0 else {}
    require(rc == 0 and receipt.get("verified") is True and receipt.get("revision") == head
            and receipt.get("delivery_id") == delivery and receipt.get("attempt") == attempt,
            "engine did not verify the receipt")
    return {"args": args, "revision": head, "baseline": baseline, "decision": decision}


# ------------------------------------------------------------------ publish (separately authorized)

def gh_api(path, env):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, env=env, check=True).stdout
    return json.loads(out)


def publish(job, sleep=None, clock=None):
    """Revalidate, push the exact commit once, require exact CI, then create or reuse one draft."""
    require(job.env.get("GH_TOKEN"), "publication needs the separately issued write token")
    checked = verify(job)
    revision, baseline, base = checked["revision"], checked["baseline"], job.policy["base"]
    url = job.env.get("MANAGED_REMOTE", f"https://github.com/{job.repository}.git")
    git = lambda *a: checkpoint.git(job.target, *a)  # noqa: E731
    # The base may move on, but the delivery must still start from an ancestor of it.
    git("fetch", "--quiet", "--no-tags", url, f"refs/heads/{base}:refs/remotes/managed/{base}")
    done = subprocess.run(["git", "merge-base", "--is-ancestor", baseline, f"refs/remotes/managed/{base}"],
                          cwd=job.target)
    require(done.returncode == 0, "baseline is no longer part of the base branch")
    remote = git("ls-remote", url, f"refs/heads/{job.branch}").split()
    if remote:
        require(remote[0] == revision, "work branch already exists at another revision; nothing was pushed")
    else:
        # Create only: the lease fails if the branch appeared meanwhile. Never a forced update.
        git("push", "--quiet", f"--force-with-lease=refs/heads/{job.branch}:", url, f"HEAD:refs/heads/{job.branch}")
    env = dict(job.env)
    fetch = lambda: gh_api(  # noqa: E731
        f"repos/{job.repository}/actions/runs?head_sha={revision}&event=push&branch={job.branch}&per_page=100",
        env)["workflow_runs"]
    extra = {k: v for k, v in (("sleep", sleep), ("clock", clock)) if v}
    state, details = ci.wait(fetch, required=job.policy["checks"], repository=job.repository, branch=job.branch,
                             sha=revision, minutes=job.policy["wait_minutes"], **extra)
    require(state == ci.VERIFIED, f"target CI is {state}: {details}")
    draft = checked["args"] + ["--draft", "--repo", job.repository, "--head", job.branch, "--base", base]
    eng = engine.Engine(job.profile["executable"], job.profile["version"], env=env)
    urls = []
    for name in ("draft.json", "draft-again.json"):
        rc = eng.capture(job.work / "publish", name, draft, job.target, env)
        receipt = contract.parse((job.work / "publish" / name).read_bytes()) if rc == 0 else {}
        require(rc == 0 and receipt.get("verified") is True and receipt.get("draft"), "draft request failed")
        urls.append(receipt["draft"])
    require(urls[0] == urls[1], "draft reuse failed")
    review = json.loads((job.private / job.saved()["run"] / "review.json").read_text())
    note_decisions(job, urls[0], review, env)
    return {"draft": urls[0], "ci": details, "pr_checks_pending": job.policy["pr_checks"]}


def note_decisions(job, url, review, env):
    """Append, once, what agents decided in place of a person to the draft's description."""
    text = decided_text(review)
    if not text:
        return False
    number = url.rstrip("/").rsplit("/", 1)[-1]
    require(re.fullmatch(r"[0-9]{1,9}", number), "draft URL has no pull request number")
    path = f"repos/{job.repository}/pulls/{number}"
    body = gh_api(path, env).get("body") or ""
    if DECIDED in body:
        return False
    subprocess.run(["gh", "api", "-X", "PATCH", path, "--input", "-"], input=json.dumps({"body": (
        body.rstrip() + "\n\n" + text + "\n").lstrip()}), capture_output=True, text=True, env=env, check=True)
    return True
