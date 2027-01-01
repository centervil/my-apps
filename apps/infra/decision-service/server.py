#!/usr/bin/env python3
"""Decision 1 HTTP proxy service (Python standard library only).

Exposes:
- GET  /healthz   -> 200 {"ok": true}
- POST /v1/decide -> Bearer-authenticated fixed-profile Decisions API gateway
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import socket
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib import error, request

UPSTREAM_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
UPSTREAM_MODEL = "gemini-decision-1"

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8318
DEFAULT_CALLERS_PATH = "/run/secrets/callers.json"
DEFAULT_VOICE_ACTION_TIMEOUT_SEC = 1.5
DEFAULT_NEWS_AXES_TIMEOUT_SEC = 30.0
MAX_VOICE_ACTION_TIMEOUT_SEC = 10.0
MAX_NEWS_AXES_TIMEOUT_SEC = 120.0
MAX_BODY_BYTES = 65536
DEFAULT_RATE_PER_MINUTE = 60

ALLOWED_KEY_SLOTS = (2, 3, 4, 5)

VOICE_ACTION_MAX_TEXT_LEN = 500
NEWS_MAX_CANDIDATES = 40
NEWS_MAX_FEED_LEN = 100
NEWS_MAX_TITLE_LEN = 300

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA256_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")

VOICE_ACTION_INSTRUCTIONS = (
    "発話が求めている端末アクションを1つ選ぶ。"
    "秒数・時刻などのパラメータ抽出は行わない。"
    "どれにも当てはまらない一般の質問・依頼・雑談・記録・投げ込み、"
    "および機能の使い方・仕様を尋ねるメタ質問は other を選ぶ。"
)

VOICE_ACTION_CRITERIA: dict[str, str] = {
    "set_timer": "「3分タイマー」「3分後に教えて」「10秒計って」など、経過時間後に知らせるタイマーを新しく開始する要求。",
    "set_alarm": "「7時に起こして」「6時半にアラーム」「明日の8時に目覚まし」など、時刻を指定してアラームを設定する要求。",
    "stopwatch_start": "「ストップウォッチを始めて」「計測スタート」など、ストップウォッチを最初から開始する要求。",
    "stopwatch_stop": "「ストップウォッチを止めて」「計測ストップ」など、計測中のストップウォッチを停止・一時停止する要求。",
    "stopwatch_resume": "「ストップウォッチを再開して」「続きから計って」など、一時停止中のストップウォッチを再開する要求。",
    "stopwatch_reset": "「ストップウォッチをリセット」「計測をゼロに戻して」など、ストップウォッチを初期化する要求。",
    "stopwatch_status": "「ストップウォッチ今何秒？」「どれくらい経った？」など、ストップウォッチの現在の経過時間や状態を確認する要求。",
    "query_time": "「今何時？」「現在の時刻を教えて」など、現在時刻を尋ねる要求。",
    "query_date": "「今日何日？」「何曜日？」「今日の日付は？」など、現在の日付や曜日を尋ねる要求。",
    "query_battery": "「電池残量は？」「バッテリー何パーセント？」など、端末やウォッチのバッテリー残量を確認する要求。",
    "open_flashlight": "「懐中電灯をつけて」「ライトオン」「画面を明るくして」など、ライト・懐中電灯を点灯する要求。",
    "other": (
        "上記いずれの端末アクションの実行要求にも当てはまらないすべての発話。"
        "一般の質問・相談・雑談・調べ物・メモや記録の投げ込み、および"
        "「タイマーの使い方は？」「アラームとは何ですか？」など端末機能の使い方・説明を尋ねるメタ質問を含む。"
    ),
}

VOICE_ACTION_CHOICES = frozenset(VOICE_ACTION_CRITERIA.keys())

NEWS_AXES: tuple[tuple[str, str, str, str], ...] = (
    (
        "domestic",
        "候補{i}は国内関係のある事案か。",
        "国内組織・サービス・自治体の事案、国内で広く使われる製品、国内標的を含む場合は該当",
        "海外の局所的事案で国内への関係が薄い場合は非該当",
    ),
    (
        "harm",
        "候補{i}では被害またはそのおそれが具体的に示されているか。",
        "侵害・漏えい確認、または公式発表で漏えいの可能性・おそれとされ対象件数やデータ種別が具体的な場合も該当",
        "攻撃者主張のみ・詳細未公表・具体性なしは非該当",
    ),
    (
        "action",
        "候補{i}は対応の緊急性が高いか。",
        "悪用確認済み・侵害進行中・対応要請ありは該当",
        "緊急性の低い事案・対応不要は非該当",
    ),
    (
        "specific",
        "候補{i}は具体性のある事案か。",
        "組織・件数・影響が具体的は該当",
        "一般論・まとめは非該当",
    ),
    (
        "novel",
        "候補{i}には新規性があるか。",
        "新たな事実・対象拡大・公式発表があったは該当",
        "新事実のないまとめ・再掲は非該当",
    ),
)

NEWS_AXIS_NAMES = tuple(item[0] for item in NEWS_AXES)
SUPPORTED_PROFILES = frozenset(("voice_action", "news_axes"))


class UpstreamTimeoutError(Exception):
    """Raised when an upstream Decisions API call times out."""


class UpstreamTransportError(Exception):
    """Raised on non-timeout network or protocol failure."""


class UpstreamHTTPError(Exception):
    """Raised when upstream returns a non-2xx HTTP status."""

    def __init__(self, status: int, message: str = "upstream_http_error") -> None:
        super().__init__(message)
        self.status = status


class CallerConfigError(Exception):
    """Raised when callers.json cannot be loaded or is malformed."""


class RequestValidationError(Exception):
    """Raised when request payload or headers fail validation."""

    def __init__(self, status: int, error_code: str) -> None:
        super().__init__(error_code)
        self.status = status
        self.error_code = error_code


def _parse_timeout(
    raw: str | None,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        val = float(raw.strip())
    except ValueError:
        return default
    if not math.isfinite(val):
        return default
    return max(minimum, min(maximum, val))


def _parse_int(raw: str | None, default: int, minimum: int, maximum: int) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, val))


@dataclass(frozen=True)
class Config:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    callers_path: Path = Path(DEFAULT_CALLERS_PATH)
    api_keys: tuple[tuple[int, str], ...] = ()
    voice_action_timeout_sec: float = DEFAULT_VOICE_ACTION_TIMEOUT_SEC
    news_axes_timeout_sec: float = DEFAULT_NEWS_AXES_TIMEOUT_SEC
    max_body_bytes: int = MAX_BODY_BYTES

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Config":
        env = os.environ if environ is None else environ
        keys: list[tuple[int, str]] = []
        # Secondary keys only (slots 2..5). Slot 1 and unnumbered GEMINI_API_KEY are never read.
        for slot in ALLOWED_KEY_SLOTS:
            val = (env.get(f"GEMINI_API_KEY_{slot}") or "").strip()
            if val:
                keys.append((slot, val))

        host = (env.get("HOST") or DEFAULT_HOST).strip() or DEFAULT_HOST
        port = _parse_int(env.get("PORT"), DEFAULT_PORT, 1, 65535)
        callers_raw = (env.get("CALLERS_PATH") or DEFAULT_CALLERS_PATH).strip()
        callers_path = Path(callers_raw or DEFAULT_CALLERS_PATH)
        voice_timeout = _parse_timeout(
            env.get("VOICE_ACTION_TIMEOUT_SEC"),
            DEFAULT_VOICE_ACTION_TIMEOUT_SEC,
            0.1,
            MAX_VOICE_ACTION_TIMEOUT_SEC,
        )
        news_timeout = _parse_timeout(
            env.get("NEWS_AXES_TIMEOUT_SEC"),
            DEFAULT_NEWS_AXES_TIMEOUT_SEC,
            0.5,
            MAX_NEWS_AXES_TIMEOUT_SEC,
        )
        return cls(
            host=host,
            port=port,
            callers_path=callers_path,
            api_keys=tuple(keys),
            voice_action_timeout_sec=voice_timeout,
            news_axes_timeout_sec=news_timeout,
        )


@dataclass(frozen=True)
class CallerRecord:
    name: str
    token_sha256: str
    profiles: frozenset[str]
    rate_per_minute: int


class CallerStore:
    """Loads callers.json and reloads automatically when mtime/size/inode changes."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._cached_stat: tuple[int, int, int] | None = None
        self._callers: list[CallerRecord] = []

    def authenticate(self, token: str) -> CallerRecord | None:
        if not token:
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        callers = self._load_if_changed()
        matched: CallerRecord | None = None
        for rec in callers:
            if hmac.compare_digest(digest, rec.token_sha256):
                matched = rec
        return matched

    def _load_if_changed(self) -> list[CallerRecord]:
        with self._lock:
            try:
                st = os.stat(self._path)
            except OSError as exc:
                self._cached_stat = None
                self._callers = []
                raise CallerConfigError("callers file unavailable") from exc

            stat_key = (st.st_mtime_ns, st.st_size, st.st_ino)
            if self._cached_stat == stat_key:
                return self._callers

            try:
                raw_text = self._path.read_text(encoding="utf-8")
                parsed = json.loads(raw_text)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._cached_stat = None
                self._callers = []
                raise CallerConfigError("callers file unreadable or invalid JSON") from exc

            callers = _parse_callers_payload(parsed)
            self._cached_stat = stat_key
            self._callers = callers
            return callers


