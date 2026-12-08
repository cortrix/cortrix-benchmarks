import argparse
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import common
import run_cell
import session_metrics

CELL = {"title": "Example Co - Services Agreement", "tag": "cuad-0123456789ab", "category": "Parties",
        "question": 'Highlight the parts (if any) of this contract related to "Parties" that should be reviewed by a lawyer. Details: The parties',
        "description": "The parties", "qa_id": "Example Co - Services Agreement__Parties", "contract_chars": 1234}


def full_cell(arm, config="tuned", model="sonnet"):
    mk, mid = run_cell.model_key_and_id(model)
    if arm == "native":
        prompt, call = common.native_prompt(CELL), None
    else:
        prompt, call = common.cortrix_prompt(CELL, config)
    return {**CELL, "arm": arm, "config": None if arm == "native" else config, "namespace": CELL["tag"], "first_call": call,
            "prompt": prompt, "model_key": mk, "model": mid, "effort": "high", "client_version": common.CLIENT_VERSION,
            "timeout_seconds": 900}


def make_session(root: Path, arm: str, config="tuned", tools_in_init=None, extra_tool=None, namespace_tool_calls=True):
    """A finished session folder with fabricated stream-json output, as a Claude Code session would leave it."""
    cell = full_cell(arm, config)
    folder = root / "s"
    run_cell.make_folder(folder)
    run_cell.write_session_files(cell, folder, helpers.write_test_json(root / "test.json", CELL["title"]), "cortrix-mcp", "http://127.0.0.1:9999")
    cmd = run_cell.claude_command(arm, cell, folder, "claude")
    common.save_json(folder / "started.json", {"command": cmd, "env_keys": sorted(run_cell.environment(folder, "claude"))})
    common.save_json(folder / "result.json", {"status": "completed", "wall_seconds": 12.5})
    (folder / "stderr.txt").write_text("")
    usage = {"input_tokens": 6, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 50, "output_tokens": 20}
    init = {"type": "system", "subtype": "init", "model": cell["model"], "cwd": str(folder / "cwd"), "skills": [], "slash_commands": [],
            "plugins": [], "claude_code_version": common.CLIENT_VERSION, "apiKeySource": "none",
            "tools": tools_in_init if tools_in_init is not None else (session_metrics.EXPECTED_TOOLS if arm == "cortrix" else common.NATIVE_TOOLS),
            "mcp_servers": [{"name": "cortrix", "status": "connected"}] if arm == "cortrix" else []}
    events = [init]
    tool = common.MCP_PREFIX + "cortrix_query" if arm == "cortrix" else "Read"
    tool_input = cell["first_call"] if arm == "cortrix" else {"file_path": "contract.txt"}
    events.append({"type": "assistant", "message": {"id": "m1", "model": cell["model"], "usage": usage,
                                                    "content": [{"type": "tool_use", "id": "t1", "name": tool, "input": tool_input}]}})
    events.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": json.dumps({"data": {"results": []}})}]}})
    if extra_tool:
        events.append({"type": "assistant", "message": {"id": "m1b", "model": cell["model"], "usage": usage,
                                                        "content": [{"type": "tool_use", "id": "t2", "name": extra_tool, "input": {}}]}})
        events.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "ok"}]}})
    events.append({"type": "assistant", "message": {"id": "m2", "model": cell["model"], "usage": usage, "content": [{"type": "text", "text": "{}"}]}})
    events.append({"type": "result", "is_error": False, "result": '{"spans": []}', "usage": usage, "total_cost_usd": 0.05, "num_turns": 2,
                   "permission_denials": [], "duration_ms": 1000, "duration_api_ms": 800, "stop_reason": "end_turn"})
    (folder / "stdout.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
    if arm == "cortrix":
        row = {"target": "/api/v1/query", "method": "POST", "status": 200, "elapsed_seconds": 0.2, "response_body": "{}",
               "request_body": json.dumps({"query": cell["first_call"]["query"]})}
        (folder / "queries.jsonl").write_text(json.dumps(row) + "\n")
    return folder


class SessionMetricsTests(unittest.TestCase):
    def test_valid_cortrix_and_native_sessions(self):
        for arm in ("cortrix", "native"):
            with tempfile.TemporaryDirectory() as tmp:
                m = session_metrics.metrics(make_session(Path(tmp), arm))
                self.assertTrue(m["valid"], {k: v for k, v in m["isolation"].items() if not v["ok"]})
                self.assertEqual((m["input_tokens"], m["cache_read_tokens"], m["cache_write_tokens"], m["output_tokens"]), (6, 100, 50, 20))
                self.assertEqual(m["wall_seconds"], 12.5)
                if arm == "cortrix":
                    self.assertTrue(m["first_call"]["ok"])
                    self.assertTrue(m["relay_match"])
                    self.assertEqual(m["query_count"], 1)
                    self.assertEqual(m["later_query_compliance"], {"later_queries": 0, "kept_config": 0})

    def test_a_builtin_tool_call_invalidates_the_cortrix_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = session_metrics.metrics(make_session(Path(tmp), "cortrix", extra_tool="Bash"))
            self.assertFalse(m["valid"])
            self.assertFalse(m["isolation"]["no_builtin_tool_calls"]["ok"])

    def test_wrong_tool_table_invalidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = session_metrics.metrics(make_session(Path(tmp), "native", tools_in_init=["Read", "Grep", "Glob", "Bash"]))
            self.assertFalse(m["valid"])
            self.assertFalse(m["isolation"]["tools_exactly_native"]["ok"])

    def test_client_version_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = make_session(Path(tmp), "native")
            self.assertTrue(session_metrics.metrics(folder, None)["valid"])
            self.assertFalse(session_metrics.metrics(folder, "9.9.9")["valid"])

    def test_refused_request_invalidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = make_session(Path(tmp), "cortrix")
            with open(folder / "queries.jsonl", "a") as f:
                f.write(json.dumps({"target": "/api/v1/documents", "method": "POST", "status": 403, "refused": True}) + "\n")
            self.assertFalse(session_metrics.metrics(folder)["valid"])


class CommandTests(unittest.TestCase):
    def test_cortrix_command_and_environment(self):
        cell, folder = full_cell("cortrix"), Path("/work/sessions/tuned-sonnet/x")
        cmd = run_cell.claude_command("cortrix", cell, folder, "claude")
        self.assertEqual(cmd[:2], ["claude", "--print"])
        pairs = dict(zip(cmd, cmd[1:]))
        self.assertEqual(pairs["--tools"], "")
        self.assertEqual(pairs["--setting-sources"], "")
        self.assertEqual(pairs["--effort"], "high")
        self.assertEqual(pairs["--model"], "claude-sonnet-5-5")
        self.assertEqual(pairs["--allowedTools"].split(","), [common.MCP_PREFIX + t for t in common.ALLOWED_TOOLS])
        self.assertEqual(len(pairs["--disallowedTools"].split(",")), len(common.OTHER_TOOLS))
        for flag in ("--restricted", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--no-chrome"):
            self.assertIn(flag, cmd)
        env = run_cell.environment(folder, "claude")
        for key in ("CLAUDE_CODE_DISABLE_CLAUDE_MDS", "CLAUDE_CODE_DISABLE_AUTO_MEMORY", "DISABLE_AUTOUPDATER"):
            self.assertEqual(env[key], "1")
        self.assertEqual(env["MCP_TOOL_TIMEOUT"], "60000")
        self.assertFalse(any("KEY" in k or "TOKEN" in k for k in env), "no credential variable is passed on")

    def test_native_command(self):
        cmd = run_cell.claude_command("native", full_cell("native"), Path("/w/x"), "claude")
        pairs = dict(zip(cmd, cmd[1:]))
        self.assertEqual(pairs["--tools"], "Glob,Grep,Read")
        self.assertNotIn("--disallowedTools", cmd)

    def test_model_ids(self):
        self.assertEqual(run_cell.model_key_and_id("opus"), ("opus", "claude-opus-5-5"))
        self.assertEqual(run_cell.model_key_and_id("some/other-model"), ("some_other-model", "some/other-model"))

    def test_mcp_config_has_no_secret_and_points_at_the_recorder(self):
        conf = run_cell.mcp_config(full_cell("cortrix"), "/usr/bin/cortrix-mcp", "http://127.0.0.1:5555")
        self.assertEqual(conf["mcpServers"]["cortrix"]["env"], {"CORTRIX_URL": "http://127.0.0.1:5555", "CORTRIX_NAMESPACE": CELL["tag"],
                                                                 "CORTRIX_MCP_TIMEOUT": "120"})

    def test_dry_run_starts_nothing(self):
        args = argparse.Namespace(arm="cortrix", config="tuned", work_dir="/work", mcp_command="cortrix-mcp")
        out = io.StringIO()
        boom = mock.Mock(side_effect=AssertionError("dry run must not start a process or open a connection"))
        with mock.patch.object(subprocess, "Popen", boom), mock.patch.object(subprocess, "run", boom), \
                mock.patch("urllib.request.urlopen", boom), contextlib.redirect_stdout(out):
            run_cell.dry_run([full_cell("cortrix")], args, "claude")
        text = out.getvalue()
        self.assertIn("--tools \"\"", text)
        self.assertIn("http://127.0.0.1:<recorder-port>", text)
        self.assertIn("cortrix_query(query=\"Parties\"", text)
        self.assertIn("nothing was started", text)


if __name__ == "__main__":
    unittest.main()
