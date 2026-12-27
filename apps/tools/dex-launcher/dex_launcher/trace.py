"""トレース取得とフィクスチャ再生。

`dex-launcher trace` は不具合時にそのまま渡せる1ファイルを生成する:
直近ログ + 環境情報 + 表示一覧・窓一覧の生出力。

生出力はセクション形式（=== name ===）で記録し、テストでは
parse_sections で読み戻して core のパーサに再生できる。
実機で取ったトレースを tests/fixtures/ に置けば回帰テストになる。
"""
from __future__ import annotations

import platform
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import __version__
from .adapters import Runner, default_runner
from .logging_ import EventLogger

SECTION_PREFIX = "=== "
SECTION_SUFFIX = " ==="


def format_sections(sections: Sequence[tuple[str, str]]) -> str:
    out = []
    for name, body in sections:
        out.append(f"{SECTION_PREFIX}{name}{SECTION_SUFFIX}")
        out.append(body.rstrip("\n"))
        out.append("")
    return "\n".join(out)


def parse_sections(text: str) -> dict[str, str]:
    """format_sections の逆変換。フィクスチャ再生用。"""
    sections: dict[str, str] = {}
    current: Optional[str] = None
    buf: list[str] = []
    for line in (text or "").splitlines():
        if line.startswith(SECTION_PREFIX) and line.endswith(SECTION_SUFFIX):
            if current is not None:
                sections[current] = "\n".join(buf).strip("\n")
            current = line[len(SECTION_PREFIX):-len(SECTION_SUFFIX)]
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip("\n")
    return sections


def collect_trace(logger: Optional[EventLogger] = None,
                  runner: Runner = default_runner,
                  phone_addr: Optional[str] = None,
                  clock: Callable[[], float] = time.time) -> str:
    """環境情報と生出力を集めてトレース文字列にする。

    取得できない項目は空欄にし、全体は失敗させない。
    """
    logger = logger or EventLogger()

    def run(args: Sequence[str], timeout: float = 10.0) -> str:
        _, out = runner(args, timeout)
        return out.strip()

    sections: list[tuple[str, str]] = [
        ("meta", "\n".join([
            f"dex-launcher: {__version__}",
            f"generated_at: {int(clock())}",
            f"platform: {platform.platform()}",
            f"python: {platform.python_version()}",
        ])),
        ("scrcpy --version", run(["scrcpy", "--version"])),
        ("adb version", run(["adb", "version"])),
        ("adb devices", run(["adb", "devices"])),
    ]
    if phone_addr:
        sections.append((
            "scrcpy --list-displays",
            run(["scrcpy", "-s", phone_addr, "--list-displays"]),
        ))
        sections.append((
            "dumpsys display (要約行のみ)",
            "\n".join(
                line for line in run(
                    ["adb", "-s", phone_addr, "shell", "dumpsys", "display"]
                ).splitlines()
                if "DisplayDeviceInfo" in line or "mState=" in line
            ),
        ))
    sections.append(("xdotool search --name DeX", run(
        ["xdotool", "search", "--name", "DeX"])))
    sections.append(("log tail", "\n".join(logger.tail())))
    return format_sections(sections)


def write_trace(path: Optional[Path] = None, **kwargs) -> Path:
    text = collect_trace(**kwargs)
    if path is None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = Path.cwd() / f"dex-launcher-trace-{stamp}.txt"
    path.write_text(text, encoding="utf-8")
    return path
