#!/usr/bin/env bash
# Download and decrypt one managed run's private checkpoint on a trusted machine.
# Usage: bash managed/inspect.sh RUN_ID   (prints the folder; keep it private)
set -euo pipefail
run=${1:?run ID}
[[ "$run" =~ ^[0-9]+$ ]] || { echo "run ID must be a number" >&2; exit 1; }
key=${TEAMMATE_CHECKPOINT_IDENTITY:-$HOME/.config/ai-teammate/managed.agekey}
[ -r "$key" ] || { echo "missing age identity $key" >&2; exit 1; }
folder=$(mktemp -d "${TMPDIR:-/tmp}/managed-$run-XXXXXX")
chmod 700 "$folder"
gh run download "$run" -R "${TEAMMATE_REPO:-hamilton-sky/ai-teammate}" -n checkpoint -D "$folder" >&2
age -d -i "$key" -o "$folder/checkpoint.tar.gz" "$folder/checkpoint.age"
tar -xzf "$folder/checkpoint.tar.gz" -C "$folder" --no-same-owner
rm "$folder/checkpoint.age" "$folder/checkpoint.tar.gz"
echo "$folder"
