"""Exercise the real pinned launcher with synthetic replies and no live model calls."""

import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path

from feature_flow.commands import launch, routing, structured
from feature_flow.verify import execution, floorguard, proof

adapter = Path(__file__).with_name("adapter") / "claude"
bridge = runpy.run_path(str(adapter))
facts = {"route": "feature", "scope": ["web/src/App.tsx"], "risk": "normal", "reason": "Three tasks"}
answer = {"is_error": False, "result": "prose", "structured_output": facts, "usage": {"input_tokens": 5}}


def decode(raw):
    return structured.decode("flow-scout", raw)


class Routing(unittest.TestCase):
    def test_optional_null_is_absent_but_scope_is_never_silently_rewritten(self):
        initial = {**facts, "consult": "tester", "question": "Check approach?"}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            self.assertEqual(
                routing.assessment(decode(json.dumps({**answer, "structured_output": initial}))), initial
            )
            changed = {**facts, "scope": ["web/src/Results.tsx"], "question": None}
            output = decode(json.dumps({**answer, "structured_output": changed}))
            assessment = routing.assessment(output)
            self.assertNotIn("question", assessment)
            with self.assertRaises(ValueError):
                routing.reconcile(initial, assessment, directory)
        with self.assertRaises(ValueError):
            decode(json.dumps({**answer, "structured_output": {**initial, "question": None}}))

    def test_pilot_scope_is_stable_across_tester_consultation(self):
        runner = "plans/discovery-clear-filters-v2/acceptance/run.mjs"
        self.assertIn("Acceptance: node " + runner, adapter.parents[1].joinpath("task.md").read_text())
        scope = list(bridge["ROUTING_SCOPE"])
        self.assertEqual(scope.count(runner), 1)
        initial = {**facts, "scope": scope, "consult": "tester", "question": "How to prove?"}
        followup = {**facts, "scope": scope}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with self.assertRaises(ValueError):
                routing.reconcile({**initial, "scope": [p for p in scope if p != runner]}, followup, root)
            self.assertEqual(routing.reconcile(initial, followup, root)["route"], "careful")
            for changed in (scope[:-1], scope + ["web/src/Register.tsx"], scope + [".github/workflows/x.yml"]):
                with self.assertRaises(ValueError):
                    routing.reconcile(initial, {**followup, "scope": changed}, root)

    def test_nonrouting_scout_is_unchanged(self):
        args = ["--agent", "flow-scout", "--agents", "{}"]
        original = args.copy()
        bridge["explain_plan_contract"](args)
        self.assertEqual(args, original)

    def test_review_evidence_preserves_ticket_and_final_gates(self):
        from feature_flow.conductor.policy import review

        self.assertFalse(review.unmet("- scope: OK. I reviewed the changed paths."))
        self.assertTrue(review.unmet("- scope: OK. Files outside scope."))
        line = "- Acceptance run: 44px target NOT MET for ticket 02, not for this ticket."
        self.assertFalse(review.unmet(line, pending={"02"}))
        self.assertTrue(review.unmet(line))
        self.assertTrue(review.unmet("- Clear filters: NOT MET", pending={"02"}))

    def test_only_auto_route(self):
        from unittest.mock import patch

        with patch.dict(os.environ, FLOW_CLAUDE_STRUCTURED="1"):
            for prompt in (routing.ASSESS, "Read the code for a planner"):
                args = ["--agents", "{}"]
                structured.configure("flow-scout", {"prompt": prompt}, args)
                self.assertEqual("--json-schema" in args, prompt == routing.ASSESS)

    def test_unusable_or_ambiguous_replies_stop(self):
        for data in [
            None,
            "markdown",
            {},
            {**facts, "risk": "medium"},
            {**facts, "scope": "file"},
            {**facts, "consult": "user"},
            {**facts, "question": "missing owner"},
            {**facts, "route": "auto"},
            {**facts, "_required_route": "quick"},
        ]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                decode(json.dumps({**answer, "structured_output": data}))
        with self.assertRaises(ValueError):
            decode(json.dumps({**answer, "is_error": True}))
        with self.assertRaises(ValueError):
            decode('{"is_error":false,"is_error":true}')
        with self.assertRaises(ValueError):
            decode(json.dumps({"is_error": False, "result": json.dumps(facts)}))

    def test_named_agent_result_must_be_one_complete_assessment(self):
        def convert(text, **extra):
            return decode(
                json.dumps(
                    {"type": "result", "subtype": "success", "is_error": False, "result": text, **extra}
                )
            )

        raw = json.dumps(facts)
        fenced = "```json\n" + raw + "\n```"
        for text in (raw, fenced):
            self.assertEqual(json.loads(convert(text)), facts)
        for text in (
            "prefix" + fenced,
            fenced + "\nignored",
            raw + raw,
            raw[:-1] + ', "risk":"high"}',
            json.dumps({**facts, "consult": ["designer", "po"], "question": "Which?"}),
        ):
            with self.assertRaises(ValueError):
                convert(text)
        with self.assertRaises(ValueError):
            convert(raw, structured_output=None)

    def test_cli_passes_request_and_preserves_usage_and_consultation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "provider"
            fake.write_text("""#!/usr/bin/env python3
import sys, json, os
assert sys.stdin.read() == 'test request'
if '--json-schema' in sys.argv:
    assert 'plans/discovery-clear-filters-v2/acceptance/run.mjs' in sys.argv[sys.argv.index('--agents')+1]
    assert 'ONE string' in json.loads(sys.argv[sys.argv.index('--agents')+1])['flow-scout']['prompt']
    assert 'risk' in json.loads(sys.argv[sys.argv.index('--json-schema')+1])['required']
    print(os.environ['REPLY'])
else:
    print("unchanged")
""")
            fake.chmod(0o700)
            request = {**facts, "consult": "user", "question": "Which city?"}
            env = dict(
                os.environ,
                PILOT_CLAUDE=str(fake),
                PATH=str(adapter.parent) + os.pathsep + os.environ["PATH"],
                REPLY=json.dumps({**answer, "structured_output": request}),
            )
            from unittest.mock import patch

            args = ["claude", "-p", "--agent", "flow-scout", "--agents", "{}"]
            with patch.dict(os.environ, FLOW_CLAUDE_STRUCTURED="1", FLOW_PRIVATE_DIAGNOSTICS=tmp):
                structured.configure("flow-scout", {"prompt": routing.ASSESS}, args)
                done = subprocess.run(
                    args, env=env, input="test request", capture_output=True, text=True, check=True
                )
                reply = launch.Claude.reply(None, done, None)
                self.assertEqual(routing.assessment(reply), request)
                self.assertEqual(json.loads(done.stdout)["usage"], answer["usage"])
                env["REPLY"] = "invalid"
                bad = subprocess.run(
                    args, env=env, input="test request", capture_output=True, text=True, check=True
                )
                with self.assertRaises(ValueError):
                    launch.Claude.reply(None, bad, None)
                saved = [json.loads(path.read_text()) for path in Path(tmp).glob("response-*.json")]
                self.assertIn("invalid", [item["response"].strip() for item in saved])
                self.assertIn("routing", [item["reason"] for item in saved])
            normal = subprocess.check_output(
                ["claude", "--version"], env=env, input="test request", text=True
            )
            self.assertEqual(normal.strip(), "unchanged")

    def test_planner_keeps_delivery_acceptance_separate_and_proof_replayable(self):
        name = "feature-planner"
        definition = {name: {"prompt": "Plan", "model": "sonnet", "tools": ["Read", "Write"]}}
        args = ["--agents", json.dumps(definition), "--agent", name]
        bridge["explain_plan_contract"](args)
        changed = json.loads(args[1])
        prompt = changed[name].pop("prompt")
        self.assertEqual(changed[name], {"model": "sonnet", "tools": ["Read", "Write"]})
        self.assertIn("commands.md only", prompt)
        self.assertIn("verdict as the only place", prompt)
        invalid = {
            "body": "Summary\nPLAN: READY",
            "status": "done",
            "evidence": "draft",
            "engineering": [],
            "verdict": "PLAN: READY",
            "ask": "",
        }
        with self.assertRaisesRegex(ValueError, "ambiguous_body"):
            structured.render(invalid, "planner")
        # Only the bounded decoder may remove one exact duplicate.
        raw = json.dumps({"is_error": False, "structured_output": invalid})
        self.assertEqual(structured.decode("feature-planner", raw).count("PLAN: READY"), 1)
        invalid["body"] = "Summary\nPLAN: QUESTIONS"
        with self.assertRaisesRegex(ValueError, "ambiguous_body"):
            structured.decode(
                "feature-planner", json.dumps({"is_error": False, "structured_output": invalid})
            )
        self.assertIn("Do not repeat that runner in ticket headers or ticket checks", prompt)
        self.assertIn("failing test commit before implementation", prompt)
        self.assertIn("reproducible proof in Done when", prompt)
        self.assertIn("fail specifically on stale behavior", prompt)
        self.assertIn("separate disposable copy outside the repository", prompt)

    def test_proof_guidance_survives_independent_review_and_verification(self):
        for name in ("feature-planner", "plan-reviewer"):
            with self.subTest(name=name):
                original = {"prompt": "Original role", "tools": ["Read"], "model": "inherit"}
                args = ["--agent", name, "--agents", json.dumps({name: original})]
                bridge["explain_plan_contract"](args)
                role = json.loads(args[-1])[name]
                prompt = role.pop("prompt")
                self.assertEqual(role, {"tools": ["Read"], "model": "inherit"})
                self.assertTrue(prompt.startswith("Original role\n"))
                if name == "plan-reviewer":
                    self.assertIn("concrete correction", prompt)
                    self.assertIn("Stay read-only", prompt)
                    self.assertNotIn("final PLAN line", prompt)
                check = proof.Check("node web/test/prove-red.mjs 01", 0, ("RED-PROOF 01 OK",))
                self.assertEqual(proof.checks_in("## Done when\n" + prompt), [check])
                self.assertFalse(execution.problem(check.prints[0]))
                self.assertIn("git diff-tree --no-commit-id --name-only --no-renames -r", prompt)
                self.assertIn("assert the clear control count", prompt)
                self.assertIn("test(discovery-clear-filters-v2): 01 failing test", prompt)
                for path in ("web/test/prove-red.mjs", "web/test/stale-proof.mjs"):
                    self.assertIn(path, prompt)
                    self.assertTrue(floorguard.BUILT_IN.is_test(path))
                    self.assertFalse(Path(path).match("*.test.mjs"))

    def test_search_anchor_preserves_city_cleanup(self):
        cleanup = "return () => request.abort();"
        city = cleanup + "\n  }, [cityAttempt]);"
        search = cleanup + "\n  }, [city, category, q, openNow, key]);"
        source = city + "\n" + search
        anchor = bridge["SEARCH_CLEANUP"]
        self.assertEqual(source.count(cleanup), 2)
        self.assertEqual(source.count(anchor), 1)
        mutated = source.replace(anchor, anchor.removeprefix(cleanup))
        self.assertIn(city, mutated)
        self.assertEqual(mutated.count(cleanup), 1)

    def test_planner_gets_the_pinned_grouping_format(self):
        from feature_flow.plan.stories import grouping_problem

        for name in ("feature-planner", "flow-scout", "ticket-builder"):
            original = {"prompt": "Original role", "tools": ["Read"]}
            args = ["--agent", name, "--agents", json.dumps({name: original})]
            bridge["explain_plan_contract"](args)
            role = json.loads(args[-1])[name]
            if name != "feature-planner":
                self.assertEqual(role, original)
                continue
            self.assertEqual(role["tools"], original["tools"])
            self.assertTrue(role["prompt"].startswith("Original role\n"))
            from unittest.mock import patch

            with patch.dict(os.environ, FLOW_CLAUDE_STRUCTURED="1"):
                structured.configure(name, role, args)
            self.assertIn("Grouping: tickets ", role["prompt"])
            self.assertIn("Grouping: stories ", role["prompt"])
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp)
            tasks = draft / "tasks"
            tasks.mkdir()
            for number in ("01", "02"):
                (tasks / f"{number}-task.md").write_text("# Task\nStatus: open\n")
            spec = draft / "spec.md"
            for prefix in ("- Grouping: tickets. ", "Grouping: stories, ", "- Grouping: tickets "):
                spec.write_text(prefix + "Controls depend on state.")
                self.assertTrue(grouping_problem(draft))
            for prefix in ("Grouping: tickets ", "Grouping: tickets. ", "Grouping: tickets, not stories, because "):
                spec.write_text(prefix + "Controls depend on state.")
                self.assertEqual(grouping_problem(draft), "")

    def test_named_planner_contract_survives_missing_structured_field(self):
        text = "Findings\nSTATUS: done\nEVIDENCE: Draft saved\nPLAN: READY"
        response = {"type": "result", "subtype": "success", "is_error": False, "result": text}
        self.assertEqual(structured.decode("feature-planner", json.dumps(response)), text)
        with self.assertRaises(ValueError):
            structured.decode("feature-planner", json.dumps(dict(response, structured_output={})))
        with self.assertRaises(ValueError):
            structured.decode("flow-scout", json.dumps(response))
