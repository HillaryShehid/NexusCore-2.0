#!/usr/bin/env bash
# Fetch claude-drawing-skill on demand into the local cache (not into the repo).
set -euo pipefail
DEST="${1:-$HOME/.cache/nexus-skills/claude-drawing-skill}"
if [ ! -d "$DEST/.git" ]; then
  git clone --depth 1 https://github.com/cloveric/claude-drawing-skill.git "$DEST"
fi
echo "$DEST"