def _parse_callers_payload(parsed: object) -> list[CallerRecord]:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("callers"), dict):
        raise CallerConfigError("callers object missing")
    records: list[CallerRecord] = []
    for name, entry in parsed["callers"].items():
        if not isinstance(name, str) or not name.strip() or not isinstance(entry, dict):
            raise CallerConfigError("invalid caller entry")
        token_hash = entry.get("token_sha256")
        if not isinstance(token_hash, str):
            raise CallerConfigError("invalid token_sha256")
        normalized_hash = token_hash.strip().lower()
        if not SHA256_HEX_PATTERN.fullmatch(normalized_hash):
            raise CallerConfigError("invalid sha256 hex format")

        profiles_raw = entry.get("profiles")
        if not isinstance(profiles_raw, list) or not all(
            isinstance(p, str) and p in SUPPORTED_PROFILES for p in profiles_raw
        ):
            raise CallerConfigError("invalid profiles list")

        rate_raw = entry.get("rate_per_minute", DEFAULT_RATE_PER_MINUTE)
        if (
            not isinstance(rate_raw, int)
            or isinstance(rate_raw, bool)
            or rate_raw <= 0
        ):
            raise CallerConfigError("invalid rate_per_minute")

        records.append(
            CallerRecord(
                name=name,
                token_sha256=normalized_hash,
                profiles=frozenset(profiles_raw),
                rate_per_minute=rate_raw,
            )
        )
    return records


