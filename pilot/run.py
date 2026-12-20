"""One manual dispatch runs at most one Feature Flow session."""

import json
import os
import shutil
import subprocess

from checkpoint import CONTROL, EVIDENCE, FEATURE, STATE, TARGET, clean, require

op = os.environ["OPERATION"]
prior = os.environ.get("PRIOR_RUN", "")
results = EVIDENCE / os.environ["GITHUB_RUN_ID"]
results.mkdir(parents=True)


def capture(name, *command):
    env = os.environ.copy()
    if name == "result.json":
        binary = shutil.which("claude")
        require(binary, "Claude CLI missing")
        env.update(
            PILOT_CLAUDE=binary,
            FLOW_PRIVATE_DIAGNOSTICS=str(results),
            FLOW_CLAUDE_STRUCTURED="1",
            FLOW_PLAN_REVISIONS="1",
            PATH=str(CONTROL / "adapter") + os.pathsep + env["PATH"],
        )
    with (results / name).open("wb") as out, (results / (name + ".err")).open("wb") as err:
        rc = subprocess.run(command, cwd=TARGET, env=env, stdout=out, stderr=err, check=False).returncode
    (results / (name + ".exit")).write_text(str(rc))
    return rc


def run():
    require(clean(), "dirty checkout")
    if op == "preflight":
        STATE.mkdir(parents=True)
        (STATE / "probe").write_text(os.environ["GITHUB_RUN_ID"])
        return
    if op == "restore-test":
        require((STATE / "probe").read_text() == prior, "incorrect probe restored")
        print("Verified encrypted cross-job checkpoint and Git history")
        return
    cmd = ["feature-flow", "run", "--ci", "--launcher", "claude"]
    if op == "resume":
        require(
            capture("doctor.txt", "feature-flow", "doctor", FEATURE, "--portable") == 0,
            "portable checkpoint validation failed",
        )
        cmd.extend(["--resume", FEATURE])
    else:
        cmd.extend(["--feature", FEATURE, "--route", "auto", "--task", (CONTROL / "task.md").read_text()])
        if op == "approve":
            plan = json.loads((EVIDENCE / prior / "result.json").read_text())
            digest = os.environ["APPROVAL"]
            require(
                plan["status"] == "approval_required"
                and plan.get("approval_digest") == digest
                and plan["strategy"] == "planned"
                and len(plan["approved_scope"]) >= 2
                and plan["obligations"]["tickets_per_session"] == 1
                and plan["obligations"]["test_evidence"] == "required"
                and plan["obligations"]["whole_delivery_review"]
                and plan["obligations"]["acceptance"]
                and {"reset-active", "retained-city", "latest-search", "idle-reset", "rtl-access"}.issubset(
                    plan["obligations"]["criteria"]
                ),
                "review the exact multi-ticket plan before approval",
            )
            cmd.extend(["--approve", digest])

    try:
        rc = capture("result.json", *cmd)
    finally:
        os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        for fmt, filename in [("json", "retro.json"), ("markdown", "retro.md")]:
            capture(filename, "feature-flow", "retro", FEATURE, "--strict", "--format", fmt)
    result = json.loads((results / "result.json").read_text())
    require(result["exit_code"] == rc and clean(), "inconsistent producer exit or dirty tree")
    print("Producer exit", rc, "• inspect the encrypted checkpoint before continuing")
    if op == "plan":
        require(
            rc == 10 and result["status"] == "approval_required" and result.get("approval_digest"),
            "no approvable plan",
        )
    elif rc == 0:
        require(
            result["status"] == "completed" and result["outcome"]["delivery_accepted"] is True,
            "execution did not accept the delivery",
        )
    else:
        require(rc in (14, 15), "execution stopped for operator review")


if __name__ == "__main__":
    run()
