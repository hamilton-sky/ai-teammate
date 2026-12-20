"""Progress stays independent of the private producer and its decision."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import progress
from checkpoint import FEATURE
from evidence import CRITERIA
from feature_flow.commands.preflight import requirements
from feature_flow.infra import state


class Progress(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        folder = self.root / state.STATE_DIR
        folder.mkdir(parents=True)
        self.log = state.log_path(folder, FEATURE)
        self.checkpoint = state.state_path(folder, FEATURE)

    def test_only_known_phases_numeric_tickets_and_short_commits(self):
        self.checkpoint.write_text("phase=build\nnum=02\nowner=PRIVATE\n")
        with patch.object(subprocess, "check_output", return_value="a" * 40 + "\n"):
            self.assertEqual(
                progress.snapshot("approve", self.root), "phase=build ticket=02 revision=aaaaaaaaaa"
            )
        self.checkpoint.write_text("phase=::error::PRIVATE\nnum=01 PRIVATE\n")
        with patch.object(subprocess, "check_output", return_value="a" * 40 + "PRIVATE"):
            self.assertEqual(
                progress.snapshot("resume", self.root), "phase=unknown ticket=- revision=unknown"
            )

    def test_only_complete_new_events_keep_known_labels(self):
        self.log.write_text("date,01,STATUS-RETRY previous session\n")
        offset = progress.log_end(self.root)
        with self.log.open("a") as handle:
            handle.write("date,02,BUILD PRIVATE\ndate,02,STATUS-MISMATCH submitted expected resolved\n")
            handle.write("date,PRIVATE,STATUS-RETRY PRIVATE\ndate,02,STATUS-REPEATED")
        end, messages = progress.events_since(offset, self.root)
        self.assertEqual(
            messages, ["STATUS-MISMATCH ticket=02 submitted expected resolved", "STATUS-RETRY ticket=-"]
        )
        with self.log.open("a") as handle:
            handle.write(" submitted expected resolved\n")
        _, messages = progress.events_since(end, self.root)
        self.assertEqual(messages, ["STATUS-REPEATED ticket=02 submitted expected resolved"])

    def test_live_changes_and_final_record_preserve_process_exit(self):
        child = Mock()
        child.wait.side_effect = [subprocess.TimeoutExpired(["PRIVATE"], 1), 15]
        output = io.StringIO()
        with (
            patch.object(progress, "snapshot", side_effect=["phase=build", "phase=review"]),
            patch.object(progress, "events_since", side_effect=[(10, []), (25, ["STATUS-RETRY ticket=01"])]),
            redirect_stdout(output),
        ):
            self.assertEqual(progress.observe(child, "approve", 0), 15)
        self.assertIn("phase=build", output.getvalue())
        self.assertIn("phase=review", output.getvalue())
        self.assertIn("STATUS-RETRY ticket=01", output.getvalue())
        self.assertNotIn("PRIVATE", output.getvalue())

    def test_summary_shows_decision_and_mismatch_without_private_fields(self):
        for reason, code, status, passed in (
            ("ticket_status_mismatch", 15, "paused", True),
            ("ticket_status_repeated", 12, "blocked", False),
            ("PRIVATE", 12, "PRIVATE", False),
        ):
            with self.subTest(reason=reason):
                result = {
                    "status": status,
                    "terminal_reason": reason,
                    "reason": "PRIVATE",
                    "next_action": "PRIVATE",
                }
                (self.root / "result.json").write_text(json.dumps(result))
                (self.root / "result.json.exit").write_text(str(code))
                summary = self.root / "summary.md"
                summary.write_text("")
                output = io.StringIO()
                with (
                    patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(summary)),
                    patch.object(
                        progress, "snapshot", return_value="phase=build ticket=01 revision=5555555555"
                    ),
                    patch.object(progress, "events_since", return_value=(0, [])),
                    redirect_stdout(output),
                ):
                    progress.finish("approve", self.root, passed, 0)
                for message in (output.getvalue(), summary.read_text()):
                    self.assertNotIn("PRIVATE", message)
                    self.assertIn(
                        "reason=" + (reason if passed or status == "blocked" else "unknown"), message
                    )
                    self.assertIn("controller=" + ("passed" if passed else "stopped"), message)
                    self.assertIn(f"exit={code}", message)

    def test_stopped_session_keeps_private_output_and_reports_the_actual_exit(self):
        pilot = Path(__file__).resolve().parent
        target = self.root / "target"
        target.mkdir()
        subprocess.run(["git", "init", "-q", str(target)], check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.org",
                "commit",
                "-qm",
                "fixture",
                "--allow-empty",
            ],
            cwd=target,
            check=True,
        )
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=target, text=True).strip()
        for name in ("feature-flow", "claude"):
            binary = self.root / name
            binary.write_text("""#!/bin/sh
test -z "$GITHUB_STEP_SUMMARY" || exit 99
echo "PRIVATE stderr" >&2
if test "$1" = run; then
    echo '{"status":"blocked","terminal_reason":"ticket_status_repeated","reason":"PRIVATE output"}'
    exit 12
fi
echo "PRIVATE strict Retro"
exit 2
""")
            binary.chmod(0o700)
        summary = self.root / "job.md"
        env = {
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "BASELINE": head,
            "GITHUB_STEP_SUMMARY": str(summary),
            "GITHUB_RUN_ID": "42",
            "OPERATION": "plan",
            "PYTHONPATH": str(Path(state.__file__).resolve().parents[2]),
        }
        job = subprocess.run(
            [sys.executable, "-B", pilot / "run.py"],
            env=env,
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(job.returncode, 0)
        self.assertIn("strict Retro failed", job.stderr)
        self.assertIn("exit=12 reason=ticket_status_repeated", summary.read_text())
        self.assertIn("revision=" + head[:10], job.stdout)
        self.assertNotIn("PRIVATE", job.stdout + job.stderr + summary.read_text())
        self.assertIn("PRIVATE stderr", (self.root / "private/42/result.json.err").read_text())

    def test_keyboard_guidance_keeps_the_five_requirements(self):
        text = Path(__file__).with_name("task.md").read_text()
        self.assertEqual(set(requirements(text)), CRITERIA)
        self.assertIn("natively disabled button need not retain focus", text)
        self.assertIn("enabled control with visible focus", text)
