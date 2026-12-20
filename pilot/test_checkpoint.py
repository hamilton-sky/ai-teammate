"""Round trip a disposable Git repo across isolated runner workspaces."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CheckpointTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            helper = root / "checkpoint.py"
            shutil.copy(Path(__file__).with_name(helper.name), helper)
            key = root / "test.key"
            one = root / "one"
            target = one / "target"
            target.mkdir(parents=True)

            def call(folder, *args, **kwargs):
                return subprocess.check_output(
                    args, cwd=folder, text=True, stderr=subprocess.PIPE, **kwargs
                ).strip()

            call(root, "age-keygen", "-o", key)
            (root / "recipient.txt").write_text(call(root, "age-keygen", "-y", key) + "\n")
            call(target, "git", "init", "-q")
            (target / ".gitignore").write_text(".feature-flow/state/\n")
            call(target, "git", "add", ".gitignore")
            call(
                target,
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "-m",
                "base",
            )
            base = call(target, "git", "rev-parse", "HEAD")
            state = target / ".feature-flow/state"
            state.mkdir(parents=True)
            (state / "attempt").write_text("example")
            os.link(state / "attempt", state / "latest")
            (one / "private").mkdir()
            env = dict(
                os.environ, GITHUB_SHA="a" * 40, GITHUB_RUN_ID="42", OPERATION="approve", BASELINE=base
            )
            call(one, sys.executable, helper, "seal", env=env)
            for label, expected in (("stale", "41"), ("fresh", "42")):
                dest = root / label
                dest.mkdir()
                call(dest, "git", "clone", "-q", target, "target")
                shutil.copy(one / "checkpoint.age", dest)
                restored = dict(env, PRIOR_RUN=expected, OPERATION="resume", CHECKPOINT_KEY=key.read_text())
                if label == "stale":
                    with self.assertRaises(subprocess.CalledProcessError) as caught:
                        call(dest, sys.executable, helper, "restore", env=restored)
                    self.assertIn("stale or dirty checkpoint", caught.exception.stderr)
                else:
                    call(dest, sys.executable, helper, "restore", env=restored)
                    self.assertEqual((dest / "target/.feature-flow/state/latest").read_text(), "example")
                    self.assertEqual(call(dest / "target", "git", "rev-parse", "HEAD"), base)


if __name__ == "__main__":
    unittest.main()
