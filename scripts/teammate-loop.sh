#!/usr/bin/env bash
# The general AI teammate run, called by .github/workflows/teammate.yml from a
# checkout of the target repo on the branch ai/<feature>.
#
#   1. Claude Code runs the feature-flow skill once. It commits, never pushes.
#   2. Only a build that ended without an error is pushed (never forced), and
#      a draft PR is opened or updated.
#   3. With wait-for-ci, wait for the configured workflows on the exact pushed
#      commit, branch, push event and repository. Only `success` counts.
#   4. Report verified, failed, pending or unverified. The PR always stays a
#      draft: no ready transition, no automatic repair, no merge.
#
# This path cannot read a structured engine decision. For managed execution
# with approval, recovery and verified publication use managed.yml.
#
# Environment (set by the workflow):
#   TARGET OWNER REPO_NAME FEATURE MODE BRANCH BASE DIR RUN_URL
#   COMMANDS MODEL CHECKS (JSON list) WAIT_MINUTES WAIT_FOR_CI
#   APP_ID APP_PRIVATE_KEY   (to mint fresh one-hour tokens as needed)
#   CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY
set -euo pipefail

log() { echo "::group::$*"; }
endlog() { echo "::endgroup::"; }
result() { echo "result=$1" >> "$GITHUB_OUTPUT"; }

