"""外部コマンドへのアダプタ。テストでは差し替える。

runner は (args, timeout) -> (returncode, stdout) の callable。
既定は subprocess。プロセス起動 (scrcpy) は popen で差し替え可能。
"""
from __future__ import annotations

import concurrent.futures
import os
import socket
import subprocess
from typing import Callable, Optional, Sequence

from . import core

Runner = Callable[[Sequence[str], float], "tuple[int, str]"]


def default_runner(args: Sequence[str], timeout: float = 10.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            list(args), capture_output=True, text=True, timeout=timeout
        )
        return proc.returncode, proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


class AdbAdapter:
    def __init__(self, runner: Runner = default_runner):
        self._run = runner

    def connect(self, addr: str) -> bool:
        code, _ = self._run(["adb", "connect", addr], 5)
        return code == 0

    def disconnect(self, addr: str) -> None:
        self._run(["adb", "disconnect", addr], 5)

    def shell_ok(self, addr: str) -> bool:
        code, _ = self._run(["adb", "-s", addr, "shell", "true"], 5)
        return code == 0

    def shell(self, addr: str, *cmd: str, timeout: float = 10.0) -> str:
        _, out = self._run(["adb", "-s", addr, "shell", *cmd], timeout)
        return out

    def devices(self) -> list[tuple[str, str]]:
        _, out = self._run(["adb", "devices"], 5)
        return core.parse_adb_devices(out)

    def discover(self, phone_ip: str, saved_addr: Optional[str],
                 scan_ports: Callable[[str], list[int]]) -> Optional[str]:
        """前回接続先を優先し、ダメならポートスキャンで発見する。"""
        if saved_addr and self.connect(saved_addr) and self.shell_ok(saved_addr):
            return saved_addr
        for port in scan_ports(phone_ip):
            self.connect(f"{phone_ip}:{port}")
        devices = self.devices()
        addr = core.choose_phone_addr(devices, phone_ip)
        for serial in core.offline_serials(devices):
            self.disconnect(serial)
        return addr

    def identity(self, addr: str) -> Optional[str]:
        """端末識別子（ro.serialno）。未ペアリングでは shell が通らず None。"""
        out = self.shell(
            addr, "getprop ro.serialno; getprop ro.boot.serialno", timeout=5)
        return core.parse_identity(out)

    def rediscover(self, phone_ip: str, expected_identity: Optional[str],
                   scan_ports: Callable[[str], list[int]],
                   find_alive: Optional[Callable[[list[str]], list[str]]] = None
                   ) -> Optional[str]:
        """IP が変わったスマホを同一サブネットから探し直す。

        生存ホストだけをポート走査し、adb connect できた候補は
        識別子照合で判定する。未ペアリング端末は shell が通らず
        識別子が取れないため掴まない。一致しない候補は切断する。
        """
        if not expected_identity:
            return None
        hosts = [h for h in core.subnet_hosts(phone_ip) if h != phone_ip]
        alive = (find_alive or ping_alive_hosts)(hosts)
        candidates: list[tuple[str, Optional[str]]] = []
        for host in alive:
            for port in scan_ports(host):
                addr = f"{host}:{port}"
                if not self.connect(addr) or not self.shell_ok(addr):
                    self.disconnect(addr)
                    continue
                candidates.append((addr, self.identity(addr)))
        addr = core.choose_rediscovered(candidates, expected_identity)
        for candidate, _ in candidates:
            if candidate != addr:
                self.disconnect(candidate)
        return addr

    def switch_audio_to_buds(self, addr: str, sleep: Callable[[float], None]) -> bool:
        """メディア出力先を Buds2 Pro へ切り戻す（QS 自動操作）。"""
        self.shell(addr, "cmd", "statusbar", "expand-settings")
        sleep(1)
        self.shell(addr, "uiautomator", "dump", "/sdcard/ui.xml")
        xml = self.shell(addr, "cat", "/sdcard/ui.xml")
        center = core.find_tap_center(xml, "メディア出力先")
        if center is None:
            return False
        self.shell(addr, "input", "-d", "0", "tap", str(center[0]), str(center[1]))
        sleep(2)
        self.shell(addr, "uiautomator", "dump", "/sdcard/ui.xml")
        xml = self.shell(addr, "cat", "/sdcard/ui.xml")
        center = core.find_tap_center(xml, "Buds2 Pro")
        if center is None:
            return False
        self.shell(addr, "input", "-d", "0", "tap", str(center[0]), str(center[1]))
        sleep(2)
        self.shell(addr, "cmd", "statusbar", "collapse")
        return True


def scan_open_ports(phone_ip: str, start: int = 30000, end: int = 61000) -> list[int]:
    """Crostini では mDNS が届かないため、既知 IP を並行スキャンする。"""

    def check(port: int) -> Optional[int]:
        sock = socket.socket()
        sock.settimeout(0.3)
        try:
            return port if sock.connect_ex((phone_ip, port)) == 0 else None
        finally:
            sock.close()

    with concurrent.futures.ThreadPoolExecutor(200) as pool:
        return [p for p in pool.map(check, range(start, end)) if p]


def ping_alive_hosts(hosts: list[str]) -> list[str]:
    """ICMP 応答のあるホストだけに絞る（全ホストのポート走査を避ける）。"""

    def check(host: str) -> Optional[str]:
        try:
            proc = subprocess.run(
                ["ping", "-c", "1", "-W", "1", host],
                capture_output=True, timeout=3)
            return host if proc.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        return [h for h in pool.map(check, hosts) if h]


class ScrcpyAdapter:
    def __init__(self, runner: Runner = default_runner, popen=subprocess.Popen):
        self._run = runner
        self._popen = popen
        self._proc = None

    def list_displays(self, addr: str) -> list[core.Display]:
        _, out = self._run(["scrcpy", "-s", addr, "--list-displays"], 10)
        return core.parse_displays(out)

    def running(self) -> bool:
        if self._proc is not None:
            return self._proc.poll() is None
        code, _ = self._run(["pgrep", "-x", "scrcpy"], 5)
        return code == 0

    def start(self, addr: str, display_id: int, keyboard: str = "uhid") -> None:
        self.stop()
        args = [
            "scrcpy", "-s", addr, f"--display-id={display_id}",
            "--mouse=sdk", f"--keyboard={keyboard}", "--no-audio",
            "--window-title=DeX",
        ]
        if keyboard == "sdk":
            args.append("--prefer-text")
        env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
        self._proc = self._popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env
        )

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
        self._proc = None
        self._run(["pkill", "-x", "scrcpy"], 5)

    def raise_window(self) -> None:
        """窓を前面に出す（最小化されたままにならないように）。

        xdotool が無い環境では何もしない。
        """
        self._run(
            ["xdotool", "search", "--name", "^DeX$", "windowactivate", "--sync"], 5
        )
