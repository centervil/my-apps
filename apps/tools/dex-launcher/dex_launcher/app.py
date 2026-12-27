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
from .adapters import AdbAdapter, ScrcpyAdapter, ping_alive_hosts, scan_open_ports
from .config import config_path, load_config, save_config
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
    # 端末識別子（ro.serialno）。IP 変更時の再発見で照合する。
    # ローカル設定ファイルにだけ保存し、リポジトリには入れない。
    phone_identity: Optional[str] = None
    config_file: Optional[Path] = None
    keyboard: str = "uhid"  # sdk+prefer-text は実機検証後に切り替える
    state_dir: Path = Path.home() / ".config" / "dex-launcher"
    poll_seconds: float = 5.0
    # 待機（スマホ待ち・表示待ち）の上限。既定10分。0以下で無効。
    wait_timeout_seconds: float = 600.0

    @classmethod
    def from_env(cls) -> "Config":
        saved = load_config()
        return cls(
            phone_ip=os.environ.get("XREAL_PHONE_IP") or saved.get("phone_ip"),
            phone_addr=os.environ.get("XREAL_PHONE_ADDR") or saved.get("phone_addr"),
            phone_identity=saved.get("phone_identity"),
            config_file=config_path(),
            keyboard=os.environ.get("DEX_KEYBOARD") or saved.get("keyboard") or cls.keyboard,
            wait_timeout_seconds=_timeout_from_env_or(saved),
        )

    @property
    def configured(self) -> bool:
        return bool(self.phone_ip or self.phone_addr)


def _timeout_from_env_or(saved: dict) -> float:
    raw = os.environ.get("DEX_WAIT_TIMEOUT_SECONDS")
    if raw is None:
        raw = saved.get("wait_timeout_seconds")
    try:
        return float(raw) if raw is not None else 600.0
    except (TypeError, ValueError):
        return 600.0


