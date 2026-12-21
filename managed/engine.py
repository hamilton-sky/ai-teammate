"""Call the pinned engine CLI as a subprocess and keep its exact output outside the target tree."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from .contract import ContractError, require

PROFILE = Path(__file__).with_name("engine.json")

# Options each command must offer before credentials or paid work are used.
REQUIRED_OPTIONS = {
    "run": ("--ci", "--task", "--feature", "--route", "--launcher", "--approve", "--resume"),
    "publish": ("--delivery-id", "--attempt", "--revision", "--baseline", "--approval", "--ticket",
                "--quick-file", "--result", "--run-exit", "--draft", "--repo", "--head", "--base"),
    "retro": ("--strict", "--format"),
}


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def load_profile(path=PROFILE):
    profile = json.loads(Path(path).read_text())
    require(set(profile) == {"executable", "version", "wheel", "sha256"}, "unexpected engine profile keys")
    require(profile["executable"] in ("feature-flow", "skywrights"), "unknown engine executable")
    return profile


class Engine:
    """One trusted executable, by absolute path. No fallback to another binary."""

    def __init__(self, executable, version, env=None):
        path = shutil.which(executable, path=(env or os.environ).get("PATH"))
        require(path, f"engine executable {executable} not found")
        self.path = str(Path(path).resolve())
        self.version = version
        self.env = dict(env or os.environ)

    def _out(self, *args):
        done = subprocess.run([self.path, *args], capture_output=True, text=True, env=self.env,
                              stdin=subprocess.DEVNULL, check=False)
        return done.returncode, done.stdout + done.stderr

    def preflight(self):
        """Version and command surface, before any credential is handed over."""
        rc, text = self._out("--version")
        require(rc == 0 and text.split()[-1:] == [self.version], f"engine version is not {self.version}")
        for command, options in REQUIRED_OPTIONS.items():
            rc, text = self._out(command, "--help")
            missing = [o for o in options if o not in text]
            require(rc == 0 and not missing, f"engine {command} lacks {' '.join(missing) or 'help'}")
        rc, text = self._out("doctor", "--help")
        require("--portable" in text, "engine doctor lacks --portable")
        return {"path": self.path, "version": self.version}

    def capture(self, folder, name, args, cwd, env=None):
        """Run one command; save stdout, stderr and the real exit beside each other in folder."""
        folder = Path(folder)
        require(not Path(cwd).resolve().is_relative_to(folder.resolve()) and
                not folder.resolve().is_relative_to(Path(cwd).resolve()), "evidence must live outside the target")
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        with (folder / name).open("wb") as out, (folder / (name + ".err")).open("wb") as err:
            rc = subprocess.run([self.path, *args], cwd=cwd, env=env or self.env, stdout=out, stderr=err,
                                stdin=subprocess.DEVNULL, check=False).returncode
        (folder / (name + ".exit")).write_text(str(rc))
        return rc


def run_args(feature, task=None, approve=None, resume=False, launcher="claude"):
    """The documented managed call. The task is one argv element, never shell text."""
    if resume:
        return ["run", "--ci", "--launcher", launcher, "--resume", feature]
    require(isinstance(task, str) and task.strip(), "a task is required")
    args = ["run", "--ci", "--launcher", launcher, "--feature", feature, "--route", "auto", "--task", task]
    if approve:
        args += ["--approve", approve]
    return args


def publish_args(feature, *, delivery_id, attempt, revision, baseline, result_file, run_exit,
                 approval=None, tickets=(), quick_files=()):
    """Verify-only by default. A draft is added by the publisher only."""
    args = ["publish", feature, "--delivery-id", delivery_id, "--attempt", str(attempt),
            "--revision", revision, "--baseline", baseline, "--result", str(result_file),
            "--run-exit", str(run_exit)]
    if quick_files:
        require(not approval and not tickets, "Quick verification takes files, not a plan")
        args += [f"--quick-file={name}" for name in quick_files]
    else:
        require(approval and tickets, "planned verification needs the approval and every ticket")
        args += ["--approval", approval, *[f"--ticket={t}" for t in tickets]]
    return args


def read_exit(folder, name):
    text = (Path(folder) / (name + ".exit")).read_text().strip()
    try:
        return int(text)
    except ValueError as error:
        raise ContractError(f"unreadable exit for {name}") from error
