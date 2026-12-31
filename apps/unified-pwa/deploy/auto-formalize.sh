#!/usr/bin/env bash
set -uo pipefail

# Automatically formalize live (production) edits: detect a stable dirty
# working tree under apps/unified-pwa, branch it, open a PR, wait for CI,
# merge on green, then sync this checkout back to main. On CI failure the
# PR is left open, the live edits are restored into the working tree, and
# the same diff is not retried (a changed diff gets a new attempt).
# Run by unified-pwa-auto-formalize.timer on the OCI host; uses no Muse
# execution quota. GitHub Actions cost per formalization is one PR run of
# the unified-pwa workflow (~2-3 min); the squash merge carries [skip ci]
# when main did not move, so the push does not re-run the same tree.
# A daily cap bounds the worst case well inside the free Actions budget.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
APP_PATH="apps/unified-pwa"
STATE_DIR="${AUTO_FORMALIZE_STATE_DIR:-$HOME/.local/state/unified-pwa-auto}"
DAILY_CAP="${AUTO_FORMALIZE_DAILY_CAP:-4}"
SERVICE_NAME="${SERVICE_NAME:-unified-pwa.service}"
mkdir -p "$STATE_DIR"

log() { printf '[auto-formalize] %s\n' "$*"; }

# One run at a time.
exec 9>"$STATE_DIR/lock"
if ! flock -n 9; then
  log "別の実行が進行中のためスキップ"
  exit 0
fi

cd "$REPO_DIR" || exit 1

record() { # status detail
  python3 - "$STATE_DIR/last-result.json" "$1" "$2" <<'PY'
import json, sys, datetime
path, status, detail = sys.argv[1], sys.argv[2], sys.argv[3]
data = {"at": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).isoformat(timespec="seconds"),
        "status": status, "detail": detail}
with open(path, "w") as f:
    json.dump(data, f, ensure_ascii=False)
PY
}

porcelain="$(git status --porcelain)"
if [[ -z "$porcelain" ]]; then
  rm -f "$STATE_DIR/seen-hash"
  log "未反映変更なし"
  exit 0
fi

# Only formalize when every change is inside the app. Anything else is a
# human/agent working state we must not sweep into an automatic PR.
outside="$(printf '%s\n' "$porcelain" | cut -c4- | grep -v "^$APP_PATH/" || true)"
if [[ -n "$outside" ]]; then
  log "アプリ外の変更があるためスキップ: $outside"
  record blocked "アプリ外の変更: $outside"
  exit 0
fi

# Stability: the same diff must be seen twice (timer runs every 15 min),
# so an edit still in progress is not captured half-way.
diff_hash="$(
  {
    git diff HEAD -- "$APP_PATH"
    git ls-files --others --exclude-standard -- "$APP_PATH" | while IFS= read -r f; do
      printf 'untracked %s ' "$f"; sha256sum "$f" 2>/dev/null | cut -d' ' -f1
    done
  } | sha256sum | cut -d' ' -f1
)"

if [[ "${AUTO_FORMALIZE_FORCE:-}" != "1" ]]; then
  seen="$(cat "$STATE_DIR/seen-hash" 2>/dev/null || true)"
  if [[ "$seen" != "$diff_hash" ]]; then
    printf '%s' "$diff_hash" > "$STATE_DIR/seen-hash"
    log "未反映変更を検知。安定確認のため次回実行で正規反映します"
    exit 0
  fi
fi

failed_hash="$(cat "$STATE_DIR/failed-hash" 2>/dev/null || true)"
if [[ "$failed_hash" == "$diff_hash" && "${AUTO_FORMALIZE_FORCE:-}" != "1" ]]; then
  log "前回CI失敗した差分と同じため再試行しません（PRが開いたまま残っています）"
  exit 0
fi

today="$(date +%Y-%m-%d)"
count_file="$STATE_DIR/count-$today"
count="$(cat "$count_file" 2>/dev/null || echo 0)"
if [[ "$count" -ge "$DAILY_CAP" ]]; then
  log "本日の自動正規反映上限 ($DAILY_CAP) に達したためスキップ"
  record capped "本日の上限 $DAILY_CAP 件"
  exit 0
fi

current_branch="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$current_branch" != "main" ]]; then
  log "main ブランチではないためスキップ (現在: $current_branch)"
  record blocked "branch=$current_branch"
  exit 0
fi

git fetch --quiet origin main || { log "fetch 失敗"; record error "git fetch 失敗"; exit 0; }
base_sha="$(git rev-parse HEAD)"

