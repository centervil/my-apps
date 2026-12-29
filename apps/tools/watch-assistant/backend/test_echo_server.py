from __future__ import annotations

import json
import threading
import unittest
from urllib import error, request

import echo_server


class EchoServerTest(unittest.TestCase):
    def start_server(self, token: str = "") -> tuple[echo_server.EchoServer, threading.Thread, str]:
        server = echo_server.EchoServer(("127.0.0.1", 0), token=token)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        return server, thread, f"http://{host}:{port}"

    def stop_server(self, server: echo_server.EchoServer, thread: threading.Thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    def post_json(
        self,
        url: str,
        payload: object,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_health(self) -> None:
        server, thread, base = self.start_server()
        try:
            with request.urlopen(f"{base}/health", timeout=5) as response:
                self.assertEqual(200, response.status)
                body = json.loads(response.read().decode("utf-8"))
                self.assertTrue(body["ok"])
                self.assertEqual("watch-assistant-echo", body["service"])
        finally:
            self.stop_server(server, thread)

    def test_echo_returns_text_and_metadata(self) -> None:
        server, thread, base = self.start_server()
        try:
            status, body = self.post_json(
                f"{base}/assistant/request",
                {"id": "req-1", "text": "今日の予定は？"},
            )
            self.assertEqual(200, status)
            self.assertEqual("req-1", body["id"])
            self.assertTrue(body["ok"])
            self.assertEqual("エコー: 今日の予定は？", body["text"])
            self.assertIsInstance(body["backendLatencyMs"], int)
            self.assertTrue(body["serverTime"].endswith("Z"))
        finally:
            self.stop_server(server, thread)

    def test_token_is_required_when_configured(self) -> None:
        server, thread, base = self.start_server(token="secret-token")
        try:
            status, body = self.post_json(
                f"{base}/assistant/request",
                {"id": "req-2", "text": "hello"},
            )
            self.assertEqual(401, status)
            self.assertFalse(body["ok"])
            self.assertEqual("UNAUTHORIZED", body["errorCode"])

            status, body = self.post_json(
                f"{base}/assistant/request",
                {"id": "req-3", "text": "hello"},
                headers={"Authorization": "Bearer wrong"},
            )
            self.assertEqual(401, status)

            status, body = self.post_json(
                f"{base}/assistant/request",
                {"id": "req-4", "text": "hello"},
                headers={"Authorization": "Bearer secret-token"},
            )
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])
            self.assertEqual("エコー: hello", body["text"])
        finally:
            self.stop_server(server, thread)

    def test_rejects_invalid_json_and_missing_fields(self) -> None:
        server, thread, base = self.start_server()
        try:
            req = request.Request(
                f"{base}/assistant/request",
                data=b"{not json",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(error.HTTPError) as ctx:
                request.urlopen(req, timeout=5)
            self.assertEqual(400, ctx.exception.code)
            body = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertEqual("BAD_REQUEST", body["errorCode"])

            status, body = self.post_json(f"{base}/assistant/request", {"id": "req-5"})
            self.assertEqual(400, status)
            self.assertEqual("req-5", body["id"])
            self.assertEqual("BAD_REQUEST", body["errorCode"])

            status, body = self.post_json(f"{base}/assistant/request", {"text": "hello"})
            self.assertEqual(400, status)
            self.assertEqual("BAD_REQUEST", body["errorCode"])

            status, body = self.post_json(f"{base}/assistant/request", ["not", "object"])
            self.assertEqual(400, status)
        finally:
            self.stop_server(server, thread)

    def test_rejects_unknown_path_and_large_body(self) -> None:
        server, thread, base = self.start_server()
        try:
            status, body = self.post_json(f"{base}/unknown", {"id": "x", "text": "y"})
            self.assertEqual(404, status)
            self.assertEqual("NOT_FOUND", body["errorCode"])
            with self.assertRaises(error.HTTPError) as ctx:
                request.urlopen(f"{base}/health-unknown", timeout=5)
            self.assertEqual(404, ctx.exception.code)

            big = "a" * (echo_server.MAX_BODY_BYTES + 1)
            status, body = self.post_json(f"{base}/assistant/request", {"id": "x", "text": big})
            self.assertEqual(413, status)
            self.assertEqual("PAYLOAD_TOO_LARGE", body["errorCode"])
        finally:
            self.stop_server(server, thread)


if __name__ == "__main__":
    unittest.main()
