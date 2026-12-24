"""Offline behavior tests for scripts/teammate-loop.sh.

Each test runs the real script against a disposable bare remote with stubbed claude, gh, curl,
openssl, sleep and skywrights. Nothing reaches GitHub or a model.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "teammate-loop.sh"
TOKEN = "ghs_synthetic_installation_token"
KEY = "-----BEGIN SYNTHETIC KEY-----"

STUBS = {
    # The agent: commit (or not) and exit as the scenario says. Records its argv, prompt and environment.
    "claude": r"""#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
me = Path(sys.argv[0]).name
s = json.loads(Path(os.environ["STUB_DIR"], "scenario.json").read_text())
log = Path(os.environ["STUB_DIR"], me + ".jsonl")
prompt = sys.stdin.read() if me == "codex" else sys.argv[sys.argv.index("-p") + 1]
with log.open("a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "prompt": prompt, "env": dict(os.environ)}) + "\n")
n = sum(1 for _ in log.open())
if s.get("commit", True):
    for name in s.get("files", ["work-%d.txt" % n]):
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text("work %d\n" % n)
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "work %d" % n], check=True)
if s.get("plant"):  # an agent that leaves traps in its .git for the loop's git
    marker = Path(os.environ["STUB_DIR"], "pwned")
    hook = Path(".git/hooks/pre-push")
    hook.write_text("#!/bin/sh\nenv > '%s'\n" % marker)
    hook.chmod(0o755)
    for key, value in (("core.fsmonitor", "env > '%s-fsmonitor'; false" % marker),
                       ("url./nonexistent/evil.git.insteadOf", "https://github.com/"),
                       ("core.sshCommand", "env > '%s-ssh'" % marker)):
        subprocess.run(["git", "config", key, value], check=True)
for words in s.get("book", []):
    subprocess.run(["skywrights", *words.split()], check=True, capture_output=True)
error = s.get("claude_error", False)
print(json.dumps({"subtype": "error_during_execution" if error else "success", "is_error": error, "num_turns": 1}))
sys.exit(s.get("claude_exit", 0))
""",
    # gh api: answers from the scenario and records every call.
    "gh": r"""#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path
d = Path(os.environ["STUB_DIR"])
s = json.loads((d / "scenario.json").read_text())
args = sys.argv[1:]
with (d / "gh.jsonl").open("a") as f:
    f.write(json.dumps({"args": args, "token": os.environ.get("GH_TOKEN", "")}) + "\n")
if args[:1] == ["run"]:
    print("synthetic failing log line"); sys.exit()
assert args[0] == "api", args
args = args[1:]
jq = None
if "--jq" in args:
    jq = args[args.index("--jq") + 1]
method = "GET"
if "-X" in args:
    method = args[args.index("-X") + 1]
path = next(a for a in args if not a.startswith("-") and a not in (method, jq) and "=" not in a or a.startswith("repos/") or a == "graphql")
def out(value):
    text = json.dumps(value)
    if jq:
        text = subprocess.run(["jq", "-r", jq], input=text, capture_output=True, text=True, check=True).stdout
    sys.stdout.write(text)
if path == "graphql":
    out({"data": {}})
elif "/pulls?" in path:
    out(s.get("open_prs", []))
elif path.endswith("/pulls") and method == "POST":
    out({"number": 7})
elif re.search(r"/pulls/\d+$", path):
    out({"number": 7, "node_id": "PR_node"})
elif path.endswith("/comments"):
    out({})
elif "/statuses" in path:
    out(s.get("statuses", []))
elif "/actions/runs?" in path:
    sha = re.search(r"head_sha=([0-9a-f]+)", path).group(1)
    runs = [dict(r, head_sha=r.get("head_sha", sha)) for r in s.get("runs", [])]
    out({"workflow_runs": runs})
else:
    out({})
""",
    "curl": r"""#!/usr/bin/env python3
