"""A read-only recording proxy between cortrix-mcp and the Cortrix server, one per Claude Code session.

It does two jobs the benchmark needs:

1. Read-only guard. Only GET under /api/v1/ and POST to /api/v1/query are forwarded. Anything else gets 403 and is
   logged as refused; a session with a refused request is invalid. The Cortrix arm may read the contract's namespace and
   nothing else.
2. Record. Every exchange is one line of queries.jsonl with the request body and the raw response body. The compact result
   that cortrix-mcp hands to the model carries document-level scores only; the raw /query response carries the rerank score
   of each passage, which postprocess.py uses to order spans inside one confidence level.

Authorization headers are forwarded but never written to the log. Standard library only.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

POST_ROUTES = {"/api/v1/query"}
RECORDED_HEADERS = ("Content-Type", "Accept", "X-Session-Id", "X-Trace-Id", "X-Agent-Id")
SECRET_HEADERS = ("Authorization", "X-API-Key")
MAX_BODY = 1_000_000
UPSTREAM_TIMEOUT_SECONDS = 110


def allowed(method: str, path: str) -> bool:
    if not path.startswith("/api/v1/"):
        return False
    return method == "GET" or (method == "POST" and path in POST_ROUTES)


def make_handler(upstream: str, log_path: Path, api_key: str | None = None):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep the console quiet
            pass

        def handle_one(self):
            started = time.time()
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            path = urlsplit(self.path).path
            record = {"started_at": started, "method": self.command, "target": self.path,
                      "request_body": body.decode("utf-8", "replace") if body else ""}
            forward = {h: self.headers[h] for h in RECORDED_HEADERS + SECRET_HEADERS if self.headers.get(h)}
            if api_key and "Authorization" not in forward:
                forward["Authorization"] = f"Bearer {api_key}"  # added here so no secret sits in the session's mcp.json
            if not allowed(self.command, path) or length > MAX_BODY:
                status, ctype, out = 403, "application/json", json.dumps({"error": "refused by the read-only recorder"}).encode()
                record["refused"] = True
            else:
                req = urllib.request.Request(upstream.rstrip("/") + self.path, data=body or None, method=self.command, headers=forward)
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                try:
                    try:
                        resp = opener.open(req, timeout=UPSTREAM_TIMEOUT_SECONDS)
                        status, out, ctype = resp.status, resp.read(), resp.headers.get("Content-Type", "")
                    except urllib.error.HTTPError as e:
                        status, out, ctype = e.code, e.read(), e.headers.get("Content-Type", "")
                except Exception as e:  # reported as a gateway error and logged as a channel fault
                    status, ctype, out = 502, "application/json", json.dumps({"error": f"recorder failed: {e}"}).encode()
                    record["channel_fault"] = str(e)[-800:]
                ctype = ctype or "application/json"
            record.update(status=status, response_bytes=len(out), response_body=out.decode("utf-8", "replace"),
                          elapsed_seconds=time.time() - started)
            with lock, log_path.open("a") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_one

    return Handler


class Recorder:
    """Context manager: `with Recorder(base_url, log_path) as url:` serves on 127.0.0.1 and returns its URL."""

    def __init__(self, upstream: str, log_path, api_key: str | None = None):
        self.upstream, self.log_path, self.api_key = upstream, Path(log_path), api_key
        self.server = None
        self.thread = None

    def __enter__(self) -> str:
        self.log_path.write_text("")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.upstream, self.log_path, self.api_key))
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)


def read_log(path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
