from __future__ import annotations

import json
import threading
import time
import unittest
from urllib import error, parse, request

import mock_muse_server


class MockMuseServerTest(unittest.TestCase):
    def start_server(
        self,
        token: str = "",
        answer_delay: float = 0.0,
    ) -> tuple[mock_muse_server.MockMuseServer, threading.Thread, str]:
        server = mock_muse_server.MockMuseServer(
            ("127.0.0.1", 0),
            token=token,
            answer_delay_sec=answer_delay,
        )
        thread = threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.05),
            daemon=True,
        )
        thread.start()
        host, port = server.server_address[:2]
        return server, thread, f"http://{host}:{port}"

    def stop_server(self, server: mock_muse_server.MockMuseServer, thread: threading.Thread) -> None:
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

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> tuple[int, dict]:
        req = request.Request(url, method="GET", headers=headers or {})
        try:
            with request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_health(self) -> None:
        server, thread, base = self.start_server()
        try:
            status, body = self.get_json(f"{base}/health")
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])
            self.assertEqual("watch-assistant-mock-muse", body["service"])
        finally:
            self.stop_server(server, thread)

    def test_immediate_chat_for_watch_and_earbuds(self) -> None:
        server, thread, base = self.start_server()
        try:
            for source in ("watch", "earbuds"):
                status, body = self.post_json(
                    f"{base}/api/chat",
                    {"source": source, "text": "今の時間は？"},
                )
                self.assertEqual(200, status)
                self.assertTrue(body["ok"])
                self.assertFalse(body["dispatched"])
                self.assertIsNone(body["queue_id"])
                self.assertEqual("モック応答: 今の時間は？", body["reply"])
        finally:
            self.stop_server(server, thread)

    def test_dispatched_reply_requires_polling_then_ack_is_idempotent(self) -> None:
        server, thread, base = self.start_server(answer_delay=0.15)
        try:
            status, chat = self.post_json(
                f"{base}/api/chat",
                {"source": "earbuds", "text": "これに投げ込みで答えて"},
            )
            self.assertEqual(200, status)
            self.assertTrue(chat["dispatched"])
            queue_id = chat["queue_id"]
            self.assertTrue(queue_id)
            self.assertTrue(chat["reply"])

            status, ack_pending = self.post_json(f"{base}/api/muse-queue/ack", {"id": queue_id})
            self.assertEqual(409, status)
            self.assertFalse(ack_pending["ok"])

            query = parse.urlencode({"id": queue_id})
            status, pending = self.get_json(f"{base}/api/muse-queue/item?{query}")
            self.assertEqual(200, status)
            self.assertEqual("pending", pending["status"])
            self.assertEqual("earbuds", pending["source"])
            self.assertEqual("", pending["reply"])

            time.sleep(0.2)
            status, answered = self.get_json(f"{base}/api/muse-queue/item?{query}")
            self.assertEqual(200, status)
            self.assertEqual("answered", answered["status"])
            self.assertTrue(answered["reply"])
            self.assertFalse(answered["acked"])

            status, ack = self.post_json(f"{base}/api/muse-queue/ack", {"id": queue_id})
            self.assertEqual(200, status)
            self.assertTrue(ack["ok"])
            self.assertFalse(ack["already_acked"])

            status, ack_again = self.post_json(f"{base}/api/muse-queue/ack", {"id": queue_id})
            self.assertEqual(200, status)
            self.assertTrue(ack_again["ok"])
            self.assertTrue(ack_again["already_acked"])

            status, after = self.get_json(f"{base}/api/muse-queue/item?{query}")
            self.assertEqual(200, status)
            self.assertTrue(after["acked"])
        finally:
            self.stop_server(server, thread)

    def test_validation_and_not_found(self) -> None:
        server, thread, base = self.start_server()
        try:
            status, body = self.post_json(f"{base}/api/chat", {"source": "watch"})
            self.assertEqual(400, status)
            self.assertFalse(body["ok"])

            status, body = self.post_json(f"{base}/api/chat", {"source": "other", "text": "x"})
            self.assertEqual(400, status)

            status, body = self.post_json(f"{base}/api/chat", ["not", "object"])
            self.assertEqual(400, status)

            status, body = self.post_json(f"{base}/api/muse-queue/ack", {"id": "missing"})
            self.assertEqual(404, status)
            self.assertFalse(body["ok"])

            status, body = self.post_json(f"{base}/api/muse-queue/ack", {})
            self.assertEqual(400, status)

            query = parse.urlencode({"id": "missing"})
            status, body = self.get_json(f"{base}/api/muse-queue/item?{query}")
            self.assertEqual(404, status)
            status, body = self.get_json(f"{base}/api/muse-queue/item")
            self.assertEqual(400, status)
        finally:
            self.stop_server(server, thread)

    def test_token_required(self) -> None:
        server, thread, base = self.start_server(token="secret-token")
        try:
            status, body = self.post_json(f"{base}/api/chat", {"source": "watch", "text": "hi"})
            self.assertEqual(401, status)
            self.assertFalse(body["ok"])

            headers = {"Authorization": "Bearer secret-token"}
            status, body = self.post_json(
                f"{base}/api/chat",
                {"source": "watch", "text": "hi"},
                headers=headers,
            )
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])

            status, body = self.get_json(
                f"{base}/api/muse-queue/item?id=x",
                headers={"Authorization": "Bearer wrong"},
            )
            self.assertEqual(401, status)
        finally:
            self.stop_server(server, thread)


if __name__ == "__main__":
    unittest.main()
