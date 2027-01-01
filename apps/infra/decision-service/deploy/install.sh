#!/usr/bin/env bash
set -euo pipefail

# Initial deployment for decision-service on the OCI host.
# - creates ~/.config/decision-service (0700)
# - extracts GEMINI_API_KEY_2..5 from PROXY_ENV_PATH into .env (0600) without printing values
# - binds port 8318 strictly to Tailscale IPv4
# - provisions default callers via provision-callers.py
# - builds/starts container, verifies /healthz, and installs systemd user update timer

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "$SERVICE_DIR/../../.." && pwd)}"
PROXY_ENV_PATH="${PROXY_ENV_PATH:-$HOME/my-environment/nodes/oci-linux/proxy/.env}"
CONFIG_DIR="${CONFIG_DIR:-$HOME/.config/decision-service}"
TOKENS_DIR="${TOKENS_DIR:-$CONFIG_DIR/tokens}"
CALLERS_FILE="${CALLERS_FILE:-$CONFIG_DIR/callers.json}"
ENV_FILE="${ENV_FILE:-$CONFIG_DIR/.env}"
MARKER_FILE="${MARKER_FILE:-$CONFIG_DIR/deployed_commit}"
SYSTEMD_USER_DIR="${SYSTEMD_USER_DIR:-$HOME/.config/systemd/user}"
PORT="${PORT:-8318}"

log() { printf '[install] %s\n' "$*"; }
warn() { printf '[install] 警告: %s\n' "$*" >&2; }
fail() { printf '[install] エラー: %s\n' "$*" >&2; exit 1; }

command -v python3 >/dev/null 2>&1 || fail "python3 が見つかりません"
command -v docker >/dev/null 2>&1 || fail "docker が見つかりません"
command -v tailscale >/dev/null 2>&1 || fail "tailscale が見つかりません"

if [[ ! -f "$PROXY_ENV_PATH" ]]; then
  fail "PROXY_ENV_PATH が見つかりません: $PROXY_ENV_PATH"
fi

mkdir -p "$CONFIG_DIR" "$TOKENS_DIR" "$SYSTEMD_USER_DIR"
chmod 700 "$CONFIG_DIR" "$TOKENS_DIR"
log "設定ディレクトリ準備: ok ($CONFIG_DIR)"

bind_ip="$(tailscale ip -4 2>/dev/null | head -n1 | tr -d '[:space:]')"
if ! python3 - "$bind_ip" <<'PY'
import ipaddress, sys
ip = sys.argv[1] if len(sys.argv) > 1 else ""
try:
    addr = ipaddress.IPv4Address(ip)
except ValueError:
    raise SystemExit(1)
if addr.is_unspecified:
    raise SystemExit(1)
PY
then
  fail "tailscale ip -4 から有効な IPv4 アドレスを取得できませんでした"
fi
log "DECISION_BIND_IP 取得: ok"

umask 077
if ! python3 - "$PROXY_ENV_PATH" "$ENV_FILE" "$CALLERS_FILE" "$bind_ip" <<'PY'
import os
import sys
import tempfile
from pathlib import Path

proxy_env_path = Path(sys.argv[1])
out_env_path = Path(sys.argv[2])
callers_file = sys.argv[3]
bind_ip = sys.argv[4]

ALLOWED_KEYS = (
    "GEMINI_API_KEY_2",
    "GEMINI_API_KEY_3",
    "GEMINI_API_KEY_4",
    "GEMINI_API_KEY_5",
)

def parse_env(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key not in ALLOWED_KEYS:
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if any(ch in val for ch in ("\n", "\r", "\0")):
            raise SystemExit(f"不正な文字が {key} に含まれています")
        if val:
            found[key] = val
    return found

extracted = parse_env(proxy_env_path)
missing = [k for k in ALLOWED_KEYS if k not in extracted]
if missing:
    print(f"[install] エラー: proxy .env に必要なキーが不足しています ({len(extracted)}/4): {','.join(missing)}", file=sys.stderr)
    raise SystemExit(1)

lines = [
    f"DECISION_BIND_IP={bind_ip}",
    f"DECISION_CALLERS_FILE={callers_file}",
    f"DECISION_ENV_FILE={out_env_path}",
]
for k in ALLOWED_KEYS:
    lines.append(f"{k}={extracted[k]}")
lines.append("VOICE_ACTION_TIMEOUT_SEC=1.5")
lines.append("NEWS_AXES_TIMEOUT_SEC=30.0")

fd, tmp_name = tempfile.mkstemp(prefix=".tmp-env-", dir=str(out_env_path.parent))
tmp_path = Path(tmp_name)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, out_env_path)
except BaseException:
    tmp_path.unlink(missing_ok=True)
    raise

print(f"[install] GEMINI_API_KEY_2..5 抽出・.env 書き込み: ok ({len(extracted)}/4 件)")
PY
then
  fail ".env の生成に失敗しました"
fi
umask 022
chmod 600 "$ENV_FILE"

# Callers on the same host (e.g. candidate-f-shadow) discover the endpoint
# via this file; it contains the tailnet address, so keep it host-local.
URL_FILE="$CONFIG_DIR/url"
printf 'http://%s:%s\n' "$bind_ip" "$PORT" > "$URL_FILE"
chmod 600 "$URL_FILE"
log "接続先URLファイル記録: ok ($URL_FILE)"

log "呼び出し側トークンを準備します"
python3 "$SCRIPT_DIR/provision-callers.py" \
  --callers-file "$CALLERS_FILE" \
  --tokens-dir "$TOKENS_DIR" \
  --ensure-defaults

log "コンテナをビルド・起動します"
DECISION_ENV_FILE="$ENV_FILE" docker compose \
  -f "$SERVICE_DIR/docker-compose.yml" \
  --env-file "$ENV_FILE" \
  up -d --build

healthy=0
for _ in $(seq 1 30); do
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
    healthy=1
    break
  fi
  sleep 0.5
done

if [[ "$healthy" -eq 1 ]]; then
  log "/healthz 確認: ok"
else
  fail "/healthz 確認: failed"
fi

if git -C "$REPO_DIR" rev-parse HEAD >/dev/null 2>&1; then
  git -C "$REPO_DIR" rev-parse HEAD > "$MARKER_FILE"
  chmod 600 "$MARKER_FILE"
  log "配置コミットマーカー記録: ok"
fi

install -m 0644 "$SCRIPT_DIR/systemd/decision-service-update.service" "$SYSTEMD_USER_DIR/decision-service-update.service"
install -m 0644 "$SCRIPT_DIR/systemd/decision-service-update.timer" "$SYSTEMD_USER_DIR/decision-service-update.timer"
chmod +x "$SCRIPT_DIR/install.sh" "$SCRIPT_DIR/update.sh" "$SCRIPT_DIR/provision-callers.py"

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload
  systemctl --user enable --now decision-service-update.timer
  log "systemd user timer 有効化: ok (decision-service-update.timer)"
else
  warn "systemctl が見つからないため timer 有効化をスキップしました"
fi

if command -v loginctl >/dev/null 2>&1; then
  if ! loginctl enable-linger "$USER" 2>/dev/null; then
    warn "loginctl enable-linger に失敗しました。必要に応じて sudo loginctl enable-linger $USER を実行してください。"
  fi
fi

log "install 完了"
