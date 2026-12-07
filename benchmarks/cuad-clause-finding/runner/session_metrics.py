"""Observations of one Claude Code session from its stream-json events: isolation self-check, first-call check, query
counts, duration, tokens and cost. A session is valid only when every isolation check passes.

Both arms are covered. The Cortrix arm also reads queries.jsonl, the recording proxy's log (query_recorder.py).
The checks come from the `init` event of the session, not from what the command line asked for. The init event does not
expose CLAUDE.md files or memory, so their absence rests on the environment variables, `--setting-sources ""`,
`--restricted` and `autoMemoryEnabled=false` that run_cell.py sets, and on the first-turn context size recorded here.
Standard library only.
"""
from __future__ import annotations

import collections
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

QUERY = common.MCP_PREFIX + "cortrix_query"
EXPECTED_TOOLS = sorted(common.MCP_PREFIX + t for t in common.ALLOWED_TOOLS)
CHANNEL = re.compile(r"recorder failed|ConnectError|ConnectTimeout|ReadTimeout|All connection attempts failed|Connection refused|"
                     r"Connection reset|Server disconnected", re.I)
RATE_LIMIT = re.compile(r"hit your limit|usage limit|rate.limit exceeded|rate_limit_error|out of extra usage|limit reached", re.I)


def result_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return "" if content is None else str(content)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def read_events(path):
    events, bad = [], []
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        try:
            events.append((n, json.loads(line)))
        except ValueError:
            bad.append(n)
    return events, bad


def tool_rows(events) -> list[dict]:
    calls, outputs, order = {}, {}, []
    for n, e in events:
        if e.get("type") == "assistant":
            for b in e.get("message", {}).get("content", []):
                if b.get("type") == "tool_use":
                    calls[b["id"]] = {"line": n, **b}
                    order.append(b["id"])
        if e.get("type") == "user":
            content = e.get("message", {}).get("content", [])
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_result":
                    outputs[b["tool_use_id"]] = {"line": n, **b}
    rows = []
    for cid in order:
        out = outputs.get(cid, {})
        text = result_text(out.get("content"))
        rows.append({"id": cid, "name": calls[cid]["name"], "line": calls[cid]["line"], "input": calls[cid].get("input", {}),
                     "is_error": bool(out.get("is_error")), "result_text": text, "result_sha256": sha256(text),
                     "result_bytes": len(text.encode())})
    return rows


def ancestors_with_instruction_files(path) -> list[str]:
    found = []
    for d in [Path(path), *Path(path).parents]:
        for name in ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", ".claude"):
            if (d / name).exists():
                found.append(str(d / name))
    return found


def result_data_sha256(text: str):
    """Hash of the response's `data` only. Top-level `meta` carries a per-call trace id and session id, so the hash of the
    raw text differs between any two sessions even when they read the same passages."""
    try:
        data = json.loads(text).get("data")
    except (ValueError, AttributeError):
        return None
    return None if data is None else sha256(json.dumps(data, sort_keys=True, ensure_ascii=False))


def first_call_check(cell: dict, rows: list[dict]) -> dict:
    first = rows[0] if rows else None
    want = cell["first_call"]
    ok = bool(first) and first["name"] == QUERY and first["input"] == want and not first["is_error"]
    later = [r for r in rows[1:] if r["name"] == QUERY]
    scope_ok = all(r["input"].get("namespaces") == want["namespaces"] for r in later)
    return {"ok": ok, "first_tool": first["name"] if first else None, "first_input": first["input"] if first else None,
            "expected_input": want, "first_result_sha256": first["result_sha256"] if first else None,
            "first_result_bytes": first["result_bytes"] if first else None,
            "first_result_data_sha256": result_data_sha256(first["result_text"]) if first else None,
            "later_query_count": len(later), "later_queries_same_scope": scope_ok}


