#!/usr/bin/env python3
"""
Mock decision server matching #342 real contract for apps/tools/watch-assistant tests.
Profile: voice_action
POST /v1/decide -> 200 {"profile": "voice_action", "choice": "...", "confidence": 0.93, "probabilities": {...}, "elapsed_ms": 100}
"""

import http.server
import json
import os
import sys

PORT = int(os.environ.get("MOCK_DECISION_PORT", 8318))
TOKEN = os.environ.get("MOCK_DECISION_TOKEN", "mock-token-123")

class MockDecisionHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/decide":
            self.send_error(404, "Not Found")
            return
        
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or auth[7:] != TOKEN:
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "unauthorized"}).encode("utf-8"))
            return

        content_len = int(self.headers.get("Content-Length", 0))
        if content_len > 65536:
            self.send_response(413)
            self.end_headers()
            return
        
        body_bytes = self.rfile.read(content_len)
        try:
            req = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        
        text = req.get("text", "")
        choice = "other"
        confidence = 0.95
        if "タイマー" in text:
            choice = "set_timer"
        elif "アラーム" in text:
            choice = "set_alarm"
        elif "ストップウォッチ" in text or "タイム" in text:
            choice = "stopwatch_start"
        elif "時刻" in text or "何時" in text:
            choice = "query_time"
        
        resp = {
            "profile": "voice_action",
            "choice": choice,
            "confidence": confidence,
            "probabilities": {choice: confidence, "other": 1.0 - confidence},
            "elapsed_ms": 50
        }
        
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(resp).encode("utf-8"))

def run_server():
    server_address = ('', PORT)
    httpd = http.server.HTTPServer(server_address, MockDecisionHandler)
    print(f"Starting mock decision server on port {PORT}...")
    httpd.serve_forever()

if __name__ == '__main__':
    run_server()
