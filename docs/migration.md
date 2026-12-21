# Migrating to the managed connector

[Managed operations](managed.md) · [Architecture](architecture.md)

## Baseline inventory (reviewed revision a2cdb9f)

| Item | General workflow `teammate.yml` | Supervised pilot `baatra-pilot.yml` |
| --- | --- | --- |
| Callers | Actions tab dispatch; `repository_dispatch` type `teammate-start` (scripted `gh api .../dispatches`) | Owner-only dispatch on main |
| Inputs | `repo`, `base`, `feature`, `brief`, `mode` (`feature`, `small`, `careful`, `fix`) | `operation`, `prior_run`, `approval`, `reviewed` |
| Outputs | job outputs `pr-number`, `result` (`green`, `red`, `none`, `pending`, `built`) | encrypted `checkpoint` artifact |
| Target config | `.github/ai-teammate.yml` (`setup`, `commands`, `model`, `checks`, `wait-minutes`, `fix-rounds`, `wait-for-ci`), `templates/commands.md` | fixed task, scope and baseline variable |
| Secrets | `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`, `TEAMMATE_APP_PRIVATE_KEY`, variable `TEAMMATE_APP_ID` | `CLAUDE_CODE_OAUTH_TOKEN`, `TEAMMATE_APP_ID`, `TEAMMATE_APP_PRIVATE_KEY`, `BAATRA_CHECKPOINT_KEY` |
| Permissions | `contents: read`; App token with installation permissions in the same job as Claude | `contents: read`, `actions: read`; read-only probe; separate write token for publish |
| Retry policy | up to 5 automatic fix rounds from raw CI logs; same job | none; each step a fresh dispatch |

## What changed in the general workflow

The public inputs, dispatch event, secret names and job outputs stay the same. These behaviors changed on purpose:

| Before | Now | Why |
| --- | --- | --- |
| Pushed committed work after Claude failed | Nothing is pushed unless Claude exits 0 and its JSON reports no error | No promotion after a failed run |
| A rejected push looked like success | A rejected push fails the job; nothing is forced | Never replace an unexpected remote head |
| `success`, `skipped` and `neutral` counted as green | Only `success`, for the exact commit, `ai/<feature>` branch, push event and target repository | Skipped or unrelated runs prove nothing |
| No workflows ran → successful job | `pending`, failed job | Missing CI is not verification |
| Marked the PR ready (green CI or `wait-for-ci: false`) | Always a draft | No ready, merge or deploy by default |
| `fix-rounds` repaired CI from raw logs | Ignored with a warning | No automatic repair from logs |
| Config read from the work branch | Config read from the base branch | Agent commits cannot change their own policy |

`result` values are now `verified`, `failed`, `pending` and `unverified` (built and pushed without waiting for CI). Scripts that waited for `green` should wait for `verified`.

The general path still runs the Claude skill and cannot read a structured engine decision. Treat its drafts as unverified work. Move targets that need approval, recovery or verified publication to the managed path.

## Move a target to the managed path

