"""Whole managed deliveries against the installed engine CLI in disposable Git projects.

Requires the pinned engine on PATH (see docs/managed.md#test-locally). Skipped otherwise.
"""

import json
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from managed import contract, engine, steps

from .fixtures import FEATURE, ci_run, World, git
from .harness import dispatch, reviewed_for

PROFILE = engine.load_profile()


def engine_available():
    path = shutil.which(PROFILE["executable"])
    if not path:
        return False
    out = subprocess.run([path, "--version"], capture_output=True, text=True).stdout.split()
    return out[-1:] == [PROFILE["version"]]


@unittest.skipUnless(engine_available() and shutil.which("age"), "pinned engine and age are required")
class PlannedDelivery(unittest.TestCase):
    def plan(self, world):
        run = dispatch(world, "plan", task="Build a synthetic widget")
        self.assertIsNone(run.error, run.error)
        self.assertEqual(run.decision, contract.APPROVAL)
        return run

    def deliver(self, world):
        plan = self.plan(world)
        digest = plan.producer()["approval_digest"]
        run = dispatch(world, "approve", prior=plan, approval=digest)
        self.assertIsNone(run.error, run.error)
        while run.decision == contract.HANDOFF:
            run = dispatch(world, "resume", prior=run)
            self.assertIsNone(run.error, run.error)
        self.assertEqual(run.decision, contract.COMPLETE)
        return plan, digest, run

    def test_multi_story_plan_handoffs_resume_and_draft_reuse(self):
        world = World(self, tickets=3)
        plan, digest, done = self.deliver(world)
        self.assertEqual(done.producer()["attempt"], 4, "approve + two resumes")
        world.gh(runs=[ci_run()])
        first = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done))
        self.assertIsNone(first.error, first.error)
        self.assertTrue(first.result["draft"].startswith("https://example.invalid/pull/"))
        again = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done))
        self.assertIsNone(again.error, again.error)
        self.assertEqual(again.result["draft"], first.result["draft"])
        state = json.loads(world.gh_state.read_text())
        self.assertEqual(len(state["prs"]), 1, "one draft, reused")
        self.assertFalse(any("ready" in " ".join(c) or "merge" in " ".join(c) for c in state["calls"]))
        remote = git(world.tmp, "ls-remote", str(world.remote), "refs/heads/ai/" + FEATURE).split()[0]
        self.assertEqual(remote, done.producer()["outcome"]["revision"])

    def test_one_ticket_plan_completes_after_approval(self):
        world = World(self, tickets=1)
        plan = self.plan(world)
        run = dispatch(world, "approve", prior=plan, approval=plan.producer()["approval_digest"])
        self.assertEqual(run.decision, contract.COMPLETE, run.error)
        verified = dispatch(world, "publish", prior=run, approval=plan.producer()["approval_digest"],
                            reviewed=reviewed_for(run), publish=False, extra={"GH_TOKEN": ""})
        self.assertIsNone(verified.error, verified.error)

    def test_producer_gets_no_github_or_app_credentials(self):
        world = World(self, tickets=1)
        self.deliver(world)
        calls = world.calls()
        self.assertTrue(calls)
        for call in calls:
            self.assertEqual(call["values"], [], call["role"])
            for name in ("GH_TOKEN", "GITHUB_TOKEN", "APP_PRIVATE_KEY", "CHECKPOINT_KEY"):
                self.assertNotIn(name, call["env"])

    def test_stale_digest_is_refused_before_the_engine(self):
        world = World(self, tickets=1)
        plan = self.plan(world)
        calls = len(world.calls())
        run = dispatch(world, "approve", prior=plan, approval="0" * 64)
        self.assertIn("approval digest differs", run.error)
        self.assertEqual(len(world.calls()), calls, "no agent ran")

    def test_changed_task_needs_a_fresh_plan(self):
        world = World(self, tickets=1)
        plan = self.plan(world)
        run = dispatch(world, "approve", prior=plan, approval=plan.producer()["approval_digest"], task="Other")
        self.assertIn("only plan takes a task", run.error)

    def test_duplicate_dispatch_and_replay_are_refused(self):
        world = World(self, tickets=3, policy={"max_sessions": 1})
        plan = self.plan(world)
        digest = plan.producer()["approval_digest"]
        first = dispatch(world, "approve", prior=plan, approval=digest)
        self.assertEqual(first.decision, contract.HANDOFF)
        resumed = dispatch(world, "resume", prior=first)
        self.assertIsNone(resumed.error)
        duplicate = dispatch(world, "resume", prior=first)
        self.assertIn("newest delivery run", duplicate.error)
        replay = dispatch(world, "approve", prior=plan, approval=digest)
        self.assertIn("newest delivery run", replay.error)
        # A refused dispatch is a failed delivery run: it closes the chain. Start a fresh plan.
        self.assertIn("newest delivery run", dispatch(world, "resume", prior=resumed).error)

    def test_resume_cannot_continue_a_plan_or_a_completed_delivery(self):
        world = World(self, tickets=1)
        plan = self.plan(world)
        self.assertIn("cannot continue", dispatch(world, "resume", prior=plan).error)
        world2 = World(self, tickets=1)
        _, _, done = self.deliver(world2)
        self.assertIn("cannot continue", dispatch(world2, "resume", prior=done).error)

    def test_failed_producer_with_commits_cannot_be_published(self):
        world = World(self, tickets=1, builder_fails=True)
        plan = self.plan(world)
        digest = plan.producer()["approval_digest"]
        run = dispatch(world, "approve", prior=plan, approval=digest)
        self.assertEqual(run.decision, contract.STOP)
        self.assertTrue(run.archive and run.archive.exists(), "a stop still leaves a private checkpoint")
        self.assertNotEqual(run.producer()["exit_code"], 0)
        published = dispatch(world, "publish", prior=run, approval=digest, reviewed=reviewed_for(run))
        self.assertIsNotNone(published.error)
        self.assertEqual(git(world.tmp, "ls-remote", str(world.remote), "refs/heads/ai/" + FEATURE), "")

    def test_blocked_plan_review_stops(self):
        world = World(self, review_fails=True)
        run = dispatch(world, "plan", task="Build a synthetic widget")
        self.assertEqual(run.decision, contract.STOP)
        self.assertEqual(run.producer()["exit_code"], 12)

    def test_missing_failed_or_unrelated_ci_never_opens_a_draft(self):
        cases = {
            "missing": [],
            "failed": [ci_run(conclusion="failure")],
            "skipped": [ci_run(conclusion="skipped")],
            "wrong sha": [ci_run(head_sha="f" * 40)],
            "pull request event": [ci_run(event="pull_request")],
            "running": [ci_run(status="in_progress", conclusion=None)],
        }
        world = World(self, tickets=1)
        _, digest, done = self.deliver(world)
        ticks = iter(range(0, 10 ** 6, 30))
        for label, runs in cases.items():
            with self.subTest(label):
                world.gh(runs=runs)
                run = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done),
                               clock=lambda: next(ticks))
                self.assertIn("target CI is", run.error or "")
                self.assertFalse(json.loads(world.gh_state.read_text()).get("prs"))
        # The exact branch was pushed once and reused on every retry, never moved.
        remote = git(world.tmp, "ls-remote", str(world.remote), "refs/heads/ai/" + FEATURE).split()[0]
        self.assertEqual(remote, done.producer()["outcome"]["revision"])

    def test_unexpected_remote_head_is_never_replaced(self):
        world = World(self, tickets=1)
        _, digest, done = self.deliver(world)
        other = world.tmp / "other"
        git(world.tmp, "clone", "-q", str(world.remote), str(other))
        World.identity(other)
        (other / "x").write_text("x\n")
        git(other, "add", "-A")
        git(other, "commit", "-qm", "someone else")
        git(other, "push", "-q", "origin", "HEAD:refs/heads/ai/" + FEATURE)
        moved = git(other, "rev-parse", "HEAD")
        world.gh(runs=[ci_run()])
        run = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done))
        self.assertIn("already exists at another revision", run.error)
        self.assertEqual(git(world.tmp, "ls-remote", str(world.remote), "refs/heads/ai/" + FEATURE).split()[0], moved)

    def test_changed_scope_in_an_intermediate_commit_is_refused(self):
        world = World(self, tickets=1, outside=True)
        _, digest, done = self.deliver(world)
        run = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done), publish=False)
        self.assertIn("outside the approved paths", run.error)

    def test_stale_receipt_and_incomplete_ticket_list_are_refused(self):
        world = World(self, tickets=2)
        _, digest, done = self.deliver(world)
        result = done.producer()
        stale = f"{result['outcome']['revision']} {result['delivery_id']} {result['attempt'] - 1} 01 02"
        self.assertIn("differs", dispatch(world, "publish", prior=done, approval=digest, reviewed=stale,
                                          publish=False).error)
        partial = f"{result['outcome']['revision']} {result['delivery_id']} {result['attempt']} 01"
        self.assertIn("every approved ticket", dispatch(world, "publish", prior=done, approval=digest,
                                                       reviewed=partial, publish=False).error)

    def test_missing_reports_stop_promotion(self):
        world = World(self, tickets=1)
        _, digest, done = self.deliver(world)

        def strip_reports(archive, work):
            from managed import checkpoint
            opened = checkpoint.open_archive(archive=archive, identity=world.identity_key, into=work / "t")
            shutil.rmtree(work / "t" / "private" / done.id / "exports")
            return reseal(world, work, opened)

        run = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done), publish=False,
                       tamper=strip_reports)
        self.assertIn("missing report", run.error)

    def test_forged_decision_in_a_checkpoint_is_refused(self):
        world = World(self, tickets=1, builder_fails=True)
        plan = self.plan(world)
        digest = plan.producer()["approval_digest"]
        stopped = dispatch(world, "approve", prior=plan, approval=digest)
        self.assertEqual(stopped.decision, contract.STOP)
        world.runs[-1]["conclusion"] = "success"  # pretend the job looked green

        def forge(archive, work):
            from managed import checkpoint
            saved = checkpoint.open_archive(archive=archive, identity=world.identity_key, into=work / "t")
            saved["decision"] = contract.COMPLETE
            return reseal(world, work, saved)

        run = dispatch(world, "publish", prior=stopped, approval=digest, reviewed=reviewed_for(stopped),
                       publish=False, tamper=forge)
        self.assertIsNotNone(run.error)
        self.assertRegex(run.error, "decision differs|disagree|engine did not verify")

    def test_publication_needs_the_separate_write_token(self):
        world = World(self, tickets=1)
        _, digest, done = self.deliver(world)
        run = dispatch(world, "publish", prior=done, approval=digest, reviewed=reviewed_for(done),
                       extra={"GH_TOKEN": ""})
        self.assertIn("write token", run.error)


