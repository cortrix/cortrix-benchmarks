"""Offline end-to-end run of run_cell.py and ingest.py against a stub `claude` executable and a stub Cortrix server.

No model, no network beyond loopback, no CUAD data. The stub client speaks just enough of Claude Code's stream-json output
for the harness to see a valid session, so this exercises the real command line, the recording proxy, the isolation
checks, post-processing and the scorer's session collection.
"""
import contextlib
import io
import json
import stat
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import common
import ingest
import postprocess
import run_cell

STUB = r'''#!{python}
import json, os, sys, urllib.request
args = sys.argv[1:]
if "--version" in args:
    print("2.1.332 (Claude Code)")
    sys.exit(0)
val = lambda flag: args[args.index(flag) + 1]
folder = os.path.dirname(val("--settings"))
cell = json.load(open(os.path.join(folder, "cell.json")))
prompt = sys.stdin.read()
assert "Contract:" in prompt
native = cell["arm"] == "native"
tools = ["Glob", "Grep", "Read"] if native else sorted(val("--allowedTools").split(","))
servers = [] if native else [{{"name": "cortrix", "status": "connected"}}]
model = val("--model")
usage = {{"input_tokens": 5, "cache_read_input_tokens": 10, "cache_creation_input_tokens": 20, "output_tokens": 7}}
events = [{{"type": "system", "subtype": "init", "model": model, "cwd": os.getcwd(), "skills": [], "slash_commands": [], "plugins": [],
           "claude_code_version": "2.1.332", "apiKeySource": "none", "tools": tools, "mcp_servers": servers}}]
if native:
    text = open("contract.txt").read()
    passage = text.split("\n")[0][:25]
    call = {{"name": "Read", "input": {{"file_path": "contract.txt"}}}}
    result = text[:50]
else:
    url = json.load(open(val("--mcp-config")))["mcpServers"]["cortrix"]["env"]["CORTRIX_URL"]
    req = urllib.request.Request(url + "/api/v1/query", data=json.dumps(cell["first_call"]).encode(), method="POST",
                                 headers={{"Content-Type": "application/json"}})
    result = urllib.request.urlopen(req).read().decode()
    passage = json.loads(result)["data"]["results"][0]["content"][:25]
    call = {{"name": "mcp__cortrix__cortrix_query", "input": cell["first_call"]}}
events.append({{"type": "assistant", "message": {{"id": "m1", "model": model, "usage": usage,
                                                 "content": [{{"type": "tool_use", "id": "t1", **call}}]}}}})
events.append({{"type": "user", "message": {{"content": [{{"type": "tool_result", "tool_use_id": "t1", "content": result}}]}}}})
answer = json.dumps({{"spans": [{{"text": passage, "level": 5}}, {{"text": "invented text", "level": 4}}]}})
events.append({{"type": "assistant", "message": {{"id": "m2", "model": model, "usage": usage, "content": [{{"type": "text", "text": answer}}]}}}})
events.append({{"type": "result", "is_error": False, "result": answer, "usage": usage, "total_cost_usd": 0.01, "num_turns": 2,
               "permission_denials": [], "duration_ms": 10, "duration_api_ms": 5, "stop_reason": "end_turn"}})
for e in events:
    print(json.dumps(e), flush=True)
'''

CONTEXT = "The parties to this agreement are Alpha Corp and Beta LLC. Either party may terminate on a change of control. More text follows here."


