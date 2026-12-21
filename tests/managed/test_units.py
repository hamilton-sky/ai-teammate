"""Fast unit tests for the connector's own checks. No engine, network or secrets."""

import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from managed import checkpoint, ci, contract, lineage, policy, steps
from managed.contract import ContractError

HEAD = "a" * 40
DIGEST = "d" * 64


def result(**changes):
    value = {
        "schema_version": 1, "feature": "widget", "status": "completed", "exit_code": 0,
        "execution_mode": "ci", "attempt": 3, "delivery_id": "e465adf635d5497593c942896df8a30b",
        "strategy": "planned", "feature_accepted": True, "revision": HEAD, "approval_digest": DIGEST,
        "approved_scope": ["01", "02"],
        "outcome": {"status": "completed", "exit_code": 0, "revision": HEAD, "delivery_accepted": True,
                    "execution_completed": True, "verification": "passed", "review": "approved",
                    "acceptance": "not_applicable", "scoped_success": None},
    }
    for key, val in changes.items():
        if key.startswith("outcome_"):
            value["outcome"][key[8:]] = val
        else:
            value[key] = val
    return value


def checked(value, process_exit=None):
    process_exit = value["exit_code"] if process_exit is None else process_exit
    return contract.check(value, process_exit=process_exit, feature="widget", head=HEAD)


class Contract(unittest.TestCase):
    def test_clean_success(self):
        self.assertEqual(contract.classify(checked(result())), contract.COMPLETE)

    def test_success_without_acceptance_stops(self):
        for key, bad in (("feature_accepted", False), ("outcome_delivery_accepted", None),
                         ("outcome_review", "pending"), ("outcome_verification", "incomplete")):
            with self.subTest(key):
                self.assertEqual(contract.classify(checked(result(**{key: bad}))), contract.STOP)

    def test_quick_and_preview(self):
        quick = result(strategy="direct", feature_accepted=None, outcome_scoped_success=True,
                       outcome_delivery_accepted=None)
        self.assertEqual(contract.classify(checked(quick)), contract.QUICK)
        unscoped = result(strategy="direct", outcome_scoped_success=None)
        self.assertEqual(contract.classify(checked(unscoped)), contract.STOP)
        preview = result(status="preview", outcome_status="preview")
        self.assertEqual(contract.classify(checked(preview)), contract.PREVIEW)

    def test_approval_versus_clarification(self):
        approval = result(status="approval_required", exit_code=10, outcome_status="approval_required",
                          outcome_exit_code=10)
        self.assertEqual(contract.classify(checked(approval)), contract.APPROVAL)
        no_digest = copy.deepcopy(approval)
        no_digest["approval_digest"] = None
        self.assertEqual(contract.classify(checked(no_digest)), contract.STOP)
        question = result(status="clarification_required", exit_code=10, outcome_status="clarification_required",
                          outcome_exit_code=10)
        self.assertEqual(contract.classify(checked(question)), contract.CLARIFY)

    def test_handoffs(self):
        for code in (14, 15):
            paused = result(status="paused", exit_code=code, outcome_status="paused", outcome_exit_code=code,
                            outcome_delivery_accepted=False, outcome_review="pending")
            self.assertEqual(contract.classify(checked(paused)), contract.HANDOFF)
            blocked = copy.deepcopy(paused)
            blocked["outcome"]["review"] = "blocked"
            self.assertEqual(contract.classify(checked(blocked)), contract.STOP)

    def test_every_other_exit_stops(self):
        for code in (11, 12, 13, 16, 17, 18, 19, 1, 2, 137):
            value = result(status="blocked", exit_code=code, outcome_status="blocked", outcome_exit_code=code)
            self.assertEqual(contract.classify(checked(value)), contract.STOP, code)

    def test_exit_mismatch_is_contradictory(self):
        with self.assertRaises(ContractError):
            checked(result(), process_exit=1)
        with self.assertRaises(ContractError):
            checked(result(outcome_exit_code=12))
        with self.assertRaises(ContractError):
            checked(result(outcome_status="blocked"))

    def test_wrong_revision_feature_or_mode(self):
        for changes in ({"outcome_revision": "b" * 40}, {"revision": "b" * 40}, {"feature": "other"},
                        {"execution_mode": "local"}, {"schema_version": 2}, {"attempt": "3"}):
            with self.subTest(changes), self.assertRaises(ContractError):
                checked(result(**changes))

    def test_bad_json_and_interruption(self):
        for raw in (b"", b"not json", b"[]", b'{"a": 1, "a": 2}', b"\xff\xfe", b'{"feature": "widget"'):
            with self.subTest(raw), self.assertRaises(ContractError):
                contract.parse(raw)
        with self.assertRaises(ContractError):  # a killed producer leaves a partial object
            checked(contract.parse(b'{"feature": "widget"}'), process_exit=-9)

    def test_all_seventeen_phases_are_mapped_to_evidence(self):
        self.assertEqual(sorted(contract.PHASES), list(range(1, 18)))
        for number, (name, source) in contract.PHASES.items():
            self.assertTrue(name and ("producer:" in source or "controller:" in source), number)


