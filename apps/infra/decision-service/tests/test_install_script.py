from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
INSTALL_SCRIPT = APP_DIR / "deploy" / "install.sh"


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            body = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


class InstallScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config_dir = self.root / "config"
        self.tokens_dir = self.config_dir / "tokens"
        self.systemd_dir = self.root / "systemd"
        self.repo_dir = self.root / "repo"
        self.repo_dir.mkdir()
        self.proxy_env = self.root / "proxy.env"
        self.proxy_env.write_text(
            "\n".join(
                [
                    "GEMINI_API_KEY_1=primary-must-not-be-used",
                    "GEMINI_API_KEY_2=test-key-2",
                    "GEMINI_API_KEY_3=test-key-3",
                    "GEMINI_API_KEY_4=test-key-4",
                    "GEMINI_API_KEY_5=test-key-5",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        self.stub_bin = self.root / "bin"
        self.stub_bin.mkdir()
        self._write_stub("docker", "#!/usr/bin/env bash\nexit 0\n")
        self._write_stub(
            "tailscale",
            "#!/usr/bin/env bash\nif [[ \"${1:-}\" == \"ip\" ]]; then echo 127.0.0.1; fi\nexit 0\n",
        )
        self._write_stub("systemctl", "#!/usr/bin/env bash\nexit 0\n")
        self._write_stub("loginctl", "#!/usr/bin/env bash\nexit 0\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _HealthHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def _write_stub(self, name: str, content: str) -> None:
        path = self.stub_bin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def test_install_writes_url_file_into_config_dir_with_bind_ip_and_port(self) -> None:
        env = {
            **os.environ,
            "HOME": str(self.root),
            "PATH": f"{self.stub_bin}:{os.environ['PATH']}",
            "PROXY_ENV_PATH": str(self.proxy_env),
            "CONFIG_DIR": str(self.config_dir),
            "TOKENS_DIR": str(self.tokens_dir),
            "CALLERS_FILE": str(self.config_dir / "callers.json"),
            "ENV_FILE": str(self.config_dir / ".env"),
            "SYSTEMD_USER_DIR": str(self.systemd_dir),
            "REPO_DIR": str(self.repo_dir),
            "PORT": str(self.port),
        }
        result = subprocess.run(
            ["bash", str(INSTALL_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)

        url_file = self.config_dir / "url"
        self.assertTrue(url_file.exists(), msg=result.stdout + result.stderr)
        self.assertEqual(f"http://127.0.0.1:{self.port}\n", url_file.read_text(encoding="utf-8"))
        self.assertEqual(0o600, stat.S_IMODE(os.stat(url_file).st_mode))


if __name__ == "__main__":
    unittest.main()
