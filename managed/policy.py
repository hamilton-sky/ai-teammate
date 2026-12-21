"""Trusted per-target policy. It lives in this controller repo, never in the target.

managed/targets/<repo>.json is reviewed on this repo's protected main. The target's own files
cannot widen what is published, which checks count or how the engine is configured.
"""

import fnmatch
import json
import re
from pathlib import Path

from .contract import require

TARGETS = Path(__file__).with_name("targets")
NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
FEATURE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,200}")
WORKFLOW = re.compile(r"[A-Za-z0-9 ._()/:-]{1,100}")
PATH_GLOB = re.compile(r"[A-Za-z0-9._/*-]{1,200}")

# Engine settings a policy may fix, with the values allowed. Everything else is refused. Skywrights 0.76.0
# keeps a few SKYWRIGHTS_* settings and refuses to start while any FLOW_* is set; a re-plan always stops
# under `run --ci`, and lanes, gates and tickets per session come from commands.md or the mode.
ENGINE_SETTINGS = {
    "SKYWRIGHTS_DRIVE_MINUTES": re.compile(r"[1-9][0-9]{0,2}"),
    # A trusted target may let the product-owner agent answer questions (po) and the engine repair a plan
    # gap without relaxing any check (allow). Both are logged and shown on the job summary and the draft.
    "SKYWRIGHTS_ON_ASK_USER": re.compile(r"stop|po"),
    "SKYWRIGHTS_ON_REPAIR": re.compile(r"stop|allow"),
}
DEFAULT_ENGINE = {"SKYWRIGHTS_UNATTENDED": "1", "SKYWRIGHTS_DRIVE_MINUTES": "60", "SKYWRIGHTS_ON_ASK_USER": "stop",
                  "SKYWRIGHTS_ON_REPAIR": "stop"}
ENGINE_PREFIXES = ("FLOW_", "SKYWRIGHTS_", "FEATURE_FLOW_")

# Engine sessions one producer job may run: the first, then automatic resumes after time or ticket handoffs.
MAX_SESSIONS = 8
DEFAULT_SESSIONS = 4

KEYS = {"repository", "base", "setup", "node", "checks", "pr_checks", "wait_minutes", "paths", "engine",
        "quick_publication", "max_sessions", "auto_publish"}
FORBIDDEN = (".github/", ".skywrights/", ".feature-flow/", ".git/", ".gitmodules", ".claude/", ".agents/")


def validate(raw, owner, name):
    """Return a normalized policy or raise ContractError. Unknown or unsafe values stop."""
    require(not (isinstance(raw, dict) and "flow" in raw), "rename the policy key flow to engine and use SKYWRIGHTS_ names")
    require(isinstance(raw, dict) and set(raw) <= KEYS, f"unknown policy keys: {sorted(set(raw) - KEYS)}")
    require(raw.get("repository") == f"{owner}/{name}", "policy names another repository")
    base = raw.get("base", "main")
    require(isinstance(base, str) and BRANCH.fullmatch(base) and ".." not in base, "bad base branch")
    setup = raw.get("setup", "")
    require(isinstance(setup, str) and "\0" not in setup and len(setup) <= 2000, "bad setup command")
    node = raw.get("node", "")
    require(node == "" or (isinstance(node, str) and re.fullmatch(r"[0-9]{2}", node)), "bad node version")
    checks = raw.get("checks")
    require(isinstance(checks, list) and checks and len(set(checks)) == len(checks), "list the required checks")
    require(all(isinstance(c, str) and WORKFLOW.fullmatch(c) for c in checks), "bad check name")
    pr_checks = raw.get("pr_checks", [])
    require(isinstance(pr_checks, list) and all(isinstance(c, str) and WORKFLOW.fullmatch(c) for c in pr_checks)
            and not set(pr_checks) & set(checks), "bad pr_checks")
    wait = raw.get("wait_minutes", 30)
    require(type(wait) is int and 1 <= wait <= 120, "wait_minutes must be 1 to 120")
    paths = raw.get("paths")
    require(isinstance(paths, list) and paths, "list the approved publication paths")
    for glob in paths:
        require(isinstance(glob, str) and PATH_GLOB.fullmatch(glob) and not glob.startswith("/")
                and ".." not in glob.split("/") and glob not in ("*", "**", "**/*")
                and not glob.startswith(FORBIDDEN) and not glob.startswith("*"), f"unsafe path pattern {glob!r}")
    settings = dict(DEFAULT_ENGINE)
    extra = raw.get("engine", {})
    require(isinstance(extra, dict), "engine must be an object")
    for key, value in extra.items():
        require(key in ENGINE_SETTINGS and isinstance(value, str) and ENGINE_SETTINGS[key].fullmatch(value),
                f"engine setting {key} is not allowed with that value")
        settings[key] = value
    quick = raw.get("quick_publication", False)
    require(quick is False or quick is True, "quick_publication must be true or false")
    sessions = raw.get("max_sessions", DEFAULT_SESSIONS)
    require(type(sessions) is int and 1 <= sessions <= MAX_SESSIONS, f"max_sessions must be 1 to {MAX_SESSIONS}")
    auto = raw.get("auto_publish", False)
    require(auto is False or auto is True, "auto_publish must be true or false")
    return {"repository": raw["repository"], "base": base, "setup": setup, "node": node, "checks": checks,
            "pr_checks": pr_checks, "wait_minutes": wait, "paths": paths, "engine": settings,
            "quick_publication": quick, "max_sessions": sessions, "auto_publish": auto}


def require_no_legacy_settings(environ):
    """A stray FLOW_* on the runner would make the engine refuse to start later with a less clear error."""
    stray = sorted(k for k in environ if k.startswith(("FLOW_", "FEATURE_FLOW_")))
    require(not stray, f"remove the old engine settings from the environment: {', '.join(stray[:5])}")


def load(owner, name, folder=TARGETS):
    require(NAME.fullmatch(name or "") and name not in (".", ".."), "bad repository name")
    path = Path(folder) / f"{name}.json"
    require(path.is_file() and not path.is_symlink(), f"no managed policy for {owner}/{name}")
    return validate(json.loads(path.read_text()), owner, name)


def allowed(path, patterns):
    """True when a changed path matches an approved pattern and no forbidden location."""
    if path.startswith(FORBIDDEN) or "/.github/" in path or path.startswith("/") or ".." in path.split("/"):
        return False
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)
