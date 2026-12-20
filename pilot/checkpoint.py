"""Persist only commit history, private state and run evidence. Never archive Git config."""

import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path.cwd()
TARGET = ROOT / "target"
STATE = TARGET / ".feature-flow/state"
EVIDENCE = ROOT / "private"
ARCHIVE = ROOT / "checkpoint.age"
FEATURE = "discovery-clear-filters-v2"
BRANCH = "ai/" + FEATURE
REPO = "hamilton-sky/baatra"
CONTROL = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=TARGET, text=True).strip()


def clean():
    return not git("status", "--porcelain", "--untracked-files=all")


def seal():
    manifest = {
        "run": os.environ["GITHUB_RUN_ID"],
        "controller": os.environ["GITHUB_SHA"],
        "base": os.environ["BASELINE"],
        "head": git("rev-parse", "HEAD"),
        "operation": os.environ["OPERATION"],
        "clean": clean(),
    }
    (EVIDENCE / "manifest.json").write_text(json.dumps(manifest))
    git("bundle", "create", str(EVIDENCE / "history.bundle"), "HEAD")
    with tarfile.open("private.tar.gz", "w:gz", dereference=True) as archive:
        for folder, name in [(EVIDENCE, "private"), (STATE, "state")]:
            if folder.exists():
                require(folder.resolve() == folder, "unexpected checkpoint path")
                # The latest gate log is a hard link. Store each copy as a regular file.
                for path in (folder, *folder.rglob("*")):
                    require(not path.is_symlink(), "symlink in checkpoint")
                    archive.add(
                        path, arcname=Path(name) / path.relative_to(folder), recursive=False, filter=regular
                    )
    subprocess.run(["age", "-R", CONTROL / "recipient.txt", "-o", ARCHIVE, "private.tar.gz"], check=True)


def regular(member):
    require(member.isfile() or member.isdir(), "unsupported checkpoint entry")
    require(member.name.split("/", 1)[0] in ("private", "state"), "unexpected checkpoint entry")
    return member


def restore():
    key = os.environ.pop("CHECKPOINT_KEY")
    subprocess.run(
        ["age", "-d", "-i", "-", "-o", "prior.tar.gz", ARCHIVE],
        input=key.strip() + "\n",
        text=True,
        check=True,
    )
    ARCHIVE.unlink()
    with tarfile.open("prior.tar.gz") as archive:
        for item in archive:
            archive.extract(regular(item), filter="data")
    saved = json.loads((EVIDENCE / "manifest.json").read_text())
    require(
        saved["run"] == os.environ["PRIOR_RUN"]
        and saved["controller"] == os.environ["GITHUB_SHA"]
        and saved["base"] == os.environ["BASELINE"]
        and saved["clean"],
        "stale or dirty checkpoint",
    )
    allowed = {
        "restore-test": ("preflight",),
        "approve": ("plan",),
        "resume": ("approve", "resume"),
        "publish": ("approve", "resume"),
    }
    require(saved["operation"] in allowed[os.environ["OPERATION"]], "invalid checkpoint transition")
    git("fetch", "--quiet", "--no-tags", str(EVIDENCE / "history.bundle"), "HEAD")
    require(git("rev-parse", "FETCH_HEAD") == saved["head"], "checkpoint head mismatch")
    git("merge-base", "--is-ancestor", saved["base"], "FETCH_HEAD")
    git("switch", "--quiet", "-C", BRANCH, "FETCH_HEAD")
    if Path("state").exists():
        require(STATE.parent.resolve() == STATE.parent and not STATE.exists(), "unexpected state path")
        STATE.parent.mkdir(exist_ok=True)
        Path("state").rename(STATE)
    require(clean(), "restored worktree differs from commit")


if __name__ == "__main__":
    if sys.argv[1] == "restore":
        restore()
    else:
        seal()
