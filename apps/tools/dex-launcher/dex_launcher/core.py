"""純粋ロジック。外部コマンド・I/O に依存しない。

デグレ事例（2026-12-26〜27）をここで固定する:
- UltraWide 3840x1080 でも DeX 表示を選べる（解像度で絞らない）
- 一時的に現れる表示の点滅で scrcpy 再起動を繰り返さない
- 窓を閉じた直後の再押下で開き直す
- 二重起動判定と、表示が無い間は待つ
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Optional, Sequence

_DISPLAY_RE = re.compile(r"display-id=(\d+)\s+\((\d+)x(\d+)\)")
_BOUNDS_RE = re.compile(r"bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"")


@dataclass(frozen=True)
class Display:
    display_id: int
    width: int
    height: int


def parse_displays(text: str) -> list[Display]:
    """scrcpy --list-displays の出力から表示一覧を取り出す。"""
    return [
        Display(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        for m in _DISPLAY_RE.finditer(text or "")
    ]


def select_display(displays: Sequence[Display]) -> Optional[Display]:
    """DeX 表示を選ぶ。内蔵画面 (id=0) 以外で最も横幅が大きいもの。

    UltraWide 設定で 3840x1080 / 2560x1080 / 1920x1200 と変わるため
    解像度では絞らない。同幅なら小さい id（安定している方）を選ぶ。
    """
    candidates = [d for d in displays if d.display_id != 0]
    if not candidates:
        return None
    return sorted(candidates, key=lambda d: (-d.width, d.display_id))[0]


@dataclass
class DisplayTracker:
    """表示 id の変化を追い、scrcpy 再起動が必要か判定する。

    scrcpy 稼働中に別の id が一度だけ見えた場合は一時表示の可能性が
    あるため、同じ id が2回連続で見えるまで切り替えない。
    scrcpy が出ていない時は即座に採用する（初回起動を遅らせない）。
    """

    current_id: Optional[int] = None
    _pending_id: Optional[int] = field(default=None, repr=False)

    def observe(self, display: Optional[Display], scrcpy_running: bool) -> Optional[int]:
        """観測結果から、起動すべき display-id を返す。不要なら None。"""
        if display is None:
            # 表示が無い間は待つ。現在の id は保持し、復帰時に比べる。
            self._pending_id = None
            return None
        new_id = display.display_id
        if new_id == self.current_id:
            self._pending_id = None
            return None
        if scrcpy_running and self.current_id is not None and new_id != self._pending_id:
            # 1回目: 一時表示かもしれないので様子見
            self._pending_id = new_id
            return None
        self._pending_id = None
        self.current_id = new_id
        return new_id

    def reset(self) -> None:
        self.current_id = None
        self._pending_id = None


def parse_adb_devices(text: str) -> list[tuple[str, str]]:
    """adb devices 出力を (serial, state) の一覧にする。"""
    result = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] != "List":
            result.append((parts[0], parts[1]))
    return result


def choose_phone_addr(devices: Iterable[tuple[str, str]], phone_ip: str) -> Optional[str]:
    """接続済みデバイスから、対象スマホ IP のものを選ぶ。"""
    prefix = phone_ip + ":"
    for serial, state in devices:
        if state == "device" and serial.startswith(prefix):
            return serial
    return None


def offline_serials(devices: Iterable[tuple[str, str]]) -> list[str]:
    """掃除すべき offline 残骸の一覧。"""
    return [serial for serial, state in devices if state == "offline"]


def audio_needs_switch(dumpsys_audio_text: str) -> bool:
    """メディア出力が XREAL (usb_headset) に取られていたら True。"""
    for line in (dumpsys_audio_text or "").splitlines():
        if "Devices:" in line:
            return "usb_headset" in line
    return False


def find_tap_center(ui_xml: str, text_pattern: str) -> Optional[tuple[int, int]]:
    """uiautomator dump から、text が一致する要素の中心座標を返す。"""
    pattern = re.compile(
        r'text="[^"]*' + re.escape(text_pattern) + r'[^"]*"[^>]*' + _BOUNDS_RE.pattern
    )
    m = pattern.search(ui_xml or "")
    if not m:
        return None
    x1, y1, x2, y2 = (int(m.group(i)) for i in range(1, 5))
    return ((x1 + x2) // 2, (y1 + y2) // 2)


class Phase(Enum):
    WAITING_PHONE = "スマホを探しています…（もう一度押すと終了）"
    REDISCOVERING = "スマホを探し直しています…（もう一度押すと終了）"
    WAITING_DISPLAY = "XREAL接続待ち…（もう一度押すと終了）"
    RUNNING = "done"
    ALREADY_RUNNING = "既に起動しています"
    UNCONFIGURED = "未設定です。dex-launcher setup を実行してください"
    CANCELLED = "終了しました"
    TIMED_OUT = "スマホが見つからないため終了しました"


class Action(Enum):
    WAIT = "wait"                # そのまま待つ
    FINISH = "finish"            # 窓が閉じられた。監視も止めて終了
    REOPEN = "reopen"            # 閉じた直後の再押下。発見からやり直す
    REDISCOVER = "rediscover"    # スマホを見失った。発見からやり直す
    CANCEL = "cancel"            # 待機中の再押下。能動的に終了
    TIMEOUT = "timeout"          # 待機タイムアウト。終了


@dataclass
class LauncherState:
    """ランチャー本体の状態遷移。

    - 窓が一度も出ていない間は、どれだけ待っても終了しない
      （ワイヤレスデバッグ後オン / XREAL 後挿しに対応）
    - 一度出た窓が猶予秒数を超えて不在なら終了する
    - その間に再押下の合図があれば、終了ではなく開き直す
    """

    close_grace_seconds: int = 6
    seen_window: bool = False
    absent_seconds: float = 0.0

    def tick(self, window_running: bool, reopen_requested: bool, elapsed_seconds: float = 1.0) -> Action:
        if window_running:
            self.seen_window = True
            self.absent_seconds = 0
            return Action.WAIT
        if not self.seen_window:
            return Action.WAIT
        self.absent_seconds += elapsed_seconds
        if self.absent_seconds < self.close_grace_seconds:
            return Action.WAIT
        if reopen_requested:
            self.seen_window = False
            self.absent_seconds = 0
            return Action.REOPEN
        return Action.FINISH


def should_start(already_running: bool) -> bool:
    """二重起動判定。既に動いていれば新規起動せず、再押下の合図だけ送る。"""
    return not already_running


def phone_lost(consecutive_failures: int, limit: int = 20) -> bool:
    """adb 接続失敗が続いたらスマホを見失ったとみなす（既定 20回×約3秒）。"""
    return consecutive_failures >= limit


def version_is_newer(candidate: str, current: str) -> bool:
    """ドット区切り数値バージョンの比較。数値でない部分は 0 扱い。"""

    def parse(v: str) -> tuple[int, ...]:
        parts = []
        for chunk in (v or "").strip().lstrip("v").split("."):
            digits = "".join(c for c in chunk if c.isdigit())
            parts.append(int(digits) if digits else 0)
        return tuple(parts)

    a, b = parse(candidate), parse(current)
    length = max(len(a), len(b))
    return a + (0,) * (length - len(a)) > b + (0,) * (length - len(b))


# --- スマホ再発見（LAN IP 変更対応） ---

def parse_identity(text: str) -> Optional[str]:
    """getprop 出力から端末識別子を取り出す。

    空・"unknown" は識別子として使えないため None。
    複数行（ro.serialno と ro.boot.serialno 等）なら最初の有効値。
    """
    for line in (text or "").splitlines():
        value = line.strip()
        if value and value.lower() != "unknown" and not value.lower().startswith("error"):
            return value
    return None


def identity_matches(expected: Optional[str], observed: Optional[str]) -> bool:
    """記録済み識別子と観測値が一致するか。

    どちらか欠けていれば一致とはみなさない（未ペアリング端末は
    shell が通らず識別子が取れないため、ここで弾かれる）。
    """
    if not expected or not observed:
        return False
    return expected.strip() == observed.strip()


def choose_rediscovered(
    candidates: Iterable[tuple[str, Optional[str]]],
    expected_identity: Optional[str],
) -> Optional[str]:
    """走査候補 (addr, 識別子) から、記録済み識別子に一致する addr を選ぶ。"""
    for addr, observed in candidates:
        if identity_matches(expected_identity, observed):
            return addr
    return None


def subnet_hosts(phone_ip: str, prefix: int = 24) -> list[str]:
    """phone_ip と同一サブネットのホスト一覧（ネットワーク/ブロードキャスト除く）。

    家庭内 LAN の /24 を既定とする。不正な IP なら空。
    """
    import ipaddress

    try:
        network = ipaddress.ip_network(f"{phone_ip}/{prefix}", strict=False)
    except ValueError:
        return []
    return [str(host) for host in network.hosts()]


def ip_of_addr(addr: str) -> str:
    """'192.0.2.10:41001' -> '192.0.2.10'"""
    return (addr or "").rsplit(":", 1)[0]


WAITING_PHASES = (Phase.WAITING_PHONE, Phase.REDISCOVERING, Phase.WAITING_DISPLAY)


def is_waiting_phase(phase) -> bool:
    """再押下がキャンセルとして効く待機フェーズか。"""
    return phase in WAITING_PHASES


def wait_timed_out(elapsed_seconds: float, timeout_seconds: float) -> bool:
    """待機タイムアウト判定。timeout が 0 以下なら無効（無期限）。"""
    return timeout_seconds > 0 and elapsed_seconds >= timeout_seconds
