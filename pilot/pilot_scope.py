"""Closed assessment inventory for the supervised Baatra pilot."""

import re
from pathlib import Path

PLAN = "plans/discovery-clear-filters-v2/"
ACCEPTANCE = PLAN + "acceptance/run.mjs"
INTEGRATION_TEST = "web/test/clear-filters-integration.test.mjs"
INTEGRATION_PATHS = (INTEGRATION_TEST, "web/test/stale-proof.mjs", "web/test/proof-lib.mjs")
ROUTING_SCOPE = (
    "web/src/App.tsx",
    "web/src/Results.tsx",
    "web/src/discovery-api.ts",
    "web/src/styles.css",
    "web/test/filters.test.mjs",
    "web/test/results.test.mjs",
    "web/test/clear-filters.test.mjs",
    "web/test/clear-filters-a11y.test.mjs",
    *INTEGRATION_PATHS,
    "web/test/prove-red.mjs",
    PLAN + "spec.md",
    PLAN + "commands.md",
    PLAN + "map.md",
    PLAN + "learnings.md",
    PLAN + "tasks/01-clear-filters-state-and-query.md",
    PLAN + "tasks/02-accessible-clear-control.md",
    PLAN + "tasks/03-stale-responses-browser-integration.md",
    PLAN + "acceptance/acceptance_criteria.test.mjs",
    PLAN + "acceptance/edge_cases.test.mjs",
    PLAN + "acceptance/harness.mjs",
    ACCEPTANCE,
)
READ_ONLY = {".github/ai-teammate/commands.md", "plans/discovery/verify.mjs"}


def checked_task():
    task = Path(__file__).with_name("task.md").read_text()
    declared = [
        line.removeprefix("Scope: ")
        for line in task.splitlines()
        if line.startswith("Scope: ")
    ]
    allowed = set(ROUTING_SCOPE)
    if len(allowed) != len(ROUTING_SCOPE) or sorted(declared) != sorted(ROUTING_SCOPE):
        raise SystemExit(
            f"Pilot scope mismatch or duplicate: {sorted(allowed ^ set(declared))}"
        )
    paths = set(re.findall(r"[\w.*?/-]+/[\w.*?/-]+\.[\w-]+", task))
    unexpected = paths - allowed - READ_ONLY
    if unexpected or task.count("Acceptance: node " + ACCEPTANCE) != 1:
        raise SystemExit(
            f"Pilot scope conflict or missing acceptance command: {sorted(unexpected)}"
        )
    if "Ticket 03 is tests only." not in task or not set(INTEGRATION_PATHS) <= allowed:
        raise SystemExit("Pilot scope missing ticket 03 tests-only policy")
    return task
