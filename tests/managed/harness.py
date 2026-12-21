"""Run managed steps the way the workflow's jobs do, each in a fresh workspace."""

import shutil
import subprocess
from pathlib import Path

from managed import contract, steps
from managed.__main__ import OK

from .fixtures import FEATURE, World, git


class Run:
    def __init__(self, world, env, job, decision=None, archive=None, error=None, result=None):
        self.world, self.env, self.job = world, env, job
        self.decision, self.archive, self.error, self.result = decision, archive, error, result

    @property
    def id(self):
        return self.env["GITHUB_RUN_ID"]

    def producer(self):
        import json
        return json.loads((self.job.results / "result.json").read_text())


def dispatch(world: World, operation, *, prior=None, approval="", reviewed="", task="", extra=None,
             tamper=None, publish=True, sleep=lambda s: None, clock=None):
    """One dispatch. Returns a Run; a ContractError is kept in run.error instead of raised."""
    env = world.env(operation, prior=prior.id if prior else "", approval=approval, reviewed=reviewed, task=task,
                    **(extra or {}))
    work = Path(env["MANAGED_WORK"])
    work.mkdir()
    run = Run(world, env, None)
    try:
        job = steps.Job(env=env, work=work, launcher=world.launcher())
        run.job = job
        steps.validate(job, None if operation == "plan" else list(world.runs))
        if operation == "plan":
            git(world.tmp, "clone", "-q", str(world.remote), str(job.target))
            git(job.target, "remote", "remove", "origin")
            git(job.target, "switch", "-q", "-c", "ai/" + FEATURE)
        else:
            archive = prior.archive
            if tamper:
                archive = tamper(prior.archive, work)
            subprocess.run(["git", "init", "-q", str(job.target)], check=True)
            steps.restore(job, world.identity_key, archive)
        World.identity(job.target)
        if operation == "publish":
            run.result = steps.publish(job, sleep=sleep, clock=clock) if publish else steps.verify(job)
            return run
        run.decision = steps.produce(job)
    except contract.ContractError as error:
        run.error = str(error)
    finally:
        if operation != "publish" and run.job and (run.job.private / "manifest.json").exists():
            from managed import checkpoint
            run.archive = work / "checkpoint.age"
            checkpoint.seal(target=run.job.target, evidence=run.job.private, manifest=run.job.saved(),
                            recipient=world.recipient, archive=run.archive)
        if operation != "publish":
            world.record(env, operation, run.error is None and run.decision in OK)
    return run


def reviewed_for(run):
    result = run.producer()
    return " ".join([result["outcome"]["revision"], result["delivery_id"], str(result["attempt"]),
                     *(result.get("approved_scope") or [])])
