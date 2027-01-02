#!/usr/bin/env python3
"""Unified PWA backend (Python standard library only).

Serves the static PWA in public/ and exposes a small JSON API that aggregates
existing data sources without becoming a source of truth itself:

- GET  /healthz
- GET  /api/state
- POST /api/check
- POST /api/manga/cards    (add an unread episode card, server-side)
- POST /api/manga/read-marks (record read episodes from app read-mark scan)
- POST /api/manga/read-position (user-declared latest read episode; authoritative)
- POST /api/manga/favorites (register favorite series list from scan)
- POST /api/manga/favorites/add|remove (manage favorites on the home; any site)
- POST /api/chat
- POST /api/activity       (operation log ingest, batched)
- GET  /api/activity       (recent operation log)
- POST /api/screen-state   (latest screen snapshot from the client)
- GET  /api/screen-state
- GET  /api/context        (screen state + recent activity, for Muse dispatch)
- GET  /api/agent-events   (sidebar agent action log, cursor-based diff)
- GET  /api/muse-queue/item?id=<id>  (queue status/reply for companion)
- POST /api/muse-queue/ack  (mark an answered queue item as read)
- POST /api/classifier-audit/records (classifier improvement-loop records, #346)
- POST /api/watch-assistant/version (device version reach proof, #298)
- GET  /api/watch-assistant/version (latest reported version per device)

Data paths and the OpenCode Web API endpoint are configured via environment
variables. Missing or corrupt data files never crash the server; they are
reported as warnings in /api/state instead.
"""

from __future__ import annotations

import contextlib
import json
import math
import mimetypes
import os
import re
import socket
import time
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

try:
    import fcntl
except ImportError:  # non-POSIX fallback: thread lock only
    fcntl = None  # type: ignore[assignment]

APP_DIR = Path(__file__).resolve().parent
DEFAULT_PUBLIC_DIR = APP_DIR / "public"
DEFAULT_MANGA_PATH = APP_DIR / "data" / "manga.json"
DEFAULT_CHECKS_PATH = APP_DIR / "data" / "checks.json"
DEFAULT_OPENCODE_BASE_URL = "http://127.0.0.1:3002"
DEFAULT_OPENCODE_TIMEOUT = 120.0
DEFAULT_PORT = 8317
DEFAULT_HOST = "127.0.0.1"

MAX_BODY_BYTES = 256 * 1024
OVERNIGHT_DONE_LIMIT = 5

# The request contract is shared with the watch assistant (#274). The `source`
# field decides which route/context is applied to the incoming text.
#
# Sidebar agent design (2026-12-31, user feedback): the sidebar agent lives
# inside this app and must act as its resident agent. App-closed matters —
# questions answerable from the displayed data, how the app works, and small
# UI changes — are handled by the agent itself; only matters needing the
# user's personal context/preferences/history, approval, or data outside the
# app go to Muse via the dispatch marker + muse queue. The earlier design
# (2026-12-30, no context, dispatch anything app-related) dispatched almost
# everything, which the user rejected. Speed is kept by injecting only a
# compact app-knowledge card plus a capped summary of the displayed data,
# and by running small UI edits as an async server-side job ([[EDIT]])
# instead of blocking the chat reply.
DISPATCH_MARKER = "[[MUSE]]"
EDIT_MARKER = "[[EDIT]]"
# Sidebar declaration of the latest read episode (2026-12-31 user rule):
# the home-side latest read is the truth; scans only complement it.
READ_MARKER = "[[READ]]"
FAV_MARKER = "[[FAV]]"

# Shown to the user when a question is dispatched to Muse. Fixed
# server-side wording: letting the fast model write this line produced
# handoff-memo phrasing ("〜とのことです") shown to the user
# (2026-12-31 feedback). The model's own text after the marker is kept
# as a handoff note on the queue item, never displayed.
DISPATCH_INTERIM = "Museに確認しています。返答はここに出ます。"

# Voice entry interim/fallback lines. Per-entry wording stays separate from
# the PWA wording: watch is a throw-in surface (shortest ack), earbuds are
# spoken aloud (states what happens next).
DISPATCH_INTERIM_BY_SOURCE = {
    "unified-pwa": DISPATCH_INTERIM,
    "watch": "Museに聞いてます。",
    "earbuds": "Museに聞いてます。返ってきたら読み上げます。",
}
FALLBACK_INTERIM_BY_SOURCE = {
    "unified-pwa": "ここでは答えられないため、Museに確認しています。返答はここに出ます。",
    "watch": "Museに聞いてます。",
    "earbuds": "Museに聞いてます。返ってきたら読み上げます。",
}

# Voice ack budget rationale: the user needs an audible/haptic ack within
# about 3 seconds after speech ends. Watch is dispatch-first (2.0s), earbuds
# get a bit more room for a real immediate answer (3.0s). PWA keeps the
# existing config.chat_timeout (default 30s) because it shows progress.
WATCH_CHAT_TIMEOUT = 2.0
EARBUDS_CHAT_TIMEOUT = 3.0
CANONICAL_SOURCES = ("unified-pwa", "watch", "earbuds")
# Legacy source name from the watch assistant prototype (#274). Normalized
# to "watch" internally; kept accepted for staged client migration.
SOURCE_ALIASES = {"watch-assistant": "watch"}

# Compact resident knowledge: what the app is, where things live, how a
# small UI edit is applied. Kept short on purpose — every chat message pays
# for it, and the 15KB context injection tried on 2026-12-30 was too slow.
APP_KNOWLEDGE = (
    "【このアプリ】Museホーム（統合PWA）。画面は4つ：今日（夜中進捗→今日の判断）、"
    "本棚（未読マンガ話カード、読んだら消える）、要対応（対応待ちチェックリスト）、"
    "状態（運用状況の一覧）。右（スマホは下）がこのサイドバー会話。"
    "データはサーバー側にあり全端末で同期される。チェック・既読・会話・操作ログもサーバー保存。"
    "表示データの鮮度は各画面に出る。対応待ち台帳の同期は6時間周期、運用データは毎時再生成。"
    "見た目の小さな変更（文言・色・大きさ・並び・表示/非表示）と、"
    "フロント（frontend/src/）の範囲で直せる不具合修正は、あなた自身が"
    "本番フロントを編集してビルド・即反映できる。"
    "未反映変更は /api/state の live_edit に出て、固まったら担当がPRで正規反映する。"
    "機能追加・データ源やAPIの変更・大きな作り替えはあなたの範囲外でMuse行き。"
    "マンガの既読位置の正はこのホーム側（ホームで読んだ最新・本人の申告）で、"
    "朝夕の既読走査は特定・補完の補助。食い違ったらホーム側が勝つ。\n"
)

# Fallback client version, used when public/version.json is absent (the
# legacy vanilla frontend in legacy/, or before the first frontend build).
# The React frontend build (deploy/build-frontend.sh) stamps its version
# into public/version.json and the client bundle; the client compares it
# with /api/state's app_version and reloads itself when they differ, so an
# installed PWA resumed without navigation still picks up new code.
APP_VERSION = "2026-12-30.3"

SOURCE_PREFIXES = {
    "unified-pwa": (
        "あなたはこのアプリ（Museホーム）の中に住む常駐エージェントです。"
        "アプリに閉じた話は最大限あなた自身で処理してください。\n"
        "答え方は短く。2つ以上並べるときは箇条書き（- ）にする。"
        "長い文章は書かない。英語を直訳したような言い回し（例：次の一手）は使わず、"
        "普通の日本語で書く。\n"
        + APP_KNOWLEDGE
        + "【自分で処理する】（1）【表示データ】【ユーザーが今見ている画面】"
        "【直近の操作】から判断できる質問は、その場で答える。"
        "（2）アプリの使い方・仕様・表示の意味の質問は【このアプリ】の知識で答える。"
        "（3）見た目の小さな変更指示（文言・色・大きさ・並び・表示/非表示）は、"
        "1行目に " + EDIT_MARKER + " とだけ書き、2行目以降に編集担当への"
        "自己完結した具体的な変更指示を書く（対象画面と変更内容を明記）。"
        "（4）アプリの不具合報告（「開かない」「変だ」「前と違う」等）は、"
        "まずあなたが受け止めて、【直近の会話】【直近の操作】"
        "【ユーザーが今見ている画面】から何が起きているかを切り分ける。"
        "フロント（frontend/src/）の範囲で直せるものは（3）と同じく "
        + EDIT_MARKER + " で編集ジョブにして自分で直す（リンクの開き方、"
        "ボタンの挙動、表示の崩れ等も含む）。"
        "直せない・原因が分からない場合でも、まず受け止めと切り分け結果を"
        "自分の言葉で本人に返し、本当にMuseが要る場合だけ回す。"
        "不具合報告をそのままMuseへ回さないこと。"
        "（5）一般知識や簡単な相談。"
        "（6）本人がマンガの既読位置を申告したら（例：「○○は第30話まで読んだ」）、"
        "1行目に " + READ_MARKER + " とだけ書き、2行目にJSON "
        "{\"series\": \"作品名\", \"episode\": \"第30話\"}"
        " だけを書く。作品名は【表示データ】の既読位置一覧の表記に合わせ、"
        "話数は本人の申告どおりにする。記録はサーバーが行い、確認文もサーバーが出す。"
        "既読位置が未特定の作品を聞かれたら一覧から答え、申告を促してよい。"
        "（7）お気に入りの追加・削除を頼まれたら、1行目に " + FAV_MARKER
        + " とだけ書き、2行目にJSON "
        "{\"action\": \"add\", \"series\": \"作品名\", \"site\": \"サイト名\"}"
        "（削除は action=remove、site不要）だけを書く。マガポケ以外のサイトも同じ形。\n"
        "【Museへ回す】次の場合だけ、1行目に " + DISPATCH_MARKER
        + " とだけ書き、2行目以降にMuseへの引き継ぎメモを短く書く"
        "（本人には表示されない。表示文はサーバーが固定文を出す）。"
        "（a）本人の文脈・好み・過去の経緯が要る判断、（b）承諾・お金・第三者・"
        "不可逆なことが要る、（c）アプリの外の実データ確認が要る"
        "（【表示データ】に無いもの）、（d）機能追加・データ源やAPIの変更・"
        "大きな作り替え（フロント範囲の不具合修正はここに含めない）、"
        "（e）表示データを見ても自信がない。"
        "アプリに閉じた話を安易にMuseへ回さないこと。\n"
        "現在時刻は【現在時刻】だけを正とし、操作ログや画面状態の時刻を"
        "現在と混同しないこと。直前の会話への言及（例：「長くね？」）は"
        "【直近の会話】で判断すること。\n---\n"
    ),
    "watch": (
        "【ウォッチアシスタント】時計から送られた短いメッセージです。"
        "時計では長いやり取りを前提にしません。"
        "タイマー・アラーム・ストップウォッチ（起動/停止/リセット/経過）・"
        "時刻・日付/曜日・電池残量・懐中電灯などの端末制御アクションを実行できる場合は、"
        "1行目に {\"action\":\"set_timer\",\"seconds\":180} のような1行JSONオブジェクトのみを書いてください。"
        "アクション型一覧: "
        "set_timer (seconds), set_alarm (hour, minute), "
        "stopwatch (command: start|stop|resume|reset|status), "
        "query_time, query_date, query_battery, open_flashlight。"
        "当てはまらない質問や文脈・判断が要るものは、1行目に " + DISPATCH_MARKER + " とだけ書いて"
        "2行目以降にMuseへの短い引き継ぎメモを書く（自分で判断・推測しない）。"
        "返答は短く、現在時刻は【現在時刻】を正とする。\n---\n"
    ),
    "earbuds": (
        "【イヤホン音声アシスタント】耳で聞く前提の音声メッセージです。"
        "タイマー・アラーム・ストップウォッチ（起動/停止/リセット/経過）・"
        "時刻・日付/曜日・電池残量などの端末制御アクションを実行できる場合は、"
        "1行目に {\"action\":\"set_timer\",\"seconds\":180} のような1行JSONオブジェクトのみを書いてください。"
        "アクション型一覧: "
        "set_timer (seconds), set_alarm (hour, minute), "
        "stopwatch (command: start|stop|resume|reset|status), "
        "query_time, query_date, query_battery, open_flashlight。"
        "即答できる通常の会話は読み上げやすく簡潔な文で返し、"
        "文脈・判断・実データ・操作が必要なものは 1行目に "
        + DISPATCH_MARKER + " とだけ書いて2行目以降にMuseへの短い引き継ぎメモを書く。"
        "現在時刻は【現在時刻】を正とする。\n---\n"
    ),
}
# Backward-compatible alias key for existing callers/tests; canonical
# resolution maps watch-assistant -> watch before lookup.
SOURCE_PREFIXES["watch-assistant"] = SOURCE_PREFIXES["watch"]

# Used in Decision 1 enforce mode when earbuds utterance is classified as "other":
# omits all action JSON instructions so the fast model only answers directly or
# dispatches via [[MUSE]].
EARBUDS_CHAT_ONLY_PREFIX = (
    "【イヤホン音声アシスタント】耳で聞く前提の音声メッセージです。"
    "即答できる通常の会話は読み上げやすく簡潔な文で返し、"
    "文脈・判断・実データ・操作が必要なものは 1行目に "
    + DISPATCH_MARKER + " とだけ書いて2行目以降にMuseへの短い引き継ぎメモを書く。"
    "現在時刻は【現在時刻】を正とする。\n---\n"
)

DEFAULT_DECISION_MODE = "off"
VALID_DECISION_MODES = ("off", "shadow", "enforce")
DEFAULT_DECISION_THRESHOLD = 0.80
DEFAULT_DECISION_TIMEOUT = 1.5
DECISION_VOICE_CHOICES = frozenset({
    "set_timer",
    "set_alarm",
    "stopwatch_start",
    "stopwatch_stop",
    "stopwatch_resume",
    "stopwatch_reset",
    "stopwatch_status",
    "query_time",
    "query_date",
    "query_battery",
    "open_flashlight",
    "other",
})


VALID_ACTION_TYPES = {
    "set_timer",
    "set_alarm",
    "stopwatch",
    "query_time",
    "query_date",
    "query_battery",
    "open_flashlight",
}


def _extract_action(raw_reply: str) -> tuple[dict[str, Any] | None, str, bool]:
    """Parse structured action from model reply.

    Returns:
        (action_obj, clean_reply, is_malformed_action)
    """
    text = raw_reply.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None, text, False

    candidate = text[start : end + 1]
    try:
        parsed = json.loads(candidate)
    except Exception:
        # Detected curly braces intended for JSON action but failed to parse
        return None, text, True

    if not isinstance(parsed, dict):
        return None, text, True

    action_dict: dict[str, Any] | None = None
    if "action" in parsed:
        val = parsed["action"]
        if isinstance(val, dict):
            action_dict = dict(val)
        elif isinstance(val, str):
            action_dict = {**parsed, "type": val}
    elif "type" in parsed and isinstance(parsed["type"], str):
        action_dict = dict(parsed)

    if not action_dict or not isinstance(action_dict.get("type"), str):
        return None, text, True

    act_type = action_dict["type"].strip().lower()
    if act_type not in VALID_ACTION_TYPES:
        return None, text, True

    action_dict["type"] = act_type

    # Validate action-specific parameters
    if act_type == "set_timer":
        sec = action_dict.get("seconds")
        if not isinstance(sec, (int, float)) or int(sec) <= 0:
            return None, text, True
        action_dict["seconds"] = int(sec)
    elif act_type == "set_alarm":
        h = action_dict.get("hour")
        m = action_dict.get("minute", 0)
        if (
            not isinstance(h, (int, float))
            or not (0 <= int(h) <= 23)
            or not isinstance(m, (int, float))
            or not (0 <= int(m) <= 59)
        ):
            return None, text, True
        action_dict["hour"] = int(h)
        action_dict["minute"] = int(m)
    elif act_type == "stopwatch":
        cmd = action_dict.get("command") or action_dict.get("action")
        if not isinstance(cmd, str) or cmd.strip().lower() not in (
            "start", "stop", "resume", "reset", "status"
        ):
            return None, text, True
        action_dict["command"] = cmd.strip().lower()

    clean_reply = (
        parsed.get("reply")
        if isinstance(parsed.get("reply"), str)
        else (text[:start].strip() + " " + text[end + 1 :].strip()).strip()
    )
    if not clean_reply:
        clean_reply = text
    return action_dict, clean_reply, False


