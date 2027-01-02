import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from dex_launcher import agent

GOOD_ORIGIN = "https://oci.tailb586f9.ts.net:3005"


class OriginTest(unittest.TestCase):
    def test_allowed(self):
        self.assertTrue(agent.origin_allowed(GOOD_ORIGIN))
        self.assertTrue(agent.origin_allowed("http://localhost:5173"))
        self.assertTrue(agent.origin_allowed("http://127.0.0.1:8317"))

    def test_rejected(self):
        self.assertFalse(agent.origin_allowed("https://example.com"))
        self.assertFalse(agent.origin_allowed("https://evil.ts.net.example.com"))
        self.assertFalse(agent.origin_allowed(None))
        self.assertFalse(agent.origin_allowed(""))


class StatusPayloadTest(unittest.TestCase):
    def test_stopped(self):
        with tempfile.TemporaryDirectory() as d:
            payload = agent.status_payload(
                state_file=Path(d) / "state",
                lock_file=Path(d) / "lock",
                config={},
            )
            self.assertFalse(payload["running"])
            self.assertEqual(payload["label"], "停止中")
            self.assertFalse(payload["configured"])

    def test_running_shows_phase(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "state"
            state.write_text("スマホを探しています…（もう一度押すと終了）\n")
            lock = Path(d) / "lock"
            lock.write_text(str(os.getpid()))
            payload = agent.status_payload(
                state_file=state, lock_file=lock,
                config={"phone_ip": "192.0.2.1"},
            )
            self.assertTrue(payload["running"])
            self.assertIn("スマホを探しています", payload["label"])
            self.assertTrue(payload["configured"])


class HandlerTest(unittest.TestCase):
    def setUp(self):
        self.spawned = []
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), agent.make_handler(spawn=lambda: self.spawned.append(1))
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()

    def request(self, method, path, origin=GOOD_ORIGIN, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=b"" if method == "POST" else None,
        )
        if origin:
            req.add_header("Origin", origin)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_status_ok(self):
        status, headers, body = self.request("GET", "/status")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), GOOD_ORIGIN)
        self.assertTrue(json.loads(body)["ok"])

    def test_status_rejects_other_origin(self):
        status, _, _ = self.request("GET", "/status", origin="https://example.com")
        self.assertEqual(status, 403)

    def test_preflight_allows_private_network(self):
        status, headers, _ = self.request("OPTIONS", "/launch")
        self.assertEqual(status, 204)
        self.assertEqual(
            headers.get("Access-Control-Allow-Private-Network"), "true")
        self.assertIn("X-Dex-Launcher",
                      headers.get("Access-Control-Allow-Headers", ""))

    def test_launch_spawns(self):
        status, _, _ = self.request(
            "POST", "/launch", headers={"X-Dex-Launcher": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(self.spawned, [1])

    def test_launch_requires_header(self):
        status, _, _ = self.request("POST", "/launch")
        self.assertEqual(status, 400)
        self.assertEqual(self.spawned, [])


if __name__ == "__main__":
    unittest.main()
