import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dex_launcher import app as app_module  # noqa: E402
from dex_launcher import core  # noqa: E402
from dex_launcher.adapters import AdbAdapter, ScrcpyAdapter  # noqa: E402
from dex_launcher.app import Config, DexLauncher  # noqa: E402


class FakeAdb(AdbAdapter):
    def __init__(self, discover_result=None):
        self.discover_result = discover_result

    def discover(self, phone_ip, saved_addr, scan_ports):
        return self.discover_result

    def identity(self, addr):
        return "example-serial"

    def shell_ok(self, addr):
        return True

    def shell(self, addr, *cmd, timeout=10.0):
        return "  Devices: bt_a2dp"


class FakeScrcpy(ScrcpyAdapter):
    def __init__(self, displays=None):
        self.displays = displays or [core.Display(0, 1080, 2400)]
        self.is_running = False
        self.started = []

    def list_displays(self, addr):
        return self.displays

    def running(self):
        return self.is_running

    def start(self, addr, display_id, keyboard="uhid"):
        self.started.append(display_id)
        self.is_running = True

    def stop(self):
        self.is_running = False

    def raise_window(self):
        pass


class FakeLogger:
    def __init__(self):
        self.events = []

    def log(self, event, **fields):
        self.events.append((event, fields))


class FakeToast:
    def __init__(self):
        self.messages = []

    def show(self, message):
        self.messages.append(message)
        return True

    def reset(self):
        pass


class TestCancelTimeout(unittest.TestCase):
    def _launcher(self, adb=None, scrcpy=None, clock=None, **config_kw):
        phases = []
        logger = FakeLogger()
        toast = FakeToast()
        launcher = DexLauncher(
            config=Config(phone_ip="192.0.2.10", **{"poll_seconds": 0, **config_kw}),
            adb=adb or FakeAdb(),
            scrcpy=scrcpy or FakeScrcpy(),
            on_phase=phases.append,
            sleep=lambda _: None,
            logger=logger,
            toast=toast,
            clock=clock or (lambda: 0.0),
        )
        return launcher, phases, logger, toast

    def test_repress_while_waiting_phone_cancels(self):
        launcher, phases, logger, toast = self._launcher()
        with mock.patch.object(app_module, "REOPEN_FILE") as reopen:
            reopen.exists.return_value = True
            self.assertIsNone(launcher.discover_phone())
        self.assertIn(core.Phase.CANCELLED, phases)
        self.assertIn("cancel", [e for e, _ in logger.events])
        self.assertTrue(any("もう一度押すと終了" in m for m in toast.messages))

    def test_wait_timeout_ends_discovery(self):
        times = iter([0.0, 0.0, 601.0, 601.0])
        launcher, phases, logger, _ = self._launcher(
            clock=lambda: next(times, 601.0), wait_timeout_seconds=600)
        with mock.patch.object(app_module, "REOPEN_FILE") as reopen:
            reopen.exists.return_value = False
            self.assertIsNone(launcher.discover_phone())
        self.assertIn(core.Phase.TIMED_OUT, phases)
        self.assertIn("timeout", [e for e, _ in logger.events])

    def test_repress_while_waiting_display_cancels(self):
        launcher, phases, logger, _ = self._launcher()
        with mock.patch.object(app_module, "REOPEN_FILE") as reopen:
            reopen.exists.return_value = True
            action = launcher.watch("192.0.2.10:41001")
        self.assertIs(action, core.Action.CANCEL)
        self.assertIn("cancel", [e for e, _ in logger.events])

    def test_timeout_while_waiting_display(self):
        times = iter([0.0, 601.0])
        launcher, phases, logger, _ = self._launcher(
            clock=lambda: next(times, 601.0), wait_timeout_seconds=600)
        with mock.patch.object(app_module, "REOPEN_FILE") as reopen:
            reopen.exists.return_value = False
            action = launcher.watch("192.0.2.10:41001")
        self.assertIs(action, core.Action.TIMEOUT)
        self.assertIn(core.Phase.TIMED_OUT, phases)

    def test_repress_while_window_running_is_not_cancel(self):
        # 窓表示中の再押下は従来通り（閉じた後の開き直し用）。キャンセルしない
        scrcpy = FakeScrcpy([core.Display(0, 1080, 2400),
                              core.Display(3, 1920, 1200)])
        launcher, phases, logger, _ = self._launcher(scrcpy=scrcpy, poll_seconds=5)
        original_tick = launcher.state.tick
        calls = {"n": 0}

        def tick(window_running, reopen, elapsed=1.0):
            calls["n"] += 1
            if calls["n"] >= 2:
                scrcpy.is_running = False
            return original_tick(window_running, reopen, elapsed)

        launcher.state.tick = tick
        with mock.patch.object(app_module, "REOPEN_FILE") as reopen:
            # 窓が出る前は合図なし、出た後に押された合図が残る
            calls = {"n": 0}
            def exists():
                calls["n"] += 1
                return calls["n"] > 1
            reopen.exists.side_effect = exists
            action = launcher.watch("192.0.2.10:41001")
        self.assertIs(action, core.Action.REOPEN)
        self.assertNotIn("cancel", [e for e, _ in logger.events])

    def test_core_judgments(self):
        self.assertTrue(core.is_waiting_phase(core.Phase.WAITING_PHONE))
        self.assertTrue(core.is_waiting_phase(core.Phase.WAITING_DISPLAY))
        self.assertFalse(core.is_waiting_phase(core.Phase.RUNNING))
        self.assertTrue(core.wait_timed_out(600, 600))
        self.assertFalse(core.wait_timed_out(599, 600))
        self.assertFalse(core.wait_timed_out(99999, 0))  # 0で無効


if __name__ == "__main__":
    unittest.main()
