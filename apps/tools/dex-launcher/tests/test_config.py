import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dex_launcher import config as config_mod
from dex_launcher.app import Config, DexLauncher
from dex_launcher.core import Phase


class TestConfigFile(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config_mod.save_config({"phone_ip": "192.0.2.10"}, path)
            self.assertEqual(
                config_mod.load_config(path), {"phone_ip": "192.0.2.10"})
            self.assertEqual(json.loads(path.read_text())["phone_ip"], "192.0.2.10")

    def test_missing_or_broken_file_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(config_mod.load_config(Path(tmp) / "none.json"), {})
            broken = Path(tmp) / "broken.json"
            broken.write_text("{not json")
            self.assertEqual(config_mod.load_config(broken), {})

    def test_from_env_reads_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config_mod.save_config({"phone_ip": "192.0.2.10"}, path)
            with mock.patch.dict(os.environ, {"DEX_LAUNCHER_CONFIG": str(path)}):
                os.environ.pop("XREAL_PHONE_IP", None)
                cfg = Config.from_env()
            self.assertEqual(cfg.phone_ip, "192.0.2.10")
            self.assertTrue(cfg.configured)

    def test_env_overrides_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config_mod.save_config({"phone_ip": "192.0.2.10"}, path)
            env = {"DEX_LAUNCHER_CONFIG": str(path), "XREAL_PHONE_IP": "192.0.2.99"}
            with mock.patch.dict(os.environ, env):
                cfg = Config.from_env()
            self.assertEqual(cfg.phone_ip, "192.0.2.99")

    def test_no_hardcoded_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"DEX_LAUNCHER_CONFIG": str(Path(tmp) / "none.json")}
            with mock.patch.dict(os.environ, env):
                os.environ.pop("XREAL_PHONE_IP", None)
                os.environ.pop("XREAL_PHONE_ADDR", None)
                cfg = Config.from_env()
            self.assertIsNone(cfg.phone_ip)
            self.assertFalse(cfg.configured)


class TestUnconfiguredRun(unittest.TestCase):
    def test_run_without_config_reports_unconfigured(self):
        phases = []
        events = []

        class FakeLogger:
            def log(self, event, **kw):
                events.append(event)

        class FakeToast:
            def show(self, message):
                phases.append(("toast", message))
                return True

            def reset(self):
                pass

        launcher = DexLauncher(
            config=Config(),
            on_phase=lambda phase: phases.append(phase),
            logger=FakeLogger(),
            toast=FakeToast(),
        )
        self.assertEqual(launcher.run(), 1)
        self.assertIn(Phase.UNCONFIGURED, phases)
        self.assertIn("unconfigured", events)


if __name__ == "__main__":
    unittest.main()
