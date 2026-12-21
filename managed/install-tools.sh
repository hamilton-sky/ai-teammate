#!/usr/bin/env bash
# Install age 1.4.0 and the pinned engine wheel by digest. Run from the controller checkout.
set -euo pipefail
curl -fsSL --retry 3 https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-linux-amd64.tar.gz \
  -o "$RUNNER_TEMP/age.tar.gz"
echo "63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd  $RUNNER_TEMP/age.tar.gz" | sha256sum -c -
tar xzf "$RUNNER_TEMP/age.tar.gz" -C "$RUNNER_TEMP" age/age
echo "$RUNNER_TEMP/age" >> "$GITHUB_PATH"
python -m managed requirements > "$RUNNER_TEMP/engine.txt"
python -m pip install --no-deps --only-binary=:all: --require-hashes -r "$RUNNER_TEMP/engine.txt"
