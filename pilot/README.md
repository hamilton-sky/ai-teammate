# Supervised Baatra pilot

Run [Baatra supervised pilot](https://github.com/hamilton-sky/ai-teammate/actions/workflows/baatra-pilot.yml) on main. Only the owner may dispatch it. Each operation runs in a fresh job. The existing **AI teammate** workflow remains available for ordinary work with automatic CI repair and ready-for-review transitions.

This pilot fixes the [task](task.md), Baatra baseline, branch, controller revision across checkpoints, CLI wheel, and Claude Code version. The worker gets Claude OAuth only during execution. Only a separate publish dispatch can obtain a Baatra write token. The main-only `baatra-pilot` environment stores the checkpoint identity. The public [recipient](recipient.txt) can encrypt, never decrypt.

| Operation | Inputs and expected result |
| --- | --- |
| preflight | Default. Checks tool installation, credential presence, App read access, project setup and browser. Seals a probe. No model request. |
| restore-test | Set `prior_run` to the preflight run ID. Checks decryption, restored Git history and state on a new runner. No model request. |
| plan | Begin a fresh delivery after authorization to use Claude. Inspect the plan and provider choices before approving. An approval pause (exit 10) is expected. |
| approve | Set `prior_run` to the plan run ID and `approval` to the human-reviewed digest. Requires the multi-ticket plan and all five acceptance criteria. |
| resume | Set `prior_run` to the latest successful approve or resume run ID after a time or ticket handoff (exit 14 or 15). Runs the portable doctor first. |
| publish | Only after independent holdout, code and evidence review and permission to push. Supply the final run ID, original digest and `reviewed` as space-separated revision, delivery ID, attempt and all ticket numbers. |

A green workflow may mean a planned pause. Inspect each private result. Use a fresh dispatch for each step. Never rerun jobs, approve a digest automatically, fork an old checkpoint, or continue a completed delivery. Stop if either repository's main changes. Failed runs can retain evidence for diagnosis. They cannot seed a later dispatch.

## Before enabling a new baseline

Review the exact Baatra main commit, including CI, dependency setup and the project commands. Verify a successful `ci.yml` run for that commit. Set the `BAATRA_PILOT_BASELINE` variable to its full SHA in this repository’s main-only `baatra-pilot` environment. Run both no-model probes. Never move this pin during a delivery. New baselines need new planning and approval.

## Follow a running session

The **Run the selected session** log samples the current phase, numeric ticket and first ten characters of the Git revision every ten seconds. It prints changes and a heartbeat each minute. Fast phases can pass between samples. A dash means no numeric ticket is available. These observations cannot authorize a handoff or publication.

The log also shows new `STATUS-MISMATCH`, `STATUS-RETRY` and `STATUS-REPEATED` events. For a submitted ticket that should be resolved, inspect the encrypted evidence before resuming. A first eligible mismatch can produce `ticket_status_mismatch` with exit 15. A repeated mismatch reports `ticket_status_repeated` and stops for operator review. No automatic rerun occurs.

The job summary separates the controller checks from the producer status, exit and known terminal reason. A passed controller with a paused producer is still a handoff. Unknown labels are withheld. The controller keeps raw output, ticket text, prompts, free-form findings and diagnostics out of progress messages.

## Inspect each private attempt

Use GitHub CLI, jq, Python 3.13 and age 1.4. Keep the identity file at `~/.config/ai-teammate/baatra-pilot.agekey` private. On a trusted machine, from this repo, run:

```sh
folder=$(bash pilot/inspect.sh "$RUN_ID")
cat "$folder/private/manifest.json"
ls "$folder/private/$RUN_ID"
```

The encrypted artifact expires after seven days. Keep evidence off public logs and out of Git. Inspect the source commit bundle in `private/history.bundle`, raw stdout in `private/<run ID>/result.json`, stderr, real exit codes, Retro JSON and Markdown, draft in `state/draft/discovery-clear-filters-v2/` and complete `state/exports/` directory. Do not execute unreviewed artifacts on your workstation. A failed or missing report is a pilot finding.

The publisher verifies the exact saved receipt and independent inputs, limits paths, creates only `ai/discovery-clear-filters-v2` or reuses the identical head, waits up to 30 minutes for Baatra push CI and verifies draft reuse. No automatic repair, ready, merge or deploy step exists. Review all commits before authorizing a public push. A CI failure after the push leaves the branch for inspection.

For local checkpoint tests, put age and age-keygen 1.4 on PATH and use `python3 pilot/test_checkpoint.py`. The test uses a disposable key, no account secrets and no model.

## Claude planning and recovery

Feature Flow 0.75.11 owns Claude response validation. The controller installs the published wheel by URL and SHA-256. The planner may introduce one terminal JSON block with a short explanation. Feature Flow keeps that explanation in the findings. Routing requires JSON. When a successful named planner, builder or reviewer omits structured output, its complete role footer must pass the original and structured checks. The [pilot adapter](adapter/claude) supplies the nine initial assessment paths only to the structured routing scout. It passes planner, reviewer, builder and tester prompts through unchanged and never parses or edits replies. The [task](task.md) defines the Baatra-specific requirements.

The engine corrects at most one redundant field per reply. An empty question without a consultation is omitted. A single identical trailing verdict in the JSON body is removed. Alternatively, one overlong informational reason may use a short sentence in the notice while retaining its full explanation in the reply. All validation runs after correction. Inspect private diagnostics for correction reasons. No additional model call is needed.

Approval requires exactly three dependent tickets, Careful mode with the base gate, full checks and two reviewers, all five requested criteria, the feature acceptance runner and matching Retro evidence. Every criterion must be new. Leave the draft acceptance directory absent or empty so the independent tester writes the suite. Approve, resume and publish require the newest plan or execution run on this controller revision. A later failed delivery session closes the old chain. Resume also requires a verified pause with exit 14 or 15.

The controller enables `FLOW_CLAUDE_STRUCTURED`, `FLOW_PLAN_REVISIONS`, `FLOW_PLAN_CHECKLIST` and `FLOW_PLAN_DOCS_FIX` for each producer call. Inspect all 18 numbered review decisions, including the evidence for each pass and the correction for each failure. Grouping, story structure, hidden Answer proof and a valid negative draft review share one planner revision per job. Careful mode uses dependent standalone tickets with individual verification and review. Feature Flow archives the rejected draft and findings under state/revision-*.json and requires another independent review before approval. After the normal revision, only an isolated check 10 failure with clean automated checks can receive one citation correction. The planner proposes links read-only. Feature Flow appends at most eight HTTPS links to existing map.md lines, records the prior review in plan_revision.docs_fix and requires a fresh independent review of all 18 checks. Any other second rejection, malformed proposal or final rejection stops the job. Human approval and publication remain separate decisions.

Preflight and each session compare the task’s Scope lines with the fixed inventory in `pilot_scope.py` before launching Feature Flow. Missing, duplicate or extra entries and unlisted file references stop the session. The 23 assessment paths include map.md, ticket files, separate tests, proof helpers and reserved tester outputs. The existing project commands and verification script are read-only inputs. Feature Flow still compares the actual responses and stops on scope changes. The reviewed ticket paths and approval digest govern implementation. Before accepting a plan or applying approval, the controller requires ticket 03 to list the integration test and only optional proof-lib.mjs and stale-proof.mjs helpers. Feature Flow checks the actual build footprint. A production defect goes back to 01 or 02 for review.

Inspect private/&lt;run ID&gt;/response-*.json inside the encrypted checkpoint for automatic routing diagnostics and rejected JSON responses. Keep these files private. Start a new trial after a controller upgrade and never reuse checkpoints from a different controller revision.

With the pinned Feature Flow wheel and age 1.4 on PATH, run `python3 -B -m unittest discover -s pilot` from the controller root. Tests use disposable keys and a local provider fixture.

Before implementation, a missing control should fail an observed count assertion on a ready page. Feature Flow can recognize an indented appearance assertion under a named failed case when a matching zero-versus-one assertion and both structured reports corroborate it. Browser, network and runner interruptions still stop verification. The offline rehearsal includes this baseline failure and requires a clean final pass.

### Offline controller rehearsal

Use Python 3.13 on macOS or Linux with Git, Node 24, age 1.4 and age-keygen on PATH. Supply a trusted Feature Flow source checkout matching the controller pin, including `tests/py`. From the controller root run

```sh
python3 -B pilot/rehearse.py /path/to/feature-flow
```

The rehearsal creates disposable repositories and keys. A local executable simulates Claude responses through the actual adapter. The run checks encrypted restore, automatic routing, 18 plan-review decisions, approval of a synthetic digest, independent acceptance setup, a deliberate ticket status mismatch and recovery, and three ordered tickets across separate worktrees. It checks strict Retro JSON and Markdown on every producer attempt. A final clean restore verifies the local delivery receipt without credentials or a Git remote. The script stops before publication.

This exercises the controller and Feature Flow together. The synthetic tests check fixture files. Baatra browser behavior, live provider quality, GitHub permissions, hosted CI and publication still require separate supervised validation.

### Supervised status correction

Exit 15 with `ticket_status_mismatch` is a checkpoint for inspection. Check the submitted work, tests, scope, status change and attempt note. If the proof supports a correction, dispatch `resume` from that successful job. Feature Flow rechecks the revision and limits the correction to one ticket status commit. The original approval, review and acceptance gates still apply. A repeated mismatch or a failed job ends the trial.

### Ticket review

A positive scope check may include evidence after a period. Keep the scope decision on its own line when possible. A reviewer can distinguish an advisory failure assigned to an open dependent from a failed requirement of the current ticket. Final acceptance still covers all five criteria. Compare the engine verdict, ticket status and retro at each handoff. An exhausted review reopens the rejected ticket and ends the trial.

### Reproducible plan review

A successful Claude text response can contain complete engineering records between findings before the terminal status. Feature Flow retains their order and the original reply in private diagnostics. A valid negative review follows the existing single revision path. Conflicting or malformed replies stop the run.

The task opts into `Draft checks: browser`. Ticket 03 runs the full Build and Test commands alongside the other project checks. The conductor handles the independent acceptance runner separately. For Open Now, rely on controlled data for exact filtered counts. For idle reset, start with active filters and verify the transition to idle. Arm the old request's completion and failure listeners before clearing. The stale-response mutation must finish that request and fail the named assertion after the page processes the response.

Check the documentation URLs for third-party APIs and tools in `map.md`. The pilot prepares locked dependencies and Chromium before each session. Disposable proof trees use private copies of those dependencies and their own Vite caches to avoid a second network installation. Never count missing dependencies, setup errors or timeouts as a regression.

For each test-first ticket check the test-only commit, its exact file list, the failing product assertion with the test present and the same passing test after implementation. A locator timeout or a handoff note cannot prove the behavior. Mutation checks run in disposable copies. Verify the search cleanup in context because the city-loading effect also aborts requests. Keep proof helpers in approved web test paths, outside the ordinary test glob and the tester-owned acceptance suite.

At each pause inspect the controller summary, the underlying producer exit and both Retro exports. Confirm the delivery ID, sequential attempt, approved digest, policy, clean Git head and history before resuming. Stop on missing evidence, an exhausted review, scope drift or a new decision for the owner. Publication always requires a separate explicit operation.
