#!/usr/bin/env bash
set -uo pipefail

# Automatically formalize live (production) edits: detect a stable dirty
# working tree under apps/unified-pwa, branch it, open a PR, wait for CI
# and the qa/review commit status, merge when both are green, then sync
# this checkout back to main. On CI/QA failure the PR is left open, the
# live edits are restored into the working tree, and the same diff is
# not retried (a changed diff gets a new attempt). If the wait times
# out (qa/review is posted by a 5-minute timer plus review time, so it
# routinely lands minutes after CI), the PR is remembered as pending
# and the next timer run resumes waiting on that same PR instead of
# opening a new one; only after repeated timeouts is the diff given up
# as failed. Measured 2027-01-02 (PR #350): CI passed and the merge
# was attempted before qa/review was posted, branch protection
# rejected it, and the run stopped with the edits merely restored.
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
WAIT_SECONDS="${AUTO_FORMALIZE_WAIT_SECONDS:-1800}"
MAX_PENDING_ATTEMPTS="${AUTO_FORMALIZE_MAX_PENDING_ATTEMPTS:-8}"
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

current_branch="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$current_branch" != "main" ]]; then
  log "main ブランチではないためスキップ (現在: $current_branch)"
  record blocked "branch=$current_branch"
  exit 0
fi

git fetch --quiet origin main || { log "fetch 失敗"; record error "git fetch 失敗"; exit 0; }
base_sha="$(git rev-parse HEAD)"

restore_live() {
  # Back on main with the live edits restored as working-tree changes,
  # so production keeps running the edited code after a failure.
  # On a resumed run the edits are already in the tree; nothing to do.
  if [[ "${resume:-0}" == "1" ]]; then
    return 0
  fi
  git switch --quiet main 2>/dev/null || true
  if git cherry-pick -n "$commit_sha" >/dev/null 2>&1; then
    git restore --staged . >/dev/null 2>&1 || true
  fi
  bash "$SCRIPT_DIR/build-frontend.sh" --fast >/dev/null 2>&1 || true
  systemctl --user restart "$SERVICE_NAME" >/dev/null 2>&1 || true
}

sync_to_main() {
  # The merged tree equals the live edits, so drop the identical dirty
  # tree (stash, pull, drop the stash) instead of letting pull refuse.
  git switch --quiet main
  git stash --quiet --include-untracked >/dev/null 2>&1 || true
  if ! git pull --quiet --ff-only origin main; then
    git stash pop --quiet >/dev/null 2>&1 || true
    return 1
  fi
  git stash drop --quiet >/dev/null 2>&1 || true
  rm -f "$STATE_DIR/seen-hash" "$STATE_DIR/failed-hash" "$STATE_DIR/pending-pr"
  if ! bash "$SCRIPT_DIR/build-frontend.sh" --fast >/dev/null 2>&1; then
    bash "$SCRIPT_DIR/build-frontend.sh" >/dev/null 2>&1 || log "ビルド失敗。旧public/のまま再起動します"
  fi
  systemctl --user restart "$SERVICE_NAME" || true
}

# Resume a PR left pending by an earlier wait timeout, if the live diff
# is still the same one. A changed diff abandons the old PR (left open
# for a human) and starts fresh below.
resume=0
pending_attempts=0
if [[ -f "$STATE_DIR/pending-pr" ]]; then
  read -r p_hash p_url p_branch p_sha p_attempts < "$STATE_DIR/pending-pr" || true
  if [[ "$p_hash" == "$diff_hash" && -n "${p_url:-}" ]]; then
    p_state="$(gh pr view "$p_url" --json state --jq .state 2>/dev/null || echo UNKNOWN)"
    case "$p_state" in
      OPEN)
        resume=1
        pr_url="$p_url"; branch="$p_branch"; commit_sha="$p_sha"
        pending_attempts="${p_attempts:-0}"
        base_sha="$(git rev-parse "$commit_sha^" 2>/dev/null || echo "$base_sha")"
        log "前回待ち切れなかったPRを再開: $pr_url"
        ;;
      MERGED)
        if sync_to_main; then
          record merged "$p_url"
          log "保留PRはマージ済み。mainへ同期しました: $p_url"
        else
          record error "マージ済み保留PRの同期失敗 ($p_url)"
        fi
        exit 0
        ;;
      CLOSED)
        # Closed without merging: a human decision. Do not retry the
        # same diff, matching the CI-failure rule.
        rm -f "$STATE_DIR/pending-pr"
        printf '%s' "$diff_hash" > "$STATE_DIR/failed-hash"
        record pr_closed "$p_url"
        log "保留PRがマージされず閉じられたため、同じ差分は再試行しません: $p_url"
        exit 0
        ;;
      *)
        log "保留PRの状態を確認できないため次回に回します: $p_url"
        exit 0
        ;;
    esac
  else
    rm -f "$STATE_DIR/pending-pr"
    log "差分が変わったため保留PRを手放します（PRは開いたまま）: ${p_url:-}"
  fi
fi

