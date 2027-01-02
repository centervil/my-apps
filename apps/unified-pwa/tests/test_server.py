from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import threading
import time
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
            # Never let tests touch the production read state/log/health
            # files (2027-01-01: running the suite on the OCI checkout
            # rewound GIANT KILLING's position to a fixture episode).
            manga_read_log_path=self.root / "manga-read-log.jsonl",
            manga_read_state_path=self.root / "manga-read-state.json",
            manga_new_check_path=self.root / "manga-new-check.json",
            health_path=self.root / "health.json",
            classifier_audit_path=self.root / "classifier-audit.jsonl",
            watch_assistant_versions_path=self.root / "watch-assistant-versions.json",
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

    def test_classifier_audit_records_dedupe_and_retention(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            now_ms = 1_800_000_000_000
            rec = {"requestId": "r1", "source": "watch", "text": "3分タイマー",
                   "classifierLabel": "timer", "confidence": 0.95,
                   "executedAction": "timer", "utteredAtEpochMs": now_ms,
                   "followupWithin60s": False}
            bad = {"requestId": "bad", "text": "x", "classifierLabel": "nope",
                   "confidence": 0.5, "utteredAtEpochMs": now_ms}
            status, body = self.post_json(
                f"{base}/api/classifier-audit/records",
                {"records": [rec, rec, bad]})
            self.assertEqual(200, status)
            self.assertEqual(1, body["accepted"])
            self.assertEqual(1, body["stored"])
            # Re-post is deduped by requestId.
            status, body = self.post_json(
                f"{base}/api/classifier-audit/records", {"records": [rec]})
            self.assertEqual(0, body["accepted"])
            stored = (self.root / "classifier-audit.jsonl").read_text(encoding="utf-8")
            self.assertEqual(1, len(stored.strip().splitlines()))
        finally:
            self.stop_server(httpd, thread)
        # Retention: records older than 90 days are pruned on append.
        cfg = self.make_config()
        old = {"requestId": "old", "source": "watch", "text": "古い",
               "classifierLabel": "other", "confidence": 0.5,
               "executedAction": None,
               "utteredAtEpochMs": now_ms - 91 * 24 * 60 * 60 * 1000}
        result = server.append_classifier_audit(
            cfg, threading.Lock(), {"records": [old]}, now_ms=now_ms)
        self.assertEqual(1, result["stored"])  # only r1 remains

    def test_watch_assistant_version_reach_proof(self) -> None:
        httpd, thread, base = self.start_server()
        try:
            status, body = self.get_json(f"{base}/api/watch-assistant/version")
            self.assertEqual(200, status)
            self.assertEqual({}, body["devices"])

            now_ms = 1_800_000_000_000
            status, body = self.post_json(
                f"{base}/api/watch-assistant/version",
                {"device": "phone", "versionName": "0.7.1",
                 "versionCode": 701, "trigger": "package_replaced",
                 "reportedAtEpochMs": now_ms})
            self.assertEqual(200, status)
            self.assertTrue(body["ok"])

            status, body = self.post_json(
                f"{base}/api/watch-assistant/version",
                {"device": "wear", "versionName": "0.4.1",
                 "versionCode": 401, "trigger": "periodic_worker",
                 "reportedAtEpochMs": now_ms})
            self.assertEqual(200, status)

            # Invalid reports are rejected, not stored.
            for bad in (
                {"device": "tablet", "versionName": "0.7.1",
                 "versionCode": 701, "trigger": "launch",
                 "reportedAtEpochMs": now_ms},
                {"device": "phone", "versionName": "latest",
                 "versionCode": 701, "trigger": "launch",
                 "reportedAtEpochMs": now_ms},
                {"device": "phone", "versionName": "0.7.1",
                 "versionCode": "701", "trigger": "launch",
                 "reportedAtEpochMs": now_ms},
            ):
                status, _ = self.post_json(
                    f"{base}/api/watch-assistant/version", bad)
                self.assertEqual(400, status)

            status, body = self.get_json(f"{base}/api/watch-assistant/version")
            self.assertEqual(200, status)
            self.assertEqual("0.7.1", body["devices"]["phone"]["versionName"])
            self.assertEqual(
                "package_replaced", body["devices"]["phone"]["trigger"])
            self.assertEqual("0.4.1", body["devices"]["wear"]["versionName"])
        finally:
            self.stop_server(httpd, thread)
        # Latest per device wins; history is capped.
        cfg = self.make_config()
        for i in range(server.WATCH_ASSISTANT_HISTORY_MAX + 5):
            server.record_watch_assistant_version(
                cfg, threading.Lock(),
                {"device": "phone", "versionName": "0.7.1",
                 "versionCode": 701, "trigger": "launch",
                 "reportedAtEpochMs": 1_800_000_000_000 + i},
                now_ms=1_800_000_000_000 + i)
        state = json.loads(
            (self.root / "watch-assistant-versions.json").read_text(
                encoding="utf-8"))
        self.assertEqual(
            server.WATCH_ASSISTANT_HISTORY_MAX, len(state["history"]))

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
        self.assertIn("対応待ちのデータがありません", joined)
        self.assertIn("運用状況のデータが壊れています", joined)
        self.assertIn("本棚のデータがありません", joined)
        # 警告に内部ファイル名を出さない（QA指摘）
        self.assertNotIn(".json", joined)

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
        self.assertIn("直しました", history["messages"][-1]["text"])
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
        self.assertIn("Museに確認しています", result["reply"])
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual("状況は？", pending[0]["text"])

    def test_voice_chat_structured_action_returns_action_payload(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        lock = threading.RLock()
        with mock.patch.object(
            server,
            "urlopen",
            side_effect=self._fake_opencode('{"action":{"type":"set_timer","seconds":180},"reply":"3分タイマーを開始"}', calls),
        ):
            result = server.handle_chat(
                config,
                lock,
                {"source": "watch", "text": "3分タイマー"},
            )
        self.assertFalse(result["dispatched"])
        self.assertEqual("3分タイマーを開始", result["reply"])
        self.assertEqual({"type": "set_timer", "seconds": 180}, result["action"])
        prompt = calls[1][1]["parts"][0]["text"]
        self.assertIn("set_timer", prompt)
        self.assertIn("stopwatch", prompt)
        self.assertIn("open_flashlight", prompt)

    def test_voice_chat_malformed_action_falls_back_to_muse(self) -> None:
        calls: list[tuple[str, dict]] = []
        config = self.make_config()
        lock = threading.RLock()
        with mock.patch.object(
            server,
            "urlopen",
            side_effect=self._fake_opencode('{"action":"invalid_action_type"}', calls),
        ):
            result = server.handle_chat(
                config,
                lock,
                {"source": "watch", "text": "不正アクション発話"},
            )
        self.assertTrue(result["dispatched"])
        self.assertEqual(server.FALLBACK_INTERIM_BY_SOURCE["watch"], result["reply"])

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
            side_effect=self._fake_opencode("[[MUSE]]\nMuseに確認しています。", calls),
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
            side_effect=self._fake_opencode("[[MUSE]]\nMuseに確認しています。", calls),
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
            config, lock, "system", "Museに確認しています。返答はここに追記されます。"
        )
        added = server.muse_queue_add(config, lock, {"text": "消えた質問"})
        self.assertEqual("pending", added["status"])
        history = server.chat_history(config, "unified-pwa")["messages"]
        user_texts = [m["text"] for m in history if m["role"] == "user"]
        self.assertEqual(["消えた質問"], user_texts)

    def test_muse_queue_add_records_source_and_defaults_to_pwa(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        watch = server.muse_queue_add(
            config, lock, {"text": "時計からの質問", "source": "watch"}
        )
        default = server.muse_queue_add(config, lock, {"text": "既定sourceの質問"})
        self.assertEqual("watch", watch["source"])
        self.assertEqual("unified-pwa", default["source"])
        items = {
            item["id"]: item
            for item in server.muse_queue_list(config)["items"]
        }
        watch_item = items[watch["id"]]
        self.assertEqual("watch", watch_item["source"])
        self.assertFalse(watch_item["acked"])
        self.assertIsNone(watch_item["acked_at"])
        self.assertIsNone(watch_item["screen_state"])
        self.assertEqual([], watch_item["recent_activity"])
        with self.assertRaises(server.BadRequestError):
            server.muse_queue_add(
                config, lock, {"text": "未知", "source": "unknown"}
            )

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

    def test_watch_and_earbuds_self_answers_record_source_and_time_only_context(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        for source in ("watch", "earbuds"):
            calls: list[tuple[str, dict]] = []
            with mock.patch.object(
                server, "urlopen",
                side_effect=self._fake_opencode(f"{source}の返答", calls),
            ):
                result = server.handle_chat(
                    config,
                    lock,
                    {
                        "source": source,
                        "text": f"{source}の質問",
                        "screen_state": self._screen_state_payload(),
                    },
                )
            self.assertEqual(f"{source}の返答", result["reply"])
            self.assertFalse(result["dispatched"])
            prompt = calls[1][1]["parts"][0]["text"]
            self.assertTrue(prompt.startswith(server.SOURCE_PREFIXES[source]))
            self.assertIn("【現在時刻】", prompt)
            self.assertNotIn("【表示データ】", prompt)
            self.assertNotIn("【直近の操作】", prompt)
            self.assertNotIn("【ユーザーが今見ている画面】", prompt)
            self.assertNotIn("【直近の会話】", prompt)
        self.assertNotEqual(server.SOURCE_PREFIXES["watch"], server.SOURCE_PREFIXES["earbuds"])
        self.assertNotEqual(
            server.SOURCE_PREFIXES["watch"], server.SOURCE_PREFIXES["unified-pwa"]
        )
        # Voice payload screen_state must not be persisted or attached.
        self.assertIsNone(server.latest_screen_state(config))
        log = json.loads(self.chat_log_path.read_text(encoding="utf-8"))
        for source in ("watch", "earbuds"):
            entries = [e for e in log if e.get("source") == source]
            self.assertEqual(
                [("user", f"{source}の質問"), ("assistant", f"{source}の返答")],
                [(e["role"], e["text"]) for e in entries],
            )
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual({"watch", "earbuds"}, {e["source"] for e in events})

    def test_voice_dispatch_records_source_and_does_not_attach_pwa_context(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        server.append_activity(
            config,
            lock,
            {"events": [{"type": "tab_switch", "tab": "waiting",
                         "detail": {"to": "waiting"}}]},
        )
        for source in ("watch", "earbuds"):
            calls: list[tuple[str, dict]] = []
            with mock.patch.object(
                server, "urlopen",
                side_effect=self._fake_opencode("[[MUSE]]\n引き継ぎメモ", calls),
            ):
                result = server.handle_chat(
                    config,
                    lock,
                    {
                        "source": source,
                        "text": f"{source}の判断依頼",
                        "screen_state": self._screen_state_payload(),
                    },
                )
            self.assertTrue(result["dispatched"])
            self.assertEqual(
                server.DISPATCH_INTERIM_BY_SOURCE[source], result["reply"]
            )
            prompt = calls[1][1]["parts"][0]["text"]
            self.assertIn("【現在時刻】", prompt)
            self.assertNotIn("【表示データ】", prompt)
            self.assertNotIn("【直近の操作】", prompt)
            self.assertNotIn("【ユーザーが今見ている画面】", prompt)
            pending = [
                item for item in server.muse_queue_list(config)["items"]
                if item["id"] == result["queue_id"]
            ]
            self.assertEqual(1, len(pending))
            item = pending[0]
            self.assertEqual(source, item["source"])
            self.assertEqual("引き継ぎメモ", item["handoff_note"])
            self.assertIsNone(item["screen_state"])
            self.assertEqual("", item["screen_state_summary"])
            self.assertEqual([], item["recent_activity"])
            self.assertEqual("", item["recent_activity_summary"])
        log = json.loads(self.chat_log_path.read_text(encoding="utf-8"))
        for source in ("watch", "earbuds"):
            entries = [e for e in log if e.get("source") == source]
            self.assertEqual(["user", "system"], [e["role"] for e in entries])
            self.assertEqual("dispatch", entries[1].get("event"))
            self.assertTrue(entries[1].get("queue_id"))
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual({"watch", "earbuds"}, {e["source"] for e in events})
        self.assertTrue(all(e["type"] == "dispatch" for e in events))

    def test_voice_fallback_on_error_and_timeout_records_failure_and_dispatches(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        cases = [
            ("watch", TimeoutError("timed out"), "TimeoutError"),
            ("earbuds", OSError("upstream down"), "OSError"),
        ]
        for source, exc, failure_name in cases:
            with mock.patch.object(server, "_fast_chat_reply", side_effect=exc):
                result = server.handle_chat(
                    config, lock, {"source": source, "text": f"{source}の質問"}
                )
            self.assertTrue(result["dispatched"])
            self.assertEqual(
                server.FALLBACK_INTERIM_BY_SOURCE[source], result["reply"]
            )
            pending = [
                item for item in server.muse_queue_list(config)["items"]
                if item["id"] == result["queue_id"]
            ]
            self.assertEqual(source, pending[0]["source"])
        log = json.loads(self.chat_log_path.read_text(encoding="utf-8"))
        for source, _, failure_name in cases:
            entries = [e for e in log if e.get("source") == source]
            self.assertEqual(["user", "system"], [e["role"] for e in entries])
            self.assertEqual("fallback", entries[1].get("event"))
            self.assertEqual(failure_name, entries[1].get("failure"))
            self.assertTrue(entries[1].get("queue_id"))
            self.assertIn("elapsed_ms", entries[1])
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual(
            [("watch", "TimeoutError"), ("earbuds", "OSError")],
            [(e["source"], e["detail"].get("failure")) for e in events],
        )

    def test_voice_chat_budget_is_source_specific_and_pwa_unchanged(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        calls: list[dict] = []

        def fake_reply(cfg, prefix, text, **kwargs):
            calls.append(kwargs)
            return "ok"

        with mock.patch.object(server, "_fast_chat_reply", side_effect=fake_reply):
            server.handle_chat(config, lock, {"source": "watch", "text": "w"})
            server.handle_chat(config, lock, {"source": "earbuds", "text": "e"})
            server.handle_chat(config, lock, {"source": "unified-pwa", "text": "p"})
        self.assertLess(server.WATCH_CHAT_TIMEOUT, config.chat_timeout)
        self.assertLess(server.EARBUDS_CHAT_TIMEOUT, config.chat_timeout)
        self.assertEqual(server.WATCH_CHAT_TIMEOUT, calls[0].get("timeout"))
        self.assertEqual(server.WATCH_CHAT_TIMEOUT, calls[0].get("total_timeout"))
        self.assertEqual(server.EARBUDS_CHAT_TIMEOUT, calls[1].get("timeout"))
        self.assertEqual(server.EARBUDS_CHAT_TIMEOUT, calls[1].get("total_timeout"))
        self.assertEqual({}, calls[2])

    def test_opencode_reply_total_timeout_caps_both_calls(self) -> None:
        config = self.make_config()
        recorded: list[float] = []

        def fake_post(url, payload, timeout):
            recorded.append(timeout)
            if len(recorded) == 1:
                return {"id": "ses-budget"}
            return {"parts": [{"type": "text", "text": "ok"}]}

        with mock.patch.object(server, "_post_json", side_effect=fake_post):
            reply = server._opencode_reply(config, "prompt", total_timeout=0.5)
        self.assertEqual("ok", reply)
        self.assertEqual(2, len(recorded))
        self.assertTrue(all(0 < t <= 0.5 for t in recorded))

    def test_voice_edit_marker_never_starts_edit_job(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "_start_edit_job", side_effect=AssertionError("must not edit")
        ), mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode("[[EDIT]]\n見出しを大きくして", calls),
        ):
            result = server.handle_chat(
                config, lock, {"source": "watch", "text": "見出し大きくして"}
            )
        self.assertTrue(result["dispatched"])
        self.assertFalse(result.get("editing", False))
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual(1, len(pending))
        self.assertEqual("watch", pending[0]["source"])
        self.assertIn("見出しを大きくして", pending[0]["handoff_note"])

    def test_watch_assistant_alias_normalizes_to_watch(self) -> None:
        config = self.make_config()
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode("[[MUSE]]\nメモ", calls),
        ):
            result = server.handle_chat(
                config, threading.RLock(),
                {"source": "watch-assistant", "text": "エイリアス依頼"},
            )
        self.assertTrue(result["dispatched"])
        self.assertEqual(
            server.SOURCE_PREFIXES["watch"],
            server.SOURCE_PREFIXES["watch-assistant"],
        )
        self.assertTrue(
            calls[1][1]["parts"][0]["text"].startswith(
                server.SOURCE_PREFIXES["watch"]
            )
        )
        pending = server.muse_queue_list(config, pending_only=True)["items"]
        self.assertEqual("watch", pending[0]["source"])
        log = json.loads(self.chat_log_path.read_text(encoding="utf-8"))
        self.assertEqual({"watch"}, {e.get("source") for e in log})

    def test_dispatch_failure_is_recorded_and_reason_returned(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        self.muse_queue_path.write_text("{broken", encoding="utf-8")
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode("[[MUSE]]\nメモ", calls),
        ):
            result = server.handle_chat(
                config, lock, {"source": "watch", "text": "投げ込み失敗テスト"}
            )
        self.assertFalse(result["dispatched"])
        self.assertIn("Museへ送れませんでした", result["reply"])
        self.assertTrue(result.get("error"))
        log = json.loads(self.chat_log_path.read_text(encoding="utf-8"))
        self.assertEqual(["user", "system"], [e["role"] for e in log])
        self.assertEqual({"watch"}, {e.get("source") for e in log})
        self.assertEqual("dispatch_failed", log[1].get("event"))
        self.assertEqual("BadRequestError", log[1].get("failure"))
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual(["dispatch_failed"], [e["type"] for e in events])
        self.assertEqual("watch", events[0]["source"])

    def test_muse_queue_response_and_ack_http_contract(self) -> None:
        config = self.make_config()
        httpd, thread, base = self.start_server(config)
        try:
            calls: list[tuple[str, dict]] = []
            with mock.patch.object(
                server, "urlopen",
                side_effect=self._fake_opencode("[[MUSE]]\nメモ", calls),
            ):
                status, body = self.post_json(
                    f"{base}/api/chat",
                    {"source": "earbuds", "text": "耳から質問"},
                )
            self.assertEqual(200, status)
            self.assertTrue(body["dispatched"])
            queue_id = body["queue_id"]

            status, item = self.get_json(
                f"{base}/api/muse-queue/item?id={queue_id}"
            )
            self.assertEqual(200, status)
            self.assertEqual("pending", item["status"])
            self.assertEqual("earbuds", item["source"])
            self.assertEqual("", item["reply"])
            self.assertFalse(item["acked"])
            self.assertIsNone(item["acked_at"])

            status, _ = self.post_json(
                f"{base}/api/muse-queue/ack", {"id": queue_id}
            )
            self.assertEqual(409, status)

            status, answered = self.post_json(
                f"{base}/api/muse-queue/reply",
                {"id": queue_id, "reply": "耳への返答"},
            )
            self.assertEqual(200, status)
            self.assertEqual("answered", answered["status"])

            status, item = self.get_json(
                f"{base}/api/muse-queue/item?id={queue_id}"
            )
            self.assertEqual(200, status)
            self.assertEqual("answered", item["status"])
            self.assertEqual("耳への返答", item["reply"])
            self.assertEqual("earbuds", item["source"])
            self.assertFalse(item["acked"])
            self.assertTrue(item["answered_at"])

            status, ack = self.post_json(
                f"{base}/api/muse-queue/ack", {"id": queue_id}
            )
            self.assertEqual(200, status)
            self.assertTrue(ack["acked"])
            self.assertFalse(ack["already_acked"])
            self.assertTrue(ack["acked_at"])
            acked_at = ack["acked_at"]

            status, ack2 = self.post_json(
                f"{base}/api/muse-queue/ack", {"id": queue_id}
            )
            self.assertEqual(200, status)
            self.assertTrue(ack2["acked"])
            self.assertTrue(ack2["already_acked"])
            self.assertEqual(acked_at, ack2["acked_at"])

            status, item = self.get_json(
                f"{base}/api/muse-queue/item?id={queue_id}"
            )
            self.assertTrue(item["acked"])

            status, _ = self.get_json(f"{base}/api/muse-queue/item?id=missing")
            self.assertEqual(404, status)
            status, _ = self.get_json(f"{base}/api/muse-queue/item")
            self.assertEqual(400, status)
            status, _ = self.post_json(
                f"{base}/api/muse-queue/ack", {"id": "missing"}
            )
            self.assertEqual(404, status)

            status, listing = self.get_json(f"{base}/api/muse-queue")
            self.assertEqual(200, status)
            self.assertEqual("earbuds", listing["items"][0]["source"])
            self.assertEqual("耳への返答", listing["items"][0]["reply"])
        finally:
            self.stop_server(httpd, thread)
        log = json.loads(self.chat_log_path.read_text(encoding="utf-8"))
        muse_entries = [e for e in log if e["role"] == "muse"]
        self.assertEqual(["earbuds"], [e.get("source") for e in muse_entries])

    def test_pwa_history_and_pending_are_isolated_from_voice_sources(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("watch返答", calls)
        ):
            server.handle_chat(
                config, lock, {"source": "watch", "text": "watch質問"}
            )
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("pwa返答", calls)
        ):
            server.handle_chat(
                config, lock, {"source": "unified-pwa", "text": "pwa質問"}
            )
        with mock.patch.object(
            server, "urlopen",
            side_effect=self._fake_opencode("[[MUSE]]\nメモ", calls),
        ):
            server.handle_chat(
                config, lock, {"source": "watch", "text": "watch投げ込み"}
            )
        pwa_history = server.chat_history(config, "unified-pwa")
        self.assertEqual(
            [("user", "pwa質問"), ("assistant", "pwa返答")],
            [(m["role"], m["text"]) for m in pwa_history["messages"]],
        )
        self.assertEqual(0, pwa_history["muse_pending"]["count"])
        watch_history = server.chat_history(config, "watch")
        self.assertEqual(
            ["user", "assistant", "user", "system"],
            [m["role"] for m in watch_history["messages"]],
        )
        self.assertEqual(1, watch_history["muse_pending"]["count"])

    def test_chat_server_log_observes_source_result_elapsed_without_utterance(self) -> None:
        config = self.make_config()
        lock = threading.RLock()
        calls: list[tuple[str, dict]] = []
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            with mock.patch.object(
                server, "urlopen",
                side_effect=self._fake_opencode("log返答", calls),
            ):
                server.handle_chat(
                    config, lock,
                    {"source": "earbuds", "text": "本文を複製しない確認ABC"},
                )
            with mock.patch.object(
                server, "urlopen",
                side_effect=self._fake_opencode("[[MUSE]]\nメモ", calls),
            ):
                server.handle_chat(
                    config, lock,
                    {"source": "watch", "text": "本文を複製しない確認DEF"},
                )
            with mock.patch.object(
                server, "_fast_chat_reply", side_effect=TimeoutError("timed out")
            ):
                server.handle_chat(
                    config, lock,
                    {"source": "earbuds", "text": "本文を複製しない確認GHI"},
                )
        output = buf.getvalue()
        self.assertIn("chat source=earbuds result=self_answer", output)
        self.assertIn("chat source=watch result=dispatch", output)
        self.assertIn("chat source=earbuds result=fallback", output)
        self.assertIn("elapsed_ms=", output)
        self.assertIn("text_len=", output)
        self.assertIn("failure=TimeoutError", output)
        self.assertNotIn("本文を複製しない確認", output)

    def test_scan_mark_on_shelf_card_does_not_advance_read_state(self) -> None:
        # Regression (2027-01-02): ticket consumption marks the rented
        # episode read in the app, so the evening scan had advanced
        # GIANT KILLING to #332 / 頭文字D to Vol.325 while the user had
        # only read #330 / Vol.324. A scan mark matching a shelf card
        # (rented, unread) must be an observation only.
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        self.write_json(
            self.manga_path,
            {"items": [{"id": "magapoke-giant-killing-328", "series": "GIANT KILLING",
                        "episode": "#328", "url": "https://example.test/ep/1"}]},
        )
        lock = threading.Lock()
        result = server.record_read_marks(
            config, lock,
            {"source": "app-read-mark", "marks": [
                {"series": "GIANT KILLING", "episode": "#328",
                 "card_id": "magapoke-giant-killing-328"},
                {"series": "別作品", "episode": "#10"},
            ]},
        )
        self.assertEqual(result["recorded"], 2)
        self.assertEqual(result["cards_checked"], 0)
        # Idempotent: same marks again record nothing new.
        again = server.record_read_marks(
            config, lock,
            {"source": "app-read-mark", "marks": [
                {"series": "GIANT KILLING", "episode": "#328",
                 "card_id": "magapoke-giant-killing-328"}]},
        )
        self.assertEqual(again["recorded"], 0)
        self.assertEqual(again["cards_checked"], 0)
        log_lines = config.manga_read_log_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(log_lines), 2)
        state = server.build_state(config)
        card = state["manga"][0]
        # The shelf card stays unread and no position is identified from
        # its ticket-consumption mark; the observation is still recorded.
        self.assertFalse(card["checked"])
        self.assertEqual(card["read_source"], "app-read-mark")
        self.assertIsNotNone(card["read_at"])
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertIsNone(fav["GIANT KILLING"]["position_episode"])
        self.assertFalse(fav["GIANT KILLING"]["identified"])
        # A mark with no shelf card still complements the position.
        self.assertEqual(fav["別作品"]["position_episode"], "#10")
        self.assertEqual(fav["別作品"]["position_source"], "scan")
        self.assertEqual(fav["別作品"]["read_count"], 1)

    def test_manual_check_logs_manual_read(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        self.write_json(
            self.manga_path,
            {"items": [{"id": "magapoke-initial-d-324", "series": "頭文字D",
                        "episode": "Vol.324", "url": "https://example.test/ep/2"}]},
        )
        server.apply_check(
            config, threading.Lock(),
            {"kind": "manga", "id": "magapoke-initial-d-324", "checked": True},
        )
        state = server.build_state(config)
        self.assertEqual(state["manga"][0]["read_source"], "manual")
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["頭文字D"]["position_episode"], "Vol.324")
        self.assertEqual(fav["頭文字D"]["position_source"], "home")
        # Manual check records the card's episode URL as the position URL.
        self.assertEqual(
            fav["頭文字D"]["position_url"], "https://example.test/ep/2")

    def test_magapoke_rss_episode_url_resolution(self) -> None:
        feed = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<rss><channel>"
            "<item><title>【第370話】「邪王の教典（後編）」</title>"
            "<link>https://pocket.shonenmagazine.com/title/00617/episode/2</link></item>"
            "<item><title>【第370話】「邪王の教典（前編）」</title>"
            "<link>https://pocket.shonenmagazine.com/title/00617/episode/1</link></item>"
            "<item><title>【第二百四十話】赫い約束</title>"
            "<link>https://pocket.shonenmagazine.com/title/01310/episode/3</link></item>"
            "</channel></rss>"
        ).encode("utf-8")
        mapping = server._parse_magapoke_rss(feed)
        # Same label twice (前編/後編): newest first in the feed wins.
        self.assertTrue(mapping["第370話"].endswith("/episode/2"))
        self.assertTrue(mapping["第二百四十話"].endswith("/episode/3"))
        self.assertEqual(server._parse_magapoke_rss(b"not xml"), {})

        server._MAGAPOKE_RSS_CACHE.clear()
        calls = []

        class FeedResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def read(self, size=-1):
                return feed

        def fake_urlopen(req, timeout=None):
            calls.append(req.full_url)
            return FeedResponse()

        with mock.patch.object(server, "urlopen", fake_urlopen):
            url = server._magapoke_episode_url(
                "https://pocket.shonenmagazine.com/title/00617", "第370話")
            self.assertTrue(url.endswith("/episode/2"))
            # Cached: a second lookup does not refetch the feed.
            self.assertEqual(
                server._magapoke_episode_url(
                    "https://pocket.shonenmagazine.com/title/00617", "第370話"),
                url)
            self.assertEqual(len(calls), 1)
            # Non-Magapoke series never fetch.
            self.assertIsNone(server._magapoke_episode_url(
                "https://example.test/title/1", "第1話"))
            self.assertEqual(len(calls), 1)
        server._MAGAPOKE_RSS_CACHE.clear()

    def test_magapoke_availability_free_card_and_point_next(self) -> None:
        # Episode-page payload (Nuxt devalue): charge class per episode.
        def page(point, visible, ticket):
            data = [
                {"ticket_rental_enabled": 1, "point": 2,
                 "is_page_visible": 3},
                ticket, point, visible,
                {"free_episode_update_cycle_text": 5}, "毎週火曜",
            ]
            return (
                '<script id="__NUXT_DATA__" type="application/json">'
                + json.dumps(data) + "</script>"
            )

        self.assertEqual(
            server._parse_episode_availability(page(0, 1, 0))["kind"], "free")
        self.assertEqual(
            server._parse_episode_availability(page(75, 0, 1))["kind"],
            "ticket")
        point = server._parse_episode_availability(page(90, 0, 0))
        self.assertEqual(point["kind"], "point")
        self.assertEqual(point["point"], 90)
        self.assertEqual(point["free_update_text"], "毎週火曜")
        self.assertIsNone(server._parse_episode_availability("<html></html>"))

        config = self.make_config()
        self.write_json(self.manga_path, {"items": []})
        server.add_favorite(config, threading.Lock(), {
            "series": "ブルーロック", "site": "マガポケ",
            "url": "https://pocket.shonenmagazine.com/title/00617"})
        server.declare_read_position(
            config, threading.Lock(),
            {"series": "ブルーロック", "episode": "第370話",
             "url": "https://pocket.shonenmagazine.com/title/00617/episode/2"})
        feed = (
            '<?xml version="1.0" encoding="UTF-8"?><rss><channel>'
            "<item><title>【第372話】次</title>"
            "<link>https://pocket.shonenmagazine.com/title/00617/episode/4</link></item>"
            "<item><title>【第371話】無料</title>"
            "<link>https://pocket.shonenmagazine.com/title/00617/episode/3</link></item>"
            "<item><title>【第370話】既読</title>"
            "<link>https://pocket.shonenmagazine.com/title/00617/episode/2</link></item>"
            "</channel></rss>"
        ).encode("utf-8")
        pages = {"3": page(0, 1, 0), "4": page(90, 0, 0)}

        class Resp:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): return None
            def read(self, size=-1): return self.body

        def fake_urlopen(req, timeout=None):
            if "feed.xml" in req.full_url:
                return Resp(feed)
            return Resp(pages[req.full_url.rsplit("/", 1)[-1]].encode())

        server._MAGAPOKE_RSS_CACHE.clear()
        server._MAGAPOKE_AVAIL_CACHE.clear()
        with mock.patch.object(server, "urlopen", fake_urlopen):
            state = server.build_state(config)
        server._MAGAPOKE_RSS_CACHE.clear()
        server._MAGAPOKE_AVAIL_CACHE.clear()
        fav = state["manga_read"]["favorites"][0]
        self.assertEqual(fav["next_episode"], "第371話")
        self.assertEqual(fav["next_kind"], "free")
        # The free next episode reaches the shelf as an unread card
        # even though no ticket consumption created one.
        unread = [c for c in state["manga"] if not c["checked"]]
        self.assertEqual([c["episode"] for c in unread], ["第371話"])
        self.assertEqual(unread[0]["status_label"], "無料話・未読")



    def test_jumpplus_availability_free_card_skips_paid_and_future(self) -> None:
        # Jump+ (2027-01-03): newest episodes stay free for a window,
        # skipped ones turn paid, re-releases list future episodes.
        # Free episodes after the position reach the shelf even across
        # a paid gap; future episodes never do.
        def feed(items):
            body = "".join(
                f"<item><title>[{label}]作品</title>"
                f"<link>https://shonenjumpplus.com/episode/{ep}</link>"
                f"<pubDate>{pub}</pubDate></item>"
                for label, ep, pub in items)
            return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
                    f"<rss><channel>{body}</channel></rss>").encode("utf-8")

        all_feed = feed([
            ("第13話", 13, "Thu, 01 Jan 2099 15:00:00 +0000"),
            ("第１２話", 12, "Sat, 02 Jan 2027 15:00:00 +0000"),
            ("第11話", 11, "Sat, 26 Dec 2026 15:00:00 +0000"),
            ("第10話", 10, "Sat, 19 Dec 2026 15:00:00 +0000"),
        ])
        free_feed = feed([
            ("第１２話", 12, "Sat, 02 Jan 2027 15:00:00 +0000"),
            ("第1話", 1, "Sat, 01 Jan 2022 15:00:00 +0000"),
        ])
        # Full-width digits in labels normalize to match positions.
        self.assertEqual(
            server._parse_jumpplus_rss_items(all_feed)[1]["label"], "第12話")
        self.assertEqual(server._parse_jumpplus_rss_items(b"not xml"), [])

        config = self.make_config()
        self.write_json(self.manga_path, {"items": []})
        server.add_favorite(config, threading.Lock(), {
            "series": "作品", "site": "ジャンプ＋",
            "url": "https://shonenjumpplus.com/episode/1"})
        server.declare_read_position(
            config, threading.Lock(),
            {"series": "作品", "episode": "第10話",
             "url": "https://shonenjumpplus.com/episode/10"})

        class Resp:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): return None
            def read(self, size=-1): return self.body

        def fake_urlopen(req, timeout=None):
            if "free_only=1" in req.full_url:
                return Resp(free_feed)
            if "/rss/series/" in req.full_url:
                return Resp(all_feed)
            return Resp(
                b'<link href="https://shonenjumpplus.com/rss/series/999">')

        server._JUMPPLUS_CACHE.clear()
        with mock.patch.object(server, "urlopen", fake_urlopen):
            state = server.build_state(config)
        server._JUMPPLUS_CACHE.clear()
        fav = state["manga_read"]["favorites"][0]
        self.assertEqual(fav["next_episode"], "第11話")
        self.assertIsNone(fav["next_kind"])
        unread = [c for c in state["manga"] if not c["checked"]]
        self.assertEqual([c["episode"] for c in unread], ["第12話"])
        self.assertEqual(unread[0]["id"], "jumpplus-12")
        self.assertEqual(unread[0]["app"], "ジャンプ＋")

    def test_new_episode_check_seeds_then_marks_only_new(self) -> None:
        # 新しい未読チェック: 初回は種まきで新着にせず、変化なしは無言、
        # 新しく読めるようになった話だけ新着になる。
        config = self.make_config()
        self.write_json(self.manga_path, {"items": [
            {"id": "a-2", "series": "作品A", "episode": "第2話",
             "app": "マガポケ", "url": "https://example.test/2"}]})
        first = server.run_new_episode_check(config, force_refresh=False)
        self.assertEqual(first["new"], [])
        self.assertEqual(first["unread_count"], 1)
        state = server.build_state(config)
        self.assertFalse(state["manga"][0]["is_new"])
        self.assertEqual(state["manga_check"]["new_count"], 0)
        # 変化なし: 何も新着にならない。
        again = server.run_new_episode_check(config, force_refresh=False)
        self.assertEqual(again["new"], [])
        # 新しい未読が出た状態を模す。
        self.write_json(self.manga_path, {"items": [
            {"id": "a-2", "series": "作品A", "episode": "第2話",
             "app": "マガポケ", "url": "https://example.test/2"},
            {"id": "a-3", "series": "作品A", "episode": "第3話",
             "app": "マガポケ", "url": "https://example.test/3"}]})
        found = server.run_new_episode_check(config, force_refresh=False)
        self.assertEqual(found["new"],
                         [{"series": "作品A", "episode": "第3話"}])
        state = server.build_state(config)
        by_ep = {c["episode"]: c for c in state["manga"]}
        self.assertFalse(by_ep["第2話"]["is_new"])
        self.assertTrue(by_ep["第3話"]["is_new"])
        self.assertEqual(state["manga_check"]["new_count"], 1)
        self.assertIsNotNone(state["manga_check"]["checked_at"])
        # 読んだら新着から外れ、スナップショットからも消える。
        self.write_json(self.manga_path, {"items": [
            {"id": "a-2", "series": "作品A", "episode": "第2話",
             "app": "マガポケ", "url": "https://example.test/2"}]})
        server.run_new_episode_check(config, force_refresh=False)
        snapshot = server.load_new_check(config.manga_new_check_path)
        self.assertEqual(len(snapshot["seen"]), 1)

    def test_read_marks_rejects_bad_payload(self) -> None:
        config = self.make_config()
        with self.assertRaises(server.BadRequestError):
            server.record_read_marks(config, threading.Lock(), {"source": "link-open", "marks": [{"series": "x", "episode": "#1"}]})
        with self.assertRaises(server.BadRequestError):
            server.record_read_marks(config, threading.Lock(), {"source": "app-read-mark", "marks": []})

    def test_declared_position_wins_over_scan(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        self.write_json(
            self.manga_path,
            {"items": [
                {"id": "gk-330", "series": "GIANT KILLING", "episode": "#330",
                 "url": "https://example.test/ep/330"},
                {"id": "gk-331", "series": "GIANT KILLING", "episode": "#331",
                 "url": "https://example.test/ep/331"},
            ]},
        )
        lock = threading.Lock()
        # Scan sees the ticket-consumption mark on #331 (observation only).
        server.record_read_marks(config, lock, {"source": "app-read-mark", "marks": [
            {"series": "GIANT KILLING", "episode": "#331", "card_id": "gk-331"}]})
        # User declares #330: declaration is the truth, card #331 unread again.
        server.declare_read_position(
            config, lock, {"series": "GIANT KILLING", "episode": "#330"})
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["GIANT KILLING"]["position_episode"], "#330")
        self.assertEqual(fav["GIANT KILLING"]["position_source"], "declared")
        cards = {c["id"]: c for c in state["manga"]}
        self.assertTrue(cards["gk-330"]["checked"])
        self.assertFalse(cards["gk-331"]["checked"])
        # Later scan seeing #332 must not advance past the declaration,
        # nor mark the card read.
        server.record_read_marks(config, lock, {"source": "app-read-mark", "marks": [
            {"series": "GIANT KILLING", "episode": "#332", "card_id": "gk-331"}]})
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["GIANT KILLING"]["position_episode"], "#330")
        cards = {c["id"]: c for c in state["manga"]}
        self.assertFalse(cards["gk-331"]["checked"])

    def test_clear_read_position_returns_to_unidentified(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        self.write_json(
            self.manga_path,
            {"items": [
                {"id": "gk-331", "series": "GIANT KILLING", "episode": "#331",
                 "url": "https://example.test/ep/331"},
            ]},
        )
        lock = threading.Lock()
        server.declare_read_position(
            config, lock, {"series": "GIANT KILLING", "episode": "#331"})
        state = server.build_state(config)
        self.assertTrue(state["manga"][0]["checked"])
        # Undo of a first-time range mark.
        server.declare_read_position(
            config, lock, {"series": "GIANT KILLING", "clear": True})
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertFalse(fav["GIANT KILLING"]["identified"])
        self.assertFalse(state["manga"][0]["checked"])

    def test_favorites_unknown_list_and_kanji_episode(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        lock = threading.Lock()
        server.register_favorites(
            config, lock, {"series": ["WIND BREAKER", "川柳少女"]})
        server.record_read_marks(config, lock, {"source": "app-read-mark", "marks": [
            {"series": "WIND BREAKER", "episode": "第二百四十話"}]})
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["WIND BREAKER"]["position_episode"], "第二百四十話")
        self.assertTrue(fav["WIND BREAKER"]["identified"])
        self.assertFalse(fav["川柳少女"]["identified"])
        self.assertEqual(state["manga_read"]["unknown"], ["川柳少女"])
        self.assertEqual(server._episode_number("第二百四十話"), 240)
        self.assertEqual(server._episode_number("第12話"), 12)
        self.assertIsNone(server._episode_number("単行本宣伝話"))

    def test_chat_read_declaration_records_without_dispatch(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"

        def fake_reply(cfg, prefix, text, **kwargs):
            return '[[READ]]\n{"series": "川柳少女", "episode": "第30話"}'

        with mock.patch.object(server, "_fast_chat_reply", fake_reply):
            result = server.handle_chat(
                config, threading.Lock(),
                {"source": "unified-pwa", "text": "川柳少女は第30話まで読んだ"},
            )
        self.assertFalse(result["dispatched"])
        self.assertIn("記録しました", result["reply"])
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["川柳少女"]["position_episode"], "第30話")
        self.assertEqual(fav["川柳少女"]["position_source"], "declared")

    def test_chat_multi_declaration_deterministic_no_model(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        lock = threading.Lock()
        server.register_favorites(
            config, lock, {"series": ["おおきく振りかぶって", "川柳少女"]})

        def boom(cfg, prefix, text, **kwargs):
            raise AssertionError("model must not be called")

        with mock.patch.object(server, "_fast_chat_reply", boom):
            result = server.handle_chat(
                config, lock,
                {"source": "unified-pwa",
                 "text": "おおきく振りかぶっては第40回(1)まで読んだ。川柳少女は第150句まで読んだ"},
            )
        self.assertFalse(result["dispatched"])
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["おおきく振りかぶって"]["position_episode"], "第40回(1)")
        self.assertEqual(fav["川柳少女"]["position_episode"], "第150句")
        # Mixed requests are not deterministic-parsed.
        self.assertEqual(
            server.parse_read_declarations(
                config, "川柳少女は第151句まで読んだ。読むボタンがない"),
            [],
        )

    def test_declaration_alias_fullwidth_natural_phrasing(self) -> None:
        # 2027-01-01 second miss: alias + full-width digits + no 第 +
        # 無料話最新 context was dispatched to Muse instead of recorded.
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        lock = threading.Lock()
        server.register_favorites(
            config, lock, {"series": ["転生したらスライムだった件"]})

        def boom(cfg, prefix, text, **kwargs):
            raise AssertionError("model must not be called")

        with mock.patch.object(server, "_fast_chat_reply", boom):
            result = server.handle_chat(
                config, lock,
                {"source": "unified-pwa",
                 "text": "てんすらは、１４２話だった。これが無料わ最新で、ここまで読んでる"},
            )
        self.assertFalse(result["dispatched"])
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(
            fav["転生したらスライムだった件"]["position_episode"], "第142話")
        self.assertEqual(
            fav["転生したらスライムだった件"]["position_source"], "declared")

    def test_remove_manga_card(self) -> None:
        config = self.make_config()
        lock = threading.Lock()
        server.add_manga_card(config, lock, {
            "id": "wrong-148", "series": "転生したらスライムだった件",
            "episode": "第148話",
            "url": "https://pocket.shonenmagazine.com/title/00380/episode/447502",
        })
        result = server.remove_manga_card(config, lock, {"id": "wrong-148"})
        self.assertEqual(result["removed"], 1)
        state = server.build_state(config)
        self.assertNotIn("wrong-148", {c["id"] for c in state["manga"]})
        # Idempotent.
        result = server.remove_manga_card(config, lock, {"id": "wrong-148"})
        self.assertEqual(result["removed"], 0)

    def test_favorite_add_remove_any_site_keeps_history(self) -> None:
        config = self.make_config()
        config.manga_read_log_path = self.root / "manga-read-log.jsonl"
        config.manga_read_state_path = self.root / "manga-read-state.json"
        lock = threading.Lock()
        server.add_favorite(config, lock, {"series": "SPY×FAMILY", "site": "ジャンプ＋"})
        server.declare_read_position(
            config, lock, {"series": "SPY×FAMILY", "episode": "第100話"})
        server.remove_favorite(config, lock, {"series": "SPY×FAMILY"})
        state = server.build_state(config)
        # Removed from favorites; history remains in series record.
        self.assertNotIn("SPY×FAMILY", state["manga_read"]["unknown"])
        server.add_favorite(config, lock, {"series": "SPY×FAMILY", "site": "ジャンプ＋"})
        state = server.build_state(config)
        fav = {f["series"]: f for f in state["manga_read"]["favorites"]}
        self.assertEqual(fav["SPY×FAMILY"]["site"], "ジャンプ＋")
        self.assertEqual(fav["SPY×FAMILY"]["position_episode"], "第100話")
        self.assertTrue(state["manga_read"]["home_operation_ready"])

    # --- Issue #342 第2段: Decision 1 判定サービス統合テスト ---

    def _make_decision_config(
        self,
        *,
        mode: str = "enforce",
        url: str = "http://decision.test:8318",
        token: str = "test-secret-token-xyz",
        threshold: float = 0.80,
        timeout: float = 1.5,
    ) -> server.Config:
        cfg = self.make_config()
        cfg.decision_service_url = url
        cfg.decision_service_token = token
        cfg.decision_mode = mode
        cfg.decision_threshold = threshold
        cfg.decision_timeout = timeout
        return cfg

    def _fake_decision_urlopen(
        self,
        choice: str,
        confidence: float = 0.95,
        elapsed_ms: int = 120,
        calls: list | None = None,
    ):
        def fake_urlopen(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8")) if req.data else {}
            headers = {k.lower(): v for k, v in req.header_items()}
            if calls is not None:
                calls.append({
                    "url": req.full_url,
                    "headers": headers,
                    "payload": payload,
                    "timeout": timeout,
                })
            return FakeResponse({
                "profile": "voice_action",
                "choice": choice,
                "confidence": confidence,
                "probabilities": {choice: confidence},
                "elapsed_ms": elapsed_ms,
            })

        return fake_urlopen

    def test_decision_config_loading_and_validation(self) -> None:
        default_cfg = server.load_config({})
        self.assertEqual("", default_cfg.decision_service_url)
        self.assertEqual("", default_cfg.decision_service_token)
        self.assertEqual("off", default_cfg.decision_mode)
        self.assertAlmostEqual(0.80, default_cfg.decision_threshold)
        self.assertAlmostEqual(1.5, default_cfg.decision_timeout)

        # URL 未設定時は mode=enforce でも off 扱い
        no_url_cfg = server.load_config({"DECISION_MODE": "enforce"})
        self.assertEqual("off", no_url_cfg.decision_mode)

        # 範囲外・不正値は既定値へフォールバック
        invalid_cfg = server.load_config({
            "DECISION_SERVICE_URL": "http://decision.test:8318/",
            "DECISION_SERVICE_TOKEN": "tok",
            "DECISION_MODE": "unknown_mode",
            "DECISION_THRESHOLD": "1.5",
            "DECISION_TIMEOUT": "-2",
        })
        self.assertEqual("http://decision.test:8318", invalid_cfg.decision_service_url)
        self.assertEqual("off", invalid_cfg.decision_mode)
        self.assertAlmostEqual(0.80, invalid_cfg.decision_threshold)
        self.assertAlmostEqual(1.5, invalid_cfg.decision_timeout)

        nan_cfg = server.load_config({
            "DECISION_SERVICE_URL": "http://decision.test:8318",
            "DECISION_THRESHOLD": "nan",
            "DECISION_TIMEOUT": "inf",
        })
        self.assertAlmostEqual(0.80, nan_cfg.decision_threshold)
        self.assertAlmostEqual(1.5, nan_cfg.decision_timeout)

        valid_cfg = server.load_config({
            "DECISION_SERVICE_URL": "http://decision.test:8318",
            "DECISION_SERVICE_TOKEN": "tok",
            "DECISION_MODE": "ENFORCE",
            "DECISION_THRESHOLD": "0.0",
            "DECISION_TIMEOUT": "1.2",
        })
        self.assertEqual("enforce", valid_cfg.decision_mode)
        self.assertAlmostEqual(0.0, valid_cfg.decision_threshold)
        self.assertAlmostEqual(1.2, valid_cfg.decision_timeout)

    def test_japanese_time_parser_duration_and_alarm(self) -> None:
        # 数字・全角・漢数字・半・複合
        self.assertEqual(180, server.parse_duration_seconds("3分タイマー"))
        self.assertEqual(180, server.parse_duration_seconds("３分タイマー"))
        self.assertEqual(180, server.parse_duration_seconds("三分タイマー"))
        self.assertEqual(23, server.parse_duration_seconds("二十三秒計って"))
        self.assertEqual(1800, server.parse_duration_seconds("三十分"))
        self.assertEqual(120, server.parse_duration_seconds("百二十秒"))
        self.assertEqual(5400, server.parse_duration_seconds("1時間半タイマー"))
        self.assertEqual(210, server.parse_duration_seconds("3分半タイマー"))
        self.assertEqual(150, server.parse_duration_seconds("2分30秒タイマー"))
        self.assertEqual(5400, server.parse_duration_seconds("一時間三十分"))
        self.assertEqual(86400, server.parse_duration_seconds("24時間タイマー"))
        # 上限超過・0以下・解析不可
        self.assertIsNone(server.parse_duration_seconds("24時間1秒タイマー"))
        self.assertIsNone(server.parse_duration_seconds("25時間タイマー"))
        self.assertIsNone(server.parse_duration_seconds("0秒タイマー"))
        self.assertIsNone(server.parse_duration_seconds("0分タイマー"))
        self.assertIsNone(server.parse_duration_seconds("タイマーかけて"))

        # アラーム時刻
        self.assertEqual((7, 0), server.parse_alarm_time("7時にアラーム"))
        self.assertEqual((7, 30), server.parse_alarm_time("７時３０分に起こして"))
        self.assertEqual((7, 30), server.parse_alarm_time("7時半にアラーム"))
        self.assertEqual((19, 5), server.parse_alarm_time("十九時五分にアラーム"))
        self.assertEqual((19, 0), server.parse_alarm_time("午後7時にアラーム"))
        self.assertEqual((18, 30), server.parse_alarm_time("夕方6時半にアラーム"))
        self.assertEqual((23, 0), server.parse_alarm_time("夜11時にアラーム"))
        self.assertEqual((0, 0), server.parse_alarm_time("午前12時にアラーム"))
        self.assertEqual((12, 0), server.parse_alarm_time("午後12時にアラーム"))
        self.assertEqual((7, 0), server.parse_alarm_time("朝7時"))
        self.assertIsNone(server.parse_alarm_time("1時間タイマー"))
        self.assertIsNone(server.parse_alarm_time("24時にアラーム"))
        self.assertIsNone(server.parse_alarm_time("7時60分にアラーム"))
        self.assertIsNone(server.parse_alarm_time("アラームお願い"))

    def test_enforce_set_timer_alarm_stopwatch_and_info_actions(self) -> None:
        config = self._make_decision_config(mode="enforce")
        lock = threading.RLock()
        fixed_now = datetime(2027, 1, 1, 14, 5, 0, tzinfo=server.JST)

        cases = [
            ("watch", "3分タイマー", "set_timer", "3分タイマーを開始", {"type": "set_timer", "seconds": 180}),
            ("earbuds", "2分30秒計って", "set_timer", "2分30秒タイマーを開始", {"type": "set_timer", "seconds": 150}),
            ("watch", "午後7時半にアラーム", "set_alarm", "19時30分にアラームを設定", {"type": "set_alarm", "hour": 19, "minute": 30}),
            ("watch", "7時にアラーム", "set_alarm", "7時にアラームを設定", {"type": "set_alarm", "hour": 7, "minute": 0}),
            ("watch", "ストップウォッチ始めて", "stopwatch_start", "ストップウォッチを開始", {"type": "stopwatch", "command": "start"}),
            ("watch", "ストップウォッチ止めて", "stopwatch_stop", "ストップウォッチを停止", {"type": "stopwatch", "command": "stop"}),
            ("watch", "ストップウォッチ再開", "stopwatch_resume", "ストップウォッチを再開", {"type": "stopwatch", "command": "resume"}),
            ("watch", "ストップウォッチリセット", "stopwatch_reset", "ストップウォッチをリセット", {"type": "stopwatch", "command": "reset"}),
            ("watch", "今何秒？", "stopwatch_status", "ストップウォッチを確認します", {"type": "stopwatch", "command": "status"}),
            ("earbuds", "今何時？", "query_time", "今は14時5分です", {"type": "query_time"}),
            ("earbuds", "今日何日？", "query_date", "今日は1月1日、金曜日です", {"type": "query_date"}),
            ("watch", "電池残量は？", "query_battery", "電池残量を確認します", {"type": "query_battery"}),
            ("watch", "懐中電灯つけて", "open_flashlight", "懐中電灯をつけます", {"type": "open_flashlight"}),
        ]

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(
            server, "_fast_chat_reply", side_effect=AssertionError("LLM must not be called")
        ), mock.patch.object(server, "_jst_now", return_value=fixed_now):
            for source, text, choice, expected_reply, expected_action in cases:
                calls: list[dict] = []
                with mock.patch.object(
                    server, "urlopen", side_effect=self._fake_decision_urlopen(choice, 0.94, 85, calls)
                ):
                    result = server.handle_chat(config, lock, {"source": source, "text": text})
                self.assertFalse(result["dispatched"], msg=choice)
                self.assertEqual(expected_reply, result["reply"], msg=choice)
                self.assertEqual(expected_action, result["action"], msg=choice)
                self.assertEqual(1, len(calls))
                self.assertEqual("http://decision.test:8318/v1/decide", calls[0]["url"])
                self.assertEqual("Bearer test-secret-token-xyz", calls[0]["headers"].get("authorization"))
                self.assertEqual({"profile": "voice_action", "text": text}, calls[0]["payload"])

        # トークンが標準出力ログや agent_events に漏れていないこと
        self.assertNotIn("test-secret-token-xyz", buf.getvalue())
        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual(len(cases), len(events))
        self.assertEqual("action", events[0]["type"])
        self.assertEqual(
            {"choice": "set_timer", "confidence": 0.94, "elapsed_ms": 85},
            events[0]["detail"]["decision"],
        )
        self.assertNotIn("test-secret-token-xyz", json.dumps(events, ensure_ascii=False))

    def test_enforce_other_watch_dispatches_without_llm_and_earbuds_uses_chat_prefix(self) -> None:
        config = self._make_decision_config(mode="enforce")
        lock = threading.RLock()

        # watch + other -> 生成モデル未呼び出しで即投げ込み
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_decision_urlopen("other", 0.91, 70)
        ), mock.patch.object(
            server, "_fast_chat_reply", side_effect=AssertionError("watch other must not call LLM")
        ):
            watch_res = server.handle_chat(config, lock, {"source": "watch", "text": "明日の予定を整理して"})
        self.assertTrue(watch_res["dispatched"])
        self.assertEqual(server.DISPATCH_INTERIM_BY_SOURCE["watch"], watch_res["reply"])

        # earbuds + other -> 残り予算で即答経路（アクションJSON指示なし prefix）
        captured: list[dict] = []

        def fake_fast_reply(cfg, prefix, text, **kwargs):
            captured.append({"prefix": prefix, "text": text, "kwargs": kwargs})
            return "明日は晴れる予報です。"

        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_decision_urlopen("other", 0.92, 65)
        ), mock.patch.object(server, "_fast_chat_reply", side_effect=fake_fast_reply):
            earbuds_res = server.handle_chat(config, lock, {"source": "earbuds", "text": "明日の天気は？"})
        self.assertFalse(earbuds_res["dispatched"])
        self.assertEqual("明日は晴れる予報です。", earbuds_res["reply"])
        self.assertNotIn("action", earbuds_res)
        self.assertEqual(1, len(captured))
        self.assertNotIn("set_timer", captured[0]["prefix"])
        self.assertNotIn("open_flashlight", captured[0]["prefix"])
        self.assertIn(server.DISPATCH_MARKER, captured[0]["prefix"])
        self.assertLessEqual(captured[0]["kwargs"]["total_timeout"], server.EARBUDS_CHAT_TIMEOUT)

        # earbuds + other でモデルが誤ってアクションJSONを返してもアクションとして実行しない（malformed で投げ込み）
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_decision_urlopen("other", 0.90, 60)
        ), mock.patch.object(
            server, "_fast_chat_reply", return_value='{"action":"set_timer","seconds":180}'
        ):
            bad_json_res = server.handle_chat(config, lock, {"source": "earbuds", "text": "雑談です"})
        self.assertTrue(bad_json_res["dispatched"])
        self.assertNotIn("action", bad_json_res)
        self.assertEqual(server.FALLBACK_INTERIM_BY_SOURCE["earbuds"], bad_json_res["reply"])

    def test_enforce_failures_low_confidence_timeout_and_param_parse_dispatch_to_muse(self) -> None:
        config = self._make_decision_config(mode="enforce", threshold=0.80)
        lock = threading.RLock()

        # 1. 低信頼 -> 投げ込み (decision_low_confidence)
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_decision_urlopen("set_timer", 0.65, 90)
        ), mock.patch.object(
            server, "_fast_chat_reply", side_effect=AssertionError("must not fallback to LLM")
        ):
            r_low = server.handle_chat(config, lock, {"source": "watch", "text": "3分かな"})
        self.assertTrue(r_low["dispatched"])
        self.assertEqual(server.FALLBACK_INTERIM_BY_SOURCE["watch"], r_low["reply"])

        # 2. タイムアウト -> 投げ込み (decision_timeout)
        with mock.patch.object(
            server, "urlopen", side_effect=TimeoutError("timed out")
        ), mock.patch.object(
            server, "_fast_chat_reply", side_effect=AssertionError("must not fallback to LLM")
        ):
            r_to = server.handle_chat(config, lock, {"source": "earbuds", "text": "タイマー3分"})
        self.assertTrue(r_to["dispatched"])
        self.assertEqual(server.FALLBACK_INTERIM_BY_SOURCE["earbuds"], r_to["reply"])

        # 3. パラメータ解析失敗 -> 投げ込み (decision_param_parse)
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_decision_urlopen("set_timer", 0.95, 80)
        ), mock.patch.object(
            server, "_fast_chat_reply", side_effect=AssertionError("must not fallback to LLM")
        ):
            r_param = server.handle_chat(config, lock, {"source": "watch", "text": "タイマーお願い"})
        self.assertTrue(r_param["dispatched"])

        # 4. 判定サービス HTTP 502 エラー -> 投げ込み (decision_error)
        http_err = error.HTTPError("http://decision.test:8318/v1/decide", 502, "Bad Gateway", {}, None)
        with mock.patch.object(
            server, "urlopen", side_effect=http_err
        ), mock.patch.object(
            server, "_fast_chat_reply", side_effect=AssertionError("must not fallback to LLM")
        ):
            r_err = server.handle_chat(config, lock, {"source": "watch", "text": "今何時？"})
        self.assertTrue(r_err["dispatched"])

        events = server.agent_events_since(config, since=0)["events"]
        self.assertEqual(
            [
                "decision_low_confidence",
                "decision_timeout",
                "decision_param_parse",
                "decision_error",
            ],
            [e["detail"].get("failure") for e in events],
        )

    def test_enforce_without_decision_url_uses_legacy_path(self) -> None:
        config = self._make_decision_config(mode="enforce", url="")
        lock = threading.RLock()
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode('{"action":{"type":"query_time"},"reply":"14時"}', calls)
        ):
            result = server.handle_chat(config, lock, {"source": "watch", "text": "今何時？"})
        self.assertFalse(result["dispatched"])
        self.assertEqual({"type": "query_time"}, result["action"])
        self.assertIn("opencode.test", calls[0][0])

    def test_unified_pwa_source_unaffected_by_decision_enforce(self) -> None:
        config = self._make_decision_config(mode="enforce")
        lock = threading.RLock()
        calls: list[tuple[str, dict]] = []
        with mock.patch.object(
            server, "urlopen", side_effect=self._fake_opencode("PWA返答", calls)
        ):
            result = server.handle_chat(config, lock, {"source": "unified-pwa", "text": "3分タイマー"})
        self.assertEqual("PWA返答", result["reply"])
        self.assertTrue(all("opencode.test" in url for url, _ in calls))

    def test_shadow_mode_returns_legacy_without_delay_and_records_decision_shadow(self) -> None:
        config = self._make_decision_config(mode="shadow", token="shadow-secret-tok")
        lock = threading.RLock()
        decision_gate = threading.Event()

        def fake_decision(cfg, text, *, timeout=None):
            decision_gate.wait(timeout=2.0)
            return {"choice": "set_timer", "confidence": 0.96, "elapsed_ms": 45}

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(
            server, "_call_decision_service", side_effect=fake_decision
        ), mock.patch.object(
            server,
            "_fast_chat_reply",
            return_value='{"action":{"type":"set_timer","seconds":180},"reply":"3分タイマーを開始"}',
        ):
            t0 = time.monotonic()
            result = server.handle_chat(config, lock, {"source": "watch", "text": "3分タイマー秘匿発話"})
            handle_elapsed = time.monotonic() - t0
            # ack は shadow 判定の完了を待たない
            self.assertLess(handle_elapsed, 0.5)
            self.assertFalse(result["dispatched"])
            self.assertEqual({"type": "set_timer", "seconds": 180}, result["action"])
            decision_gate.set()
            server.wait_shadow_tasks(timeout=2.0)

        events = server.agent_events_since(config, since=0)["events"]
        shadow_events = [e for e in events if e["type"] == "decision_shadow"]
        self.assertEqual(1, len(shadow_events))
        ev = shadow_events[0]
        # 発話本文とトークンは記録しない
        self.assertEqual("", ev["user_text"])
        self.assertEqual("", ev["reply"])
        self.assertEqual("watch", ev["source"])
        self.assertEqual("set_timer", ev["detail"]["choice"])
        self.assertAlmostEqual(0.96, ev["detail"]["confidence"])
        self.assertEqual(45, ev["detail"]["elapsed_ms"])
        self.assertTrue(ev["detail"]["matched"])
        self.assertNotIn("秘匿発話", buf.getvalue())
        self.assertNotIn("shadow-secret-tok", buf.getvalue())
        self.assertNotIn("shadow-secret-tok", json.dumps(ev, ensure_ascii=False))

    def test_shadow_mode_stopwatch_matching_and_failure_isolation(self) -> None:
        config = self._make_decision_config(mode="shadow")
        lock = threading.RLock()

        # stopwatch は command まで比較（従来 start vs shadow stop -> False）
        with mock.patch.object(
            server,
            "_call_decision_service",
            return_value={"choice": "stopwatch_stop", "confidence": 0.91, "elapsed_ms": 50},
        ), mock.patch.object(
            server,
            "_fast_chat_reply",
            return_value='{"action":{"type":"stopwatch","command":"start"},"reply":"開始"}',
        ):
            res = server.handle_chat(config, lock, {"source": "watch", "text": "ストップウォッチ"})
        self.assertEqual({"type": "stopwatch", "command": "start"}, res["action"])
        server.wait_shadow_tasks(timeout=2.0)

        # shadow 失敗が本経路に影響しない
        with mock.patch.object(
            server, "_call_decision_service", side_effect=TimeoutError("shadow timeout")
        ), mock.patch.object(
            server, "_fast_chat_reply", return_value="通常返答"
        ):
            res2 = server.handle_chat(config, lock, {"source": "earbuds", "text": "元気？"})
        self.assertEqual("通常返答", res2["reply"])
        self.assertFalse(res2["dispatched"])
        server.wait_shadow_tasks(timeout=2.0)

        shadows = [
            e for e in server.agent_events_since(config, since=0)["events"]
            if e["type"] == "decision_shadow"
        ]
        self.assertEqual(2, len(shadows))
        self.assertFalse(shadows[0]["detail"]["matched"])
        self.assertEqual("decision_timeout", shadows[1]["detail"]["failure"])



if __name__ == "__main__":
    unittest.main()
