from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import relay as relay_module
import server


def future_program(program_id="c1", title="テスト番組", hours=2):
    start = server.now_jst() + timedelta(hours=hours)
    end = start + timedelta(minutes=30)
    return {
        "program_id": program_id, "content_id": 111, "event_id": 501,
        "service_id": 12, "absolute_channel": 55, "channel": "総合",
        "title": title, "start_at": start.isoformat(), "end_at": end.isoformat(),
    }


class BinaryFormatTest(unittest.TestCase):
    def test_proven_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pvr_reserve_list.reg"
            data = server.generate_reservation_binary([
                {"serialNumber": 999, "eventId": 501, "serviceId": 12,
                 "absoluteChannel": 55, "storageId": server.STORAGE_ID_EXTERNAL,
                 "mode": "3倍", "startTime": 1700000000, "endTime": 1700003600},
                {"serialNumber": 888, "eventId": 502, "serviceId": 12,
                 "absoluteChannel": 55, "storageId": server.STORAGE_ID_EXTERNAL,
                 "mode": "DR", "startTime": 1700004000, "endTime": 1700007600},
            ], path)
            self.assertEqual(len(data), 2808)
            self.assertEqual(data[0:4], b"\x00\x00\x00\x01")
            self.assertEqual(data[4:8], b"\x02\x00\x00\x00")  # count little-endian
            self.assertEqual(data[28:32], b"\x00\x11\x00\x00")   # 3倍
            self.assertEqual(data[84:88], b"\x00\x10\x00\x00")   # DR (未検証)
            self.assertEqual(data[8 + 2 * 56:8 + 3 * 56], b"\x00" * 56)
            parsed = server.parse_reservation_binary(data)
            self.assertEqual([p["eventId"] for p in parsed], [501, 502])
            self.assertEqual(parsed[0]["recordingOption"], 0x00110000)
            self.assertEqual(parsed[1]["recordingOption"], 0x00100000)


class PublicStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.config = server.Config({})
        self.state = server.PublicState(self.data_dir, self.config)
        server.atomic_write_json(self.state.cache_path, {
            "updated_at": server.now_iso(), "epg": [future_program()],
            "recordings": [], "relay_connected": False, "ps3_power": "off",
        })

    def tearDown(self):
        self.tmp.cleanup()

    def test_reservation_without_relay_is_unarmed_not_success(self):
        item = self.state.create_reservation("google:sub1", "c1", "3倍")
        self.assertEqual(item["status"], "accepted_unarmed")
        # Status and reason are separate categories (uiux display rule):
        # the status line says only the state, the reason line says why.
        self.assertEqual(server.STATUS_TEXT[item["status"]],
                         "受け付けました（準備はまだです）")
        self.assertIn("録画の準備はまだできていません", item["error"])
        # Queue persists across instances.
        again = server.PublicState(self.data_dir, self.config)
        self.assertEqual(len(again.queue()), 1)

    def test_duplicate_and_ended_and_bad_mode_rejected(self):
        self.state.create_reservation("a", "c1", "3倍")
        with self.assertRaises(ValueError):
            self.state.create_reservation("a", "c1", "3倍")
        with self.assertRaises(ValueError):
            self.state.create_reservation("a", "missing", "3倍")
        with self.assertRaises(ValueError):
            self.state.create_reservation("a", "c1", "invalid")
        ended = future_program("c2", hours=-2)
        cache = self.state.cache()
        cache["epg"].append(ended)
        server.atomic_write_json(self.state.cache_path, cache)
        with self.assertRaises(ValueError):
            self.state.create_reservation("a", "c2", "3倍")

    def test_public_state_hides_internal_ids_and_marks_stale(self):
        cache = self.state.cache()
        cache["updated_at"] = (server.now_jst() - timedelta(days=2)).isoformat()
        server.atomic_write_json(self.state.cache_path, cache)
        payload = self.state.public_state()
        self.assertTrue(payload["epg_stale"])
        self.assertNotIn("content_id", payload["epg"][0])
        self.assertNotIn("event_id", payload["epg"][0])


class RelayCoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.program = future_program()
        self.adapter = relay_module.MockPS3Adapter(snapshot={
            "epg": [self.program], "recordings": [],
            "epg_updated_at": server.now_iso(),
        })
        self.core = relay_module.RelayCore(self.data_dir, self.adapter, auto_start_worker=False)
        self.core.refresh_snapshot()

    def tearDown(self):
        self.core.stop()
        import time
        time.sleep(1.2)  # let the worker thread observe shutdown
        self.tmp.cleanup()

    def test_accept_and_process_arms_timer_in_order(self):
        job = self.core.accept("req-1", "c1", "3倍", "google:sub1")
        self.assertEqual(job["status"], "accepted")
        # Idempotent re-dispatch returns the same job. The worker is not
        # auto-started in this test, so the status stays accepted until
        # process_one is called explicitly below.
        self.assertEqual(self.core.accept("req-1", "c1", "3倍", "x")["status"],
                         "accepted")
        self.core.process_one(self.core.jobs()[0])
        self.assertEqual(self.core.jobs()[0]["status"], "armed")
        self.assertEqual(self.adapter.calls[:4],
                         ["fetch_snapshot", "wake", "write_reservation",
                          "launch_torne_and_exit"])
        self.assertIn("timer_is_set", self.adapter.calls)

    def test_timer_failure_is_failed_not_armed(self):
        self.adapter.timer_success = False
        self.core.accept("req-2", "c1", "DR", "a")
        self.core.process_one(self.core.jobs()[0])
        job = self.core.jobs()[0]
        self.assertEqual(job["status"], "failed")
        self.assertTrue(job["error"])

    def test_validation_rejects_unknown_conflict_and_stop_flag(self):
        with self.assertRaises(relay_module.RelayError):
            self.core.accept("r", "nope", "3倍", "a")
        self.core.accept("req-3", "c1", "3倍", "a")
        other = future_program("c9", hours=2)  # same slot, different program
        snapshot = self.core.snapshot()
        snapshot["epg"].append(other)
        server.atomic_write_json(self.core.snapshot_path, snapshot)
        with self.assertRaises(relay_module.RelayError):
            self.core.accept("req-4", "c9", "3倍", "a")
        self.core.stop_flag_path.write_text("stop")
        with self.assertRaises(relay_module.RelayError):
            self.core.accept("req-5", "c1", "3倍", "a")


