"""待機状態の最小限トースト表示。

Crostini では notify-send (libnotify) があれば ChromeOS の通知として
小さく出る。無い環境では何もしない。大きな窓は作らない。
同じ文言の連打は抑制する（状態遷移のたびに1回だけ）。
"""
from __future__ import annotations

import shutil
import subprocess
from typing import Callable, Optional, Sequence

Runner = Callable[[Sequence[str]], None]


def _default_runner(args: Sequence[str]) -> None:
    try:
        subprocess.run(list(args), capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


class Toast:
    def __init__(self, runner: Optional[Runner] = None,
                 which: Callable[[str], Optional[str]] = shutil.which):
        self._run = runner or _default_runner
        self._available = which("notify-send") is not None
        self._last: Optional[str] = None

    @property
    def available(self) -> bool:
        return self._available

    def show(self, message: str) -> bool:
        """表示したら True。使えない環境・同じ文言の繰り返しは False。"""
        if not self._available or not message or message == self._last:
            return False
        self._last = message
        self._run(["notify-send", "-a", "DeX (XREAL)", "-t", "4000",
                   "DeX (XREAL)", message])
        return True

    def reset(self) -> None:
        self._last = None
