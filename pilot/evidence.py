"""Check the fixed Baatra pilot contract before advancing a private checkpoint."""

import json
import re
from pathlib import Path

from checkpoint import FEATURE, TARGET, require
from feature_flow.commands import delivery
from feature_flow.plan import commands, tickets
from pilot_scope import INTEGRATION_PATHS, INTEGRATION_TEST

CRITERIA = {"reset-active", "retained-city", "latest-search", "idle-reset", "rtl-access"}
RUNNER = f"node plans/{FEATURE}/acceptance/run.mjs"


def read_result(results, head, top=TARGET):
    """Reconcile captured exits and both strict Retro exports with the saved FF attempt."""
    for name in ("result.json", "retro.json", "retro.md"):
        path = results / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size, "missing pilot evidence")
    for name in ("retro.json.exit", "retro.md.exit"):
        require((results / name).read_text() == "0", "strict Retro failed")
    result = json.loads((results / "result.json").read_text())
    retro = json.loads((results / "retro.json").read_text())
    saved = delivery.read(top, FEATURE)
    require(saved and saved.get("latest"), "missing delivery receipt")
    outcome = result["outcome"]
    require(
        result["feature"] == FEATURE
        and result["execution_mode"] == "ci"
        and type(result["exit_code"]) is int
        and type(outcome["exit_code"]) is int
        and result["exit_code"] == outcome["exit_code"]
        and str(result["exit_code"]) == (results / "result.json.exit").read_text()
        and outcome["status"] == result["status"]
        and outcome["revision"] == head == result.get("revision", head)
        and type(result["attempt"]) is int
        and result["delivery_id"] == saved["delivery_id"]
        and all(
            result.get(k) == saved["latest"].get(k)
            for k in (
                "attempt",
                "outcome",
                "approved_scope",
                "approval_digest",
                "obligations",
                "execution_policy",
                "delivery_base",
                "reviewed_revision",
                "strategy",
                "execution_mode",
                "event_digest",
                "event_cutoff",
            )
        ),
        "producer disagrees with recorded exit, delivery or checkout",
    )
    exports = top / ".feature-flow/state/exports" / saved["delivery_id"] / str(saved["latest"]["attempt"])
    require(
        all(retro.get(k) == result[k] for k in ("feature", "status", "delivery_id", "attempt", "outcome"))
        and type(retro.get("attempt")) is int
        and retro.get("revision") == head
        and json.loads((exports / "retro.json").read_text()) == retro
        and (results / "retro.md").read_bytes() == (exports / "retro.md").read_bytes(),
        "strict Retro disagrees with the producer",
    )
    return result


def require_plan(plan, draft, digest, baseline):
    """Read the same command document and effective dependencies as the pinned conductor."""
    require(
        plan["exit_code"] == 10
        and plan["status"] == "approval_required"
        and plan["strategy"] == "planned"
        and plan["attempt"] == 1
        and plan["reviewed_revision"] == baseline == plan["outcome"]["revision"]
        and re.fullmatch("[a-f0-9]{64}", digest or "")
        and plan["approval_digest"] == digest,
        "an independently reviewed plan digest at the original baseline is required",
    )
    policy = plan["obligations"]
    doc = commands.read(draft / "commands.md")
    ids = doc.value("Acceptance criteria").replace(",", " ").split()
    suite = draft / "acceptance"
    require(
        not suite.is_symlink()
        and (not suite.exists() or (suite.is_dir() and not any(suite.iterdir())))
        and policy.get("existing_criteria") == []
        and not doc.value("Acceptance existing").strip(),
        "all five criteria require a new independent acceptance suite",
    )
    require(
        policy.get("route") == "careful"
        and policy.get("base_gate") is True
        and policy.get("gate_full") is True
        and policy.get("reviewers") == 2
        and policy["tickets_per_session"] == 1
        and policy["lanes"] == 1
        and policy["test_evidence"] == "required"
        and policy["whole_delivery_review"] is True
        and policy["acceptance"] is True
        and not policy["parked"]
        and not doc.errors
        and doc.value("Acceptance").strip() == RUNNER
        and len(ids) == len(CRITERIA)
        and set(ids) == CRITERIA
        and policy["criteria"] == ids,
        "review the pilot acceptance runner, five criteria and execution settings",
    )
    files = tickets.ticket_files(tickets.ticket_folder(draft))
    graph = tickets.Graph(files)
    require(
        len(files) == len(graph.order) == 3
        and not graph.dup
        and [graph.lab[n] for n in graph.order] == plan["approved_scope"]
        and all(graph.stat[n] == "open" for n in graph.order),
        "expected three open tickets matching the approved inventory",
    )
    require(graph.order == [1, 2, 3], "expected tickets 01, 02 and 03")
    first, second, third = graph.order
    body = Path(graph.path[third]).read_text()
    paths = graph.touches.get(third, [])
    require(
        len(re.findall(r"(?im)^\s*Touches\s*:", body)) == 1
        and INTEGRATION_TEST in paths
        and set(paths) <= set(INTEGRATION_PATHS),
        "ticket 03 must be tests only with the integration test and optional proof helpers",
    )
    require(
        not graph.blk[first]
        and set(graph.blk[second]) == {first}
        and second in graph.blk[third]
        and set(graph.blk[third]) <= {first, second},
        "expected a dependency chain through all three tickets",
    )


def require_handoff(result, baseline):
    """Only clean ticket and time handoffs may seed another driver session."""
    require(
        result["status"] == "paused"
        and result["exit_code"] in (14, 15)
        and result["strategy"] == "planned"
        and result["delivery_base"] == baseline
        and result["attempt"] >= 2
        and result["outcome"]["delivery_accepted"] is False
        and result["outcome"]["review"] != "blocked",
        "resume requires a time or ticket handoff for this baseline",
    )


def require_execution(result, previous, baseline):
    require(result["exit_code"] in (0, 14, 15), "execution stopped for operator review")
    require(
        result["strategy"] == "planned"
        and result["delivery_base"] == baseline
        and result["attempt"] == previous["attempt"] + 1
        and all(
            result[k] == previous[k]
            for k in (
                "delivery_id",
                "reviewed_revision",
                "approval_digest",
                "approved_scope",
                "obligations",
                "execution_policy",
            )
        ),
        "execution diverged from the previous approved attempt",
    )
    if result["exit_code"] != 0:
        require_handoff(result, baseline)
        return
    outcome = result["outcome"]
    require(
        result["status"] == "completed"
        and result["feature_accepted"] is True
        and outcome["delivery_accepted"] is True
        and outcome["execution_completed"] is True
        and outcome["verification"] == outcome["acceptance"] == "passed"
        and outcome["review"] == "approved",
        "execution did not accept the complete delivery",
    )
