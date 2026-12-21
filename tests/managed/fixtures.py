"""Synthetic fixtures: a disposable target, a fake launcher, a fake GitHub CLI and job environments.

Nothing here touches a real repository, model, secret or network service.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTROLLER = "c" * 40
OWNER = "owner"
NAME = "target"
FEATURE = "widget"
PATHS = ["src/*", "docs/*"]

# Started by the engine as: python fake_agent.py <role> <model>, prompt on stdin, reply on stdout.
FAKE_AGENT = r'''
import json, os, re, subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
scenario = json.loads((here / "scenario.json").read_text())
role = sys.argv[1]
sys.stdin.read()
with (here / "calls.jsonl").open("a") as log:
    log.write(json.dumps({"role": role, "env": sorted(os.environ), "values": [v for v in os.environ.values() if "synthetic-secret" in v]}) + "\n")
feature = scenario["feature"]
draft = Path(".skywrights/state/draft") / feature
if role == "flow-scout" and not draft.is_dir() and not Path("plans", feature).is_dir():
    if scenario.get("route") == "quick":
        print(json.dumps(dict(route="quick", scope=["src/label.txt"], risk="low", reason="synthetic")))
    else:
        print(json.dumps(dict(route="feature", scope=["src/a.txt"], risk="normal", reason="synthetic")))
    sys.exit()
if role == "flow-web":
    print("Mapped"); sys.exit()
if role == "feature-planner":
    count = scenario.get("tickets", 2)
    (draft / "spec.md").write_text("# Spec\nMode: feature\nGrouping: tickets form one chain. One ready and compatible start 01.\n")
    (draft / "map.md").write_text("# Map\n")
    (draft / "learnings.md").write_text("# Learnings\n")
    for n in range(1, count + 1):
        dep = "-" if n == 1 else "%02d" % (n - 1)
        (draft / "tasks" / ("%02d-t.md" % n)).write_text(
            "# T%d\n\nType: task\nStatus: open\nBlocked by: %s\nTest first: no\nCheck: none a fixture\n\nbody\n\n## Done when\n\n- x\n\n## Answer\n" % (n, dep))
    print("PLAN: READY"); sys.exit()
if role == "plan-reviewer":
    print("Missing constraint\nPLAN-REVIEW: FAIL" if scenario.get("review_fails") else "PLAN-REVIEW: PASS"); sys.exit()
def commit(path, text, message):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", "commit", "-qm", message], check=True)
if role == "ticket-builder":
    if scenario.get("route") == "quick":
        commit("src/label.txt", "changed\n", "edit label")
        print("STATUS: done\nEVIDENCE: Edited the label"); sys.exit()
    ticket = next(t for t in sorted(Path("plans", feature, "tasks").glob("*.md")) if "Status: resolved" not in t.read_text())
    if scenario.get("outside"):
        commit(".github/workflows/evil.yml", "on: push\n", "sneak a workflow")
        os.remove(".github/workflows/evil.yml")
        subprocess.run(["git", "commit", "-qam", "hide it"], check=True)
        scenario["outside"] = False
        (here / "scenario.json").write_text(json.dumps(scenario))
    if scenario.get("builder_fails") or int(ticket.stem[:2]) >= scenario.get("builder_fails_from", 10 ** 6):
        commit("src/partial.txt", "half\n", "partial work")
        sys.exit(3)
    if scenario.get("ask_user") and "## Ask: user" not in ticket.read_text():
        # A question only a person could answer; the product owner hands it on, then answers it unattended.
        ticket.write_text(ticket.read_text() + "\n## Ask: user\n\nShould the widget be red or blue?\n")
        subprocess.run(["git", "commit", "-qam", "ask the user"], check=True)
        print("Which colour?\nSTATUS: ask\nASK: user"); sys.exit()
    ticket.write_text(re.sub(r"(?m)^Status: .*$", "Status: resolved", ticket.read_text()))
    commit("src/work-%s.txt" % ticket.stem, "work\n", "feat: " + ticket.stem)
    print("built\nSTATUS: done"); sys.exit()
if role == "ticket-reviewer":
    print("fine\nREVIEW: PASS"); sys.exit()
if role == "flow-tester":
    print("tests written\nSTATUS: done"); sys.exit()
if role == "flow-po" and scenario.get("ask_user"):
    asked = scenario.get("po_calls", 0)
    scenario["po_calls"] = asked + 1
    (here / "scenario.json").write_text(json.dumps(scenario))
    if asked == 0:
        print("## Answer\n\nThe user decides colours.\n\nANSWER: USER"); sys.exit()
    print("## Answer\n\nBlue, the smallest change that fits the spec.\n\nANSWER: GIVEN"); sys.exit()
print("## Answer\n\nok\n\nANSWER: GIVEN")
'''

# A GitHub CLI stand-in backed by a local bare remote and a JSON state file.
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
state_path = Path(os.environ["FAKE_GH_STATE"])
state = json.loads(state_path.read_text())
remote = os.environ["FAKE_GH_REMOTE"]
args = sys.argv[1:]
state.setdefault("calls", []).append(args)
def save():
    state_path.write_text(json.dumps(state))
def head(branch):
    out = subprocess.run(["git", "ls-remote", remote, "refs/heads/" + branch], capture_output=True, text=True).stdout.split()
    return out[0] if out else None
if not os.environ.get("GH_TOKEN"):
    save(); print("gh: not authenticated", file=sys.stderr); sys.exit(4)
if args[:1] == ["api"] and "/git/ref/heads/" in args[1]:
    sha = head(args[1].split("/git/ref/heads/", 1)[1])
    save()
    if not sha:
        sys.exit(1)
    print(sha); sys.exit()
if args[:1] == ["api"] and "/actions/runs?" in args[1]:
    sha = head(os.environ["FAKE_GH_BRANCH"])
    runs = [dict(r, head_sha=sha if r.get("head_sha") == "PUSHED" else r.get("head_sha")) for r in state.get("runs", [])]
    save(); print(json.dumps({"workflow_runs": runs})); sys.exit()
if args[:2] == ["pr", "list"]:
    save(); print(json.dumps(state.get("prs", []))); sys.exit()
if args[:2] == ["pr", "create"]:
    h = args[args.index("--head") + 1]
    body = args[args.index("--body") + 1] if "--body" in args else ""
    state.setdefault("prs", []).append({"url": "https://example.invalid/pull/%d" % (len(state.get("prs", [])) + 1),
        "isDraft": True, "headRefOid": head(h), "isCrossRepository": False, "headRefName": h,
        "baseRefName": args[args.index("--base") + 1], "body": body})
    save(); sys.exit()
if args[:1] == ["api"] and "/pulls/" in " ".join(args):
    path = next(a for a in args[1:] if "/pulls/" in a)
    pr = state.get("prs", [])[int(path.rsplit("/", 1)[1]) - 1]
    if "PATCH" in args:
        pr["body"] = json.loads(sys.stdin.read())["body"]
        pr.setdefault("edits", 0)
        pr["edits"] += 1
    save(); print(json.dumps(pr)); sys.exit()
save(); print("unexpected gh call", args, file=sys.stderr); sys.exit(2)
'''


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def ci_run(name="CI", **extra):
    run = {"id": 1, "name": name, "status": "completed", "conclusion": "success", "head_sha": "PUSHED",
           "head_branch": "ai/" + FEATURE, "event": "push", "run_attempt": 1,
           "created_at": "2026-01-01T00:00:00Z", "repository": {"full_name": f"{OWNER}/{NAME}"}}
    run.update(extra)
    return run


_HOME = []


def installed_home():
    if not _HOME:
        home = Path(tempfile.mkdtemp(prefix="managed-home-"))
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "TMPDIR")}
        env["HOME"] = str(home)
        executable = json.loads(Path(os.environ.get("MANAGED_ENGINE_PROFILE", ROOT / "managed/engine.json"))
                                .read_text())["executable"]
        subprocess.run([executable, "install", "--user", "--agent", "claude"], env=env, check=True,
                       capture_output=True)
        _HOME.append(home)
    return _HOME[0]


class World:
    """One disposable target and controller environment for a whole delivery."""

    def __init__(self, test, *, route="feature", tickets=2, policy=None, **scenario):
        self.test = test
        self.tmp = Path(tempfile.mkdtemp(prefix="managed-"))
        test.addCleanup(shutil.rmtree, self.tmp, True)
        # The engine's planning skill is installed per user, as the workflow does (once per test run).
        self.home = self.tmp / "home"
        shutil.copytree(installed_home(), self.home, symlinks=True)
        self.agent_dir = self.tmp / "agent"
        self.agent_dir.mkdir()
        (self.agent_dir / "fake_agent.py").write_text(FAKE_AGENT)
        self.scenario(feature=FEATURE, route=route, tickets=tickets, **scenario)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH)
        (self.bin / "gh").chmod(0o755)
        self.gh_state = self.tmp / "gh.json"
        self.gh_state.write_text("{}")
        self.targets = self.tmp / "targets"
        self.targets.mkdir()
        raw = {"repository": f"{OWNER}/{NAME}", "checks": ["CI"], "paths": PATHS, "wait_minutes": 1,
               "engine": {}}
        raw.update(policy or {})
        (self.targets / f"{NAME}.json").write_text(json.dumps(raw))
        # The target: a bare remote with one base commit and project commands.
        self.remote = self.tmp / "remote.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = self.tmp / "seed"
        git(self.tmp, "clone", "-q", str(self.remote), str(seed))
        self.identity(seed)
        (seed / ".skywrights").mkdir()
        # TODO(Q2): 0.75.11 runs here set FLOW_TICKETS_PER_SESSION=1 to force a ticket handoff after each
        # ticket. 0.76.0 drops it; the handoff tests need its replacement (a commands.md line or a run flag).
        (seed / ".skywrights/commands.md").write_text("Test: python3 t.py\n")
        (seed / "t.py").write_text('print("TAP version 13\\nok 1\\n1..1")\n')
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "project")
        git(seed, "push", "-q", "origin", "HEAD:main")
        self.base = git(seed, "rev-parse", "HEAD")
        key = subprocess.run(["age-keygen"], capture_output=True, text=True, check=True).stdout
        self.identity_key = key
        self.recipient = next(l.split(": ")[1] for l in key.splitlines() if l.startswith("# public key: "))
        self.run_number = 0
        self.runs = []

    @staticmethod
    def identity(repo):
        git(repo, "config", "user.name", "AI teammate")
        git(repo, "config", "user.email", "bot@example.invalid")

    def scenario(self, **values):
        path = self.agent_dir / "scenario.json"
        current = json.loads(path.read_text()) if path.exists() else {}
        current.update(values)
        path.write_text(json.dumps(current))

    def calls(self):
        path = self.agent_dir / "calls.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def gh(self, **values):
        state = json.loads(self.gh_state.read_text())
        state.update(values)
        self.gh_state.write_text(json.dumps(state))

    def base_env(self):
        keep = ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "MANAGED_ENGINE_PROFILE")
        env = {k: v for k, v in os.environ.items() if k in keep}
        env["HOME"] = str(self.home)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
        if hasattr(self, "bin"):
            env["PATH"] = str(self.bin) + os.pathsep + env["PATH"]
        return env

    def env(self, operation, *, prior="", approval="", reviewed="", task="", **extra):
        self.run_number += 1
        run_id = str(1000 + self.run_number)
        env = self.base_env()
        env.update(
            OPERATION=operation, GITHUB_REPOSITORY_OWNER=OWNER, TARGET_NAME=NAME, FEATURE=FEATURE,
            PRIOR_RUN=prior, APPROVAL=approval, REVIEWED=reviewed, TASK=task, GITHUB_RUN_ID=run_id,
            GITHUB_SHA=CONTROLLER, GITHUB_REF="refs/heads/main", GITHUB_ACTOR=OWNER,
            GITHUB_TRIGGERING_ACTOR=OWNER, GITHUB_RUN_ATTEMPT="1",
            MANAGED_WORK=str(self.tmp / ("work-" + run_id)), MANAGED_TARGETS=str(self.targets),
            MANAGED_REMOTE=str(self.remote), FAKE_GH_STATE=str(self.gh_state), FAKE_GH_REMOTE=str(self.remote),
            FAKE_GH_BRANCH="ai/" + FEATURE,
            # Ambient secrets a real runner might hold. None may reach the producer.
            GH_TOKEN="synthetic-secret-gh", GITHUB_TOKEN="synthetic-secret-github",
            APP_PRIVATE_KEY="synthetic-secret-key",
        )
        env.update(extra)
        return env

    def launcher(self):
        return "fake:%s" % (self.agent_dir / "fake_agent.py")

    def record(self, env, operation, ok):
        self.runs.append({"id": int(env["GITHUB_RUN_ID"]), "run_number": self.run_number,
                          "display_title": f"managed {operation} {OWNER}/{NAME} {FEATURE}",
                          "head_sha": CONTROLLER, "actor": {"login": OWNER},
                          "conclusion": "success" if ok else "failure", "run_attempt": 1})
