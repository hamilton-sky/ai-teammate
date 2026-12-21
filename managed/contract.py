"""Read one producer decision. The engine owns the lifecycle; this only checks its record.

Compatibility target: Skywrights 0.76.0 `run --ci` stdout (schema_version 1).
"""

import json
import re

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")

# Documented process exits: Skywrights docs/ci.md#exit-codes and skywrights/infra/exits.py (Q6: keep in step).
EXITS = {
    0: "completed_or_preview",
    10: "decision_required",
    11: "escalation",
    12: "blocked",
    13: "usage_limit",
    14: "time_handoff",
    15: "ticket_handoff",
    16: "launcher_unavailable",
    17: "external_or_other_stop",
    18: "waiting_for_worker",
}

# What the controller may do next. Only "complete" can reach verification and publication.
COMPLETE = "complete"  # planned delivery accepted by the engine
QUICK = "quick"  # scoped Quick success: never published by default
APPROVAL = "approval"  # plan digest waiting for an operator decision
CLARIFY = "clarification"  # a question, not an approval request
HANDOFF = "handoff"  # eligible time or ticket pause: resume the same delivery
PREVIEW = "preview"  # no delivery work happened
STOP = "stop"  # everything else: inspect, never retry automatically

# Pauses that end the job successfully while keeping the producer exit.
EXPECTED = {APPROVAL, CLARIFY, HANDOFF, PREVIEW}

REQUIRED = {
    "schema_version": int,
    "feature": str,
    "status": str,
    "exit_code": int,
    "execution_mode": str,
    "attempt": int,
    "delivery_id": str,
    "strategy": str,
    "outcome": dict,
}
OUTCOME = {"status": str, "exit_code": int, "revision": str}


class ContractError(Exception):
    """The record is malformed, contradictory or from another run. Stop safely."""


def require(ok, message):
    if not ok:
        raise ContractError(message)


def parse(stdout_bytes):
    """Strictly one JSON object; duplicate keys are contradictory."""

    def no_duplicates(pairs):
        keys = [k for k, _ in pairs]
        require(len(keys) == len(set(keys)), "duplicate key in producer JSON")
        return dict(pairs)

    try:
        value = json.loads(stdout_bytes.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, ValueError) as error:
        raise ContractError("producer stdout is not one JSON object") from error
    require(isinstance(value, dict), "producer stdout is not a JSON object")
    return value


def check(result, *, process_exit, feature, head):
    """Validate fields, exit agreement, feature and checked-out revision. Return the result."""
    for key, kind in REQUIRED.items():
        require(type(result.get(key)) is kind, f"missing or mistyped field {key}")
    outcome = result["outcome"]
    for key, kind in OUTCOME.items():
        require(type(outcome.get(key)) is kind, f"missing or mistyped outcome.{key}")
    require(result["schema_version"] == 1, "unsupported result schema")
    require(result["execution_mode"] == "ci", "not a CI execution")
    require(result["feature"] == feature, "result for another feature")
    require(type(process_exit) is int, "missing process exit")
    require(
        result["exit_code"] == process_exit == outcome["exit_code"],
        "process exit, result exit and outcome exit disagree",
    )
    require(result["status"] == outcome["status"], "status disagrees with outcome")
    require(SHA.fullmatch(outcome["revision"] or ""), "outcome revision is not a full SHA")
    require(outcome["revision"] == head, "outcome revision differs from the checked-out commit")
    if "revision" in result:
        require(result["revision"] == head, "result revision differs from the checked-out commit")
    require(result["attempt"] >= 1 and result["delivery_id"], "missing delivery identity")
    return result


def classify(result):
    """Map a checked result to one controller decision. Unknown combinations stop."""
    code, status, outcome = result["exit_code"], result["status"], result["outcome"]
    if code == 0:
        if status == "completed" and result["strategy"] == "planned":
            accepted = (
                result.get("feature_accepted") is True
                and outcome.get("delivery_accepted") is True
                and outcome.get("execution_completed") is True
                and outcome.get("verification") == "passed"
                and outcome.get("review") == "approved"
                and outcome.get("acceptance") in ("passed", "not_applicable")
            )
            return COMPLETE if accepted else STOP
        if status == "completed" and result["strategy"] == "direct":
            return QUICK if outcome.get("scoped_success") is True else STOP
        if status == "preview":
            return PREVIEW
        return STOP
    if code == 10:
        if status == "approval_required":
            ok = DIGEST.fullmatch(result.get("approval_digest") or "") and result.get("approved_scope")
            return APPROVAL if ok else STOP
        return CLARIFY
    if code in (14, 15):
        eligible = status == "paused" and outcome.get("delivery_accepted") is False and outcome.get("review") != "blocked"
        return HANDOFF if eligible else STOP
    return STOP


# The 17 managed phases (docs/managed-delivery.md) and where the controller learns about each.
# "producer:" is a field of the engine's own record; "controller:" is an observation this
# connector makes itself. The controller never re-implements a phase.
PHASES = {
    1: ("Intake", "controller: validated dispatch inputs, task digest and start commit"),
    2: ("Preflight and recovery", "controller: pinned engine check and checkpoint lineage; producer: doctor --portable exit"),
    3: ("Route", "producer: selected_route, requested_route, routing_reason"),
    4: ("Work path", "producer: strategy and selected_route"),
    5: ("Plan", "producer: plan, approved_scope and the private draft"),
    6: ("Approval", "producer: approval_digest and status approval_required; controller: operator digest binding"),
    7: ("Prepare verification", "producer: obligations and execution_policy"),
    8: ("Schedule", "producer: exported status.json inventory"),
    9: ("Build", "controller: commits between baseline and outcome.revision"),
    10: ("Verify ticket", "producer: outcome.verification and retro.json"),
    11: ("Review", "producer: outcome.review"),
    12: ("Whole delivery", "producer: outcome.delivery_accepted and feature_accepted"),
    13: ("Pause and recovery", "producer: exit 14 or 15 with status paused; controller: encrypted checkpoint"),
    14: ("Decision", "producer: exit_code, status and next_action"),
    15: ("Persistence", "controller: raw stdout, stderr and process exit outside the checkout"),
    16: ("Reports", "producer: exports outcome.json, retro.json, retro.md; controller: retro --strict exits"),
    17: ("Publication", "producer: publish receipt verified; controller: exact push, CI and draft reuse"),
}
