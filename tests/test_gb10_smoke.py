import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import unittest

from gb10_smoke import MODEL, smoke


class Smoke(unittest.TestCase):
    def test_loopback_pipeline(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self, value):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_GET(self):
                self.respond({"data": [{"id": model}]})

            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                answer = json.dumps({"findings": findings})
                self.respond({"choices": [{"message": {"content": answer}}]})

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                model = "wrong"
                self.assertEqual(smoke(server.server_port)["status"], "BLOCKED")
                self.assertFalse(requests)
                model = MODEL
                findings = [dict(finding_id="alpha", label="POSITIVE", start=10, end=24)]
                result = smoke(server.server_port)
                self.assertEqual(result["status"], "PASS", result)
                self.assertEqual(len(requests), 1)
                payload = json.loads(requests[0]["messages"][1]["content"])
                self.assertEqual(payload["report"], "Findings: Alpha detected.")
                self.assertEqual(set(payload), {"report", "targets", "rules"})
                findings = []
                result = smoke(server.server_port)
                self.assertEqual(result["status"], "FAIL")
                self.assertEqual(result["failed_attempts"], 2)
            finally:
                server.shutdown()
                thread.join()
