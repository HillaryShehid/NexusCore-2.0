#!/usr/bin/env bash
# Fetch HyperFrames on demand into the local cache (not into the repo).
set -euo pipefail
DEST="${1:-$HOME/.cache/nexus-skills/hyperframes}"
if [ ! -d "$DEST/.git" ]; then
  git clone --depth 1 https://github.com/heygen-com/hyperframes.git "$DEST"
fi
echo "$DEST"
