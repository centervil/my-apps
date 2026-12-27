"""CLI: dex-launcher [run|version|update|trace]"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import __version__
from .app import DexLauncher
from .logging_ import EventLogger
from .trace import write_trace


def _maybe_auto_update() -> None:
    """起動時に新しい版があれば取得して再実行する。失敗しても起動を止めない。

    DEX_LAUNCHER_NO_AUTO_UPDATE=1 で無効化。更新スクリプトは
    配置先 (DEX_LAUNCHER_HOME) の bin/dex-launcher-update。
    """
    if os.environ.get("DEX_LAUNCHER_NO_AUTO_UPDATE"):
        return
    home = Path(os.environ.get(
        "DEX_LAUNCHER_HOME", Path.home() / ".local" / "share" / "dex-launcher"))
    updater = home / "bin" / "dex-launcher-update"
    if not updater.exists():
        return
    try:
        result = subprocess.run(
            [str(updater), "--check-and-apply"], timeout=60,
            capture_output=True, text=True,
        )
        EventLogger().log("update_check", returncode=result.returncode)
    except (OSError, subprocess.TimeoutExpired):
        return
    if result.returncode == 10:  # 更新が適用された
        os.environ["DEX_LAUNCHER_NO_AUTO_UPDATE"] = "1"
        current = home / "bin" / "dex-launcher"
        if current.exists():
            os.execv(str(current), [str(current), *sys.argv[1:]])


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command = args[0] if args else "run"
    if command == "version":
        print(__version__)
        return 0
    if command == "update":
        home = Path(os.environ.get(
            "DEX_LAUNCHER_HOME", Path.home() / ".local" / "share" / "dex-launcher"))
        updater = home / "bin" / "dex-launcher-update"
        if not updater.exists():
            print("更新スクリプトが配置されていません", file=sys.stderr)
            return 1
        return subprocess.run([str(updater), *args[1:]]).returncode
    if command == "trace":
        addr = os.environ.get("XREAL_PHONE_ADDR") or None
        path = write_trace(phone_addr=addr)
        print(path)
        return 0
    if command == "run":
        _maybe_auto_update()
        return DexLauncher().run()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
