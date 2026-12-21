"""Static checks of the workflows' privilege boundaries. Run actionlint separately for syntax."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # the engine's virtual environment has no PyYAML; yq works as well
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def load(name):
    if yaml:
        data = yaml.safe_load((WORKFLOWS / name).read_text())
        data["on"] = data.pop(True, data.get("on"))
        return data
    for args in (["yq", "-o=json", "."], ["yq", "."]):  # mikefarah yq, then the jq wrapper
        out = subprocess.run([*args, str(WORKFLOWS / name)], capture_output=True, text=True)
        if out.returncode == 0:
            data = json.loads(out.stdout)
            data["on"] = data.pop("true", data.get("on"))
            return data
    raise RuntimeError("yq could not read " + name)


def text(job):
    return json.dumps(job, sort_keys=True)


def setUpModule():
    if yaml is None and not shutil.which("yq"):
        raise unittest.SkipTest("PyYAML or yq is required")


class Managed(unittest.TestCase):
    def setUp(self):
        self.wf = load("managed.yml")
        self.jobs = self.wf["jobs"]

    def test_every_action_is_pinned_to_a_commit(self):
        for name in ("managed.yml", "baatra-pilot.yml"):
            for job in load(name)["jobs"].values():
                for step in job["steps"]:
                    if "uses" in step:
                        self.assertRegex(step["uses"], r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$", (name, step))

    def test_checkouts_never_persist_credentials(self):
        for job in self.jobs.values():
            for step in job["steps"]:
                if step.get("uses", "").startswith("actions/checkout@"):
                    self.assertIs(step["with"]["persist-credentials"], False)

    def test_manual_owner_only_dispatch(self):
        self.assertEqual(list(self.wf["on"]), ["workflow_dispatch"])
        guard = self.jobs["validate"]["if"]
        for part in ("refs/heads/main", "github.actor == github.repository_owner",
                     "github.triggering_actor == github.repository_owner", "github.run_attempt == 1"):
            self.assertIn(part, guard)
        self.assertEqual(self.wf["permissions"], {"contents": "read"})

    def test_producer_holds_no_github_app_or_write_credentials(self):
        produce = text(self.jobs["produce"])
        self.assertNotIn("TEAMMATE_APP", produce)
        self.assertNotIn("create-github-app-token", produce)
        self.assertNotIn("write", str(self.jobs["produce"]["permissions"]))
        secrets = set(re.findall(r"secrets\.([A-Z_]+)", produce))
        self.assertEqual(secrets, {"CLAUDE_CODE_OAUTH_TOKEN", "TEAMMATE_CHECKPOINT_KEY"})
        session = next(s for s in self.jobs["produce"]["steps"] if s.get("id") == "session")
        self.assertNotIn("TEAMMATE_CHECKPOINT_KEY", text(session))

    def test_source_job_reads_only(self):
        source = self.jobs["source"]
        app = next(s for s in source["steps"] if "create-github-app-token" in s.get("uses", ""))
        perms = {k: v for k, v in app["with"].items() if k.startswith("permission-")}
        self.assertEqual(perms, {"permission-contents": "read"})
        self.assertNotIn("setup", text(source).replace("setup-python", ""))

    def test_verify_has_no_token_and_publisher_runs_no_project_code(self):
        verify = text(self.jobs["verify"])
        self.assertNotIn("create-github-app-token", verify)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", verify)
        publish = self.jobs["publish"]
        body = text(publish)
        for forbidden in ("setup-node", "managed setup", "npm ", "claude-code", "CLAUDE_CODE_OAUTH_TOKEN",
                          "managed produce"):
            self.assertNotIn(forbidden, body)
        self.assertEqual(publish["environment"], "ai-teammate-publish")
        self.assertIn("verify", publish["needs"])
        app = next(s for s in publish["steps"] if "create-github-app-token" in s.get("uses", ""))
        perms = {k: v for k, v in app["with"].items() if k.startswith("permission-")}
        self.assertEqual(perms, {"permission-contents": "write", "permission-pull-requests": "write",
                                 "permission-actions": "read"})
        self.assertEqual(app["with"]["repositories"], "${{ needs.validate.outputs.name }}")

    def test_run_name_matches_lineage_titles(self):
        from managed import lineage
        self.assertEqual(self.wf["run-name"],
                         "managed ${{ inputs.operation }} ${{ github.repository_owner }}/${{ inputs.repo }} "
                         "${{ inputs.feature }}")
        self.assertEqual(lineage.title("plan", "o/r", "f"), "managed plan o/r f")

    def test_auto_publish_reuses_the_same_verify_and_publish_jobs(self):
        produce, verify, publish = (self.jobs[n] for n in ("produce", "verify", "publish"))
        self.assertEqual(set(produce["outputs"]), {"decision", "publish", "approval", "reviewed"})
        self.assertIn("needs.produce.outputs.publish == 'true'", verify["if"])
        self.assertIn("inputs.operation == 'publish'", verify["if"])
        self.assertIn("needs.verify.result == 'success'", publish["if"])
        for job in (verify, publish):
            self.assertEqual(job["env"]["OPERATION"], "publish")
            self.assertIn("github.run_id", job["env"]["PRIOR_RUN"])
            download = next(s for s in job["steps"] if "download-artifact" in s.get("uses", ""))
            self.assertEqual(download["with"]["run-id"], "${{ env.PRIOR_RUN }}")
        self.assertEqual(publish["environment"], "ai-teammate-publish", "the publish reviewer still applies")

    def test_job_clock_matches_the_job_timeout(self):
        produce = self.jobs["produce"]
        first = produce["steps"][0]
        self.assertIn("MANAGED_DEADLINE", first["run"])
        self.assertIn("%d * 60" % produce["timeout-minutes"], first["run"])

    def test_checkpoint_is_sealed_even_after_a_stop(self):
        seal = next(s for s in self.jobs["produce"]["steps"] if s.get("id") == "seal")
        self.assertIn("always()", seal["if"])


class General(unittest.TestCase):
    def test_public_inputs_are_preserved(self):
        wf = load("teammate.yml")
        self.assertEqual(sorted(wf["on"]["workflow_dispatch"]["inputs"]), ["base", "brief", "feature", "mode", "repo"])
        self.assertEqual(wf["on"]["repository_dispatch"]["types"], ["teammate-start"])

    def test_no_ready_or_repair_path_left(self):
        script = (ROOT / "scripts" / "teammate-loop.sh").read_text()
        for gone in ("markPullRequestReadyForReview", "fix_prompt", "--log-failed", "FIX_ROUNDS", "--force"):
            self.assertNotIn(gone, script)


if __name__ == "__main__":
    unittest.main()
