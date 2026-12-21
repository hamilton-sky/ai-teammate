# Managed AI teammate

[Workflow comparison](../README.md) · [Architecture](architecture.md) · [Migration](migration.md) · [Engine CI contract](https://github.com/hamilton-sky/skywrights/blob/main/docs/ci.md)

[AI teammate (managed)](../.github/workflows/managed.yml) is an opt-in, manual path for any target that has a reviewed policy in this repository. The delivery engine (Skywrights 0.76.0) owns routing, planning, ticket scheduling, verification, retries, reviews and reports. This connector only supplies trusted inputs, credentials, a workspace, operator decisions, encrypted checkpoints, the target's own CI and one draft pull request.

The [Baatra supervised pilot](../pilot/README.md) is separate and unchanged. Never reuse its keys, recipient, environment or policy.

## Set up once

Nothing here is provisioned automatically. As the owner of this repository:

1. Create an age key pair on a trusted machine: `age-keygen -o ~/.config/ai-teammate/managed.agekey`. Keep the file private.
2. Add the public key (`age1...`) as the repository **variable** `TEAMMATE_CHECKPOINT_RECIPIENT`. It must differ from [the pilot recipient](../pilot/recipient.txt); the controller refuses the pilot's.
3. Create the environment `ai-teammate-managed`, restricted to `main`, with secrets `TEAMMATE_CHECKPOINT_KEY` (the whole private key file) and `CLAUDE_CODE_OAUTH_TOKEN`.
4. Create the environment `ai-teammate-publish`, restricted to `main`, with **you as required reviewer** and the secret `TEAMMATE_CHECKPOINT_KEY`. Approving this environment is the explicit authorization to write to the target.
5. Set repository secrets `TEAMMATE_APP_ID` and `TEAMMATE_APP_PRIVATE_KEY` for the `hamilton-teammate` App, installed on the target.
6. Add `managed/targets/<repo>.json`, starting from [the template](../templates/managed-target.json), and merge it to main after review.

### Target policy

| Key | Meaning |
| --- | --- |
| `repository` | `owner/name`; must match the file name and this repository's owner |
| `base` | Base branch (default `main`) |
| `setup`, `node` | Install command and Node major version for the producer job only. The publisher never runs it. |
| `checks` | Workflow names that must conclude `success` on the **push** of the exact commit to `ai/<feature>` |
| `pr_checks` | Workflows that run only on pull requests. They stay pending after the draft opens. |
| `wait_minutes` | How long the publisher waits for `checks` (1 to 120) |
| `paths` | Approved publication paths. Every commit since the baseline must stay inside them. `.github/`, `.skywrights/`, `.feature-flow/`, `.claude/`, `.agents/` and `.gitmodules` are always refused. |
| `engine` | Allowed engine settings only: `SKYWRIGHTS_DRIVE_MINUTES` (default 60), `SKYWRIGHTS_ON_ASK_USER` and `SKYWRIGHTS_ON_REPAIR`. `SKYWRIGHTS_UNATTENDED=1` is always set, and a re-plan always stops. The old `flow` key and any `FLOW_*` name are refused. `SKYWRIGHTS_ON_ASK_USER` is `stop` (default) or `po`: the product-owner agent answers a ticket's question and the engine logs it as an assumption. `SKYWRIGHTS_ON_REPAIR` is `stop` (default) or `allow`: a plan gap gets a repair that may not relax any check (at most 3). Turn these on only for a target you trust. |
| `max_sessions` | Engine sessions one approve or resume job may run (1 to 8, default 4). After a time or ticket handoff the job resumes the same delivery by itself while it has sessions and time left. `1` keeps one session per job. |
| `auto_publish` | Default `false`. When `true`, a `complete` approve or resume job goes on to verify and publish in the same run. The `ai-teammate-publish` reviewer still approves, and the pull request is always a draft. |
| `quick_publication` | Default `false`: a Quick result is never published |

Unknown keys or unsafe values stop the run. The target repository's own files cannot change any of this.

## Operate a delivery

Open **[AI teammate (managed)](https://github.com/hamilton-sky/ai-teammate/actions/workflows/managed.yml)** on main. Each step is a fresh dispatch; never rerun a job.

| Operation | Inputs | Expected outcome |
| --- | --- | --- |
| plan | `repo`, `feature`, `task` | Engine plans and stops for approval (decision `approval`, producer exit 10). A Quick task can finish here (`quick`). |
| approve | `prior_run` = the plan run, `approval` = the digest you reviewed | The saved task is repeated with `--approve`. Ends `complete` or `handoff` (exit 14 or 15). |
| resume | `prior_run` = the newest delivery run | `doctor --portable`, then `run --resume`. Ends `complete` or another `handoff`. |
| publish | `prior_run` = the completed run, `approval`, `reviewed` = `REVISION DELIVERY_ID ATTEMPT TICKET...` | Verify without a token, then (after environment approval) push, require CI and open or reuse a draft |

### Hands-off after approval

You approve the plan once. The approve job then runs engine sessions until the delivery completes or needs you:

- **Handoffs (exits 14 and 15)** resume inside the same job. Each session is one more attempt of the same delivery, so lineage and `require_same_delivery` work as for a dispatched resume. Before each new session the job checks `max_sessions` and that `SKYWRIGHTS_DRIVE_MINUTES` plus 10 minutes still fit in its 120 minutes. If not, it ends with `handoff` and you dispatch `resume` as before. Earlier sessions' evidence stays in the checkpoint under `private/RUN_ID-session-N/`.
- **Questions and plan gaps** reach the product-owner agent or a repair only when the policy says `po` or `allow`. The job summary shows how many were decided and for which tickets, never the text. The private `review.json` has the questions, answers and repairs, and publication adds them to the draft under "Decided without you".
- **Publication** follows in the same run when `auto_publish` is `true`. The controller passes the delivery's own revision, delivery ID, attempt, tickets and digest to verify and publish, which check them exactly as for a dispatched `publish`.
- **Still stops for you:** blocked (12), re-plan or escalation (11), usage limit (13), launcher missing (16), any other stop (17), and the publish environment's reviewer.

Before approving, inspect the private review: `folder=$(bash managed/inspect.sh RUN_ID)` and read `private/RUN_ID/review.json` (task, baseline, digest, engine policy, obligations, tickets, commands) and the draft under `state/draft/<feature>/`. The approval binds to that run, that task and that digest. A changed task or amendment needs a fresh `plan`.

Only the newest successful delivery run of a repo and feature may continue. Any failed run, including a refused dispatch, closes the chain: start again with `plan`.

### Pending, failed and verified

The job summary shows the controller decision and the producer's status and exit, nothing private.

| You see | Meaning | Next step |
| --- | --- | --- |
| `approval` (job green) | Plan waiting for a decision | Review, then `approve` |
| `clarification` (job green) | The engine asks a question | Answer it in a new task: `plan` again |
| `handoff` (job green) | Time or ticket pause that auto-resume could not take (no sessions or time left; the summary says which) | `resume` with this run |
| `complete` (job green) | Engine accepted the whole delivery | With `auto_publish`, approve the publish environment in this run. Otherwise review the code and evidence, then `publish` |
| `quick` (job green) | Scoped Quick success | Not published unless the policy allows it |
| `stop` (job red) | Blocked, escalated, usage limit, launcher failure, malformed or contradictory result, or a broken continuation | Inspect the checkpoint. Never retry automatically. |
| publish red: `target CI is pending` | Required checks missing, running or timed out | Fix CI or wait, then dispatch `publish` again. The pushed branch is reused, never moved. |
| publish red: `target CI is failed` | A required check did not conclude `success` | Repairs need a new managed delivery and approval |
| publish green | Draft verified against the exact commit | Human review; ready, merge and deploy stay manual |

## Evidence and reports

Each producer job seals `checkpoint.age` (7-day retention), even after a stop. It holds the Git history bundle, the engine state, and per run: the exact `result.json` stdout with `.err` and `.exit`, strict `retro.json` and `retro.md` with their exits, `doctor.txt` on resume, `review.json` and the engine's per-attempt `exports/` (`outcome.json`, `retro.json`, `retro.md`, plus `status.json` and `report.txt` when present). Missing reports stop publication without changing the engine outcome.

## Permissions per job

| Job | Credentials | Runs target code |
| --- | --- | --- |
| validate | `GITHUB_TOKEN` actions:read for lineage | no |
| source (plan) | App token, contents:read, this target only | no |
| produce | Claude OAuth; checkpoint key only in the restore step | yes (setup, engine, Claude) |
| verify | checkpoint key in the restore step; no GitHub token | no |
| publish | checkpoint key; App token contents/pull-requests:write, actions:read, this target only | no |

Checkouts never persist credentials. The producer environment drops `GH_TOKEN`, `GITHUB_TOKEN`, App and checkpoint keys before the engine starts.

## Upgrade the engine pin

1. Update [engine.json](../managed/engine.json) with the new version, wheel URL and SHA-256 from the release.
2. Run the offline tests below with the new wheel installed, and the candidate test against it.
3. Merge to main. Targets should ignore `.skywrights/state/` in their `.gitignore`. Checkpoints record the engine build and controller revision, so deliveries started before the upgrade cannot continue: finish or abandon them first, then `plan` again.

## Recovery and rollback

- A runner died mid-step: the checkpoint from the newest successful run is still valid only if no later run of the delivery exists. Otherwise start a new `plan`.
- A pushed branch at the wrong revision is never replaced. Delete or rename it on the target yourself after inspection.
- Roll back the connector by reverting the merge that added `managed/` and `managed.yml`. Nothing else depends on them. The general workflow and the pilot keep working.

## Test locally

From the repository root with Python 3.13, git, age 1.4 and the pinned engine:

```sh
python3 -m venv .venv && .venv/bin/pip install --no-deps --require-hashes -r <(python3 -m managed requirements)
export PATH="$PWD/.venv/bin:$PATH"
python3 -m unittest discover -s tests -t .       # controller, general loop and workflow tests
(cd pilot && python3 -B -m unittest discover -s .) # existing pilot tests, unchanged
actionlint .github/workflows/*.yml && shellcheck scripts/*.sh managed/*.sh
```

The lifecycle tests drive the released CLI in disposable Git projects with a fake launcher, a fake `gh` and local bare remotes. They make no model, network or GitHub calls. To test a new engine build, see [test_candidate.py](../tests/managed/test_candidate.py).
