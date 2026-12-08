"""Constants and helpers shared by the CUAD clause-finding runner scripts.

Everything that decides a result lives here or in postprocess.py: the prompt files, the first-call arguments of each
configuration, the confidence-to-probability mapping, and the pinned identities of the upstream CUAD files.
Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

RUNNER_DIR = Path(__file__).resolve().parent
BENCH_DIR = RUNNER_DIR.parent
PROMPTS_DIR = BENCH_DIR / "prompts"
CELLS_FILE = BENCH_DIR / "cells" / "test840.json"

# --- Upstream identities (The Atticus Project, CUAD v1) ----------------------------------------------------------------
CUAD_REPOSITORY = "https://github.com/TheAtticusProject/cuad"
CUAD_COMMIT = "67faa0e6023b04fcaae6cc09497ab00e5d63a2a2"
DATA_ZIP_BYTES = 18_309_308
DATA_ZIP_SHA256 = "f8161d18bea4e9c05e78fa6dda61c19c846fb8087ea969c172753bc2f45b999a"
TEST_JSON_BYTES = 7_378_232
TEST_JSON_SHA256 = "007b6a40b0c65247f881627375c3d2e9b6aeeb5dfa89957494feed0765a1a073"
EVALUATE_PY_BYTES = 7_132
EVALUATE_PY_SHA256 = "5c56ac9fc82fe56ef77616a1dffba0707e4366ba916f7ab5d3e4434013d0a624"
CATEGORY_DESCRIPTIONS_BYTES = 8_987
CATEGORY_DESCRIPTIONS_SHA256 = "7499950ee04d2ed2841c0f8ec2ef96b91be039bc2ea3c4edcc36334a465b1f36"
UPSTREAM_URLS = {
    "data.zip": f"{CUAD_REPOSITORY}/raw/{CUAD_COMMIT}/data.zip",
    "evaluate.py": f"https://raw.githubusercontent.com/TheAtticusProject/cuad/{CUAD_COMMIT}/evaluate.py",
    "category_descriptions.csv": f"https://raw.githubusercontent.com/TheAtticusProject/cuad/{CUAD_COMMIT}/category_descriptions.csv",
}

# --- Models and client -------------------------------------------------------------------------------------------------
MODELS = {"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5", "opus": "claude-opus-5-5"}
EFFORT = "high"
CLIENT_VERSION = "2.1.332"
TIMEOUT_SECONDS = 900
MCP_TIMEOUT_SECONDS = 120
MCP_TOOL_TIMEOUT_MS = 60000
MCP_PREFIX = "mcp__cortrix__"
ALLOWED_TOOLS = ["cortrix_query", "cortrix_list_documents", "cortrix_document_status", "cortrix_find_documents"]
# Every other tool a cortrix-mcp build registers; denied by name so the model never sees it.
OTHER_TOOLS = ["cortrix_health", "cortrix_list_namespaces", "cortrix_memory_search", "cortrix_list_interactions",
               "cortrix_list_watchers", "cortrix_cross_ns_query", "cortrix_memory_search_filter", "cortrix_memory_get_audit",
               "cortrix_list_operations", "cortrix_memory_list", "cortrix_task_status", "cortrix_query_explain",
               "cortrix_upload", "cortrix_create_namespace", "cortrix_log_interaction", "cortrix_add_watcher",
               "cortrix_async_upload", "cortrix_memory_extract_trigger", "cortrix_memory_revoke_fact",
               "cortrix_memory_opt_out", "cortrix_batch_submit", "cortrix_memory_create", "cortrix_memory_edit",
               "cortrix_memory_invalidate", "cortrix_memory_extract", "cortrix_cancel_task",
               "cortrix_admin_db_credential_register", "cortrix_admin_db_import_run"]
NATIVE_TOOLS = ["Glob", "Grep", "Read"]
BUILTIN_PLUGINS = ("plugin-authoring@builtin", "cc-plugin-agents-md@builtin", "cc-plugin-telemetry@builtin",
                   "cc-plugin-privacy@builtin", "cc-plugin-easel@builtin")
NATIVE_WRAP = 1000  # characters per line of the contract file the native arm reads

# --- Confidence to probability -----------------------------------------------------------------------------------------
# The official evaluate.py counts a prediction only when its probability is greater than the threshold. Each level has a
# base probability and a rank-based offset of at most +-TIE_BAND inside the level (postprocess.assign_probabilities). No
# level band touches the official 0.5 boundary, so "level >= 3" is exactly "probability > 0.5".
LEVEL_PROB = {5: 0.90, 4: 0.75, 3: 0.60, 2: 0.35, 1: 0.15}
TIE_BAND = 0.04
OFFICIAL_THRESHOLD = 0.5
WORKING_POINT_MIN_LEVEL = 3
assert all(abs(a - b) > 2 * TIE_BAND for a, b in zip(sorted(LEVEL_PROB.values()), sorted(LEVEL_PROB.values())[1:]))
assert all((p - TIE_BAND > OFFICIAL_THRESHOLD) == (lvl >= WORKING_POINT_MIN_LEVEL)
           and (p + TIE_BAND > OFFICIAL_THRESHOLD) == (lvl >= WORKING_POINT_MIN_LEVEL) for lvl, p in LEVEL_PROB.items())

QUESTION_RE = re.compile(r'^Highlight the parts \(if any\) of this contract related to "(?P<cat>[^"]+)" that should be '
                         r'reviewed by a lawyer\. Details: (?P<desc>.*)$', re.S)

# --- First calls of the Cortrix arm ------------------------------------------------------------------------------------
FIRST_CALL_GRANULARITY = "chunk"
FIRST_CALL_TOP_K = 16
# "tuned" is configuration A of the study: the query is the category name, the first call asks for up to five parent
# sections of at most 32 KiB, and reranking is off for every query of the session. "default" keeps the Cortrix defaults
# apart from granularity and top_k and sends the full CUAD question as the query.
TUNED_ARGS = {"parent_expand_top_k": 5, "parent_max_bytes": 32768, "rerank": False}
CONFIGS = ("tuned", "default")
ARG_ORDER = ("query", "namespaces", "granularity", "top_k", "rerank", "parent_expand_top_k", "parent_max_bytes")

# The question and description handed to the agent have these characters replaced: models retype tool arguments instead of
# copying them and wrote plain characters for these, which retrieves different passages. Scoring reads answers only.
AGENT_TEXT_MAP = {" ": " ", "’": "'", "“": '"', "”": '"'}


def agent_text(text: str) -> str:
    return text.translate(str.maketrans(AGENT_TEXT_MAP))


def tag_for(title: str) -> str:
    """The Cortrix tag, and the namespace name, of one contract."""
    return "cuad-" + hashlib.sha1(title.encode()).hexdigest()[:12]


def category_hash(category: str) -> str:
    return hashlib.sha1(category.encode()).hexdigest()[:6]


def first_call_args(config: str, question: str, category: str, tag: str) -> dict:
    """The exact arguments the first cortrix_query must carry. The prompt text and the first-call check both come from here."""
    if config == "tuned":
        return {"query": category, "namespaces": [tag], "granularity": FIRST_CALL_GRANULARITY, "top_k": FIRST_CALL_TOP_K,
                **TUNED_ARGS}
    if config == "default":
        return {"query": agent_text(question), "namespaces": [tag], "granularity": FIRST_CALL_GRANULARITY,
                "top_k": FIRST_CALL_TOP_K}
    raise ValueError(config)


def first_call_text(args: dict) -> str:
    return "cortrix_query(" + ", ".join(f"{k}={json.dumps(args[k], ensure_ascii=False)}" for k in ARG_ORDER if k in args) + ")"


def same_scope_text(args: dict) -> str:
    keys = ["namespaces"] + (["rerank"] if "rerank" in args else []) + [k for k in ("parent_expand_top_k", "parent_max_bytes") if k in args]
    if len(keys) == 1:
        return "the same namespaces"
    return "the same " + ", ".join(keys[:-1]) + " and " + keys[-1] + " as the first call"


MAX_NAMESPACES_PER_INSTANCE = 64  # the Cortrix server's default per-instance namespace limit


def shard_count(n_contracts: int, instances: int) -> int:
    """Contracts per instance when the sorted tags are cut into `instances` consecutive slices."""
    return -(-n_contracts // instances)


def instance_index(tag: str, all_tags: list[str], instances: int) -> int:
    """Which instance (0-based) holds this contract: the tags sorted, cut into consecutive slices."""
    tags = sorted(all_tags)
    return tags.index(tag) // shard_count(len(tags), instances)


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text()


def cortrix_prompt(cell: dict, config: str) -> tuple[str, dict]:
    """(prompt, first_call) of one cell for the Cortrix arm. `cell` needs title, tag, category, question, description."""
    call = first_call_args(config, cell["question"], cell["category"], cell["tag"])
    prompt = load_prompt("task-cortrix.md").format(
        title=cell["title"], tag=cell["tag"], category=cell["category"], description=agent_text(cell["description"]),
        first_call=first_call_text(call), same_scope=same_scope_text(call))
    return prompt, call


def native_prompt(cell: dict, file: str = "contract.txt") -> str:
    return load_prompt("task-native.md").format(file=file, title=cell["title"], category=agent_text(cell["category"]),
                                                description=agent_text(cell["description"]))


def wrap(text: str, width: int = NATIVE_WRAP) -> str:
    """Long lines split at a space (the space is dropped); no other character changes. Spans that cross a cut come back
    with a newline for the space and are mapped back by postprocess's whitespace-normalized match."""
    out = []
    for line in text.split("\n"):
        while len(line) > width:
            cut = line.rfind(" ", 0, width)
            cut = width if cut <= 0 else cut
            out.append(line[:cut])
            line = line[cut:].lstrip(" ")
        out.append(line)
    return "\n".join(out)


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_json(path):
    return json.loads(Path(path).read_text())


def save_json(path, value) -> None:
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def load_cells(limit: int | None = None) -> list[dict]:
    """The published cells sorted by qa_id; `limit` keeps the first N (a bounded rerun)."""
    cells = load_json(CELLS_FILE)["cells"]
    return cells[:limit] if limit else cells
