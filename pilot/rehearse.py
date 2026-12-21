"""Run the supervised pilot in a disposable repository with a local provider and disposable keys."""

import argparse
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from checkpoint import FEATURE


def execute(t, work, source):
    # Use the same test fixture as the engine's drive and planning suites.
    sys.path[:0] = [str(source / "tests/py"), str(source)]
    from test_drive import FAKE, Fixture
    from test_run_planning import PREPARE

    control = Path(__file__).resolve().parent
    fx = Fixture(
        t,
        scenario={"wrong_status": 1},
        FLOW_TICKETS_PER_SESSION="1",
        FLOW_LANES="1",
        FLOW_GATE_FULL="1",
        FLOW_ON_REPAIR="stop",
        FLOW_ON_ASK_USER="stop",
        FLOW_ON_REPLAN="stop",
        FLOW_GATE_TIMEOUT="8",
        FLOW_DRIVE_MINUTES="60",
    )
    repo = fx.repo
    shutil.rmtree(repo.path("plans/f"))
    repo.path("web/src").mkdir(parents=True)
    repo.path("web/test").mkdir()
    repo.path("web/test/.keep").write_text("")
    repo.path("web/src/.keep").write_text("")
    repo.path("build.py").write_text(
        'from pathlib import Path\nassert Path("web/src").is_dir()\nprint("built")\n'
    )
    repo.commit("fixture project")
    name = FEATURE
    scope = runpy.run_path(str(control / "adapter/claude"))["ROUTING_SCOPE"]
    criteria = ["reset-active", "retained-city", "latest-search", "idle-reset", "rtl-access"]
    requirements = "\n".join(
        line for line in (control / "task.md").read_text().splitlines() if line.startswith("Requirement:")
    )
    build, test = "python3 build.py", "python3 t.py"
    cmd = f"Mode: careful\nBuild: {build}\nTest: {test}\nTest evidence: required\nAcceptance: node plans/{name}/acceptance/run.mjs\nAcceptance criteria: {', '.join(criteria)}\n"
    checks = f"\n## Done when\n\n```check\n$ {build}\nexit 0\nprints built\n$ {test}\nexit 0\nprints ok 1\n```\n\n## Answer\n"
    spec = (
        "# Spec\nMode: careful\nGrouping: tickets 02 needs 01 and 03 needs 02. One ready and compatible start 01.\n"
        + requirements
        + "\n"
    )
    pre = (
        """import sys
if sys.argv[1] == "feature-planner":
    request = sys.stdin.read()
    if "Read-only citation correction" in request:
        print("SOURCE 2 https://docs.example/api")
        print("PLAN: READY")
        sys.exit()
"""
        + PREPARE[: PREPARE.index('    print("PLAN: READY")')]
        + f"""
    if "Revise only the existing draft" in request:
        (root / "map.md").write_text("# Map: f\\nAPI fact\\n")
    (root / "commands.md").write_text({cmd!r})
    (root / "spec.md").write_text({spec!r})
    for number, deps, letter in (("01", "-", "a"), ("02", "01", "b"), ("03", "02", "c")):
        task = f"# {{letter}}\\n\\nType: task\\nStatus: open\\nBlocked by: {{deps}}\\nTest first: no\\nTouches: web/src/work-{{number}}-{{letter}}.txt\\n\\nFixture.\\n"
        if number == "03":
            task = task.replace("web/src/work-03-c.txt", "web/test/clear-filters-integration.test.mjs")
        (root / f"tasks/{{number}}-{{letter}}.md").write_text(task + {checks!r})
    print("PLAN: READY")
    sys.exit()
if sys.argv[1] == "plan-reviewer":
    body = Path(".feature-flow/state/draft/f/map.md").read_text()
    sourced = "API fact https://docs.example/api" in body
    for n in range(1,19):
        decision = "FAIL" if n == 10 and not sourced else "PASS"
        print(f"CHECK {{n:02}} {{decision}} fixture evidence")
    print("PLAN-REVIEW: PASS" if sourced else "PLAN-REVIEW: FAIL")
    sys.exit()
"""
    )
    tester = """import {existsSync} from 'node:fs';
const ok=existsSync('web/test/clear-filters-integration.test.mjs') && ['01-a','02-b'].every(id=>existsSync('web/src/work-'+id+'.txt'));
const ids='reset-active retained-city latest-search idle-reset rtl-access'.split(' ');
if (!ok) {
  console.log('FAILED  reset-active | clear filters');
  console.log('        the clear control is present');
  console.log('        0 !== 1');
  console.log('FAILED  idle-reset | shows one control; then hides it');
  console.log('        timed out waiting for the control to appear');
}
console.log('FLOW-VERIFICATION '+JSON.stringify({status:ok?'passed':'failed',failure_type:ok?null:'product',executed:5,passed:ok?5:0,failed:ok?0:5,skipped:0,errors:0}));
console.log('FLOW-ACCEPTANCE '+JSON.stringify({passed:ok?ids:[],failed:ok?[]:ids}));
process.exitCode=ok?0:1;
"""
    fake = FAKE.replace(
        'elif agent == "flow-tester":',
        f"""elif agent == "flow-tester":
    folder=Path("plans/f/acceptance")
    folder.mkdir(exist_ok=True)
    (folder/"run.mjs").write_text({tester!r})
    git("add", "-A")
    git("commit", "-qm", "acceptance")
""",
    )
    fx.script.write_text(
        (pre + fake)
        .replace("plans/f", "plans/" + name)
        .replace("draft/f", "draft/" + name)
        .replace("Map: f", "Map: " + name)
        .replace('Path("work-%s.txt" % p.stem)', 'Path("web/test/clear-filters-integration.test.mjs" if p.stem == "03-c" else "web/src/work-%s.txt" % p.stem)')
    )
    # Exercise real Claude transport, including adapter, with a local executable in a restricted PATH.
    provider = work / "claude"
    provider.write_text(
        """#!/usr/bin/env python3
import json, subprocess, sys
if "--version" in sys.argv:
    print("offline")
    sys.exit()
role = sys.argv[sys.argv.index("--agent")+1]
prompt=sys.stdin.read()
reply={"is_error":False,"subtype":"success","type":"result","result":"fixture"}
if role=="flow-scout" and "--json-schema" in sys.argv:
    scope="""
        + repr(list(scope))
        + """
    role_prompt=json.loads(sys.argv[sys.argv.index("--agents")+1])[role]["prompt"]
    assert json.dumps(scope) in role_prompt
    reply["structured_output"]=dict(route="careful",scope=scope,risk="normal",reason="offline")
else:
    out=subprocess.check_output([sys.executable, """
        + repr(str(fx.script))
        + """,role,"fixture"],text=True,input=prompt).strip()
    reply["result"]=out
    if "--json-schema" in sys.argv:
        lines=out.splitlines()
        last=lines.pop()
        if last=="STATUS: done": last=""
        reply["structured_output"]=dict(body="\\n".join(lines) or "fixture",status="fail" if last=="PLAN-REVIEW: FAIL" else "done",evidence="fixture",engineering=[],ask="",verdict=last)
print(json.dumps(reply))
"""
    )
    provider.chmod(0o700)
    flow = work / "feature-flow"
    flow.write_text('#!/bin/sh\nexec python3 -B -m feature_flow "$@"\n')
    flow.chmod(0o700)
    # Expose only the local tools to the temporary checkout, never an installed model CLI.
    for name_on_path in ("age", "age-keygen", "git", "node"):
        path = shutil.which(name_on_path)
        if not path:
            raise SystemExit("Missing " + name_on_path)
        (work / name_on_path).symlink_to(Path(path).absolute())
    env = {
        k: v
        for k, v in fx.env().items()
        if k in ("TMPDIR", "LANG", "CLAUDE_HOME", "AGENTS_HOME", "FEATURE_FLOW_HOME") or k.startswith("FLOW_")
    }
    env.pop("FLOW_INVOKE", None)
    env.update(
        HOME=str(work),
        BASELINE=repo.head(),
        GITHUB_SHA="a" * 40,
        PYTHONPATH=str(source),
        PYTHONDONTWRITEBYTECODE="1",
        GIT_AUTHOR_NAME="Fixture",
        GIT_AUTHOR_EMAIL="fixture@example.org",
        GIT_COMMITTER_NAME="Fixture",
        GIT_COMMITTER_EMAIL="fixture@example.org",
        PATH=os.pathsep.join((str(work), str(Path(sys.executable).parent), os.defpath)),
    )
    if shutil.which("claude", path=env["PATH"]) != str(provider):
        raise SystemExit("Local provider unavailable")
    if not subprocess.check_output(["node", "--version"], env=env, text=True).startswith("v24."):
        raise SystemExit("Node 24 is required")
    pilot = work / "pilot"
    shutil.copytree(control, pilot)
    key = work / "key"
    subprocess.run(["age-keygen", "-o", str(key)], env=env, check=True, stderr=subprocess.DEVNULL)
    (pilot / "recipient.txt").write_bytes(subprocess.check_output(["age-keygen", "-y", str(key)], env=env))
    for i, op in enumerate(
        ["preflight", "restore-test", "plan", "approve", "resume", "resume", "resume", "receipt"], 1
    ):
        folder = work / str(i)
        folder.mkdir()

        def run(*cmd, folder=folder, **kw):
            return subprocess.run(cmd, env=env, cwd=folder, check=kw.pop("check", True), **kw)

        env.update(
            OPERATION="publish" if op == "receipt" else op,
            PRIOR_RUN="" if op in ("preflight", "plan") else str(i - 1),
            GITHUB_RUN_ID=str(i),
        )
        run("git", "clone", "-q", str(repo.dir), "target")
        run("git", "-C", "target", "switch", "-qc", "ai/" + name)
        run("git", "-C", "target", "remote", "remove", "origin")
        if env["PRIOR_RUN"]:
            shutil.copy(work / str(i - 1) / "checkpoint.age", folder)
            env["CHECKPOINT_KEY"] = key.read_text()
            run(sys.executable, pilot / "checkpoint.py", "restore")
            env.pop("CHECKPOINT_KEY")
        if op == "receipt":
            assert (
                "GH_TOKEN" not in env and not run("git", "-C", "target", "remote", capture_output=True).stdout
            )
            r = json.loads((folder / "private" / env["PRIOR_RUN"] / "result.json").read_text())
            env["REVIEWED"] = " ".join(
                [r["revision"], r["delivery_id"], str(r["attempt"]), *r["approved_scope"]]
            )
            # Without a token only local receipt verification is possible. No publication flag.
            run(sys.executable, pilot / "publish.py")
            print("PASS offline receipt verified. Stopped before publication.", flush=True)
            break
        resp = run(sys.executable, pilot / "run.py", check=False)
        result = folder / "private" / str(i)
        if op in ("plan", "approve", "resume"):
            r = json.loads((result / "result.json").read_text())
            print(
                op,
                {k: r.get(k) for k in ("status", "attempt", "terminal_reason", "selected_route")},
                flush=True,
            )
        resp.check_returncode()
        if op in ("plan", "approve", "resume"):
            assert r["attempt"] == i - 2
            assert (result / "retro.json.exit").read_text() == (result / "retro.md.exit").read_text() == "0"
            assert json.loads((result / "retro.json").read_text())["outcome"] == r["outcome"]
            if op == "plan":
                record = folder / "target/.feature-flow/state" / f"reviewed-{name}.json"
                receipt = json.loads(record.read_text())
                assert receipt["corrected"] == [10]
                assert r["plan_revision"]["docs_fix"]["previous_digest"] != receipt["digest"]
                assert r["execution_policy"]["FLOW_PLAN_DOCS_FIX"] == "1"
                checks = receipt["checks"]
                assert all(checks[str(n)]["decision"] == "PASS" for n in range(1, 19))
                assert r["selected_route"] == "careful"
                assert r["exit_code"] == 10
                env["APPROVAL"] = r["approval_digest"]
            elif op == "approve":
                assert r["exit_code"] == 15 and r["terminal_reason"] == "ticket_status_mismatch"
            elif i == 7:
                assert r["outcome"]["delivery_accepted"] and r["exit_code"] == 0
            else:
                assert r["exit_code"] == 15
        if op != "restore-test":
            run(sys.executable, pilot / "checkpoint.py", "seal")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="trusted Feature Flow checkout with tests/py")
    source = parser.parse_args().source.resolve()
    if not (source / "tests/py/test_drive.py").is_file() or not (source / "feature_flow").is_dir():
        parser.error("provide a Feature Flow source checkout")
    if not __debug__:
        parser.error("run without optimization to enable all checks")
    case = unittest.TestCase()
    try:
        with tempfile.TemporaryDirectory() as temp:
            execute(case, Path(temp).resolve(), source)
    finally:
        case.doCleanups()
