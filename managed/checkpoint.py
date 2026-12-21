"""Private, encrypted checkpoints: Git history, engine state and raw evidence. Never Git config.

The recipient is this controller's own general key (repository variable), never the pilot's.
"""

import json
import subprocess
import tarfile
from pathlib import Path

from .contract import ContractError, require

PILOT_RECIPIENT = Path(__file__).resolve().parents[1] / "pilot" / "recipient.txt"
ROOTS = ("private", "state")


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def clean(repo):
    return not git(repo, "status", "--porcelain", "--untracked-files=all")


def check_recipient(recipient):
    require(recipient.startswith("age1") and len(recipient.split()) == 1, "set an age recipient for managed checkpoints")
    pilot = PILOT_RECIPIENT.read_text().strip() if PILOT_RECIPIENT.exists() else ""
    require(recipient != pilot, "managed checkpoints must not reuse the pilot recipient")
    return recipient


def _regular(member):
    require(member.isfile() or member.isdir(), "unsupported checkpoint entry")
    parts = Path(member.name).parts
    require(parts and parts[0] in ROOTS and ".." not in parts and not member.name.startswith("/"),
            "unexpected checkpoint entry")
    return member


def seal(*, target, evidence, manifest, recipient, archive):
    """Write manifest and history bundle into evidence, then encrypt evidence and engine state."""
    evidence, target = Path(evidence), Path(target)
    (evidence / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
    git(target, "bundle", "create", str(evidence / "history.bundle"), "HEAD")
    plain = Path(archive).with_suffix(".tar.gz")
    state = target / ".feature-flow" / "state"
    with tarfile.open(plain, "w:gz") as tar:
        for folder, name in ((evidence, "private"), (state, "state")):
            if not folder.exists():
                continue
            for path in (folder, *sorted(folder.rglob("*"))):
                require(not path.is_symlink(), "symlink in checkpoint")
                info = tar.gettarinfo(str(path), arcname=str(Path(name) / path.relative_to(folder)))
                if info.islnk():  # the engine hard-links its latest gate log: store each copy whole
                    info.type, info.linkname, info.size = tarfile.REGTYPE, "", path.stat().st_size
                if info.isfile():
                    with path.open("rb") as handle:
                        tar.addfile(_regular(info), handle)
                else:
                    tar.addfile(_regular(info))
    subprocess.run(["age", "-r", check_recipient(recipient), "-o", str(archive), str(plain)], check=True)
    plain.unlink()


def open_archive(*, archive, identity, into):
    """Decrypt and unpack into a fresh folder. Tampered ciphertext or odd entries stop."""
    into = Path(into)
    into.mkdir(parents=True)
    plain = into / "checkpoint.tar.gz"
    done = subprocess.run(["age", "-d", "-i", "-", "-o", str(plain), str(archive)],
                          input=identity.strip() + "\n", text=True, capture_output=True)
    require(done.returncode == 0, "checkpoint cannot be decrypted (wrong key or tampered)")
    try:
        with tarfile.open(plain) as tar:
            for member in tar:
                tar.extract(_regular(member), into, filter="data")
    except (tarfile.TarError, OSError) as error:
        raise ContractError("checkpoint archive is damaged") from error
    plain.unlink()
    saved = into / "private" / "manifest.json"
    require(saved.is_file(), "checkpoint has no manifest")
    return json.loads(saved.read_text())


def restore_history(*, unpacked, target, saved, branch):
    """Recreate the exact saved commit and engine state in a fresh checkout."""
    unpacked, target = Path(unpacked), Path(target)
    git(target, "fetch", "--quiet", "--no-tags", str(unpacked / "private" / "history.bundle"), "HEAD")
    require(git(target, "rev-parse", "FETCH_HEAD") == saved["head"], "checkpoint head mismatch")
    done = subprocess.run(["git", "merge-base", "--is-ancestor", saved["baseline"], "FETCH_HEAD"], cwd=target)
    require(done.returncode == 0, "checkpoint history does not contain the baseline")
    git(target, "switch", "--quiet", "-C", branch, "FETCH_HEAD")
    state = target / ".feature-flow" / "state"
    if (unpacked / "state").exists():
        require(not state.exists(), "unexpected engine state in the fresh checkout")
        state.parent.mkdir(exist_ok=True)
        (unpacked / "state").rename(state)
    require(clean(target), "restored worktree differs from the saved commit")
