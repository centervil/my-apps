from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))

import server  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "health_check", APP_DIR / "deploy" / "health-check.py"
)
health_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(health_check)

NOW = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)


def state(waiting_age=60, status_age=30):
    return {
        "sources": {
            "waiting": {"age_minutes": waiting_age},
            "status": {"age_minutes": status_age},
        }
    }


class EvaluateTest(unittest.TestCase):
    def test_healthy(self):
        self.assertEqual(
            health_check.evaluate(NOW, {"ok": True}, state(), {"items": []}, [], None),
            {},
        )

    def test_service_down_short_circuits(self):
        anomalies = health_check.evaluate(NOW, None, None, None, [], None)
        self.assertIn("service-down", anomalies)

    def test_stale_sources(self):
        anomalies = health_check.evaluate(
            NOW, {"ok": True}, state(waiting_age=14 * 60, status_age=180),
            {"items": []}, [], None,
        )
        self.assertIn("waiting-stale", anomalies)
        self.assertIn("status-stale", anomalies)

    def test_queue_backlog_and_failures(self):
        pending = {"items": [{"created_at": (NOW - timedelta(hours=1)).isoformat()}]}
        events = (
            [{"type": "edit_failed", "at": NOW.isoformat()}] * 3
            + [{"type": "fallback", "at": NOW.isoformat()}] * 5
        )
        anomalies = health_check.evaluate(
            NOW, {"ok": True}, state(), pending, events,
            {"status": "ci_failed", "detail": "https://example.invalid/pr/1"},
        )
        self.assertIn("queue-backlog", anomalies)
        self.assertIn("edit-failures", anomalies)
        self.assertIn("fallback-burst", anomalies)
        self.assertIn("formalize-blocked", anomalies)

    def test_old_events_do_not_count(self):
        events = [
            {"type": "edit_failed", "at": (NOW - timedelta(days=2)).isoformat()}
        ] * 5
        anomalies = health_check.evaluate(
            NOW, {"ok": True}, state(), {"items": []}, events, None
        )
        self.assertEqual(anomalies, {})


class LoadHealthTest(unittest.TestCase):
    def test_missing_file_is_ok(self):
        health = server._load_health(Path("/nonexistent/health.json"))
        self.assertTrue(health["ok"])
        self.assertEqual(health["anomalies"], {})

    def test_anomalies_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "health.json"
            path.write_text(json.dumps({
                "checked_at": "2026-12-31T15:00:00+09:00",
                "ok": False,
                "anomalies": {"status-stale": "運用データが古い"},
            }))
            health = server._load_health(path)
        self.assertFalse(health["ok"])
        self.assertEqual(health["anomalies"]["status-stale"], "運用データが古い")


if __name__ == "__main__":
    unittest.main()
