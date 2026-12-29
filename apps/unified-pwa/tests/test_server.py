from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib import error, request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402


class FakeResponse:
    def __init__(self, payload: object) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def read(self) -> bytes:
        return self._body


class UnifiedPwaServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.waiting_path = self.root / "waiting.json"
        self.status_path = self.root / "status.json"
        self.manga_path = self.root / "manga.json"
        self.checks_path = self.root / "checks.json"
        self.chat_sessions_path = self.root / "chat-sessions.json"
        self.chat_context_path = self.root / "context.md"
        self.muse_queue_path = self.root / "muse-queue.json"
        self.write_json(
            self.waiting_path,
            {
                "next_number": 3,
                "items": [
                    {
                        "number": 10,
                        "title": "対応待ちA",
                        "thread": "[一時] スレッドA",
                        "note": "内部メモ secret-note",
                        "chat_id": "chat-secret",
                        "source_seq": 123,
                        "checked_through_seq": 456,
                    },
                    {"number": 11, "title": "対応待ちB", "thread": "[目標] スレッドB"},
                ],
            },
        )
        self.write_json(
            self.status_path,
            {
                "generated_at": "2026-12-29T21:00:00+09:00",
                "items": [
                    {
                        "id": "done-old",
                        "kind": "decision",
                        "title": "古い完了",
                        "status": "done",
                        "completed_at": "2026-12-01",
                        "next_action": None,
                        "updated_at": "2026-12-01T10:00:00+09:00",
                    },
                    {
                        "id": "done-new",
                        "kind": "routine",
                        "title": "新しい完了",
                        "status": "done",
                        "completed_at": "2026-12-28",
                        "next_action": {"what": "次回確認"},
                        "updated_at": "2026-12-28T22:00:00+09:00",
                    },
                    {
                        "id": "done-newer",
                        "kind": "routine",
                        "title": "最新の完了",
                        "status": "done",
                        "completed_at": "2026-12-29",
                        "updated_at": "2026-12-29T05:00:00+09:00",
                    },
                    {
                        "id": "stuck-1",
                        "kind": "routine",
                        "title": "止まっているもの",
                        "status": "stuck",
                        "status_label": "未定着",
                        "next_action": {"what": "仕組みを検討"},
                    },
                    {
                        "id": "approval-1",
                        "kind": "decision",
                        "title": "承認待ちのもの",
                        "status": "decision_needed",
                        "next_action": "承認してください",
                        "due": "2026-12-31",
                    },
                    {
                        "id": "active-1",
                        "kind": "routine",
                        "title": "進行中のもの",
                        "status": "in_progress",
                        "status_label": "本日分完了",
                    },
                ],
            },
        )
        self.write_json(
            self.manga_path,
            {
                "items": [
                    {
                        "id": "m1",
                        "title": "作品1",
                        "url": "https://example.com/m1",
                        "note": "メモ1",
                    },
                    {
                        "id": "m2",
                        "title": "作品2",
                        "url": "javascript:alert(1)",
                        "note": "メモ2",
                    },
                ]
            },
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_json(self, path: Path, payload: object) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def make_config(self) -> server.Config:
        return server.Config(
            waiting_path=self.waiting_path,
            status_path=self.status_path,
            manga_path=self.manga_path,
            checks_path=self.checks_path,
            public_dir=server.DEFAULT_PUBLIC_DIR,
            opencode_base_url="http://opencode.test:3002/",
            opencode_timeout=5.0,
            chat_sessions_path=self.chat_sessions_path,
            chat_context_path=self.chat_context_path,
            chat_directory=str(self.root),
            muse_queue_path=self.muse_queue_path,
        )

    def start_server(self, config: server.Config | None = None):
        cfg = config or self.make_config()
        httpd = server.UnifiedServer(("127.0.0.1", 0), cfg)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        host, port = httpd.server_address[:2]
        return httpd, thread, f"http://{host}:{port}"

    def stop_server(self, httpd, thread) -> None:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)

    def get_json(self, url: str) -> tuple[int, dict]:
        try:
            with request.urlopen(url, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def post_json(self, url: str, payload: object) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_healthz(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.get_json(f"{base}/healthz")
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])
            self.assertEqual("unified-pwa", body["service"])
        finally:
            self.stop_server(httpd, thread)

    def test_state_aggregates_sources_and_hides_waiting_internals(self) -> None:
        state = server.build_state(self.make_config())
        self.assertIn("generated_at", state)
        self.assertEqual([], state["warnings"])

        self.assertEqual(2, len(state["waiting"]))
        first = state["waiting"][0]
        self.assertEqual({"number", "title", "thread", "checked"}, set(first.keys()))
        self.assertEqual(10, first["number"])
        self.assertEqual("対応待ちA", first["title"])
        self.assertEqual("[一時] スレッドA", first["thread"])
        self.assertFalse(first["checked"])
        serialized = json.dumps(state, ensure_ascii=False)
        self.assertNotIn("secret-note", serialized)
        self.assertNotIn("chat-secret", serialized)
        self.assertNotIn("source_seq", serialized)
        self.assertNotIn("checked_through_seq", serialized)

        overnight = state["overnight"]
        self.assertEqual(["done-newer", "done-new", "done-old"], [i["id"] for i in overnight["done"]])
        self.assertEqual("次回確認", overnight["done"][1]["next_action"])
        self.assertEqual(["stuck-1"], [i["id"] for i in overnight["failed"]])
        self.assertEqual(["approval-1"], [i["id"] for i in overnight["approval"]])
        self.assertEqual("承認してください", overnight["approval"][0]["next_action"])
        self.assertEqual("2026-12-31", overnight["approval"][0]["due"])

        self.assertEqual(6, len(state["ops"]))
        active = next(i for i in state["ops"] if i["id"] == "active-1")
        self.assertEqual("本日分完了", active["status_label"])

        self.assertEqual(2, len(state["manga"]))
        self.assertEqual("https://example.com/m1", state["manga"][0]["url"])
        self.assertEqual("", state["manga"][1]["url"])
        self.assertFalse(state["manga"][0]["checked"])

        self.assertEqual({"waiting": 2, "approval": 1}, state["counts"])

    def test_overnight_done_is_limited_to_recent_entries(self) -> None:
        items = [
            {
                "id": f"done-{n}",
                "title": f"完了{n}",
                "status": "done",
                "completed_at": f"2026-12-{n:02d}",
            }
            for n in range(1, 9)
        ]
        self.write_json(self.status_path, {"items": items})
        state = server.build_state(self.make_config())
        done = state["overnight"]["done"]
        self.assertEqual(server.OVERNIGHT_DONE_LIMIT, len(done))
        self.assertEqual([f"done-{n}" for n in range(8, 3, -1)], [i["id"] for i in done])

    def test_missing_and_corrupt_files_return_warnings_without_crashing(self) -> None:
        self.waiting_path.unlink()
        self.status_path.write_text("{broken", encoding="utf-8")
        self.manga_path.unlink()

        state = server.build_state(self.make_config())
        self.assertEqual([], state["waiting"])
        self.assertEqual({"done": [], "failed": [], "approval": []}, state["overnight"])
        self.assertEqual([], state["ops"])
        self.assertEqual([], state["manga"])
        self.assertEqual(3, len(state["warnings"]))
        joined = "\n".join(state["warnings"])
        self.assertIn("waiting.json", joined)
        self.assertIn("status.json", joined)
        self.assertIn("manga.json", joined)

    def test_check_persists_and_updates_state_without_touching_ledger(self) -> None:
        original_ledger = self.waiting_path.read_text(encoding="utf-8")
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(
                f"{base}/api/check",
                {"kind": "waiting", "id": 10, "checked": True},
            )
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])
            saved = json.loads(self.checks_path.read_text(encoding="utf-8"))
            self.assertTrue(saved["waiting"]["10"])

            _, state = self.get_json(f"{base}/api/state")
            item = next(i for i in state["waiting"] if i["number"] == 10)
            self.assertTrue(item["checked"])
            self.assertEqual(1, state["counts"]["waiting"])

            status, _ = self.post_json(
                f"{base}/api/check",
                {"kind": "manga", "id": "m1", "checked": True},
            )
            self.assertEqual(200, status)
            _, state = self.get_json(f"{base}/api/state")
            manga_item = next(i for i in state["manga"] if i["id"] == "m1")
            self.assertTrue(manga_item["checked"])

            status, _ = self.post_json(
                f"{base}/api/check",
                {"kind": "waiting", "id": 10, "checked": False},
            )
            self.assertEqual(200, status)
            saved = json.loads(self.checks_path.read_text(encoding="utf-8"))
            self.assertNotIn("10", saved["waiting"])
            self.assertEqual(original_ledger, self.waiting_path.read_text(encoding="utf-8"))
        finally:
            self.stop_server(httpd, thread)

    def test_check_rejects_invalid_payloads(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            for payload in (
                {"kind": "other", "id": 1, "checked": True},
                {"kind": "waiting", "id": 1, "checked": "yes"},
                {"kind": "waiting", "checked": True},
            ):
                status, body = self.post_json(f"{base}/api/check", payload)
                self.assertEqual(400, status)
                self.assertFalse(body["ok"])
        finally:
            self.stop_server(httpd, thread)

    def test_chat_creates_session_and_posts_message_with_prefix(self) -> None:
        calls: list[tuple[str, dict]] = []

        def fake_urlopen(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8")) if req.data else {}
            calls.append((req.full_url, payload))
            if req.full_url.startswith("http://opencode.test:3002/session?directory="):
                return FakeResponse({"id": "ses-123"})
            if req.full_url.startswith("http://opencode.test:3002/session/ses-123/message?directory="):
                return FakeResponse(
                    {"parts": [{"type": "text", "text": "こんにちは"}, {"type": "text", "text": "！"}]}
                )
            raise AssertionError(f"unexpected url {req.full_url}")

        httpd, thread, base = self.start_server()
        try:
            with mock.patch.object(server, "urlopen", side_effect=fake_urlopen):
                status, body = self.post_json(
                    f"{base}/api/chat",
                    {"source": "unified-pwa", "text": "状況は？"},
                )
            self.assertEqual(200, status)
            self.assertEqual("こんにちは！", body["reply"])
            self.assertEqual("ses-123", body["session_id"])
            self.assertEqual(2, len(calls))
            self.assertTrue(calls[0][0].startswith("http://opencode.test:3002/session?directory="))
            message_payload = calls[1][1]
            parts = message_payload["parts"]
            self.assertEqual(1, len(parts))
            self.assertEqual("text", parts[0]["type"])
            self.assertTrue(parts[0]["text"].startswith(server.SOURCE_PREFIXES["unified-pwa"]))
            self.assertTrue(parts[0]["text"].endswith("状況は？"))
        finally:
            self.stop_server(httpd, thread)

    def test_chat_reuses_session_id_and_routes_watch_assistant_source(self) -> None:
        calls: list[tuple[str, dict]] = []

        def fake_urlopen(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8")) if req.data else {}
            calls.append((req.full_url, payload))
            return FakeResponse({"text": "了解"})

        with mock.patch.object(server, "urlopen", side_effect=fake_urlopen):
            result = server.handle_chat(
                self.make_config(),
                {"source": "watch-assistant", "text": "3分タイマー", "session_id": "ses-9"},
            )
        self.assertEqual("了解", result["reply"])
        self.assertEqual("ses-9", result["session_id"])
        self.assertEqual(1, len(calls))
        self.assertTrue(
            calls[0][0].startswith(
                "http://opencode.test:3002/session/ses-9/message?directory="
            )
        )
        self.assertTrue(
            calls[0][1]["parts"][0]["text"].startswith(server.SOURCE_PREFIXES["watch-assistant"])
        )

    def test_chat_returns_json_errors_without_crashing(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(f"{base}/api/chat", {"source": "unified-pwa", "text": ""})
            self.assertEqual(400, status)
            self.assertFalse(body["ok"])

            status, body = self.post_json(f"{base}/api/chat", {"source": "unknown", "text": "hi"})
            self.assertEqual(400, status)
            self.assertFalse(body["ok"])

            with mock.patch.object(
                server,
                "urlopen",
                side_effect=error.URLError(ConnectionRefusedError("refused")),
            ):
                status, body = self.post_json(
                    f"{base}/api/chat",
                    {"source": "unified-pwa", "text": "hi", "session_id": "ses-1"},
                )
            self.assertEqual(502, status)
            self.assertFalse(body["ok"])
            self.assertIn("error", body)
            self.assertEqual("ses-1", body["session_id"])

            with mock.patch.object(server, "urlopen", side_effect=TimeoutError("timed out")):
                status, body = self.post_json(
                    f"{base}/api/chat",
                    {"source": "unified-pwa", "text": "hi", "session_id": "ses-1"},
                )
            self.assertEqual(504, status)
            self.assertFalse(body["ok"])
            self.assertIn("error", body)

            fake_http_error = error.HTTPError(
                "http://opencode.test:3002/session",
                500,
                "server error",
                hdrs=None,
                fp=None,
            )
            with mock.patch.object(server, "urlopen", side_effect=fake_http_error):
                status, body = self.post_json(
                    f"{base}/api/chat",
                    {"source": "unified-pwa", "text": "hi"},
                )
            self.assertEqual(502, status)
            self.assertFalse(body["ok"])
            self.assertIn("error", body)
        finally:
            self.stop_server(httpd, thread)

    def test_chat_persistent_session_injects_context_and_reuses(self) -> None:
        self.chat_context_path.write_text("好み: チェックだけ・非同期", encoding="utf-8")
        calls: list[tuple[str, dict]] = []

        def fake_urlopen(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8")) if req.data else {}
            calls.append((req.full_url, payload))
            if "/session?" in req.full_url:
                return FakeResponse({"id": "ses-persist"})
            return FakeResponse({"parts": [{"type": "text", "text": "了解"}]})

        config = self.make_config()
        with mock.patch.object(server, "urlopen", side_effect=fake_urlopen):
            first = server.handle_chat(config, {"source": "unified-pwa", "text": "やあ"})
            second = server.handle_chat(config, {"source": "unified-pwa", "text": "続き"})
        self.assertEqual("ses-persist", first["session_id"])
        self.assertEqual("ses-persist", second["session_id"])
        # create + context injection + message, then message only (session reused)
        self.assertEqual(4, len(calls))
        inject_payload = calls[1][1]
        self.assertTrue(inject_payload["noReply"])
        self.assertIn("チェックだけ・非同期", inject_payload["parts"][0]["text"])
        saved = json.loads(self.chat_sessions_path.read_text(encoding="utf-8"))
        self.assertEqual("ses-persist", saved["unified-pwa"]["session_id"])
        self.assertTrue(saved["unified-pwa"]["context_hash"])

        # context change starts a fresh session
        self.chat_context_path.write_text("好み: 更新された文脈", encoding="utf-8")
        calls.clear()
        with mock.patch.object(server, "urlopen", side_effect=fake_urlopen):
            server.handle_chat(config, {"source": "unified-pwa", "text": "新文脈で"})
        self.assertIn("/session?", calls[0][0])

    def test_chat_history_strips_context_and_prefix(self) -> None:
        self.chat_sessions_path.write_text(
            json.dumps({"unified-pwa": {"session_id": "ses-h", "context_hash": "x"}}),
            encoding="utf-8",
        )

        def fake_urlopen(req, timeout=None):
            return FakeResponse(
                [
                    {
                        "info": {"role": "user"},
                        "parts": [{"type": "text", "text": "【文脈注入】秘密の前提"}],
                    },
                    {
                        "info": {"role": "user"},
                        "parts": [
                            {
                                "type": "text",
                                "text": server.SOURCE_PREFIXES["unified-pwa"] + "質問です",
                            }
                        ],
                    },
                    {
                        "info": {"role": "assistant"},
                        "parts": [{"type": "text", "text": "答えです"}],
                    },
                ]
            )

        with mock.patch.object(server, "urlopen", side_effect=fake_urlopen):
            history = server.chat_history(self.make_config(), "unified-pwa")
        self.assertEqual(
            [
                {"role": "user", "text": "質問です"},
                {"role": "assistant", "text": "答えです"},
            ],
            history["messages"],
        )

    def test_muse_queue_roundtrip(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(f"{base}/api/muse-queue", {"text": "Museへの質問"})
            self.assertEqual(200, status)
            self.assertEqual("pending", body["status"])
            item_id = body["id"]

            status, pending = self.get_json(f"{base}/api/muse-queue/pending")
            self.assertEqual(200, status)
            self.assertEqual(1, len(pending["items"]))
            self.assertEqual("Museへの質問", pending["items"][0]["text"])

            status, body = self.post_json(
                f"{base}/api/muse-queue/reply", {"id": item_id, "reply": "Museの返答"}
            )
            self.assertEqual(200, status)
            self.assertEqual("answered", body["status"])

            status, listing = self.get_json(f"{base}/api/muse-queue")
            self.assertEqual("answered", listing["items"][0]["status"])
            self.assertEqual("Museの返答", listing["items"][0]["reply"])

            status, pending = self.get_json(f"{base}/api/muse-queue/pending")
            self.assertEqual(0, len(pending["items"]))

            status, _ = self.post_json(f"{base}/api/muse-queue", {"text": ""})
            self.assertEqual(400, status)
            status, _ = self.post_json(
                f"{base}/api/muse-queue/reply", {"id": "nope", "reply": "x"}
            )
            self.assertEqual(404, status)
        finally:
            self.stop_server(httpd, thread)


if __name__ == "__main__":
    unittest.main()