class Policy(unittest.TestCase):
    def good(self, **changes):
        raw = {"repository": "owner/target", "checks": ["CI"], "paths": ["src/*"]}
        raw.update(changes)
        return raw

    def test_valid_policy_gets_safe_engine_defaults(self):
        value = policy.validate(self.good(), "owner", "target")
        self.assertEqual(value["engine"]["SKYWRIGHTS_UNATTENDED"], "1")
        self.assertFalse(any(k.startswith("FLOW_") for k in value["engine"]))
        self.assertFalse(value["quick_publication"])
        self.assertEqual(value["base"], "main")

    def test_malicious_policies(self):
        cases = {
            "other repo": {"repository": "evil/target"},
            "unknown key": {"ready": True},
            "no checks": {"checks": []},
            "check injection": {"checks": ["CI\n::set-output"]},
            "workflow paths": {"paths": [".github/workflows/*"]},
            "engine state": {"paths": [".skywrights/state/*"]},
            "old engine state": {"paths": [".feature-flow/state/*"]},
            "old flow key": {"flow": {}},
            "traversal": {"paths": ["src/../../etc"]},
            "everything": {"paths": ["**"]},
            "absolute": {"paths": ["/etc/passwd"]},
            "leading wildcard": {"paths": ["*/.github/x"]},
            "repair auto": {"engine": {"SKYWRIGHTS_ON_REPAIR": "auto"}},
            "ask anyone": {"engine": {"SKYWRIGHTS_ON_ASK_USER": "agent"}},
            "old name": {"engine": {"FLOW_ON_ASK_USER": "po"}},
            "unattended off": {"engine": {"SKYWRIGHTS_UNATTENDED": "0"}},
            "zero sessions": {"max_sessions": 0},
            "too many sessions": {"max_sessions": 9},
            "sessions string": {"max_sessions": "4"},
            "auto publish string": {"auto_publish": "yes"},
            "replan is gone": {"engine": {"FLOW_ON_REPLAN": "stop"}},
            "unknown setting": {"engine": {"SKYWRIGHTS_TRUST": "x"}},
            "lanes are gone": {"engine": {"FLOW_LANES": "1"}},
            "tickets per session are gone": {"engine": {"FLOW_TICKETS_PER_SESSION": "1"}},
            "base traversal": {"base": "main..x"},
            "quick string": {"quick_publication": "yes"},
            "wait": {"wait_minutes": 0},
            "pr overlap": {"pr_checks": ["CI"]},
            "node": {"node": "latest"},
        }
        for label, changes in cases.items():
            with self.subTest(label), self.assertRaises(ContractError):
                policy.validate(self.good(**changes), "owner", "target")

    def test_unattended_choices_are_opt_in(self):
        value = policy.validate(self.good(), "owner", "target")
        self.assertEqual((value["engine"]["SKYWRIGHTS_ON_ASK_USER"], value["engine"]["SKYWRIGHTS_ON_REPAIR"]),
                         ("stop", "stop"))
        self.assertEqual((value["max_sessions"], value["auto_publish"]), (4, False))
        trusted = policy.validate(self.good(engine={"SKYWRIGHTS_ON_ASK_USER": "po", "SKYWRIGHTS_ON_REPAIR": "allow"},
                                            max_sessions=8, auto_publish=True), "owner", "target")
        self.assertEqual((trusted["engine"]["SKYWRIGHTS_ON_ASK_USER"], trusted["engine"]["SKYWRIGHTS_ON_REPAIR"]),
                         ("po", "allow"))
        self.assertEqual((trusted["max_sessions"], trusted["auto_publish"]), (8, True))

    def test_old_engine_settings_on_the_runner_are_refused(self):
        policy.require_no_legacy_settings({"PATH": "/bin", "SKYWRIGHTS_HOME": "/x"})
        for name in ("FLOW_LANES", "FEATURE_FLOW_HOME"):
            with self.subTest(name), self.assertRaises(ContractError):
                policy.require_no_legacy_settings({name: "1"})

    def test_policy_file_must_match_the_repository_name(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "target.json").write_text(json.dumps(self.good()))
            self.assertEqual(policy.load("owner", "target", folder)["repository"], "owner/target")
            for name in ("../target", "missing", "a/b", ""):
                with self.subTest(name), self.assertRaises(ContractError):
                    policy.load("owner", name, folder)

    def test_path_matching_never_allows_forbidden_locations(self):
        patterns = ["src/*", "docs/*"]
        self.assertTrue(policy.allowed("src/a/b.ts", patterns))
        for path in (".github/workflows/ci.yml", "src/../.github/x", "src/.github/workflows/x.yml",
                     ".skywrights/state/x", ".feature-flow/state/x", "README.md", ".gitmodules"):
            self.assertFalse(policy.allowed(path, patterns), path)