def _canonical_source(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    source = raw.strip()
    if not source:
        return None
    source = SOURCE_ALIASES.get(source, source)
    return source if source in CANONICAL_SOURCES else None


def _source_chat_budget(source: str) -> float | None:
    if source == "watch":
        return WATCH_CHAT_TIMEOUT
    if source == "earbuds":
        return EARBUDS_CHAT_TIMEOUT
    return None


def _log_chat_event(
    source: str,
    result: str,
    elapsed_ms: int,
    *,
    queue_id: str | None = None,
    failure: str | None = None,
    text_len: int | None = None,
) -> None:
    parts = [
        f"chat source={source} result={result} elapsed_ms={elapsed_ms}",
    ]
    if queue_id:
        parts.append(f"queue_id={queue_id}")
    if failure:
        parts.append(f"failure={failure}")
    if text_len is not None:
        parts.append(f"text_len={text_len}")
    print(" ".join(parts), flush=True)


# --- Deterministic time / duration parsing (standard library only) ---------
# Matches apps/tools/watch-assistant/core/.../JapaneseTimeParser.kt
_FULL_WIDTH_DIGITS = {
    "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
    "５": "5", "６": "6", "７": "7", "８": "8", "９": "9",
}
_KANJI_DIGIT_MAP = {
    "〇": 0, "零": 0,
    "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_MAX_TIMER_SECONDS = 24 * 60 * 60
_MAX_KANJI_NUMBER = 999
_NUMBER_PATTERN_STR = r"(?:[0-9]+|[〇零一二三四五六七八九十百]+)"
_DURATION_REGEX = re.compile(
    rf"({_NUMBER_PATTERN_STR})\s*(時間|分|秒)(半)?"
)
_ALARM_REGEX = re.compile(
    rf"(午前|午後|朝|昼|夕方|夜)?\s*({_NUMBER_PATTERN_STR})\s*時(?!間)(?:\s*(半|({_NUMBER_PATTERN_STR})\s*分))?"
)


def normalize_japanese_time_text(input_str: str) -> str:
    chars = []
    for ch in input_str:
        if ch in _FULL_WIDTH_DIGITS:
            chars.append(_FULL_WIDTH_DIGITS[ch])
        elif ch == "　":
            chars.append(" ")
        else:
            chars.append(ch)
    return "".join(chars)


def _parse_japanese_number_token(token: str) -> int | None:
    if not token:
        return None
    if token.isdigit():
        try:
            val = int(token)
            return val if 0 <= val <= _MAX_TIMER_SECONDS else None
        except ValueError:
            return None

    total = 0
    section = 0
    current: int | None = None
    for ch in token:
        if ch in _KANJI_DIGIT_MAP:
            if current is not None:
                return None
            current = _KANJI_DIGIT_MAP[ch]
        elif ch == "十":
            val = current if current is not None else 1
            if val <= 0:
                return None
            section += val * 10
            current = None
        elif ch == "百":
            val = current if current is not None else 1
            if val <= 0:
                return None
            total += val * 100
            current = None
        else:
            return None
    res = total + section + (current if current is not None else 0)
    return res if 0 <= res <= _MAX_KANJI_NUMBER else None


def parse_duration_seconds(raw: str) -> int | None:
    normalized = normalize_japanese_time_text(raw)
    total = 0
    matched = False
    for m in _DURATION_REGEX.finditer(normalized):
        num = _parse_japanese_number_token(m.group(1))
        if num is None or num <= 0:
            return None
        unit = m.group(2)
        if unit == "時間":
            unit_sec = 3600
        elif unit == "分":
            unit_sec = 60
        elif unit == "秒":
            unit_sec = 1
        else:
            return None
        half_sec = (unit_sec // 2) if m.group(3) == "半" and unit in ("時間", "分") else 0
        added = num * unit_sec + half_sec
        if added > _MAX_TIMER_SECONDS:
            return None
        total += added
        if total > _MAX_TIMER_SECONDS:
            return None
        matched = True
    return total if matched and total > 0 else None


def parse_alarm_time(raw: str) -> tuple[int, int] | None:
    normalized = normalize_japanese_time_text(raw)
    for m in _ALARM_REGEX.finditer(normalized):
        period = m.group(1)
        raw_hour = _parse_japanese_number_token(m.group(2))
        if raw_hour is None:
            continue
        min_or_half = m.group(3)
        min_number_text = m.group(4)
        if not min_or_half:
            minute = 0
        elif min_or_half == "半":
            minute = 30
        else:
            parsed_min = _parse_japanese_number_token(min_number_text or "")
            if parsed_min is None:
                continue
            minute = parsed_min

        if period in ("午後", "夕方", "夜"):
            hour = raw_hour + 12 if 1 <= raw_hour <= 11 else raw_hour
        elif period == "午前":
            hour = 0 if raw_hour == 12 else raw_hour
        else:
            hour = raw_hour

        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    return None


def format_duration_text(total_seconds: int) -> str:
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    parts = []
    if hours > 0:
        parts.append(f"{hours}時間")
    if minutes > 0:
        parts.append(f"{minutes}分")
    if seconds > 0:
        parts.append(f"{seconds}秒")
    return "".join(parts) if parts else "0秒"


_WEEKDAY_NAMES_JA = ["月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"]


def _jst_now() -> datetime:
    return datetime.now(JST)


def build_deterministic_reply(choice: str, action: dict[str, Any]) -> str:
    if choice == "set_timer":
        return f"{format_duration_text(action['seconds'])}タイマーを開始"
    if choice == "set_alarm":
        h = action["hour"]
        m = action["minute"]
        return f"{h}時にアラームを設定" if m == 0 else f"{h}時{m}分にアラームを設定"
    if choice == "stopwatch_start":
        return "ストップウォッチを開始"
    if choice == "stopwatch_stop":
        return "ストップウォッチを停止"
    if choice == "stopwatch_resume":
        return "ストップウォッチを再開"
    if choice == "stopwatch_reset":
        return "ストップウォッチをリセット"
    if choice == "stopwatch_status":
        return "ストップウォッチを確認します"
    if choice == "query_time":
        now = _jst_now()
        return f"今は{now.hour}時{now.minute}分です"
    if choice == "query_date":
        now = _jst_now()
        wname = _WEEKDAY_NAMES_JA[now.weekday()]
        return f"今日は{now.month}月{now.day}日、{wname}です"
    if choice == "query_battery":
        return "電池残量を確認します"
    if choice == "open_flashlight":
        return "懐中電灯をつけます"
    return ""


# --- Decision 1 client & shadow task tracking ----------------------------

_shadow_threads: list[threading.Thread] = []
_shadow_threads_lock = threading.Lock()


def _call_decision_service(
    config: Config,
    text: str,
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Call Decision 1 gateway (apps/infra/decision-service).

    Returns:
        dict with keys: choice, confidence, probabilities, elapsed_ms
    """
    if not config.decision_service_url:
        raise ValueError("decision service URL not configured")
    endpoint = f"{config.decision_service_url}/v1/decide"
    req_body = json.dumps({"profile": "voice_action", "text": text}, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if config.decision_service_token:
        headers["Authorization"] = f"Bearer {config.decision_service_token}"

    call_timeout = timeout if timeout is not None else config.decision_timeout
    req = Request(endpoint, data=req_body, method="POST", headers=headers)
    with urlopen(req, timeout=call_timeout) as resp:  # noqa: S310
        raw = resp.read()

    data = json.loads(raw.decode("utf-8")) if raw else {}
    if not isinstance(data, dict):
        raise ValueError("invalid decision service response")
    choice = data.get("choice")
    confidence = data.get("confidence")
    if (
        not isinstance(choice, str)
        or choice not in DECISION_VOICE_CHOICES
        or not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not math.isfinite(confidence)
        or not (0.0 <= float(confidence) <= 1.0)
    ):
        raise ValueError("invalid choice or confidence in decision response")
    return {
        "choice": choice,
        "confidence": float(confidence),
        "probabilities": data.get("probabilities") if isinstance(data.get("probabilities"), dict) else {},
        "elapsed_ms": int(data.get("elapsed_ms") or 0),
    }


def _classify_decision_failure(exc: BaseException) -> str:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "decision_timeout"
    if isinstance(exc, URLError) and isinstance(exc.reason, (TimeoutError, socket.timeout)):
        return "decision_timeout"
    return "decision_error"


def _is_action_matching_choice(
    legacy_action: dict[str, Any] | None, choice: str
) -> bool:
    if legacy_action is None:
        return choice == "other"
    act_type = str(legacy_action.get("type") or "").strip().lower()
    if choice == "set_timer":
        return act_type == "set_timer"
    if choice == "set_alarm":
        return act_type == "set_alarm"
    if choice.startswith("stopwatch_"):
        if act_type != "stopwatch":
            return False
        cmd = str(legacy_action.get("command") or "").strip().lower()
        sub = choice.removeprefix("stopwatch_")
        return cmd == sub
    if choice in ("query_time", "query_date", "query_battery", "open_flashlight"):
        return act_type == choice
    if choice == "other":
        return act_type not in VALID_ACTION_TYPES
    return False


def _run_decision_shadow_job(
    config: Config,
    lock: threading.Lock,
    source: str,
    text: str,
    legacy_action: dict[str, Any] | None,
) -> None:
    try:
        t0 = time.monotonic()
        decision = _call_decision_service(config, text, timeout=config.decision_timeout)
        elapsed_ms = decision.get("elapsed_ms") or int((time.monotonic() - t0) * 1000)
        choice = decision["choice"]
        confidence = decision["confidence"]
        matched = _is_action_matching_choice(legacy_action, choice)
        detail = {
            "choice": choice,
            "confidence": confidence,
            "elapsed_ms": elapsed_ms,
            "matched": matched,
        }
        record_agent_event(
            config,
            lock,
            "decision_shadow",
            source=source,
            user_text="",
            reply="",
            detail=detail,
        )
        parts = [
            f"chat source={source} result=decision_shadow elapsed_ms={elapsed_ms}",
            f"choice={choice} confidence={confidence:.2f} matched={matched}",
        ]
        print(" ".join(parts), flush=True)
    except Exception as exc:  # noqa: BLE001 - shadow must never affect anything
        failure = _classify_decision_failure(exc)
        record_agent_event(
            config,
            lock,
            "decision_shadow",
            source=source,
            user_text="",
            reply="",
            detail={"failure": failure, "matched": False},
        )
        print(f"chat source={source} result=decision_shadow failure={failure}", flush=True)


def _spawn_shadow_task(
    config: Config,
    lock: threading.Lock,
    source: str,
    text: str,
    legacy_action: dict[str, Any] | None,
) -> None:
    t = threading.Thread(
        target=_run_decision_shadow_job,
        args=(config, lock, source, text, legacy_action),
        daemon=True,
    )
    with _shadow_threads_lock:
        _shadow_threads.append(t)
    t.start()


def wait_shadow_tasks(timeout: float = 2.0) -> None:
    with _shadow_threads_lock:
        threads = list(_shadow_threads)
        _shadow_threads.clear()
    for t in threads:
        t.join(timeout=timeout)


STATIC_CACHE_IMMUTABLE = "public, max-age=300"
# Vite emits content-hashed files under assets/; they never change in place.
STATIC_CACHE_ASSETS = "public, max-age=31536000, immutable"
STATIC_CACHE_REVALIDATE = "no-cache"


JST = ZoneInfo("Asia/Tokyo")

# Context handed to the fast sidebar agent must be fresh: stale screen /
# activity records (e.g. verification probes from hours earlier) were read
# as "now" and produced wrong answers about the current time (2026-12-30).
SCREEN_STATE_FRESH_MINUTES = 15
ACTIVITY_FRESH_MINUTES = 60


def iso_now() -> str:
    # The OCI host runs in UTC; the user lives in JST. Always stamp JST so
    # chat-log / queue timestamps read as the user's wall clock.
    return datetime.now(JST).isoformat(timespec="seconds")


def _parse_stamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=JST)
    return parsed


def jst_label(value: Any) -> str:
    """Render an ISO stamp in JST; never slice the raw string (UTC vs JST)."""
    parsed = _parse_stamp(value)
    if parsed is None:
        return str(value or "")
    return parsed.astimezone(JST).strftime("%Y-%m-%d %H:%M:%S JST")


def _is_fresh(value: Any, max_age_minutes: int) -> bool:
    parsed = _parse_stamp(value)
    if parsed is None:
        return False
    age = datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)
    return timedelta(minutes=-5) <= age <= timedelta(minutes=max_age_minutes)


@dataclass
class Config:
    waiting_path: Path
    status_path: Path
    manga_path: Path
    checks_path: Path
    public_dir: Path
    opencode_base_url: str
    opencode_timeout: float
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    chat_log_path: Path = APP_DIR / "data" / "chat-log.json"
    # Stateless fast replies: run in a scratch directory so the agent does
    # not explore a repository, and omit the model so OpenCode's fast
    # default is used unless explicitly configured.
    chat_directory: str = "/tmp"
    chat_model_provider: str = ""
    chat_model_id: str = ""
    chat_timeout: float = 30.0
    # Small UI edits run as an async job in the app directory; they take
    # longer than a chat reply but must not hang forever.
    edit_timeout: float = 240.0
    muse_queue_path: Path = APP_DIR / "data" / "muse-queue.json"
    repo_dir: Path = APP_DIR.parents[1]
    activity_log_path: Path = APP_DIR / "data" / "activity-log.jsonl"
    agent_events_path: Path = APP_DIR / "data" / "agent-events.jsonl"
    manga_cards_path: Path = APP_DIR / "data" / "manga-cards.json"
    manga_read_log_path: Path = APP_DIR / "data" / "manga-read-log.jsonl"
    manga_read_state_path: Path = APP_DIR / "data" / "manga-read-state.json"
    manga_new_check_path: Path = APP_DIR / "data" / "manga-new-check.json"
    manga_check_interval_seconds: float = 1800.0
    screen_state_path: Path = APP_DIR / "data" / "screen-state.json"
    health_path: Path = APP_DIR / "data" / "health.json"
    classifier_audit_path: Path = APP_DIR / "data" / "classifier-audit.jsonl"
    watch_assistant_versions_path: Path = (
        APP_DIR / "data" / "watch-assistant-versions.json"
    )
    decision_service_url: str = ""
    decision_service_token: str = field(default="", repr=False)
    decision_mode: str = DEFAULT_DECISION_MODE
    decision_threshold: float = DEFAULT_DECISION_THRESHOLD
    decision_timeout: float = DEFAULT_DECISION_TIMEOUT


def load_config(env: dict[str, str] | None = None, app_dir: Path | None = None) -> Config:
    values = os.environ if env is None else env
    base = APP_DIR if app_dir is None else app_dir
    evidence_dir = base / "data"

    def path_value(name: str, default: Path) -> Path:
        raw = values.get(name)
        if raw:
            return Path(raw).expanduser()
        return default

    def _float_value(raw: str | None, default: float) -> float:
        try:
            value = float(raw) if raw else default
        except ValueError:
            return default
        return value if math.isfinite(value) and value > 0 else default

    def _unit_float_value(raw: str | None, default: float) -> float:
        if raw is None or not raw.strip():
            return default
        try:
            value = float(raw.strip())
        except ValueError:
            return default
        return value if math.isfinite(value) and 0.0 <= value <= 1.0 else default

    timeout_raw = values.get("OPENCODE_TIMEOUT", "")
    try:
        timeout = float(timeout_raw) if timeout_raw else DEFAULT_OPENCODE_TIMEOUT
        if timeout <= 0:
            timeout = DEFAULT_OPENCODE_TIMEOUT
    except ValueError:
        timeout = DEFAULT_OPENCODE_TIMEOUT

    port_raw = values.get("PORT", "")
    try:
        port = int(port_raw) if port_raw else DEFAULT_PORT
        if port <= 0 or port > 65535:
            port = DEFAULT_PORT
    except ValueError:
        port = DEFAULT_PORT

    decision_service_url = (values.get("DECISION_SERVICE_URL") or "").strip().rstrip("/")
    decision_service_token = (values.get("DECISION_SERVICE_TOKEN") or "").strip()
    decision_mode_raw = (values.get("DECISION_MODE") or DEFAULT_DECISION_MODE).strip().lower()
    decision_mode = (
        decision_mode_raw
        if decision_service_url and decision_mode_raw in VALID_DECISION_MODES
        else DEFAULT_DECISION_MODE
    )

    base_url = values.get("OPENCODE_BASE_URL") or DEFAULT_OPENCODE_BASE_URL
    return Config(
        waiting_path=path_value("WAITING_JSON", evidence_dir / "waiting.json"),
        status_path=path_value("STATUS_JSON", evidence_dir / "status.json"),
        manga_path=path_value("MANGA_JSON", DEFAULT_MANGA_PATH),
        checks_path=path_value("CHECKS_PATH", DEFAULT_CHECKS_PATH),
        manga_cards_path=path_value(
            "MANGA_CARDS_PATH", evidence_dir / "manga-cards.json"
        ),
        public_dir=path_value("PUBLIC_DIR", base / "public"),
        opencode_base_url=base_url.rstrip("/"),
        opencode_timeout=timeout,
        host=values.get("HOST") or DEFAULT_HOST,
        port=port,
        chat_log_path=path_value("CHAT_LOG_PATH", evidence_dir / "chat-log.json"),
        chat_directory=values.get("CHAT_DIRECTORY") or "/tmp",
        chat_model_provider=values.get("CHAT_MODEL_PROVIDER") or "",
        chat_model_id=values.get("CHAT_MODEL_ID") or "",
        chat_timeout=_float_value(values.get("CHAT_TIMEOUT"), 30.0),
        edit_timeout=_float_value(values.get("EDIT_TIMEOUT"), 240.0),
        muse_queue_path=path_value("MUSE_QUEUE_PATH", evidence_dir / "muse-queue.json"),
        repo_dir=path_value("REPO_DIR", base.parents[1]),
        activity_log_path=path_value("ACTIVITY_LOG_PATH", evidence_dir / "activity-log.jsonl"),
        agent_events_path=path_value("AGENT_EVENTS_PATH", evidence_dir / "agent-events.jsonl"),
        screen_state_path=path_value("SCREEN_STATE_PATH", evidence_dir / "screen-state.json"),
        manga_read_log_path=path_value(
            "MANGA_READ_LOG_PATH", evidence_dir / "manga-read-log.jsonl"
        ),
        classifier_audit_path=path_value(
            "CLASSIFIER_AUDIT_PATH", evidence_dir / "classifier-audit.jsonl"
        ),
        watch_assistant_versions_path=path_value(
            "WATCH_ASSISTANT_VERSIONS_PATH",
            evidence_dir / "watch-assistant-versions.json",
        ),
        manga_new_check_path=path_value(
            "MANGA_NEW_CHECK_PATH", evidence_dir / "manga-new-check.json"),
        manga_check_interval_seconds=_float_value(
            values.get("MANGA_CHECK_INTERVAL_SECONDS"), 1800.0),
        manga_read_state_path=path_value(
            "MANGA_READ_STATE_PATH", evidence_dir / "manga-read-state.json"
        ),
        health_path=path_value("HEALTH_PATH", evidence_dir / "health.json"),
        decision_service_url=decision_service_url,
        decision_service_token=decision_service_token,
        decision_mode=decision_mode,
        decision_threshold=_unit_float_value(
            values.get("DECISION_THRESHOLD"), DEFAULT_DECISION_THRESHOLD
        ),
        decision_timeout=_float_value(
            values.get("DECISION_TIMEOUT"), DEFAULT_DECISION_TIMEOUT
        ),
    )



# --- Durable file writes ---------------------------------------------------
# Queue/chat/agent-event files are load-modify-save JSON. The in-process
# thread lock is not enough: a second server process sharing the same data
# directory (a leftover verification instance did exactly this on
# 2026-12-31, and queue items vanished) races the whole-file rewrite and
# silently drops items. Every mutation therefore also takes an inter-process
# flock on a per-file lock, and the temp file name is unique per writer so
# concurrent writers cannot replace each other's half-written temp file.

@contextlib.contextmanager
def _file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(f".{path.name}.lock")
    handle = lock_path.open("a+")
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)


def _read_json_file(path: Path, warnings: list[str], label: str) -> Any:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        warnings.append(f"{label}のデータがありません")
        return None
    except OSError as exc:
        warnings.append(f"{label}のデータを読み込めませんでした")
        return None
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        warnings.append(f"{label}のデータが壊れています")
        return None


def _next_action_text(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, dict):
        what = value.get("what")
        if isinstance(what, str) and what.strip():
            return what.strip()
    return None


def _str_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return None


def _safe_http_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if url.startswith("https://") or url.startswith("http://"):
        return url
    return ""


def _empty_checks() -> dict[str, dict[str, bool]]:
    return {"waiting": {}, "manga": {}}


def load_checks(path: Path) -> dict[str, dict[str, bool]]:
    checks = _empty_checks()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return checks
    if not isinstance(raw, dict):
        return checks
    for kind in ("waiting", "manga"):
        bucket = raw.get(kind)
        if not isinstance(bucket, dict):
            continue
        for key, value in bucket.items():
            if isinstance(key, str) and value is True:
                checks[kind][key] = True
    return checks


def save_checks(path: Path, checks: dict[str, dict[str, bool]]) -> None:
    text = json.dumps(checks, ensure_ascii=False, indent=2, sort_keys=True)
    _atomic_write_text(path, text + "\n")


def _derive_waiting(
    config: Config,
    checks: dict[str, dict[str, bool]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    raw = _read_json_file(config.waiting_path, warnings, "対応待ち")
    if raw is None:
        return []
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        warnings.append("要対応のデータが読み取れませんでした")
        return []
    result: list[dict[str, Any]] = []
    for entry in raw["items"]:
        if not isinstance(entry, dict):
            continue
        number = entry.get("number")
        if isinstance(number, bool) or not isinstance(number, (int, str)):
            continue
        title = entry.get("title")
        thread = entry.get("thread")
        # Only the public fields are returned; note/chat_id/source_seq etc. are
        # internal ledger details and must never leave the server.
        due = entry.get("due")
        result.append(
            {
                "number": number,
                "title": title if isinstance(title, str) else "",
                "thread": thread if isinstance(thread, str) else "",
                "due": due if isinstance(due, str) and due else None,
                "checked": bool(checks["waiting"].get(str(number))),
            }
        )
    return result


# "Overnight" completions must be recent. Without a window the top-5 done
# items were weeks old and read as last night's progress (2026-12-30).
OVERNIGHT_DONE_WINDOW_HOURS = 48

# An item whose own updated_at is older than this is not presented as
# current state without saying so: the UI labels it 長期未更新 with its
# date and age. Generation time being fresh does not make items fresh
# (2026-12-31 feedback: weeks-old items with wrong-looking dates).
STALE_ITEM_DAYS = 14


def _age_days(stamp: str | None) -> int | None:
    parsed = _parse_stamp(stamp)
    if parsed is None:
        return None
    age = datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)
    return max(0, age.days)


def _derive_status(
    config: Config,
    warnings: list[str],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]], str | None]:
    raw = _read_json_file(config.status_path, warnings, "運用状況")
    empty = {"done": [], "failed": [], "approval": []}
    if raw is None:
        return empty, [], None
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        warnings.append("運用データが読み取れませんでした")
        return empty, [], None
    generated_at = _str_or_none(raw.get("generated_at"))

    ops: list[dict[str, Any]] = []
    done_candidates: list[tuple[str, int, dict[str, Any]]] = []
    failed: list[dict[str, Any]] = []
    approval: list[dict[str, Any]] = []

    for index, item in enumerate(raw["items"]):
        if not isinstance(item, dict):
            continue
        status = item.get("status") if isinstance(item.get("status"), str) else ""
        updated_at = _str_or_none(item.get("updated_at"))
        age_days = _age_days(updated_at)
        summary = {
            "id": item.get("id") if isinstance(item.get("id"), str) else "",
            "title": item.get("title") if isinstance(item.get("title"), str) else "",
            "kind": item.get("kind") if isinstance(item.get("kind"), str) else "",
            "status": status,
            "status_label": _str_or_none(item.get("status_label")),
            "next_action": _next_action_text(item.get("next_action")),
            "due": _str_or_none(item.get("due")),
            "updated_at": updated_at,
            "age_days": age_days,
            "stale": age_days is not None and age_days > STALE_ITEM_DAYS,
        }
        # waiting-* items are the 要対応 screen's content (ledger entries
        # whose updated_at is just the ledger file's mtime). Listing them
        # in 状態 too duplicated that screen with fake freshness.
        if not summary["id"].startswith("waiting-"):
            ops.append(summary)

        if status == "done":
            completed_at = _str_or_none(item.get("completed_at")) or summary["updated_at"] or ""
            entry = dict(summary)
            entry["completed_at"] = completed_at or None
            done_candidates.append((completed_at, index, entry))
        elif status == "stuck":
            failed.append(summary)
        elif status == "decision_needed":
            approval.append(summary)

    done_candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
    cutoff = datetime.now(timezone.utc) - timedelta(
        hours=OVERNIGHT_DONE_WINDOW_HOURS
    )
    recent = []
    for completed_at, _index, entry in done_candidates:
        parsed = _parse_stamp(completed_at)
        if parsed is not None and parsed.astimezone(timezone.utc) >= cutoff:
            recent.append(entry)
    done = recent[:OVERNIGHT_DONE_LIMIT]
    # Newest first everywhere: status.json order put the oldest handwritten
    # items (2026-11-17) at the top of 状態, which read as current state.
    by_recency = lambda i: i.get("updated_at") or ""  # noqa: E731
    ops.sort(key=by_recency, reverse=True)
    failed.sort(key=by_recency, reverse=True)
    approval.sort(key=by_recency, reverse=True)
    return {"done": done, "failed": failed, "approval": approval}, ops, generated_at


def _manga_card(entry: Any, checks: dict[str, dict[str, bool]]) -> dict[str, Any] | None:
    """One unread-episode card (Duet3入口 shape): a specific episode of a
    series the user follows, linking straight to that episode's page.
    Site-home links are not cards."""
    if not isinstance(entry, dict):
        return None
    item_id = entry.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        return None
    item_id = item_id.strip()
    series = entry.get("series") if isinstance(entry.get("series"), str) else ""
    episode = entry.get("episode") if isinstance(entry.get("episode"), str) else ""
    title = entry.get("title") if isinstance(entry.get("title"), str) else ""
    if not title:
        title = (series + " " + episode).strip() or item_id
    return {
        "id": item_id,
        "title": title,
        "series": series,
        "episode": episode,
        "subtitle": entry.get("subtitle") if isinstance(entry.get("subtitle"), str) else "",
        "app": entry.get("app") if isinstance(entry.get("app"), str) else "",
        "url": _safe_http_url(entry.get("url")),
        "thumb": _safe_http_url(entry.get("thumb")),
        "note": entry.get("note") if isinstance(entry.get("note"), str) else "",
        "status_label": (
            entry.get("status_label")
            if isinstance(entry.get("status_label"), str)
            else ""
        ),
        "added_at": _str_or_none(entry.get("added_at")),
        "checked": bool(checks["manga"].get(item_id)),
        "read_at": None,
        "read_source": None,
    }


def _manga_items_from(raw: Any) -> list[Any]:
    if isinstance(raw, dict):
        items = raw.get("items")
    elif isinstance(raw, list):
        items = raw
    else:
        items = None
    return items if isinstance(items, list) else []


def _derive_manga(
    config: Config,
    checks: dict[str, dict[str, bool]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    # Seed cards ship in the repo (data/manga.json); cards added at runtime
    # (daily rental routine, agents) live server-side in manga-cards.json so
    # every device sees the same shelf. Server cards win on id collision.
    by_id: dict[str, dict[str, Any]] = {}
    seed = _read_json_file(config.manga_path, warnings, "本棚")
    for entry in _manga_items_from(seed):
        card = _manga_card(entry, checks)
        if card:
            by_id[card["id"]] = card
    if config.manga_cards_path.is_file():
        extra = _read_json_file(config.manga_cards_path, warnings, "本棚カード")
        for entry in _manga_items_from(extra):
            card = _manga_card(entry, checks)
            if card:
                by_id[card["id"]] = card
    cards = list(by_id.values())
    cards.sort(key=lambda c: (c.get("added_at") or "", c["id"]))
    return cards


def add_manga_card(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """Append/replace one episode card in the server-side cards file."""
    card = _manga_card(payload, _empty_checks())
    if card is None or not card["url"]:
        raise BadRequestError(400, "id and url are required")
    stored = {k: v for k, v in card.items() if k != "checked"}
    if not stored.get("added_at"):
        stored["added_at"] = iso_now()
    with lock:
        existing: list[Any] = []
        if config.manga_cards_path.is_file():
            try:
                existing = _manga_items_from(
                    json.loads(config.manga_cards_path.read_text(encoding="utf-8"))
                )
            except (OSError, json.JSONDecodeError):
                existing = []
        merged = [
            e
            for e in existing
            if not (isinstance(e, dict) and e.get("id") == stored["id"])
        ]
        merged.append(stored)
        _atomic_write_text(
            config.manga_cards_path,
            json.dumps({"items": merged}, ensure_ascii=False, indent=2) + "\n",
        )
    return {"ok": True, "id": stored["id"]}


def remove_manga_card(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """Remove one episode card from the server-side cards file.

    Needed when a card was added for the wrong episode (2027-01-01:
    Tensura 第148話 was added as the latest free episode; the free
    latest was 第142話 and 148 is a paid episode). Seed cards in the
    repo are not removable here. Idempotent: unknown id is a no-op."""
    card_id = payload.get("id")
    if not isinstance(card_id, str) or not card_id.strip():
        raise BadRequestError(400, "id is required")
    card_id = card_id.strip()
    with lock:
        existing: list[Any] = []
        if config.manga_cards_path.is_file():
            try:
                existing = _manga_items_from(
                    json.loads(config.manga_cards_path.read_text(encoding="utf-8"))
                )
            except (OSError, json.JSONDecodeError):
                existing = []
        kept = [
            e for e in existing
            if not (isinstance(e, dict) and e.get("id") == card_id)
        ]
        removed = len(existing) - len(kept)
        if removed:
            _atomic_write_text(
                config.manga_cards_path,
                json.dumps({"items": kept}, ensure_ascii=False, indent=2) + "\n",
            )
    return {"ok": True, "id": card_id, "removed": removed}


def load_read_state(path: Path) -> dict[str, Any]:
    """Per-series read record: {series: {last_episode, episodes: {label:
    {detected_at, source}}}}. Written only by record_read_marks and the
    manual check path; a corrupt file reads as empty rather than crashing,
    but record_read_marks refuses to overwrite a corrupt file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {"series": {}, "favorites": [], "updated_at": None}
    if not isinstance(raw, dict) or not isinstance(raw.get("series"), dict):
        return {"series": {}, "favorites": [], "updated_at": None}
    return {
        "series": raw["series"],
        "favorites": _normalize_favorites(raw.get("favorites")),
        "updated_at": raw.get("updated_at"),
    }


def _normalize_favorites(raw: Any) -> list[dict[str, str]]:
    """Favorites are series entities: {series, site, url, thumb}. Legacy
    plain names were all Magapoke. Multi-site from 2026-12-31: same
    shape any site. url is the series page (続き・最新話を開く先),
    thumb its cover image; both optional (2027-01-01: text-only shelf
    was a regression, thumbnails and a read button per series)."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    if not isinstance(raw, list):
        return out
    for item in raw:
        if isinstance(item, str) and item.strip():
            name, site, url, thumb = item.strip(), "マガポケ", "", ""
        elif isinstance(item, dict) and isinstance(item.get("series"), str) \
                and item["series"].strip():
            name = item["series"].strip()
            site = item.get("site").strip() if isinstance(item.get("site"), str) else ""
            url = _safe_http_url(item.get("url")) or ""
            thumb = _safe_http_url(item.get("thumb")) or ""
        else:
            continue
        if name in seen:
            continue
        seen.add(name)
        out.append({"series": name, "site": site, "url": url, "thumb": thumb})
    return out


def _favorite_names(state: dict[str, Any]) -> list[str]:
    return [f["series"] for f in state.get("favorites") or []]


_KANJI_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
                 "六": 6, "七": 7, "八": 8, "九": 9}
_KANJI_UNITS = {"十": 10, "百": 100, "千": 1000}


def _episode_number(label: str) -> int | None:
    """Episode number from labels like '#330', 'Vol.324', '第12話',
    '第二百四十話'. None when the label carries no number (宣伝話 etc.)."""
    import re as _re

    text = label or ""
    m = _re.search(r"(\d+)", text)
    if m:
        return int(m.group(1))
    m = _re.search(r"第([一二三四五六七八九十百千]+)話", text)
    if not m:
        return None
    total, current = 0, 0
    for ch in m.group(1):
        if ch in _KANJI_DIGITS:
            current = _KANJI_DIGITS[ch]
        elif ch in _KANJI_UNITS:
            total += (current or 1) * _KANJI_UNITS[ch]
            current = 0
    return total + current or None


def _series_position(
    entry: dict[str, Any], shelf_episodes: set[str] | None = None
) -> dict[str, Any] | None:
    """Authoritative latest-read position for one series.

    Home-side truth (2026-12-31 user rule): what was read on Museホーム
    (source=home) or declared by the user (source=declared) is the truth.
    The morning/evening scan only identifies/complements: a scan-derived
    position is provisional and never overrides or rewinds a home-side
    position. Legacy entries without a position fall back to the highest
    scanned episode as a provisional scan position."""
    pos = entry.get("position")
    if isinstance(pos, dict) and pos.get("episode"):
        return pos
    best: tuple[int, str] | None = None
    for label in (entry.get("episodes") or {}):
        # Shelf-card episodes are rented-but-unread: their app read mark
        # comes from ticket consumption, not from finishing the episode
        # (2027-01-01 user correction), so they never identify a position.
        if shelf_episodes and label in shelf_episodes:
            continue
        num = _episode_number(label)
        if num is not None and (best is None or num > best[0]):
            best = (num, label)
    if best is None:
        return None
    return {"episode": best[1], "number": best[0], "source": "scan",
            "updated_at": entry.get("scan_updated_at")}


def _set_position(entry: dict[str, Any], episode: str, source: str,
                  now: str, url: str = "") -> bool:
    """Apply a position update under the home-wins rule. Returns True if
    the stored position changed. url is the episode page of the latest
    read episode, so the shelf's read button opens it directly instead
    of the series page (which starts at episode 1; 2027-01-01 user
    request). A known url for the current episode is filled in even
    when the position itself does not move."""
    num = _episode_number(episode)
    current = entry.get("position")
    cur = current if isinstance(current, dict) else None
    cur_num = cur.get("number") if cur else None
    cur_source = cur.get("source") if cur else None
    if url and cur is not None and cur.get("episode") == episode \
            and not cur.get("url"):
        cur["url"] = url
    if source == "scan":
        # Scan complements only: fill in when unknown, advance a
        # provisional scan position, never touch home/declared truth.
        if cur_source in ("home", "declared"):
            return False
        if cur_num is not None and (num is None or num <= cur_num):
            return False
    elif source == "home":
        # Latest read on the home advances the position; reading an older
        # episode on the home does not rewind a declared/home position.
        if cur_num is not None and num is not None and num < cur_num:
            return False
    # declared: the user's word is the truth, set as-is.
    position = {"episode": episode, "number": num,
                "source": source, "updated_at": now}
    if url:
        position["url"] = url
    elif cur is not None and cur.get("episode") == episode and cur.get("url"):
        position["url"] = cur["url"]
    entry["position"] = position
    return True


def record_read_marks(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """Record read episodes detected from the Magapoke app read marks
    (my-apps #324). First detection per series+episode is appended to
    the consumption log; repeats are idempotent.

    An app read mark is not proof of finishing an episode: consuming a
    work/premium ticket marks the rented episode read in the app
    (2027-01-01 user correction; on 2027-01-02 this had advanced
    GIANT KILLING to #332 and 頭文字D to Vol.325 while the user had
    only read #330 / Vol.324). Shelf cards are exactly those
    rented-but-unread episodes, so a scan mark matching a shelf card
    is recorded as an observation only: it neither advances the
    position nor checks the card. Only reading on Museホーム
    (manual) or a user declaration moves those. Marks for episodes
    with no shelf card still complement the provisional position."""
    source = payload.get("source")
    if source not in ("app-read-mark", "manual"):
        raise BadRequestError(400, "source must be 'app-read-mark' or 'manual'")
    marks = payload.get("marks")
    if not isinstance(marks, list) or not marks:
        raise BadRequestError(400, "marks must be a non-empty list")
    cleaned: list[dict[str, str]] = []
    for mark in marks:
        if not isinstance(mark, dict):
            raise BadRequestError(400, "each mark must be an object")
        series = mark.get("series")
        episode = mark.get("episode")
        if not isinstance(series, str) or not series.strip():
            raise BadRequestError(400, "mark.series is required")
        if not isinstance(episode, str) or not episode.strip():
            raise BadRequestError(400, "mark.episode is required")
        cleaned.append(
            {
                "series": series.strip(),
                "episode": episode.strip(),
                "card_id": mark.get("card_id").strip()
                if isinstance(mark.get("card_id"), str)
                else "",
                "url": _safe_http_url(mark.get("url")),
            }
        )
    now = iso_now()
    added = 0
    cards_checked = 0
    with lock:
        if config.manga_read_state_path.is_file():
            try:
                json.loads(config.manga_read_state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise BadRequestError(
                    500, "既読記録ファイルが壊れているため上書きしません"
                ) from exc
        state = load_read_state(config.manga_read_state_path)
        checks = load_checks(config.checks_path)
        shelf_warnings: list[str] = []
        shelf_episodes = {
            (card.get("series") or "", card.get("episode") or "")
            for card in _derive_manga(config, checks, shelf_warnings)
        }
        log_lines: list[str] = []
        for mark in cleaned:
            # Scan/manual marks only arrive for followed series; register
            # them so the shelf list covers every series with a position.
            if mark["series"] not in _favorite_names(state):
                state["favorites"].append(
                    {"series": mark["series"], "site": "マガポケ"})
            entry = state["series"].setdefault(
                mark["series"], {"last_episode": None, "episodes": {}}
            )
            if not isinstance(entry.get("episodes"), dict):
                entry["episodes"] = {}
            if mark["episode"] not in entry["episodes"]:
                entry["episodes"][mark["episode"]] = {
                    "detected_at": now,
                    "source": source,
                }
                added += 1
                log_lines.append(
                    json.dumps(
                        {
                            "series": mark["series"],
                            "episode": mark["episode"],
                            "detected_at": now,
                            "source": source,
                        },
                        ensure_ascii=False,
                    )
                )
            num = _episode_number(mark["episode"])
            last = _episode_number(entry.get("last_episode") or "")
            if num is not None and (last is None or num > last):
                entry["last_episode"] = mark["episode"]
            on_shelf = (mark["series"], mark["episode"]) in shelf_episodes
            if source == "app-read-mark":
                entry["scan_updated_at"] = now
                if not on_shelf:
                    _set_position(entry, mark["episode"], "scan", now,
                                  url=mark.get("url") or "")
            else:  # manual = read on Museホーム; home latest is truth
                _set_position(entry, mark["episode"], "home", now,
                              url=mark.get("url") or "")
            card_id = mark["card_id"]
            if (
                card_id
                and not checks["manga"].get(card_id)
                and not (source == "app-read-mark" and on_shelf)
            ):
                # Scan evidence must not mark a card read beyond the
                # home-side position: home wins on conflict.
                pos = entry.get("position")
                pos_num = pos.get("number") if isinstance(pos, dict) else None
                pos_source = pos.get("source") if isinstance(pos, dict) else None
                if (
                    source == "app-read-mark"
                    and pos_source in ("home", "declared")
                    and pos_num is not None
                    and num is not None
                    and num > pos_num
                ):
                    pass
                else:
                    checks["manga"][card_id] = True
                    cards_checked += 1
        state["updated_at"] = now
        _atomic_write_text(
            config.manga_read_state_path,
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
        if log_lines:
            config.manga_read_log_path.parent.mkdir(parents=True, exist_ok=True)
            with config.manga_read_log_path.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(log_lines) + "\n")
        if cards_checked:
            save_checks(config.checks_path, checks)
    return {
        "ok": True,
        "recorded": added,
        "already_known": len(cleaned) - added,
        "cards_checked": cards_checked,
        "updated_at": now,
    }


def _load_read_state_strict(config: Config) -> dict[str, Any]:
    if config.manga_read_state_path.is_file():
        try:
            json.loads(config.manga_read_state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BadRequestError(
                500, "既読記録ファイルが壊れているため上書きしません"
            ) from exc
    return load_read_state(config.manga_read_state_path)


def _save_read_state(config: Config, state: dict[str, Any]) -> None:
    _atomic_write_text(
        config.manga_read_state_path,
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def declare_read_position(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """User-declared latest read episode (2026-12-31 user rule).

    The declaration is the truth for that series: it replaces any
    scan-derived position, later scans never rewind or advance past it,
    and shelf cards are aligned to it (cards up to the declared episode
    read, cards beyond it back to unread)."""
    series = payload.get("series")
    episode = payload.get("episode")
    if not isinstance(series, str) or not series.strip():
        raise BadRequestError(400, "series is required")
    series = series.strip()
    if payload.get("clear") is True:
        # Undo of a first-time range mark: back to unidentified, and
        # shelf cards of the series return to unread.
        now = iso_now()
        with lock:
            state = _load_read_state_strict(config)
            entry = state["series"].get(series)
            if isinstance(entry, dict):
                entry.pop("position", None)
                entry["last_episode"] = None
            state["updated_at"] = now
            _save_read_state(config, state)
            checks = load_checks(config.checks_path)
            warnings: list[str] = []
            changed = False
            for card in _derive_manga(config, checks, warnings):
                if card.get("series") == series and checks["manga"].pop(card["id"], None):
                    changed = True
            if changed:
                save_checks(config.checks_path, checks)
        return {"ok": True, "series": series, "episode": None,
                "source": "declared", "updated_at": now}
    if not isinstance(episode, str) or not episode.strip():
        raise BadRequestError(400, "episode is required")
    episode = episode.strip()
    url = _safe_http_url(payload.get("url"))
    now = iso_now()
    with lock:
        state = _load_read_state_strict(config)
        entry = state["series"].setdefault(
            series, {"last_episode": None, "episodes": {}}
        )
        if not isinstance(entry.get("episodes"), dict):
            entry["episodes"] = {}
        _set_position(entry, episode, "declared", now, url=url)
        if series not in _favorite_names(state):
            state["favorites"].append({"series": series, "site": ""})
        state["updated_at"] = now
        _save_read_state(config, state)
        log_line = json.dumps(
            {"series": series, "episode": episode, "detected_at": now,
             "source": "declared"},
            ensure_ascii=False,
        )
        config.manga_read_log_path.parent.mkdir(parents=True, exist_ok=True)
        with config.manga_read_log_path.open("a", encoding="utf-8") as fh:
            fh.write(log_line + "\n")
        # Align shelf cards of this series to the declared position.
        declared_num = _episode_number(episode)
        checks = load_checks(config.checks_path)
        changed = False
        if declared_num is not None:
            warnings: list[str] = []
            for card in _derive_manga(config, checks, warnings):
                if card.get("series") != series:
                    continue
                card_num = _episode_number(card.get("episode") or "")
                if card_num is None:
                    continue
                want = card_num <= declared_num
                if bool(checks["manga"].get(card["id"])) != want:
                    if want:
                        checks["manga"][card["id"]] = True
                    else:
                        checks["manga"].pop(card["id"], None)
                    changed = True
        if changed:
            save_checks(config.checks_path, checks)
    return {"ok": True, "series": series, "episode": episode,
            "source": "declared", "updated_at": now}


def _kana_fold(text: str) -> str:
    """Katakana -> hiragana so てんせいしたらすらいむ matches the
    registered series name 転生したらスライムだった件 partially via
    its kana reading is not possible; this only folds kana variants."""
    return "".join(
        chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


# Common short names the user actually says. Alias -> canonical series
# name; only applied when the canonical name is a registered favorite.
_SERIES_ALIASES = {
    "てんすら": "転生したらスライムだった件",
    "転スラ": "転生したらスライムだった件",
    "おお振り": "おおきく振りかぶって",
    "ブルロ": "ブルーロック",
    "シャンフロ": "シャングリラ・フロンティア～クソゲーハンター、神ゲーに挑まんとす～",
    "ウィンブレ": "WIND BREAKER",
    "薫る花": "薫る花は凛と咲く",
}


def parse_read_declarations(
    config: Config, text: str
) -> list[dict[str, str]]:
    """Deterministic parse of explicit read declarations.

    The resident fast model timed out (30s) on a multi-series
    declaration on 2027-01-01 and the whole message fell back to the
    Muse queue for 15+ minutes. An explicit declaration ("○○は
    第30話まで読んだ") needs no model: match registered favorite
    series names (kana-folded) with an episode label in the same
    message. Only fires when the message is purely declarations —
    other requests (buttons, questions) still go to the agent/Muse
    path.

    Natural phrasing counts too (2027-01-01, second miss): aliases
    (てんすら), full-width digits (１４２話), no 第 prefix, and
    context words like 無料話最新 must not veto the declaration —
    "てんすらは、142話だった。これが無料話最新で、ここまで読んでる"
    is a declaration, not a lookup request."""
    import re as _re
    import unicodedata as _ud

    # Requests/questions are not declarations. 無料話/最新 are context
    # in a declaration ("これが無料話最新で"), not a veto.
    if any(k in text for k in ("ボタン", "出して", "教えて", "なぜ",
                               "どうして", "？", "?")):
        return []
    norm = _kana_fold(_ud.normalize("NFKC", text))
    if "読ん" not in norm and "まで" not in norm:
        return []
    state = load_read_state(config.manga_read_state_path)
    names = _favorite_names(state)
    # (needle, canonical) pairs: full names plus known aliases.
    needles: list[tuple[str, str]] = [
        (_kana_fold(_ud.normalize("NFKC", name)), name) for name in names
    ]
    for alias, canonical in _SERIES_ALIASES.items():
        if canonical in names:
            needles.append((_kana_fold(alias), canonical))
    ep_pat = _re.compile(
        r"(第?\d+回\(\d+\)|第?\d+[話句回幕論皿]|#\d+|Vol\.\d+)")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for needle, name in needles:
        if name in seen:
            continue
        idx = norm.find(needle)
        if idx < 0:
            continue
        window = norm[idx:idx + len(needle) + 60]
        m = ep_pat.search(window)
        if not m:
            continue
        episode = m.group(1)
        # Bare "142話" -> canonical "第142話" label.
        if episode[0].isdigit() and episode[-1] in "話句回幕論皿":
            episode = "第" + episode
        out.append({"series": name, "episode": episode})
        seen.add(name)
    return out


def register_favorites(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """Register the favorite series list (from the scan) so the shelf can
    show every favorite's latest-read position, including series whose
    position could not be identified yet. Entries are names or
    {series, site} objects; existing entries keep their site unless a
    site is given."""
    raw = payload.get("series")
    if not isinstance(raw, list) or not raw:
        raise BadRequestError(400, "series must be a non-empty list")
    incoming = _normalize_favorites(raw)
    if not incoming:
        raise BadRequestError(400, "series must contain names")
    now = iso_now()
    with lock:
        state = _load_read_state_strict(config)
        by_name = {f["series"]: f for f in state["favorites"]}
        for fav in incoming:
            if fav["series"] in by_name:
                for key in ("site", "url", "thumb"):
                    if fav[key]:
                        by_name[fav["series"]][key] = fav[key]
            else:
                state["favorites"].append(fav)
                by_name[fav["series"]] = fav
        state["updated_at"] = now
        _save_read_state(config, state)
    return {"ok": True, "favorites": state["favorites"], "updated_at": now}


def add_favorite(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """Add one favorite series on the home (any site). Read history is
    kept per series, so re-adding restores its position."""
    series = payload.get("series")
    if not isinstance(series, str) or not series.strip():
        raise BadRequestError(400, "series is required")
    site = payload.get("site")
    site = site.strip() if isinstance(site, str) else ""
    url = _safe_http_url(payload.get("url")) or ""
    thumb = _safe_http_url(payload.get("thumb")) or ""
    series = series.strip()
    now = iso_now()
    with lock:
        state = _load_read_state_strict(config)
        for fav in state["favorites"]:
            if fav["series"] == series:
                if site:
                    fav["site"] = site
                if url:
                    fav["url"] = url
                if thumb:
                    fav["thumb"] = thumb
                break
        else:
            state["favorites"].append(
                {"series": series, "site": site, "url": url, "thumb": thumb})
        state["updated_at"] = now
        _save_read_state(config, state)
    return {"ok": True, "series": series, "site": site, "updated_at": now}


def remove_favorite(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    """Remove one favorite from the shelf list. Read history stays, so
    re-adding the series brings its position back."""
    series = payload.get("series")
    if not isinstance(series, str) or not series.strip():
        raise BadRequestError(400, "series is required")
    series = series.strip()
    now = iso_now()
    with lock:
        state = _load_read_state_strict(config)
        before = len(state["favorites"])
        state["favorites"] = [
            f for f in state["favorites"] if f["series"] != series
        ]
        state["updated_at"] = now
        _save_read_state(config, state)
    return {"ok": True, "series": series,
            "removed": len(state["favorites"]) < before, "updated_at": now}


def manga_read_summary(
    read_state: dict[str, Any],
    shelf_cards: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """All favorites with their latest-read position; unknown ones listed
    separately so the user knows what to declare."""
    fav_entries = _normalize_favorites(read_state.get("favorites"))
    names = [f["series"] for f in fav_entries]
    meta = {f["series"]: f for f in fav_entries}

    favorites = []
    unknown = []
    for name in names:
        entry = read_state["series"].get(name)
        entry = entry if isinstance(entry, dict) else {}
        pos = _series_position(
            entry,
            {ep for (series_name, ep) in (shelf_cards or set())
             if series_name == name},
        )
        favorites.append({
            "series": name,
            "site": meta.get(name, {}).get("site", ""),
            "url": meta.get(name, {}).get("url", ""),
            "thumb": meta.get(name, {}).get("thumb", ""),
            "position_episode": pos.get("episode") if pos else None,
            "position_url": (pos.get("url") or None) if pos else None,
            "position_source": pos.get("source") if pos else None,
            "position_updated_at": pos.get("updated_at") if pos else None,
            "identified": pos is not None,
            "read_count": len(entry.get("episodes") or {}),
        })
        if pos is None:
            unknown.append(name)
    # Home-operation start condition (2026-12-31 user rule): once every
    # favorite has a latest-read position (scan-identified or declared)
    # and home reading keeps it updated, the G8X read scan is no longer
    # needed. Until then the scan keeps running; do not stop it early.
    return {"updated_at": read_state.get("updated_at"),
            "favorites": favorites, "unknown": unknown,
            "home_operation_ready": bool(favorites) and not unknown}



def client_version(config: Config) -> str:
    """Version of the built frontend in public_dir, stamped by
    deploy/build-frontend.sh into version.json. Falls back to APP_VERSION
    for the legacy frontend, which has no version.json."""
    try:
        raw = json.loads((config.public_dir / "version.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return APP_VERSION
    version = raw.get("version") if isinstance(raw, dict) else None
    return version if isinstance(version, str) and version else APP_VERSION


def _source_freshness(path: Path, stamp: str | None = None) -> dict[str, Any]:
    """When a data source last changed, so the UI can show data age
    instead of presenting stale data as current (2026-12-30 feedback)."""
    parsed = _parse_stamp(stamp) if stamp else None
    if parsed is None:
        try:
            parsed = datetime.fromtimestamp(path.stat().st_mtime, tz=JST)
        except OSError:
            return {"updated_at": None, "age_minutes": None}
    age = datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)
    return {
        "updated_at": parsed.astimezone(JST).isoformat(timespec="seconds"),
        "age_minutes": max(0, int(age.total_seconds() // 60)),
    }


# Magapoke episode-URL resolution via the series' public RSS feed.
# Scan/declared latest-read positions carry only an episode label, so
# without a URL the shelf's read button fell back to the series page,
# which starts at episode 1 (2027-01-02 user report: most works).
# The per-series feed lists every episode as 【label】subtitle + link,
# newest first. Resolution is best-effort: any failure leaves the
# position URL empty and never breaks /api/state.
_MAGAPOKE_RSS_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}
_MAGAPOKE_RSS_LOCK = threading.Lock()
_MAGAPOKE_RSS_TTL_SECONDS = 3600
_MAGAPOKE_RSS_FAIL_TTL_SECONDS = 600
_MAGAPOKE_AVAIL_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _parse_magapoke_rss_items(raw: bytes) -> list[dict[str, str]]:
    """Ordered (newest first) episodes from a Magapoke RSS feed."""
    import xml.etree.ElementTree as ET

    out: list[dict[str, str]] = []
    try:
        root_el = ET.fromstring(raw)
    except ET.ParseError:
        return out
    for item in root_el.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        match = re.match(r"【([^】]+)】(.*)", title)
        if match and link:
            out.append({
                "label": match.group(1).strip(),
                "subtitle": match.group(2).strip(),
                "url": link,
                "pub_date": (item.findtext("pubDate") or "").strip(),
            })
    return out


def _parse_magapoke_rss(raw: bytes) -> dict[str, str]:
    """Episode label -> episode page URL from a Magapoke RSS feed.

    Feed order is newest first; when one label covers two episodes
    (e.g. 前編/後編 under the same 第370話), the newest wins, matching
    a latest-read position recorded under that label.
    """
    out: dict[str, str] = {}
    for item in _parse_magapoke_rss_items(raw):
        out.setdefault(item["label"], item["url"])
    return out


def _magapoke_title_id(series_url: str) -> str | None:
    match = re.match(
        r"https://pocket\.shonenmagazine\.com/title/(\d+)(?:[/?#]|$)",
        series_url or "",
    )
    return str(int(match.group(1))) if match else None


def _magapoke_items(series_url: str) -> list[dict[str, str]]:
    """Cached ordered episode list for one Magapoke series (best effort)."""
    title_id = _magapoke_title_id(series_url)
    if not title_id:
        return []
    now = time.time()
    with _MAGAPOKE_RSS_LOCK:
        cached = _MAGAPOKE_RSS_CACHE.get(title_id)
    if cached and cached[0] > now:
        return cached[1]
    feed_url = (
        f"https://mgpk-cdn.magazinepocket.com/static/rss/{title_id}/feed.xml"
    )
    try:
        req = Request(feed_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=5) as response:  # noqa: S310 - fixed CDN host
            raw = response.read(2 * 1024 * 1024)
        items = _parse_magapoke_rss_items(raw)
        ttl = _MAGAPOKE_RSS_TTL_SECONDS if items else _MAGAPOKE_RSS_FAIL_TTL_SECONDS
    except Exception:  # noqa: BLE001 - best effort, state must not break
        items = []
        ttl = _MAGAPOKE_RSS_FAIL_TTL_SECONDS
    with _MAGAPOKE_RSS_LOCK:
        _MAGAPOKE_RSS_CACHE[title_id] = (now + ttl, items)
    return items


def _magapoke_episode_url(series_url: str, episode_label: str) -> str | None:
    if not episode_label:
        return None
    for item in _magapoke_items(series_url):
        if item["label"] == episode_label:
            return item["url"]
    return None


def _parse_episode_availability(html: str) -> dict[str, Any] | None:
    """Charge class of one Magapoke episode page (2027-01-02 measured).

    The Nuxt payload carries the episode object: point price,
    is_page_visible (free to read now), ticket_rental_enabled
    (作品チケットで読める). The RSS feed has none of this, and the
    zones shift per series and over time (free -> ticket -> point),
    so availability must be read from the episode page itself.
    Returns {kind: free|ticket|point, point, free_update_text}.
    """
    match = re.search(
        r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return None
    if not isinstance(data, list):
        return None

    def resolve(value: Any) -> Any:
        if isinstance(value, int) and 0 <= value < len(data):
            value = data[value]
        if isinstance(value, dict):
            return {k: resolve(v) for k, v in value.items()}
        return value

    episode = None
    free_update = ""
    for entry in data:
        if not isinstance(entry, dict):
            continue
        if "ticket_rental_enabled" in entry:
            episode = resolve(entry)
        if "free_episode_update_cycle_text" in entry:
            title = resolve(entry)
            if isinstance(title, dict):
                free_update = str(
                    title.get("free_episode_update_cycle_text") or "")
    if not isinstance(episode, dict):
        return None
    point = episode.get("point")
    point = point if isinstance(point, int) else None
    if episode.get("is_page_visible") or point == 0:
        kind = "free"
    elif episode.get("ticket_rental_enabled"):
        kind = "ticket"
    else:
        kind = "point"
    return {"kind": kind, "point": point, "free_update_text": free_update}


def _magapoke_episode_availability(url: str) -> dict[str, Any] | None:
    """Cached availability of one episode page (best effort)."""
    if not url.startswith("https://pocket.shonenmagazine.com/"):
        return None
    now = time.time()
    with _MAGAPOKE_RSS_LOCK:
        cached = _MAGAPOKE_AVAIL_CACHE.get(url)
    if cached and cached[0] > now:
        return cached[1]
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=5) as response:  # noqa: S310 - fixed host
            html = response.read(1024 * 1024).decode("utf-8", "ignore")
        result = _parse_episode_availability(html)
        ttl = (_MAGAPOKE_RSS_TTL_SECONDS if result
               else _MAGAPOKE_RSS_FAIL_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - best effort, state must not break
        result = None
        ttl = _MAGAPOKE_RSS_FAIL_TTL_SECONDS
    with _MAGAPOKE_RSS_LOCK:
        _MAGAPOKE_AVAIL_CACHE[url] = (now + ttl, result)
    return result


def _magapoke_availability(fav: dict[str, Any]) -> dict[str, Any] | None:
    """What can be read next in one series, from the home position.

    「いま読める」 definition (2027-01-02): free episodes after the
    position are readable now; a ticket episode is readable only
    after the morning routine rents it (existing shelf card); a
    point-only episode is not readable yet. Without this check a
    series whose next episode turned free never appears on the
    shelf, because no ticket consumption creates a card for it.
    """
    position = fav.get("position_episode")
    if not position:
        return None
    items = _magapoke_items(fav.get("url") or "")
    if not items:
        return None
    occurrences = [i for i, x in enumerate(items) if x["label"] == position]
    if not occurrences:
        return None
    index = next(
        (i for i in occurrences if items[i]["url"] == fav.get("position_url")),
        occurrences[-1],
    )
    following = [
        x for x in reversed(items[:index])
        if "宣伝" not in x["label"] and "お知らせ" not in x["label"]
    ]
    if not following:
        return {"next_episode": None, "next_kind": None, "next_point": None,
                "free_update_text": "", "free_episodes": []}
    free_episodes: list[dict[str, str]] = []
    next_kind = None
    next_point = None
    free_update = ""
    for item in following[:12]:
        avail = _magapoke_episode_availability(item["url"])
        if avail is None:
            next_kind = next_kind or "unknown"
            break
        free_update = free_update or avail.get("free_update_text") or ""
        if avail["kind"] == "free":
            free_episodes.append(item)
            continue
        if not free_episodes:
            next_kind = avail["kind"]
            next_point = avail.get("point")
        break
    if free_episodes:
        next_kind = "free"
        next_point = 0
    return {
        "next_episode": following[0]["label"],
        "next_url": following[0]["url"],
        "next_kind": next_kind,
        "next_point": next_point,
        "free_update_text": free_update,
        "free_episodes": free_episodes,
    }


# --- Shonen Jump+ availability ---------------------------------------------
# Second manga site on the shelf (2027-01-03 user request: other sites'
# manga here too, starting with the Jump+ favorites from the G8X app;
# he has basically read up to the latest free episode). Jump+ keeps the
# newest episode(s) free for a window, then they turn paid; the series
# RSS has a free_only variant, so readable-now is exactly "in the free
# feed". The favorite url is the series' first-episode page (the Web
# series page), which links the RSS feed carrying the series id.
# Finished series keep only early episodes free, and re-releases list
# future episodes in the all feed, so future pubDates are filtered out.
_JUMPPLUS_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _parse_jumpplus_rss_items(raw: bytes) -> list[dict[str, str]]:
    """Ordered (newest first) episodes from a Jump+ series RSS feed.

    Titles are "[label]series"; labels may carry full-width digits
    (第１３５話), normalized so they match recorded positions.
    """
    import unicodedata as _ud
    import xml.etree.ElementTree as ET

    out: list[dict[str, str]] = []
    try:
        root_el = ET.fromstring(raw)
    except ET.ParseError:
        return out
    for item in root_el.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        match = re.match(r"\[([^\]]+)\]", title)
        if match and link:
            out.append({
                "label": _ud.normalize("NFKC", match.group(1)).strip(),
                "subtitle": "",
                "url": link,
                "pub_date": (item.findtext("pubDate") or "").strip(),
            })
    return out


def _jumpplus_fetch(url: str) -> bytes:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=5) as response:  # noqa: S310 - fixed host
        return response.read(2 * 1024 * 1024)


def _jumpplus_items(series_url: str) -> dict[str, Any] | None:
    """Cached {all, free_urls} episode lists for one Jump+ series."""
    if not (series_url or "").startswith("https://shonenjumpplus.com/"):
        return None
    now = time.time()
    with _MAGAPOKE_RSS_LOCK:
        cached = _JUMPPLUS_CACHE.get(series_url)
    if cached and cached[0] > now:
        return cached[1]
    result: dict[str, Any] | None = None
    try:
        match = re.search(r"/rss/series/(\d+)", series_url)
        if not match:
            page = _jumpplus_fetch(series_url).decode("utf-8", "ignore")
            match = re.search(
                r"https://shonenjumpplus\.com/rss/series/(\d+)", page)
        if match:
            base = f"https://shonenjumpplus.com/rss/series/{match.group(1)}"
            all_items = _parse_jumpplus_rss_items(_jumpplus_fetch(base))
            free_items = _parse_jumpplus_rss_items(
                _jumpplus_fetch(base + "?free_only=1"))
            if all_items:
                result = {
                    "all": all_items,
                    "free_urls": {item["url"] for item in free_items},
                }
    except Exception:  # noqa: BLE001 - best effort, state must not break
        result = None
    ttl = (_MAGAPOKE_RSS_TTL_SECONDS if result
           else _MAGAPOKE_RSS_FAIL_TTL_SECONDS)
    with _MAGAPOKE_RSS_LOCK:
        _JUMPPLUS_CACHE[series_url] = (now + ttl, result)
    return result


def _jumpplus_episode_url(series_url: str, episode_label: str) -> str | None:
    if not episode_label:
        return None
    items = _jumpplus_items(series_url)
    if not items:
        return None
    for item in items["all"]:
        if item["label"] == episode_label:
            return item["url"]
    return None


def _jumpplus_availability(fav: dict[str, Any]) -> dict[str, Any] | None:
    """What can be read next in one Jump+ series, from the home position.

    Free episodes after the position become unread cards, even when an
    in-between episode has already turned paid (the newest stays free
    while the skipped one may not). next_kind is free only when the
    immediate next episode itself is free.
    """
    position = fav.get("position_episode")
    if not position:
        return None
    items = _jumpplus_items(fav.get("url") or "")
    if not items:
        return None
    from email.utils import parsedate_to_datetime

    now = datetime.now(timezone.utc)
    published = []
    for item in items["all"]:
        try:
            pub = parsedate_to_datetime(item["pub_date"])
        except (TypeError, ValueError):
            pub = None
        if pub is not None and pub > now:
            continue  # scheduled re-release episode, not out yet
        published.append(item)
    occurrences = [
        i for i, x in enumerate(published) if x["label"] == position]
    if not occurrences:
        return None
    index = next(
        (i for i in occurrences
         if published[i]["url"] == fav.get("position_url")),
        occurrences[-1],
    )
    following = [
        x for x in reversed(published[:index])
        if "宣伝" not in x["label"] and "お知らせ" not in x["label"]
    ]
    if not following:
        return {"next_episode": None, "next_kind": None, "next_point": None,
                "free_update_text": "", "free_episodes": []}
    free_episodes = [
        x for x in following[:12] if x["url"] in items["free_urls"]]
    next_free = following[0]["url"] in items["free_urls"]
    return {
        "next_episode": following[0]["label"],
        "next_url": following[0]["url"],
        "next_kind": "free" if next_free else None,
        "next_point": 0 if next_free else None,
        "free_update_text": "",
        "free_episodes": free_episodes,
    }



# --- New-episode check -----------------------------------------------------
# Read positions are managed at home now; the remaining question is
# whether a new readable episode has appeared (2027-01-02). The server
# re-checks availability on its own interval (no agent run budget, no
# need to open the app), diffs the readable-unread set against a
# persisted snapshot, and stamps first-seen times so the shelf can mark
# genuinely new episodes. Unchanged means silent: no new stamps, no
# noise. Keys carry the site so other manga sites slot in the same way;
# series without a checker are simply skipped.

MANGA_NEW_WINDOW_HOURS = 48


def _manga_episode_key(site: str, series: str, episode: str) -> str:
    return f"{site or ''}\x1f{series}\x1f{episode}"


def load_new_check(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, dict):
        return {"checked_at": None, "seen": {}}
    seen = raw.get("seen")
    return {
        "checked_at": raw.get("checked_at"),
        "seen": seen if isinstance(seen, dict) else {},
    }


def _readable_unread_keys(state: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Readable unread episodes in a built state, keyed for diffing."""
    out: dict[str, dict[str, str]] = {}
    for card in state.get("manga") or []:
        if card.get("checked") or not card.get("series") or not card.get("episode"):
            continue
        key = _manga_episode_key(
            card.get("app") or "", card["series"], card["episode"])
        out[key] = {"series": card["series"], "episode": card["episode"]}
    return out


def run_new_episode_check(
    config: Config, *, now: datetime | None = None,
    force_refresh: bool = True,
) -> dict[str, Any]:
    """Refresh availability, diff readable unread, persist first-seen.

    Returns {checked_at, new: [{series, episode}], unread_count}.
    The first ever check seeds the snapshot without marking anything
    new, so enabling this never floods the shelf with 新着.
    """
    stamp = (now or datetime.now(JST)).isoformat(timespec="seconds")
    if force_refresh:
        with _MAGAPOKE_RSS_LOCK:
            _MAGAPOKE_RSS_CACHE.clear()
            _MAGAPOKE_AVAIL_CACHE.clear()
            _JUMPPLUS_CACHE.clear()
    state = build_state(config)
    current = _readable_unread_keys(state)
    with _file_lock(config.manga_new_check_path):
        snapshot = load_new_check(config.manga_new_check_path)
        seen: dict[str, str] = dict(snapshot["seen"])
        seeding = snapshot["checked_at"] is None
        new_items = []
        for key, item in current.items():
            if key not in seen:
                # Seeded entries are backdated past the new window so
                # enabling the check never marks the existing shelf new.
                seen[key] = (
                    (now or datetime.now(JST))
                    - timedelta(hours=MANGA_NEW_WINDOW_HOURS + 1)
                ).isoformat(timespec="seconds") if seeding else stamp
                if not seeding:
                    new_items.append(item)
        # Drop episodes no longer readable-unread (read, removed,
        # position moved past): the snapshot stays the current set,
        # so a re-appearing episode counts as new again.
        seen = {k: v for k, v in seen.items() if k in current}
        _atomic_write_text(
            config.manga_new_check_path,
            json.dumps({"checked_at": stamp, "seen": seen},
                       ensure_ascii=False, indent=1) + "\n")
    return {"checked_at": stamp, "new": new_items,
            "unread_count": len(current)}


def _annotate_new_episodes(
    config: Config, manga: list[dict[str, Any]],
) -> dict[str, Any]:
    """Stamp is_new/new_since on cards from the check snapshot."""
    snapshot = load_new_check(config.manga_new_check_path)
    seen = snapshot["seen"]
    cutoff = datetime.now(timezone.utc) - timedelta(
        hours=MANGA_NEW_WINDOW_HOURS)
    new_count = 0
    for card in manga:
        key = _manga_episode_key(
            card.get("app") or "", card.get("series") or "",
            card.get("episode") or "")
        first_seen = seen.get(key)
        parsed = _parse_stamp(first_seen)
        is_new = bool(
            first_seen and not card.get("checked") and parsed
            and parsed.astimezone(timezone.utc) >= cutoff)
        card["is_new"] = is_new
        card["new_since"] = first_seen if is_new else None
        new_count += 1 if is_new else 0
    return {"checked_at": snapshot["checked_at"], "new_count": new_count}


def start_new_episode_checker(config: Config) -> threading.Thread:
    """Background periodic check; failures never take the server down."""
    def loop() -> None:
        while True:
            try:
                run_new_episode_check(config)
            except Exception:  # noqa: BLE001 - best effort background work
                pass
            time.sleep(max(60.0, config.manga_check_interval_seconds))
    thread = threading.Thread(
        target=loop, name="manga-new-episode-check", daemon=True)
    thread.start()
    return thread


def build_state(config: Config) -> dict[str, Any]:
    warnings: list[str] = []
    checks = load_checks(config.checks_path)
    waiting = _derive_waiting(config, checks, warnings)
    overnight, ops, status_generated_at = _derive_status(config, warnings)
    manga = _derive_manga(config, checks, warnings)
    read_state = load_read_state(config.manga_read_state_path)
    for card in manga:
        series_entry = read_state["series"].get(card.get("series") or "")
        if isinstance(series_entry, dict):
            ep = (series_entry.get("episodes") or {}).get(card.get("episode") or "")
            if isinstance(ep, dict):
                card["read_at"] = ep.get("detected_at")
                card["read_source"] = ep.get("source")
    manga_stamp = max(
        (c["added_at"] for c in manga if c.get("added_at")), default=None
    )
    manga_read = manga_read_summary(
        read_state,
        {(card.get("series") or "", card.get("episode") or "")
         for card in manga},
    )
    # Fill in the latest-read episode URL from a shelf card of the same
    # episode when the position itself has none recorded yet.
    card_urls = {
        (c.get("series"), c.get("episode")): c["url"]
        for c in manga if c.get("url")
    }
    for fav in manga_read["favorites"]:
        if not fav.get("position_url") and fav.get("position_episode"):
            # Shelf card first, then the Magapoke RSS feed, so a known
            # latest-read label never falls back to the series page
            # (episode 1) just because no URL was recorded with it.
            fav["position_url"] = card_urls.get(
                (fav["series"], fav["position_episode"])
            ) or _magapoke_episode_url(
                fav.get("url") or "", fav["position_episode"]
            ) or _jumpplus_episode_url(
                fav.get("url") or "", fav["position_episode"])
    # Availability of the next episode (free / ticket / point), read
    # from the episode pages themselves. Free episodes after the
    # position become derived unread cards so they reach 「いま読める」
    # without ticket consumption creating a card first. Derived cards
    # are not stored: when the position passes them they disappear,
    # and a manual check is kept in the checks bucket by card id.
    existing_cards = {(c.get("series"), c.get("episode")) for c in manga}
    for fav in manga_read["favorites"]:
        avail = _magapoke_availability(fav) or _jumpplus_availability(fav)
        if not avail:
            continue
        fav["next_episode"] = avail["next_episode"]
        fav["next_kind"] = avail["next_kind"]
        fav["next_point"] = avail["next_point"]
        fav["free_update_text"] = avail["free_update_text"]
        title_id = _magapoke_title_id(fav.get("url") or "")
        for item in avail["free_episodes"]:
            if (fav["series"], item["label"]) in existing_cards:
                continue
            episode_id = re.search(r"/episode/(\d+)", item["url"])
            if item["url"].startswith("https://shonenjumpplus.com/"):
                card_id = (
                    f"jumpplus-{episode_id.group(1)}"
                    if episode_id
                    else f"jumpplus-free-{fav['series']}-{item['label']}"
                )
            else:
                card_id = (
                    f"magapoke-{title_id}-{episode_id.group(1)}"
                    if title_id and episode_id
                    else f"magapoke-free-{fav['series']}-{item['label']}"
                )
            manga.append({
                "id": card_id,
                "title": f"{fav['series']} {item['label']}",
                "series": fav["series"],
                "episode": item["label"],
                "subtitle": item.get("subtitle") or "",
                "app": fav.get("site") or "マガポケ",
                "url": item["url"],
                "thumb": fav.get("thumb") or "",
                "note": "",
                "status_label": "無料話・未読",
                "added_at": None,
                "checked": bool(checks["manga"].get(card_id)),
                "read_at": None,
                "read_source": None,
            })
            existing_cards.add((fav["series"], item["label"]))
    manga_check = _annotate_new_episodes(config, manga)
    health = _load_health(config.health_path)
    warnings.extend(health["anomalies"].values())
    return {
        "app_version": client_version(config),
        "generated_at": iso_now(),
        "sources": {
            "waiting": _source_freshness(config.waiting_path),
            "status": _source_freshness(config.status_path, status_generated_at),
            # 本棚の鮮度は新しい未読チェックの時刻。カード追加日だと
            # チェックが回っていても古く見える。
            "manga": _source_freshness(
                config.manga_new_check_path,
                manga_check["checked_at"] or manga_stamp),
            "checks": _source_freshness(config.checks_path),
        },
        "waiting": waiting,
        "overnight": overnight,
        "ops": ops,
        "manga": manga,
        "manga_read": manga_read,
        "manga_check": manga_check,
        "counts": {
            "waiting": sum(1 for item in waiting if not item["checked"]),
            "approval": len(overnight["approval"]),
        },
        "live_edit": live_edit_status(config),
        "health": health,
        "warnings": warnings,
    }


def _load_health(path: Path) -> dict[str, Any]:
    """Latest mechanical health check (deploy/health-check.py, hourly).

    Anomalies surface in warnings so they are visible in the app without
    constant notifications. A missing file means the check has not run
    yet, which is not itself an anomaly here.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked_at": None, "ok": True, "anomalies": {}}
    anomalies = raw.get("anomalies") if isinstance(raw, dict) else None
    if not isinstance(anomalies, dict):
        anomalies = {}
    return {
        "checked_at": raw.get("checked_at") if isinstance(raw, dict) else None,
        "ok": not anomalies,
        "anomalies": {str(k): str(v) for k, v in anomalies.items()},
    }


def live_edit_status(config: Config) -> dict[str, Any]:
    """Unreflected production edits: working-tree changes under this app in
    the deployed checkout. Live edits are made directly on production code
    and formalized later via PR; this surfaces what is not yet in the repo."""
    try:
        result = subprocess.run(
            ["git", "-C", str(config.repo_dir), "status", "--porcelain", "--", "apps/unified-pwa"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"dirty": False, "files": []}
    if result.returncode != 0:
        return {"dirty": False, "files": []}
    files = [line[3:] for line in result.stdout.splitlines() if len(line) > 3]
    return {"dirty": bool(files), "files": files}


class BadRequestError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class ChatError(Exception):
    def __init__(self, status: int, message: str, session_id: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.session_id = session_id


def apply_check(config: Config, lock: threading.Lock, payload: dict[str, Any]) -> dict[str, Any]:
    kind = payload.get("kind")
    if kind not in ("waiting", "manga"):
        raise BadRequestError(400, "kind must be 'waiting' or 'manga'")
    item_id = payload.get("id")
    if isinstance(item_id, bool) or not isinstance(item_id, (str, int)):
        raise BadRequestError(400, "id is required")
    if isinstance(item_id, str) and not item_id.strip():
        raise BadRequestError(400, "id is required")
    checked = payload.get("checked")
    if not isinstance(checked, bool):
        raise BadRequestError(400, "checked must be a boolean")

    key = str(item_id).strip() if isinstance(item_id, str) else str(item_id)
    with lock:
        checks = load_checks(config.checks_path)
        bucket = checks[kind]
        if checked:
            bucket[key] = True
        else:
            bucket.pop(key, None)
        try:
            save_checks(config.checks_path, checks)
        except OSError as exc:
            raise BadRequestError(500, f"チェック状態を保存できません ({exc.strerror or type(exc).__name__})")
    if kind == "manga" and checked:
        # Record the manual read in the consumption log too (#324).
        # Best effort: the check itself already succeeded.
        try:
            warnings: list[str] = []
            for card in _derive_manga(config, load_checks(config.checks_path), warnings):
                if card["id"] == key and card.get("series") and card.get("episode"):
                    record_read_marks(
                        config,
                        lock,
                        {
                            "source": "manual",
                            "marks": [
                                {
                                    "series": card["series"],
                                    "episode": card["episode"],
                                    "card_id": key,
                                    "url": card.get("url") or "",
                                }
                            ],
                        },
                    )
                    break
        except Exception:  # noqa: BLE001 - logging must not break the check
            pass
    return {"ok": True, "kind": kind, "id": item_id, "checked": checked}


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> Any:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urlopen(req, timeout=timeout) as response:  # noqa: S310 - configured local base URL
        raw = response.read()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _extract_reply(data: Any) -> str:
    if isinstance(data, str):
        return data
    if not isinstance(data, dict):
        return ""
    parts = data.get("parts")
    if isinstance(parts, list):
        texts: list[str] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            part_type = part.get("type")
            text = part.get("text")
            if isinstance(text, str) and (part_type == "text" or part_type is None):
                texts.append(text)
        if texts:
            return "".join(texts)
    for key in ("reply", "text", "content"):
        value = data.get(key)
        if isinstance(value, str):
            return value
    return ""


def _get_json(url: str, timeout: float) -> Any:
    req = Request(url, method="GET", headers={"Accept": "application/json"})
    with urlopen(req, timeout=timeout) as response:  # noqa: S310 - configured local base URL
        raw = response.read()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _directory_query(config: Config) -> str:
    directory = str(Path(config.chat_directory).expanduser())
    return f"?directory={quote(directory, safe='')}"


CHAT_LOG_LIMIT = 200


def _load_chat_log(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _append_chat_log(
    config: Config,
    lock: threading.Lock,
    role: str,
    text: str,
    extra: dict[str, Any] | None = None,
) -> None:
    with lock, _file_lock(config.chat_log_path):
        entries = _load_chat_log(config.chat_log_path)
        entry: dict[str, Any] = {
            "role": role,
            "text": text,
            "at": iso_now(),
            "source": "unified-pwa",
        }
        if extra:
            entry.update(extra)
        entries.append(entry)
        entries = entries[-CHAT_LOG_LIMIT:]
        _atomic_write_text(
            config.chat_log_path,
            json.dumps(entries, ensure_ascii=False, indent=2) + "\n",
        )


def _opencode_reply(
    config: Config,
    prompt: str,
    *,
    directory: str | None = None,
    timeout: float | None = None,
    total_timeout: float | None = None,
    title: str = "unified-pwa sidebar",
) -> str:
    """One stateless round trip: fresh session, fast default model.

    Chat replies run in a scratch directory (no repository exploration);
    small UI edits run in the app directory so the agent can edit
    frontend/src/ with its file tools. When ``total_timeout`` is given, the
    session-create and message calls share one overall deadline so a voice
    request cannot consume twice the ack budget.
    """
    base = config.opencode_base_url.rstrip("/")
    wait = timeout if timeout is not None else config.chat_timeout
    deadline = (
        time.monotonic() + total_timeout if total_timeout is not None else None
    )

    def call_timeout() -> float:
        if deadline is None:
            return wait
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("chat budget exceeded")
        return min(wait, remaining)

    if directory is None:
        query = _directory_query(config)
    else:
        query = f"?directory={quote(directory, safe='')}"
    created = _post_json(f"{base}/session{query}", {"title": title}, call_timeout())
    if not (isinstance(created, dict) and isinstance(created.get("id"), str) and created["id"]):
        raise ChatError(502, "OpenCode API のセッション作成応答に id がありません")
    payload: dict[str, Any] = {"parts": [{"type": "text", "text": prompt}]}
    if config.chat_model_provider and config.chat_model_id:
        payload["model"] = {
            "providerID": config.chat_model_provider,
            "modelID": config.chat_model_id,
        }
    message = _post_json(
        f"{base}/session/{created['id']}/message{query}", payload, call_timeout()
    )
    return _extract_reply(message)


def _fast_chat_reply(
    config: Config,
    prefix: str,
    text: str,
    *,
    timeout: float | None = None,
    total_timeout: float | None = None,
) -> str:
    return _opencode_reply(
        config,
        prefix + text,
        timeout=timeout,
        total_timeout=total_timeout,
    )


# --- Operation log + screen state (2026-12-30, user request) ---------------
# The client streams operation events (tab switches, checks, chat sends...)
# and periodic screen snapshots so agents can always see what the user is
# looking at. Data stays on the tailnet host only. Retention is bounded:
# at most ACTIVITY_LOG_MAX_EVENTS events and ACTIVITY_LOG_MAX_AGE_DAYS days,
# pruned oldest-first on append. Screen state keeps only the latest snapshot
# per device (bounded device count).

ACTIVITY_LOG_MAX_EVENTS = 5000
ACTIVITY_LOG_MAX_AGE_DAYS = 14
ACTIVITY_BATCH_MAX = 100
SCREEN_STATE_MAX_DEVICES = 8
_SCREEN_ITEMS_MAX = 30
_TEXT_MAX = 300


def _clip(value: Any, limit: int = _TEXT_MAX) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _sanitize_device(raw: Any) -> dict[str, Any]:
    device = raw if isinstance(raw, dict) else {}
    viewport = device.get("viewport") if isinstance(device.get("viewport"), dict) else {}
    return {
        "id": _clip(device.get("id"), 64),
        "label": _clip(device.get("label"), 80),
        "viewport": {
            "w": viewport.get("w") if isinstance(viewport.get("w"), int) else None,
            "h": viewport.get("h") if isinstance(viewport.get("h"), int) else None,
        },
    }


def _sanitize_detail(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    detail: dict[str, Any] = {}
    for key, value in list(raw.items())[:12]:
        if not isinstance(key, str):
            continue
        if isinstance(value, bool) or isinstance(value, (int, float)):
            detail[key[:40]] = value
        elif isinstance(value, str):
            detail[key[:40]] = _clip(value)
    return detail


def _sanitize_event(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    event_type = _clip(raw.get("type"), 40)
    if not event_type:
        return None
    return {
        "type": event_type,
        "at": _clip(raw.get("at"), 40) or iso_now(),
        "received_at": iso_now(),
        "tab": _clip(raw.get("tab"), 40),
        "device": _sanitize_device(raw.get("device")),
        "detail": _sanitize_detail(raw.get("detail")),
    }


def _load_activity_events(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError):
        return []
    events: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


def _prune_activity(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc).timestamp() - ACTIVITY_LOG_MAX_AGE_DAYS * 86400
    kept: list[dict[str, Any]] = []
    for event in events:
        stamp = event.get("received_at") or event.get("at") or ""
        try:
            moment = datetime.fromisoformat(str(stamp)).timestamp()
        except ValueError:
            moment = cutoff + 1  # unparseable stamps are kept until count cap
        if moment >= cutoff:
            kept.append(event)
    return kept[-ACTIVITY_LOG_MAX_EVENTS:]


# Verification/diagnostic traffic must never land in the production log:
# the sidebar agent reads it as the user's real activity.
NON_PRODUCTION_DEVICE_PREFIXES = ("verify-", "diag")


def _is_non_production_device(device: Any) -> bool:
    if not isinstance(device, dict):
        return False
    device_id = str(device.get("id") or "")
    return device_id.startswith(NON_PRODUCTION_DEVICE_PREFIXES)


def append_activity(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    raw_events = payload.get("events")
    if not isinstance(raw_events, list) or not raw_events:
        raise BadRequestError(400, "events array is required")
    if len(raw_events) > ACTIVITY_BATCH_MAX:
        raise BadRequestError(400, f"events batch too large (max {ACTIVITY_BATCH_MAX})")
    events = [
        e
        for e in (_sanitize_event(raw) for raw in raw_events)
        if e is not None and not _is_non_production_device(e.get("device"))
    ]
    if not events:
        return {"ok": True, "accepted": 0, "stored": len(recent_activity(config, 500))}
    with lock:
        existing = _load_activity_events(config.activity_log_path)
        merged = _prune_activity(existing + events)
        _atomic_write_text(
            config.activity_log_path,
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in merged),
        )
    return {"ok": True, "accepted": len(events), "stored": len(merged)}


CLASSIFIER_AUDIT_LABELS = {"timer", "alarm", "stopwatch", "time", "date",
                           "battery", "flashlight", "other"}
CLASSIFIER_AUDIT_BATCH_MAX = 500
CLASSIFIER_AUDIT_RETENTION_MS = 90 * 24 * 60 * 60 * 1000
CLASSIFIER_AUDIT_MAX_STORED = 5000


def _sanitize_classifier_audit_record(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    rid = raw.get("requestId")
    text = raw.get("text")
    label = raw.get("classifierLabel")
    conf = raw.get("confidence")
    uttered = raw.get("utteredAtEpochMs")
    if not isinstance(rid, str) or not rid.strip() or len(rid) > 128:
        return None
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        return None
    if label not in CLASSIFIER_AUDIT_LABELS:
        return None
    if not isinstance(conf, (int, float)) or isinstance(conf, bool) \
            or not math.isfinite(conf) or not 0.0 <= conf <= 1.0:
        return None
    if not isinstance(uttered, int) or isinstance(uttered, bool) or uttered <= 0:
        return None
    executed = raw.get("executedAction")
    if executed is not None and executed not in CLASSIFIER_AUDIT_LABELS:
        return None
    source = raw.get("source")
    return {
        "requestId": rid.strip(),
        "source": source if isinstance(source, str) and len(source) <= 32 else "watch",
        "text": text,
        "classifierLabel": label,
        "confidence": float(conf),
        "executedAction": executed,
        "utteredAtEpochMs": uttered,
        "followupWithin60s": raw.get("followupWithin60s") is True,
    }


def append_classifier_audit(
    config: Config, lock: threading.Lock, payload: dict[str, Any],
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Store classifier audit records (#346). Private data area only;
    utterance text never reaches the server log (counts only)."""
    raw_records = payload.get("records")
    if not isinstance(raw_records, list) or not raw_records:
        raise BadRequestError(400, "records array is required")
    if len(raw_records) > CLASSIFIER_AUDIT_BATCH_MAX:
        raise BadRequestError(400, "records batch too large")
    records = [r for r in (_sanitize_classifier_audit_record(x) for x in raw_records)
               if r is not None]
    now = now_ms if now_ms is not None else int(datetime.now(JST).timestamp() * 1000)
    with lock:
        existing: list[dict[str, Any]] = []
        path = config.classifier_audit_path
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and isinstance(item.get("requestId"), str):
                    existing.append(item)
        seen = {r["requestId"] for r in existing}
        fresh = []
        for r in records:
            if r["requestId"] in seen:
                continue
            seen.add(r["requestId"])
            fresh.append(r)
        merged = [r for r in existing + fresh
                  if now - int(r.get("utteredAtEpochMs") or 0)
                  < CLASSIFIER_AUDIT_RETENTION_MS]
        merged = merged[-CLASSIFIER_AUDIT_MAX_STORED:]
        _atomic_write_text(
            path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged))
    print(f"classifier-audit accepted={len(fresh)} stored={len(merged)}", flush=True)
    return {"ok": True, "accepted": len(fresh), "stored": len(merged)}


# --- Watch Assistant version reach proof (#298) -----------------------------
# Devices report {device, versionName, versionCode, trigger,
# reportedAtEpochMs} on every update check and right after an update is
# applied. Only the latest report per device plus a capped history are
# kept, so "did the distributed build reach the device" is answerable
# without inferring from download counts. No secrets/utterances here.

WATCH_ASSISTANT_DEVICES = {"phone", "wear"}
WATCH_ASSISTANT_TRIGGERS = {
    "launch", "service", "periodic_worker", "package_replaced",
    "boot", "manual", "other",
}
WATCH_ASSISTANT_VERSION_RE = re.compile(
    r"^v?[0-9]+(\.[0-9]+){0,3}(-[A-Za-z0-9.]+)?$"
)
WATCH_ASSISTANT_HISTORY_MAX = 100


def _sanitize_watch_assistant_version(
    payload: dict[str, Any], now_ms: int
) -> dict[str, Any] | None:
    device = payload.get("device")
    version_name = payload.get("versionName")
    version_code = payload.get("versionCode")
    trigger = payload.get("trigger")
    reported_at = payload.get("reportedAtEpochMs")
    if device not in WATCH_ASSISTANT_DEVICES:
        return None
    if not isinstance(version_name, str) or len(version_name) > 32 \
            or not WATCH_ASSISTANT_VERSION_RE.match(version_name):
        return None
    if not isinstance(version_code, int) or isinstance(version_code, bool) \
            or not 0 <= version_code <= 2_100_000_000:
        return None
    if not isinstance(reported_at, int) or isinstance(reported_at, bool) \
            or reported_at <= 0:
        return None
    return {
        "device": device,
        "versionName": version_name,
        "versionCode": version_code,
        "trigger": trigger if trigger in WATCH_ASSISTANT_TRIGGERS else "other",
        "reportedAtEpochMs": reported_at,
        "receivedAtEpochMs": now_ms,
    }


def _load_watch_assistant_versions(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"devices": {}, "history": []}
    if not isinstance(data, dict):
        return {"devices": {}, "history": []}
    devices = data.get("devices")
    history = data.get("history")
    return {
        "devices": devices if isinstance(devices, dict) else {},
        "history": history if isinstance(history, list) else [],
    }


def record_watch_assistant_version(
    config: Config, lock: threading.Lock, payload: dict[str, Any],
    now_ms: int | None = None,
) -> dict[str, Any]:
    now = now_ms if now_ms is not None else int(
        datetime.now(JST).timestamp() * 1000)
    record = _sanitize_watch_assistant_version(payload, now)
    if record is None:
        raise BadRequestError(400, "invalid version report")
    with lock:
        state = _load_watch_assistant_versions(
            config.watch_assistant_versions_path)
        state["devices"][record["device"]] = record
        state["history"] = (state["history"] + [record])[
            -WATCH_ASSISTANT_HISTORY_MAX:]
        _atomic_write_text(
            config.watch_assistant_versions_path,
            json.dumps(state, ensure_ascii=False) + "\n",
        )
    print(
        f"watch-assistant-version device={record['device']} "
        f"version={record['versionName']} trigger={record['trigger']}",
        flush=True,
    )
    return {"ok": True, "device": record["device"],
            "versionName": record["versionName"]}


def watch_assistant_versions(config: Config) -> dict[str, Any]:
    state = _load_watch_assistant_versions(config.watch_assistant_versions_path)
    return {"ok": True, "devices": state["devices"]}


def recent_activity(config: Config, limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 500))
    events = [
        e
        for e in _load_activity_events(config.activity_log_path)
        if not _is_non_production_device(e.get("device"))
    ]
    return events[-limit:]


def _sanitize_screen_state(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    items: list[dict[str, Any]] = []
    raw_items = raw.get("visible_items")
    if isinstance(raw_items, list):
        for entry in raw_items[:_SCREEN_ITEMS_MAX]:
            if not isinstance(entry, dict):
                continue
            title = _clip(entry.get("title"), 200)
            if not title:
                continue
            items.append(
                {"title": title, "status": _clip(entry.get("status"), 60)}
            )
    open_details = []
    if isinstance(raw.get("open_details"), list):
        open_details = [
            _clip(v, 200) for v in raw["open_details"][:10] if _clip(v, 200)
        ]
    counts = {}
    if isinstance(raw.get("counts"), dict):
        for key, value in list(raw["counts"].items())[:10]:
            if isinstance(key, str) and isinstance(value, int):
                counts[key[:40]] = value
    return {
        "at": _clip(raw.get("at"), 40) or iso_now(),
        "received_at": iso_now(),
        "tab": _clip(raw.get("tab"), 40),
        "tab_label": _clip(raw.get("tab_label"), 80),
        "device": _sanitize_device(raw.get("device")),
        "visible_items": items,
        "open_details": open_details,
        "counts": counts,
        "chat_open": raw.get("chat_open") is True,
        "scroll_y": raw.get("scroll_y") if isinstance(raw.get("scroll_y"), int) else None,
    }


def _load_screen_states(path: Path) -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


def save_screen_state(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    snapshot = _sanitize_screen_state(payload.get("screen_state", payload))
    if snapshot is not None and _is_non_production_device(snapshot.get("device")):
        return {"ok": True, "ignored": True}
    if snapshot is None:
        raise BadRequestError(400, "screen_state object is required")
    device_id = snapshot["device"]["id"] or "unknown"
    with lock:
        states = _load_screen_states(config.screen_state_path)
        states[device_id] = snapshot
        # Keep only the most recently updated devices.
        ordered = sorted(
            states.items(), key=lambda kv: kv[1].get("received_at", ""), reverse=True
        )[:SCREEN_STATE_MAX_DEVICES]
        states = dict(ordered)
        _atomic_write_text(
            config.screen_state_path,
            json.dumps(states, ensure_ascii=False, indent=2) + "\n",
        )
    return {"ok": True, "device": device_id}


def latest_screen_state(config: Config) -> dict[str, Any] | None:
    states = {
        k: v
        for k, v in _load_screen_states(config.screen_state_path).items()
        if not _is_non_production_device(v.get("device"))
    }
    if not states:
        return None
    return max(states.values(), key=lambda s: s.get("received_at", ""))


def screen_state_summary(snapshot: dict[str, Any] | None) -> str:
    """Compact text form agents can read at a glance."""
    if not snapshot:
        return ""
    lines = [
        f"表示中タブ: {snapshot.get('tab_label') or snapshot.get('tab') or '不明'}"
        f"（端末: {snapshot['device'].get('label') or '不明'}、"
        f"{jst_label(snapshot.get('at') or snapshot.get('received_at'))} 時点）"
    ]
    counts = snapshot.get("counts") or {}
    if counts:
        lines.append(
            "件数: " + " / ".join(f"{k} {v}" for k, v in counts.items())
        )
    items = snapshot.get("visible_items") or []
    if items:
        lines.append("見えている項目:")
        for item in items[:15]:
            status = f"（{item['status']}）" if item.get("status") else ""
            lines.append(f"- {item['title']}{status}")
        if len(items) > 15:
            lines.append(f"- …他 {len(items) - 15} 件")
    open_details = snapshot.get("open_details") or []
    if open_details:
        lines.append("開いている詳細: " + " / ".join(open_details))
    age = _age_minutes(snapshot.get("received_at") or snapshot.get("at"))
    if age is not None and age >= 10:
        lines.append(
            f"（注意：この画面状態は約{int(age)}分前のもので、"
            "今見ている画面と違う可能性があります）"
        )
    return "\n".join(lines)


def now_jst_text() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")


def _age_minutes(stamp: Any) -> float | None:
    moment = _parse_stamp(stamp)
    if moment is None:
        return None
    return (datetime.now(timezone.utc) - moment.astimezone(timezone.utc)).total_seconds() / 60


def activity_summary(events: list[dict[str, Any]]) -> str:
    lines = []
    for event in events[-10:]:
        detail = event.get("detail") or {}
        hint = detail.get("title") or detail.get("label") or detail.get("to") or ""
        suffix = f" {hint}" if hint else ""
        lines.append(
            f"- {jst_label(event.get('at') or event.get('received_at'))} "
            f"{event.get('type', '')}（タブ: {event.get('tab') or '-'}）{suffix}"
        )
    if events:
        age = _age_minutes(events[-1].get("received_at") or events[-1].get("at"))
        if age is not None and age >= 10:
            lines.append(
                f"（注意：最終の操作記録は約{int(age)}分前です。"
                "最近の操作が記録されていない可能性があります）"
            )
    return "\n".join(lines)


def context_payload(config: Config, limit: int = 50) -> dict[str, Any]:
    snapshot = latest_screen_state(config)
    events = recent_activity(config, limit)
    return {
        "now": iso_now(),
        "now_jst": jst_label(iso_now()),
        "screen_state": snapshot,
        "screen_state_summary": screen_state_summary(snapshot),
        "recent_activity": events,
        "recent_activity_summary": activity_summary(events),
    }


# --- Resident agent: displayed-data summary + small UI edits ---------------
# The sidebar agent answers app-closed questions itself, so every chat
# message carries a capped summary of what the app is displaying. The cap
# keeps the per-message cost small (the 15KB injection of 2026-12-30 made
# replies take ~25s; this summary is ~1-3KB).
STATE_SUMMARY_MAX_CHARS = 3000


def state_summary(config: Config) -> str:
    try:
        state = build_state(config)
    except Exception:  # noqa: BLE001 - summary is best-effort context
        return ""
    lines: list[str] = []
    sources = state.get("sources") or {}
    freshness = []
    for key, label in (("waiting", "対応待ち台帳"), ("status", "運用データ"), ("manga", "本棚")):
        age = (sources.get(key) or {}).get("age_minutes")
        if isinstance(age, int):
            freshness.append(f"{label}は{age}分前の時点")
    if freshness:
        lines.append("データ鮮度: " + "、".join(freshness))
    waiting = [w for w in state.get("waiting", []) if not w.get("checked")]
    lines.append(f"要対応（未チェック）{len(waiting)}件:")
    for item in waiting[:15]:
        due = f"（期限 {item['due']}）" if item.get("due") else ""
        lines.append(f"- {item.get('title', '')}{due}")
    if len(waiting) > 15:
        lines.append(f"- …他 {len(waiting) - 15} 件")
    overnight = state.get("overnight") or {}
    for key, label in (("approval", "承諾待ち"), ("failed", "止まっているもの"), ("done", "直近48時間の完了")):
        items = overnight.get(key) or []
        if items:
            lines.append(f"{label} {len(items)}件: " + " / ".join(i.get("title", "") for i in items[:8]))
    manga = [m for m in state.get("manga", []) if not m.get("checked")]
    if manga:
        lines.append(f"本棚の未読 {len(manga)}件: " + " / ".join(m.get("title", "") for m in manga[:10]))
    read_summary = state.get("manga_read") or {}
    favorites = read_summary.get("favorites") or []
    if favorites:
        lines.append("マンガ既読位置（ホーム側が正、走査は補完）:")
        for fav in favorites[:25]:
            if fav.get("identified"):
                src = {"home": "ホーム", "declared": "申告",
                       "scan": "走査で特定"}.get(fav.get("position_source"), "")
                lines.append(f"- {fav['series']}: {fav['position_episode']}まで（{src}）")
            else:
                lines.append(f"- {fav['series']}: 未特定（本人の申告待ち）")
    ops = state.get("ops") or []
    stuck = [o for o in ops if o.get("status") in ("stuck", "decision_needed")]
    lines.append(f"状態画面は全{len(ops)}件（うち要判断・停止 {len(stuck)}件）")
    live = state.get("live_edit") or {}
    if live.get("dirty"):
        lines.append("本番未反映の変更: " + "、".join(live.get("files") or []))
    for warning in (state.get("warnings") or [])[:3]:
        lines.append(f"警告: {warning}")
    text = "\n".join(lines)
    return text[:STATE_SUMMARY_MAX_CHARS]


# --- Sidebar agent action log (2026-12-31, user request) -------------------
# The resident sidebar agent now answers and edits on its own; Muse must be
# able to watch everything it did so the two stay in sync and the user can
# move from the PWA into the Muse app without losing context. Every agent
# action (self answer, dispatch to Muse, fallback, edit start/done/failed)
# is appended here with a monotonic seq. Muse polls
# GET /api/agent-events?since=<seq> and advances its cursor to next_cursor:
# no misses, no duplicates. If pruning dropped events past the cursor, the
# response says gap=true instead of silently skipping. Retention is bounded
# by count only, so seq never resets while any event remains.

AGENT_EVENTS_MAX = 5000
AGENT_EVENTS_DEFAULT_LIMIT = 100
AGENT_EVENTS_MAX_LIMIT = 500
_AGENT_TEXT_MAX = 1000
_AGENT_REPLY_MAX = 2000

AGENT_EVENT_LABELS = {
    "self_answer": "自己回答",
    "dispatch": "Museへディスパッチ",
    "fallback": "フォールバックでMuseへ",
    "dispatch_failed": "Museへの投げ込み失敗",
    "edit_started": "UI編集開始",
    "edit_completed": "UI編集完了",
    "edit_failed": "UI編集失敗（Museへ）",
    "action": "端末アクション",
    "decision_shadow": "Decision判定影試行",
}


def _load_agent_events(path: Path) -> list[dict[str, Any]]:
    return _load_activity_events(path)  # same JSONL shape


def record_agent_event(
    config: Config,
    lock: threading.Lock,
    event_type: str,
    *,
    source: str = "unified-pwa",
    user_text: str = "",
    reply: str = "",
    detail: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Append one sidebar-agent action. Never breaks the chat path."""
    try:
        with lock, _file_lock(config.agent_events_path):
            events = _load_agent_events(config.agent_events_path)
            last_seq = 0
            for event in events:
                seq = event.get("seq")
                if isinstance(seq, int) and seq > last_seq:
                    last_seq = seq
            entry: dict[str, Any] = {
                "seq": last_seq + 1,
                "id": uuid.uuid4().hex[:12],
                "at": iso_now(),
                "type": event_type,
                "source": source,
                "user_text": user_text.strip()[:_AGENT_TEXT_MAX],
                "reply": reply.strip()[:_AGENT_REPLY_MAX],
                "detail": detail or {},
            }
            events = (events + [entry])[-AGENT_EVENTS_MAX:]
            _atomic_write_text(
                config.agent_events_path,
                "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events),
            )
            return entry
    except Exception:  # noqa: BLE001 - monitoring must not break chat
        return None


def agent_event_summary(events: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for event in events:
        label = AGENT_EVENT_LABELS.get(str(event.get("type")), str(event.get("type")))
        stamp = jst_label(event.get("at"))[11:16]  # HH:MM JST
        user_text = str(event.get("user_text") or "").replace("\n", " ")[:120]
        reply = str(event.get("reply") or "").replace("\n", " ")[:200]
        line = f"- #{event.get('seq')} {stamp} [{label}] 本人: {user_text}"
        if reply:
            line += f" / エージェント: {reply}"
        detail = event.get("detail") if isinstance(event.get("detail"), dict) else {}
        extras = [
            f"{key}={detail[key]}"
            for key in ("queue_id", "job_id", "files", "failure", "elapsed_ms")
            if detail.get(key) not in (None, "", [])
        ]
        if extras:
            line += " (" + ", ".join(extras) + ")"
        lines.append(line)
    return "\n".join(lines)


def agent_events_since(
    config: Config, since: int = 0, limit: int = AGENT_EVENTS_DEFAULT_LIMIT
) -> dict[str, Any]:
    """Cursor-based diff: events with seq > since, oldest first.

    next_cursor is the seq to pass as `since` next time. gap=true means
    pruning already dropped events between the cursor and the oldest kept
    event, so the caller knows its record has a hole.
    """
    since = max(0, since)
    limit = max(1, min(limit, AGENT_EVENTS_MAX_LIMIT))
    events = [
        e for e in _load_agent_events(config.agent_events_path)
        if isinstance(e.get("seq"), int)
    ]
    events.sort(key=lambda e: e["seq"])
    latest_seq = events[-1]["seq"] if events else 0
    oldest_seq = events[0]["seq"] if events else 0
    gap = bool(events) and since > 0 and since < oldest_seq - 1
    fresh = [e for e in events if e["seq"] > since]
    page = fresh[:limit]
    return {
        "events": page,
        "summary": agent_event_summary(page),
        "next_cursor": page[-1]["seq"] if page else max(since, latest_seq),
        "latest_seq": latest_seq,
        "oldest_seq": oldest_seq,
        "has_more": len(fresh) > len(page),
        "gap": gap,
    }


# Small UI edits the resident agent performs itself. Scope is hard-limited
# to frontend/src/: anything else the edit session touches is reverted, a
# failed build reverts the edit, and failure falls back to Muse dispatch.
# Edits land as live edits (no commit/push); formalization stays with the
# owning thread's PR flow.
EDIT_ALLOWED_PREFIX = "apps/unified-pwa/frontend/src/"
_edit_jobs: dict[str, dict[str, Any]] = {}
_edit_jobs_lock = threading.Lock()
_edit_run_lock = threading.Lock()  # serialize edits; one at a time


def _git_status_paths(repo_dir: Path) -> dict[str, str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_dir), "status", "--porcelain"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    paths: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if len(line) > 3:
            paths[line[3:].strip()] = line[:2]
    return paths


def _revert_paths(repo_dir: Path, paths: list[str], untracked: set[str]) -> None:
    tracked = [p for p in paths if p not in untracked]
    if tracked:
        subprocess.run(
            ["git", "-C", str(repo_dir), "checkout", "--", *tracked],
            capture_output=True, text=True, timeout=30, check=False,
        )
    for path in paths:
        if path in untracked:
            target = repo_dir / path
            try:
                if target.is_file():
                    target.unlink()
            except OSError:
                pass


def _run_edit_job(
    config: Config,
    lock: threading.Lock,
    job_id: str,
    user_text: str,
    instruction: str,
    screen_state: dict[str, Any] | None,
) -> None:
    app_dir = config.repo_dir / "apps" / "unified-pwa"
    if not app_dir.is_dir():
        app_dir = APP_DIR
    failure: str | None = None
    changed: list[str] = []
    summary = ""
    with _edit_run_lock:
        before = _git_status_paths(config.repo_dir)
        try:
            summary = _opencode_reply(
                config,
                "あなたは統合PWA「Museホーム」の常駐エージェントで、いま見た目の"
                "小さな変更を本番フロントに直接反映します。\n"
                f"作業ディレクトリは {app_dir} です。編集してよいのは frontend/src/ 配下だけです。"
                "server.py、データ、設定、リポジトリの他所は触らないこと。"
                "コミット・push・ビルドはしないこと（サーバーが行います）。"
                "変更は最小限にし、既存のデザイン（Material UI）に合わせること。\n"
                f"本人の指示: {user_text}\n変更内容: {instruction}\n"
                "終わったら、何をどう変えたかを1〜2文で報告してください。",
                directory=str(app_dir),
                timeout=config.edit_timeout,
                title="unified-pwa resident edit",
            )
        except Exception as exc:  # noqa: BLE001 - fall back to Muse below
            failure = f"編集エージェントが応答しませんでした（{type(exc).__name__}）"
        after = _git_status_paths(config.repo_dir)
        touched = [p for p in after if before.get(p) != after[p]]
        untracked = {p for p in touched if after[p] == "??"}
        out_of_scope = [p for p in touched if not p.startswith(EDIT_ALLOWED_PREFIX)]
        if out_of_scope:
            _revert_paths(config.repo_dir, out_of_scope, untracked)
        changed = [p for p in touched if p.startswith(EDIT_ALLOWED_PREFIX)]
        if failure is None and not changed:
            failure = "編集が反映されませんでした（変更なし）"
        if failure is None:
            try:
                build = subprocess.run(
                    ["bash", "deploy/build-frontend.sh", "--fast"],
                    cwd=str(app_dir), capture_output=True, text=True,
                    timeout=300, check=False,
                )
                if build.returncode != 0:
                    failure = "ビルドに失敗しました"
            except (OSError, subprocess.TimeoutExpired):
                failure = "ビルドを実行できませんでした"
        if failure is not None and changed:
            _revert_paths(config.repo_dir, changed, untracked)
            changed = []
    with _edit_jobs_lock:
        _edit_jobs.pop(job_id, None)
    if failure is None:
        _append_chat_log(
            config, lock, "assistant",
            f"直しました。{summary.strip()[:300]}",
        )
        record_agent_event(
            config, lock, "edit_completed",
            user_text=user_text, reply=summary.strip(),
            detail={"job_id": job_id, "instruction": instruction[:500],
                    "files": [p.removeprefix("apps/unified-pwa/") for p in changed]},
        )
    else:
        _append_chat_log(
            config, lock, "system",
            "ここでは直せなかったため、Museに確認しています。返答はここに出ます。",
        )
        item = _enqueue_muse(
            config, lock,
            f"{user_text}\n（サイドバーエージェントのアプリ内修正が失敗: {failure}。"
            f"編集指示: {instruction}）",
            screen_state=screen_state,
        )
        record_agent_event(
            config, lock, "edit_failed",
            user_text=user_text,
            detail={"job_id": job_id, "instruction": instruction[:500],
                    "failure": failure, "queue_id": item["id"]},
        )


def _start_edit_job(
    config: Config,
    lock: threading.Lock,
    user_text: str,
    instruction: str,
    screen_state: dict[str, Any] | None,
) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    with _edit_jobs_lock:
        _edit_jobs[job_id] = {"id": job_id, "created_at": iso_now()}
    interim = "直しています。終わったらここに出ます。"
    _append_chat_log(config, lock, "system", interim)
    record_agent_event(
        config, lock, "edit_started",
        user_text=user_text, reply=interim,
        detail={"job_id": job_id, "instruction": instruction[:500]},
    )
    thread = threading.Thread(
        target=_run_edit_job,
        args=(config, lock, job_id, user_text, instruction, screen_state),
        daemon=True,
    )
    thread.start()
    return {"reply": interim, "dispatched": False, "editing": True, "job_id": job_id}


def edit_pending() -> dict[str, Any]:
    with _edit_jobs_lock:
        jobs = list(_edit_jobs.values())
    created = [str(j.get("created_at")) for j in jobs if j.get("created_at")]
    return {
        "count": len(jobs),
        "oldest_created_at": min(created) if created else None,
    }


def _dispatch_to_muse(
    config: Config,
    lock: threading.Lock,
    text: str,
    interim: str,
    screen_state: dict[str, Any] | None = None,
    event_type: str = "dispatch",
    failure: str = "",
    handoff_note: str = "",
    source: str = "unified-pwa",
    elapsed_ms: int | None = None,
    extra_detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    canonical = _canonical_source(source) or "unified-pwa"
    try:
        item = _enqueue_muse(
            config,
            lock,
            text,
            screen_state=screen_state,
            handoff_note=handoff_note,
            source=canonical,
        )
    except Exception as exc:  # noqa: BLE001 - never lose the request or its record
        failure_name = type(exc).__name__
        message = (
            "Museへ送れませんでした。"
            "内容は記録に残しています。"
        )
        extra: dict[str, Any] = {
            "source": canonical,
            "event": "dispatch_failed",
            "failure": failure_name,
        }
        if elapsed_ms is not None:
            extra["elapsed_ms"] = elapsed_ms
        _append_chat_log(config, lock, "system", message, extra=extra)
        detail: dict[str, Any] = {"failure": failure_name}
        if elapsed_ms is not None:
            detail["elapsed_ms"] = elapsed_ms
        if extra_detail:
            detail.update(extra_detail)
        record_agent_event(
            config, lock, "dispatch_failed",
            source=canonical, user_text=text, reply=message, detail=detail,
        )
        return {
            "reply": message,
            "dispatched": False,
            "error": message,
            "failure": failure_name,
            "queue_id": None,
        }
    extra = {
        "source": canonical,
        "event": event_type,
        "queue_id": item["id"],
    }
    if failure:
        extra["failure"] = failure
    if elapsed_ms is not None:
        extra["elapsed_ms"] = elapsed_ms
    _append_chat_log(config, lock, "system", interim, extra=extra)
    detail = {"queue_id": item["id"]}
    if failure:
        detail["failure"] = failure
    if elapsed_ms is not None:
        detail["elapsed_ms"] = elapsed_ms
    if extra_detail:
        detail.update(extra_detail)
    record_agent_event(
        config, lock, event_type,
        source=canonical, user_text=text, reply=interim, detail=detail,
    )
    return {"reply": interim, "dispatched": True, "queue_id": item["id"]}


def _effective_decision_mode(config: Config) -> str:
    if not (config.decision_service_url or "").strip():
        return "off"
    mode = (config.decision_mode or "off").strip().lower()
    return mode if mode in VALID_DECISION_MODES else "off"


def _build_action_from_decision_choice(
    choice: str, text: str
) -> dict[str, Any] | None:
    if choice == "set_timer":
        seconds = parse_duration_seconds(text)
        if seconds is None:
            return None
        return {"type": "set_timer", "seconds": seconds}
    if choice == "set_alarm":
        alarm = parse_alarm_time(text)
        if alarm is None:
            return None
        return {"type": "set_alarm", "hour": alarm[0], "minute": alarm[1]}
    if choice.startswith("stopwatch_"):
        cmd = choice.removeprefix("stopwatch_")
        if cmd in ("start", "stop", "resume", "reset", "status"):
            return {"type": "stopwatch", "command": cmd}
        return None
    if choice in ("query_time", "query_date", "query_battery", "open_flashlight"):
        return {"type": choice}
    return None


def _voice_fallback_to_muse(
    config: Config,
    lock: threading.Lock,
    source: str,
    text: str,
    started: float,
    failure: str,
    *,
    interim: str | None = None,
    event_type: str = "fallback",
    extra_detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    elapsed_ms = int((time.monotonic() - started) * 1000)
    ack = interim if interim is not None else FALLBACK_INTERIM_BY_SOURCE[source]
    result = _dispatch_to_muse(
        config,
        lock,
        text,
        ack,
        screen_state=None,
        event_type=event_type,
        failure=failure,
        source=source,
        elapsed_ms=elapsed_ms,
        extra_detail=extra_detail,
    )
    if result.get("dispatched"):
        _log_chat_event(
            source, event_type, elapsed_ms,
            queue_id=result.get("queue_id"),
            failure=failure or None,
            text_len=len(text),
        )
    else:
        _log_chat_event(
            source, "dispatch_failed", elapsed_ms,
            failure=result.get("failure") or failure,
            text_len=len(text),
        )
    return result


def _handle_voice_decision_enforce(
    config: Config,
    lock: threading.Lock,
    source: str,
    text: str,
    context_text: str,
    started: float,
) -> dict[str, Any]:
    budget = _source_chat_budget(source) or WATCH_CHAT_TIMEOUT
    remaining_for_decision = budget - (time.monotonic() - started)
    if remaining_for_decision <= 0:
        return _voice_fallback_to_muse(
            config, lock, source, text, started, "decision_timeout"
        )
    decision_timeout = min(config.decision_timeout, remaining_for_decision)
    try:
        decision = _call_decision_service(config, text, timeout=decision_timeout)
    except Exception as exc:  # noqa: BLE001 - never fallback to LLM silently
        return _voice_fallback_to_muse(
            config, lock, source, text, started, _classify_decision_failure(exc)
        )

    choice = decision["choice"]
    confidence = decision["confidence"]
    decision_meta = {
        "choice": choice,
        "confidence": confidence,
        "elapsed_ms": decision.get("elapsed_ms", 0),
    }
    threshold = config.decision_threshold
    if not (math.isfinite(threshold) and 0.0 <= threshold <= 1.0):
        threshold = DEFAULT_DECISION_THRESHOLD
    if confidence < threshold:
        return _voice_fallback_to_muse(
            config,
            lock,
            source,
            text,
            started,
            "decision_low_confidence",
            extra_detail={"decision": decision_meta},
        )

    if choice == "other":
        if source == "watch":
            return _voice_fallback_to_muse(
                config,
                lock,
                source,
                text,
                started,
                "",
                interim=DISPATCH_INTERIM_BY_SOURCE["watch"],
                event_type="dispatch",
                extra_detail={"decision": decision_meta},
            )
        # earbuds: call fast chat model with remaining budget using chat-only prefix
        remaining = budget - (time.monotonic() - started)
        if remaining <= 0:
            return _voice_fallback_to_muse(
                config,
                lock,
                source,
                text,
                started,
                "TimeoutError",
                extra_detail={"decision": decision_meta},
            )
        try:
            reply = _fast_chat_reply(
                config,
                EARBUDS_CHAT_ONLY_PREFIX + context_text,
                text,
                timeout=remaining,
                total_timeout=remaining,
            )
        except Exception as exc:  # noqa: BLE001
            return _voice_fallback_to_muse(
                config,
                lock,
                source,
                text,
                started,
                type(exc).__name__,
                extra_detail={"decision": decision_meta},
            )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        stripped = reply.lstrip()
        if stripped.startswith(DISPATCH_MARKER):
            handoff_note = stripped[len(DISPATCH_MARKER):].strip()
            result = _dispatch_to_muse(
                config,
                lock,
                text,
                DISPATCH_INTERIM_BY_SOURCE[source],
                screen_state=None,
                handoff_note=handoff_note,
                event_type="dispatch",
                source=source,
                elapsed_ms=elapsed_ms,
                extra_detail={"decision": decision_meta},
            )
            if result.get("dispatched"):
                _log_chat_event(
                    source, "dispatch", elapsed_ms,
                    queue_id=result.get("queue_id"), text_len=len(text),
                )
            else:
                _log_chat_event(
                    source, "dispatch_failed", elapsed_ms,
                    failure=result.get("failure"), text_len=len(text),
                )
            return result
        if stripped.startswith(EDIT_MARKER):
            handoff_note = stripped[len(EDIT_MARKER):].strip() or text
            result = _dispatch_to_muse(
                config,
                lock,
                text,
                DISPATCH_INTERIM_BY_SOURCE[source],
                screen_state=None,
                handoff_note=handoff_note,
                event_type="dispatch",
                source=source,
                elapsed_ms=elapsed_ms,
                extra_detail={"decision": decision_meta},
            )
            if result.get("dispatched"):
                _log_chat_event(
                    source, "dispatch", elapsed_ms,
                    queue_id=result.get("queue_id"), text_len=len(text),
                )
            else:
                _log_chat_event(
                    source, "dispatch_failed", elapsed_ms,
                    failure=result.get("failure"), text_len=len(text),
                )
            return result
        # Never execute action JSON returned unexpectedly under earbuds chat-only route
        action_dict, _, is_malformed = _extract_action(reply)
        if action_dict is not None or is_malformed:
            return _voice_fallback_to_muse(
                config,
                lock,
                source,
                text,
                started,
                "malformed_action",
                extra_detail={"decision": decision_meta},
            )
        _append_chat_log(
            config, lock, "assistant", reply, extra={"source": source}
        )
        record_agent_event(
            config,
            lock,
            "self_answer",
            source=source,
            user_text=text,
            reply=reply,
            detail={"elapsed_ms": elapsed_ms, "decision": decision_meta},
        )
        _log_chat_event(
            source, "self_answer", elapsed_ms, text_len=len(text)
        )
        return {"reply": reply, "dispatched": False}

    # Action choice: deterministic parameter extraction & confirmation text
    action_dict = _build_action_from_decision_choice(choice, text)
    if action_dict is None:
        return _voice_fallback_to_muse(
            config,
            lock,
            source,
            text,
            started,
            "decision_param_parse",
            extra_detail={"decision": decision_meta},
        )
    reply_text = build_deterministic_reply(choice, action_dict)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    _append_chat_log(
        config,
        lock,
        "assistant",
        reply_text,
        extra={"source": source, "action": action_dict},
    )
    record_agent_event(
        config,
        lock,
        "action",
        source=source,
        user_text=text,
        reply=reply_text,
        detail={
            "action": action_dict,
            "elapsed_ms": elapsed_ms,
            "decision": decision_meta,
        },
    )
    _log_chat_event(source, "action", elapsed_ms, text_len=len(text))
    return {"reply": reply_text, "dispatched": False, "action": action_dict}


def handle_chat(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    raw_source = payload.get("source")
    if not isinstance(raw_source, str) or not raw_source.strip():
        raise ChatError(400, "source is required")
    source = _canonical_source(raw_source)
    if source is None:
        raise ChatError(400, f"unsupported source: {raw_source.strip()}")
    prefix = SOURCE_PREFIXES[source]
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ChatError(400, "text is required")
    text = text.strip()
    started = time.monotonic()
    # The client attaches what the user is looking at right now. Persist it
    # as the latest screen state and hand a compact summary to the PWA
    # resident agent only; voice sources never carry PWA context.
    snapshot = None
    prior_chat: list[dict[str, Any]] = []
    if source == "unified-pwa":
        # Capture history before appending the current message so the
        # stateless fast agent can resolve references to the previous
        # exchange (the chat log is the record; it was not being passed).
        prior_chat = [
            entry
            for entry in _load_chat_log(config.chat_log_path)
            if (_canonical_source(entry.get("source")) or "unified-pwa")
            == "unified-pwa"
        ][-8:]
        _append_chat_log(
            config, lock, "user", text, extra={"source": source}
        )
        if isinstance(payload.get("screen_state"), dict):
            try:
                save_screen_state(config, lock, payload)
            except BadRequestError:
                pass
            snapshot = _sanitize_screen_state(payload["screen_state"])
        if snapshot is None:
            snapshot = latest_screen_state(config)
        if snapshot is not None and not _is_fresh(
            snapshot.get("received_at") or snapshot.get("at"),
            SCREEN_STATE_FRESH_MINUTES,
        ):
            snapshot = None  # stale snapshot: do not present it as "now"
    else:
        _append_chat_log(
            config, lock, "user", text, extra={"source": source}
        )
    if source == "unified-pwa":
        declarations = parse_read_declarations(config, text)
        if declarations:
            lines = []
            for decl in declarations:
                result = declare_read_position(config, lock, decl)
                lines.append(
                    f"- {result['series']}：{result['episode']}まで"
                    "読んだことにしました")
            confirm = "記録しました。\n" + "\n".join(lines) + \
                "\n本棚にも反映しています。"
            _append_chat_log(config, lock, "assistant", confirm,
                             extra={"source": source})
            record_agent_event(
                config, lock, "self_answer",
                source=source, user_text=text, reply=confirm,
                detail={"elapsed_ms": int((time.monotonic() - started) * 1000),
                        "read_declarations": declarations,
                        "deterministic": True},
            )
            return {"reply": confirm, "dispatched": False}
    if source == "unified-pwa":
        context_text = (
            f"\n【現在時刻】{jst_label(iso_now())}（Asia/Tokyo）。"
            "時刻や経過時間はこの現在時刻を使って答えてください。"
            "以下の操作ログ・画面状態の時刻は過去の記録であり、現在時刻ではない。"
            "ログが古い・無い場合は、その旨を踏まえて答えてください。\n---\n"
        )
    else:
        context_text = (
            f"\n【現在時刻】{jst_label(iso_now())}（Asia/Tokyo）。"
            "時刻や経過時間はこの現在時刻を使って答えてください。\n---\n"
        )
    if source == "unified-pwa" and prior_chat:
        role_labels = {
            "user": "本人",
            "assistant": "即時エージェント",
            "muse": "Muse",
            "system": "中継",
        }
        lines = [
            f"- {role_labels.get(str(e.get('role')), str(e.get('role')))}: "
            f"{str(e.get('text', ''))[:300]}"
            for e in prior_chat
            if isinstance(e.get("text"), str) and e["text"].strip()
        ]
        if lines:
            context_text += "\n【直近の会話】\n" + "\n".join(lines) + "\n---\n"
    if source == "unified-pwa":
        summary = state_summary(config)
        if summary:
            context_text += "\n【表示データ】\n" + summary + "\n---\n"
    if snapshot:
        context_text += (
            "\n【ユーザーが今見ている画面】\n" + screen_state_summary(snapshot) + "\n---\n"
        )
    if source == "unified-pwa":
        fresh_events = [
            e
            for e in recent_activity(config, 30)
            if _is_fresh(
                e.get("received_at") or e.get("at"), ACTIVITY_FRESH_MINUTES
            )
        ]
        recent = activity_summary(fresh_events)
        if recent:
            context_text += "\n【直近の操作】\n" + recent + "\n---\n"

    # Voice action path under Decision 1 enforce mode:
    # Classify action via Decision 1 service and apply deterministic parameters.
    # Failures, low confidence, and timeouts dispatch directly to Muse without silent LLM fallback.
    if source in ("watch", "earbuds") and _effective_decision_mode(config) == "enforce":
        return _handle_voice_decision_enforce(
            config, lock, source, text, context_text, started
        )

    budget = _source_chat_budget(source)
    try:
        if budget is None:
            reply = _fast_chat_reply(config, prefix + context_text, text)
        else:
            reply = _fast_chat_reply(
                config,
                prefix + context_text,
                text,
                timeout=budget,
                total_timeout=budget,
            )
    except Exception as exc:  # noqa: BLE001 - fall back to Muse dispatch
        elapsed_ms = int((time.monotonic() - started) * 1000)
        failure_name = type(exc).__name__
        result = _dispatch_to_muse(
            config,
            lock,
            text,
            FALLBACK_INTERIM_BY_SOURCE[source],
            screen_state=snapshot if source == "unified-pwa" else None,
            event_type="fallback",
            failure=failure_name,
            source=source,
            elapsed_ms=elapsed_ms,
        )
        if result.get("dispatched"):
            _log_chat_event(
                source, "fallback", elapsed_ms,
                queue_id=result.get("queue_id"),
                failure=failure_name,
                text_len=len(text),
            )
        else:
            _log_chat_event(
                source, "dispatch_failed", elapsed_ms,
                failure=result.get("failure") or failure_name,
                text_len=len(text),
            )
        return result
    elapsed_ms = int((time.monotonic() - started) * 1000)
    stripped = reply.lstrip()
    if source in ("watch", "earbuds"):
        action_dict, clean_reply, is_malformed = _extract_action(reply)
        if _effective_decision_mode(config) == "shadow":
            _spawn_shadow_task(config, lock, source, text, action_dict)
        if action_dict:
            _append_chat_log(
                config, lock, "assistant", clean_reply, extra={"source": source, "action": action_dict}
            )
            record_agent_event(
                config, lock, "action",
                source=source, user_text=text, reply=clean_reply,
                detail={"action": action_dict, "elapsed_ms": elapsed_ms},
            )
            _log_chat_event(source, "action", elapsed_ms, text_len=len(text))
            return {"reply": clean_reply, "dispatched": False, "action": action_dict}
        if is_malformed:
            result = _dispatch_to_muse(
                config, lock, text, FALLBACK_INTERIM_BY_SOURCE[source],
                screen_state=None,
                event_type="fallback",
                failure="malformed_action",
                source=source,
                elapsed_ms=elapsed_ms,
            )
            _log_chat_event(
                source, "fallback", elapsed_ms,
                queue_id=result.get("queue_id"),
                failure="malformed_action",
                text_len=len(text),
            )
            return result
    if source == "unified-pwa" and stripped.startswith(FAV_MARKER):
        body = stripped[len(FAV_MARKER):].strip()
        try:
            req = json.loads(body)
            if req.get("action") == "remove":
                result = remove_favorite(
                    config, lock, {"series": req.get("series")})
                confirm = f"お気に入りから外しました：{result['series']}"
            else:
                result = add_favorite(
                    config, lock,
                    {"series": req.get("series"), "site": req.get("site")})
                confirm = f"お気に入りに追加しました：{result['series']}"
                if result.get("site"):
                    confirm += f"（{result['site']}）"
        except Exception:  # noqa: BLE001 - ask again instead of dispatching
            confirm = "うまく記録できませんでした。作品名をもう一度教えてください。"
            result = {"ok": False}
        _append_chat_log(config, lock, "assistant", confirm,
                         extra={"source": source})
        record_agent_event(
            config, lock, "self_answer",
            source=source, user_text=text, reply=confirm,
            detail={"elapsed_ms": elapsed_ms, "favorite_change": result},
        )
        _log_chat_event(source, "self_answer", elapsed_ms, text_len=len(text))
        return {"reply": confirm, "dispatched": False}
    if source == "unified-pwa" and stripped.startswith(READ_MARKER):
        # User declared the latest read episode; record it as the truth
        # for that series without dispatching to Muse.
        body = stripped[len(READ_MARKER):].strip()
        try:
            declared = json.loads(body)
            result = declare_read_position(
                config, lock,
                {"series": declared.get("series"),
                 "episode": declared.get("episode")},
            )
            confirm = (
                f"記録しました。{result['series']}は"
                f"{result['episode']}まで読んだことにします。"
                "本棚にも反映しています。"
            )
        except Exception:  # noqa: BLE001 - ask again instead of dispatching
            confirm = (
                "うまく記録できませんでした。作品名と何話まで読んだかを、"
                "もう一度教えてください。"
            )
            result = {"ok": False}
        _append_chat_log(config, lock, "assistant", confirm,
                         extra={"source": source})
        record_agent_event(
            config, lock, "self_answer",
            source=source, user_text=text, reply=confirm,
            detail={"elapsed_ms": elapsed_ms, "read_declaration": result},
        )
        _log_chat_event(source, "self_answer", elapsed_ms, text_len=len(text))
        return {"reply": confirm, "dispatched": False}
    if source == "unified-pwa" and stripped.startswith(EDIT_MARKER):
        instruction = stripped[len(EDIT_MARKER):].strip() or text
        result = _start_edit_job(config, lock, text, instruction, snapshot)
        _log_chat_event(source, "edit", elapsed_ms, text_len=len(text))
        return result
    if stripped.startswith(DISPATCH_MARKER):
        # Text after the marker is a handoff note for Muse, not display
        # text; the user sees the fixed interim sentence.
        handoff_note = stripped[len(DISPATCH_MARKER):].strip()
        result = _dispatch_to_muse(
            config, lock, text, DISPATCH_INTERIM_BY_SOURCE[source],
            screen_state=snapshot if source == "unified-pwa" else None,
            handoff_note=handoff_note,
            event_type="dispatch",
            source=source,
            elapsed_ms=elapsed_ms,
        )
        if result.get("dispatched"):
            _log_chat_event(
                source, "dispatch", elapsed_ms,
                queue_id=result.get("queue_id"),
                text_len=len(text),
            )
        else:
            _log_chat_event(
                source, "dispatch_failed", elapsed_ms,
                failure=result.get("failure"),
                text_len=len(text),
            )
        return result
    if source != "unified-pwa" and stripped.startswith(EDIT_MARKER):
        # [[EDIT]] is PWA-only. Voice entries never start an edit job;
        # hand the request to Muse instead of dropping it.
        handoff_note = stripped[len(EDIT_MARKER):].strip() or text
        result = _dispatch_to_muse(
            config, lock, text, DISPATCH_INTERIM_BY_SOURCE[source],
            screen_state=None,
            handoff_note=handoff_note,
            event_type="dispatch",
            source=source,
            elapsed_ms=elapsed_ms,
        )
        if result.get("dispatched"):
            _log_chat_event(
                source, "dispatch", elapsed_ms,
                queue_id=result.get("queue_id"),
                text_len=len(text),
            )
        else:
            _log_chat_event(
                source, "dispatch_failed", elapsed_ms,
                failure=result.get("failure"),
                text_len=len(text),
            )
        return result
    _append_chat_log(
        config, lock, "assistant", reply, extra={"source": source}
    )
    record_agent_event(
        config, lock, "self_answer",
        source=source, user_text=text, reply=reply,
        detail={"elapsed_ms": elapsed_ms},
    )
    _log_chat_event(
        source, "self_answer", elapsed_ms, text_len=len(text)
    )
    return {"reply": reply, "dispatched": False}


def _entry_source(entry: dict[str, Any]) -> str:
    return _canonical_source(entry.get("source")) or "unified-pwa"


def chat_history(config: Config, source: str) -> dict[str, Any]:
    canonical = _canonical_source(source)
    if canonical is None:
        raise ChatError(400, f"unsupported source: {source}")
    messages = []
    for entry in _load_chat_log(config.chat_log_path):
        if _entry_source(entry) != canonical:
            continue
        if entry.get("role") not in ("user", "assistant", "muse", "system"):
            continue
        if not isinstance(entry.get("text"), str) or not entry["text"].strip():
            continue
        message: dict[str, Any] = {
            "role": entry.get("role"),
            "text": entry.get("text"),
            "at": entry.get("at"),
        }
        # Optional deep link to the Muse thread that owns this reply, so the
        # sidebar can offer "continue in Muse" (2026-12-30 user request).
        if isinstance(entry.get("continue_url"), str) and entry["continue_url"]:
            message["continue_url"] = entry["continue_url"]
        messages.append(message)
    # Pending Muse items drive the sidebar progress indicator: while the
    # user waits for the dispatched reply, the UI shows elapsed time instead
    # of silence (2026-12-30 user request). Filtered per source so voice
    # traffic never changes the PWA sidebar.
    pending = [
        item
        for item in _load_muse_queue(config.muse_queue_path)
        if item.get("status") == "pending"
        and _entry_source(item) == canonical
    ]
    created = [str(item.get("created_at")) for item in pending if item.get("created_at")]
    return {
        "messages": messages,
        "muse_pending": {
            "count": len(pending),
            "oldest_created_at": min(created) if created else None,
        },
        "edit_pending": edit_pending(),
    }


def _load_muse_queue(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _load_muse_queue_strict(path: Path) -> list[dict[str, Any]]:
    """Load for mutation. A corrupt queue file must never be silently
    treated as empty and then overwritten: that erases every pending
    question. Refuse the mutation and keep the file for recovery."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as exc:
        raise BadRequestError(
            500, f"muse queue file is unreadable, refusing to overwrite: {exc}"
        ) from exc
    if not isinstance(raw, list):
        raise BadRequestError(500, "muse queue file is not a list, refusing to overwrite")
    return [item for item in raw if isinstance(item, dict)]


def _save_muse_queue(path: Path, items: list[dict[str, Any]]) -> None:
    _atomic_write_text(
        path, json.dumps(items, ensure_ascii=False, indent=2) + "\n"
    )


def _enqueue_muse(
    config: Config,
    lock: threading.Lock,
    text: str,
    screen_state: dict[str, Any] | None = None,
    handoff_note: str = "",
    source: str = "unified-pwa",
) -> dict[str, Any]:
    canonical = _canonical_source(source) or "unified-pwa"
    if canonical == "unified-pwa":
        snapshot = screen_state if screen_state is not None else latest_screen_state(config)
        if snapshot is not None and not _is_fresh(
            snapshot.get("received_at") or snapshot.get("at"),
            SCREEN_STATE_FRESH_MINUTES,
        ):
            snapshot = None
        events = recent_activity(config, 30)
        screen_summary = screen_state_summary(snapshot)
        recent_summary = activity_summary(events)
    else:
        # PWA screen state / operation log never travel with voice queues.
        snapshot = None
        events = []
        screen_summary = ""
        recent_summary = ""
    item = {
        "id": uuid.uuid4().hex[:12],
        "text": text.strip(),
        "status": "pending",
        "reply": "",
        "source": canonical,
        "created_at": iso_now(),
        "answered_at": None,
        "acked": False,
        "acked_at": None,
        # Sidebar agent's handoff memo for Muse; not shown to the user.
        "handoff_note": handoff_note.strip()[:1000],
        # What the user was looking at and doing when they asked, so the
        # dispatched Muse can answer in context. Fresh data is also
        # available via GET /api/context. PWA-only (empty for voice).
        "screen_state": snapshot,
        "screen_state_summary": screen_summary,
        "recent_activity": events,
        "recent_activity_summary": recent_summary,
    }
    with lock, _file_lock(config.muse_queue_path):
        items = _load_muse_queue_strict(config.muse_queue_path)
        items.append(item)
        _save_muse_queue(config.muse_queue_path, items)
    return item


# Re-adding the same question (e.g. a hook worker recovering from a lost
# queue item) must not duplicate it in the queue or in the chat history.
QUEUE_DEDUPE_MINUTES = 30


def _recent_same_question(
    config: Config, text: str
) -> dict[str, Any] | None:
    for item in reversed(_load_muse_queue(config.muse_queue_path)):
        if str(item.get("text") or "").strip() != text:
            continue
        if _is_fresh(item.get("created_at"), QUEUE_DEDUPE_MINUTES):
            return item
        return None
    return None


def _chat_already_has_question(config: Config, text: str) -> bool:
    """True when the same user question is already in the recent chat log
    with no Muse reply after it (the re-add recovery case)."""
    seen = False
    for entry in _load_chat_log(config.chat_log_path):
        if entry.get("role") == "user" and str(entry.get("text") or "").strip() == text:
            seen = _is_fresh(entry.get("at"), QUEUE_DEDUPE_MINUTES)
        elif seen and entry.get("role") == "muse":
            seen = False
    return seen


def muse_queue_add(config: Config, lock: threading.Lock, payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise BadRequestError(400, "text is required")
    text = text.strip()
    raw_source = payload.get("source", "unified-pwa")
    source = _canonical_source(raw_source)
    if source is None:
        raise BadRequestError(400, f"unsupported source: {raw_source}")
    existing = _recent_same_question(config, text)
    if existing is not None:
        return {
            "id": existing["id"],
            "status": existing.get("status"),
            "source": _entry_source(existing),
            "deduped": True,
        }
    already_in_chat = _chat_already_has_question(config, text)
    item = _enqueue_muse(config, lock, text, source=source)
    if not already_in_chat:
        _append_chat_log(
            config, lock, "user", text, extra={"source": source}
        )
        _append_chat_log(
            config, lock, "system", DISPATCH_INTERIM_BY_SOURCE[source],
            extra={"source": source, "event": "dispatch", "queue_id": item["id"]},
        )
    record_agent_event(
        config, lock, "dispatch",
        source=source,
        user_text=text,
        detail={"queue_id": item["id"], "via": "muse-queue-api"},
    )
    return {"id": item["id"], "status": "pending", "source": source}


def muse_queue_list(config: Config, pending_only: bool = False) -> dict[str, Any]:
    items = _load_muse_queue(config.muse_queue_path)
    if pending_only:
        items = [item for item in items if item.get("status") == "pending"]
    return {"items": list(reversed(items))}


def muse_queue_item(config: Config, item_id: Any) -> dict[str, Any]:
    if not isinstance(item_id, str) or not item_id.strip():
        raise BadRequestError(400, "id is required")
    item_id = item_id.strip()
    for item in _load_muse_queue(config.muse_queue_path):
        if item.get("id") == item_id:
            reply = item.get("reply")
            return {
                "ok": True,
                "id": item_id,
                "source": _entry_source(item),
                "status": item.get("status") or "pending",
                "reply": reply if isinstance(reply, str) else "",
                "created_at": item.get("created_at"),
                "answered_at": item.get("answered_at"),
                "acked": bool(item.get("acked")),
                "acked_at": item.get("acked_at"),
            }
    raise BadRequestError(404, "queue item not found")


def muse_queue_ack(
    config: Config, lock: threading.Lock, payload: dict[str, Any]
) -> dict[str, Any]:
    item_id = payload.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise BadRequestError(400, "id is required")
    item_id = item_id.strip()
    with lock, _file_lock(config.muse_queue_path):
        items = _load_muse_queue_strict(config.muse_queue_path)
        for item in items:
            if item.get("id") != item_id:
                continue
            if item.get("status") != "answered":
                raise BadRequestError(409, "queue item is not answered yet")
            already = bool(item.get("acked"))
            if not already:
                item["acked"] = True
                item["acked_at"] = iso_now()
                _save_muse_queue(config.muse_queue_path, items)
            return {
                "ok": True,
                "id": item_id,
                "status": "answered",
                "acked": True,
                "acked_at": item.get("acked_at"),
                "already_acked": already,
            }
    raise BadRequestError(404, "queue item not found")


def muse_queue_reply(config: Config, lock: threading.Lock, payload: dict[str, Any]) -> dict[str, Any]:
    item_id = payload.get("id")
    reply = payload.get("reply")
    if not isinstance(item_id, str) or not item_id:
        raise BadRequestError(400, "id is required")
    if not isinstance(reply, str) or not reply.strip():
        raise BadRequestError(400, "reply is required")
    extra: dict[str, Any] = {}
    continue_url = payload.get("continue_url")
    # Only accept Muse's own origin for the continue link.
    if isinstance(continue_url, str) and continue_url.startswith(
        "https://muse.ai/"
    ):
        extra["continue_url"] = continue_url
    with lock, _file_lock(config.muse_queue_path):
        items = _load_muse_queue_strict(config.muse_queue_path)
        for item in items:
            if item.get("id") == item_id:
                if item.get("status") == "answered":
                    # Idempotent: a retried write-back must not duplicate
                    # the reply in the chat history.
                    return {"ok": True, "id": item_id, "status": "answered",
                            "deduped": True}
                item_source = _entry_source(item)
                item["source"] = item_source
                item["reply"] = reply
                item["status"] = "answered"
                item["answered_at"] = iso_now()
                item.setdefault("acked", False)
                item.setdefault("acked_at", None)
                if extra.get("continue_url"):
                    item["continue_url"] = extra["continue_url"]
                _save_muse_queue(config.muse_queue_path, items)
                _append_chat_log(
                    config, lock, "muse", reply,
                    extra={**extra, "source": item_source},
                )
                return {"ok": True, "id": item_id, "status": "answered",
                        "source": item_source}
        # The item is gone (lost write, manual cleanup, ...). The answer
        # must still reach the user: record it in the chat log and leave a
        # tombstone so a retry stays idempotent instead of 404ing.
        raw_source = payload.get("source", "unified-pwa")
        source = _canonical_source(raw_source)
        if source is None:
            raise BadRequestError(400, f"unsupported source: {raw_source}")
        items.append({
            "id": item_id,
            "text": "",
            "status": "answered",
            "reply": reply,
            "source": source,
            "created_at": iso_now(),
            "answered_at": iso_now(),
            "acked": False,
            "acked_at": None,
            "recovered": True,
            **({"continue_url": extra["continue_url"]} if extra else {}),
        })
        _save_muse_queue(config.muse_queue_path, items)
        _append_chat_log(
            config, lock, "muse", reply,
            extra={**extra, "source": source},
        )
        return {"ok": True, "id": item_id, "status": "answered",
                "recovered": True, "source": source}


class UnifiedServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], config: Config) -> None:
        self.config = config
        self.checks_lock = threading.Lock()
        self.queue_lock = threading.RLock()  # queue + chat log share it; reply appends log under lock
        super().__init__(server_address, UnifiedRequestHandler)


class UnifiedRequestHandler(BaseHTTPRequestHandler):
    server_version = "UnifiedPWA/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def unified_server(self) -> UnifiedServer:
        return self.server  # type: ignore[return-value]

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise BadRequestError(411, "Content-Length is required")
        try:
            length = int(raw_length)
        except ValueError:
            raise BadRequestError(400, "invalid Content-Length")
        if length <= 0:
            raise BadRequestError(400, "empty body")
        if length > MAX_BODY_BYTES:
            raise BadRequestError(413, "body too large")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BadRequestError(400, "invalid JSON body")
        if not isinstance(payload, dict):
            raise BadRequestError(400, "JSON object expected")
        return payload

    def _serve_static(self, path: str) -> None:
        public_dir = self.unified_server.config.public_dir.resolve()
        rel = path.lstrip("/")
        if rel in ("", "/"):
            rel = "index.html"
        target = (public_dir / rel).resolve()
        if target != public_dir and public_dir not in target.parents:
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            body = target.read_bytes()
        except OSError:
            self._send_json(500, {"ok": False, "error": "failed to read static file"})
            return
        content_type, _ = mimetypes.guess_type(target.name)
        if target.suffix == ".webmanifest":
            content_type = "application/manifest+json"
        elif target.suffix == ".svg":
            content_type = "image/svg+xml"
        elif target.suffix == ".js":
            content_type = "text/javascript"
        elif target.suffix == ".html":
            content_type = "text/html"
        if content_type is None:
            content_type = "application/octet-stream"
        if content_type.startswith(("text/", "application/manifest+json", "application/json", "image/svg")):
            content_type += "; charset=utf-8"
        if target.name in ("index.html", "sw.js", "manifest.webmanifest", "version.json"):
            cache = STATIC_CACHE_REVALIDATE
        elif rel.startswith("assets/"):
            cache = STATIC_CACHE_ASSETS
        else:
            cache = STATIC_CACHE_IMMUTABLE
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if path == "/healthz":
                self._send_json(
                    200,
                    {"ok": True, "service": "unified-pwa", "time": iso_now()},
                )
            elif path == "/api/state":
                self._send_json(200, build_state(self.unified_server.config))
            elif path == "/api/chat/history":
                params = parse_qs(urlsplit(self.path).query)
                source = (params.get("source") or ["unified-pwa"])[0]
                try:
                    self._send_json(200, chat_history(self.unified_server.config, source))
                except ChatError as exc:
                    self._send_json(exc.status, {"ok": False, "error": exc.message})
            elif path == "/api/muse-queue":
                self._send_json(200, muse_queue_list(self.unified_server.config))
            elif path == "/api/muse-queue/pending":
                self._send_json(
                    200, muse_queue_list(self.unified_server.config, pending_only=True)
                )
            elif path == "/api/muse-queue/item":
                params = parse_qs(urlsplit(self.path).query)
                item_id = (params.get("id") or [""])[0]
                try:
                    self._send_json(
                        200, muse_queue_item(self.unified_server.config, item_id)
                    )
                except BadRequestError as exc:
                    self._send_json(
                        exc.status, {"ok": False, "error": exc.message}
                    )
            elif path == "/api/activity":
                params = parse_qs(urlsplit(self.path).query)
                try:
                    limit = int((params.get("limit") or ["100"])[0])
                except ValueError:
                    limit = 100
                self._send_json(
                    200,
                    {
                        "events": recent_activity(
                            self.unified_server.config, limit
                        )
                    },
                )
            elif path == "/api/agent-events":
                params = parse_qs(urlsplit(self.path).query)
                try:
                    since = int((params.get("since") or ["0"])[0])
                except ValueError:
                    since = 0
                try:
                    limit = int((params.get("limit") or ["100"])[0])
                except ValueError:
                    limit = 100
                self._send_json(
                    200,
                    agent_events_since(
                        self.unified_server.config, since=since, limit=limit
                    ),
                )
            elif path == "/api/classifier-audit/records":
                payload = self._read_json_body()
                result = append_classifier_audit(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/watch-assistant/version":
                self._send_json(
                    200,
                    watch_assistant_versions(self.unified_server.config),
                )
            elif path == "/api/screen-state":
                self._send_json(
                    200,
                    {"screen_state": latest_screen_state(self.unified_server.config)},
                )
            elif path == "/api/context":
                params = parse_qs(urlsplit(self.path).query)
                try:
                    limit = int((params.get("limit") or ["50"])[0])
                except ValueError:
                    limit = 50
                self._send_json(
                    200, context_payload(self.unified_server.config, limit)
                )
            elif path.startswith("/api/"):
                self._send_json(404, {"ok": False, "error": "not found"})
            else:
                self._serve_static(path)
        except Exception as exc:  # noqa: BLE001 - never take the server down
            print(f"unhandled GET error: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._send_json(500, {"ok": False, "error": "internal error"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if path == "/api/check":
                payload = self._read_json_body()
                result = apply_check(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/manga/read-marks":
                payload = self._read_json_body()
                result = record_read_marks(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/manga/read-position":
                payload = self._read_json_body()
                result = declare_read_position(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/manga/favorites":
                payload = self._read_json_body()
                result = register_favorites(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path in ("/api/manga/favorites/add", "/api/manga/favorites/remove"):
                payload = self._read_json_body()
                handler = (add_favorite if path.endswith("/add")
                           else remove_favorite)
                result = handler(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/manga/cards":
                payload = self._read_json_body()
                result = add_manga_card(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/manga/cards/remove":
                payload = self._read_json_body()
                result = remove_manga_card(
                    self.unified_server.config,
                    self.unified_server.checks_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/chat":
                payload = self._read_json_body()
                try:
                    result = handle_chat(self.unified_server.config, self.unified_server.queue_lock, payload)
                except ChatError as exc:
                    body: dict[str, Any] = {"ok": False, "error": exc.message}
                    self._send_json(exc.status, body)
                    return
                self._send_json(200, result)
            elif path == "/api/muse-queue":
                payload = self._read_json_body()
                result = muse_queue_add(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/muse-queue/reply":
                payload = self._read_json_body()
                result = muse_queue_reply(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/muse-queue/ack":
                payload = self._read_json_body()
                result = muse_queue_ack(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/activity":
                payload = self._read_json_body()
                result = append_activity(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/classifier-audit/records":
                payload = self._read_json_body()
                result = append_classifier_audit(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/watch-assistant/version":
                payload = self._read_json_body()
                result = record_watch_assistant_version(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            elif path == "/api/screen-state":
                payload = self._read_json_body()
                result = save_screen_state(
                    self.unified_server.config,
                    self.unified_server.queue_lock,
                    payload,
                )
                self._send_json(200, result)
            else:
                self._send_json(404, {"ok": False, "error": "not found"})
        except BadRequestError as exc:
            self._send_json(exc.status, {"ok": False, "error": exc.message})
        except Exception as exc:  # noqa: BLE001 - never take the server down
            print(f"unhandled POST error: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._send_json(500, {"ok": False, "error": "internal error"})


_instance_lock_handle = None


def _acquire_instance_lock(config: Config) -> None:
    """Refuse to start a second server on the same data directory.

    A leftover verification instance sharing the production data files
    raced the queue file and made dispatched questions vanish
    (2026-12-31). Verification instances must point every data path at a
    scratch directory; UNIFIED_PWA_ALLOW_MULTIPLE=1 overrides explicitly.
    """
    global _instance_lock_handle
    if os.environ.get("UNIFIED_PWA_ALLOW_MULTIPLE") == "1" or fcntl is None:
        return
    lock_path = config.muse_queue_path.parent / ".server.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        print(
            f"another unified-pwa instance already owns {lock_path.parent}; "
            "refusing to start (set UNIFIED_PWA_ALLOW_MULTIPLE=1 to override)",
            file=sys.stderr,
        )
        raise SystemExit(1)
    _instance_lock_handle = handle


def main() -> None:
    config = load_config()
    _acquire_instance_lock(config)
    server = UnifiedServer((config.host, config.port), config)
    start_new_episode_checker(config)
    host, port = server.server_address[:2]
    print(f"unified-pwa listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