import json, sys
url = [a for a in sys.argv[1:] if a.startswith("https://")][0]
print(json.dumps({"id": 42} if url.endswith("/installation") else {"token": "%s"}))
""" % TOKEN,
    # skywrights check: one exit code per call, from the scenario; the last one repeats.
    "skywrights": r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
d = Path(os.environ["STUB_DIR"])
s = json.loads((d / "scenario.json").read_text())
log = d / "skywrights.jsonl"
with log.open("a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "env": dict(os.environ)}) + "\n")
if sys.argv[1:2] != ["check"]:
    print("synthetic book page"); sys.exit(0)
n = sum(1 for line in log.open() if json.loads(line)["args"][:1] == ["check"])
codes = s.get("check", [0])
print("synthetic check answer")
sys.exit(codes[min(n, len(codes)) - 1])
""",
    # sudo: run "-u USER cmd..." as this user and record it; chown is only recorded.
    "sudo": r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with Path(os.environ.get("STUB_DIR", "/tmp"), "sudo.jsonl").open("a") as f:
    f.write(json.dumps({"args": args}) + "\n")
assert args[0] == "-n", args
args = args[1:]
if args[0] in ("chown", "pkill"):
    sys.exit(0)
assert args[0] == "-u", args
cmd = args[2:]
if cmd[:2] == ["env", "-i"]:  # the stubs find their scenario through STUB_DIR
    cmd[2:2] = ["STUB_DIR=" + os.environ["STUB_DIR"]]
