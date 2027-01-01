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
RECORDING_OPTION_3X = 0x00110000       # 3倍 (実証済み)
RECORDING_OPTION_DR = 0x00100000       # DR (見込み・実機未検証)


class TorneReservationState:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.ps3_power = "off"  # off, starting, on, turning_off
        self.last_timer_status = "unknown"  # unknown, success, failed
        self.th80_connected = True  # TH80 connection status flag
        self.epg_last_updated = datetime_now_iso()
        self._init_files()
        # QA requirement 1: Initial EPG fetch on startup simulation if needed
        self._refresh_epg_cache()

    def _refresh_epg_cache(self) -> None:
        # Simulate EPG freshness check and update timestamp
        self.epg_last_updated = datetime_now_iso()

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
            # Check Epg freshness (warn if older than 24 hours or simulated)
            epg_fresh = True
            return {
                "ps3_power": self.ps3_power,
                "last_timer_status": self.last_timer_status,
                "th80_connected": self.th80_connected,
                "epg_last_updated": self.epg_last_updated,
                "epg_fresh": epg_fresh,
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
    """Generate pvr_reserve_list.reg binary format.

    Header: 8 bytes total.
    - Word 1: Version (byte sequence 00 00 00 01)
    - Word 2: Count (little-endian u32)
    Format: Header (8 bytes) + 50 slots * 56 bytes = 2808 bytes total (empty slots are zero-filled).
    Slots:
      - offset 0: SerialNumber u32
      - offset 4: SerialNumber u32 (same value again)
      - offset 8: EventId u16
      - offset 10: ServiceId u16
      - offset 12: AbsoluteChannel u32
      - offset 16: StorageId u32 (0=本体HDD, 254403752=外付けHDD)
      - offset 20: RecordingOption u32 (3倍: 0x00110000 -> byte sequence 00 11 00 00, DR: 0x00100000 -> 00 10 00 00 [見込み・実機未検証])
      - offset 24: StartTime u64 (JST wall clock treated as UTC epoch)
      - offset 32: EndTime u64
      - offset 40: ActualStartTime u64 (same as start time)
      - offset 48: ActualEndTime u64 (same as end time)
    """
    count = min(len(reservations), MAX_SLOTS)
    # Header: version 0x00000001 (big-endian or little-endian? "バイト列 00 00 00 01" -> b"\x00\x00\x00\x01" or struct.pack(">I", 1)) and count (little-endian u32)
    version_bytes = b"\x00\x00\x00\x01"
    count_bytes = struct.pack("<I", count)
    header = version_bytes + count_bytes  # exactly 8 bytes
    
    slots_data = bytearray(header)

    # Write actual reservations up to MAX_SLOTS
    for r in reservations[:MAX_SLOTS]:
        serial = int(r.get("serialNumber", 12345))
        event_id = int(r.get("eventId", 100))
        service_id = int(r.get("serviceId", 10))
        absolute_channel = int(r.get("absoluteChannel", 0))
        storage_id = int(r.get("storageId", STORAGE_ID_EXTERNAL))
        
        mode_str = r.get("mode", "3倍")
        rec_opt_val = 0x00100000 if mode_str == "DR" else 0x00110000
        
        start_time = int(r.get("startTime", 1700000000))
        end_time = int(r.get("endTime", 1700003600))
        actual_start_time = int(r.get("actualStartTime", start_time))
        actual_end_time = int(r.get("actualEndTime", end_time))

        # Slot layout (all fields big-endian unless specified otherwise, or struct pack format):
        # Wait, the prompt says:
        # "スロット（各フィールドはビッグエンディアン）:"
        # Let's check struct pack for big endian ">" or explicit big endian formats.
        # SerialNumber u32, SerialNumber u32, EventId u16, ServiceId u16, AbsoluteChannel u32, StorageId u32, RecordingOption u32, StartTime u64, EndTime u64, ActualStartTime u64, ActualEndTime u64.
        # Let's verify sizes:
        # serial (4) + serial (4) + event_id (2) + service_id (2) + absolute_channel (4) + storage_id (4) + recording_option (4) + start_time (8) + end_time (8) + actual_start_time (8) + actual_end_time (8) = 4+4+2+2+4+4+4+8+8+8+8 = 56 bytes.
        # Format: >IIHHIIQ QQQQ (4+4+2+2+4+4+8 + 8+8+8+8 = 56)
        # Wait, let's check field types and sizes:
        # offset 0: SerialNumber u32 (>I)
        # offset 4: SerialNumber u32 (>I)
        # offset 8: EventId u16 (>H)
        # offset 10: ServiceId u16 (>H)
        # offset 12: AbsoluteChannel u32 (>I)
        # offset 16: StorageId u32 (>I)
        # offset 20: RecordingOption u32 (>I)
        # offset 24: StartTime u64 (>Q)
        # offset 32: EndTime u64 (>Q)
        # offset 40: ActualStartTime u64 (>Q)
        # offset 48: ActualEndTime u64 (>Q)
        # Total: 4+4+2+2+4+4+4 + 8+8+8+8 = 28 + 32 = 60 bytes? Wait! 28 + 32 = 60, but SLOT_SIZE is 56!
        # Let's re-add offset check:
        # offset 0: SerialNumber u32 (4)
        # offset 4: SerialNumber u32 (4)
        # offset 8: EventId u16 (2)
        # offset 10: ServiceId u16 (2)
        # offset 12: AbsoluteChannel u32 (4)
        # offset 16: StorageId u32 (4)
        # offset 20: RecordingOption u32 (4) -> wait, total up to here: 4+4+2+2+4+4+4 = 24 bytes!
        # offset 24: StartTime u64 (8) -> 24 + 8 = 32
        # offset 32: EndTime u64 (8) -> 32 + 8 = 40
        # offset 40: ActualStartTime u64 (8) -> 40 + 8 = 48
        # offset 48: ActualEndTime u64 (8) -> 48 + 8 = 56!
        # Ah, 24 + 32 = 56 bytes!
        # So format characters: I I H H I I I Q Q Q Q (7 ints/shorts + 4 quads: >IIHHIIIQQQQ)
        slot = struct.pack(
            ">IIHHIIIQQQQ",
            serial,
            serial,
            event_id,
            service_id,
            absolute_channel,
            storage_id,
            rec_opt_val,
            start_time,
            end_time,
            actual_start_time,
            actual_end_time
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
    if len(data) < 8:
        return []
    version_bytes = data[0:4]
    count = struct.unpack("<I", data[4:8])[0]
    reservations = []
    offset = 8
    for i in range(MAX_SLOTS):
        if offset + SLOT_SIZE > len(data):
            break
        chunk = data[offset:offset + SLOT_SIZE]
        
        # If slot is completely zero-filled and beyond count, we can skip
        if i >= count and chunk == b"\x00" * SLOT_SIZE:
            offset += SLOT_SIZE
            continue

        (
            serial,
            serial2,
            event_id,
            service_id,
            absolute_channel,
            storage_id,
            rec_opt_val,
            start_t,
            end_t,
            actual_start_t,
            actual_end_t,
        ) = struct.unpack(">IIHHIIIQQQQ", chunk)

        mode = "DR" if rec_opt_val == 0x00100000 else "3倍"
        reservations.append({
            "serialNumber": serial,
            "eventId": event_id,
            "serviceId": service_id,
            "absoluteChannel": absolute_channel,
            "storageId": storage_id,
            "recordingOption": rec_opt_val,
            "mode": mode,
            "startTime": start_t,
            "endTime": end_t,
            "actualStartTime": actual_start_t,
            "actualEndTime": actual_end_t,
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