def saved(**changes):
    value = lineage.manifest(
        run="11", prior="10", controller="c" * 40, repository="owner/target", feature="widget", base="main",
        baseline=HEAD, head="b" * 40, operation="plan", task="Task", engine={"version": "1", "sha256": "x"},
        decision=contract.APPROVAL, result={"approval_digest": DIGEST, "attempt": 1, "delivery_id": "e" * 32},
        clean=True)
    value.update(changes)
    return value


class Lineage(unittest.TestCase):
    common = dict(prior_run="11", controller="c" * 40, repository="owner/target", feature="widget",
                  engine={"version": "1", "sha256": "x"})

    def test_inputs_per_operation(self):
        lineage.require_inputs("plan", "", "", "")
        lineage.require_inputs("approve", "11", DIGEST, "")
        lineage.require_inputs("resume", "11", "", "")
        lineage.require_inputs("publish", "11", DIGEST, "x y z")
        for args in (("plan", "11", "", ""), ("approve", "11", "abc", ""), ("approve", "", DIGEST, ""),
                     ("resume", "11", DIGEST, ""), ("publish", "11", DIGEST, ""), ("deploy", "11", "", ""),
                     ("approve", "11 ; rm", DIGEST, "")):
            with self.subTest(args), self.assertRaises(ContractError):
                lineage.require_inputs(*args)

    def test_approve_continues_the_plan_with_its_digest(self):
        lineage.require_continuation(saved(), operation="approve", approval=DIGEST, **self.common)
        with self.assertRaises(ContractError):
            lineage.require_continuation(saved(), operation="approve", approval="0" * 64, **self.common)

    def test_rejects_stale_cross_repository_and_unrelated_checkpoints(self):
        cases = {
            "other run": saved(run="9"),
            "other controller": saved(controller="d" * 40),
            "other repository": saved(repository="owner/other"),
            "other feature": saved(feature="other"),
            "other engine": saved(engine={"version": "2", "sha256": "x"}),
            "dirty": saved(clean=False),
            "incomplete": saved(head=None),
            "stopped": saved(decision=contract.STOP),
            "schema": saved(schema=2),
        }
        for label, value in cases.items():
            with self.subTest(label), self.assertRaises(ContractError):
                lineage.require_continuation(value, operation="approve", approval=DIGEST, **self.common)

    def test_transitions(self):
        ok = [("resume", "approve", contract.HANDOFF), ("resume", "resume", contract.HANDOFF),
              ("publish", "approve", contract.COMPLETE), ("publish", "resume", contract.COMPLETE)]
        for operation, previous, decision in ok:
            lineage.require_continuation(saved(operation=previous, decision=decision), operation=operation,
                                         approval=DIGEST if operation == "publish" else None, **self.common)
        bad = [("resume", "plan", contract.APPROVAL), ("resume", "resume", contract.COMPLETE),
               ("approve", "approve", contract.HANDOFF), ("publish", "plan", contract.QUICK),
               ("publish", "resume", contract.HANDOFF), ("publish", "approve", contract.STOP)]
        for operation, previous, decision in bad:
            with self.subTest((operation, previous, decision)), self.assertRaises(ContractError):
                lineage.require_continuation(saved(operation=previous, decision=decision), operation=operation,
                                             approval=DIGEST, **self.common)
        lineage.require_continuation(saved(decision=contract.QUICK), operation="publish", approval="",
                                     quick_publication=True, **self.common)

    def runs(self, *specs):
        return [{"id": i, "run_number": i, "display_title": lineage.title(op, "owner/target", "widget"),
                 "head_sha": "c" * 40, "actor": {"login": "owner"}, "conclusion": c, "run_attempt": 1}
                for i, op, c in specs]

    def test_only_the_newest_successful_run_continues(self):
        latest = dict(current_run="99", repository="owner/target", feature="widget", controller="c" * 40,
                      owner="owner")
        runs = self.runs((10, "plan", "success"), (11, "approve", "success"))
        lineage.require_latest(runs, prior_run="11", **latest)
        for prior, runs_ in (("10", runs), ("11", runs + self.runs((12, "resume", "failure"))),
                             ("11", self.runs((10, "plan", "success"), (11, "approve", "failure")))):
            with self.subTest(prior), self.assertRaises(ContractError):
                lineage.require_latest(runs_, prior_run=prior, **latest)
        other = self.runs((10, "plan", "success"))
        other[0]["display_title"] = lineage.title("plan", "owner/other", "widget")
        with self.assertRaises(ContractError):
            lineage.require_latest(other, prior_run="10", **latest)


