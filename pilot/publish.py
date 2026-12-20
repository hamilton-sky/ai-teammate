"""Only run in a fresh dispatch. Never run target code in this job."""

import json
import os
import re
import subprocess
import time

from checkpoint import BRANCH, EVIDENCE, FEATURE, REPO, TARGET, git, require
from evidence import read_result


def command():
    revision, identity, attempt, *scope = os.environ["REVIEWED"].split()
    base = os.environ["BASELINE"]
    results = EVIDENCE / os.environ["PRIOR_RUN"]
    require(
        re.fullmatch(r"[a-f0-9]{40}", revision) and revision == git("rev-parse", "HEAD"),
        "reviewed revision mismatch",
    )
    require(
        len(set(scope)) >= 2 and all(re.fullmatch(r"[0-9]+", ticket) for ticket in scope),
        "supply all reviewed ticket numbers",
    )
    for name in ("result.json", "retro.md", "retro.json"):
        require(
            (results / (name + ".exit")).read_text() == "0" and (results / name).stat().st_size,
            "missing successful evidence",
        )
    result = read_result(results, revision)
    retro = json.loads((results / "retro.json").read_text())
    require(
        result["outcome"] == retro["outcome"] and result["outcome"]["delivery_accepted"] is True
        and result["outcome"]["acceptance"] == "passed",
        "disagreement between Retro and execution",
    )
    # Check intermediate commits too. No workflow, credential or project policy changes.
    names = git("log", "--no-renames", "--format=", "--name-only", base + "..HEAD").splitlines()
    require(
        all(not name or name.startswith(("web/src/", "web/test/", f"plans/{FEATURE}/")) for name in names),
        "unexpected files in delivery history",
    )
    require(not git("rev-list", "--merges", base + "..HEAD"), "unexpected merge")
    return [
        "feature-flow",
        "publish",
        FEATURE,
        "--delivery-id",
        identity,
        "--attempt",
        attempt,
        "--revision",
        revision,
        "--baseline",
        base,
        "--approval",
        os.environ["APPROVAL"],
        "--result",
        str(results / "result.json"),
        "--run-exit",
        "0",
        *["--ticket=" + ticket for ticket in scope],
    ]


def verify(cmd):
    receipt = json.loads(subprocess.check_output(cmd, cwd=TARGET, text=True))
    require(receipt["verified"] is True, "delivery receipt rejected")
    return receipt


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/" + path]))


def publish(cmd):
    revision = git("rev-parse", "HEAD")
    base = os.environ["BASELINE"]
    require(api("git/ref/heads/main")["object"]["sha"] == base, "main moved")
    # Create only. A retry can reuse this exact branch, never advance or replace it.
    url = f"https://github.com/{REPO}.git"
    remote = git("ls-remote", url, "refs/heads/" + BRANCH)
    if not remote:
        subprocess.run(["gh", "auth", "setup-git", "--hostname", "github.com"], check=True)
        git("push", "--force-with-lease=refs/heads/" + BRANCH + ":", url, "HEAD:refs/heads/" + BRANCH)
    else:
        require(remote.split()[0] == revision, "branch already exists at another revision")
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        runs = api(f"actions/workflows/ci.yml/runs?event=push&head_sha={revision}")["workflow_runs"]
        matching = [r for r in runs if r["head_branch"] == BRANCH and r["head_sha"] == revision]
        if matching and matching[0]["status"] == "completed":
            require(matching[0]["conclusion"] == "success", "Baatra CI failed")
            print("Independent checks", matching[0]["html_url"])
            break
        time.sleep(15)
    else:
        raise SystemExit("no green Baatra push CI on reviewed revision within 30 minutes")
    require(api("git/ref/heads/main")["object"]["sha"] == base, "main moved during CI")
    draft = cmd + ["--draft", "--repo", REPO, "--head", BRANCH, "--base", "main"]
    url = verify(draft)["draft"]
    require(verify(draft)["draft"] == url, "draft reuse failed")
    print("Verified draft", url)


if __name__ == "__main__":
    args = command()
    verify(args)
    if os.environ.get("GH_TOKEN"):
        publish(args)
