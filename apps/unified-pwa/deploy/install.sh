#!/usr/bin/env bash
set -euo pipefail

# Initial deployment for the Unified PWA on the OCI host.
# - places the my-apps repository (clone if missing)
# - writes the environment file
# - installs and enables the systemd user service and update timer
# - exposes the service on the tailnet via `tailscale serve`

REPO_URL="${REPO_URL:-https://github.com/centervil/my-apps.git}"
APP_DIR="${APP_DIR:-$HOME/workspace/my-apps}"
DATA_DIR="${DATA_DIR:-$HOME/workspace/unified-pwa-data}"
CONFIG_DIR="$HOME/.config/unified-pwa"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"
PORT="${PORT:-8317}"
HTTPS_PORT="${HTTPS_PORT:-3005}"
WAITING_JSON="${WAITING_JSON:-$DATA_DIR/waiting.json}"
STATUS_JSON="${STATUS_JSON:-$DATA_DIR/status.json}"
MANGA_CARDS_PATH="${MANGA_CARDS_PATH:-$DATA_DIR/manga-cards.json}"
CHECKS_PATH="${CHECKS_PATH:-$DATA_DIR/checks.json}"
OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://127.0.0.1:3002}"
OPENCODE_TIMEOUT="${OPENCODE_TIMEOUT:-120}"

PWA_DIR="$APP_DIR/apps/unified-pwa"

log() { printf '[install] %s\n' "$*"; }
warn() { printf '[install] 警告: %s\n' "$*" >&2; }

if [[ ! -d "$APP_DIR/.git" ]]; then
  log "リポジトリを clone します: $REPO_URL -> $APP_DIR"
  mkdir -p "$(dirname "$APP_DIR")"
  git clone "$REPO_URL" "$APP_DIR"
else
  log "既存リポジトリを使用します: $APP_DIR"
  current_branch="$(git -C "$APP_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
  if [[ "$current_branch" == "main" ]]; then
    if ! git -C "$APP_DIR" pull --ff-only origin main; then
      warn "git pull --ff-only origin main に失敗しました。手動で main を最新化してください。"
    fi
  else
    warn "APP_DIR が main ブランチではありません ($current_branch)。main を最新化してから実行してください。"
  fi
fi

if [[ ! -f "$PWA_DIR/server.py" ]]; then
  echo "error: $PWA_DIR/server.py が見つかりません。main ブランチに Issue #276 がマージされているか確認してください。" >&2
  exit 1
fi

if [[ ! -f "$STATUS_JSON" ]]; then
  warn "STATUS_JSON が見つかりません: $STATUS_JSON（画面は警告付きで動作します）"
fi
if [[ ! -f "$WAITING_JSON" ]]; then
  warn "WAITING_JSON が見つかりません: $WAITING_JSON（sync-waiting.sh で同期するまで空表示になります）"
fi

if command -v npm >/dev/null 2>&1; then
  log "フロントエンドをビルドします"
  bash "$PWA_DIR/deploy/build-frontend.sh" || warn "フロントエンドのビルドに失敗しました。Node.js (^20.19.0 || >=22.12.0) を確認してください。"
else
  warn "npm が見つかりません。フロントエンドのビルドには Node.js (^20.19.0 || >=22.12.0) が必要です。"
fi

mkdir -p "$DATA_DIR" "$CONFIG_DIR" "$SYSTEMD_USER_DIR"

umask 077
cat > "$CONFIG_DIR/env" <<EOF
WAITING_JSON=$WAITING_JSON
STATUS_JSON=$STATUS_JSON
CHECKS_PATH=$CHECKS_PATH
MANGA_CARDS_PATH=$MANGA_CARDS_PATH
PORT=$PORT
OPENCODE_BASE_URL=$OPENCODE_BASE_URL
OPENCODE_TIMEOUT=$OPENCODE_TIMEOUT
EOF
umask 022
chmod 600 "$CONFIG_DIR/env"

install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa.service" "$SYSTEMD_USER_DIR/unified-pwa.service"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-update.service" "$SYSTEMD_USER_DIR/unified-pwa-update.service"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-update.timer" "$SYSTEMD_USER_DIR/unified-pwa-update.timer"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-status-refresh.service" "$SYSTEMD_USER_DIR/unified-pwa-status-refresh.service"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-status-refresh.timer" "$SYSTEMD_USER_DIR/unified-pwa-status-refresh.timer"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-auto-formalize.service" "$SYSTEMD_USER_DIR/unified-pwa-auto-formalize.service"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-auto-formalize.timer" "$SYSTEMD_USER_DIR/unified-pwa-auto-formalize.timer"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-health.service" "$SYSTEMD_USER_DIR/unified-pwa-health.service"
install -m 0644 "$PWA_DIR/deploy/systemd/unified-pwa-health.timer" "$SYSTEMD_USER_DIR/unified-pwa-health.timer"
chmod +x "$PWA_DIR/deploy/install.sh" "$PWA_DIR/deploy/update.sh" "$PWA_DIR/deploy/sync-waiting.sh" "$PWA_DIR/deploy/build-frontend.sh" "$PWA_DIR/deploy/refresh-status.sh" "$PWA_DIR/deploy/auto-formalize.sh" "$PWA_DIR/deploy/health-check.py"

systemctl --user daemon-reload
systemctl --user enable --now unified-pwa.service
systemctl --user enable --now unified-pwa-update.timer
systemctl --user enable --now unified-pwa-status-refresh.timer
systemctl --user enable --now unified-pwa-auto-formalize.timer
systemctl --user enable --now unified-pwa-health.timer
systemctl --user start unified-pwa-status-refresh.service || warn "status.json の初回生成に失敗しました（gh 認証を確認してください）"

if command -v loginctl >/dev/null 2>&1; then
  if ! loginctl enable-linger "$USER" 2>/dev/null; then
    warn "loginctl enable-linger に失敗しました。sudo loginctl enable-linger $USER を実行してください。"
  fi
fi

healthy=0
for _ in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1; then
    healthy=1
    break
  fi
  sleep 0.5
done
if [[ "$healthy" -eq 1 ]]; then
  log "ヘルスチェック成功: http://127.0.0.1:${PORT}/healthz"
else
  warn "ヘルスチェックに失敗しました。journalctl --user -u unified-pwa -n 50 を確認してください。"
fi

if command -v tailscale >/dev/null 2>&1; then
  if tailscale serve --bg --https="${HTTPS_PORT}" "http://127.0.0.1:${PORT}"; then
    log "tailscale serve を設定しました (https:${HTTPS_PORT} -> http://127.0.0.1:${PORT})"
  else
    warn "tailscale serve の設定に失敗しました。権限不足の場合は次を実行してください: sudo tailscale serve --bg --https=${HTTPS_PORT} http://127.0.0.1:${PORT}"
  fi
else
  warn "tailscale コマンドが見つかりません。導入後に次を実行してください: tailscale serve --bg --https=${HTTPS_PORT} http://127.0.0.1:${PORT}"
fi

cat <<EOF

[install] 完了
- サービス: systemctl --user status unified-pwa.service
- ログ:     journalctl --user -u unified-pwa -f
- 自動更新: systemctl --user list-timers unified-pwa-update.timer
- 環境設定: $CONFIG_DIR/env
- ローカル: http://127.0.0.1:${PORT}/
- tailnet:  https://<OCIホスト名>:${HTTPS_PORT}/ （tailscale serve の設定先）
EOF
