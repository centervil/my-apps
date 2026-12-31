#!/usr/bin/env python3
"""Torne Reservation App backend (Python standard library only).

Implements public layer, relay layer (TH80 mock), authentication (Google whitelist & Fire TV token),
reservation binary generation (pvr_reserve_list.reg), and reservation state machine.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

APP_DIR = Path(__file__).resolve().parent
DEFAULT_PUBLIC_DIR = APP_DIR / "public"
DEFAULT_DATA_DIR = APP_DIR / "data"
DEFAULT_PORT = 8318

# Reservation binary format constants
SLOT_SIZE = 56
MAX_SLOTS = 50
STORAGE_ID_EXTERNAL = 254403752  # 外付けHDD
STORAGE_ID_INTERNAL = 0          # 本体HDD
RECORDING_OPTION_3X = 0x11       # 3倍 (実証済み)
RECORDING_OPTION_DR = 0x10       # DR (見込み、未検証)


class TorneReservationState:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.ps3_power = "off"  # off, starting, on, turning_off
        self.last_timer_status = "unknown"  # unknown, success, failed
        self.epg_last_updated = datetime_now_iso()
        self._init_files()

    def _init_files(self) -> None:
        self.reservations_path = self.data_dir / "reservations.json"
        if not self.reservations_path.exists():
            self._write_json(self.reservations_path, [])
        self.recordings_path = self.data_dir / "recordings.json"
        if not self.recordings_path.exists():
            self._write_json(self.recordings_path, [
                {"id": 1, "title": "モック番組1", "channel": "BS1", "duration": "60分", "storage": "外付けHDD", "mode": "3倍"}
            ])
        self.epg_path = self.data_dir / "epg.json"
        if not self.epg_path.exists():
            self._write_json(self.epg_path, [
                {"channel": "BS1", "time": "20:00", "title": "モックアニメ1", "eventId": 101, "serviceId": 10},
                {"channel": "BS1", "time": "21:00", "title": "モックドラマ1", "eventId": 102, "serviceId": 10},
                {"channel": "総合", "time": "19:30", "title": "モックニュース1", "eventId": 201, "serviceId": 20},
            ])

    def _read_json(self, path: Path) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _write_json(self, path: Path, data: Any) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_state(self) -> dict[str, Any]:
        with self.lock:
            return {
                "ps3_power": self.ps3_power,
                "last_timer_status": self.last_timer_status,
                "epg_last_updated": self.epg_last_updated,
                "reservations": self._read_json(self.reservations_path),
                "recordings": self._read_json(self.recordings_path),
                "epg": self._read_json(self.epg_path),
            }

    def start_ps3(self) -> None:
        with self.lock:
            self.ps3_power = "starting"
        # Simulate background PS3 boot
        def _boot():
            time.sleep(1.0)
            with self.lock:
                self.ps3_power = "on"
        threading.Thread(target=_boot, daemon=True).start()

    def shutdown_ps3(self) -> None:
        with self.lock:
            self.ps3_power = "turning_off"
        def _shutdown():
            time.sleep(1.0)
            with self.lock:
                self.ps3_power = "off"
        threading.Thread(target=_shutdown, daemon=True).start()

    def add_reservation(self, item: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            reservations = self._read_json(self.reservations_path)
            item["id"] = len(reservations) + 1
            item["status"] = "受付しました（録画の準備中）"
            reservations.append(item)
            self._write_json(self.reservations_path, reservations)

        # Trigger background reservation workflow: write reg -> start torna -> set timer -> update status
        threading.Thread(target=self._process_reservation_workflow, args=(item,), daemon=True).start()
        return item

    def _process_reservation_workflow(self, item: dict[str, Any]) -> None:
        # 1. Ensure PS3 is on
        with self.lock:
            self.ps3_power = "on"
        time.sleep(0.5)

        # 2. Write to pvr_reserve_list.reg
        try:
            reservations = self._read_json(self.reservations_path)
            generate_reservation_binary(reservations, self.data_dir / "pvr_reserve_list.reg")
        except Exception:
            with self.lock:
                self.last_timer_status = "failed"
                self._update_reservation_status(item["id"], "予約失敗（バイナリ書き込みエラー）")
            return

        # 3. Simulate Torne start & exit to set timer
        time.sleep(1.0)
        success = getattr(self, "_mock_timer_success", True)  # Mock success condition or swappable

        with self.lock:
            if success:
                self.last_timer_status = "success"
                self._update_reservation_status(item["id"], "タイマーセット完了（録画予約確定）")
            else:
                self.last_timer_status = "failed"
                self._update_reservation_status(item["id"], "タイマーセット失敗（PS3無応答）")

        # 4. Turn off PS3 if no other active tasks
        self.shutdown_ps3()

    def _update_reservation_status(self, res_id: int, status_text: str) -> None:
        reservations = self._read_json(self.reservations_path)
        for r in reservations:
            if r.get("id") == res_id:
                r["status"] = status_text
        self._write_json(self.reservations_path, reservations)


def datetime_now_iso() -> str:
    from datetime import datetime, timezone, timedelta
    jst = timezone(timedelta(hours=9))
    return datetime.now(jst).isoformat()


def generate_reservation_binary(reservations: list[dict[str, Any]], out_path: Path) -> bytes:
    """Generate pvr_reserve_list.reg binary format (仮置き・実機未検証).

    Header: 2 bytes count (little-endian), followed by padding/header fields.
    Format: Header + 50 slots * 56 bytes (empty slots are zero-filled).
    RecordingOption: 4-byte field where the 2nd byte is 0x11 (3x) or 0x10 (DR). 1st byte is 0.
    """
    count = min(len(reservations), MAX_SLOTS)
    header = struct.pack("<H", count) + b"\x00" * (SLOT_SIZE - 2)
    slots_data = bytearray(header)

    # Write actual reservations up to MAX_SLOTS
    for r in reservations[:MAX_SLOTS]:
        serial = int(r.get("serialNumber", 12345))
        event_id = int(r.get("eventId", 100))
        service_id = int(r.get("serviceId", 10))
        storage_id = int(r.get("storageId", STORAGE_ID_EXTERNAL))
        
        mode_str = r.get("mode", "3倍")
        rec_opt_byte2 = RECORDING_OPTION_DR if mode_str == "DR" else RECORDING_OPTION_3X
        
        start_time = int(r.get("startTime", 1700000000))
        end_time = int(r.get("endTime", 1700003600))

        # 56 bytes per slot packing:
        # RecordingOption is a 4-byte field where 1st byte is 0x00, 2nd byte is rec_opt_byte2 (0x11/0x10), 3rd-4th are 0.
        rec_opt_bytes = struct.pack("<BBxx", 0x00, rec_opt_byte2)

        slot = struct.pack(
            "<IIII 4s Q Q 20s",
            serial,
            event_id,
            service_id,
            storage_id,
            rec_opt_bytes,
            start_time,
            end_time,
            b"\x00" * 20
        )
        assert len(slot) == SLOT_SIZE
        slots_data.extend(slot)

    # Pad remaining slots up to exactly MAX_SLOTS (50 slots total)
    current_slots_count = len(reservations[:MAX_SLOTS])
    for _ in range(current_slots_count, MAX_SLOTS):
        slots_data.extend(b"\x00" * SLOT_SIZE)

    out_path.write_bytes(slots_data)
    return bytes(slots_data)


def parse_reservation_binary(data: bytes) -> list[dict[str, Any]]:
    if len(data) < SLOT_SIZE:
        return []
    count = struct.unpack("<H", data[0:2])[0]
    reservations = []
    offset = SLOT_SIZE
    for i in range(MAX_SLOTS):
        if offset + SLOT_SIZE > len(data):
            break
        chunk = data[offset:offset + SLOT_SIZE]
        serial, event_id, service_id, storage_id, rec_opt_bytes, start_t, end_t = struct.unpack("<IIII 4s Q Q", chunk[:36])
        
        # 1st byte and 2nd byte of recording option 4-byte field
        rec_opt1, rec_opt2 = struct.unpack("<BB", rec_opt_bytes[:2])
        
        # If slot is completely zero-filled and beyond count, we can break or skip
        if i >= count and chunk == b"\x00" * SLOT_SIZE:
            offset += SLOT_SIZE
            continue

        mode = "DR" if rec_opt2 == RECORDING_OPTION_DR else "3倍"
        reservations.append({
            "serialNumber": serial,
            "eventId": event_id,
            "serviceId": service_id,
            "storageId": storage_id,
            "recordingOptionByte1": rec_opt1,
            "recordingOptionByte2": rec_opt2,
            "mode": mode,
            "startTime": start_t,
            "endTime": end_t,
        })
        offset += SLOT_SIZE
    return reservations


class TorneHandler(BaseHTTPRequestHandler):
    state_manager: TorneReservationState = None  # type: ignore
    public_dir: Path = DEFAULT_PUBLIC_DIR

    def do_GET(self) -> int | None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/healthz":
            self._send_json({"status": "ok"})
            return None

        if path.startswith("/api/"):
            # Authentication check
            if not self._check_auth():
                self._send_json({"error": "Unauthorized"}, status=401)
                return None

            if path == "/api/state":
                self._send_json(self.state_manager.get_state())
                return None

        # Serve static frontend files
        self._serve_static(path)
        return None

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/"):
            if not self._check_auth():
                self._send_json({"error": "Unauthorized"}, status=401)
                return

            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception:
                payload = {}

            if path == "/api/ps3/start":
                self.state_manager.start_ps3()
                self._send_json({"status": "started", "ps3_power": self.state_manager.ps3_power})
                return

            if path == "/api/ps3/shutdown":
                self.state_manager.shutdown_ps3()
                self._send_json({"status": "shutting_down", "ps3_power": self.state_manager.ps3_power})
                return

            if path == "/api/reservations":
                new_item = self.state_manager.add_reservation(payload)
                self._send_json({"status": "accepted", "reservation": new_item}, status=201)
                return

        self._send_json({"error": "Not Found"}, status=404)

    def _check_auth(self) -> bool:
        # Check Google Whitelist (simulated via header X-Google-Email)
        google_email = self.headers.get("X-Google-Email", "")
        whitelist_env = os.environ.get("GOOGLE_WHITELIST", "")
        whitelist = [e.strip() for e in whitelist_env.split(",") if e.strip()]
        if google_email and whitelist and google_email in whitelist:
            return True

        # Check Fire TV Token (simulated via header X-FireTV-Token)
        firetv_token = self.headers.get("X-FireTV-Token", "")
        tokens_env = os.environ.get("FIRETV_TOKENS", "")
        valid_tokens = [t.strip() for t in tokens_env.split(",") if t.strip()]
        if firetv_token and valid_tokens and firetv_token in valid_tokens:
            return True

        # Allow bypass in test environment only if MOCK_AUTH_BYPASS is explicitly "1"
        if os.environ.get("MOCK_AUTH_BYPASS") == "1":
            return True

        return False

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, path: str) -> None:
        if path == "/" or path == "":
            path = "/index.html"
        
        target_path = (self.public_dir / path.lstrip("/")).resolve()
        if not str(target_path).startswith(str(self.public_dir.resolve())) or not target_path.exists():
            # Fallback to index.html for SPA routing
            target_path = self.public_dir / "index.html"

        if target_path.exists() and target_path.is_file():
            import mimetypes
            mime_type, _ = mimetypes.guess_type(str(target_path))
            content = target_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime_type or "application/octet-stream")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not Found")


def run_server(port: int = DEFAULT_PORT, data_dir: Path = DEFAULT_DATA_DIR, public_dir: Path = DEFAULT_PUBLIC_DIR) -> ThreadingHTTPServer:
    TorneHandler.state_manager = TorneReservationState(data_dir)
    TorneHandler.public_dir = public_dir
    server = ThreadingHTTPServer(("127.0.0.1", port), TorneHandler)
    return server


if __name__ == "__main__":
    server = run_server()
    print(f"Starting Torne Reservation server on port {DEFAULT_PORT}...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
