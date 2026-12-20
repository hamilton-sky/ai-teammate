# AI teammate

Run Claude Code and [Feature Flow](https://github.com/hamilton-sky/feature-flow) from GitHub Actions. This repository controls the jobs and GitHub credentials. The target repository owns the product code, tests and independent CI.

## Choose a workflow

Both workflows can start in the Actions tab. Choose based on who should approve the plan and when the branch may be pushed.

| | [AI teammate](.github/workflows/teammate.yml) | [Baatra supervised pilot](.github/workflows/baatra-pilot.yml) |
| --- | --- | --- |
| Target | A trusted repository owned by the same account | One reviewed revision of [Baatra](https://github.com/hamilton-sky/baatra) and one [fixed task](pilot/task.md) |
| Trigger | Manual or `teammate-start` repository dispatch | Owner-only manual dispatch on main |
| Execution | Claude Code runs the marketplace skill in one job | Pinned Feature Flow CLI runs one session per job with Claude as launcher |
| Approval | Autonomous execution from the supplied brief | Review the draft, then approve the exact plan digest |
| Recovery | Continue the work branch | Restore the encrypted checkpoint and Git history, then check portability |
| CI and repair | Push, open a draft, optionally wait for CI and try fixes | Verify the final receipt, push the reviewed SHA, require successful push CI and open a draft |
| Final state | Can mark a PR ready automatically | Stops at a draft. No automatic fix rounds, promotion, merge or deployment |

For the live Baatra experiment use **[Baatra supervised pilot](https://github.com/hamilton-sky/ai-teammate/actions/workflows/baatra-pilot.yml)**. Start with `preflight`, then `restore-test`. Neither calls a model. Use the [pilot runbook](pilot/README.md) before starting a paid session or publishing.

## Start a general task

1. Install the `hamilton-teammate` GitHub App on the trusted target. Configure this controller using the [setup guide](docs/architecture.md#credentials-and-trust).
2. In the target, optionally adapt [the configuration](templates/ai-teammate.yml) as `.github/ai-teammate.yml` and supply a [commands file](templates/commands.md). Set the workflow names you expect to run on pushes.
3. Open **[AI teammate](https://github.com/hamilton-sky/ai-teammate/actions/workflows/teammate.yml)** and select **Run workflow**. Supply the target, a short feature name, a brief and the mode. Review any existing `ai/<feature>` branch first.

For a scripted dispatch, set `TARGET_REPO`, `FEATURE` and `BRIEF` before running this command. It starts real work.

```bash
gh api repos/hamilton-sky/ai-teammate/dispatches -f event_type=teammate-start \
  -f "client_payload[repo]=$TARGET_REPO" \
  -f "client_payload[feature]=$FEATURE" \
  -f "client_payload[brief]=$BRIEF" \
  -f 'client_payload[mode]=feature'
```

## Understand the result

A successful Actions job can mean the pilot paused for approval or the general workflow found no CI. Check the actual result, the target's checks and the pull request state. Keep private briefs, credentials, checkpoints and raw agent replies out of public logs.

- [Architecture, permissions and failure handling](docs/architecture.md)
- [Pilot operations, evidence and recovery](pilot/README.md)
- [Feature Flow phases and responsibilities](https://github.com/hamilton-sky/feature-flow/blob/main/docs/managed-delivery.md)
