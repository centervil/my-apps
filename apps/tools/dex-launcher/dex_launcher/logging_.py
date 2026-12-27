"""構造化ログ。全イベントを JSON Lines で常時ダンプする。

不具合時に「その時何が起きたか」を後から追えるようにするためのもの。
個人情報・シリアルは書かない（接続先は IP:ポートのみ、実名なし）。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional

DEFAULT_LOG_DIR = Path.home() / ".local" / "state" / "dex-launcher"
MAX_BYTES = 1_000_000  # 1ファイル上限
KEEP_FILES = 3         # dex-launcher.jsonl + .1 + .2


class EventLogger:
    """JSON Lines ロガー。サイズ上限でローテーションする。

    書き込み失敗で本体を止めない（ログは補助であり、失敗は握りつぶす）。
    """

    def __init__(self, log_dir: Optional[Path] = None,
                 max_bytes: int = MAX_BYTES, keep: int = KEEP_FILES,
                 clock=time.time):
        env_dir = os.environ.get("DEX_LAUNCHER_LOG_DIR")
        self.dir = Path(log_dir or env_dir or DEFAULT_LOG_DIR)
        self.path = self.dir / "dex-launcher.jsonl"
        self.max_bytes = max_bytes
        self.keep = keep
        self.clock = clock

    def log(self, event: str, **fields: Any) -> None:
        record = {"ts": round(self.clock(), 3), "event": event, **fields}
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            line = json.dumps(record, ensure_ascii=False) + "\n"
            if self.path.exists() and self.path.stat().st_size + len(line) > self.max_bytes:
                self._rotate()
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass

    def _rotate(self) -> None:
        for i in range(self.keep - 1, 0, -1):
            src = self.dir / f"dex-launcher.jsonl.{i - 1}" if i > 1 else self.path
            dst = self.dir / f"dex-launcher.jsonl.{i}"
            try:
                if src.exists():
                    src.replace(dst)
            except OSError:
                pass

    def tail(self, max_lines: int = 500) -> list[str]:
        """直近ログ（古い順）。ローテーション分も含める。"""
        lines: list[str] = []
        for i in range(self.keep - 1, 0, -1):
            p = self.dir / f"dex-launcher.jsonl.{i}"
            if p.exists():
                lines += p.read_text(encoding="utf-8", errors="replace").splitlines()
        if self.path.exists():
            lines += self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-max_lines:]