class SlidingWindowLimiter:
    """Thread-safe 60-second sliding window rate limiter per caller."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[str, deque[float]] = {}

    def allow(self, caller_name: str, limit_per_minute: int) -> bool:
        now = self._clock()
        cutoff = now - 60.0
        with self._lock:
            dq = self._windows.setdefault(caller_name, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit_per_minute:
                return False
            dq.append(now)
            return True


class _NoRedirectHandler(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise error.HTTPError(req.full_url, code, "redirect blocked", headers, fp)


def _build_no_redirect_opener() -> request.OpenerDirector:
    return request.build_opener(_NoRedirectHandler())


def _is_timeout_exception(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, error.URLError) and isinstance(
        exc.reason, (TimeoutError, socket.timeout)
    ):
        return True
    return False


def default_upstream_caller(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    if url != UPSTREAM_URL:
        raise ValueError("upstream URL is fixed")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        UPSTREAM_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )
    opener = _build_no_redirect_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if not (200 <= status < 300):
                raise UpstreamHTTPError(int(status))
            raw = resp.read()
    except error.HTTPError as exc:
        raise UpstreamHTTPError(int(exc.code)) from None
    except Exception as exc:
        if _is_timeout_exception(exc):
            raise UpstreamTimeoutError() from None
        raise UpstreamTransportError() from None

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise UpstreamTransportError() from None

    if not isinstance(parsed, dict):
        raise UpstreamTransportError()
    return parsed


def _is_unit_float(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= float(value) <= 1.0
    )


def _validate_voice_action_request(payload: dict[str, Any]) -> tuple[str, int]:
    text = payload.get("text")
    if not isinstance(text, str):
        raise RequestValidationError(400, "invalid_text")
    if not text.strip() or len(text) > VOICE_ACTION_MAX_TEXT_LEN:
        raise RequestValidationError(400, "invalid_text")
    return text, len(text)


def _build_voice_action_upstream_payload(text: str) -> dict[str, Any]:
    return {
        "model": UPSTREAM_MODEL,
        "input": text,
        "questions": {
            "voice_action": {
                "type": "choice",
                "instructions": VOICE_ACTION_INSTRUCTIONS,
                "criteria": dict(VOICE_ACTION_CRITERIA),
            }
        },
    }


def _parse_voice_action_upstream(
    upstream_json: dict[str, Any],
) -> tuple[str, float, dict[str, float]]:
    answers = upstream_json.get("answers")
    if not isinstance(answers, dict):
        raise RequestValidationError(502, "invalid_upstream_response")
    answer = answers.get("voice_action")
    if not isinstance(answer, dict):
        raise RequestValidationError(502, "invalid_upstream_response")

    choice = answer.get("choice")
    if not isinstance(choice, str) or choice not in VOICE_ACTION_CHOICES:
        raise RequestValidationError(502, "invalid_upstream_response")

    confidence = answer.get("confidence")
    if not _is_unit_float(confidence):
        raise RequestValidationError(502, "invalid_upstream_response")

    probabilities_raw = answer.get("probabilities")
    if not isinstance(probabilities_raw, dict) or not probabilities_raw:
        raise RequestValidationError(502, "invalid_upstream_response")

    probabilities: dict[str, float] = {}
    for key, val in probabilities_raw.items():
        if not isinstance(key, str) or key not in VOICE_ACTION_CHOICES:
            raise RequestValidationError(502, "invalid_upstream_response")
        if not _is_unit_float(val):
            raise RequestValidationError(502, "invalid_upstream_response")
        probabilities[key] = float(val)

    if choice not in probabilities:
        raise RequestValidationError(502, "invalid_upstream_response")

    return choice, float(confidence), probabilities


def _validate_news_axes_request(
    payload: dict[str, Any],
) -> tuple[str, list[tuple[str, str]], int]:
    date_val = payload.get("date")
    if not isinstance(date_val, str) or not DATE_PATTERN.fullmatch(date_val):
        raise RequestValidationError(400, "invalid_date")
    try:
        datetime.strptime(date_val, "%Y-%m-%d")
    except ValueError as exc:
        raise RequestValidationError(400, "invalid_date") from exc

    candidates_raw = payload.get("candidates")
    if (
        not isinstance(candidates_raw, list)
        or not (1 <= len(candidates_raw) <= NEWS_MAX_CANDIDATES)
    ):
        raise RequestValidationError(400, "invalid_candidates")

    candidates: list[tuple[str, str]] = []
    for item in candidates_raw:
        if not isinstance(item, dict):
            raise RequestValidationError(400, "invalid_candidates")
        feed = item.get("feed")
        title = item.get("title")
        if (
            not isinstance(feed, str)
            or not feed.strip()
            or len(feed) > NEWS_MAX_FEED_LEN
        ):
            raise RequestValidationError(400, "invalid_candidates")
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title) > NEWS_MAX_TITLE_LEN
        ):
            raise RequestValidationError(400, "invalid_candidates")
        candidates.append((feed, title))

    assembled = _build_news_axes_input(date_val, candidates)
    return date_val, candidates, len(assembled)


def _build_news_axes_input(date_val: str, candidates: list[tuple[str, str]]) -> str:
    lines = [f"以下は{date_val}頃のセキュリティニュース候補一覧である。"]
    for idx, (feed, title) in enumerate(candidates, start=1):
        lines.append(f"候補{idx}: [{feed}] {title}")
    return "\n".join(lines)


def _build_news_axes_upstream_payload(
    date_val: str, candidates: list[tuple[str, str]]
) -> dict[str, Any]:
    questions: dict[str, Any] = {}
    for idx in range(1, len(candidates) + 1):
        for axis, inst_tpl, true_desc, false_desc in NEWS_AXES:
            questions[f"c{idx}_{axis}"] = {
                "type": "noul",
                "instructions": inst_tpl.format(i=idx),
                "criteria": {
                    "true_description": true_desc,
                    "false_description": false_desc,
                },
            }
    return {
        "model": UPSTREAM_MODEL,
        "input": _build_news_axes_input(date_val, candidates),
        "questions": questions,
    }


def _parse_news_axes_upstream(
    upstream_json: dict[str, Any], candidate_count: int
) -> list[dict[str, float]]:
    answers = upstream_json.get("answers")
    if not isinstance(answers, dict):
        raise RequestValidationError(502, "invalid_upstream_response")

    rows: list[dict[str, float]] = []
    for idx in range(1, candidate_count + 1):
        row: dict[str, float] = {}
        for axis in NEWS_AXIS_NAMES:
            q_key = f"c{idx}_{axis}"
            answer = answers.get(q_key)
            if not isinstance(answer, dict):
                raise RequestValidationError(502, "invalid_upstream_response")
            score = answer.get("noul")
            if not _is_unit_float(score):
                raise RequestValidationError(502, "invalid_upstream_response")
            if "confidence" in answer and not _is_unit_float(answer["confidence"]):
                raise RequestValidationError(502, "invalid_upstream_response")
            row[axis] = float(score)
        rows.append(row)
    return rows


def _extract_bearer_token(header_val: str | None) -> str | None:
    if not header_val:
        return None
    parts = header_val.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def _is_json_content_type(header_val: str | None) -> bool:
    if not header_val:
        return False
    media_type = header_val.split(";", 1)[0].strip().lower()
    return media_type == "application/json"


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class DecisionServiceHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Suppress default BaseHTTPRequestHandler stderr logging; structured JSON is emitted to stdout.
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _emit_log(
        self,
        *,
        caller: str | None,
        profile: str | None,
        result: str,
        elapsed_ms: int,
        input_len: int | None,
        upstream_status: int | str | None,
        key_slot: int | None,
        choice: str | None = None,
        confidence: float | None = None,
        candidates: int | None = None,
    ) -> None:
        record: dict[str, Any] = {
            "ts": _iso_utc_now(),
            "caller": caller,
            "profile": profile,
            "result": result,
            "elapsed_ms": elapsed_ms,
            "input_len": input_len,
            "upstream_status": upstream_status,
            "key_slot": key_slot,
        }
        if choice is not None:
            record["choice"] = choice
        if confidence is not None:
            record["confidence"] = confidence
        if candidates is not None:
            record["candidates"] = candidates

        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self.server.log_lock:  # type: ignore[attr-defined]
            self.server.log_stream.write(line + "\n")  # type: ignore[attr-defined]
            self.server.log_stream.flush()  # type: ignore[attr-defined]

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path != "/v1/decide":
            self._send_json(404, {"error": "not_found"})
            return

        clock = self.server.clock  # type: ignore[attr-defined]
        started = clock()

        caller_name: str | None = None
        profile: str | None = None
        input_len: int | None = None
        upstream_status: int | str | None = None
        key_slot: int | None = None
        choice: str | None = None
        confidence: float | None = None
        candidates_count: int | None = None

        def fail(status: int, code: str) -> None:
            elapsed_ms = max(0, int((clock() - started) * 1000))
            self._emit_log(
                caller=caller_name,
                profile=profile,
                result=code,
                elapsed_ms=elapsed_ms,
                input_len=input_len,
                upstream_status=upstream_status,
                key_slot=key_slot,
                candidates=candidates_count,
            )
            self._send_json(status, {"error": code})

        # 1. Authenticate caller
        token = _extract_bearer_token(self.headers.get("Authorization"))
        if token is None:
            fail(401, "unauthorized")
            return

        try:
            caller = self.server.caller_store.authenticate(token)  # type: ignore[attr-defined]
        except CallerConfigError:
            fail(503, "callers_not_configured")
            return

        if caller is None:
            fail(401, "unauthorized")
            return
        caller_name = caller.name

        # 2. Content-Type & body size validation
        if not _is_json_content_type(self.headers.get("Content-Type")):
            fail(400, "invalid_content_type")
            return

        max_bytes: int = self.server.config.max_body_bytes  # type: ignore[attr-defined]
        content_len_raw = self.headers.get("Content-Length")
        if content_len_raw is None:
            fail(400, "missing_content_length")
            return
        try:
            content_len = int(content_len_raw.strip())
        except ValueError:
            fail(400, "invalid_content_length")
            return
        if content_len < 0:
            fail(400, "invalid_content_length")
            return
        if content_len > max_bytes:
            fail(413, "payload_too_large")
            return

        raw_body = self.rfile.read(min(content_len, max_bytes + 1))
        if len(raw_body) > max_bytes:
            fail(413, "payload_too_large")
            return

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            fail(400, "invalid_json")
            return

        if not isinstance(payload, dict):
            fail(400, "invalid_json")
            return

        # 3. Profile check & authorization
        raw_profile = payload.get("profile")
        if not isinstance(raw_profile, str) or raw_profile not in SUPPORTED_PROFILES:
            fail(400, "invalid_profile")
            return
        profile = raw_profile

        if profile not in caller.profiles:
            fail(403, "forbidden_profile")
            return

        # 4. Rate limit check (per caller sliding window)
        if not self.server.limiter.allow(caller.name, caller.rate_per_minute):  # type: ignore[attr-defined]
            fail(429, "rate_limited")
            return

        # 5. Profile-specific input validation & upstream payload construction
        try:
            if profile == "voice_action":
                text, input_len = _validate_voice_action_request(payload)
                upstream_payload = _build_voice_action_upstream_payload(text)
                timeout = self.server.config.voice_action_timeout_sec  # type: ignore[attr-defined]
            else:
                date_val, candidates, input_len = _validate_news_axes_request(payload)
                candidates_count = len(candidates)
                upstream_payload = _build_news_axes_upstream_payload(date_val, candidates)
                timeout = self.server.config.news_axes_timeout_sec  # type: ignore[attr-defined]
        except RequestValidationError as exc:
            fail(exc.status, exc.error_code)
            return

        # 6. Upstream call with secondary key rotation on 429 only
        api_keys: tuple[tuple[int, str], ...] = self.server.config.api_keys  # type: ignore[attr-defined]
        if not api_keys:
            fail(503, "keys_not_configured")
            return

        upstream_json: dict[str, Any] | None = None
        for slot, api_key in api_keys:
            key_slot = slot
            try:
                upstream_json = self.server.upstream_caller(  # type: ignore[attr-defined]
                    UPSTREAM_URL,
                    api_key,
                    upstream_payload,
                    timeout,
                )
                upstream_status = 200
                break
            except UpstreamHTTPError as exc:
                upstream_status = exc.status
                if exc.status == 429:
                    continue
                fail(502, "upstream_error")
                return
            except UpstreamTimeoutError:
                upstream_status = "timeout"
                fail(504, "upstream_timeout")
                return
            except UpstreamTransportError:
                upstream_status = "transport_error"
                fail(502, "upstream_error")
                return

        if upstream_json is None:
            fail(429, "upstream_rate_limited")
            return

        # 7. Parse & validate upstream response
        try:
            if profile == "voice_action":
                choice, confidence, probabilities = _parse_voice_action_upstream(
                    upstream_json
                )
                elapsed_ms = max(0, int((clock() - started) * 1000))
                response_body: dict[str, Any] = {
                    "profile": "voice_action",
                    "choice": choice,
                    "confidence": confidence,
                    "probabilities": probabilities,
                    "elapsed_ms": elapsed_ms,
                }
            else:
                assert candidates_count is not None
                rows = _parse_news_axes_upstream(upstream_json, candidates_count)
                elapsed_ms = max(0, int((clock() - started) * 1000))
                response_body = {
                    "profile": "news_axes",
                    "rows": rows,
                    "elapsed_ms": elapsed_ms,
                }
        except RequestValidationError as exc:
            fail(exc.status, exc.error_code)
            return

        self._emit_log(
            caller=caller_name,
            profile=profile,
            result="ok",
            elapsed_ms=elapsed_ms,
            input_len=input_len,
            upstream_status=upstream_status,
            key_slot=key_slot,
            choice=choice,
            confidence=confidence,
            candidates=candidates_count,
        )
        self._send_json(200, response_body)


class DecisionHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        config: Config,
        *,
        upstream_caller: Callable[[str, str, dict[str, Any], float], dict[str, Any]],
        log_stream: Any,
        clock: Callable[[], float],
    ) -> None:
        self.config = config
        self.caller_store = CallerStore(config.callers_path)
        self.limiter = SlidingWindowLimiter(clock=clock)
        self.upstream_caller = upstream_caller
        self.log_stream = log_stream
        self.log_lock = threading.Lock()
        self.clock = clock
        super().__init__(server_address, DecisionServiceHandler)


def make_server(
    config: Config,
    *,
    upstream_caller: Callable[[str, str, dict[str, Any], float], dict[str, Any]] | None = None,
    log_stream: Any = None,
    clock: Callable[[], float] | None = None,
) -> DecisionHTTPServer:
    return DecisionHTTPServer(
        (config.host, config.port),
        config,
        upstream_caller=upstream_caller or default_upstream_caller,
        log_stream=sys.stdout if log_stream is None else log_stream,
        clock=time.monotonic if clock is None else clock,
    )


def main() -> int:
    cfg = Config.from_env()
    httpd = make_server(cfg)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
