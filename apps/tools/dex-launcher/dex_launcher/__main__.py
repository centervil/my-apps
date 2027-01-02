"""CLI: dex-launcher [run|setup|version|update|trace|serve]"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import __version__
from .adapters import AdbAdapter, scan_open_ports
from .app import DexLauncher
from .config import load_config, save_config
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



def _setup() -> int:
    """初回セットアップ。接続先をローカル設定ファイルに保存する。

    設定ファイル (~/.config/dex-launcher/config.json) は個人環境の情報
    なのでリポジトリには入れない。
    """
    saved = load_config()
    print("スマホのワイヤレスデバッグをオンにしてください。")
    print("スマホの設定 > 開発者向けオプション > ワイヤレスデバッグ で")
    print("IP アドレスとポートが確認できます。")
    current = saved.get("phone_ip", "")
    prompt = f"スマホの IP アドレス [{current}]: " if current else "スマホの IP アドレス: "
    phone_ip = input(prompt).strip() or current
    if not phone_ip:
        print("IP アドレスが未入力のため中止しました", file=sys.stderr)
        return 1
    saved["phone_ip"] = phone_ip
    pair = input("adb ペアリングを行いますか? [y/N]: ").strip().lower()
    if pair == "y":
        print("スマホの「ペア設定コードによるデバイスのペア設定」を開いてください。")
        pair_addr = input("ペアリング用 IP:ポート: ").strip()
        code = input("ペアリングコード (6桁): ").strip()
        if pair_addr and code:
            result = subprocess.run(
                ["adb", "pair", pair_addr, code], capture_output=True, text=True)
            print(result.stdout.strip() or result.stderr.strip())
            if result.returncode != 0:
                print("ペアリングに失敗しました。設定は保存します。", file=sys.stderr)
    # IP が変わっても探し直せるよう、端末識別子を記録する
    # （ローカル設定ファイルにだけ保存。リポジトリには入れない）
    print("スマホへ接続して識別子を記録します…")
    adb = AdbAdapter()
    addr = adb.discover(phone_ip, saved.get("phone_addr"), scan_open_ports)
    identity = adb.identity(addr) if addr else None
    if addr and identity:
        saved["phone_addr"] = addr
        saved["phone_identity"] = identity
        print("識別子を記録しました。以後 IP が変わっても探し直せます。")
    else:
        print("接続できなかったため識別子は未記録です。"
              "次回接続成功時に自動で記録します。", file=sys.stderr)
    path = save_config(saved)
    print(f"保存しました: {path}")
    print("以後は dex-launcher run（ランチャーのアイコン）で起動できます。")
    return 0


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
    if command == "setup":
        return _setup()
    if command == "serve":
        from .agent import serve
        return serve()
    if command == "run":
        _maybe_auto_update()
        return DexLauncher().run()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
