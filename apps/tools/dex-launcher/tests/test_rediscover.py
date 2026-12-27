import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dex_launcher import core  # noqa: E402
from dex_launcher.adapters import AdbAdapter, ScrcpyAdapter  # noqa: E402
from dex_launcher.app import Config, DexLauncher  # noqa: E402

TARGET_ID = "EXAMPLESERIAL001"
OTHER_ID = "EXAMPLESERIAL999"


class TestIdentityMatching(unittest.TestCase):
    def test_parse_identity(self):
        self.assertEqual(core.parse_identity(TARGET_ID + "\n"), TARGET_ID)
        self.assertEqual(core.parse_identity("unknown\n" + TARGET_ID), TARGET_ID)
        self.assertIsNone(core.parse_identity(""))
        self.assertIsNone(core.parse_identity("unknown\n"))
        self.assertIsNone(core.parse_identity("error: device unauthorized"))

    def test_identity_matches_requires_both(self):
        self.assertTrue(core.identity_matches(TARGET_ID, TARGET_ID))
        self.assertFalse(core.identity_matches(TARGET_ID, OTHER_ID))
        self.assertFalse(core.identity_matches(TARGET_ID, None))
        self.assertFalse(core.identity_matches(None, TARGET_ID))
        self.assertFalse(core.identity_matches(None, None))

    def test_choose_rediscovered_skips_unpaired_and_others(self):
        candidates = [
            ("192.0.2.20:41001", None),       # 未ペアリング（識別子なし）
            ("192.0.2.21:41001", OTHER_ID),   # 別端末
            ("192.0.2.22:41001", TARGET_ID),  # 本体
        ]
        self.assertEqual(
            core.choose_rediscovered(candidates, TARGET_ID), "192.0.2.22:41001")
        self.assertIsNone(core.choose_rediscovered(candidates[:2], TARGET_ID))
        self.assertIsNone(core.choose_rediscovered(candidates, None))

    def test_subnet_hosts(self):
        hosts = core.subnet_hosts("192.0.2.10")
        self.assertEqual(len(hosts), 254)
        self.assertIn("192.0.2.1", hosts)
        self.assertNotIn("192.0.2.0", hosts)
        self.assertNotIn("192.0.2.255", hosts)
        self.assertEqual(core.subnet_hosts("not-an-ip"), [])


class TestAdapterRediscover(unittest.TestCase):
    def _adapter(self):
        # addr -> (shell_ok, identity)
        table = {
            "192.0.2.20:41001": (False, ""),          # 未ペアリング
            "192.0.2.21:41001": (True, OTHER_ID),     # 別端末
            "192.0.2.22:41001": (True, TARGET_ID),    # 本体（IP変更先）
        }
        disconnected = []

        def runner(args, timeout):
            if args[:2] == ["adb", "connect"]:
                return 0, "connected"
            if args[:2] == ["adb", "disconnect"]:
                disconnected.append(args[2])
                return 0, "disconnected"
            if args[1] == "-s" and args[3] == "shell":
                ok, identity = table.get(args[2], (False, ""))
                if args[4] == "true":
                    return (0, "") if ok else (1, "")
                return (0, identity + "\n") if ok else (1, "error: device unauthorized")
            return 1, ""

        return AdbAdapter(runner=runner), disconnected

    def test_rediscover_finds_moved_phone_only(self):
        adb, disconnected = self._adapter()
        addr = adb.rediscover(
            "192.0.2.10", TARGET_ID,
            scan_ports=lambda host: [41001],
            find_alive=lambda hosts: ["192.0.2.20", "192.0.2.21", "192.0.2.22"],
        )
        self.assertEqual(addr, "192.0.2.22:41001")
        # 未ペアリング・別端末は掴まず切断する
        self.assertIn("192.0.2.20:41001", disconnected)
        self.assertIn("192.0.2.21:41001", disconnected)
        self.assertNotIn("192.0.2.22:41001", disconnected)

    def test_rediscover_without_identity_does_nothing(self):
        adb, _ = self._adapter()
        self.assertIsNone(adb.rediscover(
            "192.0.2.10", None,
            scan_ports=lambda host: [41001],
            find_alive=lambda hosts: ["192.0.2.22"],
        ))


