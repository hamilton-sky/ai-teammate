# ai-teammate

An AI teammate for my GitHub repos, run from this one repo.

You give it a target repo, a feature name and a short brief. It checks out
the target repo on a branch `ai/<feature>`, builds the feature with
[feature-flow](https://github.com/hamilton-sky/feature-flow) inside the
[Claude Code GitHub Action](https://github.com/anthropics/claude-code-action),
pushes the branch to the target repo and opens a draft pull request there.
The push starts the target repo's own workflows, exactly as for a human pull
request.

The teammate knows nothing about the target's stack. The target keeps its own
build, tests and runners.

## Status

- Done: start a feature from the Actions tab or by `repository_dispatch`, build it, open a draft PR in the target repo.
- Done: wait for the target's own workflows on that commit and post one summary comment on the PR (`checks` and `wait-minutes` in `.github/ai-teammate.yml`).
- Next: on red, feed the failing logs back to feature-flow; on green, mark the PR ready.

## One-time setup (in this repo)

Settings -> Secrets and variables -> Actions:

- secret `CLAUDE_CODE_OAUTH_TOKEN`: on your computer run `claude setup-token`
  and paste what it prints. Runs then use your Claude subscription and count
  against its usage limits. (A pay-per-use `ANTHROPIC_API_KEY` secret also
  works instead.)
- secret `TEAMMATE_APP_PRIVATE_KEY`: the GitHub App's private key
- variable `TEAMMATE_APP_ID`: the GitHub App's ID

No secrets go in the target repos.

## Add a target repo

1. Install the GitHub App `hamilton-teammate` on the repo.
2. Optional: add `.github/ai-teammate.yml` (copy `templates/ai-teammate.yml`)
   to set a setup command and the quick checks (`templates/commands.md`).

## Start a feature

- By hand: this repo's **Actions** tab -> **AI teammate** -> **Run workflow**.
  Fill in the repo, feature name and brief.
- From a script:

  ```bash
  gh api repos/hamilton-sky/ai-teammate/dispatches -f event_type=teammate-start \
    -F 'client_payload[repo]=baatra' \
    -F 'client_payload[feature]=csv-export' \
    -F 'client_payload[brief]=Add a CSV export button to the reports page' \
    -F 'client_payload[mode]=feature'
  ```

This repo is public, so its run logs are public. Claude's own output is not
printed to the log, and secrets are masked.
