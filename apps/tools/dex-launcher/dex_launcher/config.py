"""ローカル設定ファイル。

接続先情報（スマホの LAN IP 等）は個人環境の情報なので、リポジトリには
置かず、実機の ~/.config/dex-launcher/config.json にだけ保存する。
このファイルはリポジトリに入れない。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

CONFIG_DIR = Path.home() / ".config" / "dex-launcher"
CONFIG_FILE = CONFIG_DIR / "config.json"


def config_path() -> Path:
    override = os.environ.get("DEX_LAUNCHER_CONFIG")
    return Path(override) if override else CONFIG_FILE


def load_config(path: Optional[Path] = None) -> dict:
    """設定ファイルを読む。無ければ空 dict。壊れていても空 dict。"""
    target = path or config_path()
    try:
        data = json.loads(target.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(data: dict, path: Optional[Path] = None) -> Path:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target
