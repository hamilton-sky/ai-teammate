"""Fixed-scope Baatra decisions using disposable drafts and the installed Feature Flow parser."""

import json
import tempfile
import unittest
from pathlib import Path

from checkpoint import FEATURE
from evidence import (
    CRITERIA,
    RUNNER,
    read_result,
    require_execution,
    require_handoff,
    require_plan,
)
from feature_flow.commands import delivery

BASE = "a" * 40
HEAD = "b" * 40
DIGEST = "c" * 64


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.draft = self.top / ".feature-flow/state/draft" / FEATURE
        self.tasks = self.draft / "tasks"
        self.tasks.mkdir(parents=True)
        for number, deps in (("01", "-"), ("02", "01"), ("03", "01, 02")):
            self.ticket(number, deps)
        self.config = self.draft / "commands.md"
        self.config.write_text(
            f"Acceptance: `{RUNNER}`\nAcceptance criteria: {', '.join(sorted(CRITERIA))}\n"
        )
        self.plan = {
            "feature": FEATURE,
            "strategy": "planned",
            "execution_mode": "ci",
            "operation": "run",
            "approval_digest": DIGEST,
            "approved_scope": ["01", "02", "03"],
            "reviewed_revision": BASE,
            "execution_policy": {"launcher": "claude"},
            "exit_code": 10,
            "status": "approval_required",
            "outcome": {
                "revision": BASE,
                "exit_code": 10,
                "status": "approval_required",
                "delivery_accepted": False,
            },
            "obligations": {
                "route": "careful",
                "reviewers": 2,
                "base_gate": True,
                "gate_full": True,
                "existing_criteria": [],
                "criteria": sorted(CRITERIA),
                "lanes": 1,
                "tickets_per_session": 1,
                "parked": [],
                "acceptance": True,
                "whole_delivery_review": True,
                "test_evidence": "required",
            },
        }
        delivery.record(self.top, self.plan)
        self.paused = dict(
            self.plan,
            attempt=2,
            status="paused",
            exit_code=15,
            revision=HEAD,
            delivery_base=BASE,
            outcome={
                "status": "paused",
                "exit_code": 15,
                "revision": HEAD,
                "delivery_accepted": False,
                "review": "pending",
            },
        )

    def ticket(self, number, deps):
        touches = "web/test/clear-filters-integration.test.mjs" if number == "03" else "web/src/App.tsx"
        (self.tasks / f"{number}-work.md").write_text(f"# Work\nStatus: open\nBlocked by: {deps}\nTouches: {touches}\n")

    def test_third_ticket_cannot_own_production_or_unlisted_paths(self):
        path = self.tasks / "03-work.md"
        original = path.read_text()
        path.write_text(original.rstrip() + ", web/test/proof-lib.mjs, web/test/stale-proof.mjs\n")
        self.approve()
        for extra in (", web/src/App.tsx", ", web/test/other.mjs", "\nTouches: web/src/App.tsx", ", web/test/../src/App.tsx"):
            path.write_text(original.rstrip() + extra + "\n")
            with self.subTest(extra=extra), self.assertRaisesRegex(SystemExit, "tests only"):
                self.approve()
        path.write_text(original.replace("clear-filters-integration.test.mjs", "proof-lib.mjs"))
        with self.assertRaisesRegex(SystemExit, "tests only"):
            self.approve()

    def approve(self):
        require_plan(self.plan, self.draft, DIGEST, BASE)

    def test_independent_or_missing_tickets_do_not_qualify(self):
        self.approve()
        self.ticket("03", "02")
        self.approve()
        for deps in ("-", "01", "02, 03"):
            self.ticket("03", deps)
            with self.subTest(deps=deps), self.assertRaises(SystemExit):
                self.approve()
        (self.tasks / "03-work.md").unlink()
        self.plan["approved_scope"].pop()
        with self.assertRaises(SystemExit):
            self.approve()

    def test_approval_requires_careful_and_new_independent_criteria(self):
        from unittest.mock import patch

        policy = self.plan["obligations"]
        for key, value in (
            ("route", "feature"),
            ("base_gate", False),
            ("gate_full", False),
            ("reviewers", 1),
            ("existing_criteria", ["idle-reset"]),
        ):
            with self.subTest(key=key), patch.dict(policy, {key: value}), self.assertRaises(SystemExit):
                self.approve()
        suite = self.draft / "acceptance"
        suite.mkdir()
        self.approve()
        runner = suite / "run.mjs"
        runner.write_text("// prefilled")
        with self.assertRaises(SystemExit):
            self.approve()
        runner.unlink()
        with self.config.open("a") as file:
            file.write("Acceptance existing: idle-reset\n")
        with self.assertRaises(SystemExit):
            self.approve()

    def test_wrong_digest_runner_or_criteria_cannot_be_approved(self):
        with self.assertRaises(SystemExit):
            require_plan(self.plan, self.draft, "d" * 64, BASE)
        original = self.config.read_text()
        for changed in (
            original.replace(RUNNER, "node other.mjs"),
            original.replace("idle-reset", "extra"),
            original.rstrip() + ", latest-search",
            original.rstrip() + ", extra",
        ):
            self.config.write_text(changed)
            with self.subTest(changed=changed), self.assertRaises(SystemExit):
                self.approve()

    def test_only_matching_handoffs_continue(self):
        require_execution(self.paused, self.plan, BASE)
        require_handoff(dict(self.paused, exit_code=14), BASE)
        for change in ({"exit_code": 0}, {"exit_code": 13}, {"status": "blocked"}, {"delivery_base": HEAD}):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                require_handoff(dict(self.paused, **change), BASE)
        for change in (
            {"attempt": 4},
            {"delivery_id": "f" * 32},
            {"approval_digest": "e" * 64},
            {"approved_scope": ["01"]},
            {"execution_policy": {}},
        ):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                require_execution(dict(self.paused, **change), self.plan, BASE)

    def test_completion_needs_current_accepted_review_and_checks(self):
        outcome = {
            "status": "completed",
            "exit_code": 0,
            "revision": HEAD,
            "delivery_accepted": True,
            "execution_completed": True,
            "verification": "passed",
            "acceptance": "passed",
            "review": "approved",
        }
        final = dict(
            self.paused, attempt=3, status="completed", exit_code=0, feature_accepted=True, outcome=outcome
        )
        require_execution(final, self.paused, BASE)
        with self.assertRaises(SystemExit):
            require_handoff(final, BASE)
        for field in ("acceptance", "review", "verification"):
            with self.subTest(field=field), self.assertRaises(SystemExit):
                require_execution(dict(final, outcome=dict(outcome, **{field: "pending"})), self.paused, BASE)

    def test_strict_retro_and_original_exit_must_reconcile_with_saved_delivery(self):
        results = self.top / "private"
        results.mkdir()
        report = dict(self.plan, revision=BASE)
        files = {
            "result.json": json.dumps(self.plan),
            "result.json.exit": "10",
            "retro.json": json.dumps(report),
            "retro.json.exit": "0",
            "retro.md": "# Test Retro\n",
            "retro.md.exit": "0",
        }
        for name, text in files.items():
            (results / name).write_text(text)
        exports = self.top / ".feature-flow/state/exports" / self.plan["delivery_id"] / "1"
        exports.mkdir(parents=True)
        for name in ("retro.json", "retro.md"):
            (exports / name).write_text(files[name])
        self.assertEqual(read_result(results, BASE, self.top), self.plan)
        for name, text in (
            ("retro.json.exit", "2"),
            ("retro.md.exit", "2"),
            ("retro.md", ""),
            ("retro.md", "# Stale Retro\n"),
            ("result.json.exit", "0"),
            ("retro.json", json.dumps(dict(report, attempt=2))),
            ("retro.json", json.dumps(dict(report, delivery_id="d" * 32))),
            ("retro.json", json.dumps(dict(report, outcome={}))),
            ("result.json", json.dumps(dict(self.plan, approval_digest="d" * 64))),
        ):
            (results / name).write_text(text)
            with self.subTest(name=name), self.assertRaises(SystemExit):
                read_result(results, BASE, self.top)
            (results / name).write_text(files[name])
        with self.assertRaises(SystemExit):
            read_result(results, HEAD, self.top)
