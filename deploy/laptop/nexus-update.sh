#!/usr/bin/env bash
# Fetch the latest published NexusCore web build for one branch and install it
# into /srv/nexus, then reload Caddy. Uses only curl, tar, sudo/root and basic
# Debian tools. It never needs git.
#
# Branch selection: pass a branch as the first argument, or put the branch in
# /home/hilal/nexus-branch (default: feature/nexus-ui-redesign).

set -euo pipefail

REPO="${NEXUS_REPO:-HillaryShehid/NexusCore-2.0}"
SITE_BUILD_BRANCH="${NEXUS_SITE_BUILD_BRANCH:-site-build}"
SITE_DIR="${NEXUS_SITE_DIR:-/srv/nexus}"
SITE_DIR="${SITE_DIR%/}"
BRANCH_FILE="${NEXUS_BRANCH_FILE:-/home/hilal/nexus-branch}"
STAMP_FILE="${NEXUS_STAMP_FILE:-/home/hilal/nexus-update.stamp}"
LOG_FILE="${NEXUS_LOG_FILE:-/home/hilal/nexus-update.log}"
DEFAULT_BRANCH="${NEXUS_DEFAULT_BRANCH:-feature/nexus-ui-redesign}"
CADDY_SERVICE="${NEXUS_CADDY_SERVICE:-caddy}"
RAW_BASE="${NEXUS_RAW_BASE:-https://raw.githubusercontent.com/${REPO}/${SITE_BUILD_BRANCH}}"

AS_ROOT=0
SUDO=""
if [ "$(id -u)" -eq 0 ]; then
  AS_ROOT=1
else
  if sudo -n true 2>/dev/null; then
    SUDO="sudo -n"
  else
    echo "ERROR: run as root or give user hilal passwordless sudo." >&2
    exit 1
  fi
fi

fix_owner() {
  if [ "$AS_ROOT" -eq 1 ] && id hilal >/dev/null 2>&1; then
    chown hilal:hilal "$1" 2>/dev/null || chown hilal "$1" 2>/dev/null || true
  fi
}

if [ "$AS_ROOT" -eq 1 ]; then
  touch "$LOG_FILE" 2>/dev/null || true
  fix_owner "$LOG_FILE"
fi

log() {
  local line
  line="$(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"
  printf '%s\n' "$line"
  printf '%s\n' "$line" >> "$LOG_FILE" 2>/dev/null || true
}

write_stamp() {
  local tmp
  tmp="$(mktemp)"
  printf '%s\n' "$1" > "$tmp"
  cp "$tmp" "$STAMP_FILE"
  rm -f "$tmp"
  fix_owner "$STAMP_FILE"
}

BRANCH="${1:-}"
if [ -z "$BRANCH" ] && [ -f "$BRANCH_FILE" ]; then
  BRANCH="$(head -n 1 "$BRANCH_FILE" | tr -d '[:space:]')"
fi
BRANCH="${BRANCH:-$DEFAULT_BRANCH}"

if [[ ! "$BRANCH" =~ ^[A-Za-z0-9._/-]+$ ]] || [[ "$BRANCH" == *..* ]] || [[ "$BRANCH" == /* ]] || [[ "$BRANCH" == */ ]]; then
  log "ERROR: invalid branch name: $BRANCH"
  exit 1
fi

VERSION_URL="${RAW_BASE}/${BRANCH}/version.txt?_=$(date +%s)"
if ! VERSION_TEXT="$(curl -fsSL --connect-timeout 15 --max-time 30 --retry 3 --retry-delay 2 "$VERSION_URL")"; then
  log "ERROR: could not fetch $VERSION_URL"
  exit 1
fi

COMMIT="$(printf '%s\n' "$VERSION_TEXT" | sed -n 's/^commit=//p' | head -n 1 | tr -d '[:space:]')"
if [[ ! "$COMMIT" =~ ^[0-9a-fA-F]{7,64}$ ]]; then
  log "ERROR: published version.txt for $BRANCH has no valid commit"
  exit 1
fi

APPLIED=""
if [ -f "$STAMP_FILE" ]; then
  APPLIED="$(head -n 1 "$STAMP_FILE" | tr -d '[:space:]')"
fi
if [ "$APPLIED" = "$COMMIT" ]; then
  exit 0
fi

log "Updating $SITE_DIR from $BRANCH build $COMMIT"

TMP_DIR="$(mktemp -d /tmp/nexus-update.XXXXXX)"
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

TARBALL_URL="${RAW_BASE}/${BRANCH}/dist.tar.gz?v=${COMMIT}"
if ! curl -fsSL --connect-timeout 15 --max-time 120 --retry 3 --retry-delay 2 "$TARBALL_URL" -o "$TMP_DIR/dist.tar.gz"; then
  log "ERROR: could not download $TARBALL_URL"
  exit 1
fi
if [ ! -s "$TMP_DIR/dist.tar.gz" ]; then
  log "ERROR: downloaded tarball is empty"
  exit 1
fi

tar -tzf "$TMP_DIR/dist.tar.gz" > "$TMP_DIR/names.txt"
if grep -Eq '(^/|(^|/)\.\.(/|$))' "$TMP_DIR/names.txt"; then
  log "ERROR: tarball contains unsafe paths"
  exit 1
fi

mkdir -p "$TMP_DIR/site"
tar -xzf "$TMP_DIR/dist.tar.gz" -C "$TMP_DIR/site"
if [ ! -f "$TMP_DIR/site/index.html" ]; then
  log "ERROR: build has no index.html"
  exit 1
fi

SITE_PARENT="$(dirname "$SITE_DIR")"
SITE_NAME="$(basename "$SITE_DIR")"
STAGE="${SITE_PARENT}/.${SITE_NAME}-stage.$$"
OLD="${SITE_PARENT}/.${SITE_NAME}-old.$$"

$SUDO mkdir -p "$SITE_PARENT"
$SUDO rm -rf "$STAGE" "$OLD"
$SUDO mkdir -p "$STAGE"
$SUDO cp -a "$TMP_DIR/site/." "$STAGE/"
$SUDO chmod -R a+rX "$STAGE"

if [ -e "$SITE_DIR" ]; then
  $SUDO mv "$SITE_DIR" "$OLD"
fi
if ! $SUDO mv "$STAGE" "$SITE_DIR"; then
  log "ERROR: could not move new build into $SITE_DIR"
  if [ -e "$OLD" ]; then
    $SUDO mv "$OLD" "$SITE_DIR" || true
  fi
  exit 1
fi

if $SUDO systemctl reload "$CADDY_SERVICE" 2>/dev/null; then
  log "Reloaded $CADDY_SERVICE"
elif $SUDO systemctl restart "$CADDY_SERVICE" 2>/dev/null; then
  log "Restarted $CADDY_SERVICE"
else
  log "WARNING: could not reload or restart $CADDY_SERVICE; static files are updated"
fi

$SUDO rm -rf "$OLD"
write_stamp "$COMMIT"
log "Updated $SITE_DIR to $BRANCH build $COMMIT"
