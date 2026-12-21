"""One manual dispatch runs at most one Feature Flow session."""

import os
import shutil
import subprocess

import progress
from checkpoint import CONTROL, EVIDENCE, FEATURE, STATE, TARGET, clean, git, require
from evidence import read_result, require_execution, require_handoff, require_plan
from pilot_scope import checked_task

op = os.environ["OPERATION"]
prior = os.environ.get("PRIOR_RUN", "")
results = EVIDENCE / os.environ["GITHUB_RUN_ID"]
results.mkdir(parents=True)


def capture(name, *command):
    env = os.environ.copy()
    env.pop("GITHUB_STEP_SUMMARY", None)  # only the controller writes the public summary
    if name == "result.json":
        binary = shutil.which("claude")
        require(binary, "Claude CLI missing")
        env.update(
            PILOT_CLAUDE=binary,
            FLOW_PRIVATE_DIAGNOSTICS=str(results),
            FLOW_CLAUDE_STRUCTURED="1",
            FLOW_PLAN_REVISIONS="1",
            FLOW_PLAN_CHECKLIST="1",
            FLOW_PLAN_DOCS_FIX="1",
            PATH=str(CONTROL / "adapter") + os.pathsep + env["PATH"],
        )
    with (results / name).open("wb") as out, (results / (name + ".err")).open("wb") as err:
        if name == "result.json":
            offset = progress.log_end()
            with subprocess.Popen(command, cwd=TARGET, env=env, stdout=out, stderr=err) as process:
                rc = progress.observe(process, op, offset)
        else:
            rc = subprocess.run(command, cwd=TARGET, env=env, stdout=out, stderr=err, check=False).returncode
    (results / (name + ".exit")).write_text(str(rc))
    return rc


def run():
    task = checked_task()
    require(clean(), "dirty checkout")
    if op == "preflight":
        STATE.mkdir(parents=True)
        (STATE / "probe").write_text(os.environ["GITHUB_RUN_ID"])
        return
    if op == "restore-test":
        require((STATE / "probe").read_text() == prior, "incorrect probe restored")
        print("Verified encrypted cross-job checkpoint and Git history")
        return
    baseline = os.environ["BASELINE"]
    draft = STATE / "draft" / FEATURE
    previous = read_result(EVIDENCE / prior, git("rev-parse", "HEAD")) if prior else None
    cmd = ["feature-flow", "run", "--ci", "--launcher", "claude"]
    if op == "resume":
        require_handoff(previous, baseline)
        require(
            capture("doctor.txt", "feature-flow", "doctor", FEATURE, "--portable") == 0,
            "portable checkpoint validation failed",
        )
        cmd.extend(["--resume", FEATURE])
    else:
        cmd.extend(["--feature", FEATURE, "--route", "auto", "--task", task])
        if op == "approve":
            digest = os.environ["APPROVAL"]
            require_plan(previous, draft, digest, baseline)
            cmd.extend(["--approve", digest])

    try:
        rc = capture("result.json", *cmd)
    finally:
        os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        for fmt, filename in [("json", "retro.json"), ("markdown", "retro.md")]:
            capture(filename, "feature-flow", "retro", FEATURE, "--strict", "--format", fmt)
    print("Producer exit", rc, "• inspect the encrypted checkpoint before continuing")
    result = read_result(results, git("rev-parse", "HEAD"))
    require(result["exit_code"] == rc and clean(), "inconsistent producer exit or dirty tree")
    if op == "plan":
        require_plan(result, draft, result.get("approval_digest"), baseline)
    else:
        require_execution(result, previous, baseline)


if __name__ == "__main__":
    passed = False
    start = progress.log_end()
    try:
        run()
        passed = True
    finally:
        if op in ("plan", "approve", "resume"):
            progress.finish(op, results, passed, start)
