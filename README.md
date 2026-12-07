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

## How one run goes

1. **Build.** feature-flow plans the feature as small tickets and builds them
   one by one. After every ticket it runs the target's quick checks
   (`commands.md`: lint, build, unit tests) and sends the ticket back to its
   builder until they pass. All of this happens inside the run, before any push.
2. **Push.** The branch `ai/<feature>` goes to the target and a draft PR opens.
3. **Full CI** (if `wait-for-ci` is on, the default). The run waits for the
   target's own workflows on that commit (up to `wait-minutes`) and comments
   the results on the PR.
4. **Green:** the PR is marked ready for review. **Red:** the failing logs go to
   feature-flow's fix mode, the fix is pushed, and step 3 repeats, up to
   `fix-rounds` times. Then it hands over to you, with the PR left as a draft.

**Which machines.** `.github/ai-teammate/commands.md` says where each check
runs. `Runs on: linux|windows|macos` picks the teammate's own machine (default
linux). A plain command runs there. A check written as `teammate-run <Name>`
runs on every machine named in its `<Name> on <os>:` lines, side by side
(optional `Setup on <os>:` first), through this repo's **Remote check**
workflow. feature-flow itself is unchanged: it only sees whether the command
passed. See `templates/commands.md`.

With `wait-for-ci: false` the run stops after step 2: a clean build is marked
ready and the target's CI reports on the PR by itself.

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
