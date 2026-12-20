#!/usr/bin/env bash
# Run locally, with an age identity and GitHub CLI. Never publish the output folder.
set -euo pipefail
umask 077
id=${1:?supply a run ID}
[[ "$id" =~ ^[0-9]+$ ]]
repo=hamilton-sky/ai-teammate
gh api "repos/$repo/actions/runs/$id" | jq -e '
  .path == ".github/workflows/baatra-pilot.yml" and .head_branch == "main"
  and .actor.login == "hamilton-sky" and .event == "workflow_dispatch"
  and .run_attempt == 1' >/dev/null
folder=$(mktemp -d "${TMPDIR:-/tmp}/baatra-$id.XXXXXXXX")
gh run download "$id" -R "$repo" -n checkpoint -D "$folder"
age -d -i "$HOME/.config/ai-teammate/baatra-pilot.agekey" "$folder/checkpoint.age" |
  python3 -c '
import sys, tarfile
with tarfile.open(mode="r|gz", fileobj=sys.stdin.buffer) as archive:
    for item in archive:
        if not (item.isfile() or item.isdir()) or item.name.split("/")[0] not in ("state", "private"):
            sys.exit("Unexpected checkpoint entry")
        archive.extract(item, path=sys.argv[1], filter="data")
' "$folder"
jq -e --arg id "$id" '.run == $id' "$folder/private/manifest.json" >/dev/null
printf '%s\n' "$folder"
