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

## Automatic routing on Claude Code

The pinned CLI reads Claude's `result` text as a single JSON assessment. The [routing adapter](adapter/claude) requests [structured output](https://code.claude.com/docs/en/headless) only for the exact automatic assessment prompt. It preserves the model, original question, permissions, usage and consultation fields. The feature planner gets a reminder of the exact plain-text grouping syntax required in spec.md. It still chooses the grouping and writes the rationale. The planner also gets two review requirements. Keep the full acceptance command in commands.md and put reproducible stale-response proof in the ticket completion criteria, including a negative control in a disposable copy. The adapter never edits a draft. All other roles, including ordinary planning scouts and reviewers, execute the installed CLI unchanged. The adapter prefers the structured field. If absent on a successful named-agent response, the entire result must be a single JSON document, optionally inside one JSON code fence. A null optional question with no consultation means no question. Follow-up assessments receive the earlier file list. Feature Flow rejects changes to that scope. All keys and consultation fields must still validate. Missing, invalid or ambiguous assessments stop the job. Feature Flow still decides the route.

Inspect `private/<run ID>/routing-<n>.json`, its stderr and process exit in the encrypted checkpoint for the original response. Keep the raw provider data private. Never infer the route from prose. The controller change starts a new trial. Do not restore checkpoints across controller revisions.

With Feature Flow 0.74.0 installed and age 1.4 on PATH, run `python3 -B -m unittest discover -s pilot` from the controller root. The tests use a disposable key and a local provider fixture.