class CI(unittest.TestCase):
    def run_(self, **changes):
        value = {"name": "CI", "head_sha": HEAD, "head_branch": "ai/widget", "event": "push", "status": "completed",
                 "conclusion": "success", "run_attempt": 1, "created_at": "1", "id": 1,
                 "repository": {"full_name": "owner/target"}}
        value.update(changes)
        return value

    def state(self, runs, required=("CI",)):
        return ci.evaluate(runs, required=list(required), repository="owner/target", branch="ai/widget",
                           sha=HEAD)[0]

    def test_only_success_counts(self):
        self.assertEqual(self.state([self.run_()]), ci.VERIFIED)
        for conclusion in ("skipped", "neutral", "cancelled", "timed_out", "stale", "action_required", "failure",
                           None):
            self.assertEqual(self.state([self.run_(conclusion=conclusion)]), ci.FAILED, conclusion)

    def test_unrelated_runs_do_not_count(self):
        for changes in ({"head_sha": "b" * 40}, {"head_branch": "main"}, {"event": "pull_request"},
                        {"repository": {"full_name": "fork/target"}}, {"name": "Other"}):
            self.assertEqual(self.state([self.run_(**changes)]), ci.PENDING, changes)

    def test_missing_running_and_latest_attempt(self):
        self.assertEqual(self.state([]), ci.PENDING)
        self.assertEqual(self.state([self.run_(status="in_progress", conclusion=None)]), ci.PENDING)
        self.assertEqual(self.state([self.run_()], required=("CI", "Lint")), ci.PENDING)
        rerun = [self.run_(conclusion="failure"), self.run_(id=2, run_attempt=2)]
        self.assertEqual(self.state(rerun), ci.VERIFIED)
        rerun = [self.run_(), self.run_(id=2, run_attempt=2, conclusion="cancelled")]
        self.assertEqual(self.state(rerun), ci.FAILED)

    def test_wait_reports_pending_at_the_deadline(self):
        ticks = iter(range(0, 10000, 30))
        state, _ = ci.wait(lambda: [], required=["CI"], repository="owner/target", branch="ai/widget", sha=HEAD,
                           minutes=1, clock=lambda: next(ticks), sleep=lambda s: None)
        self.assertEqual(state, ci.PENDING)


@unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"), "age 1.4 is required")
class Checkpoint(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        key = subprocess.run(["age-keygen"], capture_output=True, text=True, check=True).stdout
        self.key = key
        self.recipient = next(l.split(": ")[1] for l in key.splitlines() if l.startswith("# public key: "))
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", "-b", "ai/widget", str(self.repo)], check=True)
        (self.repo / "f").write_text("x\n")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "x"], cwd=self.repo,
                       check=True)
        self.head = checkpoint.git(self.repo, "rev-parse", "HEAD")
        state = self.repo / ".skywrights" / "state"
        state.mkdir(parents=True)
        (state / ".gitignore").write_text("*\n")
        (state / "log").write_text("log\n")
        (state / "latest").hardlink_to(state / "log")
        self.evidence = self.tmp / "private"
        self.evidence.mkdir()
        self.manifest = saved(head=self.head, baseline=self.head)

    def sealed(self):
        archive = self.tmp / "c.age"
        checkpoint.seal(target=self.repo, evidence=self.evidence, manifest=self.manifest, recipient=self.recipient,
                        archive=archive)
        return archive

    def test_round_trip_with_hard_links(self):
        archive = self.sealed()
        opened = checkpoint.open_archive(archive=archive, identity=self.key, into=self.tmp / "out")
        self.assertEqual(opened["head"], self.head)
        fresh = self.tmp / "fresh"
        subprocess.run(["git", "init", "-q", str(fresh)], check=True)
        checkpoint.restore_history(unpacked=self.tmp / "out", target=fresh, saved=opened, branch="ai/widget")
        self.assertEqual(checkpoint.git(fresh, "rev-parse", "HEAD"), self.head)
        self.assertEqual((fresh / ".skywrights/state/latest").read_text(), "log\n")

    def test_tampered_ciphertext_and_wrong_key(self):
        archive = self.sealed()
        data = bytearray(archive.read_bytes())
        data[-20] ^= 1
        archive.write_bytes(bytes(data))
        with self.assertRaises(ContractError):
            checkpoint.open_archive(archive=archive, identity=self.key, into=self.tmp / "a")
        other = subprocess.run(["age-keygen"], capture_output=True, text=True, check=True).stdout
        with self.assertRaises(ContractError):
            checkpoint.open_archive(archive=self.sealed(), identity=other, into=self.tmp / "b")

    def test_unexpected_entries_are_refused(self):
        import tarfile
        plain = self.tmp / "evil.tar.gz"
        (self.tmp / "payload").write_text("x")
        with tarfile.open(plain, "w:gz") as tar:
            tar.add(self.tmp / "payload", arcname="private/../../escape")
        archive = self.tmp / "evil.age"
        subprocess.run(["age", "-r", self.recipient, "-o", str(archive), str(plain)], check=True)
        with self.assertRaises(ContractError):
            checkpoint.open_archive(archive=archive, identity=self.key, into=self.tmp / "c")
        self.assertFalse((self.tmp.parent / "escape").exists())

    def test_head_mismatch_and_pilot_recipient(self):
        archive = self.sealed()
        opened = checkpoint.open_archive(archive=archive, identity=self.key, into=self.tmp / "out")
        opened["head"] = "f" * 40
        fresh = self.tmp / "fresh"
        subprocess.run(["git", "init", "-q", str(fresh)], check=True)
        with self.assertRaises(ContractError):
            checkpoint.restore_history(unpacked=self.tmp / "out", target=fresh, saved=opened, branch="ai/widget")
        pilot = checkpoint.PILOT_RECIPIENT.read_text().strip()
        with self.assertRaises(ContractError):
            checkpoint.check_recipient(pilot)


