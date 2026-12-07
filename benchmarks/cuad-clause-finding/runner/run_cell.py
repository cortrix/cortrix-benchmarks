"""Run Claude Code sessions on cells of the CUAD clause-finding benchmark, one session per cell, then check isolation,
the first call and post-process each session.

Arms:
  cortrix   the agent sees only four read-only cortrix-mcp tools; --config tuned (default) or default selects the first call
  native    the agent sees only Read, Grep and Glob over one contract file (contract.txt, lines wrapped at 1,000 characters)

Every session starts a new Claude Code process in an empty working directory with built-in tools off (Cortrix arm), no
skills, plugins, slash commands, hooks, CLAUDE.md files or memory, and no persistence. Nothing is retried: a session that
is invalid is recorded and the batch stops.

A session costs model usage. `--dry-run` prints the exact command, the MCP configuration, the environment keys and the
prompt of each selected cell, starts nothing and contacts nothing.

Examples:
  python3 run_cell.py --test-json <data>/test.json --work-dir <work> --arm native --model sonnet --limit-cells 3 --dry-run
  python3 run_cell.py --test-json <data>/test.json --work-dir <work> --arm cortrix --config tuned --model haiku \\
      --base-url http://127.0.0.1:8080 --limit-cells 6
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import postprocess
import sample_cells
import session_metrics
from query_recorder import Recorder

ENV_KEYS = ("HOME", "LANG", "LC_ALL", "LC_CTYPE", "__CF_USER_TEXT_ENCODING")
RECORDER_PLACEHOLDER = "http://127.0.0.1:<recorder-port>"


def model_key_and_id(model: str) -> tuple[str, str]:
    """`sonnet`, `haiku`, `opus` map to the study's model ids; anything else is passed to Claude Code as it is."""
    if model in common.MODELS:
        return model, common.MODELS[model]
    return "".join(ch if ch.isalnum() or ch in "-._" else "_" for ch in model), model


def label_for(arm: str, config: str, model_key: str) -> str:
    return f"{'native' if arm == 'native' else config}-{model_key}"


def cell_slug(cell: dict) -> str:
    return f"test-{cell['tag']}-{common.category_hash(cell['category'])}"


def claude_command(arm: str, cell: dict, folder: Path, claude_bin: str) -> list[str]:
    base = [claude_bin, "--print", "--output-format", "stream-json", "--verbose",
            "--model", cell["model"], "--effort", cell["effort"], "--restricted", "--setting-sources", "",
            "--disable-slash-commands", "--settings", str(folder / "settings.json")]
    if arm == "native":
        tools = ",".join(common.NATIVE_TOOLS)
        tool_flags = ["--tools", tools, "--allowedTools", tools]
    else:
        allowed = ",".join(common.MCP_PREFIX + t for t in common.ALLOWED_TOOLS)
        denied = ",".join(common.MCP_PREFIX + t for t in common.OTHER_TOOLS)
        tool_flags = ["--tools", "", "--allowedTools", allowed, "--disallowedTools", denied]
    return base + tool_flags + ["--strict-mcp-config", "--mcp-config", str(folder / "mcp.json"), "--no-chrome",
                                "--permission-prompts", "none", "--no-session-persistence"]


