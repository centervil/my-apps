#!/usr/bin/env python3
import unittest
import threading
import urllib.request
import urllib.error
import http.server
import json
import time

import sys
import os
sys.path.append(os.path.dirname(__file__))

from mock_decision_server import MockDecisionHandler, PORT, TOKEN

class TestMockDecisionServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(('127.0.0.1', PORT), MockDecisionHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_decide_timer(self):
        url = f"http://127.0.0.1:{PORT}/v1/decide"
        data = json.dumps({"profile": "voice_action", "text": "3分タイマーかけて"}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json"
        })
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            res = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(res["choice"], "set_timer")
            self.assertEqual(res["profile"], "voice_action")

    def test_decide_unauthorized(self):
        url = f"http://127.0.0.1:{PORT}/v1/decide"
        data = json.dumps({"profile": "voice_action", "text": "3分タイマーかけて"}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={
            "Authorization": "Bearer wrong-token",
            "Content-Type": "application/json"
        })
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 401)

if __name__ == '__main__':
    unittest.main()
