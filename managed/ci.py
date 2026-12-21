"""Strict reading of the target's own CI for one exact pushed commit.

Only `success` on the latest attempt of each required workflow, for the intended repository,
branch, event and SHA, counts. Missing, skipped, neutral, cancelled, stale, timed-out,
action_required or unrelated runs never count as success.
"""

import time

VERIFIED, FAILED, PENDING = "verified", "failed", "pending"


def evaluate(runs, *, required, repository, branch, sha, event="push"):
    """Return (state, per-check details) from a list of workflow-run objects."""
    relevant = [
        r for r in runs
        if r.get("head_sha") == sha and r.get("head_branch") == branch and r.get("event") == event
        and (r.get("repository") or {}).get("full_name") == repository
    ]
    details = {}
    for name in required:
        mine = [r for r in relevant if r.get("name") == name]
        if not mine:
            details[name] = "missing"
            continue
        latest = max(mine, key=lambda r: (r.get("run_attempt") or 0, r.get("created_at") or "", r.get("id") or 0))
        if latest.get("status") != "completed":
            details[name] = "running"
        else:
            details[name] = "success" if latest.get("conclusion") == "success" else (latest.get("conclusion") or "unknown")
    values = set(details.values())
    if values - {"success", "missing", "running"}:
        return FAILED, details
    if values == {"success"}:
        return VERIFIED, details
    return PENDING, details


def wait(fetch, *, required, repository, branch, sha, minutes, event="push", clock=time.monotonic,
         sleep=time.sleep, interval=20):
    """Poll until verified or failed, or report pending when the deadline passes."""
    deadline = clock() + minutes * 60
    while True:
        state, details = evaluate(fetch(), required=required, repository=repository, branch=branch,
                                  sha=sha, event=event)
        if state != PENDING or clock() >= deadline:
            return state, details
        sleep(interval)
