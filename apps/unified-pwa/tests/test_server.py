from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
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
        self.chat_log_path = self.root / "chat-log.json"
        self.muse_queue_path = self.root / "muse-queue.json"
        self.activity_log_path = self.root / "activity-log.jsonl"
        self.agent_events_path = self.root / "agent-events.jsonl"
        self.screen_state_path = self.root / "screen-state.json"
        self.public_dir = self.root / "public"
        self.public_dir.mkdir()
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
                        "completed_at": (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(),
                        "next_action": None,
                        "updated_at": "2026-12-01T10:00:00+09:00",
                    },
                    {
                        "id": "done-new",
                        "kind": "routine",
                        "title": "新しい完了",
                        "status": "done",
                        "completed_at": (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat(),
                        "next_action": {"what": "次回確認"},
                        "updated_at": "2026-12-28T22:00:00+09:00",
                    },
                    {
                        "id": "done-newer",
                        "kind": "routine",
                        "title": "最新の完了",
                        "status": "done",
                        "completed_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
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
            public_dir=self.public_dir,
            opencode_base_url="http://opencode.test:3002/",
            opencode_timeout=5.0,
            chat_log_path=self.chat_log_path,
            chat_directory=str(self.root),
            repo_dir=self.root,
            muse_queue_path=self.muse_queue_path,
            activity_log_path=self.activity_log_path,
            agent_events_path=self.agent_events_path,
            screen_state_path=self.screen_state_path,
            manga_cards_path=self.root / "manga-cards.json",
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
        self.assertEqual(
            {"number", "title", "thread", "due", "checked"}, set(first.keys())
        )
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
        self.assertEqual(["done-newer", "done-new"], [i["id"] for i in overnight["done"]])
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
        now = datetime.now(timezone.utc)
        items = [
            {
                "id": f"done-{n}",
                "title": f"完了{n}",
                "status": "done",
                "completed_at": (now - timedelta(hours=n)).isoformat(),
            }
            for n in range(1, 9)
        ]
        items.append(
            {
                "id": "done-ancient",
                "title": "昔の完了",
                "status": "done",
                "completed_at": (now - timedelta(days=30)).isoformat(),
            }
        )
        self.write_json(self.status_path, {"items": items})
        state = server.build_state(self.make_config())
        done = state["overnight"]["done"]
        self.assertEqual(server.OVERNIGHT_DONE_LIMIT, len(done))
        self.assertEqual([f"done-{n}" for n in range(1, 6)], [i["id"] for i in done])

    def test_ops_excludes_waiting_ledger_and_marks_stale_items(self) -> None:
        # 2026-12-31 feedback: weeks-old items led 状態 and read as current.
        # waiting-* duplicates 要対応 with the ledger mtime as fake freshness;
        # old items must carry age/stale so the UI can label them.
        now = datetime.now(timezone.utc)
        items = [
            {
                "id": "waiting-10",
                "kind": "task",
                "title": "台帳項目",
                "status": "waiting",
                "updated_at": now.isoformat(),
            },
            {
                "id": "routine-ancient",
                "kind": "routine",
                "title": "何週間も前の項目",
                "status": "waiting",
                "updated_at": (now - timedelta(days=43)).isoformat(),
            },
            {
                "id": "routine-fresh",
                "kind": "routine",
                "title": "今日の項目",
                "status": "in_progress",
                "updated_at": now.isoformat(),
            },
            {
                "id": "issue-old-decision",
                "kind": "decision",
                "title": "古い承諾待ち",
                "status": "decision_needed",
                "updated_at": (now - timedelta(days=20)).isoformat(),
            },
        ]
        self.write_json(self.status_path, {"items": items})
        state = server.build_state(self.make_config())
        self.assertEqual(
            ["routine-fresh", "issue-old-decision", "routine-ancient"],
            [i["id"] for i in state["ops"]],
        )
        ancient = state["ops"][-1]
        self.assertEqual(43, ancient["age_days"])
        self.assertTrue(ancient["stale"])
        self.assertFalse(state["ops"][0]["stale"])
        approval = state["overnight"]["approval"]
        self.assertEqual(["issue-old-decision"], [i["id"] for i in approval])
        self.assertTrue(approval[0]["stale"])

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

    def _fake_opencode(self, reply_text: str, calls: list) -> object:
        counter = {"n": 0}

        def fake_urlopen(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8")) if req.data else {}
            calls.append((req.full_url, payload))
            if "/session?" in req.full_url:
                counter["n"] += 1
                return FakeResponse({"id": f"ses-{counter['n']}"})
            return FakeResponse({"parts": [{"type": "text", "text": reply_text}]})

        return fake_urlopen

    def test_chat_is_stateless_fast_and_logs_history(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        lock = threading.RLock()
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("こんにちは！", calls)
        ):
            first = server.handle_chat(config, lock, {"source": "unified-pwa", "text": "やあ"})
            second = server.handle_chat(config, lock, {"source": "unified-pwa", "text": "続き"})
        self.assertEqual("こんにちは！", first["reply"])
        self.assertFalse(first["dispatched"])
        self.assertFalse(second["dispatched"])
        # fresh session per message, no context injection, no model override
        self.assertEqual(4, len(calls))
        self.assertIn("/session?", calls[0][0])
        self.assertIn("/session/ses-1/message", calls[1][0])
        self.assertIn("/session?", calls[2][0])
        self.assertIn("/session/ses-2/message", calls[3][0])
        self.assertNotIn("model", calls[1][1])
        self.assertTrue(
            calls[1][1]["parts"][0]["text"].startswith(server.SOURCE_PREFIXES["unified-pwa"])
        )
        history = server.chat_history(config, "unified-pwa")
        self.assertEqual(
            [
                ("user", "やあ"),
                ("assistant", "こんにちは！"),
                ("user", "続き"),
                ("assistant", "こんにちは！"),
            ],
            [(m["role"], m["text"]) for m in history["messages"]],
        )
        self.assertTrue(all(m["at"] for m in history["messages"]))
        self.assertEqual(
            {"count": 0, "oldest_created_at": None}, history["muse_pending"]
        )

    def test_chat_dispatch_marker_routes_to_muse_queue(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        lock = threading.RLock()
        with mock.patch.object(
            server,
            "urlopen",
            side_effect=self._fake_opencode(
                "[[MUSE]]\n色変更の件、引き継ぎメモです。", calls
            ),
        ):
            result = server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "この画面の色を変えて"}
            )
        self.assertTrue(result["dispatched"])
        # Display text is the fixed server-side sentence; the model's
        # handoff memo must not be shown to the user (2026-12-31).
        self.assertEqual(server.DISPATCH_INTERIM, result["reply"])
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual(1, len(pending))
        self.assertEqual("この画面の色を変えて", pending[0]["text"])
        self.assertEqual("色変更の件、引き継ぎメモです。", pending[0]["handoff_note"])
        self.assertEqual(result["queue_id"], pending[0]["id"])
        history = server.chat_history(config, "unified-pwa")
        self.assertEqual("system", history["messages"][-1]["role"])
        self.assertEqual(1, history["muse_pending"]["count"])
        self.assertTrue(history["muse_pending"]["oldest_created_at"])

    def test_chat_prompt_carries_app_knowledge_and_displayed_data(self) -> None:
        # Resident agent (2026-12-31): app-closed questions are answered
        # in-app, so the prompt must carry compact app knowledge plus a
        # summary of the displayed data, and dispatch must be the exception.
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("2件あります", calls)
        ):
            result = server.handle_chat(
                config, threading.RLock(),
                {"source": "unified-pwa", "text": "要対応は何件？"},
            )
        self.assertFalse(result["dispatched"])
        prompt = calls[1][1]["parts"][0]["text"]
        self.assertIn("常駐エージェント", prompt)
        self.assertIn("【このアプリ】", prompt)
        self.assertIn("【表示データ】", prompt)
        self.assertIn("対応待ちA", prompt)
        self.assertIn("作品1", prompt)
        self.assertIn(server.EDIT_MARKER, prompt)
        self.assertIn("アプリに閉じた話を安易にMuseへ回さない", prompt)
        # Internal ledger fields must not leak into the summary.
        self.assertNotIn("secret-note", prompt)
        self.assertNotIn("chat-secret", prompt)
        self.assertLessEqual(
            len(server.state_summary(config)), server.STATE_SUMMARY_MAX_CHARS
        )

    def test_chat_edit_marker_starts_in_app_edit_job(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        started: dict = {}

        def fake_start(cfg, lock, user_text, instruction, screen_state):
            started.update(user_text=user_text, instruction=instruction)
            return {"reply": "アプリ内で修正しています。", "dispatched": False,
                    "editing": True, "job_id": "job1"}

        with mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode(
                "[[EDIT]]\n要対応画面の見出しを大きくする", calls),
        ), mock.patch.object(server, "_start_edit_job", fake_start):
            result = server.handle_chat(
                config, threading.RLock(),
                {"source": "unified-pwa", "text": "見出し大きくして"},
            )
        self.assertTrue(result["editing"])
        self.assertFalse(result["dispatched"])
        self.assertEqual("見出し大きくして", started["user_text"])
        self.assertEqual("要対応画面の見出しを大きくする", started["instruction"])
        self.assertEqual(
            [], server.muse_queue_list(config, pending_only=True)["items"]
        )

    def _make_edit_repo(self, build_ok: bool) -> tuple[server.Config, Path]:
        repo = self.root / "repo"
        app = repo / "apps" / "unified-pwa"
        src = app / "frontend" / "src"
        src.mkdir(parents=True)
        (src / "App.tsx").write_text("old\n", encoding="utf-8")
        (app / "server.py").write_text("server\n", encoding="utf-8")
        deploy = app / "deploy"
        deploy.mkdir()
        (deploy / "build-frontend.sh").write_text(
            "#!/usr/bin/env bash\nexit " + ("0" if build_ok else "1") + "\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
             "commit", "-qm", "init"],
            check=True,
        )
        config = self.make_config()
        config.repo_dir = repo
        return config, app

    def test_edit_job_applies_in_scope_and_reverts_out_of_scope(self) -> None:
        config, app = self._make_edit_repo(build_ok=True)

        def fake_edit(cfg, prompt, **kwargs):
            (app / "frontend" / "src" / "App.tsx").write_text("new\n", encoding="utf-8")
            (app / "server.py").write_text("hacked\n", encoding="utf-8")
            return "見出しを大きくしました。"

        with mock.patch.object(server, "_opencode_reply", fake_edit):
            server._run_edit_job(
                config, threading.RLock(), "job1", "見出し大きくして",
                "見出しを大きくする", None,
            )
        self.assertEqual(
            "new\n", (app / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
        )
        self.assertEqual(
            "server\n", (app / "server.py").read_text(encoding="utf-8")
        )
        history = server.chat_history(config, "unified-pwa")
        self.assertEqual("assistant", history["messages"][-1]["role"])
        self.assertIn("アプリ内で修正しました", history["messages"][-1]["text"])
        self.assertEqual(
            [], server.muse_queue_list(config, pending_only=True)["items"]
        )

    def test_edit_job_build_failure_reverts_and_dispatches_to_muse(self) -> None:
        config, app = self._make_edit_repo(build_ok=False)

        def fake_edit(cfg, prompt, **kwargs):
            (app / "frontend" / "src" / "App.tsx").write_text("broken\n", encoding="utf-8")
            return "変えました。"

        with mock.patch.object(server, "_opencode_reply", fake_edit):
            server._run_edit_job(
                config, threading.RLock(), "job2", "見出し大きくして",
                "見出しを大きくする", None,
            )
        self.assertEqual(
            "old\n", (app / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
        )
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual(1, len(pending))
        self.assertIn("見出し大きくして", pending[0]["text"])

    def test_chat_falls_back_to_muse_dispatch_on_error(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        with mock.patch.object(server, "urlopen", side_effect=TimeoutError("timed out")):
            result = server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "状況は？"}
            )
        self.assertTrue(result["dispatched"])
        self.assertIn("Museに聞いています", result["reply"])
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual("状況は？", pending[0]["text"])

    def test_chat_watch_assistant_source_stays_direct(self) -> None:
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("了解", calls)
        ):
            result = server.handle_chat(
                self.make_config(),
                threading.RLock(),
                {"source": "watch-assistant", "text": "3分タイマー"},
            )
        self.assertEqual("了解", result["reply"])
        self.assertFalse(result["dispatched"])
        self.assertTrue(
            calls[1][1]["parts"][0]["text"].startswith(
                server.SOURCE_PREFIXES["watch-assistant"]
            )
        )

    def test_chat_rejects_invalid_payloads(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(f"{base}/api/chat", {"source": "unified-pwa", "text": ""})
            self.assertEqual(400, status)
            self.assertFalse(body["ok"])
            status, body = self.post_json(f"{base}/api/chat", {"source": "unknown", "text": "hi"})
            self.assertEqual(400, status)
            self.assertFalse(body["ok"])
        finally:
            self.stop_server(httpd, thread)

    def test_live_edit_status_reports_unreflected_production_changes(self) -> None:
        repo = self.root / "repo"
        app = repo / "apps" / "unified-pwa"
        app.mkdir(parents=True)
        (app / "server.py").write_text("# v1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=t",
             "commit", "-qm", "init"],
            check=True,
        )
        config = self.make_config()
        config.repo_dir = repo
        self.assertEqual({"dirty": False, "files": []}, server.live_edit_status(config))
        (app / "server.py").write_text("# v2 live edit\n", encoding="utf-8")
        status = server.live_edit_status(config)
        self.assertTrue(status["dirty"])
        self.assertEqual(["apps/unified-pwa/server.py"], status["files"])
        state = server.build_state(config)
        self.assertTrue(state["live_edit"]["dirty"])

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

            status, history = self.get_json(f"{base}/api/chat/history?source=unified-pwa")
            self.assertEqual(200, status)
            self.assertEqual("muse", history["messages"][-1]["role"])
            self.assertEqual("Museの返答", history["messages"][-1]["text"])
            self.assertEqual(0, history["muse_pending"]["count"])

            status, _ = self.post_json(f"{base}/api/muse-queue", {"text": ""})
            self.assertEqual(400, status)
            # Unknown id: the answer is recovered into the chat log
            # instead of 404ing and losing it (2026-12-31 queue loss).
            status, body = self.post_json(
                f"{base}/api/muse-queue/reply", {"id": "nope", "reply": "x"}
            )
            self.assertEqual(200, status)
            self.assertTrue(body["recovered"])
        finally:
            self.stop_server(httpd, thread)

    def _screen_state_payload(self) -> dict:
        return {
            "at": "2026-12-30T16:20:00+09:00",
            "tab": "waiting",
            "tab_label": "判断・対応待ち",
            "device": {"id": "dev-1", "label": "Androidスマホ", "viewport": {"w": 412, "h": 915}},
            "visible_items": [
                {"title": "対応待ちA", "status": ""},
                {"title": "対応待ちB", "status": ""},
            ],
            "open_details": [],
            "counts": {"対応待ち未対応": 2, "承諾待ち": 1},
            "chat_open": True,
            "scroll_y": 120,
        }

    def test_activity_log_records_and_prunes(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(
                f"{base}/api/activity",
                {
                    "events": [
                        {
                            "type": "tab_switch",
                            "at": "2026-12-30T16:15:00+09:00",
                            "tab": "waiting",
                            "device": {"id": "dev-1", "label": "Androidスマホ"},
                            "detail": {"from": "morning", "to": "waiting"},
                        },
                        {
                            "type": "check_toggle",
                            "at": "2026-12-30T16:15:30+09:00",
                            "tab": "waiting",
                            "device": {"id": "dev-1", "label": "Androidスマホ"},
                            "detail": {"kind": "waiting", "id": "10", "checked": True, "title": "対応待ちA"},
                        },
                        {"type": "", "detail": {}},
                    ]
                },
            )
            self.assertEqual(200, status)
            self.assertEqual(2, body["accepted"])

            status, listing = self.get_json(f"{base}/api/activity?limit=10")
            self.assertEqual(200, status)
            self.assertEqual(
                ["tab_switch", "check_toggle"],
                [e["type"] for e in listing["events"]],
            )
            self.assertEqual("dev-1", listing["events"][0]["device"]["id"])
            self.assertTrue(listing["events"][0]["received_at"])

            status, _ = self.post_json(f"{base}/api/activity", {"events": []})
            self.assertEqual(400, status)
            status, _ = self.post_json(
                f"{base}/api/activity",
                {"events": [{"type": "x"}] * (server.ACTIVITY_BATCH_MAX + 1)},
            )
            self.assertEqual(400, status)
        finally:
            self.stop_server(httpd, thread)

        # Retention: count cap and age cap prune oldest first.
        config = self.make_config()
        lock = threading.RLock()
        old = {
            "type": "app_open",
            "at": "2020-01-01T00:00:00+09:00",
            "received_at": "2020-01-01T00:00:00+09:00",
            "tab": "morning",
            "device": {"id": "dev-1", "label": "", "viewport": {"w": None, "h": None}},
            "detail": {},
        }
        self.activity_log_path.write_text(
            json.dumps(old, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        with mock.patch.object(server, "ACTIVITY_LOG_MAX_EVENTS", 3):
            for i in range(5):
                server.append_activity(
                    config, lock, {"events": [{"type": f"e{i}", "tab": "morning"}]}
                )
        events = server.recent_activity(config, 100)
        self.assertEqual(["e2", "e3", "e4"], [e["type"] for e in events])

    def test_screen_state_roundtrip_and_context_api(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(
                f"{base}/api/screen-state",
                {"screen_state": self._screen_state_payload()},
            )
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])

            status, body = self.get_json(f"{base}/api/screen-state")
            self.assertEqual(200, status)
            self.assertEqual("waiting", body["screen_state"]["tab"])
            self.assertEqual(
                "対応待ちA", body["screen_state"]["visible_items"][0]["title"]
            )

            self.post_json(
                f"{base}/api/activity",
                {"events": [{"type": "tab_switch", "tab": "waiting",
                             "detail": {"to": "waiting"}}]},
            )
            status, context = self.get_json(f"{base}/api/context?limit=10")
            self.assertEqual(200, status)
            self.assertIn("判断・対応待ち", context["screen_state_summary"])
            self.assertIn("対応待ちA", context["screen_state_summary"])
            self.assertEqual(1, len(context["recent_activity"]))
            self.assertIn("tab_switch", context["recent_activity_summary"])
        finally:
            self.stop_server(httpd, thread)

    def test_chat_attaches_screen_state_and_dispatch_carries_context(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        lock = threading.RLock()
        server.append_activity(
            config,
            lock,
            {"events": [{"type": "tab_switch", "tab": "waiting",
                         "detail": {"to": "waiting"}}]},
        )
        with mock.patch.object(
            server,
            "urlopen",
            side_effect=self._fake_opencode("[[MUSE]]\nMuseに聞いています。", calls),
        ):
            result = server.handle_chat(
                config,
                lock,
                {
                    "source": "unified-pwa",
                    "text": "これどう思う？",
                    "screen_state": self._screen_state_payload(),
                },
            )
        self.assertTrue(result["dispatched"])
        # Fast agent prompt carries the compact screen summary + recent ops.
        prompt = calls[1][1]["parts"][0]["text"]
        self.assertIn("ユーザーが今見ている画面", prompt)
        self.assertIn("対応待ちA", prompt)
        self.assertIn("tab_switch", prompt)
        # Dispatched Muse item carries the structured context.
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual("waiting", pending[0]["screen_state"]["tab"])
        self.assertIn("対応待ちA", pending[0]["screen_state_summary"])
        self.assertEqual(1, len(pending[0]["recent_activity"]))
        # Screen state was persisted as latest.
        self.assertEqual("waiting", server.latest_screen_state(config)["tab"])



    def test_verify_and_diag_traffic_never_lands_in_production_log(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.post_json(
                f"{base}/api/activity",
                {"events": [
                    {"type": "tab_switch", "tab": "waiting",
                     "device": {"id": "verify-1", "label": "検証"}, "detail": {}},
                    {"type": "diag_probe", "tab": "morning",
                     "device": {"id": "diag", "label": "diag"}, "detail": {}},
                ]},
            )
            self.assertEqual(200, status)
            self.assertEqual(0, body["accepted"])
            status, listing = self.get_json(f"{base}/api/activity?limit=10")
            self.assertEqual([], listing["events"])

            payload = self._screen_state_payload()
            payload["device"] = {"id": "verify-1", "label": "検証",
                                 "viewport": {"w": 400, "h": 800}}
            status, body = self.post_json(
                f"{base}/api/screen-state", {"screen_state": payload}
            )
            self.assertEqual(200, status)
            self.assertTrue(body.get("ignored"))
            status, body = self.get_json(f"{base}/api/screen-state")
            self.assertIsNone(body["screen_state"])
        finally:
            self.stop_server(httpd, thread)

    def test_chat_prompt_carries_current_jst_time_and_drops_stale_log(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        # Stale event already sitting in the log file: it must not be
        # presented to the fast agent as recent activity at all.
        stale = {
            "type": "tab_switch",
            "at": "2026-12-30T16:30:05+09:00",
            "received_at": "2026-12-30T07:17:03+00:00",
            "tab": "waiting",
            "device": {"id": "dev-1", "label": "", "viewport": {"w": None, "h": None}},
            "detail": {"to": "waiting"},
        }
        self.activity_log_path.write_text(
            json.dumps(stale, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        captured = {}

        def fake_reply(cfg, prefix, text):
            captured["prefix"] = prefix
            return "ok"

        with mock.patch.object(server, "_fast_chat_reply", fake_reply):
            result = server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "長くね？"}
            )
        self.assertEqual("ok", result["reply"])
        self.assertIn("【現在時刻】", captured["prefix"])
        self.assertIn(server.now_jst_text()[:13], captured["prefix"])
        self.assertIn("現在時刻ではない", captured["prefix"])
        self.assertNotIn("tab_switch", captured["prefix"])

    def test_timestamps_are_jst_and_summaries_convert_utc(self) -> None:
        # OCI host clock is UTC; stamps must read as the user's JST wall
        # clock, and summaries must convert instead of slicing raw ISO.
        self.assertTrue(server.iso_now().endswith("+09:00"))
        summary = server.activity_summary(
            [{"type": "tab_switch", "at": "2026-12-30T09:28:55+00:00",
              "tab": "waiting", "detail": {"to": "waiting"}}]
        )
        self.assertIn("2026-12-30 18:28:55 JST", summary)
        self.assertNotIn("09:28:55", summary)

    def test_chat_context_has_now_history_and_drops_stale_activity(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        lock = threading.RLock()
        self.write_json(
            self.chat_log_path,
            [{"role": "muse", "text": "優先対応の長い説明です",
              "at": "2026-12-30T18:20:00+09:00"}],
        )
        stale = {
            "type": "tab_switch", "at": "2026-12-30T16:30:05+09:00",
            "received_at": "2026-12-30T16:17:03+09:00", "tab": "waiting",
            "device": {"id": "dev-1", "label": "",
                       "viewport": {"w": None, "h": None}},
            "detail": {"to": "waiting"},
        }
        self.activity_log_path.write_text(
            json.dumps(stale, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        with mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode("確かに長いですね。", calls),
        ):
            result = server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "長くね？"}
            )
        self.assertFalse(result["dispatched"])
        prompt = calls[1][1]["parts"][0]["text"]
        self.assertIn("【現在時刻】", prompt)
        self.assertIn("JST", prompt)
        self.assertIn("【直近の会話】", prompt)
        self.assertIn("優先対応の長い説明です", prompt)
        # Hours-old activity must not be presented as recent.
        self.assertNotIn("16:30:05", prompt)
        self.assertNotIn("tab_switch", prompt)

    def test_state_carries_app_version_for_client_reload(self) -> None:
        state = server.build_state(self.make_config())
        self.assertEqual(server.APP_VERSION, state["app_version"])

    def test_state_app_version_comes_from_built_frontend_version_json(self) -> None:
        self.write_json(self.public_dir / "version.json", {"version": "2026-12-30+abc1234"})
        state = server.build_state(self.make_config())
        self.assertEqual("2026-12-30+abc1234", state["app_version"])

    def test_public_dir_env_override_for_legacy_rollback(self) -> None:
        config = server.load_config({"PUBLIC_DIR": str(self.root / "legacy")})
        self.assertEqual(self.root / "legacy", config.public_dir)

    def test_hashed_assets_get_immutable_cache(self) -> None:
        assets = self.public_dir / "assets"
        assets.mkdir()
        (assets / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
        (self.public_dir / "index.html").write_text("<html></html>", encoding="utf-8")
        httpd, thread, base = self.start_server()
        try:
            with request.urlopen(f"{base}/assets/index-abc123.js", timeout=5) as response:
                self.assertIn("immutable", response.headers["Cache-Control"])
            with request.urlopen(f"{base}/", timeout=5) as response:
                self.assertEqual("no-cache", response.headers["Cache-Control"])
        finally:
            self.stop_server(httpd, thread)


    def test_state_reports_source_freshness(self) -> None:
        state = server.build_state(self.make_config())
        sources = state["sources"]
        self.assertEqual({"waiting", "status", "manga", "checks"}, set(sources))
        # status freshness comes from the file's generated_at, not mtime.
        self.assertTrue(sources["status"]["updated_at"].startswith("2026-12-29T21:00:00"))
        self.assertIsNotNone(sources["waiting"]["age_minutes"])
        self.assertGreaterEqual(sources["waiting"]["age_minutes"], 0)

    def test_manga_episode_card_add_merges_and_read_state_syncs(self) -> None:
        config = self.make_config()
        result = server.add_manga_card(
            config,
            threading.Lock(),
            {
                "id": "magapoke-giant-killing-326",
                "app": "マガポケ",
                "series": "GIANT KILLING",
                "episode": "#326",
                "url": "https://pocket.shonenmagazine.com/title/00715/episode/249117",
                "status_label": "レンタル済み・未読",
            },
        )
        self.assertTrue(result["ok"])
        state = server.build_state(config)
        card = next(c for c in state["manga"] if c["id"] == "magapoke-giant-killing-326")
        self.assertEqual("GIANT KILLING #326", card["title"])
        self.assertEqual("マガポケ", card["app"])
        self.assertFalse(card["checked"])
        # Read state is server-side: checking once is visible to every client
        # that reads /api/state afterwards (no device-local state).
        server.apply_check(
            config,
            threading.Lock(),
            {"kind": "manga", "id": "magapoke-giant-killing-326", "checked": True},
        )
        state2 = server.build_state(config)
        card2 = next(c for c in state2["manga"] if c["id"] == "magapoke-giant-killing-326")
        self.assertTrue(card2["checked"])

    def test_manga_card_requires_id_and_url(self) -> None:
        with self.assertRaises(server.BadRequestError):
            server.add_manga_card(
                self.make_config(), threading.Lock(), {"id": "x", "url": "javascript:1"}
            )

    def test_agent_events_cursor_diff_no_miss_no_duplicate(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        for i in range(5):
            server.record_agent_event(
                config, lock, "self_answer",
                user_text=f"質問{i}", reply=f"回答{i}",
            )
        page1 = server.agent_events_since(config, since=0, limit=2)
        self.assertEqual([1, 2], [e["seq"] for e in page1["events"]])
        self.assertTrue(page1["has_more"])
        self.assertFalse(page1["gap"])
        page2 = server.agent_events_since(config, since=page1["next_cursor"], limit=2)
        self.assertEqual([3, 4], [e["seq"] for e in page2["events"]])
        page3 = server.agent_events_since(config, since=page2["next_cursor"], limit=2)
        self.assertEqual([5], [e["seq"] for e in page3["events"]])
        self.assertFalse(page3["has_more"])
        empty = server.agent_events_since(config, since=page3["next_cursor"])
        self.assertEqual([], empty["events"])
        self.assertEqual(5, empty["next_cursor"])
        self.assertEqual(5, empty["latest_seq"])
        self.assertIn("自己回答", page1["summary"])
        self.assertIn("質問0", page1["summary"])

    def test_agent_events_gap_is_reported_after_pruning(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        with mock.patch.object(server, "AGENT_EVENTS_MAX", 3):
            for i in range(5):
                server.record_agent_event(
                    config, lock, "self_answer", user_text=f"q{i}", reply="a"
                )
        result = server.agent_events_since(config, since=1)
        self.assertTrue(result["gap"])
        self.assertEqual(3, result["oldest_seq"])
        self.assertEqual([3, 4, 5], [e["seq"] for e in result["events"]])
        # seq keeps increasing after pruning; it never resets.
        entry = server.record_agent_event(
            config, lock, "self_answer", user_text="q5", reply="a"
        )
        self.assertEqual(6, entry["seq"])

    def test_chat_actions_are_recorded_as_agent_events(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        calls: list[tuple[str, dict]] = []
        # Self answer.
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("3件です", calls)
        ):
            server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "何件？"}
            )
        # Dispatch via marker.
        with mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode("[[MUSE]]\nMuseに聞いています。", calls),
        ):
            result = server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "決めて"}
            )
        # Fallback on agent error.
        with mock.patch.object(server, "urlopen", side_effect=TimeoutError("t")):
            server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "状況は？"}
            )
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual(
            ["self_answer", "dispatch", "fallback"],
            [e["type"] for e in events],
        )
        self.assertEqual("何件？", events[0]["user_text"])
        self.assertEqual("3件です", events[0]["reply"])
        self.assertEqual(result["queue_id"], events[1]["detail"]["queue_id"])
        self.assertEqual("TimeoutError", events[2]["detail"]["failure"])

    def test_edit_job_lifecycle_is_recorded_as_agent_events(self) -> None:
        config, app = self._make_edit_repo(build_ok=True)

        def fake_edit(cfg, prompt, **kwargs):
            (app / "frontend" / "src" / "App.tsx").write_text("new\n", encoding="utf-8")
            return "大きくしました。"

        with mock.patch.object(server, "_opencode_reply", fake_edit):
            server._run_edit_job(
                config, threading.RLock(), "job1", "見出し大きくして",
                "見出しを大きくする", None,
            )
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual(["edit_completed"], [e["type"] for e in events])
        self.assertEqual(
            ["frontend/src/App.tsx"], events[0]["detail"]["files"]
        )

    def test_edit_job_failure_is_recorded_as_agent_event(self) -> None:
        config2, app2 = self._make_edit_repo(build_ok=False)

        def fake_edit2(cfg, prompt, **kwargs):
            (app2 / "frontend" / "src" / "App.tsx").write_text("broken\n", encoding="utf-8")
            return "変えました。"

        with mock.patch.object(server, "_opencode_reply", fake_edit2):
            server._run_edit_job(
                config2, threading.RLock(), "job2", "見出し大きくして",
                "見出しを大きくする", None,
            )
        events2 = server.agent_events_since(config2, since=0)["events"]
        self.assertEqual(["edit_failed"], [e["type"] for e in events2])
        self.assertIn("ビルド", events2[0]["detail"]["failure"])
        self.assertTrue(events2[0]["detail"]["queue_id"])

    def test_agent_events_api(self) -> None:
        config = self.make_config()
        server.record_agent_event(
            config, threading.RLock(), "self_answer",
            user_text="質問", reply="回答",
        )
        httpd, thread, base = self.start_server(config)
        try:
            status, body = self.get_json(f"{base}/api/agent-events?since=0&limit=10")
            self.assertEqual(200, status)
            self.assertEqual(1, len(body["events"]))
            self.assertEqual(1, body["next_cursor"])
            status, body = self.get_json(f"{base}/api/agent-events?since=1")
            self.assertEqual(200, status)
            self.assertEqual([], body["events"])
        finally:
            self.stop_server(httpd, thread)


    def test_muse_queue_reply_idempotent_and_recovery(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        added = server.muse_queue_add(config, lock, {"text": "質問A"})
        first = server.muse_queue_reply(
            config, lock, {"id": added["id"], "reply": "返答A"}
        )
        self.assertEqual("answered", first["status"])
        again = server.muse_queue_reply(
            config, lock, {"id": added["id"], "reply": "返答A"}
        )
        self.assertTrue(again["deduped"])
        # Lost item: reply still lands in the chat log, retry is idempotent.
        recovered = server.muse_queue_reply(
            config, lock, {"id": "lost-id", "reply": "返答B"}
        )
        self.assertTrue(recovered["recovered"])
        retry = server.muse_queue_reply(
            config, lock, {"id": "lost-id", "reply": "返答B"}
        )
        self.assertTrue(retry["deduped"])
        history = server.chat_history(config, "unified-pwa")["messages"]
        muse_texts = [m["text"] for m in history if m["role"] == "muse"]
        self.assertEqual(["返答A", "返答B"], muse_texts)

    def test_muse_queue_add_dedupes_readded_question(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        first = server.muse_queue_add(config, lock, {"text": "同じ質問"})
        second = server.muse_queue_add(config, lock, {"text": "同じ質問"})
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second["deduped"])
        self.assertEqual(
            1, len(server.muse_queue_list(config, pending_only=True)["items"])
        )
        history = server.chat_history(config, "unified-pwa")["messages"]
        user_texts = [m["text"] for m in history if m["role"] == "user"]
        self.assertEqual(["同じ質問"], user_texts)

    def test_muse_queue_add_after_loss_does_not_duplicate_chat(self) -> None:
        # Question already in the chat log but its queue item was lost:
        # re-adding creates a fresh item without duplicating the question.
        config = self.make_config()
        lock = threading.RLock()
        server._append_chat_log(config, lock, "user", "消えた質問")
        server._append_chat_log(
            config, lock, "system", "Museに聞いています。返答はここに追記されます。"
        )
        added = server.muse_queue_add(config, lock, {"text": "消えた質問"})
        self.assertEqual("pending", added["status"])
        history = server.chat_history(config, "unified-pwa")["messages"]
        user_texts = [m["text"] for m in history if m["role"] == "user"]
        self.assertEqual(["消えた質問"], user_texts)

    def test_muse_queue_corrupt_file_is_not_overwritten(self) -> None:
        config = self.make_config()
        self.muse_queue_path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(server.BadRequestError):
            server.muse_queue_add(
                config, threading.RLock(), {"text": "質問"}
            )
        self.assertEqual(
            "{broken", self.muse_queue_path.read_text(encoding="utf-8")
        )

    def test_muse_queue_concurrent_writers_lose_nothing(self) -> None:
        # Separate lock objects simulate separate server processes sharing
        # one data directory: the file lock must serialize load-modify-save.
        config = self.make_config()

        def writer(n: int) -> None:
            lock = threading.RLock()
            for i in range(25):
                server._enqueue_muse(config, lock, f"q-{n}-{i}")

        threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        items = server.muse_queue_list(config)["items"]
        self.assertEqual(100, len(items))
        self.assertEqual(100, len({item["id"] for item in items}))

if __name__ == "__main__":
    unittest.main()
