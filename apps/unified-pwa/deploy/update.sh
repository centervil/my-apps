#!/usr/bin/env bash
set -euo pipefail

# Pull main for the Unified PWA and restart the service only when HEAD changed.
# Intended to be run by unified-pwa-update.timer (every 15 minutes).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
BRANCH="${BRANCH:-main}"
SERVICE_NAME="${SERVICE_NAME:-unified-pwa.service}"

log() { printf '[update] %s\n' "$*"; }

cd "$REPO_DIR"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "[update] 作業ツリーに変更があるため自動更新をスキップします: $REPO_DIR" >&2
  exit 1
fi

current_branch="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$current_branch" != "$BRANCH" ]]; then
  echo "[update] $BRANCH ブランチではないため更新をスキップします (現在: $current_branch)" >&2
  exit 1
fi

before="$(git rev-parse HEAD)"
git fetch --quiet origin "$BRANCH"
remote="$(git rev-parse "origin/$BRANCH")"

if [[ "$before" == "$remote" ]]; then
  log "変更なし ($before)"
  exit 0
fi

git pull --ff-only origin "$BRANCH"
after="$(git rev-parse HEAD)"

if [[ "$before" != "$after" ]]; then
  if ! bash "$SCRIPT_DIR/build-frontend.sh"; then
    echo "[update] フロントエンドのビルドに失敗しました。旧 public/ のまま再起動します。" >&2
  fi
  systemctl --user restart "$SERVICE_NAME"
  log "更新を適用して再起動しました: $before -> $after"
else
  log "HEAD は変わりませんでした"
fi