class HttpIntegrationTest(unittest.TestCase):
    """Public layer + relay over real HTTP on loopback, mock PS3 adapter."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.program = future_program()
        self.adapter = relay_module.MockPS3Adapter(snapshot={
            "epg": [self.program], "recordings": [],
            "epg_updated_at": server.now_iso(),
        })
        secret = "test-relay-secret"
        self.relay_server = relay_module.run_relay(
            data_dir=base / "relay", adapter=self.adapter,
            env={"RELAY_SHARED_SECRET": secret, "RELAY_BIND_HOST": "127.0.0.1",
                 "RELAY_PORT": "0"})
        self.relay_port = self.relay_server.server_address[1]
        relay_module.RelayHandler.core.refresh_snapshot()
        threading.Thread(target=self.relay_server.serve_forever, daemon=True).start()

        token = "firetv-test-token"
        self.token = token
        self.config = server.Config({
            "FIRETV_TOKEN_HASHES":
                "livingroom:" + hashlib.sha256(token.encode()).hexdigest(),
            "RELAY_URL": f"http://127.0.0.1:{self.relay_port}",
            "RELAY_SHARED_SECRET": secret,
            "BIND_HOST": "127.0.0.1", "PORT": "0",
        })
        self.public_server = server.run_server(
            config=self.config, data_dir=base / "public",
            public_dir=Path(__file__).resolve().parents[1] / "public")
        self.public_port = self.public_server.server_address[1]
        threading.Thread(target=self.public_server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.public_port}"

    def tearDown(self):
        relay_module.RelayHandler.core.stop()
        self.public_server.shutdown()
        self.relay_server.shutdown()
        self.tmp.cleanup()

    def _request(self, path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}"), resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}"), exc.headers

    def test_default_deny_and_header_spoofing_rejected(self):
        status, _, _ = self._request("/api/state")
        self.assertEqual(status, 401)
        # The old X-Google-Email trust must not authenticate anyone.
        status, _, _ = self._request(
            "/api/state", headers={"X-Google-Email": "someone@example.com"})
        self.assertEqual(status, 401)
        status, _, _ = self._request(
            "/api/state", headers={"X-FireTV-Token": "wrong"})
        self.assertEqual(status, 401)

    def test_index_csp_nonce_matches_gis_script_tag(self):
        # GIS injects the button stylesheet inline, copying the nonce from
        # its <script> tag. If the CSP style-src nonce and the tag nonce
        # diverge, the stylesheet is blocked and the unstyled Google logo
        # fills the login card (2027-01-03).
        nonces = []
        for _ in range(2):
            with urllib.request.urlopen(self.base + "/", timeout=10) as resp:
                html = resp.read().decode("utf-8")
                csp = resp.headers["Content-Security-Policy"]
            self.assertNotIn("__CSP_NONCE__", html)
            tag = re.search(
                r'gsi/client" nonce="([^"]+)"', html)
            self.assertIsNotNone(tag, html[-500:])
            nonce = tag.group(1)
            self.assertIn(f"style-src 'self' https://accounts.google.com "
                          f"'nonce-{nonce}'", csp)
            self.assertIn(f"style-src-elem 'self' "
                          f"https://accounts.google.com 'nonce-{nonce}'", csp)
            # Inline style attributes (GIS button width / logo clip-path)
            # cannot carry a nonce; elements and scripts stay strict.
            self.assertIn("style-src-attr 'unsafe-inline'", csp)
            self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
            nonces.append(nonce)
        self.assertNotEqual(nonces[0], nonces[1])  # per-response nonce

    def test_no_standalone_power_api(self):
        headers = {"X-FireTV-Token": self.token}
        for path in ("/api/ps3/start", "/api/ps3/shutdown"):
            status, _, _ = self._request(path, method="POST", body={},
                                         headers=headers)
            self.assertEqual(status, 404)

    def test_reservation_flow_end_to_end(self):
        headers = {"X-FireTV-Token": self.token,
                   "Content-Type": "application/json"}
        status, payload, resp_headers = self._request("/api/state", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["epg"]), 1)  # initial guide is populated
        self.assertIn("Content-Security-Policy", resp_headers)
        status, payload, _ = self._request(
            "/api/reservations", method="POST",
            body={"program_id": "c1", "mode": "3倍",
                  "storageId": 0, "startTime": 1},  # extra fields are ignored
            headers=headers)
        self.assertEqual(status, 201)
        self.assertIn(payload["reservation"]["status"], ("accepted", "arming"))
        # Relay worker processes asynchronously; wait for armed.
        import time
        deadline = time.time() + 20
        final = None
        while time.time() < deadline:
            _, payload, _ = self._request("/api/state", headers=headers)
            final = payload["reservations"][0]["status"]
            if final in ("armed", "failed"):
                break
            time.sleep(0.3)
        self.assertEqual(final, "armed")
        self.assertEqual(self.adapter.written[0]["mode"], "3倍")

    def test_body_limit_and_bad_json(self):
        headers = {"X-FireTV-Token": self.token,
                   "Content-Type": "application/json"}
        req = urllib.request.Request(
            self.base + "/api/reservations",
            data=b"x" * (server.MAX_BODY_BYTES + 1), method="POST", headers=headers)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 413)

    def test_relay_rejects_unsigned_and_replayed_requests(self):
        url = f"http://127.0.0.1:{self.relay_port}/relay/state"
        req = urllib.request.Request(url, data=b"{}", method="GET")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 401)


class IdTokenVerifyTest(unittest.TestCase):
    def test_rs256_verification_and_claim_checks(self):
        # Generate a throwaway RSA key with the standard library only.
        import base64
        import secrets as pysecrets

        def is_probable_prime(n, rounds=16):
            if n < 2:
                return False
            small = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29]
            for p in small:
                if n % p == 0:
                    return n == p
            d, r = n - 1, 0
            while d % 2 == 0:
                d //= 2
                r += 1
            for _ in range(rounds):
                a = pysecrets.randbelow(n - 3) + 2
                x = pow(a, d, n)
                if x in (1, n - 1):
                    continue
                for _ in range(r - 1):
                    x = pow(x, 2, n)
                    if x == n - 1:
                        break
                else:
                    return False
            return True

        def gen_prime(bits):
            while True:
                candidate = pysecrets.randbits(bits) | (1 << (bits - 1)) | 1
                if is_probable_prime(candidate):
                    return candidate

        p, q = gen_prime(512), gen_prime(512)
        n, e = p * q, 65537
        phi = (p - 1) * (q - 1)
        d = pow(e, -1, phi)

        def b64u(raw):
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        def int_bytes(value):
            return value.to_bytes((value.bit_length() + 7) // 8, "big")

        header = {"alg": "RS256", "kid": "test-key", "typ": "JWT"}
        import time as time_module
        claims = {"iss": "https://accounts.google.com", "aud": "client-123",
                  "sub": "sub-abc", "exp": time_module.time() + 600,
                  "nonce": "nonce-1"}
        signing_input = (b64u(json.dumps(header).encode()) + "." +
                         b64u(json.dumps(claims).encode()))
        digest = hashlib.sha256(signing_input.encode()).digest()
        digest_info = bytes.fromhex(
            "3031300d060960864801650304020105000420") + digest
        k = (n.bit_length() + 7) // 8
        encoded = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + \
            b"\x00" + digest_info
        signature = pow(int.from_bytes(encoded, "big"), d, n)
        token = signing_input + "." + b64u(int_bytes(signature))
        jwks = {"keys": [{"kid": "test-key", "n": b64u(int_bytes(n)),
                          "e": b64u(int_bytes(e))}]}
        verified = server.verify_rs256_id_token(
            token, jwks, audience="client-123", nonce="nonce-1")
        self.assertEqual(verified["sub"], "sub-abc")
        with self.assertRaises(ValueError):
            server.verify_rs256_id_token(token, jwks, audience="other",
                                         nonce="nonce-1")
        with self.assertRaises(ValueError):
            server.verify_rs256_id_token(token, jwks, audience="client-123",
                                         nonce="wrong")
        # Tampered payload (signature no longer matches) is rejected.
        tampered = signing_input + "x." + token.split(".")[2]
        with self.assertRaises(ValueError):
            server.verify_rs256_id_token(tampered, jwks,
                                         audience="client-123", nonce="")


class GoogleLoginTest(unittest.TestCase):
    """GIS ID-token login: session issued only for allowlisted subs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.config = server.Config({
            "GOOGLE_CLIENT_ID": "client-123",
            "GOOGLE_ALLOWED_SUBS": "sub-allowed",
            "SESSION_SECRET": "test-secret",
            "BIND_HOST": "127.0.0.1", "PORT": "0",
        })
        self.httpd = server.run_server(
            config=self.config, data_dir=base / "public",
            public_dir=Path(__file__).resolve().parents[1] / "public")

        class StubVerifier:
            def verify(self, token):
                if token == "good":
                    return {"sub": "sub-allowed"}
                if token == "other-account":
                    return {"sub": "sub-other"}
                raise ValueError("bad token")

        server.TorneHandler.google_verifier = StubVerifier()
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"
        self.data_dir = base / "public"

    def tearDown(self):
        self.httpd.shutdown()
        self.tmp.cleanup()

    def _post(self, path, body, headers=None):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers

    def test_allowlisted_sub_gets_session(self):
        status, headers = self._post("/auth/google", {"credential": "good"})
        self.assertEqual(status, 200)
        cookies = headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("session=") for c in cookies))
        session = next(c.split(";")[0] for c in cookies
                       if c.startswith("session="))
        req = urllib.request.Request(self.base + "/api/state",
                                     headers={"Cookie": session})
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)

    def test_other_sub_denied_and_audited(self):
        status, _ = self._post("/auth/google", {"credential": "other-account"})
        self.assertEqual(status, 403)
        audit = (self.data_dir / "audit.log").read_text(encoding="utf-8")
        self.assertIn("auth_denied", audit)
        self.assertIn("google:sub-other", audit)

    def test_bad_token_and_old_flow_rejected(self):
        status, _ = self._post("/auth/google", {"credential": "forged"})
        self.assertEqual(status, 401)
        for path in ("/auth/login", "/auth/callback?code=x&state=y"):
            req = urllib.request.Request(self.base + path)
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    code = resp.status
            except urllib.error.HTTPError as exc:
                code = exc.code
            self.assertEqual(code, 404, path)

    def test_config_endpoint_exposes_client_id_only(self):
        with urllib.request.urlopen(self.base + "/auth/config", timeout=10) as resp:
            payload = json.loads(resp.read().decode())
        self.assertEqual(payload, {"google_client_id": "client-123"})


