"""Final answer -> verified spans -> probabilities, for finished sessions.

Spans must be exact substrings of the CUAD contract text (the QA `context`). When a span is not exact, a
whitespace-normalized match is mapped back to the exact original substring; otherwise the span is dropped and counted.
Probability = LEVEL_PROB[level] + a rank-based offset within +-TIE_BAND (assign_probabilities, run by score.py over all
the sessions of the run being scored).

A session folder holds cell.json, metrics.json, answer.txt and, for the Cortrix arm, queries.jsonl (written by
query_recorder.py). Standard library only.

Usage: python3 postprocess.py --test-json <data dir>/test.json <session folder>...
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LEVEL_PROB, TIE_BAND, load_json, save_json

_CONTEXTS: dict = {}


def contract_text(test_json, title: str) -> str:
    """The contract text exactly as the CUAD json holds it (the gold offsets refer to it)."""
    key = str(test_json)
    if key not in _CONTEXTS:
        _CONTEXTS[key] = {d["title"]: d["paragraphs"][0]["context"] for d in load_json(test_json)["data"]}
    return _CONTEXTS[key][title]


def parse_answer(text: str):
    """Strict JSON first; a fenced block is accepted but recorded. Returns (spans or None, format)."""
    t = text.strip()
    for fmt, candidate in (("strict", t), ("fenced", re.sub(r"^```(?:json)?\s*|\s*```$", "", t))):
        try:
            obj = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("spans"), list):
            return obj["spans"], fmt
    return None, "invalid"


def normalize_with_map(s: str):
    """Collapse whitespace runs to one space; return (normalized, index map to the original string)."""
    out, idx, prev_space = [], [], True  # leading whitespace is dropped
    for i, ch in enumerate(s):
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                idx.append(i)
            prev_space = True
        else:
            out.append(ch)
            idx.append(i)
            prev_space = False
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def locate(span: str, context: str):
    """(exact original substring or None, how): exact | normalized | None."""
    if span and span in context:
        return span, "exact"
    nctx, idx = normalize_with_map(context)
    nspan, _ = normalize_with_map(span)
    if not nspan:
        return None, None
    at = nctx.find(nspan)
    if at < 0:
        return None, None
    return context[idx[at]: idx[at + len(nspan) - 1] + 1], "normalized"


def query_hits(folder) -> list[dict]:
    """Raw /query hits (child content, parent content, score) of one session, from the recorder's queries.jsonl."""
    path = Path(folder) / "queries.jsonl"
    hits = []
    if not path.exists():
        return hits
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if not (r["target"].endswith("/query") and r["method"] == "POST" and r.get("status") == 200):
            continue
        body = json.loads(r["response_body"])
        data = body.get("data", body) if isinstance(body, dict) else {}
        for h in data.get("results") or []:
            score = h.get("rerank_score", h.get("score"))
            hits.append({"score": score, "norm": [normalize_with_map(h.get(k) or "")[0] for k in ("content", "parent_content")]})
    return hits


def best_score(span: str, hits: list[dict]):
    """Max rerank score over returned hits whose child or parent passage contains the span (whitespace-normalized)."""
    nspan, _ = normalize_with_map(span)
    scores = [h["score"] for h in hits if h["score"] is not None and any(nspan and nspan in x for x in h["norm"])]
    return max(scores) if scores else None


def rank_offsets(items):
    """items: list of (key, level, score). Within each level, rank by score descending (missing scores last, then by key
    for determinism); offset = TIE_BAND * (1 - 2*r), r = rank/(n-1); +TIE_BAND for the best, -TIE_BAND for the worst,
    0 when n == 1."""
    out = {}
    for level in {lv for _, lv, _ in items}:
        group = sorted((it for it in items if it[1] == level), key=lambda it: (it[2] is None, -(it[2] or 0.0), it[0]))
        n = len(group)
        for rank, it in enumerate(group):
            out[it[0]] = 0.0 if n == 1 else TIE_BAND * (1 - 2 * rank / (n - 1))
    return out


def assign_probabilities(folders) -> None:
    """Final probabilities for the run being scored (one arm, one model, one split): rank-based tie-break across ALL its
    cells, so the order across cells inside a level follows the rerank score. Rewrites each postprocess.json nbest."""
    folders = [Path(f) for f in folders]
    sessions = {f: load_json(f / "postprocess.json") for f in folders}
    per_cell = {}  # (folder, text) -> (level, score): one entry per distinct text, highest level wins
    for f, pp in sessions.items():
        for r in pp["detail"]:
            if r["status"] != "kept":
                continue
            k = (f, r["text"])
            cur = per_cell.get(k)
            if cur is None or (r["level"], r["rerank_score"] is not None, r["rerank_score"] or 0) > (cur[0], cur[1] is not None, cur[1] or 0):
                per_cell[k] = (r["level"], r["rerank_score"])
    qa = {f: sessions[f]["qa_id"] for f in sessions}
    offsets = rank_offsets([((qa[f], t), lv, sc) for (f, t), (lv, sc) in per_cell.items()])
    for f, pp in sessions.items():
        pp["nbest"] = [{"text": t, "probability": round(LEVEL_PROB[lv] + offsets[(qa[g], t)], 6)}
                       for (g, t), (lv, sc) in per_cell.items() if g == f]
        for r in pp["detail"]:
            if r["status"] == "kept":
                r["tie_offset"] = offsets[(qa[f], r["text"])]
                r["probability"] = round(LEVEL_PROB[r["level"]] + r["tie_offset"], 6)
        pp["probabilities_assigned_over"] = len(folders)
        save_json(f / "postprocess.json", pp)


def process(folder, test_json) -> dict:
    f = Path(folder)
    cell, m = load_json(f / "cell.json"), load_json(f / "metrics.json")
    context = contract_text(test_json, cell["title"])
    spans, fmt = parse_answer((f / "answer.txt").read_text())
    hits = query_hits(f)
    kept, dropped, rows = {}, 0, []
    for sp in spans or []:
        text, level = (sp.get("text"), sp.get("level")) if isinstance(sp, dict) else (None, None)
        if not isinstance(text, str) or level not in LEVEL_PROB:
            dropped += 1
            rows.append({"input": sp, "status": "dropped_malformed"})
            continue
        exact, how = locate(text, context)
        if exact is None:
            dropped += 1
            rows.append({"input": text, "level": level, "status": "dropped_not_in_contract"})
            continue
        score = best_score(exact, hits)
        prob = LEVEL_PROB[level]  # provisional; assign_probabilities adds the rank-based offset over the whole run
        rows.append({"input": text, "text": exact, "level": level, "match": how, "rerank_score": score, "tie_offset": 0.0,
                     "probability": prob, "status": "kept"})
        kept[exact] = max(kept.get(exact, 0.0), prob)  # the official reader keeps one probability per text
    out = {"qa_id": cell["qa_id"], "answer_format": fmt, "spans_returned": len(spans or []),
           "spans_exact": sum(r.get("match") == "exact" for r in rows), "spans_normalized": sum(r.get("match") == "normalized" for r in rows),
           "spans_dropped": dropped, "nbest": [{"text": t, "probability": p} for t, p in kept.items()], "detail": rows,
           "valid_session": m["valid"]}
    save_json(f / "postprocess.json", out)
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-json", required=True)
    ap.add_argument("folders", nargs="+")
    a = ap.parse_args(argv)
    for folder in a.folders:
        o = process(folder, a.test_json)
        print(json.dumps({"session": Path(folder).name, **{k: o[k] for k in ("answer_format", "spans_returned", "spans_exact", "spans_normalized", "spans_dropped")}}))


if __name__ == "__main__":
    main()
