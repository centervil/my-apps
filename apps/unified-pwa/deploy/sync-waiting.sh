#!/usr/bin/env bash
set -euo pipefail

# Sync waiting.json (the waiting-items ledger) from the Muse VM to the OCI
# host. The server reads the file on every /api/state request, so no restart
# is needed after syncing.
#
# Usage:
#   bash sync-waiting.sh
#
# Environment:
#   SOURCE    source JSON path (default: ~/workspace/main-digest/waiting.json)
#   SSH_TS    wrapper script (default: ~/workspace/tailscale-ssh/ssh-ts.sh)
#   OCI_HOST  host alias passed to the wrapper (default: oci-host)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="${SOURCE:-$HOME/workspace/main-digest/waiting.json}"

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

bash "$SCRIPT_DIR/sync-file.sh" "$SOURCE" "workspace/unified-pwa-data/waiting.json"
echo "[sync-waiting] 完了"
