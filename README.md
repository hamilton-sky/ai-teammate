# ai-teammate

Reusable GitHub workflows for an AI teammate that any of my repos can call.

You give it a feature name and a short brief. It works on a branch
`ai/<feature>`, builds the feature with
[feature-flow](https://github.com/hamilton-sky/feature-flow) inside the
[Claude Code GitHub Action](https://github.com/anthropics/claude-code-action),
pushes, and opens a draft pull request. The push starts your repo's own
workflows, exactly as for a human pull request.

The teammate knows nothing about your stack. Your repo keeps its own build,
tests and runners; it only adds a caller workflow and a short config.

## Status

- Done: start a feature by hand or by `repository_dispatch`, build it, open a draft PR.
- Next: wait for your workflows' results; on red, feed the failing logs back to feature-flow; on green, mark the PR ready.

## Add it to a repo

1. Install the GitHub App `hamilton-teammate` on the repo.
2. In the repo's Settings -> Secrets and variables -> Actions, add:
   - secret `CLAUDE_CODE_OAUTH_TOKEN`: on your computer run `claude setup-token`
     and paste what it prints. Runs then use your Claude subscription and count
     against its usage limits. (A pay-per-use `ANTHROPIC_API_KEY` secret also
     works instead.)
   - secret `TEAMMATE_APP_PRIVATE_KEY`
   - variable `TEAMMATE_APP_ID`
3. Copy these files into the repo and edit them:
   - `templates/caller.yml` -> `.github/workflows/ai-teammate.yml`
   - `templates/ai-teammate.yml` -> `.github/ai-teammate.yml`
   - `templates/commands.md` -> `.github/ai-teammate/commands.md`

## Start a feature

- By hand: Actions tab -> **AI teammate** -> **Run workflow**, fill in the feature name and brief.
- From a script:

  ```bash
  gh api repos/OWNER/REPO/dispatches -f event_type=teammate-start \
    -F 'client_payload[feature]=csv-export' \
    -F 'client_payload[brief]=Add a CSV export button to the reports page' \
    -F 'client_payload[mode]=feature'
  ```
