"""オーケストレーション。UI は持たず、状態はコールバックと状態ファイルで出す。

将来 Duet 3 用スーパーアプリの一機能として組み込む時は、
DexLauncher を直接使って on_phase で表示を受け取る。
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import core
from .adapters import AdbAdapter, ScrcpyAdapter, scan_open_ports
from .config import load_config
from .logging_ import EventLogger
from .toast import Toast

STATE_FILE = Path("/tmp/xreal-dex-state")
REOPEN_FILE = Path("/tmp/xreal-dex-reopen")
LOCK_FILE = Path("/tmp/xreal-dex.lock")


@dataclass
class Config:
    # 接続先は個人環境の情報。既定値は持たず、ローカル設定ファイル
    # (~/.config/dex-launcher/config.json) か環境変数で与える。
    phone_ip: Optional[str] = None
    phone_addr: Optional[str] = None
    keyboard: str = "uhid"  # sdk+prefer-text は実機検証後に切り替える
    state_dir: Path = Path.home() / ".config" / "dex-launcher"
    poll_seconds: float = 5.0

    @classmethod
    def from_env(cls) -> "Config":
        saved = load_config()
        return cls(
            phone_ip=os.environ.get("XREAL_PHONE_IP") or saved.get("phone_ip"),
            phone_addr=os.environ.get("XREAL_PHONE_ADDR") or saved.get("phone_addr"),
            keyboard=os.environ.get("DEX_KEYBOARD") or saved.get("keyboard") or cls.keyboard,
        )

    @property
    def configured(self) -> bool:
        return bool(self.phone_ip or self.phone_addr)


class DexLauncher:
    def __init__(
        self,
        config: Optional[Config] = None,
        adb: Optional[AdbAdapter] = None,
        scrcpy: Optional[ScrcpyAdapter] = None,
        on_phase: Optional[Callable[[core.Phase], None]] = None,
        sleep: Callable[[float], None] = time.sleep,
        scan_ports: Callable[[str], list[int]] = scan_open_ports,
        logger: Optional[EventLogger] = None,
        toast: Optional[Toast] = None,
    ):
        self.config = config or Config.from_env()
        self.adb = adb or AdbAdapter()
        self.scrcpy = scrcpy or ScrcpyAdapter()
        self.on_phase = on_phase or self._write_state_file
        self.sleep = sleep
        self.scan_ports = scan_ports
        self.logger = logger or EventLogger()
        self.toast = toast or Toast()
        self._phase: Optional[core.Phase] = None
        self.tracker = core.DisplayTracker()
        self.state = core.LauncherState()

    def _set_phase(self, phase: core.Phase) -> None:
        if phase is not self._phase:
            self._phase = phase
            self.logger.log("phase", phase=phase.name)
            if phase is not core.Phase.RUNNING:
                self.toast.show(phase.value)
            else:
                self.toast.reset()
        self.on_phase(phase)

    @staticmethod
    def _write_state_file(phase: core.Phase) -> None:
        try:
            STATE_FILE.write_text(phase.value + "\n")
        except OSError:
            pass

    def _saved_addr(self) -> Optional[str]:
        path = self.config.state_dir / "phone_addr"
        try:
            return path.read_text().strip() or None
        except OSError:
            return None

    def _save_addr(self, addr: str) -> None:
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        (self.config.state_dir / "phone_addr").write_text(addr + "\n")

    def discover_phone(self) -> str:
        """発見できるまで待ち続ける（ワイヤレスデバッグ後オンに対応）。"""
        if self.config.phone_addr:
            return self.config.phone_addr
        while True:
            self._set_phase(core.Phase.WAITING_PHONE)
            addr = self.adb.discover(
                self.config.phone_ip or "", self._saved_addr(), self.scan_ports
            )
            if addr:
                self.logger.log("phone_discovered", addr=addr)
                self._save_addr(addr)
                return addr
            self.sleep(self.config.poll_seconds)

    def watch(self, addr: str) -> core.Action:
        """表示監視と音声切り戻し。窓が閉じたら FINISH、再押下なら REOPEN、
        スマホを見失ったら REDISCOVER を返す。"""
        failures = 0
        self._set_phase(core.Phase.WAITING_DISPLAY)
        while True:
            if not self.adb.shell_ok(addr):
                failures += 1
                if core.phone_lost(failures):
                    self.logger.log("phone_lost", addr=addr, failures=failures)
                    return core.Action.REDISCOVER
                self.adb.disconnect(addr)
                self.adb.connect(addr)
                self.sleep(3)
                continue
            failures = 0

            displays = self.scrcpy.list_displays(addr)
            display = core.select_display(displays)
            if display is not None and display.display_id != self.tracker.current_id:
                self.logger.log(
                    "display_observed",
                    displays=[f"{d.display_id}:{d.width}x{d.height}" for d in displays],
                    selected=display.display_id,
                )
            start_id = self.tracker.observe(display, self.scrcpy.running())
            if start_id is not None:
                self.logger.log("scrcpy_start", addr=addr, display_id=start_id,
                                keyboard=self.config.keyboard)
                self.scrcpy.start(addr, start_id, self.config.keyboard)
                self.sleep(2)
                self.scrcpy.raise_window()
                self._set_phase(core.Phase.RUNNING)

            audio = self.adb.shell(addr, "dumpsys", "audio")
            if core.audio_needs_switch(audio):
                self.logger.log("audio_switch_to_buds")
                self.adb.switch_audio_to_buds(addr, self.sleep)

            action = self.state.tick(
                self.scrcpy.running(), REOPEN_FILE.exists(), self.config.poll_seconds
            )
            if action in (core.Action.REOPEN, core.Action.FINISH):
                self.logger.log("watch_end", action=action.value)
            if action is core.Action.REOPEN:
                REOPEN_FILE.unlink(missing_ok=True)
                return action
            if action is core.Action.FINISH:
                return action
            self.sleep(self.config.poll_seconds)

    def run(self) -> int:
        """二重起動なら再押下の合図だけ送って戻る。"""
        self.logger.log("start", keyboard=self.config.keyboard)
        if not self.config.configured:
            self.logger.log("unconfigured")
            self._set_phase(core.Phase.UNCONFIGURED)
            return 1
        if LOCK_FILE.exists() and self._lock_alive():
            REOPEN_FILE.touch()
            self._set_phase(core.Phase.ALREADY_RUNNING)
            return 0
        LOCK_FILE.write_text(str(os.getpid()) + "\n")
        try:
            while True:
                addr = self.discover_phone()
                action = self.watch(addr)
                if action is core.Action.FINISH:
                    break
                # REOPEN / REDISCOVER: 発見からやり直す
                self.tracker.reset()
                self.config.phone_addr = None
            self.logger.log("finish")
            return 0
        except Exception as exc:  # ログに残してから再送出
            self.logger.log("error", error=repr(exc))
            raise
        finally:
            self.scrcpy.stop()
            LOCK_FILE.unlink(missing_ok=True)
            self._set_phase(core.Phase.RUNNING)  # 状態表示を閉じる合図 ("done")

    @staticmethod
    def _lock_alive() -> bool:
        try:
            pid = int(LOCK_FILE.read_text().strip())
            os.kill(pid, 0)
            return True
        except (OSError, ValueError):
            return False
