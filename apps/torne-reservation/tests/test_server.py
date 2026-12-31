from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server


class TorneReservationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.state_mgr = server.TorneReservationState(self.data_dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_reservation_binary_generation_and_parsing(self) -> None:
        reservations = [
            {
                "serialNumber": 999,
                "eventId": 501,
                "serviceId": 12,
                "storageId": server.STORAGE_ID_EXTERNAL,
                "mode": "3倍",
                "startTime": 1700000000,
                "endTime": 1700003600,
            },
            {
                "serialNumber": 888,
                "eventId": 502,
                "serviceId": 12,
                "storageId": server.STORAGE_ID_EXTERNAL,
                "mode": "DR",  # 未検証・見込み
                "startTime": 1700004000,
                "endTime": 1700007600,
            }
        ]

        reg_path = self.data_dir / "pvr_reserve_list.reg"
        binary_data = server.generate_reservation_binary(reservations, reg_path)
        self.assertTrue(reg_path.exists())

        # Check total file size: header (56 bytes) + 50 slots * 56 bytes = 2828 bytes
        expected_size = server.SLOT_SIZE + server.MAX_SLOTS * server.SLOT_SIZE
        self.assertEqual(len(binary_data), expected_size)

        # Direct offset verification of raw bytes for RecordingOption (4-byte field at offset 16 within slot)
        # Slot 0 starts at offset 56. RecordingOption 4-byte field is at offset 56 + 16 = 72.
        rec_opt_slot0 = binary_data[56 + 16 : 56 + 20]
        byte1, byte2 = rec_opt_slot0[0], rec_opt_slot0[1]
        self.assertEqual(byte1, 0x00)
        self.assertEqual(byte2, server.RECORDING_OPTION_3X)

        # Slot 1 starts at offset 56 + 56 = 112. RecordingOption at 112 + 16 = 128.
        rec_opt_slot1 = binary_data[112 + 16 : 112 + 20]
        byte1_s1, byte2_s1 = rec_opt_slot1[0], rec_opt_slot1[1]
        self.assertEqual(byte1_s1, 0x00)
        self.assertEqual(byte2_s1, server.RECORDING_OPTION_DR)

        # Slot 2 (empty slot 2) should be zero-filled
        slot2_data = binary_data[56 + 2 * server.SLOT_SIZE : 56 + 3 * server.SLOT_SIZE]
        self.assertEqual(slot2_data, b"\x00" * server.SLOT_SIZE)

        parsed = server.parse_reservation_binary(binary_data)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["eventId"], 501)
        self.assertEqual(parsed[0]["storageId"], server.STORAGE_ID_EXTERNAL)
        self.assertEqual(parsed[0]["mode"], "3倍")
        self.assertEqual(parsed[0]["recordingOptionByte1"], 0x00)
        self.assertEqual(parsed[0]["recordingOptionByte2"], server.RECORDING_OPTION_3X)
        self.assertEqual(parsed[1]["eventId"], 502)
        self.assertEqual(parsed[1]["mode"], "DR")
        self.assertEqual(parsed[1]["recordingOptionByte1"], 0x00)
        self.assertEqual(parsed[1]["recordingOptionByte2"], server.RECORDING_OPTION_DR)

    def test_state_machine_and_workflow(self) -> None:
        # Initial state
        state = self.state_mgr.get_state()
        self.assertEqual(state["ps3_power"], "off")
        self.assertEqual(state["last_timer_status"], "unknown")

        # Test failure path when mock timer success is False
        self.state_mgr._mock_timer_success = False

        new_res = {
            "eventId": 303,
            "serviceId": 10,
            "serialNumber": 1234,
            "storageId": server.STORAGE_ID_EXTERNAL,
            "mode": "3倍",
            "startTime": 1700000000,
            "endTime": 1700001000
        }
        added = self.state_mgr.add_reservation(new_res)
        self.assertEqual(added["status"], "受付しました（録画の準備中）")

        # Wait for background workflow to complete
        import time
        for _ in range(15):
            if self.state_mgr.get_state()["ps3_power"] == "off" and self.state_mgr.get_state()["last_timer_status"] == "failed":
                break
            time.sleep(0.3)

        final_state = self.state_mgr.get_state()
        self.assertEqual(final_state["ps3_power"], "off")
        self.assertIn("タイマーセット失敗", final_state["reservations"][0]["status"])
        self.assertEqual(final_state["last_timer_status"], "failed")
        self.assertNotIn("タイマーセット完了", final_state["reservations"][0]["status"])

    def test_authentication(self) -> None:
        import os
        from http.server import HTTPServer
        import threading
        import urllib.request

        server.TorneHandler.state_manager = self.state_mgr
        httpd = HTTPServer(("127.0.0.1", 0), server.TorneHandler)
        port = httpd.server_port
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        base_url = f"http://127.0.0.1:{port}/api/state"

        try:
            # 1. Unauthenticated request without MOCK_AUTH_BYPASS -> 401
            os.environ.pop("MOCK_AUTH_BYPASS", None)
            os.environ.pop("GOOGLE_WHITELIST", None)
            os.environ.pop("FIRETV_TOKENS", None)

            req = urllib.request.Request(base_url)
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 401)

            # 2. Authenticated with correct Google Whitelist
            os.environ["GOOGLE_WHITELIST"] = "test@example.com"
            req = urllib.request.Request(base_url, headers={"X-Google-Email": "test@example.com"})
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)

            # 3. Authenticated with correct Fire TV Token
            os.environ.pop("GOOGLE_WHITELIST", None)
            os.environ["FIRETV_TOKENS"] = "secret-token-999"
            req = urllib.request.Request(base_url, headers={"X-FireTV-Token": "secret-token-999"})
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)

        finally:
            httpd.shutdown()
            httpd.server_close()
            os.environ.pop("GOOGLE_WHITELIST", None)
            os.environ.pop("FIRETV_TOKENS", None)


if __name__ == "__main__":
    unittest.main()
