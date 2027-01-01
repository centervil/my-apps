from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "provision_callers", APP_DIR / "deploy" / "provision-callers.py"
)
provision = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(provision)


class ProvisionCallersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.callers_file = self.root / "callers.json"
        self.tokens_dir = self.root / "tokens"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_ensure_defaults_creates_hashes_and_mode_600_tokens_without_printing_values(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = provision.main(
                [
                    "--callers-file",
                    str(self.callers_file),
                    "--tokens-dir",
                    str(self.tokens_dir),
                    "--ensure-defaults",
                ]
            )
        self.assertEqual(0, rc)

        callers_data = json.loads(self.callers_file.read_text(encoding="utf-8"))["callers"]
        self.assertEqual({"unified-pwa", "candidate-f-shadow"}, set(callers_data.keys()))
        self.assertEqual(["voice_action"], callers_data["unified-pwa"]["profiles"])
        self.assertEqual(60, callers_data["unified-pwa"]["rate_per_minute"])
        self.assertEqual(["news_axes"], callers_data["candidate-f-shadow"]["profiles"])
        self.assertEqual(10, callers_data["candidate-f-shadow"]["rate_per_minute"])

        for name in ("unified-pwa", "candidate-f-shadow"):
            tok_path = self.tokens_dir / f"{name}.token"
            self.assertTrue(tok_path.exists())
            mode = stat.S_IMODE(os.stat(tok_path).st_mode)
            self.assertEqual(0o600, mode)
            token_val = tok_path.read_text(encoding="utf-8").strip()
            self.assertGreaterEqual(len(token_val), 32)
            expected_hash = hashlib.sha256(token_val.encode("utf-8")).hexdigest()
            self.assertEqual(expected_hash, callers_data[name]["token_sha256"])
            self.assertNotIn(token_val, buf.getvalue())
            self.assertNotIn(expected_hash, buf.getvalue())

        # Re-running keeps existing tokens unchanged
        old_tok = (self.tokens_dir / "unified-pwa.token").read_text(encoding="utf-8")
        res2 = provision.ensure_defaults(self.callers_file, self.tokens_dir)
        self.assertEqual("kept", res2["unified-pwa"])
        self.assertEqual(old_tok, (self.tokens_dir / "unified-pwa.token").read_text(encoding="utf-8"))

    def test_rotate_and_revoke(self) -> None:
        provision.ensure_defaults(self.callers_file, self.tokens_dir)
        old_tok = (self.tokens_dir / "unified-pwa.token").read_text(encoding="utf-8").strip()
        old_hash = json.loads(self.callers_file.read_text(encoding="utf-8"))["callers"]["unified-pwa"]["token_sha256"]

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = provision.main(
                [
                    "--callers-file",
                    str(self.callers_file),
                    "--tokens-dir",
                    str(self.tokens_dir),
                    "--rotate",
                    "unified-pwa",
                ]
            )
        self.assertEqual(0, rc)
        new_tok = (self.tokens_dir / "unified-pwa.token").read_text(encoding="utf-8").strip()
        new_hash = json.loads(self.callers_file.read_text(encoding="utf-8"))["callers"]["unified-pwa"]["token_sha256"]
        self.assertNotEqual(old_tok, new_tok)
        self.assertNotEqual(old_hash, new_hash)
        self.assertNotIn(new_tok, buf.getvalue())

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = provision.main(
                [
                    "--callers-file",
                    str(self.callers_file),
                    "--tokens-dir",
                    str(self.tokens_dir),
                    "--revoke",
                    "unified-pwa",
                ]
            )
        self.assertEqual(0, rc2)
        self.assertIn("unified-pwa: revoked", buf2.getvalue())
        callers_after = json.loads(self.callers_file.read_text(encoding="utf-8"))["callers"]
        self.assertNotIn("unified-pwa", callers_after)
        self.assertFalse((self.tokens_dir / "unified-pwa.token").exists())


if __name__ == "__main__":
    unittest.main()