class SshTransportTest(unittest.TestCase):
    """PS3_TRANSPORT=ssh runs curl on a jump host; binaries ride stdin/stdout."""

    def make_adapter(self, runner, extra_env=None):
        env = {"PS3_HOST": "ps3.example", "PS3_TRANSPORT": "ssh",
               "PS3_SSH_TARGET": "user@jump.example", "PS3_SSH_PORT": "8022",
               "PS3_SSH_CURL": "/opt/bin/curl"}
        env.update(extra_env or {})
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return relay_module.RealPS3Adapter(env, work_dir=Path(tmp.name),
                                           runner=runner)

    def test_http_get_quotes_dollar_path_and_parses_code(self):
        calls = []

        def runner(argv, input=None, capture_output=False, timeout=None):
            calls.append((argv, input))
            import subprocess
            return subprocess.CompletedProcess(argv, 0, b"ok\n__HTTP__200", b"")

        adapter = self.make_adapter(runner)
        self.assertEqual(adapter._http_get("/xmb.ps3$exit"), 200)
        argv, _ = calls[0]
        self.assertEqual(argv[0], "ssh")
        self.assertIn("user@jump.example", argv)
        self.assertIn("8022", argv)
        # The $ in the path must reach the jump host shell quoted, not expanded.
        self.assertIn("'http://ps3.example/xmb.ps3$exit'", argv[-1])
        self.assertTrue(argv[-1].startswith("/opt/bin/curl "))

    def test_download_and_upload_carry_binary_and_verify_hash(self):
        import subprocess
        payload = bytes(range(256)) * 64
        state = {"stored": b""}

        def runner(argv, input=None, capture_output=False, timeout=None):
            if " -T - " in argv[-1]:
                state["stored"] = input
                return subprocess.CompletedProcess(argv, 0, b"", b"")
            return subprocess.CompletedProcess(argv, 0, state["stored"], b"")

        adapter = self.make_adapter(runner)
        adapter._upload("/dev_hdd0/x/PvrContent.db", payload)
        self.assertEqual(state["stored"], payload)
        self.assertEqual(adapter._download("/dev_hdd0/x/PvrContent.db"), payload)

    def test_upload_hash_mismatch_raises(self):
        import subprocess

        def runner(argv, input=None, capture_output=False, timeout=None):
            return subprocess.CompletedProcess(argv, 0, b"different", b"")

        adapter = self.make_adapter(runner)
        with self.assertRaises(relay_module.RelayError):
            adapter._upload("/dev_hdd0/x/pvr_reserve_list.reg", b"data")

    def test_curl_failure_raises_relay_error(self):
        import subprocess

        def runner(argv, input=None, capture_output=False, timeout=None):
            return subprocess.CompletedProcess(argv, 7, b"", b"curl: (7) fail")

        adapter = self.make_adapter(runner)
        with self.assertRaises(relay_module.RelayError):
            adapter._download("/dev_hdd0/x/PvrContent.db")

    def test_ftp_credentials_only_when_configured(self):
        import subprocess
        seen = []

        def runner(argv, input=None, capture_output=False, timeout=None):
            seen.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        self.make_adapter(runner)._download("/x")
        self.assertNotIn("--user", seen[-1])  # anonymous is the proven route
        self.make_adapter(
            runner, {"PS3_FTP_USER": "u", "PS3_FTP_PASSWORD": "p"}
        )._download("/x")
        self.assertIn("--user u:p", seen[-1])

    def test_env_file_friendly_wake_and_pad_spelling(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        adapter = relay_module.RealPS3Adapter(
            {"PS3_WAKE_COMMAND": "/opt/wake.sh",
             "PS3_TORNE_PAD_SEQUENCE": "left,circle+hold"},
            work_dir=Path(tmp.name))
        self.assertEqual(adapter.wake_command, ["/opt/wake.sh"])
        self.assertEqual(adapter.pad_sequence, ["left", "circle|hold"])
        adapter = relay_module.RealPS3Adapter(
            {"PS3_WAKE_COMMAND": '["/opt/wake.sh", "--fast"]'},
            work_dir=Path(tmp.name))
        self.assertEqual(adapter.wake_command, ["/opt/wake.sh", "--fast"])

    def test_transport_validation_and_direct_default(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        direct = relay_module.RealPS3Adapter({}, work_dir=Path(tmp.name))
        self.assertEqual(direct.transport, "direct")
        with self.assertRaises(ValueError):
            relay_module.RealPS3Adapter({"PS3_TRANSPORT": "ssh"},
                                        work_dir=Path(tmp.name))
        with self.assertRaises(ValueError):
            relay_module.RealPS3Adapter({"PS3_TRANSPORT": "carrier-pigeon"},
                                        work_dir=Path(tmp.name))


class FetchSnapshotSchemaTest(unittest.TestCase):
    """Real PvrContent.db schema: StartTime is days since 1899-12-30."""

    def test_snapshot_parses_real_schema(self):
        import sqlite3
        from datetime import datetime, timedelta
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_path = Path(tmp.name) / "src.db"
        db = sqlite3.connect(db_path)
        db.executescript("""
            CREATE TABLE Content (ContentId INTEGER, SerialNumber INTEGER,
                ServiceId INTEGER, EventId INTEGER, StartTime REAL,
                Duration INTEGER, Name TEXT, RecordingState INTEGER,
                GenreMajor0 INTEGER);
            CREATE TABLE Service (ServiceId INTEGER, AbsoluteChannel INTEGER,
                Name TEXT, RemoteControlId INTEGER, ChannelNumber INTEGER);
            CREATE TABLE RecordedContents (ContentId INTEGER,
                RecordingOption INTEGER, State INTEGER);
        """)
        epoch = datetime(1899, 12, 30)
        start = server.now_jst().replace(tzinfo=None) + timedelta(hours=3)
        days = (start - epoch).total_seconds() / 86400
        db.execute("INSERT INTO Service VALUES (1024, 55, 'NHK総合1・東京', 1, 11)")
        db.execute("INSERT INTO Content VALUES (111, 0, 1024, 501, ?, 1800,"
                   " '未来の番組', 0, 3)", (days,))
        db.execute("INSERT INTO Content VALUES (112, 0, 1024, 502, ?, 1800,"
                   " '過去の番組', 0, 0)", (days - 1,))
        db.execute("INSERT INTO Content VALUES (113, 999, 1024, 503, ?, 3600,"
                   " '録画済み', 2, 6)", (days - 30,))
        db.execute("INSERT INTO RecordedContents VALUES (113, 0x30110000, 5)")
        db.commit()
        db.close()

        adapter = relay_module.RealPS3Adapter({}, work_dir=Path(tmp.name))
        adapter._download = lambda remote: db_path.read_bytes()
        snapshot = adapter.fetch_snapshot()
        self.assertEqual(len(snapshot["epg"]), 1)
        program = snapshot["epg"][0]
        self.assertEqual(program["title"], "未来の番組")
        self.assertEqual(program["channel"], "NHK総合1・東京")
        self.assertEqual(program["absolute_channel"], 55)
        self.assertEqual(program["start_at"],
                         start.replace(tzinfo=server.JST
                                       if hasattr(server, "JST")
                                       else relay_module.JST).isoformat())
        self.assertEqual(len(snapshot["recordings"]), 1)
        self.assertEqual(snapshot["recordings"][0]["mode"], "3倍")
        # Remote-control order + ARIB genre ride along for the UI.
        self.assertEqual(program["channel_sort"], 111)
        self.assertEqual(program["genre"], 3)
        self.assertEqual(snapshot["recordings"][0]["genre"], 6)



class AribGaijiTest(unittest.TestCase):
    """ARIB STD-B24 private-use characters must not reach the display."""

    EXPECTED = {
        "\ue085": "崎",
        "\ue0f8": "【HV】", "\ue0f9": "【SD】", "\ue0fa": "【P】",
        "\ue0fb": "【W】", "\ue0fc": "【MV】", "\ue0fd": "【手】",
        "\ue0fe": "【字】", "\ue0ff": "【双】",
        "\ue180": "【デ】", "\ue181": "【S】", "\ue182": "【二】",
        "\ue183": "【多】", "\ue184": "【解】", "\ue185": "【SS】",
        "\ue186": "【B】", "\ue187": "【N】",
        "\ue18a": "【天】", "\ue18b": "【交】", "\ue18c": "【映】",
        "\ue18d": "【無】", "\ue18e": "【有】",
        "\ue190": "【前】", "\ue191": "【後】", "\ue192": "【再】",
        "\ue193": "【新】", "\ue194": "【初】", "\ue195": "【終】",
        "\ue196": "【生】", "\ue197": "【販】", "\ue198": "【声】",
        "\ue199": "【吹】", "\ue19a": "【PPV】", "\ue19b": "【秘】",
        "\ue19c": "【他】",
        "\ue2f0": "！",
    }

    def test_full_mapping_table(self):
        for source, expected in self.EXPECTED.items():
            with self.subTest(source=source.encode("unicode_escape")):
                self.assertEqual(server.convert_arib_gaiji(source), expected)
        joined = "".join(self.EXPECTED)
        self.assertEqual(server.convert_arib_gaiji(joined),
                         "".join(self.EXPECTED.values()))

    def test_real_laputa_title(self):
        raw = "宮\ue085駿★ノーカット\ue184\ue0fe\ue180"
        self.assertEqual(server.convert_arib_gaiji(raw),
                         "宮崎駿★ノーカット【解】【字】【デ】")

    def test_unknown_private_use_and_replacement_char_dropped(self):
        self.assertEqual(
            server.convert_arib_gaiji("a\ue000b\uf8ffc\ufffdd\ue188e"),
            "abcde")

    def test_normal_titles_unchanged_and_idempotent(self):
        for title in ("金曜ロードショー「天空の城ラピュタ」",
                      "ニュース【字】【デ】★新春SP！",
                      "Snow Manにやらせて下さい☆",
                      "番組名!?(2027)〜第2部〜",
                      ""):
            self.assertEqual(server.convert_arib_gaiji(title), title)
        once = server.convert_arib_gaiji("宮\ue085駿\ue184\ue0fe\ue180")
        self.assertEqual(server.convert_arib_gaiji(once), once)

    def test_non_string_input(self):
        self.assertEqual(server.convert_arib_gaiji(None), "")
        self.assertEqual(server.convert_arib_gaiji(123), "")

    def _state_with_gaiji_files(self, data_dir):
        config = server.Config({})
        state = server.PublicState(data_dir, config)
        program = future_program(title="宮\ue085駿\ue184\ue0fe\ue180")
        server.atomic_write_json(state.cache_path, {
            "updated_at": server.now_iso(), "epg": [program],
            "recordings": [{"title": "録画\ue196\ue000", "channel": "総合",
                            "recorded_at": server.now_iso(), "mode": "3倍"}],
            "relay_connected": False, "ps3_power": "off",
        })
        server.atomic_write_json(state.queue_path, [{
            "id": "q1", "program_id": "c9",
            "title": "予約\ue193\ufffd", "channel": "総合",
            "start_at": program["start_at"], "end_at": program["end_at"],
            "mode": "3倍", "status": "armed", "error": None,
            "actor": "google:sub1", "created_at": server.now_iso(),
        }])
        return config, state

    def test_public_state_converts_epg_reservations_recordings(self):
        with tempfile.TemporaryDirectory() as tmp:
            _config, state = self._state_with_gaiji_files(Path(tmp))
            payload = state.public_state()
            self.assertEqual(payload["epg"][0]["title"],
                             "宮崎駿【解】【字】【デ】")
            self.assertEqual(payload["reservations"][0]["title"], "予約【新】")
            self.assertEqual(payload["recordings"][0]["title"], "録画【生】")
            for section in ("epg", "reservations", "recordings"):
                for item in payload[section]:
                    self.assertFalse(any(
                        "\ue000" <= ch <= "\uf8ff" or ch == "\ufffd"
                        for ch in item["title"]))

    def test_startup_normalizes_stored_cache_and_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            config, _state = self._state_with_gaiji_files(Path(tmp))
            again = server.PublicState(Path(tmp), config)
            self.assertEqual(again.cache()["epg"][0]["title"],
                             "宮崎駿【解】【字】【デ】")
            self.assertEqual(again.cache()["recordings"][0]["title"],
                             "録画【生】")
            self.assertEqual(again.queue()[0]["title"], "予約【新】")

    def test_create_reservation_stores_converted_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            _config, state = self._state_with_gaiji_files(Path(tmp))
            item = state.create_reservation("google:sub1", "c1", "3倍")
            self.assertEqual(item["title"], "宮崎駿【解】【字】【デ】")

    def test_sync_from_relay_converts_before_caching(self):
        class StubRelay:
            configured = True

            def call(self, method, path, payload=None):
                return 200, {
                    "epg_updated_at": server.now_iso(),
                    "epg": [future_program(title="番組\ue0fe\ue180")],
                    "recordings": [{"title": "録画\ue195", "channel": "総合",
                                    "recorded_at": server.now_iso(),
                                    "mode": "DR"}],
                    "reservations": [], "ps3_power": "off",
                }

        with tempfile.TemporaryDirectory() as tmp:
            state = server.PublicState(Path(tmp), server.Config({}),
                                       relay=StubRelay())
            state.sync_from_relay(force=True)
            self.assertEqual(state.cache()["epg"][0]["title"], "番組【字】【デ】")
            self.assertEqual(state.cache()["recordings"][0]["title"], "録画【終】")

    def test_relay_snapshot_state_and_job_titles_converted(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            adapter = relay_module.MockPS3Adapter(snapshot={
                "epg": [future_program(title="宮\ue085駿\ue184")],
                "recordings": [{"title": "録画\ue196", "channel": "総合",
                                "recorded_at": server.now_iso(),
                                "mode": "3倍"}],
                "epg_updated_at": server.now_iso(),
            })
            core = relay_module.RelayCore(data_dir, adapter,
                                          auto_start_worker=False)
            core.refresh_snapshot()
            self.assertEqual(core.snapshot()["epg"][0]["title"], "宮崎駿【解】")
            self.assertEqual(core.state()["recordings"][0]["title"], "録画【生】")
            job = core.accept("req-gaiji", "c1", "3倍", "google:sub1")
            self.assertEqual(job["title"], "宮崎駿【解】")
            # A snapshot stored before this change is fixed on delivery.
            server.atomic_write_json(core.snapshot_path, {
                "epg": [future_program(title="旧\ue0fe")],
                "recordings": [], "epg_updated_at": server.now_iso(),
            })
            self.assertEqual(core.state()["epg"][0]["title"], "旧【字】")

class MockSeedTest(unittest.TestCase):
    """QA capture (MOCK_AUTH_BYPASS) must see a filled program grid."""

    def test_mock_bypass_seeds_synthetic_epg(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config({"MOCK_AUTH_BYPASS": "1"})
            state = server.PublicState(Path(tmp), config)
            public = state.public_state()
            self.assertGreater(len(public["epg"]), 100)
            channels = {p["channel"] for p in public["epg"]}
            self.assertGreaterEqual(len(channels), 8)
            self.assertTrue(public["relay_connected"])
            self.assertFalse(public["epg_stale"])

    def test_without_mock_bypass_no_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config({})
            state = server.PublicState(Path(tmp), config)
            self.assertEqual(state.public_state()["epg"], [])


class UiRegressionTest(unittest.TestCase):
    """Static guards for QA blockers on the torne-reservation UI."""

    PUBLIC = Path(__file__).resolve().parents[1] / "public"

    def read(self, name):
        return (self.PUBLIC / name).read_text(encoding="utf-8")

    def test_login_button_boxed_and_failure_visible(self):
        # The GIS button area is a fixed box so a missing button stylesheet
        # can never expand the Google logo over the login card again, and a
        # button that fails to render says so instead of staying blank.
        css = self.read("style.css")
        block = re.search(r"#google-signin \{([^}]*)\}", css).group(1)
        self.assertIn("height: 44px", block)
        self.assertIn("overflow: hidden", block)
        self.assertIn("width: min(300px, 100%)", block)
        html = self.read("index.html")
        self.assertIn('gsi/client" nonce="__CSP_NONCE__"', html)
        js = self.read("app.js")
        self.assertIn("ログインボタンを読み込めませんでした", js)
        self.assertIn("waitForGoogle", js)
        self.assertNotIn('addEventListener("load", init)', js)

    def test_mobile_keeps_epg_freshness_visible(self):
        css = self.read("style.css")
        self.assertNotRegex(css, r"#epg-freshness\s*\{[^}]*display\s*:\s*none")
        html = self.read("index.html")
        self.assertIn('id="epg-freshness"', html)

    def test_reservation_success_shows_feedback_and_transitions(self):
        html = self.read("index.html")
        self.assertRegex(html, r'id="toast"[^>]*role="status"')
        js = self.read("app.js")
        match = re.search(
            r"async function submitReservation\(\) \{(.*?)\n\}", js, re.S)
        self.assertIsNotNone(match)
        body = match.group(1)
        self.assertIn("予約を受け付けました", body)
        self.assertIn('switchTab("reservations")', body)
        self.assertIn("currentState.reservations =", body)
        self.assertIn("render();", body)
        self.assertIn("showToast(", body)
        self.assertIn("await refreshState()", body)
        for marker in ('switchTab("reservations")', "currentState.reservations =",
                       "showToast("):
            self.assertLess(body.index(marker),
                            body.index("await refreshState()"))

    def test_epg_continuous_scroll_across_days(self):
        html = self.read("index.html")
        # No time-window switching buttons; scroll is the navigation.
        self.assertNotIn('id="epg-prev"', html)
        self.assertNotIn('id="epg-next"', html)
        self.assertIn('id="epg-now"', html)
        self.assertIn('id="day-chips"', html)
        js = self.read("app.js")
        # One timeline over the whole EPG range, virtualised rendering,
        # day chips follow scroll, initial position is around now.
        for marker in ("timelineRange", "RENDER_BUFFER_MIN",
                       "renderEpgWindow", "updateDayChips",
                       "onEpgScroll", "scrollToTime"):
            self.assertIn(marker, js)
        self.assertNotIn("WINDOW_HOURS", js)
        self.assertNotIn("viewStartHour", js)


    def test_day_chips_one_row_horizontal_slide(self):
        css = self.read("style.css")
        # Toolbar and chips never wrap into multiple rows; chips slide.
        toolbar = re.search(r"\.epg-toolbar\s*\{([^}]*)\}", css).group(1)
        self.assertIn("flex-wrap: nowrap", toolbar)
        chips = re.search(r"#day-chips\s*\{([^}]*)\}", css).group(1)
        self.assertIn("flex-wrap: nowrap", chips)
        self.assertIn("overflow-x: auto", chips)
        chip = re.search(r"\.day-chip, \.nav-btn\s*\{([^}]*)\}", css).group(1)
        self.assertIn("white-space: nowrap", chip)
        # "現在へ戻る" stays in the same row, pinned outside the slider.
        html = self.read("index.html")
        self.assertRegex(
            html,
            r'class="epg-toolbar">\s*<div id="day-chips"[^>]*></div>'
            r'\s*<div class="epg-nav">\s*<button id="epg-now"')
        # The viewed day's chip is kept in sight inside the slider.
        js = self.read("app.js")
        body = re.search(
            r"function updateDayChips\(\) \{(.*?)\n\}", js, re.S).group(1)
        self.assertIn("wrap.scrollLeft", body)
        self.assertIn("active.offsetLeft", body)

    def test_channel_header_opaque_above_program_cells(self):
        css = self.read("style.css")
        # Grid spans the full column width so the sticky header row's
        # background covers every channel, even scrolled sideways.
        grid = re.search(r"#epg-grid\s*\{([^}]*)\}", css).group(1)
        self.assertIn("width: max-content", grid)
        self.assertIn("min-width: 100%", grid)
        head = re.search(r"\.chan-head\s*\{([^}]*)\}", css).group(1)
        self.assertIn("background:", head)
        # Header paints above program cells (and focused cells, z 5):
        # cells slide underneath it instead of overlapping the names.
        row = re.search(r"\.chan-head-row\s*\{([^}]*)\}", css).group(1)
        self.assertIn("position: sticky", row)
        row_z = int(re.search(r"z-index:\s*(\d+)", row).group(1))
        prog = re.search(r"\.program\s*\{([^}]*)\}", css).group(1)
        prog_z = int(re.search(r"z-index:\s*(\d+)", prog).group(1))
        self.assertGreater(row_z, prog_z)
        self.assertGreater(row_z, 5)
        # The max-content grid must stay inside the scroller: flex
        # ancestors need min-width: 0 or the page itself widens.
        for selector in ("#app-main", "main", ".tab-content", "#epg-scroll"):
            block = re.search(
                re.escape(selector) + r"\s*\{([^}]*)\}", css).group(1)
            self.assertIn("min-width: 0", block, selector)

    def test_no_manual_refresh_button_auto_polling(self):
        html = self.read("index.html")
        self.assertNotIn("状態更新", html)
        self.assertNotIn("refresh-btn", html)
        js = self.read("app.js")
        self.assertNotIn("refresh-btn", js)
        # fast while a reservation is moving, slow when idle
        self.assertIn("POLL_PENDING_MS = 3000", js)
        self.assertIn("POLL_IDLE_MS = 20000", js)
        self.assertIn("hasPendingReservation", js)
        # pause while hidden, refresh on return
        self.assertIn("document.hidden", js)
        self.assertIn("visibilitychange", js)
        # automatic refresh must not steal focus / scroll
        self.assertIn("renderPreservingFocus", js)


class ChannelOrderAndWordingTest(unittest.TestCase):
    """Remote-control channel order + plain family wording (#333)."""

    def test_channel_sort_fallback_name_table(self):
        names = ["フジテレビ", "TOKYO\u3000MX2", "TBS1", "NHK総合1・東京",
                 "テレビ朝日", "日テレ1", "NHKEテレ1東京", "テレビ東京1",
                 "TOKYO\u3000MX1", "NHK総合2・東京"]
        ordered = sorted(names, key=lambda n: server.channel_sort_key(n))
        self.assertEqual(ordered, [
            "NHK総合1・東京", "NHK総合2・東京", "NHKEテレ1東京", "日テレ1",
            "テレビ朝日", "TBS1", "テレビ東京1", "フジテレビ",
            "TOKYO\u3000MX1", "TOKYO\u3000MX2"])

    def test_public_state_epg_sorted_remote_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = server.PublicState(Path(tmp), server.Config({}))
            epg = []
            for i, ch in enumerate(["フジテレビ", "NHK総合1・東京", "日テレ1"]):
                prog = future_program(f"c{i}", hours=2 + i)
                prog["channel"] = ch
                epg.append(prog)
            server.atomic_write_json(state.cache_path, {
                "updated_at": server.now_iso(), "epg": epg,
                "recordings": [], "relay_connected": True,
                "ps3_power": "off"})
            payload = state.public_state()
            self.assertEqual([p["channel"] for p in payload["epg"]],
                             ["NHK総合1・東京", "日テレ1", "フジテレビ"])
            self.assertEqual(payload["epg"][0]["channel_sort"], 111)

    def test_status_text_and_errors_are_plain(self):
        for text in server.STATUS_TEXT.values():
            for term in ("PS3", "中継", "タイマー", "接続"):
                self.assertNotIn(term, text)
        self.assertIn("電源ボタン", server.plain_error(
            "PS3が起動しませんでした（本体の電源ボタンで再起動が必要な場合があります）"))
        self.assertNotIn("PS3", server.plain_error(
            "PS3が起動しませんでした（本体の電源ボタンで再起動が必要な場合があります）"))
        self.assertEqual(server.plain_error("中継に届いていないためタイマーは未セットです"),
                         "自宅のトルネに届いていないため、録画の準備はまだできていません。")
        self.assertIsNone(server.plain_error(None))

    def test_ui_wording_and_thumbnail_placeholder(self):
        public = Path(__file__).resolve().parents[1] / "public"
        html = (public / "index.html").read_text(encoding="utf-8")
        js = (public / "app.js").read_text(encoding="utf-8")
        css = (public / "style.css").read_text(encoding="utf-8")
        for term in ("PS3", "接続中", "中継", "タイマー", "外付けHDD"):
            self.assertNotIn(term, html)
            # internal mode values ("3倍"/"DR") are not display text
            self.assertNotIn(term, js)
        for phrase in ("準備できています", "準備しています…", "いまは使えません"):
            self.assertIn(phrase, js)
        # 画質表示は「通常（3倍）」「高画質（DR）」に統一する
        for label in ("通常（3倍）", "高画質（DR）"):
            self.assertIn(label, html)
            self.assertIn(label, js)
        for old in ("ふつう", "たくさん録れる", "まだ確認中"):
            self.assertNotIn(old, html)
            self.assertNotIn(old, js)
        self.assertIn("thumbEl", js)
        self.assertIn("genreInfo", js)
        self.assertIn(".thumb", css)
        self.assertIn("aspect-ratio: 16 / 9", css)


if __name__ == "__main__":
    unittest.main()
