#!/usr/bin/env bash
set -euo pipefail

# Rebuild and restart decision-service only when files under
# apps/infra/decision-service changed compared to deployed_commit marker.
# Does NOT run git pull (unified-pwa update handles repository sync).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "$SERVICE_DIR/../../.." && pwd)}"
SERVICE_SUBDIR="apps/infra/decision-service"
COMPOSE_FILE="$SERVICE_DIR/docker-compose.yml"

CONFIG_DIR="${CONFIG_DIR:-$HOME/.config/decision-service}"
ENV_FILE="${ENV_FILE:-$CONFIG_DIR/.env}"
MARKER_FILE="${MARKER_FILE:-$CONFIG_DIR/deployed_commit}"
PORT="${PORT:-8318}"

log() { printf '[update] %s\n' "$*"; }
warn() { printf '[update] 警告: %s\n' "$*" >&2; }

if [[ ! -f "$ENV_FILE" ]]; then
  warn ".env が存在しないためスキップします: $ENV_FILE"
  exit 1
fi

cd "$REPO_DIR"

if [[ -n "$(git status --porcelain)" ]]; then
  log "作業ツリーに変更があるため更新をスキップします"
  exit 0
fi

current_head="$(git rev-parse HEAD)"
prev_head=""
if [[ -f "$MARKER_FILE" ]]; then
  prev_head="$(tr -d '[:space:]' < "$MARKER_FILE")"
fi

if [[ "$prev_head" == "$current_head" ]]; then
  log "HEAD 変更なし ($current_head)"
  exit 0
fi

if [[ -n "$prev_head" ]] && git cat-file -e "${prev_head}^{commit}" 2>/dev/null; then
  if git diff --quiet "$prev_head" "$current_head" -- "$SERVICE_SUBDIR"; then
    printf '%s\n' "$current_head" > "$MARKER_FILE"
    log "$SERVICE_SUBDIR に変更なし (マーカー更新のみ)"
    exit 0
  fi
fi

bind_ip="$(python3 - "$ENV_FILE" <<'PY'
import sys
from pathlib import Path

for raw in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    if k.strip() == "DECISION_BIND_IP":
        print(v.strip().strip('"').strip("'"))
        break
PY
)"

if [[ -z "$bind_ip" ]]; then
  warn "DECISION_BIND_IP を .env から取得できません"
  exit 1
fi

check_healthz() {
  local tries="${1:-30}"
  for _ in $(seq 1 "$tries"); do
    if python3 - "$bind_ip" "$PORT" <<'PY'
import json, sys, urllib.request
url = f"http://{sys.argv[1]}:{sys.argv[2]}/healthz"
try:
    with urllib.request.urlopen(url, timeout=2) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        raise SystemExit(0 if resp.status == 200 and data.get("ok") is True else 1)
except Exception:
    raise SystemExit(1)
PY
    then
      return 0
    fi
    sleep 0.5
  done
  return 1
}

has_previous=0
if docker image inspect decision-service:latest >/dev/null 2>&1; then
  docker tag decision-service:latest decision-service:previous
  has_previous=1
fi

log "変更を検出したため再ビルド・再起動を実行します ($SERVICE_SUBDIR)"
if DECISION_ENV_FILE="$ENV_FILE" docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" up -d --build \
   && check_healthz 30; then
  printf '%s\n' "$current_head" > "$MARKER_FILE"
  log "更新・/healthz 確認: ok"
  exit 0
fi

warn "更新または /healthz に失敗しました。直前イメージへのロールバックを試行します"
if [[ "$has_previous" -eq 1 ]]; then
  docker tag decision-service:previous decision-service:latest
  DECISION_ENV_FILE="$ENV_FILE" docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" up -d --no-build || true
  if check_healthz 20; then
    warn "直前イメージへのロールバック: ok"
  else
    warn "直前イメージへのロールバック後 /healthz: failed"
  fi
else
  warn "退避イメージが存在しないためロールバックできませんでした"
fi
exit 1
