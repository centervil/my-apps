#!/usr/bin/env python3
"""Mechanical health check for the unified PWA (Museホーム).

Run hourly by unified-pwa-health.timer on the OCI host. Checks service
liveness, data freshness, Muse queue backlog, and sidebar-agent failure
rates. Writes data/health.json (surfaced in /api/state warnings, so an
anomaly is visible in the app) and keeps one open GitHub issue per
anomaly key while it persists, closing it when it clears. No constant
notifications: silence means healthy.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
BASE = os.environ.get("HEALTH_BASE_URL", "http://127.0.0.1:8317").rstrip("/")
APP_DIR = Path(__file__).resolve().parent.parent
HEALTH_PATH = Path(os.environ.get("HEALTH_PATH", APP_DIR / "data" / "health.json"))
AUTO_STATE = Path(
    os.environ.get(
        "AUTO_FORMALIZE_STATE_DIR",
        Path.home() / ".local" / "state" / "unified-pwa-auto",
    )
)
REPO = os.environ.get("HEALTH_REPO", "centervil/my-apps")
ISSUE_PREFIX = "[unified-pwa health]"

# Freshness thresholds (minutes). waiting syncs every 6h with a night
# skip, so 13h is the first genuinely-stale point. status regenerates
# hourly on OCI. manga has no threshold: no new episode is not an anomaly.
WAITING_MAX_AGE_MIN = 13 * 60
STATUS_MAX_AGE_MIN = 2 * 60
QUEUE_MAX_AGE_MIN = 30
EDIT_FAILED_24H_MAX = 2
FALLBACK_1H_MAX = 4


def fetch(path: str):
    with urllib.request.urlopen(BASE + path, timeout=10) as res:
        return json.loads(res.read().decode("utf-8"))


def parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def evaluate(now, healthz, state, pending, events, auto_result):
    """Return {key: message} of anomalies. Pure function for tests."""
    anomalies = {}
    if not healthz or not healthz.get("ok"):
        anomalies["service-down"] = "サービスが応答していません"
        return anomalies
    sources = (state or {}).get("sources") or {}
    waiting_age = (sources.get("waiting") or {}).get("age_minutes")
    if waiting_age is not None and waiting_age > WAITING_MAX_AGE_MIN:
        anomalies["waiting-stale"] = (
            f"対応待ちデータが{waiting_age // 60}時間更新されていません"
        )
    status_age = (sources.get("status") or {}).get("age_minutes")
    if status_age is not None and status_age > STATUS_MAX_AGE_MIN:
        anomalies["status-stale"] = (
            f"運用データが{status_age}分更新されていません"
        )
    for item in (pending or {}).get("items") or []:
        created = parse_time(item.get("created_at") or item.get("at"))
        if created and now - created > timedelta(minutes=QUEUE_MAX_AGE_MIN):
            anomalies["queue-backlog"] = (
                "Museへの質問が30分以上返答待ちのままです"
            )
            break
    edit_failed = 0
    fallback = 0
    for event in events or []:
        at = parse_time(event.get("at"))
        if not at:
            continue
        if event.get("type") == "edit_failed" and now - at <= timedelta(hours=24):
            edit_failed += 1
        if event.get("type") == "fallback" and now - at <= timedelta(hours=1):
            fallback += 1
    if edit_failed > EDIT_FAILED_24H_MAX:
        anomalies["edit-failures"] = (
            f"アプリ内修正が24時間で{edit_failed}回失敗しています"
        )
    if fallback > FALLBACK_1H_MAX:
        anomalies["fallback-burst"] = (
            f"即時エージェントの失敗が1時間で{fallback}回起きています"
        )
    if auto_result and auto_result.get("status") in (
        "ci_failed",
        "merge_failed",
        "wait_exhausted",
        "blocked",
        "error",
    ):
        anomalies["formalize-blocked"] = (
            "本番変更の自動反映が止まっています: "
            + str(auto_result.get("detail") or auto_result.get("status"))
        )
    return anomalies


def gh(*args):
    return subprocess.run(
        ["gh", *args], capture_output=True, text=True, timeout=60, check=False
    )


def sync_issues(anomalies):
    """One open issue per anomaly key; close when cleared. Best effort."""
    listed = gh(
        "issue", "list", "--repo", REPO, "--state", "open",
        "--search", f'"{ISSUE_PREFIX}" in:title', "--limit", "50",
        "--json", "number,title",
    )
    if listed.returncode != 0:
        return
    try:
        open_issues = json.loads(listed.stdout or "[]")
    except ValueError:
        return
    by_key = {}
    for issue in open_issues:
        title = issue.get("title", "")
        if title.startswith(ISSUE_PREFIX):
            by_key[title[len(ISSUE_PREFIX):].strip().split(" ")[0]] = issue["number"]
    for key, message in anomalies.items():
        if key not in by_key:
            gh(
                "issue", "create", "--repo", REPO,
                "--title", f"{ISSUE_PREFIX} {key}: {message}",
                "--body",
                "健全性の自動確認で検知しました。解消すると自動で閉じます。\n\n"
                f"- 検知: {datetime.now(JST).isoformat(timespec='seconds')}\n"
                f"- 内容: {message}\n",
            )
    for key, number in by_key.items():
        if key not in anomalies:
            gh(
                "issue", "close", str(number), "--repo", REPO,
                "--comment", "健全性の自動確認で解消を確認したため閉じます。",
            )


def main():
    now = datetime.now(timezone.utc)
    def safe(path):
        try:
            return fetch(path)
        except Exception:
            return None

    healthz = safe("/healthz")
    state = safe("/api/state") if healthz else None
    pending = safe("/api/muse-queue/pending") if healthz else None
    events = []
    if healthz:
        head = safe("/api/agent-events?since=0&limit=1") or {}
        latest = int(head.get("latest_seq") or 0)
        payload = safe(
            f"/api/agent-events?since={max(0, latest - 500)}&limit=500"
        ) or {}
        events = payload.get("events") or []
    auto_result = None
    try:
        auto_result = json.loads((AUTO_STATE / "last-result.json").read_text())
    except (OSError, ValueError):
        pass
    # A stale formalize failure with a clean tree is history, not anomaly.
    if auto_result and state and not (state.get("live_edit") or {}).get("dirty"):
        if auto_result.get("status") in ("ci_failed", "merge_failed", "blocked", "wait_exhausted"):
            auto_result = None

    anomalies = evaluate(now, healthz, state, pending, events, auto_result)
    HEALTH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = HEALTH_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({
        "checked_at": datetime.now(JST).isoformat(timespec="seconds"),
        "ok": not anomalies,
        "anomalies": anomalies,
    }, ensure_ascii=False))
    tmp.replace(HEALTH_PATH)
    if os.environ.get("HEALTH_SYNC_ISSUES", "1") == "1":
        try:
            sync_issues(anomalies)
        except Exception as exc:  # never fail the timer on gh trouble
            print(f"[health] issue同期に失敗: {exc}", file=sys.stderr)
    print(f"[health] ok={not anomalies} anomalies={list(anomalies)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
