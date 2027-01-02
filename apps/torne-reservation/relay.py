#!/usr/bin/env python3
"""TH80 relay agent for the torne reservation app (standard library only).

The relay is the only component that talks to the PS3. It does not trust the
public layer: requests are HMAC-signed with timestamp + nonce (replay
protection), and a reservation request carries only a program identifier and
a recording mode. Every value written to the PS3 (EventId, ServiceId,
AbsoluteChannel, times, StorageId) is resolved here from the relay's own EPG
snapshot and validated (exists, future, sane length, slot limit, conflicts).

Proven PS3 procedure (2026-12-28 experiments):
- Write the reservation directly (DB row + pvr_reserve_list.reg) while torne
  is not running and the PS3 is at XMB.
- Then launch torne normally and exit it; that is what sets the standby
  timer. Direct-launching torne does not substitute.
- After torne exits, wait 60-90 s before further requests; webMAN timeouts
  are 20 s or more; never hammer requests.
- Recording completion is judged by file existence or by a DB read after a
  torne launch/exit cycle, not by the DB alone.
- Locked recordings are never touched; there is no delete path at all.

A stop flag file makes the relay refuse wake/reservation requests
independently of the public layer (kill switch).
"""

from __future__ import annotations

import ftplib
import hashlib
import hmac
import io
import json
import os
import shlex
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from server import (MAX_BODY_BYTES, MAX_SLOTS, STORAGE_ID_EXTERNAL, AuditLog,
                    RateLimiter, atomic_write_json, convert_arib_gaiji,
                    generate_reservation_binary, normalize_display_titles,
                    now_iso, now_jst, parse_iso, read_json, relay_signature)

APP_DIR = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))
MAX_PROGRAM_SECONDS = 6 * 3600
SERIAL_EPOCH_OFFSET = 946657920  # SerialNumber ~= unix time - this (proven)


class RelayError(Exception):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def wall_clock_epoch(dt: datetime) -> int:
    """Epoch of the JST wall clock treated as UTC (proven reg format)."""
    return int(dt.astimezone(JST).replace(tzinfo=timezone.utc).timestamp())


# --------------------------------------------------------------------------
# PS3 adapter (swappable; MockPS3Adapter is used in tests)
# --------------------------------------------------------------------------

class PS3Adapter:
    """Interface between the relay logic and the real PS3."""

    def is_on(self) -> bool:
        raise NotImplementedError

    def wake(self) -> None:
        raise NotImplementedError

    def fetch_snapshot(self) -> dict[str, Any]:
        """Return {epg, recordings, epg_updated_at} from the PS3."""
        raise NotImplementedError

    def write_reservation(self, program: dict[str, Any], mode: str) -> int:
        """Write DB row + reg file. Returns the SerialNumber used."""
        raise NotImplementedError

    def launch_torne_and_exit(self) -> None:
        """Normal torne launch + exit; this sets the standby timer."""
        raise NotImplementedError

    def timer_is_set(self, serial: int) -> bool:
        raise NotImplementedError

    def shutdown(self) -> None:
        raise NotImplementedError


class MockPS3Adapter(PS3Adapter):
    def __init__(self, snapshot: dict[str, Any] | None = None,
                 timer_success: bool = True) -> None:
        self.calls: list[str] = []
        self.power = False
        self.snapshot = snapshot or {"epg": [], "recordings": [],
                                     "epg_updated_at": now_iso()}
        self.timer_success = timer_success
        self.written: list[dict[str, Any]] = []

    def is_on(self) -> bool:
        return self.power

    def wake(self) -> None:
        self.calls.append("wake")
        self.power = True

    def fetch_snapshot(self) -> dict[str, Any]:
        self.calls.append("fetch_snapshot")
        return self.snapshot

    def write_reservation(self, program: dict[str, Any], mode: str) -> int:
        self.calls.append("write_reservation")
        serial = int(time.time()) - SERIAL_EPOCH_OFFSET
        self.written.append({"program": program, "mode": mode, "serial": serial})
        return serial

    def launch_torne_and_exit(self) -> None:
        self.calls.append("launch_torne_and_exit")

    def timer_is_set(self, serial: int) -> bool:
        self.calls.append("timer_is_set")
        return self.timer_success

    def shutdown(self) -> None:
        self.calls.append("shutdown")
        self.power = False


