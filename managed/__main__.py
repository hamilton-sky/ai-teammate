"""python -m managed <step>: one step of the managed workflow. See docs/managed.md."""

import json
import os
import subprocess
import sys
from pathlib import Path

from . import checkpoint, contract, engine, steps
from .contract import ContractError

OK = contract.EXPECTED | {contract.COMPLETE, contract.QUICK}


def main(argv):
    step = argv[0] if argv else ""
    if step == "requirements":
        profile = engine.load_profile()
        name = "feature-flow-cli" if profile["executable"] == "feature-flow" else profile["executable"]
        print(f"{name} @ {profile['wheel']} --hash=sha256:{profile['sha256']}")
        return 0
    job = steps.Job()
    env = os.environ
    if step == "validate":
        runs = json.loads(Path(env["PRIOR_RUNS"]).read_text()) if env.get("PRIOR_RUNS") else None
        steps.validate(job, runs)
    elif step == "restore":
        identity = os.environ.pop("CHECKPOINT_KEY")
        steps.restore(job, identity, Path(env["CHECKPOINT_ARCHIVE"]))
    elif step == "setup":
        # The reviewed policy's setup command, in the target, with no credentials in its environment.
        env_ = job.clean_env()
        env_.pop("FLOW_PRIVATE_DIAGNOSTICS", None)
        subprocess.run(["bash", "-euo", "pipefail", "-c", job.policy["setup"]], cwd=job.target, env=env_, check=True)
    elif step == "produce":
        decision = steps.produce(job)
        summary = env.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a") as handle:
                handle.write(steps.summary(decision, job.results / "result.json", job.sessions, job.loop_end))
        steps.output(env, decision=decision, **steps.publish_inputs(job, decision))
        print("Controller decision:", decision, "after", job.sessions, "session(s)")
        return 0 if decision in OK else 1
    elif step == "seal":
        checkpoint.seal(target=job.target, evidence=job.private, manifest=job.saved(),
                        recipient=env["CHECKPOINT_RECIPIENT"], archive=Path(env["CHECKPOINT_ARCHIVE"]))
    elif step == "verify":
        checked = steps.verify(job)
        print("Verified", checked["decision"], checked["revision"])
    elif step == "publish":
        published = steps.publish(job)
        print("Draft", published["draft"])
        if published["pr_checks_pending"]:
            print("Pull-request checks still pending:", ", ".join(published["pr_checks_pending"]))
    else:
        print("usage: python -m managed requirements|validate|restore|setup|produce|seal|verify|publish", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ContractError as error:
        print(f"::error::{error}", file=sys.stderr)
        sys.exit(1)
