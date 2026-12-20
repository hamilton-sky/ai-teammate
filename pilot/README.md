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

Feature Flow 0.75.3 owns Claude response validation. The controller installs the published wheel by URL and SHA-256. Routing requires JSON. When a successful named planner, builder or reviewer omits structured output, its complete role footer must pass the original and structured checks. The [pilot adapter](adapter/claude) reminds the planner about whole-delivery acceptance, reproducible stale-response proof and keeping the verdict out of the JSON body. It never parses or edits replies.

The engine corrects at most one redundant field per reply. An empty question without a consultation is omitted. A single identical trailing verdict in the JSON body is removed. Alternatively, one overlong informational reason may use a short sentence in the notice while retaining its full explanation in the reply. All validation runs after correction. Inspect private diagnostics for correction reasons. No additional model call is needed.

A plan must supply exactly three dependent tickets, the five requested criteria, the feature acceptance runner and matching Retro evidence. Approve, resume and publish require the newest plan or execution run on this controller revision. A later failed delivery session closes the old chain. Resume also requires a verified pause with exit 14 or 15.

The controller enables FLOW_CLAUDE_STRUCTURED and FLOW_PLAN_REVISIONS for every producer call. A valid negative draft review permits one revision within the same job. Feature Flow archives the rejected draft and review under state/revision-*.json and requires another independent review before approval. A second rejection or malformed response stops the job. Human approval and publication remain separate decisions.

Inspect private/&lt;run ID&gt;/response-*.json inside the encrypted checkpoint for automatic routing diagnostics and rejected JSON responses. Keep these files private. Start a new trial after a controller upgrade and never reuse checkpoints from a different controller revision.

With the pinned Feature Flow wheel and age 1.4 on PATH, run `python3 -B -m unittest discover -s pilot` from the controller root. Tests use disposable keys and a local provider fixture.