@unittest.skipUnless(engine_available() and shutil.which("age"), "pinned engine and age are required")
class QuickDelivery(unittest.TestCase):
    def test_quick_success_is_not_published_by_default(self):
        world = World(self, route="quick")
        run = dispatch(world, "plan", task="Edit the label")
        self.assertEqual(run.decision, contract.QUICK, run.error)
        self.assertTrue(run.producer()["outcome"]["scoped_success"])
        refused = dispatch(world, "publish", prior=run, reviewed=reviewed_for(run), publish=False)
        self.assertIn("cannot continue", refused.error)

    def test_quick_publication_when_the_policy_allows_it(self):
        world = World(self, route="quick", policy={"quick_publication": True})
        run = dispatch(world, "plan", task="Edit the label")
        verified = dispatch(world, "publish", prior=run, reviewed=reviewed_for(run), publish=False)
        self.assertIsNone(verified.error, verified.error)


@unittest.skipUnless(engine_available() and shutil.which("age"), "pinned engine and age are required")
class Unattended(unittest.TestCase):
    """One approval, then the job resumes by itself until the delivery completes or needs someone."""

    def approve(self, world, **extra):
        plan = dispatch(world, "plan", task="Build a synthetic widget")
        self.assertEqual(plan.decision, contract.APPROVAL, plan.error)
        digest = plan.producer()["approval_digest"]
        return plan, digest, dispatch(world, "approve", prior=plan, approval=digest, extra=extra)

    @staticmethod
    def attempts(run):
        """The attempt of each session of one job, oldest first."""
        earlier = sorted(run.job.private.glob(f"{run.id}-session-*"), key=lambda p: int(p.name.rsplit("-", 1)[1]))
        return [json.loads((f / "result.json").read_text())["attempt"] for f in earlier] + [run.producer()["attempt"]]

    def test_two_handoffs_then_complete_in_one_job_and_auto_publish(self):
        world = World(self, tickets=3, policy={"auto_publish": True})
        plan, digest, run = self.approve(world)
        self.assertIsNone(run.error, run.error)
        self.assertEqual(run.decision, contract.COMPLETE)
        self.assertEqual(plan.producer()["attempt"], 1)
        self.assertEqual(self.attempts(run), [2, 3, 4], "one attempt per session, same delivery")
        self.assertEqual((run.job.sessions, run.job.loop_end), (3, ""))
        self.assertEqual(run.job.saved()["operation"], "resume")
        inputs = steps.publish_inputs(run.job, run.decision)
        self.assertEqual(inputs, {"publish": "true", "approval": digest, "reviewed": reviewed_for(run)})
        world.gh(runs=[ci_run()])
        # What the same run's verify and publish jobs do with those outputs.
        published = dispatch(world, "publish", prior=run, approval=inputs["approval"], reviewed=inputs["reviewed"])
        self.assertIsNone(published.error, published.error)
        state = json.loads(world.gh_state.read_text())
        self.assertEqual(len(state["prs"]), 1)
        self.assertTrue(state["prs"][0]["isDraft"])
        self.assertNotIn("edits", state["prs"][0], "nothing was decided without the operator")

    def test_without_auto_publish_a_complete_job_waits_for_publish(self):
        world = World(self, tickets=2)
        _, _, run = self.approve(world)
        self.assertEqual(run.decision, contract.COMPLETE, run.error)
        self.assertEqual(steps.publish_inputs(run.job, run.decision)["publish"], "false")

    def test_too_little_job_time_ends_with_a_handoff_that_resume_continues(self):
        world = World(self, tickets=2)
        _, _, run = self.approve(world, MANAGED_DEADLINE=str(int(time.time()) + 600))
        self.assertEqual(run.decision, contract.HANDOFF, run.error)
        self.assertEqual(run.job.sessions, 1)
        self.assertIn("job time", run.job.loop_end)
        self.assertIn("auto-resume ended", steps.summary(run.decision, run.job.results / "result.json",
                                                          run.job.sessions, run.job.loop_end))
        resumed = dispatch(world, "resume", prior=run)
        self.assertEqual(resumed.decision, contract.COMPLETE, resumed.error)
        self.assertEqual(resumed.producer()["attempt"], 3)

    def test_max_sessions_ends_with_a_handoff(self):
        world = World(self, tickets=3, policy={"max_sessions": 2})
        _, _, run = self.approve(world)
        self.assertEqual(run.decision, contract.HANDOFF, run.error)
        self.assertEqual(self.attempts(run), [2, 3])
        self.assertIn("max_sessions", run.job.loop_end)
        resumed = dispatch(world, "resume", prior=run)
        self.assertEqual(resumed.decision, contract.COMPLETE, resumed.error)

    def test_handoff_then_blocked_stops_the_loop_without_publication(self):
        world = World(self, tickets=2, builder_fails_from=2, policy={"auto_publish": True})
        _, digest, run = self.approve(world)
        self.assertEqual(run.decision, contract.STOP)
        self.assertEqual(run.job.sessions, 2)
        self.assertNotEqual(run.producer()["exit_code"], 0)
        self.assertEqual(steps.publish_inputs(run.job, run.decision)["publish"], "false")
        refused = dispatch(world, "publish", prior=run, approval=digest, reviewed=reviewed_for(run))
        self.assertIsNotNone(refused.error)
        self.assertEqual(git(world.tmp, "ls-remote", str(world.remote), "refs/heads/ai/" + FEATURE), "")

    def test_product_owner_assumption_reaches_the_summary_and_the_draft(self):
        world = World(self, tickets=1, ask_user=True, policy={"engine": {"SKYWRIGHTS_ON_ASK_USER": "po"}})
        _, digest, run = self.approve(world)
        self.assertEqual(run.decision, contract.COMPLETE, run.error)
        review = json.loads((run.job.results / "review.json").read_text())
        assumptions = review["assumptions"]
        self.assertEqual(len(assumptions), 1)
        self.assertIn("Blue", assumptions[0]["answer"])
        text = steps.summary(run.decision, run.job.results / "result.json", run.job.sessions, run.job.loop_end)
        self.assertIn("answered by the product owner: `1` (tickets 01-t)", text)
        self.assertNotIn("red or blue", text.lower(), "the public summary carries no question or answer")
        world.gh(runs=[ci_run()])
        for _ in range(2):
            published = dispatch(world, "publish", prior=run, approval=digest, reviewed=reviewed_for(run))
            self.assertIsNone(published.error, published.error)
        pr = json.loads(world.gh_state.read_text())["prs"][0]
        self.assertIn("## Decided without you", pr["body"])
        self.assertIn("Blue", pr["body"])
        self.assertEqual(pr["edits"], 1, "the note is added once")

    def test_a_question_still_stops_when_the_policy_says_stop(self):
        world = World(self, tickets=1, ask_user=True)
        _, _, run = self.approve(world)
        self.assertEqual(run.decision, contract.STOP)
        self.assertEqual(run.producer()["exit_code"], 10)
        self.assertEqual(run.job.sessions, 1)


def reseal(world, work, manifest):
    """Re-encrypt an edited checkpoint with the public recipient, as an attacker could."""
    import tarfile
    root = work / "t"
    (root / "private" / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
    plain = work / "forged.tar.gz"
    with tarfile.open(plain, "w:gz") as tar:
        for name in ("private", "state"):
            if (root / name).exists():
                tar.add(root / name, arcname=name)
    out = work / "forged.age"
    subprocess.run(["age", "-r", world.recipient, "-o", str(out), str(plain)], check=True)
    shutil.rmtree(root)
    return out


if __name__ == "__main__":
    unittest.main()