def environment(folder: Path, claude_bin: str) -> dict:
    env = {k: os.environ[k] for k in ENV_KEYS if k in os.environ}
    claude_dir = str(Path(shutil.which(claude_bin) or claude_bin).resolve().parent)
    env.update(PATH=f"{claude_dir}:/usr/bin:/bin:/usr/sbin:/sbin", TMPDIR=str(folder / "tmp"),
               TMP=str(folder / "tmp"), TEMP=str(folder / "tmp"), CLAUDE_CODE_DISABLE_CLAUDE_MDS="1",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", MCP_TOOL_TIMEOUT=str(common.MCP_TOOL_TIMEOUT_MS), DISABLE_AUTOUPDATER="1")
    return env


def mcp_config(cell: dict, mcp_command: str, recorder_url: str) -> dict:
    env = {"CORTRIX_URL": recorder_url, "CORTRIX_NAMESPACE": cell["namespace"], "CORTRIX_MCP_TIMEOUT": str(common.MCP_TIMEOUT_SECONDS)}
    return {"mcpServers": {"cortrix": {"command": mcp_command, "args": [], "env": env}}}


def settings() -> dict:
    return {"disableAllHooks": True, "enabledPlugins": {p: False for p in common.BUILTIN_PLUGINS}, "autoMemoryEnabled": False}


def build_cells(args) -> list[dict]:
    """The selected cells, with prompts and first calls, from the verified sample."""
    mk, model_id = model_key_and_id(args.model)
    cells = sample_cells.check(args.test_json)
    if args.cell:
        cells = [c for c in cells if c["qa_id"] in set(args.cell)]
        missing = set(args.cell) - {c["qa_id"] for c in cells}
        if missing:
            raise SystemExit(f"unknown cell(s): {sorted(missing)}")
    elif args.limit_cells:
        keep = {c["qa_id"] for c in common.load_cells(args.limit_cells)}
        cells = [c for c in cells if c["qa_id"] in keep]
    out = []
    for c in cells:
        if args.arm == "native":
            prompt, call = common.native_prompt(c), None
        else:
            prompt, call = common.cortrix_prompt(c, args.config)
        out.append({**c, "arm": args.arm, "config": None if args.arm == "native" else args.config, "namespace": c["tag"],
                    "first_call": call, "prompt": prompt, "model_key": mk, "model": model_id, "effort": args.effort,
                    "client_version": args.expect_client_version, "timeout_seconds": common.TIMEOUT_SECONDS})
    return out


def instance_url(cell: dict, base_urls: list[str], universe_tags: list[str]) -> str:
    return base_urls[common.instance_index(cell["tag"], universe_tags, len(base_urls))].rstrip("/")


def server_get(base: str, path: str, api_key: str | None):
    req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, json.loads(r.read())


def namespace_ready(base: str, namespace: str, api_key: str | None) -> tuple[bool, object]:
    """The cell's namespace exists on the instance and holds exactly one document."""
    status, body = server_get(base, f"/api/v1/namespaces/{namespace}", api_key)
    body = body.get("data", body)
    return status == 200 and body.get("doc_count") == 1, body.get("doc_count")


def check_client(claude_bin: str, expected: str, allow_mismatch: bool) -> str:
    out = subprocess.run([claude_bin, "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
    if out.split()[:1] != [expected] and not allow_mismatch:
        raise SystemExit(f"client is {out!r}, the study used {expected}; pass --allow-client-version-mismatch to run anyway")
    return out


def make_folder(folder: Path) -> None:
    folder.mkdir(mode=0o700, parents=True)
    (folder / "tmp").mkdir(mode=0o700)
    (folder / "cwd").mkdir(mode=0o700)  # the session's working directory stays empty (native arm: only the contract)


def write_session_files(cell: dict, folder: Path, test_json: str, mcp_command: str, recorder_url: str | None) -> None:
    common.save_json(folder / "settings.json", settings())
    if cell["arm"] == "native":
        common.save_json(folder / "mcp.json", {"mcpServers": {}})
        (folder / "cwd" / "contract.txt").write_text(common.wrap(postprocess.contract_text(test_json, cell["title"])))
        env = None
    else:
        conf = mcp_config(cell, mcp_command, recorder_url)
        common.save_json(folder / "mcp.json", conf)
        env = conf["mcpServers"]["cortrix"]["env"]
    (folder / "prompt.txt").write_text(cell["prompt"])
    keep = ("qa_id", "title", "tag", "category", "namespace", "first_call", "arm", "config", "model_key", "model", "effort",
            "client_version", "timeout_seconds", "contract_chars")
    common.save_json(folder / "cell.json", {k: cell[k] for k in keep} | {"mcp_env": env})  # never gold


def run_session(cell: dict, folder: Path, claude_bin: str) -> dict:
    assert not (folder / "started.json").exists(), "no in-cell retry"
    cmd = claude_command(cell["arm"], cell, folder, claude_bin)
    cwd = folder / "cwd"
    env = environment(folder, claude_bin)
    common.save_json(folder / "started.json", {
        "started_at_ns": time.time_ns(), "command": cmd, "MCP_TOOL_TIMEOUT_ms": common.MCP_TOOL_TIMEOUT_MS,
        "env_keys": sorted(env), "client_sha256": common.sha256_file(shutil.which(claude_bin) or claude_bin)})
    start = time.monotonic()
    p = None
    result = {"id": folder.name, "model": cell["model"], "effort": cell["effort"]}
    try:
        with (folder / "stdout.jsonl").open("xb") as out, (folder / "stderr.txt").open("xb") as err:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=out, stderr=err, cwd=cwd, env=env, start_new_session=True)
            try:
                p.communicate((folder / "prompt.txt").read_bytes(), timeout=cell["timeout_seconds"])
                result.update(status="completed" if p.returncode == 0 else "client_failed", exit_code=p.returncode)
            except subprocess.TimeoutExpired:
                result["status"] = "timeout"
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
        result.update(wall_seconds=time.monotonic() - start, finished_at_ns=time.time_ns())
        common.save_json(folder / "result.json", result)
    finally:
        if p is not None and p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    return result


def dry_run(cells: list[dict], args, claude_bin: str) -> None:
    for cell in cells:
        folder = Path(args.work_dir) / "sessions" / label_for(args.arm, args.config, cell["model_key"]) / cell_slug(cell)
        env = environment(folder, claude_bin)
        print("=" * 100)
        print(f"cell: {cell['qa_id']}")
        print(f"session folder: {folder}")
        print("command:")
        print("  " + " ".join(json.dumps(x) if (x == "" or " " in x) else x for x in claude_command(args.arm, cell, folder, claude_bin)))
        if args.arm == "cortrix":
            print("mcp.json:")
            print(json.dumps(mcp_config(cell, args.mcp_command, RECORDER_PLACEHOLDER), indent=2))
        else:
            print("mcp.json: " + json.dumps({"mcpServers": {}}))
            print("cwd contents: contract.txt (the contract, lines wrapped at 1,000 characters)")
        print("settings.json:")
        print(json.dumps(settings(), indent=2))
        print("environment: " + json.dumps({k: ("<from your environment>" if k in ENV_KEYS else v) for k, v in sorted(env.items())}))
        print("stdin (prompt):")
        print(cell["prompt"])
    print(f"dry run: {len(cells)} session(s) would run; nothing was started")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-json", required=True, help="CUAD test.json from prepare_data.py")
    ap.add_argument("--work-dir", required=True, help="outside any directory that holds AGENTS.md, CLAUDE.md or .claude (home included)")
    ap.add_argument("--arm", choices=["cortrix", "native"], required=True)
    ap.add_argument("--config", choices=common.CONFIGS, default="tuned", help="Cortrix arm first call (default: tuned = configuration A)")
    ap.add_argument("--model", required=True, help="sonnet, haiku, opus, or any model id Claude Code accepts")
    ap.add_argument("--effort", default=common.EFFORT)
    ap.add_argument("--base-url", action="append", help="Cortrix instance; repeat once per instance, in shard order (default http://127.0.0.1:8080)")
    ap.add_argument("--api-key", default=os.environ.get("CORTRIX_API_KEY"), help="Cortrix bearer token, if the server needs one")
    ap.add_argument("--claude", default="claude", help="Claude Code binary")
    ap.add_argument("--mcp-command", default="cortrix-mcp", help="cortrix-mcp console script")
    ap.add_argument("--expect-client-version", default=common.CLIENT_VERSION)
    ap.add_argument("--allow-client-version-mismatch", action="store_true")
    ap.add_argument("--cell", action="append", help="qa_id of one cell (repeatable)")
    ap.add_argument("--limit-cells", type=int, help="the first N cells of cells/test840.json (a bounded rerun)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    args.base_url = args.base_url or ["http://127.0.0.1:8080"]
    cells = build_cells(args)
    claude_bin = args.claude
    if not args.dry_run:
        claude_bin = shutil.which(args.claude) or sys.exit(f"Claude Code binary not found: {args.claude}")
        if args.arm == "cortrix":  # the session's PATH is restricted, so give cortrix-mcp as an absolute path
            args.mcp_command = shutil.which(args.mcp_command) or sys.exit(f"cortrix-mcp not found: {args.mcp_command}")
    if args.dry_run:
        dry_run(cells, args, claude_bin)
        return
    universe = sorted({c["tag"] for c in common.load_cells(args.limit_cells)})  # the contracts ingest.py spread over the instances
    print("client:", check_client(claude_bin, args.expect_client_version, args.allow_client_version_mismatch))
    root = Path(args.work_dir) / "sessions"
    done = 0
    for cell in cells:
        label = label_for(args.arm, args.config, cell["model_key"])
        folder = root / label / cell_slug(cell)
        if folder.exists():
            print(f"skip {label}/{folder.name}: exists (no retries)")
            continue
        make_folder(folder)
        recorder_ctx, recorder_url = None, None
        if args.arm == "cortrix":
            base = instance_url(cell, args.base_url, universe)
            ready, count = namespace_ready(base, cell["namespace"], args.api_key)
            if not ready:
                shutil.rmtree(folder)
                raise SystemExit(f"namespace {cell['namespace']} on {base} has doc_count {count}, expected 1; run ingest.py first")
            recorder_ctx = Recorder(base, folder / "queries.jsonl", args.api_key)
            recorder_url = recorder_ctx.__enter__()
        try:
            write_session_files(cell, folder, args.test_json, args.mcp_command, recorder_url)
            result = run_session(cell, folder, claude_bin)
        finally:
            if recorder_ctx is not None:
                recorder_ctx.__exit__(None, None, None)
        m = session_metrics.metrics(folder, None if args.allow_client_version_mismatch else args.expect_client_version)
        pp = postprocess.process(folder, args.test_json) if result["status"] == "completed" else None
        print(json.dumps({"session": f"{label}/{folder.name}", "valid": m["valid"], "queries": m.get("query_count"),
                          "wall_seconds": round(m["wall_seconds"] or 0, 1),
                          "spans": None if pp is None else [pp["spans_returned"], pp["spans_exact"], pp["spans_normalized"], pp["spans_dropped"]]}))
        done += 1
        if not m["valid"]:
            print(f"STOP: invalid session {folder.name}; see {folder / 'metrics.json'}", file=sys.stderr)
            sys.exit(1)
    print(f"{done} session(s) run; score them with score.py")


if __name__ == "__main__":
    main()