branch="auto/live-$(date +%Y%m%d-%H%M%S)"
restore_live() {
  # Back on main with the live edits restored as working-tree changes,
  # so production keeps running the edited code after a failure.
  git switch --quiet main 2>/dev/null || true
  if git cherry-pick -n "$commit_sha" >/dev/null 2>&1; then
    git restore --staged . >/dev/null 2>&1 || true
  fi
  bash "$SCRIPT_DIR/build-frontend.sh" --fast >/dev/null 2>&1 || true
  systemctl --user restart "$SERVICE_NAME" >/dev/null 2>&1 || true
}

git switch --quiet -c "$branch" || { record error "ブランチ作成失敗"; exit 0; }
git add -- "$APP_PATH"
if ! git commit --quiet -m "fix(unified-pwa): 本番直接編集の自動正規反映 (#276)"; then
  git switch --quiet main
  record error "コミット失敗"
  exit 0
fi
commit_sha="$(git rev-parse HEAD)"
printf '%s' "$((count + 1))" > "$count_file"

if ! git push --quiet -u origin "$branch"; then
  restore_live
  record error "push 失敗 ($branch)"
  exit 0
fi

pr_url="$(gh pr create --base main --head "$branch" \
  --title "fix(unified-pwa): 本番直接編集の自動正規反映 (#276)" \
  --body "本番直接編集（サイドバーエージェントの自己編集・即時修正）を自動で正規反映するPRです。CIが通れば自動マージされ、OCIチェックアウトはmainへ同期されます。CI失敗時はマージされず、このPRが残ります。" 2>/dev/null)"
if [[ -z "$pr_url" ]]; then
  restore_live
  record error "PR作成失敗 ($branch)"
  exit 0
fi
log "PR作成: $pr_url"

# Wait for CI (bounded). Poll manually: gh 2.45's `pr checks --watch`
# exits 8 immediately while checks are pending (measured 2026-12-31),
# which would misread every run as a CI failure. Exit codes here:
# 0 = all pass, 8 = still pending, anything else = failure.
ci_ok=0
sleep 15
for _ in $(seq 1 60); do
  checks_out="$(gh pr checks "$pr_url" 2>&1)"
  checks_rc=$?
  case $checks_rc in
    0) ci_ok=1; break ;;
    8) sleep 20 ;;
    *)
      # Right after PR creation no checks are reported yet (exit 1);
      # that is pending, not failure.
      if printf '%s' "$checks_out" | grep -qi "no checks"; then
        sleep 20
      else
        break
      fi
      ;;
  esac
done
if [[ "$ci_ok" != "1" ]]; then
  printf '%s' "$diff_hash" > "$STATE_DIR/failed-hash"
  restore_live
  record ci_failed "$pr_url"
  log "CI失敗。マージせずPRを残し、本番の未反映変更を復元しました: $pr_url"
  exit 0
fi

# Skip the duplicate push-triggered run when main did not move under us:
# the merged tree is then identical to the tree CI just tested.
git fetch --quiet origin main || true
remote_main="$(git rev-parse origin/main)"
subject="fix(unified-pwa): 本番直接編集の自動正規反映 (#276)"
if [[ "$remote_main" == "$base_sha" ]]; then
  subject="$subject [skip ci]"
fi

# No --delete-branch: the branch is checked out in this working tree, so
# gh fails the local delete and exits non-zero even though the merge
# succeeded (measured 2026-12-31, PR #319). Delete branches below.
if ! gh pr merge "$pr_url" --squash --subject "$subject" >/dev/null 2>&1; then
  printf '%s' "$diff_hash" > "$STATE_DIR/failed-hash"
  restore_live
  record merge_failed "$pr_url"
  log "マージ失敗。PRを残し、本番の未反映変更を復元しました: $pr_url"
  exit 0
fi

git switch --quiet main
git pull --quiet --ff-only origin main || { record error "マージ後のpull失敗"; exit 0; }
git push --quiet origin --delete "$branch" >/dev/null 2>&1 || true
git branch -D "$branch" >/dev/null 2>&1 || true
rm -f "$STATE_DIR/seen-hash" "$STATE_DIR/failed-hash"
if ! bash "$SCRIPT_DIR/build-frontend.sh" --fast >/dev/null 2>&1; then
  bash "$SCRIPT_DIR/build-frontend.sh" >/dev/null 2>&1 || log "ビルド失敗。旧public/のまま再起動します"
fi
systemctl --user restart "$SERVICE_NAME" || true
record merged "$pr_url"
log "自動正規反映完了: $pr_url"