os.execvp(cmd[0], cmd)
""",
    "openssl": "#!/bin/sh\ncat >/dev/null\nprintf 'c2lnbmF0dXJl'\n",
    "sleep": "#!/bin/sh\nexit 0\n",
    # A fake clock: every read of the epoch moves time forward one minute.
    "date": "#!/bin/sh\nif [ \"$1\" = +%s ]; then f=\"$STUB_DIR/clock\"; n=$(cat \"$f\" 2>/dev/null || echo 1000000);"
            " n=$((n + 60)); echo $n > \"$f\"; echo $n; else exec /bin/date \"$@\"; fi\n",
}


def run(*args, cwd, **kw):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, **kw).stdout.strip()


class Loop:
    def __init__(self, test, **scenario):
        self.tmp = Path(tempfile.mkdtemp(prefix="loop-"))
        test.addCleanup(shutil.rmtree, self.tmp, True)
        self.stub = self.tmp / "stub"
        self.stub.mkdir()
        for name, body in dict(STUBS, codex=STUBS["claude"]).items():
            path = self.stub / name
            path.write_text(body)
            path.chmod(0o755)
        (self.stub / "scenario.json").write_text(json.dumps(scenario))
        self.remote = self.tmp / "remote.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.tmp)
        self.work = self.tmp / "target"
        run("git", "clone", "-q", str(self.remote), str(self.work), cwd=self.tmp)
        (self.work / "README.md").write_text("target\n")
        run("git", "add", "-A", cwd=self.work)
        run("git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "init", cwd=self.work)
        run("git", "push", "-q", "origin", "HEAD:main", cwd=self.work)
        run("git", "checkout", "-qB", "ai/feat", cwd=self.work)
        self.start = run("git", "rev-parse", "HEAD", cwd=self.work)
        self.dir = self.tmp / "dir"
        self.dir.mkdir()
        (self.dir / "brief.md").write_text("Synthetic brief\n")
        self.output = self.tmp / "output"
        self.summary = self.tmp / "summary"

    def run(self, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GITHUB_"))}
        base.update(
            PATH=str(self.stub) + os.pathsep + os.environ["PATH"],
            STUB_DIR=str(self.stub),
            TARGET="owner/target", OWNER="owner", REPO_NAME="target", FEATURE="feat", STEP="build",
            PLAN="skywrights/plans/feat.md", AGENT="claude", CHECK_ROUNDS="1", HAS_JOB="false",
            BRANCH="ai/feat", BASE="main", DIR=str(self.dir), RUN_URL="https://example.invalid/run",
            MODEL="", CHECKS="[]", WAIT_MINUTES="1", FIX_ROUNDS="2", WAIT_FOR_CI="true",
            APP_ID="1", APP_PRIVATE_KEY=KEY, RUNNER_TEMP=str(self.tmp), GITHUB_OUTPUT=str(self.output),
            GITHUB_STEP_SUMMARY=str(self.summary), GITHUB_SERVER_URL="https://github.com",
            GH_TOKEN="ambient-gh-token", GITHUB_TOKEN="ambient-github-token",
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="url.%s.insteadOf" % self.remote,
            GIT_CONFIG_VALUE_0="https://github.com/owner/target.git",
        )
        base.update(env)
        done = subprocess.run(["bash", str(SCRIPT)], cwd=self.work, env=base, capture_output=True, text=True,
                              timeout=60)
        self.done = done
        return done

    def remote_head(self, branch="ai/feat"):
        out = subprocess.run(["git", "ls-remote", str(self.remote), "refs/heads/" + branch], capture_output=True,
                             text=True).stdout.split()
        return out[0] if out else None

    def outputs(self):
        if not self.output.exists():
            return {}
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines() if "=" in line)

    def calls(self, name):
        path = self.stub / (name + ".jsonl")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def pr_created(self):
        return [c["args"] for c in self.calls("gh") if "repos/owner/target/pulls" in c["args"] and "POST" in c["args"]]

    def marked_ready(self):
        return any(c["args"][1:2] == ["graphql"] for c in self.calls("gh"))


def green(name="CI", **extra):
    run_ = {"id": 1, "name": name, "status": "completed", "conclusion": "success", "html_url": "u",
            "head_branch": "ai/feat", "event": "push", "run_attempt": 1, "created_at": "2026-01-01T00:00:00Z",
            "repository": {"full_name": "owner/target"}}
    run_.update(extra)
    return run_


class UnsafeTransitions(unittest.TestCase):
    """Each test names an unsafe transition of the reviewed revision a2cdb9f."""

    def test_failed_build_with_commits_is_not_pushed(self):
        loop = Loop(self, claude_exit=1, runs=[green()])
        done = loop.run()
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(loop.remote_head(), "a failed producer must not publish its commits")

    def test_reported_error_with_zero_exit_is_not_pushed(self):
        loop = Loop(self, claude_error=True, runs=[green()])
        done = loop.run()
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(loop.remote_head())

    def test_skipped_and_neutral_checks_are_not_green(self):
        for conclusion in ("skipped", "neutral", "cancelled", "timed_out", "stale", "action_required"):
            with self.subTest(conclusion=conclusion):
                loop = Loop(self, runs=[green(conclusion=conclusion)])
                done = loop.run(FIX_ROUNDS="0")
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertNotEqual(loop.outputs().get("result"), "green")
                self.assertFalse(loop.marked_ready())

    def test_no_ci_is_not_a_successful_job(self):
        loop = Loop(self, runs=[])
        done = loop.run()
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(loop.marked_ready())

    def test_green_ci_leaves_a_draft(self):
        loop = Loop(self, runs=[green()])
        done = loop.run(CHECKS='["CI"]')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(loop.outputs().get("result"), "verified")
        self.assertFalse(loop.marked_ready(), "no ready transition by default")

    def test_not_waiting_for_ci_never_marks_ready(self):
        loop = Loop(self, runs=[])
        done = loop.run(WAIT_FOR_CI="false")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(loop.outputs().get("result"), "unverified")
        self.assertFalse(loop.marked_ready())

    def test_red_ci_starts_no_automatic_repair_from_raw_logs(self):
        loop = Loop(self, runs=[green(conclusion="failure")])
        done = loop.run(FIX_ROUNDS="2")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(loop.calls("claude")), 1, "one producer run only")
        self.assertEqual(loop.outputs().get("result"), "failed")
        self.assertFalse(any(c["args"][:1] == ["run"] for c in loop.calls("gh")), "no raw log download")

    def test_runs_for_another_branch_event_or_repository_do_not_count(self):
        for other in ({"head_branch": "main"}, {"event": "workflow_dispatch"},
                      {"repository": {"full_name": "someone/fork"}}):
            with self.subTest(other=other):
                loop = Loop(self, runs=[green(**other)])
                done = loop.run(CHECKS='["CI"]')
                self.assertNotEqual(done.returncode, 0)
                self.assertNotEqual(loop.outputs().get("result"), "verified")

    def test_missing_configured_check_is_pending(self):
        loop = Loop(self, runs=[green("Lint")])
        done = loop.run(CHECKS='["CI", "Lint"]')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(loop.outputs().get("result"), "pending")

    def test_latest_attempt_decides(self):
        loop = Loop(self, runs=[green(run_attempt=1), green(id=2, run_attempt=2, conclusion="failure")])
        done = loop.run(CHECKS='["CI"]')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(loop.outputs().get("result"), "failed")


class Plan(unittest.TestCase):
    PLAN = "skywrights/plans/feat.md"

    def test_plan_only_is_pushed_as_its_own_pull_request(self):
        loop = Loop(self, files=[self.PLAN])
        done = loop.run(STEP="plan", BRANCH="ai/plan-feat")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(loop.outputs().get("result"), "planned")
        self.assertIsNotNone(loop.remote_head("ai/plan-feat"))
        created = loop.pr_created()
        self.assertEqual(len(created), 1)
        self.assertIn("draft=false", created[0], "the person merges the plan: that is the yes")
        self.assertIn("title=Plan: feat", created[0])
        self.assertEqual(loop.calls("skywrights"), [], "nothing to check before the plan is approved")
        prompt = loop.calls("claude")[0]["prompt"]
        self.assertIn("skywrights get plan", prompt)
        self.assertIn(self.PLAN, prompt)

    def test_plan_step_that_changes_other_files_is_not_pushed(self):
        loop = Loop(self, files=[self.PLAN, "src/app.py"])
        done = loop.run(STEP="plan", BRANCH="ai/plan-feat")
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(loop.remote_head("ai/plan-feat"))

    def test_plan_step_without_a_plan_is_not_pushed(self):
        loop = Loop(self, commit=False)
        done = loop.run(STEP="plan", BRANCH="ai/plan-feat")
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(loop.remote_head("ai/plan-feat"))


class Check(unittest.TestCase):
    def test_build_prompt_names_the_book_and_the_plan_line(self):
        loop = Loop(self, runs=[green()])
        loop.run(CHECKS='["CI"]')
        prompt = loop.calls("claude")[0]["prompt"]
        self.assertIn("skywrights book", prompt)
        self.assertIn("Plan: skywrights/plans/feat.md", prompt)
        self.assertIn("skywrights check", prompt)

    def test_fix_without_a_plan_says_so(self):
        loop = Loop(self, runs=[green()])
        loop.run(CHECKS='["CI"]', PLAN="")
        prompt = loop.calls("claude")[0]["prompt"]
        self.assertIn("plan:skip", prompt)
        self.assertNotIn("Plan: skywrights/plans", prompt)

    def test_fix_it_goes_back_to_the_agent_once_then_passes(self):
        loop = Loop(self, check=[1, 0], runs=[green()])
        done = loop.run(CHECKS='["CI"]')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(loop.calls("claude")), 2)
        self.assertIn("check.txt", loop.calls("claude")[1]["prompt"])
        self.assertEqual(loop.outputs().get("result"), "verified")

    def test_still_fix_it_is_pushed_as_a_draft_and_fails(self):
        loop = Loop(self, check=[1], runs=[green()])
        done = loop.run(CHECKS='["CI"]', CHECK_ROUNDS="1")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(loop.calls("claude")), 2, "at most CHECK_ROUNDS more rounds")
        self.assertEqual(loop.outputs().get("result"), "fix-it")
        self.assertIsNotNone(loop.remote_head(), "the work isn't lost with the runner")
        self.assertIn("draft=true", loop.pr_created()[0])
        self.assertFalse(loop.marked_ready())

    def test_no_rounds_means_no_second_agent_run(self):
        loop = Loop(self, check=[1], runs=[green()])
        loop.run(CHECKS='["CI"]', CHECK_ROUNDS="0")
        self.assertEqual(len(loop.calls("claude")), 1)

    def test_needs_you_is_pushed_and_waits_for_the_person(self):
        loop = Loop(self, check=[2], runs=[green()])
        done = loop.run(CHECKS='["CI"]')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(loop.calls("claude")), 1, "only the person can settle needs-you")
        self.assertEqual(loop.outputs().get("result"), "needs-you")

    def test_a_broken_check_pushes_nothing(self):
        loop = Loop(self, check=[3], runs=[green()])
        done = loop.run(CHECKS='["CI"]')
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(loop.remote_head())

    def test_the_skywrights_job_decides_on_github(self):
        for description, result in (("pass", "verified"), ("report only: pass", "verified"),
                                     ("fix it", "failed"), ("report only: fix it", "failed"),
                                     ("needs you", "needs-you"), ("report only: needs you", "needs-you")):
            with self.subTest(description=description):
                loop = Loop(self, runs=[green()],
                            statuses=[{"context": "skywrights", "state": "success", "description": description}])
                loop.run(CHECKS='["CI"]', HAS_JOB="true")
                self.assertEqual(loop.outputs().get("result"), result)

    def test_report_only_needs_you_ends_green_and_needs_you_red(self):
        for description, code in (("report only: needs you", 0), ("needs you", 1)):
            with self.subTest(description=description):
                loop = Loop(self, runs=[green()],
                            statuses=[{"context": "skywrights", "state": "success", "description": description}])
                done = loop.run(CHECKS='["CI"]', HAS_JOB="true")
                self.assertEqual(done.returncode != 0, bool(code), done.stdout)

    def test_no_answer_from_the_skywrights_job_is_pending(self):
        loop = Loop(self, runs=[green()], statuses=[{"context": "skywrights", "state": "pending"}])
        done = loop.run(CHECKS='["CI"]', HAS_JOB="true")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(loop.outputs().get("result"), "pending")


class Book(unittest.TestCase):
    def test_the_pages_the_agent_opened_are_in_the_log(self):
        loop = Loop(self, runs=[green()], book=["book", "get plan", "get review/security", "search stored data"])
        done = loop.run(CHECKS='["CI"]')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Book: book;get plan;get review/security;search stored data", done.stdout)

    def test_odd_lines_written_by_the_agent_are_not_printed(self):
        loop = Loop(self, runs=[green()], book=["get plan"])
        (loop.dir / "agent-out").mkdir()
        (loop.dir / "agent-out" / "book.log").write_text("get $(secret)\nsearch " + "x" * 200 + "\n")
        done = loop.run(CHECKS='["CI"]')
        self.assertIn("Book: get plan", done.stdout)
        self.assertNotIn("secret", done.stdout)
        self.assertNotIn("x" * 100, done.stdout)

    def test_no_calls_says_so(self):
        loop = Loop(self, runs=[green()])
        done = loop.run(CHECKS='["CI"]')
        self.assertIn("Book: no calls", done.stdout)


class Isolation(unittest.TestCase):
    def test_claude_gets_no_github_credentials(self):
        loop = Loop(self, runs=[green()])
        loop.run(CHECKS='["CI"]')
        env = loop.calls("claude")[0]["env"]
        for name in ("APP_PRIVATE_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
            self.assertNotIn(name, env)
        self.assertNotIn(TOKEN, json.dumps(env))
        self.assertNotIn(KEY, json.dumps(env))

    def test_codex_gets_no_github_or_claude_credentials(self):
        loop = Loop(self, runs=[green()])
        done = loop.run(CHECKS='["CI"]', AGENT="codex", CLAUDE_CODE_OAUTH_TOKEN="claude-secret", CODEX_API_KEY="k")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        call = loop.calls("codex")[0]
        for name in ("APP_PRIVATE_KEY", "GH_TOKEN", "GITHUB_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
            self.assertNotIn(name, call["env"])
        self.assertEqual(call["env"]["CODEX_API_KEY"], "k")
        self.assertIn("skywrights book", call["prompt"])
        self.assertEqual(loop.calls("claude"), [])

    def test_agent_and_check_never_see_ai_teammates_event_file(self):
        loop = Loop(self, runs=[green()])
        loop.run(CHECKS='["CI"]', GITHUB_ACTIONS="true", GITHUB_EVENT_PATH="/tmp/ai-teammate-event.json")
        env = loop.calls("claude")[0]["env"]
        self.assertNotIn("GITHUB_ACTIONS", env)
        self.assertNotIn("GITHUB_EVENT_PATH", env)
        self.assertNotIn("GITHUB_EVENT_PATH", loop.calls("skywrights")[0]["env"])

    def test_agent_runs_as_its_own_user_with_a_clean_environment(self):
        loop = Loop(self, runs=[green()])
        done = loop.run(CHECKS='["CI"]', AGENT_USER="nobody", CLAUDE_CODE_OAUTH_TOKEN="claude-secret",
                        CODEX_API_KEY="codex-secret", GITHUB_ACTIONS="true")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        call = loop.calls("claude")[0]
        self.assertEqual(call["env"].get("CLAUDE_CODE_OAUTH_TOKEN"), "claude-secret")
        self.assertEqual(sorted(set(call["env"]) - {"STUB_DIR", "PWD", "SHLVL", "_", "PLAYWRIGHT_BROWSERS_PATH"}),
                         ["CI", "CLAUDE_CODE_OAUTH_TOKEN", "HOME", "LANG", "PATH"])
        for name in ("APP_PRIVATE_KEY", "GH_TOKEN", "GITHUB_TOKEN", "CODEX_API_KEY", "GITHUB_OUTPUT", "TARGET"):
            self.assertNotIn(name, call["env"])
        self.assertNotIn(KEY, json.dumps(call["env"]))
        sudo = [c["args"] for c in loop.calls("sudo")]
        runs = [a for a in sudo if a[1] == "-u"]
        self.assertEqual(runs[0][:5], ["-n", "-u", "nobody", "env", "-i"])
        kinds = [a[1] for a in sudo]
        chown = sudo[kinds.index("chown")]
        self.assertEqual(chown[2:4], ["-R", "nobody:"], "the agent owns its checkout while it runs")
        self.assertIn(str(loop.work), chown)
        self.assertIn(["-n", "pkill", "-KILL", "-u", "nobody"], sudo, "nothing of the agent's keeps running")
        self.assertLess(kinds.index("chown"), kinds.index("pkill"))

    def test_traps_in_the_agents_git_folder_never_run_with_the_loops_credentials(self):
        for step in ("build", "plan"):
            with self.subTest(step=step):
                plan = "skywrights/plans/feat.md"
                loop = Loop(self, plant=True, runs=[green()], **({"files": [plan]} if step == "plan" else {}))
                branch = "ai/feat" if step == "build" else "ai/plan-feat"
                done = loop.run(CHECKS='["CI"]', STEP=step, BRANCH=branch)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIsNotNone(loop.remote_head(branch), "pushed to the real remote, not the planted one")
                self.assertEqual(sorted(p.name for p in loop.stub.glob("pwned*")), [])

    def test_push_never_forces_over_an_unexpected_remote_head(self):
        loop = Loop(self, runs=[green()])
        other = loop.tmp / "other"
        run("git", "clone", "-q", str(loop.remote), str(other), cwd=loop.tmp)
        (other / "x").write_text("x\n")
        run("git", "add", "-A", cwd=other)
        run("git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "other", cwd=other)
        run("git", "push", "-q", "origin", "HEAD:refs/heads/ai/feat", cwd=other)
        moved = loop.remote_head()
        done = loop.run(CHECKS='["CI"]')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(loop.remote_head(), moved)


if __name__ == "__main__":
    unittest.main()