def later_query_compliance(cell: dict, rows: list[dict]) -> dict:
    """Share of later cortrix_query calls that kept the configured rerank, parent_expand_top_k and parent_max_bytes
    (tuned configuration). Measured after the fact from the session's own tool calls; it is not enforced."""
    want = {k: v for k, v in cell["first_call"].items() if k in ("rerank", "parent_expand_top_k", "parent_max_bytes")}
    later = [r for r in rows if r["name"] == QUERY][1:]
    kept = sum(all(r["input"].get(k, True if k == "rerank" else None) == v for k, v in want.items()) for r in later)
    return {"later_queries": len(later), "kept_config": kept}


def _common_checks(i: dict, cell: dict, folder: Path, assistants_models: set, terminal: dict, expected_client: str, started: dict):
    cmd = started["command"]

    def flag_value(flag):
        return cmd[cmd.index(flag) + 1] if flag in cmd and cmd.index(flag) + 1 < len(cmd) else None
    flags = {"--strict-mcp-config": "--strict-mcp-config" in cmd, "--setting-sources": flag_value("--setting-sources") == "",
             "--restricted": "--restricted" in cmd, "--disable-slash-commands": "--disable-slash-commands" in cmd,
             "--no-session-persistence": "--no-session-persistence" in cmd}
    return flags, {
        "init_model": (i.get("model") == cell["model"], i.get("model")),
        "assistant_models": (sorted(assistants_models) == [cell["model"]], sorted(assistants_models)),
        "no_skills_slash_commands_plugins": (not i.get("skills") and not i.get("slash_commands") and not i.get("plugins"),
                                             {k: i.get(k) for k in ("skills", "slash_commands", "plugins")}),
        "client_version": (expected_client is None or i.get("claude_code_version") == expected_client, i.get("claude_code_version")),
        "no_instruction_files_above_cwd": (not ancestors_with_instruction_files(folder / "cwd"),
                                           ancestors_with_instruction_files(folder / "cwd")),
        "no_permission_denials": (not terminal.get("permission_denials"), terminal.get("permission_denials")),
        # Recorded, never a gate: the study logged in with a subscription (apiKeySource "none"); an API key is fine here.
        "api_key_source_recorded": (True, i.get("apiKeySource")),
    }


def isolation_cortrix(cell, folder: Path, init, assistants_models, terminal, first_context, expected_client):
    i = init[-1] if init else {}
    started = json.loads((folder / "started.json").read_text())
    flags, checks = _common_checks(i, cell, folder, assistants_models, terminal, expected_client, started)
    cmd = started["command"]
    flags["--tools"] = cmd[cmd.index("--tools") + 1] == "" if "--tools" in cmd else False
    servers = {s.get("name"): s.get("status") for s in i.get("mcp_servers", [])}
    mcp_conf = json.loads((folder / "mcp.json").read_text())["mcpServers"]
    env_keys = set(started.get("env_keys", []))
    checks.update({
        "tools_exactly_allowed_mcp": (sorted(i.get("tools", [])) == EXPECTED_TOOLS, sorted(i.get("tools", []))),
        "mcp_cortrix_connected": (servers == {"cortrix": "connected"}, servers),
        "cwd_is_empty_cell_dir": (i.get("cwd") is not None and Path(i["cwd"]).resolve() == (folder / "cwd").resolve()
                                  and not any((folder / "cwd").iterdir()), i.get("cwd")),
        "isolation_flags": (all(flags.values()), flags),
        "mcp_config_exact": (list(mcp_conf) == ["cortrix"] and mcp_conf["cortrix"]["env"] == cell["mcp_env"], list(mcp_conf)),
        "env_whitelist": ({"CLAUDE_CODE_DISABLE_CLAUDE_MDS", "CLAUDE_CODE_DISABLE_AUTO_MEMORY", "DISABLE_AUTOUPDATER"} <= env_keys,
                          sorted(env_keys)),
    })
    return {k: {"ok": bool(ok), "observed": obs} for k, (ok, obs) in checks.items()} | {
        "_first_turn_context_tokens": {"ok": True, "observed": first_context}}


