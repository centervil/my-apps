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

        parsed = server.parse_reservation_binary(binary_data)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["eventId"], 501)
        self.assertEqual(parsed[0]["storageId"], server.STORAGE_ID_EXTERNAL)
        self.assertEqual(parsed[0]["mode"], "3倍")
        self.assertEqual(parsed[1]["eventId"], 502)
        self.assertEqual(parsed[1]["mode"], "DR")
        self.assertEqual(parsed[1]["recordingOptionByte2"], server.RECORDING_OPTION_DR)

    def test_state_machine_and_workflow(self) -> None:
        # Initial state
        state = self.state_mgr.get_state()
        self.assertEqual(state["ps3_power"], "off")
        self.assertEqual(state["last_timer_status"], "unknown")

        # Add reservation triggers workflow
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
        for _ in range(10):
            if self.state_mgr.get_state()["ps3_power"] == "off" and self.state_mgr.get_state()["last_timer_status"] == "success":
                break
            time.sleep(0.3)

        final_state = self.state_mgr.get_state()
        self.assertEqual(final_state["ps3_power"], "off")
        self.assertIn("タイマーセット完了", final_state["reservations"][0]["status"])
        self.assertEqual(final_state["last_timer_status"], "success")
        self.assertTrue((self.data_dir / "pvr_reserve_list.reg").exists())


if __name__ == "__main__":
    unittest.main()
