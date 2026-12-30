#!/usr/bin/env bash
set -euo pipefail

# Regenerate the dashboard status.json on the OCI host itself, hourly.
#
# Why: status.json used to be regenerated only by a Muse-side cron every
# 6 hours (skipping the night), so 今日/状態 showed data up to ~12 hours old
# (2026-12-30 feedback: "データが古すぎる"). The generator
# (my-life projects/dashboard/refresh.py) only needs the gh CLI, which is
# authenticated on this host, so it can run locally with no agent involved.
#
# It runs in a scratch copy so the my-life checkout stays clean for
# my-life-pull.timer, and writes the result to
# ~/workspace/unified-pwa-data/status.json (the server's STATUS_JSON).
# The waiting ledger copy in the same directory is used as input; that
# file itself is still synced from the Muse VM (sync-waiting.sh).

MY_LIFE_DIR="${MY_LIFE_DIR:-$HOME/workspace/my-life}"
DATA_DIR="${DATA_DIR:-$HOME/workspace/unified-pwa-data}"
SCRATCH="$DATA_DIR/dashboard-refresh"

mkdir -p "$SCRATCH/projects" "$SCRATCH/state" "$DATA_DIR"
rm -rf "$SCRATCH/projects/dashboard"
cp -r "$MY_LIFE_DIR/projects/dashboard" "$SCRATCH/projects/dashboard"
cp "$MY_LIFE_DIR/state/now.md" "$SCRATCH/state/now.md" 2>/dev/null || true

cd "$SCRATCH"
WAITING_JSON_PATH="$DATA_DIR/waiting.json" \
  python3 projects/dashboard/refresh.py

install -m 0644 "$SCRATCH/projects/dashboard/status.json" "$DATA_DIR/status.json"
echo "[refresh-status] 完了: $DATA_DIR/status.json"
