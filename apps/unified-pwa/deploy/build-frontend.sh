#!/usr/bin/env bash
set -euo pipefail

# Build the React frontend (frontend/) into public/ atomically.
#
# - Version is stamped automatically: <date>+<git short sha>, with a
#   -live<HHMMSS> suffix when the frontend has uncommitted changes
#   (production live edits). The same version goes into the client bundle,
#   public/version.json (read by server.py for /api/state app_version),
#   and the service worker cache name, so resumed PWAs reload themselves.
# - The build goes to public.next/ first and is swapped into public/ only
#   after success, so a failed build never breaks the running app.
# - Usage: build-frontend.sh [--fast]
#   --fast skips `npm ci` when node_modules already exists (live edits).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTEND_DIR="$APP_DIR/frontend"
FAST=0
[[ "${1:-}" == "--fast" ]] && FAST=1

log() { printf '[build-frontend] %s\n' "$*"; }

if ! command -v npm >/dev/null 2>&1; then
  echo "error: npm が見つかりません。Node.js (^20.19.0 || >=22.12.0) が必要です。" >&2
  exit 1
fi

if [[ -n "${APP_VERSION:-}" ]]; then
  VERSION="$APP_VERSION"
else
  sha="$(git -C "$APP_DIR" rev-parse --short HEAD 2>/dev/null || echo nogit)"
  VERSION="$(date +%Y-%m-%d)+$sha"
  if [[ -n "$(git -C "$APP_DIR" status --porcelain -- frontend 2>/dev/null)" ]]; then
    VERSION="$VERSION-live$(date +%H%M%S)"
  fi
fi
log "バージョン: $VERSION"

cd "$FRONTEND_DIR"
if [[ "$FAST" -eq 1 && -d node_modules ]]; then
  log "npm ci をスキップします (--fast)"
else
  npm ci --no-audit --no-fund
fi

rm -rf "$APP_DIR/public.next"
APP_VERSION="$VERSION" npm run build -- --outDir ../public.next --emptyOutDir

printf '{"version": "%s"}\n' "$VERSION" > "$APP_DIR/public.next/version.json"
sed -i "s/__CACHE_VERSION__/$VERSION/" "$APP_DIR/public.next/sw.js"

rm -rf "$APP_DIR/public.old"
if [[ -d "$APP_DIR/public" ]]; then
  mv "$APP_DIR/public" "$APP_DIR/public.old"
fi
mv "$APP_DIR/public.next" "$APP_DIR/public"
rm -rf "$APP_DIR/public.old"

log "完了: public/ を更新しました（リロードで反映）"