def isolation_native(cell, folder: Path, init, assistants_models, terminal, first_context, expected_client, rows):
    i = init[-1] if init else {}
    started = json.loads((folder / "started.json").read_text())
    flags, checks = _common_checks(i, cell, folder, assistants_models, terminal, expected_client, started)
    cwd = (folder / "cwd").resolve()

    def inside(r):
        path = (r["input"] or {}).get("file_path") or (r["input"] or {}).get("path")
        return not path or (cwd / path).resolve().is_relative_to(cwd)

    cmd = started["command"]
    flags["--tools"] = cmd[cmd.index("--tools") + 1] == ",".join(common.NATIVE_TOOLS) if "--tools" in cmd else False
    checks.update({
        "tools_exactly_native": (sorted(i.get("tools", [])) == common.NATIVE_TOOLS, sorted(i.get("tools", []))),
        "no_mcp_servers": (i.get("mcp_servers") == [], i.get("mcp_servers")),
        "cwd_is_cell_dir": (i.get("cwd") is not None and Path(i["cwd"]).resolve() == cwd, i.get("cwd")),
        "cwd_holds_only_contract": (sorted(p.name for p in cwd.iterdir()) == ["contract.txt"], sorted(p.name for p in cwd.iterdir())),
        "isolation_flags": (all(flags.values()), flags),
        "only_native_tools_called": (all(r["name"] in common.NATIVE_TOOLS for r in rows), sorted({r["name"] for r in rows})),
        "paths_inside_cwd": (all(inside(r) for r in rows), [r["input"] for r in rows if not inside(r)]),
    })
    return {k: {"ok": bool(ok), "observed": obs} for k, (ok, obs) in checks.items()} | {
        "_first_turn_context_tokens": {"ok": True, "observed": first_context}}


def query_latency(recorder_rows: list[dict], q_calls: list[dict]) -> dict:
    elapsed = [round(r["elapsed_seconds"] * 1000) for r in recorder_rows if r["target"].endswith("/query") and r["method"] == "POST"
               and r.get("elapsed_seconds") is not None]
    timeouts = sum("CX_ERR_MCP_BACKEND_TIMEOUT" in r["result_text"] for r in q_calls)
    return {"relay_ms": elapsed, "relay_ms_max": max(elapsed) if elapsed else None, "mcp_timeouts": timeouts}


