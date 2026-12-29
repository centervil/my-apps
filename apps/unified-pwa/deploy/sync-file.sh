#!/usr/bin/env bash
set -euo pipefail

# Sync a local file to the OCI host over the tailnet via the ssh-ts wrapper.
# Plain ssh/scp do not work from the Muse VM (proxy resets the connection);
# base64 over stdin through ssh-ts.sh is the proven route.
#
# Usage:
#   sync-file.sh <local-file> <remote-path-relative-to-home>
#
# Environment:
#   SSH_TS    wrapper script (default: ~/workspace/tailscale-ssh/ssh-ts.sh)
#   OCI_HOST  host alias passed to the wrapper (default: oci-host)

if [[ $# -ne 2 ]]; then
  echo "usage: sync-file.sh <local-file> <remote-path-relative-to-home>" >&2
  exit 2
fi

SOURCE="$1"
REMOTE_PATH="$2"
SSH_TS="${SSH_TS:-$HOME/workspace/tailscale-ssh/ssh-ts.sh}"
OCI_HOST="${OCI_HOST:-oci-host}"

if [[ ! -f "$SOURCE" ]]; then
  echo "error: 送信元が見つかりません: $SOURCE" >&2
  exit 1
fi
if [[ ! -x "$SSH_TS" ]]; then
  echo "error: ssh-ts ラッパーが見つかりません: $SSH_TS" >&2
  exit 1
fi

remote_dir="$(dirname "$REMOTE_PATH")"
# The remote side decodes into a temp file in the target directory, then
# renames it into place so readers never see a partial file.
base64 -w0 "$SOURCE" | "$SSH_TS" "$OCI_HOST" \
  "mkdir -p \"\$HOME/$remote_dir\" && base64 -d > \"\$HOME/$REMOTE_PATH.tmp.\$\$\" && mv \"\$HOME/$REMOTE_PATH.tmp.\$\$\" \"\$HOME/$REMOTE_PATH\""

echo "[sync-file] 同期完了: $SOURCE -> $OCI_HOST:$REMOTE_PATH"
