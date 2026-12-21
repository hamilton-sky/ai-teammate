"""Bind every managed step to the exact earlier run, inputs and controller revision."""

import hashlib
import re

from . import contract
from .contract import require

OPERATIONS = ("plan", "approve", "resume", "publish")
DELIVERY = ("plan", "approve", "resume")  # operations that run the producer

# Which earlier decision each operation may continue. Anything else is a fork, replay or skip.
NEXT = {
    "approve": {("plan", contract.APPROVAL)},
    "resume": {("approve", contract.HANDOFF), ("resume", contract.HANDOFF)},
    "publish": {("approve", contract.COMPLETE), ("resume", contract.COMPLETE)},
}
QUICK_PUBLISH = {("plan", contract.QUICK)}


def task_digest(task):
    return hashlib.sha256(task.encode("utf-8")).hexdigest()


def title(operation, repository, feature):
    """The run name the workflow sets, used to find the newest run of one delivery."""
    return f"managed {operation} {repository} {feature}"


def manifest(*, run, prior, controller, repository, feature, base, baseline, head, operation, task,
             engine, decision, result, clean):
    keep = ("status", "exit_code", "delivery_id", "attempt", "approval_digest", "approved_scope", "strategy")
    return {
        "schema": 1,
        "run": str(run),
        "prior": str(prior or ""),
        "controller": controller,
        "repository": repository,
        "feature": feature,
        "base": base,
        "baseline": baseline,
        "head": head,
        "operation": operation,
        "task_sha256": task_digest(task),
        "engine": engine,
        "decision": decision,
        "result": {k: (result or {}).get(k) for k in keep},
        "clean": clean,
    }


def require_inputs(operation, prior_run, approval, reviewed):
    require(operation in OPERATIONS, "unknown operation")
    if operation == "plan":
        require(not prior_run and not approval and not reviewed, "plan starts a new delivery without prior inputs")
        return
    require(re.fullmatch(r"[0-9]{1,20}", prior_run or ""), "an exact prior run ID is required")
    if operation == "approve":
        require(contract.DIGEST.fullmatch(approval or ""), "a reviewed 64-character digest is required")
    elif operation == "publish":
        require(not approval or contract.DIGEST.fullmatch(approval), "approval must be the reviewed digest")
    else:
        require(not approval, "resume takes no approval; amendments need a fresh plan")
    require(bool(reviewed) == (operation == "publish"), "reviewed inputs belong to publish only")


def require_continuation(saved, *, operation, prior_run, controller, repository, feature, engine,
                         approval=None, quick_publication=False):
    """Reject stale, replayed, cross-repository, incomplete or unrelated checkpoints."""
    require(saved.get("schema") == 1, "unknown checkpoint schema")
    require(saved.get("run") == str(prior_run), "checkpoint was sealed by another run")
    require(saved.get("controller") == controller, "checkpoint from another controller revision")
    require(saved.get("repository") == repository, "checkpoint for another repository")
    require(saved.get("feature") == feature, "checkpoint for another feature")
    require(saved.get("engine") == engine, "checkpoint from another engine build")
    require(saved.get("clean") is True, "checkpoint worktree was dirty")
    require(contract.SHA.fullmatch(saved.get("baseline") or "") and contract.SHA.fullmatch(saved.get("head") or ""),
            "incomplete checkpoint")
    step = (saved.get("operation"), saved.get("decision"))
    allowed = NEXT[operation] | (QUICK_PUBLISH if operation == "publish" and quick_publication else set())
    require(step in allowed, f"{operation} cannot continue {step[0]} with decision {step[1]}")
    if operation == "approve":
        require(saved["result"].get("approval_digest") == approval, "approval digest differs from the reviewed plan")
    if operation == "publish" and saved["decision"] == contract.COMPLETE:
        require(saved["result"].get("approval_digest") == approval, "approval differs from the delivery")
    if operation == "publish" and saved["decision"] == contract.QUICK:
        require(not approval, "Quick work has no plan digest")
    return saved


def require_latest(runs, *, prior_run, current_run, repository, feature, controller, owner):
    """The prior run must be the newest delivery step for this target and feature: no forks."""
    names = {title(op, repository, feature) for op in DELIVERY}
    mine = [
        r for r in runs
        if r.get("display_title") in names and r.get("id") != int(current_run)
        and r.get("head_sha") == controller and (r.get("actor") or {}).get("login") == owner
    ]
    require(mine, "no earlier delivery run for this target and feature")
    newest = max(mine, key=lambda r: r["run_number"])
    require(newest["id"] == int(prior_run), "use the newest delivery run; never fork or replay an older one")
    require(newest.get("conclusion") == "success" and newest.get("run_attempt") == 1,
            "the prior run did not end as an expected pause or completion")
    return newest
