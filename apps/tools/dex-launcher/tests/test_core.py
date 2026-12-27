import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dex_launcher import core  # noqa: E402


class TestSelectDisplay(unittest.TestCase):
    def test_ultrawide_3840x1080_is_selected(self):
        displays = core.parse_displays(
            "display-id=0 (1080x2400)\n"
            "display-id=5 (3840x1080)\n"
        )
        self.assertEqual(core.select_display(displays).display_id, 5)

    def test_21_9_and_normal_resolutions(self):
        for text in ("display-id=3 (2560x1080)", "display-id=3 (1920x1200)"):
            displays = core.parse_displays("display-id=0 (1080x2400)\n" + text)
            self.assertEqual(core.select_display(displays).display_id, 3)

    def test_no_external_display_waits(self):
        displays = core.parse_displays("display-id=0 (1080x2400)")
        self.assertIsNone(core.select_display(displays))
        self.assertIsNone(core.select_display([]))

    def test_same_width_prefers_smaller_id(self):
        displays = core.parse_displays(
            "display-id=7 (1920x1200)\ndisplay-id=4 (1920x1200)"
        )
        self.assertEqual(core.select_display(displays).display_id, 4)


class TestDisplayTracker(unittest.TestCase):
    def test_first_display_starts_immediately(self):
        tracker = core.DisplayTracker()
        self.assertEqual(
            tracker.observe(core.Display(5, 3840, 1080), scrcpy_running=False), 5
        )

    def test_transient_display_does_not_restart(self):
        # 一時表示の点滅: 別 id が1回だけ見えて戻る場合は再起動しない
        tracker = core.DisplayTracker()
        tracker.observe(core.Display(5, 3840, 1080), scrcpy_running=False)
        self.assertIsNone(
            tracker.observe(core.Display(9, 640, 480), scrcpy_running=True))
        self.assertIsNone(
            tracker.observe(core.Display(5, 3840, 1080), scrcpy_running=True))

    def test_confirmed_change_restarts(self):
        tracker = core.DisplayTracker()
        tracker.observe(core.Display(5, 3840, 1080), scrcpy_running=False)
        self.assertIsNone(
            tracker.observe(core.Display(9, 1920, 1200), scrcpy_running=True))
        self.assertEqual(
            tracker.observe(core.Display(9, 1920, 1200), scrcpy_running=True), 9)

    def test_no_display_waits_and_keeps_current(self):
        tracker = core.DisplayTracker()
        tracker.observe(core.Display(5, 3840, 1080), scrcpy_running=False)
        self.assertIsNone(tracker.observe(None, scrcpy_running=False))
        self.assertIsNone(
            tracker.observe(core.Display(5, 3840, 1080), scrcpy_running=True))


class TestLauncherState(unittest.TestCase):
    def test_waits_indefinitely_before_first_window(self):
        state = core.LauncherState()
        for _ in range(100):
            self.assertIs(state.tick(False, False), core.Action.WAIT)

    def test_close_finishes_after_grace(self):
        state = core.LauncherState(close_grace_seconds=6)
        state.tick(True, False)
        for _ in range(5):
            self.assertIs(state.tick(False, False), core.Action.WAIT)
        self.assertIs(state.tick(False, False), core.Action.FINISH)

    def test_repress_right_after_close_reopens(self):
        state = core.LauncherState(close_grace_seconds=6)
        state.tick(True, False)
        for _ in range(5):
            state.tick(False, False)
        self.assertIs(state.tick(False, True), core.Action.REOPEN)
        # 開き直し後は再び「窓が出るまで待つ」状態に戻る
        for _ in range(20):
            self.assertIs(state.tick(False, False), core.Action.WAIT)

    def test_double_start_judgment(self):
        self.assertFalse(core.should_start(already_running=True))
        self.assertTrue(core.should_start(already_running=False))


class TestDiscoveryAndAudio(unittest.TestCase):
    def test_choose_phone_addr(self):
        devices = core.parse_adb_devices(
            "List of devices attached\n"
            "192.168.11.4:41179\tdevice\n"
            "192.168.11.9:5555\toffline\n"
        )
        self.assertEqual(
            core.choose_phone_addr(devices, "192.168.11.4"),
            "192.168.11.4:41179",
        )
        self.assertEqual(core.offline_serials(devices), ["192.168.11.9:5555"])

    def test_audio_switch_only_when_on_usb_headset(self):
        self.assertTrue(core.audio_needs_switch(
            "  Devices: usb_headset\n  other"))
        self.assertFalse(core.audio_needs_switch("  Devices: bt_a2dp"))
        self.assertFalse(core.audio_needs_switch(""))

    def test_find_tap_center(self):
        xml = ('<node text="メディア出力先" bounds="[0,100][200,300]"/>'
               '<node text="Galaxy Buds2 Pro" bounds="[10,400][110,500]"/>')
        self.assertEqual(core.find_tap_center(xml, "メディア出力先"), (100, 200))
        self.assertEqual(core.find_tap_center(xml, "Buds2 Pro"), (60, 450))
        self.assertIsNone(core.find_tap_center(xml, "存在しない"))

    def test_phone_lost_threshold(self):
        self.assertFalse(core.phone_lost(19))
        self.assertTrue(core.phone_lost(20))

    def test_version_compare(self):
        self.assertTrue(core.version_is_newer("0.2.0", "0.1.9"))
        self.assertFalse(core.version_is_newer("0.1.0", "0.1.0"))
        self.assertTrue(core.version_is_newer("v1.0", "0.9.9"))


if __name__ == "__main__":
    unittest.main()
