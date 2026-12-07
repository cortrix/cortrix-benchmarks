import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import helpers  # noqa: F401
import query_recorder

SEEN = []


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        SEEN.append(("GET", self.path, self.headers.get("Authorization")))
        self.reply({"data": {"doc_count": 1}})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        SEEN.append(("POST", self.path, self.headers.get("Authorization")))
        self.reply({"data": {"results": [{"content": "x", "rerank_score": 0.7}], "echo": json.loads(body)}})

    def reply(self, obj):
        out = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class RecorderTests(unittest.TestCase):
    def setUp(self):
        SEEN.clear()
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.upstream.server_address[1]}"

    def tearDown(self):
        self.upstream.shutdown()
        self.upstream.server_close()

    def request(self, url, method="GET", body=None):
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_allow_list(self):
        for method, path, ok in [("GET", "/api/v1/system/health/live", True), ("POST", "/api/v1/query", True),
                                 ("POST", "/api/v1/documents", False), ("DELETE", "/api/v1/namespaces/x", False),
                                 ("GET", "/admin", False), ("PUT", "/api/v1/query", False)]:
            self.assertEqual(query_recorder.allowed(method, path), ok, (method, path))

    def test_forwards_records_and_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "queries.jsonl"
            with query_recorder.Recorder(self.base, log, api_key="secret-token") as url:
                self.assertEqual(self.request(url + "/api/v1/namespaces/n")[0], 200)
                status, body = self.request(url + "/api/v1/query", "POST", {"query": "q", "namespaces": ["n"]})
                self.assertEqual(status, 200)
                self.assertEqual(body["data"]["echo"]["query"], "q")
                self.assertEqual(self.request(url + "/api/v1/documents", "POST", {"content": "x"})[0], 403)
                self.assertEqual(self.request(url + "/admin")[0], 403)
            rows = query_recorder.read_log(log)
            self.assertEqual([r["status"] for r in rows], [200, 200, 403, 403])
            self.assertEqual([bool(r.get("refused")) for r in rows], [False, False, True, True])
            self.assertEqual(json.loads(rows[1]["request_body"])["query"], "q")
            self.assertEqual(json.loads(rows[1]["response_body"])["data"]["results"][0]["rerank_score"], 0.7)
            self.assertNotIn("secret-token", log.read_text())  # credentials are forwarded, never logged
            self.assertEqual([s[:2] for s in SEEN], [("GET", "/api/v1/namespaces/n"), ("POST", "/api/v1/query")])  # refused calls never reach the server
            self.assertTrue(all(s[2] == "Bearer secret-token" for s in SEEN))


if __name__ == "__main__":
    unittest.main()
