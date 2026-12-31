#!/usr/bin/env python3
"""Mock Muse backend for Watch Assistant companion verification.

Only the Python standard library is used. It implements the minimal contract
needed by the phone companion: POST /api/chat, GET /api/muse-queue/item and
POST /api/muse-queue/ack. Utterance and reply bodies are never logged; only
lengths and statuses are recorded.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

LOG = logging.getLogger("watch_assistant.mock_muse")

MAX_BODY_BYTES = 16 * 1024
ALLOWED_SOURCES = {"watch", "earbuds"}
DEFAULT_DISPATCH_TRIGGER = "投げ込み"


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class MockMuseServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        token: str = "",
        answer_delay_sec: float = 5.0,
        dispatch_trigger: str = DEFAULT_DISPATCH_TRIGGER,
    ) -> None:
        self.token = token
        self.answer_delay_sec = max(0.0, float(answer_delay_sec))
        self.dispatch_trigger = dispatch_trigger
        self._lock = threading.Lock()
        self._queue: dict[str, dict[str, Any]] = {}
        super().__init__(server_address, MockMuseRequestHandler)

    def enqueue(self, source: str, question: str) -> dict[str, Any]:
        now = time.monotonic()
        item = {
            "id": f"mock-{uuid.uuid4().hex[:12]}",
            "source": source,
            "status": "pending",
            "reply": "",
            "acked": False,
            "created_at": now,
            "ready_at": now + self.answer_delay_sec,
            "question_chars": len(question),
        }
        with self._lock:
            self._queue[item["id"]] = item
        return dict(item)

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            item = self._queue.get(item_id)
            if item is None:
                return None
            if item["status"] == "pending" and time.monotonic() >= item["ready_at"]:
                item["status"] = "answered"
                item["reply"] = (
                    f"Museモックの返答です（{item['question_chars']}文字の依頼を受け取りました）。"
                )
            return dict(item)

    def ack_item(self, item_id: str) -> tuple[int, dict[str, Any]]:
        with self._lock:
            item = self._queue.get(item_id)
            if item is None:
                return 404, {"ok": False, "error": "queue item not found"}
            if item["status"] == "pending" and time.monotonic() >= item["ready_at"]:
                item["status"] = "answered"
                item["reply"] = (
                    f"Museモックの返答です（{item['question_chars']}文字の依頼を受け取りました）。"
                )
            if item["status"] != "answered":
                return 409, {"ok": False, "error": "queue item is not answered yet"}
            already = bool(item["acked"])
            item["acked"] = True
            return 200, {
                "ok": True,
                "id": item_id,
                "already_acked": already,
            }


class MockMuseRequestHandler(BaseHTTPRequestHandler):
    server_version = "WatchAssistantMockMuse/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def mock_server(self) -> MockMuseServer:
        return self.server  # type: ignore[return-value]

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": "watch-assistant-mock-muse",
                    "serverTime": utc_now_iso(),
                },
            )
            return
        if parsed.path == "/api/muse-queue/item":
            if not self._authorized():
                self._send_json(401, {"ok": False, "error": "invalid or missing token"})
                return
            params = parse_qs(parsed.query)
            item_id = (params.get("id") or [""])[0].strip()
            if not item_id:
                self._send_json(400, {"ok": False, "error": "id is required"})
                return
            item = self.mock_server.get_item(item_id)
            if item is None:
                self._send_json(404, {"ok": False, "error": "queue item not found"})
                return
            LOG.info(
                "queue item id=%s source=%s status=%s acked=%s",
                item["id"],
                item["source"],
                item["status"],
                item["acked"],
            )
            self._send_json(
                200,
                {
                    "ok": True,
                    "id": item["id"],
                    "source": item["source"],
                    "status": item["status"],
                    "reply": item["reply"],
                    "acked": item["acked"],
                    "serverTime": utc_now_iso(),
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        started = time.perf_counter()
        path = urlparse(self.path).path
        if path == "/api/chat":
            self._handle_chat(started)
            return
        if path == "/api/muse-queue/ack":
            self._handle_ack()
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def _handle_chat(self, started: float) -> None:
        if not self._authorized():
            self._send_json(401, {"ok": False, "error": "invalid or missing token"})
            return
        payload = self._read_json_object()
        if payload is None:
            return
        source = payload.get("source")
        text = payload.get("text")
        if not isinstance(source, str) or source not in ALLOWED_SOURCES:
            self._send_json(400, {"ok": False, "error": "source must be watch or earbuds"})
            return
        if not isinstance(text, str) or not text.strip():
            self._send_json(400, {"ok": False, "error": "text is required"})
            return
        clean_text = text.strip()
        latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        if self.mock_server.dispatch_trigger and self.mock_server.dispatch_trigger in clean_text:
            item = self.mock_server.enqueue(source, clean_text)
            LOG.info(
                "chat dispatched source=%s chars=%d queue_id=%s",
                source,
                len(clean_text),
                item["id"],
            )
            self._send_json(
                200,
                {
                    "ok": True,
                    "reply": "Museに投げ込みました。あとで返答します。",
                    "dispatched": True,
                    "queue_id": item["id"],
                    "backendLatencyMs": latency_ms,
                    "serverTime": utc_now_iso(),
                },
            )
            return
        LOG.info("chat immediate source=%s chars=%d", source, len(clean_text))
        self._send_json(
            200,
            {
                "ok": True,
                "reply": f"モック応答: {clean_text}",
                "dispatched": False,
                "queue_id": None,
                "backendLatencyMs": latency_ms,
                "serverTime": utc_now_iso(),
            },
        )

    def _handle_ack(self) -> None:
        if not self._authorized():
            self._send_json(401, {"ok": False, "error": "invalid or missing token"})
            return
        payload = self._read_json_object()
        if payload is None:
            return
        item_id = payload.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            self._send_json(400, {"ok": False, "error": "id is required"})
            return
        status, body = self.mock_server.ack_item(item_id.strip())
        LOG.info(
            "ack id=%s status=%d already=%s",
            item_id.strip(),
            status,
            body.get("already_acked", False),
        )
        self._send_json(status, body)

    def _read_json_object(self) -> dict[str, Any] | None:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._send_json(411, {"ok": False, "error": "Content-Length is required"})
            return None
        try:
            length = int(raw_length)
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
            return None
        if length <= 0:
            self._send_json(400, {"ok": False, "error": "empty body"})
            return None
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"ok": False, "error": "request body too large"})
            return None
        body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"ok": False, "error": "invalid JSON body"})
            return None
        if not isinstance(payload, dict):
            self._send_json(400, {"ok": False, "error": "JSON object expected"})
            return None
        return payload

    def _authorized(self) -> bool:
        expected = self.mock_server.token
        if not expected:
            return True
        header = self.headers.get("Authorization", "")
        prefix = "Bearer "
        if not header.startswith(prefix):
            return False
        provided = header[len(prefix):].strip()
        return hmac.compare_digest(provided, expected)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        LOG.info("%s %s", self.address_string(), format % args)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Watch Assistant mock Muse backend")
    parser.add_argument(
        "--host",
        default=os.environ.get("MOCK_MUSE_HOST", "127.0.0.1"),
        help="bind address (default: 127.0.0.1, or MOCK_MUSE_HOST)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MOCK_MUSE_PORT", "8787")),
        help="bind port (default: 8787, or MOCK_MUSE_PORT)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("MOCK_MUSE_TOKEN", ""),
        help="optional bearer token (default: empty, or MOCK_MUSE_TOKEN)",
    )
    parser.add_argument(
        "--answer-delay",
        type=float,
        default=float(os.environ.get("MOCK_ANSWER_DELAY_SEC", "5")),
        help="seconds before a queued item becomes answered (default: 5)",
    )
    parser.add_argument(
        "--trigger",
        default=os.environ.get("MOCK_DISPATCH_TRIGGER", DEFAULT_DISPATCH_TRIGGER),
        help="substring that triggers a dispatched (queued) reply",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    args = parse_args()
    server = MockMuseServer(
        (args.host, args.port),
        token=args.token,
        answer_delay_sec=args.answer_delay,
        dispatch_trigger=args.trigger,
    )
    LOG.info(
        "listening on http://%s:%d token_required=%s answer_delay_sec=%s",
        args.host,
        args.port,
        bool(args.token),
        server.answer_delay_sec,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOG.info("shutting down")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
