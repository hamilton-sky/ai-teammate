# Migrating

## The general workflow moved to Skywrights 1.0

| Before | Now |
| --- | --- |
| Claude Code ran the `feature-flow` marketplace plugin, installed from the repo's main branch | The pinned Skywrights release is installed with pipx; Claude Code or Codex (`agent:`) reads its book |
| One run planned and built | Two runs: the plan as its own pull request (merge = yes), then the build. Mode `fix` builds up to 3 files without a plan. `small` and `careful` plan like `feature` |
| `commands:` in `.github/ai-teammate.yml` and `templates/commands.md` | Ignored with a warning. Run `skywrights init` in the target; the agent reads `skywrights/commands.md` |
| Push after a clean exit | Also `skywrights check` before the push; "fix it" goes back to the agent up to `check-rounds` times |
| Results `verified`, `failed`, `pending`, `unverified` | Also `planned`, `fix-it` and `needs-you` |

To roll back, revert the commit "Move the general teammate to Skywrights 1.0". The managed and pilot paths are not touched by it and still pin Feature Flow 0.75.11: Skywrights 1.0 has no `run --ci`, `resume` or `publish`, so they can't move to it as they are.

# Migrating to the managed connector

[Managed operations](managed.md) · [Architecture](architecture.md)

## Baseline inventory (reviewed revision a2cdb9f)

| Item | General workflow `teammate.yml` | Supervised pilot `baatra-pilot.yml` |
| --- | --- | --- |
| Callers | Actions tab dispatch; `repository_dispatch` type `teammate-start` (scripted `gh api .../dispatches`) | Owner-only dispatch on main |
| Inputs | `repo`, `base`, `feature`, `brief`, `mode` (`feature`, `small`, `careful`, `fix`) | `operation`, `prior_run`, `approval`, `reviewed` |
| Outputs | job outputs `pr-number`, `result` (`green`, `red`, `none`, `pending`, `built`) | encrypted `checkpoint` artifact |
| Target config | `.github/ai-teammate.yml` (`setup`, `commands`, `model`, `checks`, `wait-minutes`, `fix-rounds`, `wait-for-ci`), `templates/commands.md` (both retired since Skywrights 1.0) | fixed task, scope and baseline variable |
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
| Feature Flow 0.75.11 (released, pinned by SHA-256) | `feature-flow` | Baseline. Synthetic offline cases pass. | `tests/managed/test_lifecycle.py` |
| Skywrights 0.76+ candidate | `skywrights` (no `feature-flow` alias) | **Not planned**: 1.0 dropped `run --ci`, `resume` and `publish`, which this path needs | `tests/managed/test_candidate.py` (skips until `SKYWRIGHTS_WHEEL` and its SHA-256 are supplied) |
| Earlier Feature Flow releases | `feature-flow` | Not supported by the managed path | The pilot pins its own version |

A synthetic pass shows the connector and the engine agree on the documented fields and exits. It does not prove behavior with a real launcher, model or target.

### Contract used

The connector uses only `run --ci --launcher claude --feature NAME --route auto --task TASK [--approve DIGEST]`, `run --ci --launcher claude --resume NAME`, `doctor NAME --portable`, `retro NAME --strict --format json|markdown`, and `publish NAME --delivery-id --attempt --revision --baseline --result --run-exit (--approval --ticket... | --quick-file...) [--draft --repo --head --base]`. It reads these result fields: `schema_version`, `feature`, `status`, `exit_code`, `execution_mode`, `attempt`, `delivery_id`, `strategy`, `revision`, `feature_accepted`, `approval_digest`, `approved_scope`, `reviewed_revision`, `delivery_base`, `reports`, and `outcome.{status, exit_code, revision, delivery_accepted, execution_completed, verification, review, acceptance, scoped_success}`. No contract gap was found against 0.75.11. A candidate that renames or drops any of these fails the gated test.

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
