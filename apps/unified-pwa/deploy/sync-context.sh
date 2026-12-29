#!/usr/bin/env bash
set -euo pipefail

# Sync the generated sidebar-chat context file to the OCI host.
# Generate it first with build-context.py (see deploy/README.md).
# The server detects the content hash change and starts a fresh chat
# session with the new context on the next message.
#
# Usage:
#   bash sync-context.sh [generated-context-path]
#
# Environment:
#   SSH_TS    wrapper script (default: ~/workspace/tailscale-ssh/ssh-ts.sh)
#   OCI_HOST  host alias passed to the wrapper (default: oci-host)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="${1:-/tmp/unified-pwa-context.md}"

if [[ ! -f "$SOURCE" ]]; then
  echo "error: 生成物が見つかりません: $SOURCE（先に build-context.py を実行）" >&2
  exit 1
fi

bash "$SCRIPT_DIR/sync-file.sh" "$SOURCE" ".config/unified-pwa/context.md"
echo "[sync-context] 完了"
