#!/usr/bin/env bash
set -euo pipefail

# Sync waiting.json from the Muse VM to the OCI host over the tailnet.
# Usage:
#   OCI_HOST=<oci-tailscale-host> bash sync-waiting.sh
#   bash sync-waiting.sh <oci-tailscale-host>
#
# Optional environment variables:
#   SOURCE       source JSON path (default: WAITING_JSON or ~/workspace/unified-pwa-data/waiting.json)
#   REMOTE_PATH  destination path on OCI; relative to remote $HOME or absolute
#                (default: workspace/unified-pwa-data/waiting.json)
#   SSH_OPTS     extra ssh/scp options

usage() {
  cat <<'EOF'
使い方: OCI_HOST=<oci-host> bash sync-waiting.sh [oci-host]

Muse 側 VM の waiting.json を JSON として検証したうえで、
tailnet 経由で OCI ホストの ~/workspace/unified-pwa-data/waiting.json へ
原子的にコピーします（一時ファイルへ転送後に mv）。
サーバーは /api/state のたびにファイルを読むため、再起動は不要です。

環境変数:
  OCI_HOST     コピー先 OCI ホストの tailscale 名（第1引数でも指定可）
  SOURCE       送信元 waiting.json
  REMOTE_PATH  送信先パス（OCI の $HOME 相対または絶対パス）
  SSH_OPTS     ssh/scp に追加するオプション
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

SOURCE="${SOURCE:-${WAITING_JSON:-$HOME/workspace/unified-pwa-data/waiting.json}}"
REMOTE_PATH="${REMOTE_PATH:-workspace/unified-pwa-data/waiting.json}"
OCI_HOST="${OCI_HOST:-${1:-}}"

if [[ -z "$OCI_HOST" ]]; then
  echo "error: OCI_HOST または第1引数に OCI ホストを指定してください。" >&2
  usage >&2
  exit 2
fi

if [[ ! -f "$SOURCE" ]]; then
  echo "error: 送信元が見つかりません: $SOURCE" >&2
  exit 1
fi

python3 - "$SOURCE" <<'PY'
import json
import sys

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
except (OSError, json.JSONDecodeError) as exc:
    print(f"error: waiting.json を JSON として読めません: {exc}", file=sys.stderr)
    sys.exit(1)
if not isinstance(data, dict) or not isinstance(data.get("items"), list):
    print("error: waiting.json に items 配列がありません", file=sys.stderr)
    sys.exit(1)
PY

if [[ "$REMOTE_PATH" == /* ]]; then
  remote_abs="$REMOTE_PATH"
else
  remote_abs="\$HOME/$REMOTE_PATH"
fi
remote_dir="$(dirname "$remote_abs")"
remote_tmp_abs="${remote_abs}.tmp.$$"
remote_tmp="${REMOTE_PATH}.tmp.$$"

# shellcheck disable=SC2086
ssh ${SSH_OPTS:-} "$OCI_HOST" "mkdir -p \"$remote_dir\""
# shellcheck disable=SC2086
scp ${SSH_OPTS:-} "$SOURCE" "$OCI_HOST:$remote_tmp"
# shellcheck disable=SC2086
ssh ${SSH_OPTS:-} "$OCI_HOST" "mv \"$remote_tmp_abs\" \"$remote_abs\""

echo "[sync-waiting] 同期完了: $SOURCE -> $OCI_HOST:$REMOTE_PATH"
