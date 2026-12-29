#!/usr/bin/env python3
"""Unified PWA backend (Python standard library only).

Serves the static PWA in public/ and exposes a small JSON API that aggregates
existing data sources without becoming a source of truth itself:

- GET  /healthz
- GET  /api/state
- POST /api/check
- POST /api/chat

Data paths and the OpenCode Web API endpoint are configured via environment
variables. Missing or corrupt data files never crash the server; they are
reported as warnings in /api/state instead.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import sys
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen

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
SOURCE_PREFIXES = {
    "unified-pwa": (
        "【統合アプリのサイドチャット】統合PWAのサイドバーから送られたメッセージです。"
        "本人の好み・運用原則と共通ルールはセッション開始時に文脈として注入済みです。"
        "アプリの修正指示が来たら、このリポジトリの apps/unified-pwa を直接編集し、"
        "テストを回してから commit/push してください。簡潔に返答してください。\n---\n"
    ),
    "watch-assistant": (
        "【ウォッチアシスタント】時計から送られた短いメッセージです。"
        "音声で読み上げやすい簡潔な返答をしてください。\n---\n"
    ),
}

STATIC_CACHE_IMMUTABLE = "public, max-age=300"
STATIC_CACHE_REVALIDATE = "no-cache"


def iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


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
    chat_sessions_path: Path = APP_DIR / "data" / "chat-sessions.json"
    chat_context_path: Path = Path("~/.config/unified-pwa/context.md").expanduser()
    chat_directory: str = "~/workspace/my-apps"
    chat_model_provider: str = "gemini-proxy"
    chat_model_id: str = "gemini-flash-2"
    muse_queue_path: Path = APP_DIR / "data" / "muse-queue.json"


def load_config(env: dict[str, str] | None = None, app_dir: Path | None = None) -> Config:
    values = os.environ if env is None else env
    base = APP_DIR if app_dir is None else app_dir
    evidence_dir = base / "data"

    def path_value(name: str, default: Path) -> Path:
        raw = values.get(name)
        if raw:
            return Path(raw).expanduser()
        return default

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

    base_url = values.get("OPENCODE_BASE_URL") or DEFAULT_OPENCODE_BASE_URL
    return Config(
        waiting_path=path_value("WAITING_JSON", evidence_dir / "waiting.json"),
        status_path=path_value("STATUS_JSON", evidence_dir / "status.json"),
        manga_path=path_value("MANGA_JSON", DEFAULT_MANGA_PATH),
        checks_path=path_value("CHECKS_PATH", DEFAULT_CHECKS_PATH),
        public_dir=base / "public",
        opencode_base_url=base_url.rstrip("/"),
        opencode_timeout=timeout,
        host=values.get("HOST") or DEFAULT_HOST,
        port=port,
        chat_sessions_path=path_value("CHAT_SESSIONS_PATH", evidence_dir / "chat-sessions.json"),
        chat_context_path=path_value(
            "CHAT_CONTEXT_PATH", Path("~/.config/unified-pwa/context.md").expanduser()
        ),
        chat_directory=values.get("CHAT_DIRECTORY") or "~/workspace/my-apps",
        chat_model_provider=values.get("CHAT_MODEL_PROVIDER") or "gemini-proxy",
        chat_model_id=values.get("CHAT_MODEL_ID") or "gemini-flash-2",
        muse_queue_path=path_value("MUSE_QUEUE_PATH", evidence_dir / "muse-queue.json"),
    )


def _read_json_file(path: Path, warnings: list[str], label: str) -> Any:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        warnings.append(f"{label}: ファイルが見つかりません")
        return None
    except OSError as exc:
        warnings.append(f"{label}: 読み込みに失敗しました ({exc.strerror or type(exc).__name__})")
        return None
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        warnings.append(f"{label}: JSON が壊れています ({exc.msg})")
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
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    text = json.dumps(checks, ensure_ascii=False, indent=2, sort_keys=True)
    tmp_path.write_text(text + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def _derive_waiting(
    config: Config,
    checks: dict[str, dict[str, bool]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    raw = _read_json_file(config.waiting_path, warnings, "waiting.json")
    if raw is None:
        return []
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        warnings.append("waiting.json: items 配列が見つかりません")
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
        result.append(
            {
                "number": number,
                "title": title if isinstance(title, str) else "",
                "thread": thread if isinstance(thread, str) else "",
                "checked": bool(checks["waiting"].get(str(number))),
            }
        )
    return result


def _derive_status(
    config: Config,
    warnings: list[str],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    raw = _read_json_file(config.status_path, warnings, "status.json")
    empty = {"done": [], "failed": [], "approval": []}
    if raw is None:
        return empty, []
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        warnings.append("status.json: items 配列が見つかりません")
        return empty, []

    ops: list[dict[str, Any]] = []
    done_candidates: list[tuple[str, int, dict[str, Any]]] = []
    failed: list[dict[str, Any]] = []
    approval: list[dict[str, Any]] = []

    for index, item in enumerate(raw["items"]):
        if not isinstance(item, dict):
            continue
        status = item.get("status") if isinstance(item.get("status"), str) else ""
        summary = {
            "id": item.get("id") if isinstance(item.get("id"), str) else "",
            "title": item.get("title") if isinstance(item.get("title"), str) else "",
            "kind": item.get("kind") if isinstance(item.get("kind"), str) else "",
            "status": status,
            "status_label": _str_or_none(item.get("status_label")),
            "next_action": _next_action_text(item.get("next_action")),
            "due": _str_or_none(item.get("due")),
            "updated_at": _str_or_none(item.get("updated_at")),
        }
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
    done = [entry for _, _, entry in done_candidates[:OVERNIGHT_DONE_LIMIT]]
    return {"done": done, "failed": failed, "approval": approval}, ops


def _derive_manga(
    config: Config,
    checks: dict[str, dict[str, bool]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    raw = _read_json_file(config.manga_path, warnings, "manga.json")
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw_items = raw.get("items")
    elif isinstance(raw, list):
        raw_items = raw
    else:
        raw_items = None
    if not isinstance(raw_items, list):
        warnings.append("manga.json: items 配列が見つかりません")
        return []
    result: list[dict[str, Any]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        item_id = entry.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            continue
        result.append(
            {
                "id": item_id.strip(),
                "title": entry.get("title") if isinstance(entry.get("title"), str) else "",
                "url": _safe_http_url(entry.get("url")),
                "note": entry.get("note") if isinstance(entry.get("note"), str) else "",
                "checked": bool(checks["manga"].get(item_id.strip())),
            }
        )
    return result


def build_state(config: Config) -> dict[str, Any]:
    warnings: list[str] = []
    checks = load_checks(config.checks_path)
    waiting = _derive_waiting(config, checks, warnings)
    overnight, ops = _derive_status(config, warnings)
    manga = _derive_manga(config, checks, warnings)
    return {
        "generated_at": iso_now(),
        "waiting": waiting,
        "overnight": overnight,
        "ops": ops,
        "manga": manga,
        "counts": {
            "waiting": sum(1 for item in waiting if not item["checked"]),
            "approval": len(overnight["approval"]),
        },
        "warnings": warnings,
    }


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


def _load_chat_sessions(path: Path) -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}


def _save_chat_sessions(path: Path, sessions: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(
        json.dumps(sessions, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def _context_text_and_hash(config: Config) -> tuple[str, str]:
    try:
        text = config.chat_context_path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return "", ""
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def _create_chat_session(config: Config, source: str) -> str:
    """Create a persistent OpenCode session in the app repository directory
    and inject the generated context file as its first (no-reply) message."""
    base = config.opencode_base_url.rstrip("/")
    query = _directory_query(config)
    created = _post_json(
        f"{base}/session{query}",
        {"title": f"{source} chat (unified-pwa)"},
        config.opencode_timeout,
    )
    if not (isinstance(created, dict) and isinstance(created.get("id"), str) and created["id"]):
        raise ChatError(502, "OpenCode API のセッション作成応答に id がありません")
    session_id = created["id"]
    context_text, context_hash = _context_text_and_hash(config)
    if context_text:
        _post_json(
            f"{base}/session/{session_id}/message{query}",
            {
                "noReply": True,
                "parts": [
                    {
                        "type": "text",
                        "text": "【文脈注入】以下は本人の好み・運用原則・共通ルールと、このアプリの説明です。"
                        "このセッションの前提として保持してください。\n\n" + context_text,
                    }
                ],
            },
            config.opencode_timeout,
        )
    sessions = _load_chat_sessions(config.chat_sessions_path)
    sessions[source] = {
        "session_id": session_id,
        "context_hash": context_hash,
        "created_at": iso_now(),
    }
    _save_chat_sessions(config.chat_sessions_path, sessions)
    return session_id


def _persistent_session_id(config: Config, source: str) -> str:
    sessions = _load_chat_sessions(config.chat_sessions_path)
    entry = sessions.get(source) or {}
    session_id = entry.get("session_id")
    _, context_hash = _context_text_and_hash(config)
    if isinstance(session_id, str) and session_id and entry.get("context_hash") == context_hash:
        return session_id
    return _create_chat_session(config, source)


def _send_chat_message(config: Config, session_id: str, text: str) -> Any:
    base = config.opencode_base_url.rstrip("/")
    return _post_json(
        f"{base}/session/{session_id}/message{_directory_query(config)}",
        {
            "model": {
                "providerID": config.chat_model_provider,
                "modelID": config.chat_model_id,
            },
            "parts": [{"type": "text", "text": text}],
        },
        config.opencode_timeout,
    )


def handle_chat(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    source = payload.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ChatError(400, "source is required")
    source = source.strip()
    prefix = SOURCE_PREFIXES.get(source)
    if prefix is None:
        raise ChatError(400, f"unsupported source: {source}")
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ChatError(400, "text is required")
    session_id = payload.get("session_id")
    if session_id is not None and not isinstance(session_id, str):
        raise ChatError(400, "session_id must be a string")
    session_id = session_id.strip() if isinstance(session_id, str) else None
    if not session_id:
        session_id = None
    server_managed = session_id is None

    try:
        if session_id is None:
            session_id = _persistent_session_id(config, source)
        try:
            message = _send_chat_message(config, session_id, prefix + text)
        except HTTPError as exc:
            if exc.code != 404 or not server_managed:
                raise
            # Persistent session vanished (e.g. OpenCode restart): recreate once.
            session_id = _create_chat_session(config, source)
            message = _send_chat_message(config, session_id, prefix + text)
    except ChatError:
        raise
    except HTTPError as exc:
        raise ChatError(502, f"OpenCode API がエラーを返しました (HTTP {exc.code})", session_id)
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ChatError(504, "OpenCode API がタイムアウトしました", session_id)
        raise ChatError(502, f"OpenCode API に接続できません ({type(exc.reason).__name__})", session_id)
    except TimeoutError:
        raise ChatError(504, "OpenCode API がタイムアウトしました", session_id)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ChatError(502, "OpenCode API の応答が JSON ではありません", session_id)
    except OSError as exc:
        raise ChatError(502, f"OpenCode API との通信に失敗しました ({type(exc).__name__})", session_id)

    return {"reply": _extract_reply(message), "session_id": session_id}


def chat_history(config: Config, source: str) -> dict[str, Any]:
    if source not in SOURCE_PREFIXES:
        raise ChatError(400, f"unsupported source: {source}")
    sessions = _load_chat_sessions(config.chat_sessions_path)
    entry = sessions.get(source) or {}
    session_id = entry.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return {"messages": []}
    base = config.opencode_base_url.rstrip("/")
    try:
        raw = _get_json(
            f"{base}/session/{session_id}/message{_directory_query(config)}",
            config.opencode_timeout,
        )
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {"messages": []}
    messages: list[dict[str, str]] = []
    if not isinstance(raw, list):
        return {"messages": []}
    for entry_msg in raw:
        if not isinstance(entry_msg, dict):
            continue
        info = entry_msg.get("info") if isinstance(entry_msg.get("info"), dict) else {}
        role = info.get("role")
        if role not in ("user", "assistant"):
            continue
        text = _extract_reply(entry_msg)
        if role == "user":
            if text.startswith("【文脈注入】"):
                continue
            for known_prefix in SOURCE_PREFIXES.values():
                if text.startswith(known_prefix):
                    text = text[len(known_prefix):]
                    break
        if text.strip():
            messages.append({"role": role, "text": text})
    return {"messages": messages}


def _load_muse_queue(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _save_muse_queue(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(
        json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, path)


def muse_queue_add(config: Config, lock: threading.Lock, payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise BadRequestError(400, "text is required")
    item = {
        "id": uuid.uuid4().hex[:12],
        "text": text.strip(),
        "status": "pending",
        "reply": "",
        "created_at": iso_now(),
        "answered_at": None,
    }
    with lock:
        items = _load_muse_queue(config.muse_queue_path)
        items.append(item)
        _save_muse_queue(config.muse_queue_path, items)
    return {"id": item["id"], "status": "pending"}


def muse_queue_list(config: Config, pending_only: bool = False) -> dict[str, Any]:
    items = _load_muse_queue(config.muse_queue_path)
    if pending_only:
        items = [item for item in items if item.get("status") == "pending"]
    return {"items": list(reversed(items))}


def muse_queue_reply(config: Config, lock: threading.Lock, payload: dict[str, Any]) -> dict[str, Any]:
    item_id = payload.get("id")
    reply = payload.get("reply")
    if not isinstance(item_id, str) or not item_id:
        raise BadRequestError(400, "id is required")
    if not isinstance(reply, str) or not reply.strip():
        raise BadRequestError(400, "reply is required")
    with lock:
        items = _load_muse_queue(config.muse_queue_path)
        for item in items:
            if item.get("id") == item_id:
                item["reply"] = reply
                item["status"] = "answered"
                item["answered_at"] = iso_now()
                _save_muse_queue(config.muse_queue_path, items)
                return {"ok": True, "id": item_id, "status": "answered"}
    raise BadRequestError(404, "queue item not found")


class UnifiedServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], config: Config) -> None:
        self.config = config
        self.checks_lock = threading.Lock()
        self.queue_lock = threading.Lock()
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
        cache = (
            STATIC_CACHE_REVALIDATE
            if target.name in ("index.html", "sw.js", "manifest.webmanifest")
            else STATIC_CACHE_IMMUTABLE
        )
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
            elif path == "/api/chat":
                payload = self._read_json_body()
                try:
                    result = handle_chat(self.unified_server.config, payload)
                except ChatError as exc:
                    body: dict[str, Any] = {"ok": False, "error": exc.message}
                    if exc.session_id:
                        body["session_id"] = exc.session_id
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
            else:
                self._send_json(404, {"ok": False, "error": "not found"})
        except BadRequestError as exc:
            self._send_json(exc.status, {"ok": False, "error": exc.message})
        except Exception as exc:  # noqa: BLE001 - never take the server down
            print(f"unhandled POST error: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._send_json(500, {"ok": False, "error": "internal error"})


def main() -> None:
    config = load_config()
    server = UnifiedServer((config.host, config.port), config)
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
