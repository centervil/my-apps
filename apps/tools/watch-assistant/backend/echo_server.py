#!/usr/bin/env python3
"""Prototype echo backend for Watch Assistant.

Only the Python standard library is used. The server listens on the given
host/port, validates an optional bearer token, echoes the received text, and
returns latency/server-time metadata. See README.md for how to run it.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

LOG = logging.getLogger("watch_assistant.echo")

MAX_BODY_BYTES = 16 * 1024


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class EchoServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], token: str = "") -> None:
        self.token = token
        super().__init__(server_address, EchoRequestHandler)


class EchoRequestHandler(BaseHTTPRequestHandler):
    server_version = "WatchAssistantEcho/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def echo_server(self) -> EchoServer:
        return self.server  # type: ignore[return-value]

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send_json(
                200,
                {"ok": True, "service": "watch-assistant-echo", "serverTime": utc_now_iso()},
            )
            return
        self._send_error_json(404, "NOT_FOUND", "not found")

    def do_POST(self) -> None:  # noqa: N802
        started = time.perf_counter()
        path = self.path.split("?", 1)[0]
        if path != "/assistant/request":
            self._send_error_json(404, "NOT_FOUND", "not found")
            return
        if not self._authorized():
            self._send_error_json(401, "UNAUTHORIZED", "invalid or missing token", request_id="")
            return
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._send_error_json(411, "LENGTH_REQUIRED", "Content-Length is required", request_id="")
            return
        try:
            length = int(raw_length)
        except ValueError:
            self._send_error_json(400, "BAD_REQUEST", "invalid Content-Length", request_id="")
            return
        if length <= 0:
            self._send_error_json(400, "BAD_REQUEST", "empty body", request_id="")
            return
        if length > MAX_BODY_BYTES:
            self._send_error_json(413, "PAYLOAD_TOO_LARGE", "request body too large", request_id="")
            return
        body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_error_json(400, "BAD_REQUEST", "invalid JSON body", request_id="")
            return
        if not isinstance(payload, dict):
            self._send_error_json(400, "BAD_REQUEST", "JSON object expected", request_id="")
            return
        request_id = payload.get("id")
        text = payload.get("text")
        if not isinstance(request_id, str) or not request_id.strip():
            self._send_error_json(400, "BAD_REQUEST", "id is required", request_id="")
            return
        if not isinstance(text, str) or not text.strip():
            self._send_error_json(400, "BAD_REQUEST", "text is required", request_id=request_id)
            return
        reply_text = f"エコー: {text.strip()}"
        latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        LOG.info(
            "assistant request id=%s chars=%d latency_ms=%d",
            request_id,
            len(text.strip()),
            latency_ms,
        )
        self._send_json(
            200,
            {
                "id": request_id,
                "ok": True,
                "text": reply_text,
                "backendLatencyMs": latency_ms,
                "serverTime": utc_now_iso(),
            },
        )

    def _authorized(self) -> bool:
        expected = self.echo_server.token
        if not expected:
            return True
        header = self.headers.get("Authorization", "")
        prefix = "Bearer "
        if not header.startswith(prefix):
            return False
        provided = header[len(prefix):].strip()
        return hmac.compare_digest(provided, expected)

    def _send_error_json(
        self,
        status: int,
        error_code: str,
        message: str,
        request_id: str | None = None,
    ) -> None:
        self._send_json(
            status,
            {
                "id": request_id or "",
                "ok": False,
                "error": message,
                "errorCode": error_code,
                "backendLatencyMs": 0,
                "serverTime": utc_now_iso(),
            },
        )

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
    parser = argparse.ArgumentParser(description="Watch Assistant echo backend")
    parser.add_argument(
        "--host",
        default=os.environ.get("WATCH_ASSISTANT_HOST", "127.0.0.1"),
        help="bind address (default: 127.0.0.1, or WATCH_ASSISTANT_HOST)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("WATCH_ASSISTANT_PORT", "8787")),
        help="bind port (default: 8787, or WATCH_ASSISTANT_PORT)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("WATCH_ASSISTANT_TOKEN", ""),
        help="optional bearer token (default: empty, or WATCH_ASSISTANT_TOKEN)",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    args = parse_args()
    server = EchoServer((args.host, args.port), token=args.token)
    LOG.info(
        "listening on http://%s:%d token_required=%s",
        args.host,
        args.port,
        bool(args.token),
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