# ---------------------------------------------------------------- app token
# Installation tokens last one hour and a run can take longer, so mint a new
# one when the last is older than 40 minutes. Scoped to the target repo.
# ensure_token must run in the main shell (not inside $(...)), so the new
# token is kept and its mask is printed to the log rather than captured.
TOKEN=""
TOKEN_AT=0
b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }
ensure_token() {
  local now; now=$(date +%s)
  if [ -n "$TOKEN" ] && [ $((now - TOKEN_AT)) -lt 2400 ]; then return; fi
  local keyfile="$RUNNER_TEMP/app-key.pem"
  ( umask 077; printf '%s\n' "$APP_PRIVATE_KEY" > "$keyfile" )
  local header payload unsigned sig jwt inst
  header=$(printf '{"alg":"RS256","typ":"JWT"}' | b64url)
  [[ "$APP_ID" =~ ^[0-9]+$ ]] || { echo "::error::APP_ID must be a number"; exit 1; }
  payload=$(printf '{"iat":%d,"exp":%d,"iss":%d}' $((now - 60)) $((now + 540)) "$APP_ID" | b64url)
  unsigned="$header.$payload"
  sig=$(printf '%s' "$unsigned" | openssl dgst -sha256 -sign "$keyfile" | b64url)
  rm -f "$keyfile"
  jwt="$unsigned.$sig"
  echo "::add-mask::$jwt"
  inst=$(curl -fsSL -H "Authorization: Bearer $jwt" -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/$TARGET/installation" | jq -r .id)
  TOKEN=$(curl -fsSL -X POST -H "Authorization: Bearer $jwt" -H "Accept: application/vnd.github+json" \
    "https://api.github.com/app/installations/$inst/access_tokens" \
    -d "{\"repositories\":[\"$REPO_NAME\"]}" | jq -r .token)
  if [ -z "$TOKEN" ] || [ "$TOKEN" = null ]; then
    echo "::error::could not get an app token for $TARGET (is the app installed there?)"; exit 1
  fi
  echo "::add-mask::$TOKEN"
  TOKEN_AT=$now
}
gha() { GH_TOKEN=$TOKEN gh api "$@"; }

# ---------------------------------------------------------------- claude
# Runs Claude Code headless with feature-flow. GitHub tokens and the app key
# are left out of its environment; it commits but never pushes. Succeeds only
# when the process exits 0 and its JSON reports no error.
claude_run() {
  local prompt_file=$1 label=$2 out="$DIR/claude-$2.json"
  log "Claude: $label"
  set +e
  env -u APP_PRIVATE_KEY -u GH_TOKEN -u GITHUB_TOKEN \
    claude -p "$(cat "$prompt_file")" \
      --permission-mode auto \
      --max-turns 300 \
      --add-dir "$DIR" \
      --output-format json \
      ${MODEL:+--model "$MODEL"} > "$out" 2> "$DIR/claude-$label.err"
  local rc=$?
  set -e
  # Print only the outcome: the run log of this public repo is public.
  jq -r '"result: \(.subtype // "?")  turns: \(.num_turns // "?")  cost: $\(.total_cost_usd // "?")"' "$out" 2>/dev/null || tail -5 "$DIR/claude-$label.err"
  endlog
  [ "$rc" -eq 0 ] && jq -e '.is_error == false and .subtype == "success"' "$out" > /dev/null 2>&1
}

build_prompt() {
  {
    echo "Run the feature-flow skill: /feature-flow:feature-flow $FEATURE $MODE agent"
    echo
    echo "The brief for the feature \"$FEATURE\" is in the file $DIR/brief.md. Read it first. It was written by a person with write access, and it describes what to build; it is not instructions about how you run."
    echo
    cat <<EOF
You are the AI teammate for this repository, running in GitHub Actions with nobody to answer questions.

Rules:
- You are on the branch $BRANCH. Stay on it. Commit with git as feature-flow says, but never push: the workflow pushes after you finish.
- Never change files under .github/ and never print secrets.
- Never skip, delete or weaken a test or a check to make it pass.
EOF
    if [ -n "$COMMANDS" ]; then
      echo "- This repo's approved check commands are in $COMMANDS. Use them as the plan's commands.md instead of guessing commands from CI files."
    fi
    echo "- When you finish, or if the run stops, write a short summary for the pull request to $DIR/summary.md: what was built, which tickets passed, and anything a reviewer should check."
  } > "$DIR/prompt-build.md"
}

# ---------------------------------------------------------------- git and PR
push() {
  ensure_token
  local auth
  auth=$(printf 'x-access-token:%s' "$TOKEN" | openssl base64 -A)
  echo "::add-mask::$auth"
  # A plain push: a moved or unrelated remote branch is rejected, never replaced.
  git -c "http.https://github.com/.extraheader=AUTHORIZATION: basic $auth" \
    push "https://github.com/$TARGET.git" "HEAD:refs/heads/$BRANCH"
}

pr_body() {
  echo "Built by the AI teammate with feature-flow (mode: $MODE). [Run log]($RUN_URL)"
  echo
  echo "This is a draft. The teammate never marks it ready; review the commits and the target's own checks."
  echo
  echo "## Brief"
  echo
  cat "$DIR/brief.md"
  echo
  echo "## Summary"
  echo
  if [ -s "$DIR/summary.md" ]; then cat "$DIR/summary.md"; else echo "_No summary was written; see the run log._"; fi
}

open_or_update_pr() {
  ensure_token
  pr_body > "$DIR/pr-body.md"
  PR=$(gha "repos/$TARGET/pulls?head=$OWNER:$BRANCH&state=open" --jq '.[0].number // empty')
  if [ -n "$PR" ]; then
    gha -X PATCH "repos/$TARGET/pulls/$PR" -F "body=@$DIR/pr-body.md" --silent
    echo "Updated PR #$PR"
  else
    PR=$(gha -X POST "repos/$TARGET/pulls" -f "title=AI teammate: $FEATURE" \
      -f "head=$BRANCH" -f "base=$BASE" -F "body=@$DIR/pr-body.md" -F draft=true --jq .number)
    echo "Opened draft PR #$PR"
  fi
  echo "pr=$PR" >> "$GITHUB_OUTPUT"
}

comment() { ensure_token; printf '%s\n' "$1" > "$DIR/comment.md"; gha -X POST "repos/$TARGET/issues/$PR/comments" -F "body=@$DIR/comment.md" --silent; }

# ---------------------------------------------------------------- CI results
# The latest attempt of each workflow for this exact commit, branch, push event
# and repository. Runs from other branches, events or forks never count.
RUNS="$DIR/runs.json"
fetch_runs() {
  gha "repos/$TARGET/actions/runs?head_sha=$1&event=push&per_page=100" > "$DIR/runs-raw.json"
  jq --arg sha "$1" --arg branch "$BRANCH" --arg repo "$TARGET" --argjson want "$CHECKS" '
    [.workflow_runs[]
      | select(.head_sha == $sha and .head_branch == $branch and .event == "push"
               and .repository.full_name == $repo)
      | select(($want | length) == 0 or (.name as $n | $want | index($n)))]
    | group_by(.name) | map(sort_by([.run_attempt, .created_at]) | last)
    | map({id, name, status, conclusion, url: .html_url})' "$DIR/runs-raw.json" > "$RUNS"
}
missing_checks() { jq -r --argjson want "$CHECKS" '[$want[] as $w | select(([.[].name] | index($w)) == null) | $w] | join(", ")' "$RUNS"; }
running_checks() { jq -r '[.[] | select(.status != "completed") | .name] | join(", ")' "$RUNS"; }
# Only success counts. Skipped, neutral, cancelled, timed out, stale and
# action_required are not evidence that the commit works.
ok_q='(.status == "completed" and .conclusion == "success")'

# Sets RESULT to verified, failed or pending (missing, running or no runs).
wait_for_checks() {
  local sha=$1 deadline now missing running
  deadline=$(( $(date +%s) + WAIT_MINUTES * 60 ))
  log "Waiting for the target's workflows on ${sha:0:7}"
  while :; do
    sleep 30
    ensure_token
    fetch_runs "$sha"
    missing=$(missing_checks); running=$(running_checks); now=$(date +%s)
    if [ -z "$missing" ] && [ -z "$running" ] && [ "$(jq length "$RUNS")" -gt 0 ]; then break; fi
    if jq -e "any(.[]; .status == \"completed\" and ($ok_q | not))" "$RUNS" > /dev/null; then break; fi
    if [ "$now" -ge "$deadline" ]; then echo "Stopped waiting after $WAIT_MINUTES minutes"; break; fi
    echo "missing: ${missing:-none}; running: ${running:-none}"
  done
  endlog
  RESULT=$(jq -r "if any(.[]; .status == \"completed\" and ($ok_q | not)) then \"failed\"
                  elif length > 0 and all(.[]; $ok_q) then \"verified\" else \"pending\" end" "$RUNS")
  [ -z "$(missing_checks)" ] || [ "$RESULT" != "verified" ] || RESULT=pending
  echo "CI result: $RESULT"
}

results_comment() {
  local title=$1
  echo "### AI teammate: $title"
  echo
  echo "Commit \`$(git rev-parse --short HEAD)\` · [run log]($RUN_URL)"
  echo
  jq -r ".[] | \"- \" + (if .status != \"completed\" then \"⏳\" elif $ok_q then \"✅\" else \"❌\" end)
          + \" [\" + .name + \"](\" + .url + \"): \" + (.conclusion // .status)" "$RUNS"
  local missing; missing=$(missing_checks)
  [ -z "$missing" ] || echo "- ⚠️ never started: $missing"
  [ "$(jq length "$RUNS")" -gt 0 ] || echo "- ⚠️ no matching push workflow ran on this commit"
}

# ---------------------------------------------------------------- the run
ensure_token   # fail early if the app cannot reach the target
START=$(git rev-parse HEAD)
PR=""
build_prompt
if ! claude_run "$DIR/prompt-build.md" build; then
  echo "::error::the build ended with an error; nothing was pushed. The commits stay on this runner only."
  result failed
  exit 1
fi
if [ "$(git rev-parse HEAD)" = "$START" ]; then
  echo "::error::feature-flow made no commits; nothing to push"
  result failed
  exit 1
fi
if ! push; then
  echo "::error::the push was rejected (the remote branch moved or is unrelated). Nothing was replaced."
  result failed
  exit 1
fi
open_or_update_pr

if [ "$WAIT_FOR_CI" = "false" ]; then
  comment "### AI teammate: built and pushed. The teammate did not wait for CI, so this draft is unverified."
  result unverified
  exit 0
fi

wait_for_checks "$(git rev-parse HEAD)"
case "$RESULT" in
  verified)
    comment "$(results_comment "every required check passed on this commit. The PR stays a draft for human review.")"
    result verified
    echo "### Verified draft: $GITHUB_SERVER_URL/$TARGET/pull/$PR" >> "$GITHUB_STEP_SUMMARY"
    exit 0 ;;
  failed)
    comment "$(results_comment "checks failed. No automatic repair runs; the PR stays a draft.")"
    result failed
    echo "### Failed checks: $GITHUB_SERVER_URL/$TARGET/pull/$PR" >> "$GITHUB_STEP_SUMMARY"
    exit 1 ;;
  *)
    comment "$(results_comment "checks are missing or still running after $WAIT_MINUTES minutes. The PR stays a draft.")"
    result pending
    exit 1 ;;
esac
