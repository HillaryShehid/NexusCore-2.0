#!/usr/bin/env bash
# Fetch Aaryan1524/Visualize (MIT) into the local cache for on-demand use.
set -euo pipefail

DEST="${HOME}/.cache/nexuscore/visualize"

if [ -f "${DEST}/SKILL.md" ] && [ -f "${DEST}/scripts/setup.mjs" ]; then
  echo "Visualize is already cached at ${DEST}"
  exit 0
fi

mkdir -p "$(dirname "${DEST}")"
if [ ! -d "${DEST}/.git" ]; then
  git clone --depth 1 https://github.com/Aaryan1524/Visualize.git "${DEST}"
fi

if [ ! -f "${DEST}/SKILL.md" ]; then
  echo "Fetch failed: ${DEST}/SKILL.md is missing." >&2
  exit 1
fi
echo "Visualize cached at ${DEST}"
