"""待機状態の最小限トースト表示。

notify-send (libnotify) が使える環境では ChromeOS / デスクトップの
通知として小さく出す。ただし Duet 3 の Crostini には
org.freedesktop.Notifications サービスが無く、notify-send があっても
通知が出ない。その場合は tkinter の小窓（画面下部、暗い背景、白文字、
枠なし、最前面）で数秒表示して自動で閉じる。状態が変わったら
文言を更新する。同じ文言の連打は抑制する。

日本語フォントは fonts-ipafont-gothic 前提（無ければ既定フォント）。
"""
from __future__ import annotations

import queue
import shutil
import subprocess
import threading
from typing import Callable, Optional, Protocol, Sequence

Runner = Callable[[Sequence[str]], bool]


def _default_runner(args: Sequence[str]) -> bool:
    try:
        result = subprocess.run(list(args), capture_output=True, timeout=5)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def choose_backend(notify_available: bool, tk_available: bool) -> str:
    """表示手段の選択。notify が使えれば notify、駄目なら小窓、それも無ければ無し。"""
    if notify_available:
        return "notify"
    if tk_available:
        return "window"
    return "none"


def _tk_available() -> bool:
    try:
        import tkinter  # noqa: F401
    except Exception:
        return False
    return True


class ToastWindow(Protocol):
    def show(self, message: str) -> bool: ...
    def close(self) -> None: ...


class TkToastWindow:
    """tkinter 小窓トースト。専用スレッドで mainloop を回し、
    show() で文言を更新、一定時間で自動で閉じる。"""

    def __init__(self, duration_ms: int = 4000):
        self._duration_ms = duration_ms
        self._queue: "queue.Queue[Optional[str]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._failed = False

    def show(self, message: str) -> bool:
        if self._failed:
            return False
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        self._queue.put(message)
        return True

    def close(self) -> None:
        self._queue.put(None)

    def _run(self) -> None:
        try:
            import tkinter as tk
        except Exception:
            self._failed = True
            return
        try:
            root = tk.Tk()
        except Exception:
            self._failed = True
            return
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        label = tk.Label(
            root, text="", bg="#222222", fg="#ffffff",
            font=("IPAGothic", 11), padx=14, pady=7,
        )
        label.pack()
        close_job: list = [None]

        def place() -> None:
            root.update_idletasks()
            width = root.winfo_reqwidth()
            height = root.winfo_reqheight()
            x = (root.winfo_screenwidth() - width) // 2
            y = root.winfo_screenheight() - height - 48
            root.geometry(f"+{x}+{y}")

        def poll() -> None:
            try:
                while True:
                    message = self._queue.get_nowait()
                    if message is None:
                        root.destroy()
                        return
                    label.config(text=message)
                    root.deiconify()
                    root.lift()
                    place()
                    if close_job[0] is not None:
                        root.after_cancel(close_job[0])
                    close_job[0] = root.after(
                        self._duration_ms, root.withdraw)
            except queue.Empty:
                pass
            root.after(100, poll)

        root.withdraw()
        root.after(0, poll)
        root.mainloop()


class Toast:
    def __init__(self, runner: Optional[Runner] = None,
                 which: Callable[[str], Optional[str]] = shutil.which,
                 window_factory: Optional[Callable[[], ToastWindow]] = None,
                 tk_available: Optional[bool] = None):
        self._run = runner or _default_runner
        self._notify_available = which("notify-send") is not None
        self._window_factory = window_factory or TkToastWindow
        self._tk_available = _tk_available() if tk_available is None else tk_available
        self._window: Optional[ToastWindow] = None
        self._last: Optional[str] = None
        self.backend = choose_backend(self._notify_available,
                                      self._tk_available)

    @property
    def available(self) -> bool:
        return self.backend != "none"

    def _show_window(self, message: str) -> bool:
        if self._window is None:
            self._window = self._window_factory()
        return self._window.show(message)

    def show(self, message: str) -> bool:
        """表示したら True。使えない環境・同じ文言の繰り返しは False。"""
        if not message or message == self._last or self.backend == "none":
            return False
        if self.backend == "notify":
            ok = self._run(["notify-send", "-a", "DeX (XREAL)", "-t", "4000",
                            "DeX (XREAL)", message])
            if not ok:
                # 通知サービスが無い等。以後は小窓に切り替える
                self.backend = choose_backend(False, self._tk_available)
                if self.backend != "window":
                    return False
                ok = self._show_window(message)
        else:
            ok = self._show_window(message)
        if ok:
            self._last = message
        return ok

    def reset(self) -> None:
        self._last = None
        if self._window is not None:
            self._window.close()
            self._window = None
