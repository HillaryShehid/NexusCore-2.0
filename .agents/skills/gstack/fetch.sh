#!/usr/bin/env bash
# Fetch gstack on demand into the local cache (not into the repo).
set -euo pipefail
DEST="${1:-$HOME/.cache/nexus-skills/gstack}"
if [ ! -d "$DEST/.git" ]; then
  git clone --depth 1 https://github.com/garrytan/gstack.git "$DEST"
fi
echo "$DEST"