if [[ "$resume" != "1" ]]; then
  today="$(date +%Y-%m-%d)"
  count_file="$STATE_DIR/count-$today"
  count="$(cat "$count_file" 2>/dev/null || echo 0)"
  if [[ "$count" -ge "$DAILY_CAP" ]]; then
    log "本日の自動正規反映上限 ($DAILY_CAP) に達したためスキップ"
    record capped "本日の上限 $DAILY_CAP 件"
    exit 0
  fi

  branch="auto/live-$(date +%Y%m%d-%H%M%S)"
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
    --body "本番直接編集（サイドバーエージェントの自己編集・即時修正）を自動で正規反映するPRです。CIとqa/reviewが通れば自動マージされ、OCIチェックアウトはmainへ同期されます。失敗時はマージされず、このPRが残ります。" 2>/dev/null)"
  if [[ -z "$pr_url" ]]; then
    restore_live
    record error "PR作成失敗 ($branch)"
    exit 0
  fi
  log "PR作成: $pr_url"
fi

# Wait for CI and qa/review (bounded). Poll manually: gh 2.45's
# `pr checks --watch` exits 8 immediately while checks are pending
# (measured 2026-12-31), which would misread every run as a CI
# failure. Exit codes here: 0 = all pass, 8 = still pending,
# anything else = failure. qa/review is a commit status posted by
# the QA gate timer, minutes after CI; branch protection requires
# it, so merging on CI alone is rejected (PR #350). Both must be
# green. A timeout is not a failure: the PR is remembered as
# pending and the next timer run resumes it (bounded attempts, so
# a stuck gate eventually surfaces as failed instead of looping).
wait_deadline=$(( $(date +%s) + WAIT_SECONDS ))
ci_state=pending
qa_state=missing
sleep 15
while :; do
  checks_out="$(gh pr checks "$pr_url" 2>&1)"
  checks_rc=$?
  case $checks_rc in
    0) ci_state=pass ;;
    8) ci_state=pending ;;
    *)
      # Right after PR creation no checks are reported yet (exit 1);
      # that is pending, not failure.
      if printf '%s' "$checks_out" | grep -qi "no checks"; then
        ci_state=pending
      else
        ci_state=fail
      fi
      ;;
  esac
  qa_state="$(gh api "repos/{owner}/{repo}/commits/$commit_sha/status" \
    --jq '[.statuses[] | select(.context == "qa/review")][0].state // "missing"' \
    2>/dev/null || echo missing)"
  if [[ "$ci_state" == "fail" || "$qa_state" == "failure" || "$qa_state" == "error" ]]; then
    break
  fi
  if [[ "$ci_state" == "pass" && "$qa_state" == "success" ]]; then
    break
  fi
  if [[ "$(date +%s)" -ge "$wait_deadline" ]]; then
    break
  fi
  sleep 20
done

if [[ "$ci_state" == "fail" || "$qa_state" == "failure" || "$qa_state" == "error" ]]; then
  printf '%s' "$diff_hash" > "$STATE_DIR/failed-hash"
  rm -f "$STATE_DIR/pending-pr"
  restore_live
  record ci_failed "$pr_url (ci=$ci_state qa=$qa_state)"
  log "CI/QA失敗 (ci=$ci_state qa=$qa_state)。マージせずPRを残し、本番の未反映変更を復元しました: $pr_url"
  exit 0
fi
if [[ "$ci_state" != "pass" || "$qa_state" != "success" ]]; then
  pending_attempts=$((pending_attempts + 1))
  if [[ "$pending_attempts" -ge "$MAX_PENDING_ATTEMPTS" ]]; then
    printf '%s' "$diff_hash" > "$STATE_DIR/failed-hash"
    rm -f "$STATE_DIR/pending-pr"
    restore_live
    record wait_exhausted "$pr_url (ci=$ci_state qa=$qa_state)"
    log "CI/QA待ちが上限回数に達しました (ci=$ci_state qa=$qa_state)。PRを残し、同じ差分は再試行しません: $pr_url"
    exit 0
  fi
  printf '%s %s %s %s %s\n' "$diff_hash" "$pr_url" "$branch" "$commit_sha" "$pending_attempts" \
    > "$STATE_DIR/pending-pr"
  restore_live
  record wait_timeout "$pr_url (ci=$ci_state qa=$qa_state attempt=$pending_attempts)"
  log "CI/QA待ち時間切れ (ci=$ci_state qa=$qa_state)。次回タイマーで同じPRを再開します: $pr_url"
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
  # Both gates were green, so this is a race (protection state not
  # yet visible, main moved, ...), not a verdict on the diff. Keep
  # the PR pending for the next timer run instead of giving up;
  # the attempt bound above still caps total retries.
  pending_attempts=$((pending_attempts + 1))
  if [[ "$pending_attempts" -ge "$MAX_PENDING_ATTEMPTS" ]]; then
    printf '%s' "$diff_hash" > "$STATE_DIR/failed-hash"
    rm -f "$STATE_DIR/pending-pr"
    restore_live
    record merge_failed "$pr_url"
    log "マージ失敗が上限回数に達しました。PRを残し、同じ差分は再試行しません: $pr_url"
    exit 0
  fi
  printf '%s %s %s %s %s\n' "$diff_hash" "$pr_url" "$branch" "$commit_sha" "$pending_attempts" \
    > "$STATE_DIR/pending-pr"
  restore_live
  record merge_retry "$pr_url (attempt=$pending_attempts)"
  log "マージに失敗。次回タイマーで同じPRを再試行します: $pr_url"
  exit 0
fi

git push --quiet origin --delete "$branch" >/dev/null 2>&1 || true
git branch -D "$branch" >/dev/null 2>&1 || true
if ! sync_to_main; then
  record error "マージ後のpull失敗"
  exit 0
fi
git branch -D "$branch" >/dev/null 2>&1 || true
record merged "$pr_url"
log "自動正規反映完了: $pr_url"
