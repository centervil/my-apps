from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from urllib import error, request

APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))

import server  # noqa: E402


EXPECTED_CHOICES = {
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
}


def sha256_hex(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class FakeClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class DecisionServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.callers_path = self.root / "callers.json"
        self.voice_token = "tok-voice-secret-abc"
        self.news_token = "tok-news-secret-xyz"
        self.write_callers(
            {
                "unified-pwa": {
                    "token_sha256": sha256_hex(self.voice_token),
                    "profiles": ["voice_action"],
                    "rate_per_minute": 60,
                },
                "candidate-f-shadow": {
                    "token_sha256": sha256_hex(self.news_token),
                    "profiles": ["news_axes"],
                    "rate_per_minute": 10,
                },
            }
        )
        self.clock = FakeClock()
        self.log_buf = io.StringIO()
        self.upstream_calls: list[dict[str, Any]] = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_callers(self, callers: dict[str, Any]) -> None:
        self.callers_path.write_text(
            json.dumps({"callers": callers}, ensure_ascii=False),
            encoding="utf-8",
        )

    def make_config(
        self,
        *,
        api_keys: tuple[tuple[int, str], ...] = (
            (2, "secret-key-slot-2"),
            (3, "secret-key-slot-3"),
        ),
        callers_path: Path | None = None,
    ) -> server.Config:
        return server.Config(
            host="127.0.0.1",
            port=0,
            callers_path=callers_path or self.callers_path,
            api_keys=api_keys,
            voice_action_timeout_sec=1.5,
            news_axes_timeout_sec=30.0,
        )

    def start_server(
        self,
        upstream_caller: Any,
        *,
        config: server.Config | None = None,
    ):
        cfg = config or self.make_config()
        httpd = server.make_server(
            cfg,
            upstream_caller=upstream_caller,
            log_stream=self.log_buf,
            clock=self.clock,
        )
        thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        thread.start()
        host, port = httpd.server_address[:2]
        return httpd, thread, f"http://{host}:{port}"

    def stop_server(self, httpd: Any, thread: threading.Thread) -> None:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)

    def request_raw(
        self,
        url: str,
        *,
        method: str = "POST",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        req = request.Request(url, data=body, method=method)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def post_decide(
        self,
        base_url: str,
        payload: object,
        *,
        token: str | None = None,
        content_type: str = "application/json",
    ) -> tuple[int, dict[str, Any]]:
        headers: dict[str, str] = {}
        if content_type is not None:
            headers["Content-Type"] = content_type
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        body = (
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        return self.request_raw(
            f"{base_url}/v1/decide",
            method="POST",
            body=body,
            headers=headers,
        )

    def log_records(self) -> list[dict[str, Any]]:
        lines = [line for line in self.log_buf.getvalue().splitlines() if line.strip()]
        return [json.loads(line) for line in lines]

    def ok_voice_upstream(self, choice: str = "set_timer", confidence: float = 0.93):
        probs = {opt: 0.0 for opt in EXPECTED_CHOICES}
        probs[choice] = confidence
        probs["other"] = round(1.0 - confidence, 4) if choice != "other" else confidence

        def _caller(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            self.upstream_calls.append(
                {"url": url, "api_key": api_key, "payload": payload, "timeout": timeout}
            )
            q_key = next(iter(payload["questions"].keys()))
            return {
                "answers": {
                    q_key: {
                        "type": "choice",
                        "choice": choice,
                        "confidence": confidence,
                        "probabilities": probs,
                    }
                }
            }

        return _caller

    def test_healthz_requires_no_auth_and_returns_only_ok(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            status, body = self.request_raw(f"{base_url}/healthz", method="GET")
            self.assertEqual(200, status)
            self.assertEqual({"ok": True}, body)
        finally:
            self.stop_server(httpd, thread)

    def test_auth_missing_and_invalid_token_return_401(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            status1, body1 = self.post_decide(
                base_url, {"profile": "voice_action", "text": "3分タイマー"}, token=None
            )
            self.assertEqual(401, status1)
            self.assertEqual({"error": "unauthorized"}, body1)

            status2, body2 = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token="wrong-token-value",
            )
            self.assertEqual(401, status2)
            self.assertEqual({"error": "unauthorized"}, body2)
            self.assertEqual([], self.upstream_calls)
        finally:
            self.stop_server(httpd, thread)

    def test_profile_not_allowed_returns_403(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            status, body = self.post_decide(
                base_url,
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": [{"feed": "JPCERT", "title": "脆弱性情報"}],
                },
                token=self.voice_token,
            )
            self.assertEqual(403, status)
            self.assertEqual({"error": "forbidden_profile"}, body)
            self.assertEqual([], self.upstream_calls)
        finally:
            self.stop_server(httpd, thread)

    def test_immediate_revocation_without_restart(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            status1, _ = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token=self.voice_token,
            )
            self.assertEqual(200, status1)

            # Remove unified-pwa and ensure mtime/inode update is detected immediately
            self.write_callers(
                {
                    "candidate-f-shadow": {
                        "token_sha256": sha256_hex(self.news_token),
                        "profiles": ["news_axes"],
                        "rate_per_minute": 10,
                    }
                }
            )
            os.utime(self.callers_path, ns=(time_ns := self.callers_path.stat().st_mtime_ns + 1_000_000, time_ns))

            status2, body2 = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token=self.voice_token,
            )
            self.assertEqual(401, status2)
            self.assertEqual({"error": "unauthorized"}, body2)
        finally:
            self.stop_server(httpd, thread)

    def test_rate_limit_429_and_window_recovery(self) -> None:
        self.write_callers(
            {
                "unified-pwa": {
                    "token_sha256": sha256_hex(self.voice_token),
                    "profiles": ["voice_action"],
                    "rate_per_minute": 2,
                }
            }
        )
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            for _ in range(2):
                s, _ = self.post_decide(
                    base_url,
                    {"profile": "voice_action", "text": "今何時"},
                    token=self.voice_token,
                )
                self.assertEqual(200, s)

            s3, b3 = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "今何時"},
                token=self.voice_token,
            )
            self.assertEqual(429, s3)
            self.assertEqual({"error": "rate_limited"}, b3)

            self.clock.advance(61.0)
            s4, _ = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "今何時"},
                token=self.voice_token,
            )
            self.assertEqual(200, s4)
        finally:
            self.stop_server(httpd, thread)

    def test_body_too_large_returns_413(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            oversized = b'{"profile":"voice_action","text":"' + (b"a" * 65600) + b'"}'
            status, body = self.post_decide(
                base_url,
                oversized,
                token=self.voice_token,
            )
            self.assertEqual(413, status)
            self.assertEqual({"error": "payload_too_large"}, body)
        finally:
            self.stop_server(httpd, thread)

    def test_voice_action_validation_400(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            for bad in [
                {"profile": "voice_action", "text": ""},
                {"profile": "voice_action", "text": "   "},
                {"profile": "voice_action", "text": "あ" * 501},
                {"profile": "voice_action", "text": 123},
                {"profile": "unknown", "text": "abc"},
            ]:
                status, body = self.post_decide(base_url, bad, token=self.voice_token)
                self.assertEqual(400, status, f"expected 400 for {bad}")
                self.assertIn("error", body)

            status_ct, _ = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token=self.voice_token,
                content_type="text/plain",
            )
            self.assertEqual(400, status_ct)
        finally:
            self.stop_server(httpd, thread)

    def test_news_axes_validation_400(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            bad_payloads = [
                {"profile": "news_axes", "date": "2027/01/01", "candidates": [{"feed": "A", "title": "B"}]},
                {"profile": "news_axes", "date": "2027-02-30", "candidates": [{"feed": "A", "title": "B"}]},
                {"profile": "news_axes", "date": "2027-01-01", "candidates": []},
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": [{"feed": "A", "title": "B"}] * 41,
                },
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": [{"feed": "F" * 101, "title": "B"}],
                },
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": [{"feed": "A", "title": "T" * 301}],
                },
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": [{"feed": " ", "title": "T"}],
                },
            ]
            for bad in bad_payloads:
                status, _ = self.post_decide(base_url, bad, token=self.news_token)
                self.assertEqual(400, status)
        finally:
            self.stop_server(httpd, thread)

    def test_voice_action_success_and_upstream_payload(self) -> None:
        httpd, thread, base_url = self.start_server(
            self.ok_voice_upstream(choice="set_timer", confidence=0.93)
        )
        try:
            utterance = "3分タイマーをセットして"
            status, body = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": utterance},
                token=self.voice_token,
            )
            self.assertEqual(200, status)
            self.assertEqual("voice_action", body["profile"])
            self.assertEqual("set_timer", body["choice"])
            self.assertAlmostEqual(0.93, body["confidence"])
            self.assertEqual(EXPECTED_CHOICES, set(body["probabilities"].keys()))
            self.assertIsInstance(body["elapsed_ms"], int)

            self.assertEqual(1, len(self.upstream_calls))
            call = self.upstream_calls[0]
            self.assertEqual(
                "https://generativelanguage.googleapis.com/v1beta/decisions",
                call["url"],
            )
            self.assertEqual("secret-key-slot-2", call["api_key"])
            self.assertEqual(1.5, call["timeout"])
            payload = call["payload"]
            self.assertEqual("gemini-decision-1", payload["model"])
            self.assertEqual(utterance, payload["input"])
            self.assertEqual(1, len(payload["questions"]))
            q = next(iter(payload["questions"].values()))
            self.assertEqual("choice", q["type"])
            self.assertEqual(EXPECTED_CHOICES, set(q["criteria"].keys()))
            self.assertIn("パラメータ", q["instructions"])
            self.assertIn("other", q["instructions"])
            self.assertIn("使い方", q["criteria"]["other"])
        finally:
            self.stop_server(httpd, thread)

    def test_key_rotation_on_upstream_429_and_exhaustion(self) -> None:
        attempts: list[str] = []

        def rotate_then_ok(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            attempts.append(api_key)
            if api_key == "secret-key-slot-2":
                raise server.UpstreamHTTPError(429, "quota exceeded secret-key-slot-2")
            q_key = next(iter(payload["questions"].keys()))
            probs = {opt: 0.0 for opt in EXPECTED_CHOICES}
            probs["query_time"] = 0.88
            probs["other"] = 0.12
            return {
                "answers": {
                    q_key: {
                        "type": "choice",
                        "choice": "query_time",
                        "confidence": 0.88,
                        "probabilities": probs,
                    }
                }
            }

        httpd, thread, base_url = self.start_server(rotate_then_ok)
        try:
            status, body = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "今何時？"},
                token=self.voice_token,
            )
            self.assertEqual(200, status)
            self.assertEqual("query_time", body["choice"])
            self.assertEqual(["secret-key-slot-2", "secret-key-slot-3"], attempts)
            records = self.log_records()
            self.assertEqual(3, records[-1]["key_slot"])
        finally:
            self.stop_server(httpd, thread)

        # All 429 -> 429
        self.log_buf.truncate(0)
        self.log_buf.seek(0)

        def all_429(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            raise server.UpstreamHTTPError(429, f"upstream rate limit for {api_key}")

        httpd2, thread2, base_url2 = self.start_server(all_429)
        try:
            status, body = self.post_decide(
                base_url2,
                {"profile": "voice_action", "text": "今何時？"},
                token=self.voice_token,
            )
            self.assertEqual(429, status)
            self.assertEqual({"error": "upstream_rate_limited"}, body)
            raw_log = self.log_buf.getvalue()
            self.assertNotIn("secret-key-slot", raw_log)
        finally:
            self.stop_server(httpd2, thread2)

    def test_upstream_timeout_504_does_not_retry(self) -> None:
        calls = 0

        def timeout_caller(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            nonlocal calls
            calls += 1
            raise server.UpstreamTimeoutError()

        httpd, thread, base_url = self.start_server(timeout_caller)
        try:
            status, body = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token=self.voice_token,
            )
            self.assertEqual(504, status)
            self.assertEqual({"error": "upstream_timeout"}, body)
            self.assertEqual(1, calls)
        finally:
            self.stop_server(httpd, thread)

    def test_upstream_invalid_responses_return_502(self) -> None:
        bad_responses: list[dict[str, Any]] = [
            {},
            {"answers": {}},
            {
                "answers": {
                    "intent": {
                        "type": "choice",
                        "choice": "hack_system",
                        "confidence": 0.9,
                        "probabilities": {"hack_system": 0.9},
                    }
                }
            },
            {
                "answers": {
                    "intent": {
                        "type": "choice",
                        "choice": "set_timer",
                        "confidence": 1.5,
                        "probabilities": {"set_timer": 1.5},
                    }
                }
            },
            {
                "answers": {
                    "intent": {
                        "type": "choice",
                        "choice": "set_timer",
                        "confidence": True,
                        "probabilities": {"set_timer": 0.9},
                    }
                }
            },
        ]
        for bad in bad_responses:
            def _caller(url: str, api_key: str, payload: dict[str, Any], timeout: float, resp=bad):
                if "intent" in resp.get("answers", {}):
                    q_key = next(iter(payload["questions"].keys()))
                    return {"answers": {q_key: resp["answers"]["intent"]}}
                return resp

            httpd, thread, base_url = self.start_server(_caller)
            try:
                status, body = self.post_decide(
                    base_url,
                    {"profile": "voice_action", "text": "3分タイマー"},
                    token=self.voice_token,
                )
                self.assertEqual(502, status)
                self.assertEqual({"error": "invalid_upstream_response"}, body)
            finally:
                self.stop_server(httpd, thread)

    def test_upstream_500_does_not_leak_upstream_body(self) -> None:
        def error_500(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            raise server.UpstreamHTTPError(500, "INTERNAL_UPSTREAM_DETAIL_DO_NOT_LEAK")

        httpd, thread, base_url = self.start_server(error_500)
        try:
            status, body = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token=self.voice_token,
            )
            self.assertEqual(502, status)
            self.assertEqual({"error": "upstream_error"}, body)
            self.assertNotIn("INTERNAL_UPSTREAM_DETAIL", json.dumps(body))
        finally:
            self.stop_server(httpd, thread)

    def test_primary_key_1_is_ignored_and_missing_keys_return_503(self) -> None:
        cfg = server.Config.from_env(
            {
                "GEMINI_API_KEY": "do-not-use-unnumbered",
                "GEMINI_API_KEY_1": "do-not-use-primary",
                "CALLERS_PATH": str(self.callers_path),
            }
        )
        self.assertEqual((), cfg.api_keys)

        httpd, thread, base_url = self.start_server(self.ok_voice_upstream(), config=cfg)
        try:
            status, body = self.post_decide(
                base_url,
                {"profile": "voice_action", "text": "3分タイマー"},
                token=self.voice_token,
            )
            self.assertEqual(503, status)
            self.assertEqual({"error": "keys_not_configured"}, body)
        finally:
            self.stop_server(httpd, thread)

    def test_news_axes_prompt_questions_and_row_order(self) -> None:
        def news_upstream(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            self.upstream_calls.append(
                {"url": url, "api_key": api_key, "payload": payload, "timeout": timeout}
            )
            return {
                "answers": {
                    "c1_domestic": {"type": "noul", "noul": 0.91, "confidence": 0.91},
                    "c1_harm": {"type": "noul", "noul": 0.82, "confidence": 0.82},
                    "c1_action": {"type": "noul", "noul": 0.73, "confidence": 0.73},
                    "c1_specific": {"type": "noul", "noul": 0.64, "confidence": 0.64},
                    "c1_novel": {"type": "noul", "noul": 0.55, "confidence": 0.55},
                    "c2_domestic": {"type": "noul", "noul": 0.12, "confidence": 0.88},
                    "c2_harm": {"type": "noul", "noul": 0.23, "confidence": 0.77},
                    "c2_action": {"type": "noul", "noul": 0.34, "confidence": 0.66},
                    "c2_specific": {"type": "noul", "noul": 0.45, "confidence": 0.55},
                    "c2_novel": {"type": "noul", "noul": 0.56, "confidence": 0.56},
                }
            }

        httpd, thread, base_url = self.start_server(news_upstream)
        try:
            candidates = [
                {"feed": "JPCERT", "title": "国内企業の製品Xで情報漏えい確認"},
                {"feed": "Bleeping", "title": "Weekly security digest"},
            ]
            status, body = self.post_decide(
                base_url,
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": candidates,
                },
                token=self.news_token,
            )
            self.assertEqual(200, status)
            self.assertEqual("news_axes", body["profile"])
            self.assertEqual(2, len(body["rows"]))
            self.assertAlmostEqual(0.91, body["rows"][0]["domestic"])
            self.assertAlmostEqual(0.12, body["rows"][1]["domestic"])
            self.assertAlmostEqual(0.56, body["rows"][1]["novel"])

            call = self.upstream_calls[0]
            self.assertEqual(30.0, call["timeout"])
            payload = call["payload"]
            expected_input = (
                "以下は2027-01-01頃のセキュリティニュース候補一覧である。\n"
                "候補1: [JPCERT] 国内企業の製品Xで情報漏えい確認\n"
                "候補2: [Bleeping] Weekly security digest"
            )
            self.assertEqual(expected_input, payload["input"])

            qs = payload["questions"]
            self.assertEqual(10, len(qs))
            self.assertEqual(
                {
                    "type": "noul",
                    "instructions": "候補1は国内関係のある事案か。",
                    "criteria": {
                        "true_description": "国内組織・サービス・自治体の事案、国内で広く使われる製品、国内標的を含む場合は該当",
                        "false_description": "海外の局所的事案で国内への関係が薄い場合は非該当",
                    },
                },
                qs["c1_domestic"],
            )
            self.assertEqual(
                "候補2では被害またはそのおそれが具体的に示されているか。",
                qs["c2_harm"]["instructions"],
            )
            self.assertEqual(
                "候補1は対応の緊急性が高いか。",
                qs["c1_action"]["instructions"],
            )
            self.assertEqual(
                "候補1は具体性のある事案か。",
                qs["c1_specific"]["instructions"],
            )
            self.assertEqual(
                "候補1には新規性があるか。",
                qs["c1_novel"]["instructions"],
            )
        finally:
            self.stop_server(httpd, thread)

    def test_logs_never_contain_text_titles_tokens_or_keys(self) -> None:
        httpd, thread, base_url = self.start_server(self.ok_voice_upstream())
        try:
            secret_utterance = "SECRET_UTTERANCE_PRIVATE_MEMO"
            self.post_decide(
                base_url,
                {"profile": "voice_action", "text": secret_utterance},
                token=self.voice_token,
            )
            self.post_decide(
                base_url,
                {"profile": "voice_action", "text": secret_utterance},
                token="SECRET_WRONG_TOKEN_999",
            )
        finally:
            self.stop_server(httpd, thread)

        def news_upstream(url: str, api_key: str, payload: dict[str, Any], timeout: float):
            return {
                "answers": {
                    f"c1_{axis}": {"type": "noul", "noul": 0.5, "confidence": 0.5}
                    for axis in ("domestic", "harm", "action", "specific", "novel")
                }
            }

        httpd2, thread2, base_url2 = self.start_server(news_upstream)
        secret_title = "SECRET_NEWS_TITLE_XYZ"
        try:
            self.post_decide(
                base_url2,
                {
                    "profile": "news_axes",
                    "date": "2027-01-01",
                    "candidates": [{"feed": "FeedA", "title": secret_title}],
                },
                token=self.news_token,
            )
        finally:
            self.stop_server(httpd2, thread2)

        raw = self.log_buf.getvalue()
        for forbidden in (
            secret_utterance,
            secret_title,
            self.voice_token,
            self.news_token,
            "SECRET_WRONG_TOKEN_999",
            "secret-key-slot-2",
            "secret-key-slot-3",
        ):
            self.assertNotIn(forbidden, raw)

        records = self.log_records()
        self.assertEqual(3, len(records))
        self.assertEqual("ok", records[0]["result"])
        self.assertEqual("unified-pwa", records[0]["caller"])
        self.assertEqual("voice_action", records[0]["profile"])
        self.assertEqual(len(secret_utterance), records[0]["input_len"])
        self.assertEqual("set_timer", records[0]["choice"])
        self.assertEqual(0.93, records[0]["confidence"])
        self.assertEqual(2, records[0]["key_slot"])
        self.assertEqual(200, records[0]["upstream_status"])
        self.assertIn("ts", records[0])

        self.assertEqual("unauthorized", records[1]["result"])
        self.assertEqual(1, records[2]["candidates"])

    def test_default_upstream_caller_blocks_redirects(self) -> None:
        class RedirectHandler:
            def open(self, req, timeout=None):
                raise error.HTTPError(req.full_url, 302, "Found", {}, None)

        with mock.patch.object(
            server, "_build_no_redirect_opener", return_value=RedirectHandler()
        ):
            with self.assertRaises(server.UpstreamHTTPError) as ctx:
                server.default_upstream_caller(
                    server.UPSTREAM_URL,
                    "dummy-key",
                    {"model": "gemini-decision-1"},
                    1.5,
                )
            self.assertEqual(302, ctx.exception.status)


if __name__ == "__main__":
    unittest.main()