class FakeAdb(AdbAdapter):
    """設定 IP では繋がらず、再発見で新 IP が見つかる状況。"""

    def __init__(self, discover_addr=None, rediscover_addr=None,
                 identities=None):
        self.discover_addr = discover_addr
        self.rediscover_addr = rediscover_addr
        self.identities = identities or {}
        self.disconnected = []

    def discover(self, phone_ip, saved_addr, scan_ports):
        return self.discover_addr

    def rediscover(self, phone_ip, expected_identity, scan_ports, find_alive):
        return self.rediscover_addr

    def identity(self, addr):
        return self.identities.get(addr)

    def disconnect(self, addr):
        self.disconnected.append(addr)


class FakeLogger:
    def __init__(self):
        self.events = []

    def log(self, event, **kw):
        self.events.append((event, kw))


class FakeToast:
    def show(self, message):
        return True

    def reset(self):
        pass


class TestAppRediscover(unittest.TestCase):
    def _launcher(self, tmp, config, adb):
        phases = []
        logger = FakeLogger()
        launcher = DexLauncher(
            config=config, adb=adb, scrcpy=ScrcpyAdapter(),
            on_phase=phases.append, sleep=lambda _: None,
            logger=logger, toast=FakeToast(),
        )
        return launcher, phases, logger

    def test_ip_change_updates_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "config.json"
            config_file.write_text(json.dumps(
                {"phone_ip": "192.0.2.10", "phone_identity": TARGET_ID}))
            config = Config(
                phone_ip="192.0.2.10", phone_identity=TARGET_ID,
                state_dir=Path(tmp), config_file=config_file, poll_seconds=0)
            adb = FakeAdb(rediscover_addr="192.0.2.22:41001")
            launcher, phases, logger = self._launcher(tmp, config, adb)
            addr = launcher.discover_phone()
            self.assertEqual(addr, "192.0.2.22:41001")
            saved = json.loads(config_file.read_text())
            self.assertEqual(saved["phone_ip"], "192.0.2.22")
            self.assertEqual(saved["phone_addr"], "192.0.2.22:41001")
            self.assertIn(core.Phase.REDISCOVERING, phases)
            # 識別子の値をログに書かない
            self.assertNotIn(TARGET_ID, json.dumps(logger.events))

    def test_identity_recorded_on_first_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "config.json"
            config_file.write_text(json.dumps({"phone_ip": "192.0.2.10"}))
            config = Config(
                phone_ip="192.0.2.10", state_dir=Path(tmp),
                config_file=config_file, poll_seconds=0)
            adb = FakeAdb(
                discover_addr="192.0.2.10:41001",
                identities={"192.0.2.10:41001": TARGET_ID})
            launcher, _, _ = self._launcher(tmp, config, adb)
            self.assertEqual(launcher.discover_phone(), "192.0.2.10:41001")
            saved = json.loads(config_file.read_text())
            self.assertEqual(saved["phone_identity"], TARGET_ID)

    def test_mismatched_device_at_configured_ip_not_grabbed(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "config.json"
            config_file.write_text(json.dumps(
                {"phone_ip": "192.0.2.10", "phone_identity": TARGET_ID}))
            config = Config(
                phone_ip="192.0.2.10", phone_identity=TARGET_ID,
                state_dir=Path(tmp), config_file=config_file, poll_seconds=0)
            # 設定 IP は別端末に割り当てられ、本体は新 IP にいる
            adb = FakeAdb(
                discover_addr="192.0.2.10:41001",
                rediscover_addr="192.0.2.22:41001",
                identities={"192.0.2.10:41001": OTHER_ID})
            launcher, _, logger = self._launcher(tmp, config, adb)
            self.assertEqual(launcher.discover_phone(), "192.0.2.22:41001")
            self.assertIn("192.0.2.10:41001", adb.disconnected)


if __name__ == "__main__":
    unittest.main()