1. Write `managed/targets/<repo>.json` from `.github/ai-teammate.yml`: `setup` → `setup`, workflow names → `checks`, `wait-minutes` → `wait_minutes`. Add `paths` for the files a delivery may change. `model`, `commands`, `fix-rounds` and `wait-for-ci` have no equivalent: the engine reads the project's own commands and model policy, and CI is always required.
2. Complete the one-time settings in [managed operations](managed.md#set-up-once).
3. Run one delivery end to end and compare it with a general run on the same brief.
4. Keep `teammate.yml` until every target has moved and the comparison holds. Retiring it is a separate change: delete `teammate.yml`, `scripts/teammate-loop.sh`, `tests/general/` and the two general templates in one revertible commit.

## Rollback

| To undo | Do |
| --- | --- |
| The managed path | Revert the commit adding `managed/`, `.github/workflows/managed.yml`, `tests/managed/` and the docs. No other file imports them. |
| The general-path safety changes | Revert the commit "Make the general teammate path draft-only and strict about CI". This restores pushes after failures and auto-ready; do it only as an emergency. |
| A published draft | Close the PR and delete `ai/<feature>` in the target. The controller never merges. |

The pilot (`pilot/`, `.github/workflows/baatra-pilot.yml`) is untouched by this migration and needs no rollback.

## Compatibility matrix

| Engine | Executable | Status | Evidence |
| --- | --- | --- | --- |
| Skywrights 0.76.0 (pinned by SHA-256) | `skywrights` (no alias) | Supported once `test_candidate` passes against the released wheel | `tests/managed/test_candidate.py`, `tests/managed/test_lifecycle.py` |
| Feature Flow 0.75.11 | `feature-flow` | Pilot only, and the general workflow's plugin until it moves | The pilot pins its own version |
| Earlier Feature Flow releases | `feature-flow` | Not supported by the managed path | |

A synthetic pass shows the connector and the engine agree on the documented fields and exits. It does not prove behavior with a real launcher, model or target.

### Contract used

The connector uses only `run --ci --launcher claude --feature NAME --route auto --task TASK [--approve DIGEST]`, `run --ci --launcher claude --resume NAME`, `doctor NAME --portable`, `retro NAME --strict --format json|markdown`, and `publish NAME --delivery-id --attempt --revision --baseline --result --run-exit (--approval --ticket... | --quick-file...) [--draft --repo --head --base]`. It reads these result fields: `schema_version`, `feature`, `status`, `exit_code`, `execution_mode`, `attempt`, `delivery_id`, `strategy`, `revision`, `feature_accepted`, `approval_digest`, `approved_scope`, `reviewed_revision`, `delivery_base`, `reports`, and `outcome.{status, exit_code, revision, delivery_accepted, execution_completed, verification, review, acceptance, scoped_success}`. No contract gap was found against 0.75.11. A candidate that renames or drops any of these fails the gated test.

### Engine settings in 0.76.0

0.76.0 refuses to start while any `FLOW_*` is set, and the connector refuses one on the runner before that. A policy's `flow` key is refused: rename it to `engine`.

| 0.75.11 | 0.76.0 | In the managed path |
| --- | --- | --- |
| `FLOW_DRIVE_MINUTES` | `SKYWRIGHTS_DRIVE_MINUTES` | policy `engine`, default 60 |
| `FLOW_ON_ASK_USER` | `SKYWRIGHTS_ON_ASK_USER` | policy `engine`, `stop` or `po` |
| `FLOW_ON_REPAIR` | `SKYWRIGHTS_ON_REPAIR` | policy `engine`, `stop` or `allow` |
| `FLOW_UNATTENDED` (set by `run --ci`) | `SKYWRIGHTS_UNATTENDED` | always `1` |
| `FLOW_ON_REPLAN` | gone: a re-plan always stops under `run --ci` | removed |
| `FLOW_LANES`, `FLOW_TICKETS_PER_SESSION`, `FLOW_GATE_TIMEOUT`, `FLOW_GATE_FULL` | gone: `commands.md` or the mode | removed |
| `FLOW_CLAUDE_STRUCTURED`, `FLOW_PLAN_REVISIONS`, `FLOW_PLAN_CHECKLIST` | internal | removed |
| `FLOW_PRIVATE_DIAGNOSTICS` | a `run --ci` argument | pending: name to be confirmed |

The engine's state folder moves from `.feature-flow/` to `.skywrights/`. Checkpoints sealed under 0.75.11 cannot continue: finish or drop in-flight deliveries before the switch. Targets should ignore `.skywrights/state/` in `.gitignore`.

## The 17 phases and where the connector sees them

The connector does not implement these phases. It maps each to the producer's own record or to one observation of its own ([contract.py](../managed/contract.py) `PHASES`).

| Phase | Evidence |
| --- | --- |
| 1 Intake | controller: validated inputs, task digest, start commit |
| 2 Preflight and recovery | controller: pinned engine check, checkpoint lineage; producer: `doctor --portable` exit |
| 3 Route | producer: `selected_route`, `requested_route`, `routing_reason` |
| 4 Work path | producer: `strategy`, `selected_route` |
| 5 Plan | producer: `plan`, `approved_scope`, private draft |
| 6 Approval | producer: `approval_digest`, `approval_required`; controller: digest bound to the plan run |
| 7 Prepare verification | producer: `obligations`, `execution_policy` |
| 8 Schedule | producer: exported `status.json` |
| 9 Build | controller: commits between baseline and `outcome.revision` |
| 10 Verify ticket | producer: `outcome.verification`, Retro |
| 11 Review | producer: `outcome.review` |
| 12 Whole delivery | producer: `outcome.delivery_accepted`, `feature_accepted` |
| 13 Pause and recovery | producer: exit 14 or 15 with `paused`; controller: encrypted checkpoint |
| 14 Decision | producer: `exit_code`, `status`, `next_action` |
| 15 Persistence | controller: raw stdout, stderr and exit outside the checkout |
| 16 Reports | producer: per-attempt exports; controller: strict Retro exits |
| 17 Publication | producer: verified `publish` receipt and draft; controller: exact push and CI |
