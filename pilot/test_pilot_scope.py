"""Scope drift must stop even when no provider credentials are available."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pilot_scope


class PilotScopeTests(unittest.TestCase):
    def test_every_path_required_once(self):
        task = pilot_scope.checked_task()
        for path in pilot_scope.ROUTING_SCOPE:
            row = f"Scope: {path}\n"
            for bad in (task.replace(row, ""), task + row):
                with (
                    self.subTest(path=path),
                    patch.object(Path, "read_text", return_value=bad),
                    self.assertRaisesRegex(SystemExit, "scope mismatch"),
                ):
                    pilot_scope.checked_task()

    def test_extra_paths_and_missing_command(self):
        task = pilot_scope.checked_task()
        for bad in (
            task + "Scope: web/src/Register.tsx\n",
            task + "Add web/test/extra.mjs.",
            task + "Use web/test/../src/App.tsx",
            task + "Use web/test/*.test.mjs",
            task.replace("Acceptance: node ", "node "),
        ):
            with (
                patch.object(Path, "read_text", return_value=bad),
                self.assertRaisesRegex(SystemExit, "scope"),
            ):
                pilot_scope.checked_task()

    def test_controller_stops_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            control = root / "pilot"
            shutil.copytree(Path(__file__).parent, control)
            task = control / "task.md"
            task.write_text(
                task.read_text().replace("Scope: " + pilot_scope.PLAN + "map.md\n", "")
            )
            subprocess.run(["git", "init", "-q", "target"], cwd=root, check=True)
            for name in ("feature-flow", "claude"):
                binary = root / name
                binary.write_text("#!/bin/sh\ntouch ../called\nexit 1\n")
                binary.chmod(0o700)
            for op in ("preflight", "plan", "approve", "resume"):
                env = dict(
                    os.environ,
                    PATH=tmp + os.pathsep + os.environ["PATH"],
                    GITHUB_RUN_ID=op,
                    OPERATION=op,
                    BASELINE="a" * 40,
                )
                env.pop("GITHUB_STEP_SUMMARY", None)
                result = subprocess.run(
                    [sys.executable, "-B", control / "run.py"],
                    cwd=root,
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Pilot scope mismatch", result.stderr)
                self.assertFalse((root / "called").exists())