class DexLauncher:
    def __init__(
        self,
        config: Optional[Config] = None,
        adb: Optional[AdbAdapter] = None,
        scrcpy: Optional[ScrcpyAdapter] = None,
        on_phase: Optional[Callable[[core.Phase], None]] = None,
        sleep: Callable[[float], None] = time.sleep,
        scan_ports: Callable[[str], list[int]] = scan_open_ports,
        find_alive: Callable[[list[str]], list[str]] = ping_alive_hosts,
        logger: Optional[EventLogger] = None,
        toast: Optional[Toast] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config or Config.from_env()
        self.adb = adb or AdbAdapter()
        self.scrcpy = scrcpy or ScrcpyAdapter()
        self.on_phase = on_phase or self._write_state_file
        self.sleep = sleep
        self.scan_ports = scan_ports
        self.find_alive = find_alive
        self.logger = logger or EventLogger()
        self.toast = toast or Toast()
        self._phase: Optional[core.Phase] = None
        self.tracker = core.DisplayTracker()
        self.state = core.LauncherState()
        self.clock = clock
        self._wait_started: Optional[float] = None

    def _set_phase(self, phase: core.Phase) -> None:
        if phase is not self._phase:
            self._phase = phase
            self.logger.log("phase", phase=phase.name)
            if phase is not core.Phase.RUNNING:
                self.toast.show(phase.value)
            else:
                self.toast.reset()
        self.on_phase(phase)

    def _check_wait_end(self) -> Optional[core.Action]:
        """待機中の終了判定。再押下=キャンセル、期限超過=タイムアウト。

        窓表示中は呼ばない（再押下は従来通り、閉じた後の開き直し用に残す）。
        """
        if REOPEN_FILE.exists():
            REOPEN_FILE.unlink(missing_ok=True)
            self.logger.log("cancel", phase=self._phase.name if self._phase else None)
            self._set_phase(core.Phase.CANCELLED)
            return core.Action.CANCEL
        if self._wait_started is None:
            self._wait_started = self.clock()
        elapsed = self.clock() - self._wait_started
        if core.wait_timed_out(elapsed, self.config.wait_timeout_seconds):
            self.logger.log("timeout", elapsed_seconds=round(elapsed, 1),
                            timeout_seconds=self.config.wait_timeout_seconds)
            self._set_phase(core.Phase.TIMED_OUT)
            return core.Action.TIMEOUT
        return None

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

    # サブネット走査は重いので、失敗が続く間は間引く（初回 + 12回ごと）
    REDISCOVER_EVERY = 12

    def _update_config_file(self, **updates) -> None:
        path = self.config.config_file or (self.config.state_dir / "config.json")
        data = load_config(path)
        data.update(updates)
        save_config(data, path)

    def _verify_identity(self, addr: str) -> bool:
        """接続先が記録済みスマホか照合する。未記録なら記録して True。

        識別子が取れない（未ペアリング等）・不一致なら False。
        識別子の値自体はログに書かない。
        """
        observed = self.adb.identity(addr)
        if not self.config.phone_identity:
            if observed:
                self.config.phone_identity = observed
                self._update_config_file(phone_identity=observed)
                self.logger.log("identity_recorded")
            return True
        return core.identity_matches(self.config.phone_identity, observed)

    def discover_phone(self) -> Optional[str]:
        """発見できるまで待ち続ける（ワイヤレスデバッグ後オンに対応）。

        設定 IP で繋がらなければ、識別子が記録済みの場合に限り
        同一サブネットを走査して IP 変更先を探し直し、設定を更新する。
        """
        if self.config.phone_addr and self._verify_identity(self.config.phone_addr):
            return self.config.phone_addr
        attempts = 0
        while True:
            attempts += 1
            self._set_phase(core.Phase.WAITING_PHONE)
            if self._check_wait_end() is not None:
                return None
            addr = self.adb.discover(
                self.config.phone_ip or "", self._saved_addr(), self.scan_ports
            )
            if addr and self._verify_identity(addr):
                self.logger.log("phone_discovered", addr=addr)
                self._save_addr(addr)
                return addr
            if addr:
                # 設定 IP が別端末に割り当てられている等。掴まない
                self.logger.log("identity_mismatch", addr=addr)
                self.adb.disconnect(addr)
            if (self.config.phone_ip and self.config.phone_identity
                    and (attempts == 1 or attempts % self.REDISCOVER_EVERY == 0)):
                self._set_phase(core.Phase.REDISCOVERING)
                self.logger.log("rediscover_start")
                addr = self.adb.rediscover(
                    self.config.phone_ip, self.config.phone_identity,
                    self.scan_ports, self.find_alive)
                if addr:
                    new_ip = core.ip_of_addr(addr)
                    self.logger.log("rediscovered", addr=addr)
                    self.config.phone_ip = new_ip
                    self._update_config_file(phone_ip=new_ip, phone_addr=addr)
                    self._save_addr(addr)
                    return addr
                self.logger.log("rediscover_not_found")
            self.sleep(self.config.poll_seconds)

    def watch(self, addr: str) -> core.Action:
        """表示監視と音声切り戻し。窓が閉じたら FINISH、再押下なら REOPEN、
        スマホを見失ったら REDISCOVER を返す。"""
        failures = 0
        self._set_phase(core.Phase.WAITING_DISPLAY)
        while True:
            if not self.scrcpy.running() and not self.state.seen_window:
                end = self._check_wait_end()
                if end is not None:
                    return end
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
                self._wait_started = None  # 窓が出たら待機期限をリセット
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
        REOPEN_FILE.unlink(missing_ok=True)  # 前回の残りをキャンセルと誤認しない
        try:
            while True:
                addr = self.discover_phone()
                if addr is None:  # キャンセル / タイムアウト
                    break
                action = self.watch(addr)
                if action in (core.Action.FINISH, core.Action.CANCEL,
                              core.Action.TIMEOUT):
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
