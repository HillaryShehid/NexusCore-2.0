#!/usr/bin/env bash
# Fetch OpenCut on demand into the local cache (not into the repo).
set -euo pipefail
DEST="${1:-$HOME/.cache/nexus-skills/opencut}"
if [ ! -d "$DEST/.git" ]; then
  git clone --depth 1 https://github.com/OpenCut-app/OpenCut.git "$DEST"
fi
echo "$DEST"
