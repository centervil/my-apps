"""ログ・トレース・トーストのテスト。"""
import json
import tempfile
import unittest
from pathlib import Path

from dex_launcher import core
from dex_launcher.logging_ import EventLogger
from dex_launcher.toast import Toast
from dex_launcher.trace import collect_trace, format_sections, parse_sections


class TestEventLogger(unittest.TestCase):
    def test_writes_json_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(Path(tmp), clock=lambda: 123.0)
            logger.log("start", keyboard="uhid")
            logger.log("phase", phase="WAITING_PHONE")
            lines = (Path(tmp) / "dex-launcher.jsonl").read_text().splitlines()
            self.assertEqual(len(lines), 2)
            first = json.loads(lines[0])
            self.assertEqual(first["event"], "start")
            self.assertEqual(first["ts"], 123.0)

    def test_rotation_keeps_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(Path(tmp), max_bytes=200, keep=3,
                                 clock=lambda: 0.0)
            for i in range(50):
                logger.log("tick", i=i)
            files = sorted(Path(tmp).glob("dex-launcher.jsonl*"))
            self.assertLessEqual(len(files), 3)
            for f in files:
                self.assertLessEqual(f.stat().st_size, 260)
            tail = logger.tail(max_lines=5)
            self.assertEqual(len(tail), 5)
            self.assertEqual(json.loads(tail[-1])["i"], 49)

    def test_write_failure_does_not_raise(self):
        logger = EventLogger(Path("/nonexistent-root-xyz/sub"))
        logger.log("start")  # 例外にならないこと


class TestToast(unittest.TestCase):
    def test_shows_once_per_message(self):
        calls = []
        toast = Toast(runner=calls.append, which=lambda _: "/usr/bin/notify-send")
        self.assertTrue(toast.show("スマホを探しています…"))
        self.assertFalse(toast.show("スマホを探しています…"))
        self.assertTrue(toast.show("XREAL接続待ち…"))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "notify-send")

    def test_unavailable_is_noop(self):
        calls = []
        toast = Toast(runner=calls.append, which=lambda _: None)
        self.assertFalse(toast.show("スマホを探しています…"))
        self.assertEqual(calls, [])


class TestTrace(unittest.TestCase):
    def test_sections_roundtrip(self):
        text = format_sections([("a", "1\n2"), ("b", "3")])
        self.assertEqual(parse_sections(text), {"a": "1\n2", "b": "3"})

    def test_fixture_replay_selects_ultrawide(self):
        fixture = Path(__file__).parent / "fixtures" / "sample-trace.txt"
        sections = parse_sections(fixture.read_text())
        displays = core.parse_displays(sections["scrcpy --list-displays"])
        selected = core.select_display(displays)
        self.assertEqual(selected.display_id, 3)
        self.assertEqual(selected.width, 3840)

    def test_collect_trace_with_stub_runner(self):
        outputs = {
            ("scrcpy", "--version"): "scrcpy 2.7",
            ("adb", "version"): "Android Debug Bridge version 1.0.41",
            ("adb", "devices"): "List of devices attached",
        }

        def runner(args, timeout):
            return 0, outputs.get(tuple(args), "")

        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(Path(tmp), clock=lambda: 0.0)
            logger.log("start")
            text = collect_trace(logger=logger, runner=runner, clock=lambda: 0.0)
        sections = parse_sections(text)
        self.assertIn("scrcpy 2.7", sections["scrcpy --version"])
        self.assertIn('"event": "start"', sections["log tail"])


if __name__ == "__main__":
    unittest.main()