if __name__ == "__main__":
    unittest.main()


class Unattended(unittest.TestCase):
    """Auto-resume limits and what is shown about decisions agents made alone."""

    class FakeJob:
        def __init__(self, sessions, deadline="", drive="60", max_sessions=4):
            self.sessions = sessions
            self.env = {"MANAGED_DEADLINE": deadline} if deadline else {}
            self.policy = {"max_sessions": max_sessions, "engine": {"SKYWRIGHTS_DRIVE_MINUTES": drive}}

    def test_another_session_needs_room_in_sessions_and_time(self):
        now = 1_000_000
        self.assertEqual(steps.more_time(self.FakeJob(1), lambda: now), "")
        self.assertIn("max_sessions", steps.more_time(self.FakeJob(4), lambda: now))
        self.assertIn("max_sessions", steps.more_time(self.FakeJob(1, max_sessions=1), lambda: now))
        fits = str(now + 70 * 60)
        self.assertEqual(steps.more_time(self.FakeJob(1, fits), lambda: now), "")
        self.assertIn("time", steps.more_time(self.FakeJob(1, str(now + 69 * 60)), lambda: now))
        self.assertEqual(steps.more_time(self.FakeJob(1, str(now + 25 * 60), drive="15"), lambda: now), "")
        with self.assertRaises(ContractError):
            steps.more_time(self.FakeJob(1, "soon"), lambda: now)

    def test_summary_counts_decisions_but_shows_no_text(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder) / "result.json"
            result.write_text(json.dumps({"status": "completed", "exit_code": 0, "attempt": 3}))
            (Path(folder) / "review.json").write_text(json.dumps({
                "assumptions": [{"ticket": "01-t", "question": "Secret question?", "answer": "Secret answer"},
                                {"ticket": "bad ticket`", "question": "q", "answer": "a"}],
                "repairs": [{"ticket": "02-t", "why": "Secret gap"}]}))
            text = steps.summary("complete", result, 3, "")
        self.assertIn("engine sessions in this job: `3`", text)
        self.assertIn("answered by the product owner: `2` (tickets 01-t)", text)
        self.assertIn("plan repairs: `1` (tickets 02-t)", text)
        for private in ("Secret", "bad ticket"):
            self.assertNotIn(private, text)

    def test_draft_note_lists_each_decision_once_marked(self):
        self.assertEqual(steps.decided_text({"assumptions": [], "repairs": []}), "")
        text = steps.decided_text({"assumptions": [{"ticket": "01-t", "question": "Red\nor blue?", "answer": "Blue"}],
                                   "repairs": [{"ticket": "02-t", "why": "missing check"}]})
        self.assertTrue(text.startswith(steps.DECIDED))
        self.assertIn('Ticket 01-t: asked "Red or blue?". Product owner: Blue', text)
        self.assertIn("Ticket 02-t: plan repaired. missing check", text)
