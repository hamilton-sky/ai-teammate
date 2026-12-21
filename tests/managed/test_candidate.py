"""Compatibility of a new engine build (Skywrights) with this connector. Gated and offline.

Pending until a trusted local build exists. Supply it explicitly:

    SKYWRIGHTS_WHEEL=/path/to/skywrights-X-py3-none-any.whl \
    SKYWRIGHTS_WHEEL_SHA256=<sha256 of that file> \
    SKYWRIGHTS_EXECUTABLE=skywrights        # or a legacy alias such as feature-flow
    python3 -m unittest tests.managed.test_candidate

The wheel is installed without network into a fresh virtual environment outside any source tree.
Nothing is downloaded and no other binary is used as a fallback. A pass shows that the synthetic
cases agree; it does not prove interoperability with real launchers or targets.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from managed import contract, engine

WHEEL = os.environ.get("SKYWRIGHTS_WHEEL", "")
DIGEST = os.environ.get("SKYWRIGHTS_WHEEL_SHA256", "")
EXECUTABLE = os.environ.get("SKYWRIGHTS_EXECUTABLE", "skywrights")
STATE = {}


def setUpModule():
    if not WHEEL:
        raise unittest.SkipTest("candidate integration pending: set SKYWRIGHTS_WHEEL and SKYWRIGHTS_WHEEL_SHA256")
    wheel = Path(WHEEL).resolve()
    if not (wheel.is_file() and len(DIGEST) == 64 and engine.sha256(wheel) == DIGEST):
        raise AssertionError("candidate wheel missing or its SHA-256 differs from SKYWRIGHTS_WHEEL_SHA256")
    if not shutil.which("age"):
        raise unittest.SkipTest("age 1.4 is required")
    root = Path(tempfile.mkdtemp(prefix="candidate-"))
    subprocess.run([sys.executable, "-m", "venv", str(root / "venv")], check=True)
    subprocess.run([str(root / "venv/bin/python"), "-m", "pip", "install", "-q", "--no-deps", "--no-index",
                    str(wheel)], check=True)
    binary = root / "venv" / "bin" / EXECUTABLE
    if not binary.is_file():
        raise AssertionError(f"the candidate does not install {EXECUTABLE}; no fallback is used")
    version = subprocess.run([str(binary), "--version"], capture_output=True, text=True).stdout.split()[-1]
    profile = root / "engine.json"
    profile.write_text(json.dumps({"executable": EXECUTABLE, "version": version,
                                   "wheel": wheel.as_uri(), "sha256": DIGEST}))
    STATE.update(root=root, version=version, saved={k: os.environ.get(k) for k in ("PATH", "MANAGED_ENGINE_PROFILE")})
    os.environ["PATH"] = str(root / "venv" / "bin") + os.pathsep + os.environ["PATH"]
    os.environ["MANAGED_ENGINE_PROFILE"] = str(profile)


def tearDownModule():
    for key, value in STATE.get("saved", {}).items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    if STATE.get("root"):
        shutil.rmtree(STATE["root"], True)


class Candidate(unittest.TestCase):
    def test_preflight_and_aliases(self):
        eng = engine.Engine(EXECUTABLE, STATE["version"])
        eng.preflight()
        for alias in ("skywrights", "feature-flow"):
            path = Path(STATE["root"]) / "venv" / "bin" / alias
            if path.is_file():
                out = subprocess.run([str(path), "--version"], capture_output=True, text=True).stdout.split()
                self.assertEqual(out[-1:], [STATE["version"]], alias)

    def test_planned_delivery_with_handoff_and_verification(self):
        from .fixtures import World
        from .harness import dispatch, reviewed_for
        world = World(self, tickets=2)
        plan = dispatch(world, "plan", task="Build a synthetic widget")
        self.assertEqual(plan.decision, contract.APPROVAL, plan.error)
        digest = plan.producer()["approval_digest"]
        run = dispatch(world, "approve", prior=plan, approval=digest)
        while run.decision == contract.HANDOFF:
            run = dispatch(world, "resume", prior=run)
        self.assertEqual(run.decision, contract.COMPLETE, run.error)
        verified = dispatch(world, "publish", prior=run, approval=digest, reviewed=reviewed_for(run), publish=False)
        self.assertIsNone(verified.error, verified.error)

    def test_quick(self):
        from .fixtures import World
        from .harness import dispatch
        world = World(self, route="quick")
        run = dispatch(world, "plan", task="Edit the label")
        self.assertEqual(run.decision, contract.QUICK, run.error)


if __name__ == "__main__":
    unittest.main()