class StubCortrix(BaseHTTPRequestHandler):
    posted = []
    namespaces = {}
    tasks = {}

    def log_message(self, *a):
        pass

    def reply(self, obj, status=200):
        out = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.path.startswith("/api/v1/namespaces/"):
            name = self.path.rsplit("/", 1)[1]
            return self.reply({"data": {"doc_count": self.namespaces.get(name, 0)}})
        if "/documents/tasks/" in self.path:
            return self.reply({"data": {"status": "completed", "document_id": "d1"}})
        self.reply({"data": {}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self.posted.append((self.path, body))
        if self.path == "/api/v1/namespaces":
            self.namespaces.setdefault(body["name"], 0)
            return self.reply({"data": {}}, 201)
        if self.path == "/api/v1/documents":
            self.namespaces[body["namespace"]] += 1
            return self.reply({"data": {"task_id": "t-" + body["namespace"]}}, 202)
        if self.path == "/api/v1/query":
            return self.reply({"data": {"results": [{"content": "Either party may terminate on a change of control.",
                                                     "parent_content": CONTEXT, "rerank_score": 0.9}]}})
        self.reply({}, 404)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        StubCortrix.posted, StubCortrix.namespaces = [], {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), StubCortrix)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        first = common.load_cells(1)[0]
        self.title, self.tag = first["title"], first["tag"]
        self.test_json = helpers.write_test_json(self.root / "test.json", self.title, CONTEXT, qas=[])
        self.claude = self.root / "claude"
        self.claude.write_text(STUB.format(python=sys.executable))
        self.claude.chmod(self.claude.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def synthetic_cells(self):
        cells = []
        for c in common.load_cells():
            if c["tag"] == self.tag:
                cat = c["category"]
                cells.append({**c, "contract_chars": len(CONTEXT),
                              "question": f'Highlight the parts (if any) of this contract related to "{cat}" that should be reviewed by a lawyer. Details: about {cat}',
                              "description": f"about {cat}"})
        return cells

    def test_ingest_one_contract(self):
        with mock.patch("ingest.time.sleep"), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                ingest.main(["--test-json", self.test_json, "--out-dir", str(self.root / "ingest"), "--base-url", self.base,
                             "--instances", "1", "--limit-cells", "6"])
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual([p for p, _ in StubCortrix.posted], ["/api/v1/namespaces", "/api/v1/documents"])
        doc = StubCortrix.posted[1][1]
        self.assertEqual((doc["namespace"], doc["content"], doc["metadata"]),
                         (self.tag, CONTEXT, {"tags": [self.tag], "cuad_title": self.title, "cuad_split": "test"}))
        self.assertEqual(StubCortrix.namespaces, {self.tag: 1})

    def test_ingest_select_by_cell(self):
        cells = common.load_cells()
        first, other = cells[0], next(c for c in cells if c["tag"] != cells[0]["tag"])
        self.assertEqual(ingest.select_tags(), sorted({c["tag"] for c in cells}))  # unchanged without the new option
        self.assertEqual(ingest.select_tags(limit_cells=6), [first["tag"]])
        self.assertEqual(ingest.select_tags(cell_ids=[other["qa_id"]]), [other["tag"]])
        self.assertEqual(ingest.select_tags(cell_ids=[other["qa_id"], other["qa_id"]]), [other["tag"]])
        self.assertEqual(ingest.select_tags(limit_cells=6, cell_ids=[other["qa_id"]]), sorted([first["tag"], other["tag"]]))
        with self.assertRaises(SystemExit):
            ingest.select_tags(cell_ids=["no such cell"])

    def test_ingest_cell_option_plans_that_contract(self):
        cell = next(c for c in common.load_cells() if c["tag"] == self.tag)
        plan = ingest.plan_for_shard(self.test_json, 1, 1, cell_ids=[cell["qa_id"]])
        self.assertEqual(plan, [(self.tag, self.title, CONTEXT)])

    def test_ingest_cell_option_reaches_the_command_line(self):
        cell = next(c for c in common.load_cells() if c["tag"] != self.tag)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(AssertionError):
            # the stub test.json holds only this test's contract, so planning another cell's contract must fail
            ingest.main(["--test-json", self.test_json, "--out-dir", str(self.root / "unused"), "--dry-run",
                         "--cell", cell["qa_id"]])
        own = next(c for c in common.load_cells() if c["tag"] == self.tag)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ingest.main(["--test-json", self.test_json, "--out-dir", str(self.root / "unused"), "--dry-run",
                         "--cell", own["qa_id"]])
        out = json.loads(buf.getvalue())
        self.assertEqual((out["contracts"], out["first_tag"]), (1, self.tag))

    def run_arm(self, arm):
        argv = ["--test-json", self.test_json, "--work-dir", str(self.root / "work"), "--arm", arm, "--model", "haiku",
                "--limit-cells", "1", "--base-url", self.base, "--claude", str(self.claude), "--mcp-command", sys.executable]
        with mock.patch.object(run_cell.sample_cells, "check", return_value=self.synthetic_cells()), mock.patch("builtins.print"):
            run_cell.main(argv)
        label = "native-haiku" if arm == "native" else "tuned-haiku"
        folders = sorted((self.root / "work" / "sessions" / label).iterdir())
        self.assertEqual(len(folders), 1)
        return folders[0]

    def test_native_arm_session(self):
        StubCortrix.namespaces[self.tag] = 1
        folder = self.run_arm("native")
        m = common.load_json(folder / "metrics.json")
        self.assertTrue(m["valid"], {k: v for k, v in m["isolation"].items() if not v["ok"]})
        self.assertEqual(sorted(p.name for p in (folder / "cwd").iterdir()), ["contract.txt"])
        pp = common.load_json(folder / "postprocess.json")
        self.assertEqual((pp["spans_returned"], pp["spans_exact"], pp["spans_dropped"]), (2, 1, 1))
        postprocess.assign_probabilities([folder])
        self.assertAlmostEqual(common.load_json(folder / "postprocess.json")["nbest"][0]["probability"], 0.90)

    def test_cortrix_arm_session_goes_through_the_recorder(self):
        StubCortrix.namespaces[self.tag] = 1
        folder = self.run_arm("cortrix")
        m = common.load_json(folder / "metrics.json")
        self.assertTrue(m["valid"], {k: v for k, v in m["isolation"].items() if not v["ok"]})
        self.assertTrue(m["first_call"]["ok"])
        self.assertTrue(m["relay_match"])
        self.assertEqual(m["recorded_query_count"], 1)
        self.assertNotIn(self.base, (folder / "mcp.json").read_text())  # the session talks to the recorder, not the server
        pp = common.load_json(folder / "postprocess.json")
        kept = [r for r in pp["detail"] if r["status"] == "kept"]
        self.assertEqual(kept[0]["rerank_score"], 0.9)  # the raw score came from the recorder's log
        self.assertEqual(StubCortrix.posted[-1][1]["query"], m["first_call"]["expected_input"]["query"])  # the server saw the fixed first call

    def test_missing_namespace_stops_before_any_session(self):
        with mock.patch.object(run_cell.sample_cells, "check", return_value=self.synthetic_cells()), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                run_cell.main(["--test-json", self.test_json, "--work-dir", str(self.root / "work"), "--arm", "cortrix", "--model", "haiku",
                               "--limit-cells", "1", "--base-url", self.base, "--claude", str(self.claude), "--mcp-command", sys.executable])
        self.assertIn("doc_count", str(cm.exception.code))
        self.assertFalse(any((self.root / "work" / "sessions" / "tuned-haiku").glob("*/*")))


if __name__ == "__main__":
    unittest.main()