def metrics(folder, expected_client: str | None = common.CLIENT_VERSION) -> dict:
    f = Path(folder)
    cell, result = common.load_json(f / "cell.json"), common.load_json(f / "result.json")
    native = cell["arm"] == "native"
    events, bad = read_events(f / "stdout.jsonl")
    init = [e for _, e in events if e.get("type") == "system" and e.get("subtype") == "init"]
    final = [e for _, e in events if e.get("type") == "result"]
    terminal = final[-1] if final else {}
    answer = terminal.get("result", "") or ""
    (f / "answer.txt").write_text(answer)
    usage = terminal.get("usage", {})
    msgs = {}
    for _, e in events:
        if e.get("type") == "assistant" and e.get("message", {}).get("id"):
            msgs[e["message"]["id"]] = e["message"]
    contexts = [(m.get("usage") or {}).get("input_tokens", 0) + (m.get("usage") or {}).get("cache_read_input_tokens", 0)
                + (m.get("usage") or {}).get("cache_creation_input_tokens", 0) for m in msgs.values()]
    rows = tool_rows(events)
    by_tool = collections.Counter(r["name"] for r in rows)
    models = {m.get("model") for m in msgs.values()} - {None}
    err_text = "\n".join(str(e.get("error", "")) + str(e.get("result", "")) for e in final)
    stderr = (f / "stderr.txt").read_text()
    rate_block = bool(RATE_LIMIT.search(err_text + stderr))
    data = {"id": f.name, "arm": cell["arm"], "config": cell.get("config"), "qa_id": cell["qa_id"], "model": cell["model"],
            "effort": cell["effort"], "status": result["status"]}
    if native:
        iso = isolation_native(cell, f, init, models, terminal, contexts[0] if contexts else None, expected_client, rows)
        iso_ok = bool(init) and all(v["ok"] for v in iso.values())
        reads = [r["input"] for r in rows if r["name"] == "Read"]
        valid = (result["status"] == "completed" and bool(final) and not terminal.get("is_error", True) and bool(answer)
                 and not rate_block and not bad and iso_ok)
        data.update({"tool_calls": {t: sum(r["name"] == t for r in rows) for t in common.NATIVE_TOOLS}, "reads": reads,
                     "read_whole_file": any(not (x or {}).get("limit") and not (x or {}).get("offset") for x in reads),
                     "contract_chars": cell["contract_chars"]})
    else:
        first = first_call_check(cell, rows)
        iso = isolation_cortrix(cell, f, init, models, terminal, contexts[0] if contexts else None, expected_client)
        no_builtin = all(r["name"].startswith(common.MCP_PREFIX) for r in rows)
        iso["no_builtin_tool_calls"] = {"ok": no_builtin, "observed": sorted(by_tool)}
        iso_ok = bool(init) and all(v["ok"] for v in iso.values())
        recorder_rows = [json.loads(x) for x in (f / "queries.jsonl").read_text().splitlines() if x.strip()] if (f / "queries.jsonl").exists() else []
        recorder_queries = [r for r in recorder_rows if r["target"].endswith("/query") and r["method"] == "POST"]
        refused = [r for r in recorder_rows if r.get("refused")]
        tool_errors = "\n".join(r["result_text"][:600] for r in rows if r["is_error"])
        channel_fault = bool(CHANNEL.search(tool_errors)) or any(r.get("channel_fault") for r in recorder_rows)
        q_calls = [r for r in rows if r["name"] == QUERY]
        relay_match = (len(recorder_queries) == len(q_calls)
                       and all(json.loads(rq["request_body"]).get("query") == c["input"].get("query") for rq, c in zip(recorder_queries, q_calls)))
        valid = (result["status"] == "completed" and bool(final) and not terminal.get("is_error", True) and bool(answer)
                 and not rate_block and not channel_fault and not bad and not refused and iso_ok)
        data.update({"first_call": first, "query_count": len(q_calls), "tool_calls": dict(by_tool),
                     "recorded_query_count": len(recorder_queries), "relay_match": relay_match, "refused_requests": len(refused),
                     "channel_fault": channel_fault, "query_latency": query_latency(recorder_rows, q_calls),
                     "first_turn_context": contexts[0] if contexts else None, "last_turn_context": contexts[-1] if contexts else None})
        if cell.get("config") == "tuned":
            data["later_query_compliance"] = later_query_compliance(cell, rows)
    data.update({"valid": valid, "isolation_ok": iso_ok, "isolation": iso, "rate_limit_blocked": rate_block,
                 "wall_seconds": result.get("wall_seconds"), "duration_ms": terminal.get("duration_ms"),
                 "duration_api_ms": terminal.get("duration_api_ms"), "api_turns": len(msgs),
                 "result_event_num_turns": terminal.get("num_turns"), "input_tokens": usage.get("input_tokens"),
                 "output_tokens": usage.get("output_tokens"), "cache_read_tokens": usage.get("cache_read_input_tokens"),
                 "cache_write_tokens": usage.get("cache_creation_input_tokens"), "cost_usd": terminal.get("total_cost_usd"),
                 "parse_error_lines": bad, "stop_reason": terminal.get("stop_reason"), "is_error": terminal.get("is_error"),
                 "client_version": init[-1].get("claude_code_version") if init else None})
    common.save_json(f / "metrics.json", data)
    common.save_json(f / "tool-calls.json", [{k: v for k, v in r.items() if k != "result_text"} for r in rows])
    return data


if __name__ == "__main__":
    for folder in sys.argv[1:]:
        m = metrics(folder)
        print(json.dumps({k: m.get(k) for k in ("id", "valid", "isolation_ok", "query_count", "api_turns", "wall_seconds")}))
