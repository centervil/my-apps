"""統合アプリPWAから呼ぶための小さな受け口（localhost限定）。

PWA（https://*.ts.net）から Duet 3 の Crostini 上で待ち受けるこの
エージェントへ fetch し、dex-launcher run を起動する。ブラウザからは
adb/scrcpy を直接動かせないため、この受け口が橋渡しをする。

- 待ち受けは 127.0.0.1 のみ。外部からは届かない。
- Origin は *.ts.net と localhost 系だけ許可する（任意のWebサイトから
  起動されないため）。カスタムヘッダ必須でプリフライトを発生させる。
- Private Network Access: https ページから loopback への fetch は
  Chrome がプリフライトで Access-Control-Allow-Private-Network を要求
  するため、OPTIONS 応答に付ける。
- 起動は既存の `dex-launcher run` をそのまま子プロセスで実行する。
  二重起動時の再押下（待機中キャンセル／開き直し）の意味は従来通り。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

from . import __version__
from .app import LOCK_FILE, STATE_FILE
from .config import load_config

DEFAULT_PORT = 8318
_ALLOWED_ORIGIN = re.compile(
    r"^https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net(:\d+)?$"
    r"|^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
)


def origin_allowed(origin: Optional[str]) -> bool:
    return bool(origin) and bool(_ALLOWED_ORIGIN.match(origin))


def _lock_alive(lock_file: Path = LOCK_FILE) -> bool:
    try:
        pid = int(lock_file.read_text().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def status_payload(
    state_file: Path = STATE_FILE,
    lock_file: Path = LOCK_FILE,
    config: Optional[dict] = None,
) -> dict:
    running = _lock_alive(lock_file)
    try:
        phase = state_file.read_text().strip()
    except OSError:
        phase = ""
    saved = load_config() if config is None else config
    if running:
        # 状態ファイルの "done" は窓表示中（RUNNING）の合図。
        label = "表示中" if phase in ("", "done") else phase
    else:
        label = "停止中"
    return {
        "ok": True,
        "version": __version__,
        "running": running,
        "phase": phase,
        "label": label,
        "configured": bool(saved.get("phone_ip") or saved.get("phone_addr")),
    }


def spawn_launcher() -> None:
    """dex-launcher run を切り離して起動する。GUI環境変数を補う。"""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    log_dir = Path.home() / ".config" / "dex-launcher"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "agent-launch.log", "ab")
    subprocess.Popen(
        [sys.executable, "-m", "dex_launcher", "run"],
        env=env,
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def make_handler(spawn: Callable[[], None] = spawn_launcher):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # 静かに
            pass

        def _cors(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin_allowed(origin):
                return False
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            return True

        def _json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            if not origin_allowed(self.headers.get("Origin")):
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(204)
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "X-Dex-Launcher")
            # https ページ → loopback の Private Network Access 許可
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "86400")
            self.end_headers()

        def do_GET(self):
            if urlparse(self.path).path == "/status":
                if not origin_allowed(self.headers.get("Origin")):
                    self._json(403, {"ok": False, "error": "origin not allowed"})
                    return
                self._json(200, status_payload())
                return
            self._json(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            if urlparse(self.path).path != "/launch":
                self._json(404, {"ok": False, "error": "not found"})
                return
            if not origin_allowed(self.headers.get("Origin")):
                self._json(403, {"ok": False, "error": "origin not allowed"})
                return
            if self.headers.get("X-Dex-Launcher") != "1":
                self._json(400, {"ok": False, "error": "missing header"})
                return
            try:
                spawn()
            except OSError as exc:
                self._json(500, {"ok": False, "error": f"起動できません: {exc}"})
                return
            self._json(200, status_payload())

    return Handler


def serve(port: Optional[int] = None) -> int:
    if port is None:
        port = int(os.environ.get("DEX_LAUNCHER_AGENT_PORT", DEFAULT_PORT))
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler())
    print(f"dex-launcher agent: http://127.0.0.1:{port}/status")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
