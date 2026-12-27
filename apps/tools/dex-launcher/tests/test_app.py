import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dex_launcher import core  # noqa: E402
from dex_launcher.adapters import AdbAdapter, ScrcpyAdapter  # noqa: E402
from dex_launcher.app import Config, DexLauncher  # noqa: E402


class FakeAdb(AdbAdapter):
    def __init__(self):
        self.calls = []

    def shell_ok(self, addr):
        return True

    def shell(self, addr, *cmd, timeout=10.0):
        self.calls.append(cmd)
        return "  Devices: bt_a2dp" if cmd[:2] == ("dumpsys", "audio") else ""


class FakeScrcpy(ScrcpyAdapter):
    def __init__(self, displays_sequence):
        self.sequence = list(displays_sequence)
        self.started = []
        self.is_running = False

    def list_displays(self, addr):
        if len(self.sequence) > 1:
            return self.sequence.pop(0)
        return self.sequence[0]

    def running(self):
        return self.is_running

    def start(self, addr, display_id, keyboard="uhid"):
        self.started.append(display_id)
        self.is_running = True

    def stop(self):
        self.is_running = False

    def raise_window(self):
        pass


class TestWatch(unittest.TestCase):
    def _launcher(self, scrcpy):
        phases = []
        launcher = DexLauncher(
            config=Config(poll_seconds=5),
            adb=FakeAdb(),
            scrcpy=scrcpy,
            on_phase=phases.append,
            sleep=lambda _: None,
        )
        return launcher, phases

    def test_window_opens_then_close_finishes(self):
        scrcpy = FakeScrcpy([[core.Display(0, 1080, 2400),
                              core.Display(5, 3840, 1080)]])
        launcher, phases = self._launcher(scrcpy)
        # 窓が出た直後に閉じられた状態を再現する
        original_tick = launcher.state.tick
        calls = {"n": 0}

        def tick(window_running, reopen, elapsed=1.0):
            calls["n"] += 1
            if calls["n"] >= 2:
                scrcpy.is_running = False
            return original_tick(window_running, reopen, elapsed)

        launcher.state.tick = tick
        action = launcher.watch("192.168.11.4:41179")
        self.assertIs(action, core.Action.FINISH)
        self.assertEqual(scrcpy.started, [5])
        self.assertIn(core.Phase.RUNNING, phases)

    def test_waits_while_no_display(self):
        # 表示が無い間は scrcpy を起動せず待つ。途中で表示が現れたら開く
        scrcpy = FakeScrcpy([
            [core.Display(0, 1080, 2400)],
            [core.Display(0, 1080, 2400)],
            [core.Display(0, 1080, 2400), core.Display(3, 1920, 1200)],
        ])
        launcher, _ = self._launcher(scrcpy)
        original_tick = launcher.state.tick
        calls = {"n": 0}

        def tick(window_running, reopen, elapsed=1.0):
            calls["n"] += 1
            if calls["n"] >= 4:
                scrcpy.is_running = False
            return original_tick(window_running, reopen, elapsed)

        launcher.state.tick = tick
        action = launcher.watch("192.168.11.4:41179")
        self.assertIs(action, core.Action.FINISH)
        self.assertEqual(scrcpy.started, [3])


if __name__ == "__main__":
    unittest.main()