class RealPS3Adapter(PS3Adapter):
    """Real PS3 access from TH80, direct over the home LAN by default.

    Configuration (environment): PS3_HOST, PS3_FTP_USER, PS3_FTP_PASSWORD,
    PS3_MANAGE_DIR (default /dev_hdd0/game/BCJB95006DATA/USRDIR/Manage),
    PS3_WAKE_COMMAND (JSON array; Bluetooth-spoof wake helper on TH80),
    PS3_TORNE_PAD_SEQUENCE (comma list for /pad.ps3, default circle|hold),
    PS3_TORNE_DWELL_SECONDS (default 120), PS3_EXIT_WAIT_SECONDS (default 90),
    PS3_LAUNCH_VERIFY_SECONDS (default 30).

    Transport: PS3_TRANSPORT=direct (default) talks HTTP/FTP straight to
    PS3_HOST, which needs TH80 on the PS3 LAN. PS3_TRANSPORT=ssh instead runs
    curl on a jump host that can reach the PS3 (PS3_SSH_TARGET, e.g.
    user@host; PS3_SSH_PORT; PS3_SSH_IDENTITY key file; PS3_SSH_CURL curl
    path on the jump host, default "curl"), carrying binaries over the ssh
    stdin/stdout. This is the interim route until TH80 joins the PS3 LAN;
    switching back is just PS3_TRANSPORT=direct.
    """

    def __init__(self, env: dict[str, str] | None = None,
                 work_dir: Path | None = None,
                 runner: Any = None) -> None:
        env = os.environ if env is None else env
        self.host = env.get("PS3_HOST", "")
        self.ftp_user = env.get("PS3_FTP_USER", "")
        self.ftp_password = env.get("PS3_FTP_PASSWORD", "")
        self.manage_dir = env.get(
            "PS3_MANAGE_DIR", "/dev_hdd0/game/BCJB95006DATA/USRDIR/Manage")
        # PS3_WAKE_COMMAND: JSON array, or a plain executable path (the plain
        # form keeps shell/systemd env files free of quoting hazards).
        wake_raw = env.get("PS3_WAKE_COMMAND", "").strip()
        if wake_raw.startswith("["):
            self.wake_command = json.loads(wake_raw)
        elif wake_raw:
            self.wake_command = [wake_raw]
        else:
            self.wake_command = []
        # Pad steps use "+" for webMAN's "|" (e.g. circle+hold) so env files
        # need no quoting; both spellings work.
        self.pad_sequence = [s.strip().replace("+", "|") for s in
                             env.get("PS3_TORNE_PAD_SEQUENCE", "circle+hold").split(",")
                             if s.strip()]
        self.dwell_seconds = float(env.get("PS3_TORNE_DWELL_SECONDS", "120"))
        self.exit_wait_seconds = float(env.get("PS3_EXIT_WAIT_SECONDS", "90"))
        self.launch_verify_seconds = float(
            env.get("PS3_LAUNCH_VERIFY_SECONDS", "30"))
        self.transport = env.get("PS3_TRANSPORT", "direct").strip().lower()
        if self.transport not in ("direct", "ssh"):
            raise ValueError(f"PS3_TRANSPORT が不正です: {self.transport!r}")
        self.ssh_target = env.get("PS3_SSH_TARGET", "")
        self.ssh_port = env.get("PS3_SSH_PORT", "")
        self.ssh_identity = env.get("PS3_SSH_IDENTITY", "")
        self.ssh_curl = env.get("PS3_SSH_CURL", "curl")
        if self.transport == "ssh" and not self.ssh_target:
            raise ValueError("PS3_TRANSPORT=ssh には PS3_SSH_TARGET が必要です")
        self._runner = runner or subprocess.run
        self.work_dir = work_dir or (APP_DIR / "data" / "ps3")
        self.work_dir.mkdir(parents=True, exist_ok=True)

    # -- transport helpers ---------------------------------------------------
    def _ssh_curl(self, curl_args: list[str], timeout: float,
                  input_bytes: bytes | None = None) -> bytes:
        """Run curl on the jump host over ssh; return its stdout bytes."""
        remote = shlex.join([self.ssh_curl, *curl_args])
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
                "-o", "StrictHostKeyChecking=accept-new",
                "-o", "ServerAliveInterval=15"]
        if self.ssh_port:
            argv += ["-p", self.ssh_port]
        if self.ssh_identity:
            argv += ["-i", self.ssh_identity, "-o", "IdentitiesOnly=yes"]
        argv += [self.ssh_target, remote]
        try:
            proc = self._runner(argv, input=input_bytes,
                                capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RelayError(f"中継先へのssh接続に失敗しました: {exc}",
                             status=502) from exc
        if proc.returncode != 0:
            detail = proc.stderr.decode("utf-8", "replace").strip()[-200:]
            raise RelayError(f"中継先のcurlが失敗しました: {detail}",
                             status=502)
        return proc.stdout

    def _ftp_url(self, remote: str) -> str:
        return f"ftp://{self.host}{remote}"

    def _ftp_auth_args(self) -> list[str]:
        # Proven route is anonymous FTP; only send credentials if configured.
        if self.ftp_user:
            return ["--user", f"{self.ftp_user}:{self.ftp_password}"]
        return []

    def _http_get_bytes(self, path: str,
                        timeout: float = 25.0) -> tuple[int, bytes]:
        if self.transport == "ssh":
            out = self._ssh_curl(
                ["-s", "-m", str(int(timeout)), "-w", "\n__HTTP__%{http_code}",
                 f"http://{self.host}{path}"],
                timeout=timeout + 30)
            body, _, code = out.rpartition(b"\n__HTTP__")
            try:
                return int(code), body
            except ValueError as exc:
                raise RelayError("PS3のHTTP応答を解釈できませんでした",
                                 status=502) from exc
        req = urllib.request.Request(f"http://{self.host}{path}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _http_get(self, path: str, timeout: float = 25.0) -> int:
        return self._http_get_bytes(path, timeout=timeout)[0]

    def _ftp(self) -> ftplib.FTP:
        ftp = ftplib.FTP(timeout=30)
        ftp.connect(self.host, 21, timeout=30)
        ftp.login(self.ftp_user, self.ftp_password)
        return ftp

    def _download(self, remote: str) -> bytes:
        if self.transport == "ssh":
            return self._ssh_curl(
                ["-s", "-f", "-m", "120", *self._ftp_auth_args(),
                 self._ftp_url(remote)],
                timeout=180)
        buf = io.BytesIO()
        with self._ftp() as ftp:
            ftp.retrbinary(f"RETR {remote}", buf.write)
        return buf.getvalue()

    def _upload(self, remote: str, data: bytes) -> None:
        if self.transport == "ssh":
            self._ssh_curl(
                ["-s", "-f", "-m", "120", *self._ftp_auth_args(),
                 "-T", "-", self._ftp_url(remote)],
                timeout=180, input_bytes=data)
        else:
            with self._ftp() as ftp:
                ftp.storbinary(f"STOR {remote}", io.BytesIO(data))
        # Verify by re-download hash, as in the proven procedure.
        if hashlib.sha256(self._download(remote)).hexdigest() != \
                hashlib.sha256(data).hexdigest():
            raise RelayError("PS3への書き込み検証に失敗しました", status=502)

    # -- adapter interface -----------------------------------------------------
    def is_on(self) -> bool:
        if not self.host:
            return False
        try:
            return self._http_get("/", timeout=20) == 200
        except Exception:
            return False

    def wake(self) -> None:
        if self.is_on():
            return
        if not self.wake_command:
            raise RelayError("PS3起動手段が未設定です", status=503)
        subprocess.run(self.wake_command, check=True, timeout=120)
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.is_on():
                return
            time.sleep(5)
        raise RelayError("PS3が起動しませんでした（本体の電源ボタンで再起動が必要な場合があります）",
                         status=502)

    def _fetch_db(self) -> Path:
        data = self._download(f"{self.manage_dir}/PvrContent.db")
        path = self.work_dir / "PvrContent.db"
        path.write_bytes(data)
        return path

    def fetch_snapshot(self) -> dict[str, Any]:
        # Real PvrContent.db schema (verified on device 2027-01-02):
        # Content.StartTime is float days since 1899-12-30 (JST wall clock),
        # Duration is seconds; AbsoluteChannel and the channel name live in
        # Service; recordings are RecordedContents joined to Content
        # (State 5 = locked). RecordingState 0 = EPG, 1 = reserved,
        # 2 = recorded.
        db_path = self._fetch_db()
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        epoch = datetime(1899, 12, 30)
        now_days = (now_jst().replace(tzinfo=None) - epoch).total_seconds() / 86400

        def to_iso(days: float) -> str:
            return (epoch + timedelta(days=days)).replace(tzinfo=JST).isoformat()

        def channel_sort(row: Any) -> int:
            # Remote-control order from the Service table (verified on
            # device): RemoteControlId is the remote button (NHK総合=1,
            # Eテレ=2, 日テレ=4, テレ朝=5, TBS=6, テレ東=7, フジ=8, MX=9);
            # sub-channels have RemoteControlId 0 and ChannelNumber one
            # above the main channel (NHK総合2=12, MX2=93), so deriving
            # the button from ChannelNumber keeps them adjacent.
            remote = row["RemoteControlId"] or 0
            number = row["ChannelNumber"] or 0
            button = remote or (number // 10 if number else 99)
            return button * 100 + (number % 100 if number else 99)

        # Optional columns exist in the real DB; tolerate their absence
        # (older snapshots / test schemas) instead of failing the sync.
        content_cols = {r[1] for r in db.execute("PRAGMA table_info(Content)")}
        service_cols = {r[1] for r in db.execute("PRAGMA table_info(Service)")}
        genre_expr = "c.GenreMajor0" if "GenreMajor0" in content_cols else "NULL"
        remote_expr = ("s.RemoteControlId" if "RemoteControlId" in service_cols
                       else "NULL")
        number_expr = ("s.ChannelNumber" if "ChannelNumber" in service_cols
                       else "NULL")
        try:
            epg = []
            for row in db.execute(
                    "SELECT c.ContentId, c.EventId, c.ServiceId, "
                    "s.AbsoluteChannel, s.Name AS ChannelName, c.Name, "
                    f"{genre_expr} AS GenreMajor0, "
                    f"{remote_expr} AS RemoteControlId, "
                    f"{number_expr} AS ChannelNumber, "
                    "c.StartTime, c.Duration FROM Content c "
                    "LEFT JOIN Service s ON s.ServiceId = c.ServiceId "
                    "WHERE c.RecordingState = 0 "
                    "AND c.StartTime + c.Duration / 86400.0 > ? "
                    "ORDER BY c.StartTime",
                    (now_days,)):
                epg.append({
                    "program_id": f"c{row['ContentId']}",
                    "content_id": row["ContentId"],
                    "event_id": row["EventId"], "service_id": row["ServiceId"],
                    "absolute_channel": row["AbsoluteChannel"] or 0,
                    "channel": row["ChannelName"] or "",
                    "channel_sort": channel_sort(row),
                    "genre": row["GenreMajor0"],
                    "title": row["Name"] or "",
                    "start_at": to_iso(row["StartTime"]),
                    "end_at": to_iso(row["StartTime"] + row["Duration"] / 86400),
                })
            recordings = []
            for row in db.execute(
                    "SELECT c.Name, s.Name AS ChannelName, c.StartTime, "
                    f"{genre_expr} AS GenreMajor0, "
                    f"{remote_expr} AS RemoteControlId, "
                    f"{number_expr} AS ChannelNumber, "
                    "r.RecordingOption FROM RecordedContents r "
                    "JOIN Content c ON c.ContentId = r.ContentId "
                    "LEFT JOIN Service s ON s.ServiceId = c.ServiceId "
                    "ORDER BY c.StartTime DESC"):
                recordings.append({
                    "title": row["Name"] or "",
                    "channel": row["ChannelName"] or "",
                    "channel_sort": channel_sort(row),
                    "genre": row["GenreMajor0"],
                    "recorded_at": to_iso(row["StartTime"]),
                    # 3倍 sets bit 0x00010000 on top of the DR option value.
                    "mode": "3倍" if (row["RecordingOption"] or 0) & 0x00010000
                            else "DR",
                })
        finally:
            db.close()
        return {"epg": epg, "recordings": recordings, "epg_updated_at": now_iso()}

    def write_reservation(self, program: dict[str, Any], mode: str) -> int:
        serial = int(time.time()) - SERIAL_EPOCH_OFFSET
        db_path = self._fetch_db()
        db = sqlite3.connect(db_path)
        try:
            cursor = db.execute(
                "UPDATE Content SET RecordingState = 1, SerialNumber = ? "
                "WHERE ContentId = ? AND RecordingState = 0",
                (serial, program["content_id"]))
            if cursor.rowcount != 1:
                raise RelayError("番組の状態が変わっています（予約できません）")
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RelayError("DB整合性チェックに失敗しました", status=502)
            db.commit()
        finally:
            db.close()
        start = parse_iso(program["start_at"])
        end = parse_iso(program["end_at"])
        assert start is not None and end is not None
        reg_path = self.work_dir / "pvr_reserve_list.reg"
        reg = generate_reservation_binary([{
            "serialNumber": serial, "eventId": program["event_id"],
            "serviceId": program["service_id"],
            "absoluteChannel": program["absolute_channel"],
            "storageId": STORAGE_ID_EXTERNAL, "mode": mode,
            "startTime": wall_clock_epoch(start), "endTime": wall_clock_epoch(end),
        }], reg_path)
        self._upload(f"{self.manage_dir}/PvrContent.db", db_path.read_bytes())
        self._upload(f"{self.manage_dir}/pvr_reserve_list.reg", reg)
        return serial

    def launch_torne_and_exit(self) -> None:
        # Normal launch via virtual pad (direct launch does not set the timer).
        # The pad sequence assumes torne is the selected XMB item (cursor
        # returns there after a torne exit); PS3_TORNE_PAD_SEQUENCE adjusts it.
        for step in self.pad_sequence:
            self._http_get(f"/pad.ps3?{step}", timeout=25)
            time.sleep(2)
        # Verify the launch actually left the XMB: the fast screenshot is a
        # full-size bitmap (~1 MB) in XMB and a tiny "Not in XMB" reply once
        # an app is running (proven 2027-01-01). No reply also happens while
        # torne is starting, so only a full-size screenshot is a failure.
        # Whether the timer was set is still judged by rtcalarm afterwards.
        time.sleep(min(self.launch_verify_seconds, self.dwell_seconds))
        try:
            _, shot = self._http_get_bytes(
                "/xmb.ps3$screenshot?show?fast", timeout=25)
        except Exception:
            shot = b""
        if len(shot) >= 10000:
            raise RelayError(
                "トルネが起動したか確認できませんでした（XMBのままです）",
                status=502)
        remaining = self.dwell_seconds - self.launch_verify_seconds
        if remaining > 0:
            time.sleep(remaining)  # EPG refresh + timer registration
        self._http_get("/xmb.ps3$exit", timeout=25)
        time.sleep(self.exit_wait_seconds)  # no requests while torne exits

    def timer_is_set(self, serial: int) -> bool:
        # The standby timer registration is reflected in rtcalarm.dat after a
        # normal torne launch/exit. Presence of a torne entry is the check;
        # the final proof is the standby self-wake recording itself.
        try:
            data = self._download("/dev_hdd0/vsh/rtcalarm.dat")
        except Exception:
            return False
        return b"BCJB95006" in data

    def shutdown(self) -> None:
        try:
            self._http_get("/shutdown.ps3?vsh", timeout=25)
        except Exception:
            pass


# --------------------------------------------------------------------------
# Relay core: validation, serialized processing, idle power-off
# --------------------------------------------------------------------------

class RelayCore:
    def __init__(self, data_dir: Path, adapter: PS3Adapter,
                 idle_off_seconds: float = 600.0,
                 auto_start_worker: bool = True) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.adapter = adapter
        self.idle_off_seconds = idle_off_seconds
        self.auto_start_worker = auto_start_worker
        self.lock = threading.Lock()
        self.audit = AuditLog(data_dir / "relay_audit.log")
        self.snapshot_path = data_dir / "epg_snapshot.json"
        self.jobs_path = data_dir / "relay_jobs.json"
        self.stop_flag_path = data_dir / "RELAY_STOP"
        self._worker_started = False
        self._shutdown = threading.Event()
        self._last_activity = time.monotonic()
        self._woke_ps3 = False
        if not self.snapshot_path.exists():
            atomic_write_json(self.snapshot_path,
                              {"epg": [], "recordings": [], "epg_updated_at": None})
        if not self.jobs_path.exists():
            atomic_write_json(self.jobs_path, [])

    @property
    def stopped(self) -> bool:
        return self.stop_flag_path.exists()

    def jobs(self) -> list[dict[str, Any]]:
        return read_json(self.jobs_path, [])

    def snapshot(self) -> dict[str, Any]:
        return read_json(self.snapshot_path,
                         {"epg": [], "recordings": [], "epg_updated_at": None})

    def refresh_snapshot(self) -> None:
        snapshot = self.adapter.fetch_snapshot()
        if isinstance(snapshot, dict):
            normalize_display_titles(snapshot.get("epg"))
            normalize_display_titles(snapshot.get("recordings"))
        with self.lock:
            atomic_write_json(self.snapshot_path, snapshot)

    def state(self) -> dict[str, Any]:
        snapshot = self.snapshot()
        raw_epg = snapshot.get("epg", [])
        raw_recordings = snapshot.get("recordings", [])
        epg = [dict(p) if isinstance(p, dict) else p
               for p in raw_epg] if isinstance(raw_epg, list) else []
        recordings = [dict(r) if isinstance(r, dict) else r
                      for r in raw_recordings] \
            if isinstance(raw_recordings, list) else []
        normalize_display_titles(epg)
        normalize_display_titles(recordings)
        return {
            "epg": epg,
            "recordings": recordings,
            "epg_updated_at": snapshot.get("epg_updated_at"),
            "ps3_power": "on" if self.adapter.is_on() else "off",
            "reservations": [{
                "request_id": j["request_id"], "status": j["status"],
                "error": j.get("error"),
            } for j in self.jobs()],
        }

    def wake(self, actor: str) -> None:
        if self.stopped:
            raise RelayError("中継は停止中です", status=503)
        self._last_activity = time.monotonic()
        self.audit.write("wake_requested", actor)
        threading.Thread(target=self._wake_and_refresh, daemon=True).start()

    def _wake_and_refresh(self) -> None:
        try:
            if not self.adapter.is_on():
                self.adapter.wake()
                self._woke_ps3 = True
            self.refresh_snapshot()
        except Exception as exc:  # surfaced via state freshness, not faked
            self.audit.write("wake_failed", "relay", {"error": str(exc)})

    def validate(self, program_id: str, mode: str,
                 exclude_request_id: str | None = None) -> dict[str, Any]:
        if mode not in ("3倍", "DR"):
            raise RelayError("録画モードが不正です")
        program = next((p for p in self.snapshot().get("epg", [])
                        if p.get("program_id") == program_id), None)
        if program is None:
            raise RelayError("番組がEPGに実在しません")
        start = parse_iso(program.get("start_at", ""))
        end = parse_iso(program.get("end_at", ""))
        if start is None or end is None or end <= start:
            raise RelayError("番組時刻が不正です")
        if end <= now_jst():
            raise RelayError("終了済みの番組は予約できません")
        if (end - start).total_seconds() > MAX_PROGRAM_SECONDS:
            raise RelayError("番組が長すぎます（6時間以内）")
        active = [j for j in self.jobs()
                  if j["status"] in ("accepted", "arming", "armed")
                  and j["request_id"] != exclude_request_id]
        if len(active) >= MAX_SLOTS:
            raise RelayError("予約上限（50件）に達しています")
        for job in active:
            other_start = parse_iso(job.get("start_at", ""))
            other_end = parse_iso(job.get("end_at", ""))
            if other_start and other_end and start < other_end and other_start < end:
                raise RelayError("同時刻の予約と競合しています", status=409)
        return program

    def accept(self, request_id: str, program_id: str, mode: str,
               actor: str) -> dict[str, Any]:
        if self.stopped:
            raise RelayError("中継は停止中です", status=503)
        with self.lock:
            existing = next((j for j in self.jobs()
                             if j["request_id"] == request_id), None)
            if existing is not None:
                return existing  # idempotent re-dispatch
            program = self.validate(program_id, mode)
            job = {
                "request_id": request_id, "program_id": program_id, "mode": mode,
                "actor": actor, "status": "accepted", "error": None,
                "title": convert_arib_gaiji(program.get("title", "")),
                "start_at": program.get("start_at"), "end_at": program.get("end_at"),
                "created_at": now_iso(),
            }
            jobs = self.jobs()
            jobs.append(job)
            atomic_write_json(self.jobs_path, jobs)
        self._last_activity = time.monotonic()
        self.audit.write("reservation_accepted", actor,
                         {"request_id": request_id, "program_id": program_id,
                          "mode": mode})
        self._ensure_worker()
        return job

    def _set_job(self, request_id: str, status: str,
                 error: str | None = None) -> None:
        with self.lock:
            jobs = self.jobs()
            for job in jobs:
                if job["request_id"] == request_id:
                    job["status"] = status
                    job["error"] = error
            atomic_write_json(self.jobs_path, jobs)

    def _ensure_worker(self) -> None:
        if not self.auto_start_worker or self._worker_started:
            return
        self._worker_started = True
        threading.Thread(target=self._worker_loop, daemon=True).start()

    def stop(self) -> None:
        self._shutdown.set()

    def _worker_loop(self) -> None:
        # Serialized: PS3 operations never overlap.
        while not self._shutdown.is_set():
            pending = [j for j in self.jobs() if j["status"] == "accepted"]
            if pending:
                self.process_one(pending[0])
                continue
            if self._woke_ps3 and self.adapter.is_on() and \
                    time.monotonic() - self._last_activity > self.idle_off_seconds:
                self.audit.write("idle_power_off", "relay")
                self.adapter.shutdown()
                self._woke_ps3 = False
            self._shutdown.wait(1.0)

    def process_one(self, job: dict[str, Any]) -> None:
        request_id = job["request_id"]
        self._set_job(request_id, "arming")
        try:
            program = self.validate(job["program_id"], job["mode"],
                                    exclude_request_id=request_id)
            if not self.adapter.is_on():
                self.adapter.wake()
                self._woke_ps3 = True
            serial = self.adapter.write_reservation(program, job["mode"])
            self.adapter.launch_torne_and_exit()
            if not self.adapter.timer_is_set(serial):
                raise RelayError("タイマーをセットできたか確認できませんでした",
                                 status=502)
            self._set_job(request_id, "armed")
            self.audit.write("timer_armed", job["actor"],
                             {"request_id": request_id, "serial": serial})
            self.refresh_snapshot()
        except Exception as exc:
            message = str(exc) or "中継処理に失敗しました"
            self._set_job(request_id, "failed", message)
            self.audit.write("timer_failed", job["actor"],
                             {"request_id": request_id, "error": message})
        finally:
            self._last_activity = time.monotonic()


# --------------------------------------------------------------------------
# Relay HTTP API (tailnet only; HMAC + timestamp + nonce)
# --------------------------------------------------------------------------

class RelayHandler(BaseHTTPRequestHandler):
    core: RelayCore = None  # type: ignore[assignment]
    secret: str = ""
    rate_limiter = RateLimiter()
    server_version = "torne-relay"
    sys_version = ""
    timeout = 15
    _nonces: dict[str, float] = {}
    _nonce_lock = threading.Lock()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _verified_body(self, method: str, path: str) -> bytes | None:
        length = self.headers.get("Content-Length")
        try:
            size = int(length) if length else 0
        except ValueError:
            return None
        if size < 0 or size > MAX_BODY_BYTES:
            return None
        body = self.rfile.read(size) if size else b""
        timestamp = self.headers.get("X-Relay-Timestamp", "")
        nonce = self.headers.get("X-Relay-Nonce", "")
        signature = self.headers.get("X-Relay-Signature", "")
        if not self.secret or not timestamp.isdigit() or not nonce or not signature:
            return None
        if abs(time.time() - int(timestamp)) > 300:
            return None
        expected = relay_signature(self.secret, timestamp, nonce, method, path, body)
        if not hmac.compare_digest(signature, expected):
            return None
        with self._nonce_lock:
            now = time.time()
            RelayHandler._nonces = {n: t for n, t in RelayHandler._nonces.items()
                                    if now - t < 600}
            if nonce in RelayHandler._nonces:
                return None  # replay
            RelayHandler._nonces[nonce] = now
        return body

    def _handle(self, method: str) -> None:
        path = urlparse(self.path).path
        if path == "/healthz":
            self._send_json({"status": "ok"})
            return
        if not self.rate_limiter.allow(f"relay:{self.client_address[0]}", 240):
            self._send_json({"error": "リクエストが多すぎます"}, status=429)
            return
        body = self._verified_body(method, path)
        if body is None:
            self.core.audit.write("relay_auth_failure", "relay",
                                  {"ip": self.client_address[0], "path": path})
            self._send_json({"error": "認証に失敗しました"}, status=401)
            return
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError
        except Exception:
            self._send_json({"error": "JSONが不正です"}, status=400)
            return
        try:
            if method == "GET" and path == "/relay/state":
                self._send_json(self.core.state())
            elif method == "POST" and path == "/relay/wake":
                self.core.wake(str(payload.get("actor", "unknown"))[:100])
                self._send_json({"status": "wake_requested"}, status=202)
            elif method == "POST" and path == "/relay/reservations":
                request_id = payload.get("request_id")
                program_id = payload.get("program_id")
                mode = payload.get("mode")
                if not all(isinstance(v, str) and v for v in
                           (request_id, program_id, mode)):
                    raise RelayError("予約の指定が不正です", status=400)
                job = self.core.accept(request_id, program_id, mode,
                                       str(payload.get("actor", "unknown"))[:100])
                self._send_json({"status": job["status"],
                                 "request_id": job["request_id"]}, status=202)
            else:
                self._send_json({"error": "Not Found"}, status=404)
        except RelayError as exc:
            self._send_json({"error": str(exc)}, status=exc.status)

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")


def run_relay(data_dir: Path | None = None, adapter: PS3Adapter | None = None,
              env: dict[str, str] | None = None) -> ThreadingHTTPServer:
    env = os.environ if env is None else env
    data_dir = data_dir or Path(env.get("RELAY_DATA_DIR", str(APP_DIR / "data" / "relay")))
    RelayHandler.core = RelayCore(data_dir, adapter or RealPS3Adapter(env))
    RelayHandler.secret = env.get("RELAY_SHARED_SECRET", "")
    RelayHandler.rate_limiter = RateLimiter()
    host = env.get("RELAY_BIND_HOST", "127.0.0.1")  # tailnet address in production
    port = int(env.get("RELAY_PORT", "8319"))
    server = ThreadingHTTPServer((host, port), RelayHandler)
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    _server = run_relay()
    print(f"torne relay on {_server.server_address}", flush=True)
    try:
        _server.serve_forever()
    except KeyboardInterrupt:
        pass
