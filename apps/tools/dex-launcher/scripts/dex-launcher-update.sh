#!/bin/bash
# dex-launcher 自動更新。
# my-apps リポジトリから apps/tools/dex-launcher を取得し、テストを通った
# 版だけを current シンボリックリンクで切り替える。失敗時は現行版のまま。
# 使い方:
#   dex-launcher-update --check-and-apply  # 新版があれば適用し exit 10
#   dex-launcher-update --rollback         # 前の版へ戻す
# 配置先: ${DEX_LAUNCHER_HOME:-~/.local/share/dex-launcher}
#   versions/<version>-<sha>/  各版の実体
#   current -> versions/...    現行版
#   previous                   前の版のパス（ロールバック用）
#   VERSION                    現行バージョン記録
set -u
HOME_DIR="${DEX_LAUNCHER_HOME:-$HOME/.local/share/dex-launcher}"
REPO="${DEX_LAUNCHER_REPO:-https://github.com/centervil/my-apps.git}"
APP_PATH="apps/tools/dex-launcher"
mkdir -p "$HOME_DIR/versions" "$HOME_DIR/bin"

current_version() { cat "$HOME_DIR/VERSION" 2>/dev/null || echo "0.0.0"; }

rollback() {
  local prev
  prev=$(cat "$HOME_DIR/previous" 2>/dev/null || true)
  if [ -n "$prev" ] && [ -d "$prev" ]; then
    ln -sfn "$prev" "$HOME_DIR/current"
    basename "$prev" | sed 's/-.*//' > "$HOME_DIR/VERSION"
    echo "rolled back to $(current_version)"
    return 0
  fi
  echo "ロールバック先がありません" >&2
  return 1
}

fetch_latest() {
  # 浅いクローンを更新し、対象パスだけ取り出す
  local clone="$HOME_DIR/repo"
  if [ -d "$clone/.git" ]; then
    git -C "$clone" fetch --depth 1 origin main -q && \
      git -C "$clone" reset --hard -q origin/main
  else
    git clone --depth 1 --filter=blob:none --sparse "$REPO" "$clone" -q && \
      git -C "$clone" sparse-checkout set "$APP_PATH"
  fi
}

apply_update() {
  fetch_latest || { echo "取得に失敗。現行版のまま" >&2; return 1; }
  local src="$HOME_DIR/repo/$APP_PATH"
  local version sha dest
  version=$(grep -oE '__version__ = "[^"]+"' "$src/dex_launcher/__init__.py" | cut -d'"' -f2)
  sha=$(git -C "$HOME_DIR/repo" rev-parse --short HEAD)
  dest="$HOME_DIR/versions/$version-$sha"
  if [ "$(current_version)" = "$version" ] && [ -d "$dest" ]; then
    echo "already up to date ($version)"
    return 0
  fi
  rm -rf "$dest.tmp"
  cp -r "$src" "$dest.tmp"
  # テストを通った版だけを有効化する
  if ! (cd "$dest.tmp" && python3 -m unittest discover -s tests -q >/dev/null 2>&1); then
    echo "新版のテストが失敗。現行版のまま" >&2
    rm -rf "$dest.tmp"
    return 1
  fi
  rm -rf "$dest"
  mv "$dest.tmp" "$dest"
  if [ -L "$HOME_DIR/current" ]; then
    readlink -f "$HOME_DIR/current" > "$HOME_DIR/previous"
  fi
  ln -sfn "$dest" "$HOME_DIR/current"
  echo "$version" > "$HOME_DIR/VERSION"
  echo "updated to $version ($sha)"
  return 10
}

case "${1:-}" in
  --rollback) rollback ;;
  --check-and-apply|"") apply_update ;;
  *) echo "使い方: $0 [--check-and-apply|--rollback]" >&2; exit 2 ;;
esac
