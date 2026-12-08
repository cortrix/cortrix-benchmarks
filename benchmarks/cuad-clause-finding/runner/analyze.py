"""Analysis of a CUAD clause-finding result bundle: arm summaries, paired AUPR bootstrap, false-alarm comparison,
cross-model spread, and session statistics (tokens, time, cost).

It reads only files a bundle publishes: per-cell/<arm>-<model>.json (official TP/FP/FN per cell, and the pooled counts at
each of the 101 official thresholds as change points) and sessions/<arm>-<model>.csv. It needs numpy; it does not need
the CUAD data or the official script. The AUPR bootstrap uses numpy's default_rng and the false-alarm and cross-model bootstraps use random.Random, with the seeds
below, so the numbers are reproducible bit for bit on the same implementations.

  python3 analyze.py --bundle results/published/cuad-test840-claude-2026-12-v1 --out analysis.json
  python3 analyze.py --bundle results/published/cuad-test840-claude-2026-12-v1 --check

--check compares the recomputed analysis with the bundle's analysis.json and exits non-zero on any difference.

Primary metric: AUPR, with the paired cell bootstrap below (the selection rule of the tuned configuration
was fixed before any training result was read). The false-alarm comparison and the cross-model spread are POST HOC: they
were chosen after the primary results were known.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics as S
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import cuad_metrics

ARMS = ("tuned", "native", "default")
MODELS = ("sonnet", "haiku", "opus")
AUPR_DRAWS, AUPR_SEED = 2000, 20261205
FP_DRAWS, FP_SEED = 2000, 20261207
BUCKETS = [(0, 20000), (20000, 50000), (50000, 100000), (100000, 200000), (200000, 10 ** 9)]
N_THRESHOLDS = len(cuad_metrics.THRESHOLDS)


def bucket_name(lo: int, hi: int) -> str:
    return f"{lo}-{hi if hi < 10 ** 9 else 'up'}"


def expand_curve(rows: list[list[int]]) -> list[list[int]]:
    """[[first threshold index, tp, fp, fn], ...] (change points) -> [[tp, fp, fn]] for all thresholds."""
    out, prev, j = [], None, 0
    for first, tp, fp, fn in rows:
        while j < first:
            out.append(list(prev))
            j += 1
        prev = [tp, fp, fn]
    while j < N_THRESHOLDS:
        out.append(list(prev))
        j += 1
    return out


def compress_curve(curve: list[list[int]]) -> list[list[int]]:
    rows, prev = [], None
    for j, tri in enumerate(curve):
        tri = [int(x) for x in tri]
        if tri != prev:
            rows.append([j] + tri)
            prev = tri
    return rows


class Bundle:
    def __init__(self, path):
        self.path = Path(path)
        self.per_cell, self.sessions = {}, {}
        for arm in ARMS:
            for m in MODELS:
                label = f"{arm}-{m}"
                d = json.loads((self.path / "per-cell" / f"{label}.json").read_text())
                rows = sorted(d["cells"], key=lambda c: c["qa_id"])  # the order the study's bootstrap used
                self.per_cell[label] = {
                    "keys": [r["qa_id"] for r in rows],
                    "at05": {r["qa_id"]: r["at_0_5"] for r in rows},
                    "table": np.array([expand_curve(r["curve"]) for r in rows], dtype=float)}
                with open(self.path / "sessions" / f"{label}.csv", newline="") as fh:
                    self.sessions[label] = {r["qa_id"]: r for r in csv.DictReader(fh)}
        self.contract_chars = {c["qa_id"]: c["contract_chars"] for c in common.load_cells()}


def arm_summary(b: Bundle, label: str) -> dict:
    at05 = b.per_cell[label]["at05"]
    tp, fp, fn = (sum(v[i] for v in at05.values()) for i in range(3))
    table = b.per_cell[label]["table"].sum(0)
    return {"cells": len(at05), "tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None, "AUPR": round(cuad_metrics.aupr(table), 3),
            "Precision at 80% Recall": round(cuad_metrics.prec_at_recall(table, 0.8), 3),
            "Precision at 90% Recall": round(cuad_metrics.prec_at_recall(table, 0.9), 3)}


def aupr_bootstrap(b: Bundle) -> dict:
    """Paired cell bootstrap of AUPR differences (percentage points): the same resampled cells for all three arms."""
    rng = np.random.default_rng(AUPR_SEED)  # one generator for the whole run: sonnet, then haiku, then opus
    pairs = {"tuned-native": ("tuned", "native"), "tuned-default": ("tuned", "default"), "default-native": ("default", "native")}
    out = {}
    for m in MODELS:
        tables = {arm: b.per_cell[f"{arm}-{m}"]["table"] for arm in ARMS}
        keys = b.per_cell[f"tuned-{m}"]["keys"]
        assert all(b.per_cell[f"{arm}-{m}"]["keys"] == keys for arm in ARMS)
        n = len(keys)
        diffs = {k: [] for k in pairs}
        for _ in range(AUPR_DRAWS):
            idx = rng.integers(0, n, n)
            a = {k: cuad_metrics.aupr(t[idx].sum(0)) * 100 for k, t in tables.items()}
            for k, (x, y) in pairs.items():
                diffs[k].append(a[x] - a[y])
        full = {k: cuad_metrics.aupr(t.sum(0)) * 100 for k, t in tables.items()}
        out[m] = {k: {"point_pp": round(full[x] - full[y], 1), "ci95_pp": [round(float(np.percentile(v, 2.5)), 1), round(float(np.percentile(v, 97.5)), 1)],
                      "share_above_0": round(float(np.mean(np.array(v) > 0)), 3)} for k, v in diffs.items() for x, y in [pairs[k]]}
    return {"unit": "percentage points of AUPR", "draws": AUPR_DRAWS, "seed": AUPR_SEED, "by_model": out}


def sign_p(a: int, b: int) -> float:
    """Two-sided exact sign test."""
    n, k = a + b, min(a, b)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def fp_paired(b: Bundle, first: str, model: str) -> dict:
    """POST HOC. Per cell, official false positives at the 0.5 threshold of arm `first` against the native arm."""
    a, n = b.per_cell[f"{first}-{model}"]["at05"], b.per_cell[f"native-{model}"]["at05"]
    keys = sorted(set(a) & set(n))
    assert len(keys) == len(a) == len(n), "cell sets differ"
    tot = lambda c, i, ks=keys: sum(c[k][i] for k in ks)
    d = [a[k][1] - n[k][1] for k in keys]
    down, up = sum(x < 0 for x in d), sum(x > 0 for x in d)
    rng = random.Random(FP_SEED)
    bs = sorted(sum(rng.choice(d) for _ in keys) for _ in range(FP_DRAWS))
    gold = [k for k in keys if a[k][0] + a[k][2] > 0]
    none = [k for k in keys if k not in set(gold)]
    tp_up, tp_down = sum(a[k][0] > n[k][0] for k in keys), sum(a[k][0] < n[k][0] for k in keys)
    return {"cells": len(keys), "gold_spans": tot(a, 0) + tot(a, 2), "tp": [tot(a, 0), tot(n, 0)], "fp": [tot(a, 1), tot(n, 1)],
            "fn": [tot(a, 2), tot(n, 2)], "fp_change_pct": round(100 * (tot(a, 1) / tot(n, 1) - 1), 1),
            "cells_fp_down_up": [down, up], "fp_sign_p": sign_p(down, up), "fp_diff_ci95": [bs[int(0.025 * FP_DRAWS)], bs[int(0.975 * FP_DRAWS) - 1]],
            "cells_tp_up_down": [tp_up, tp_down], "tp_sign_p": sign_p(tp_up, tp_down),
            "fp_clause_present": [tot(a, 1, gold), tot(n, 1, gold)], "fp_no_clause": [tot(a, 1, none), tot(n, 1, none)],
            "no_clause_cells_with_any_fp": [sum(a[k][1] > 0 for k in none), sum(n[k][1] > 0 for k in none)], "no_clause_cells": len(none)}


def false_alarms(b: Bundle) -> dict:
    return {"post_hoc": True, "draws": FP_DRAWS, "seed": FP_SEED,
            "tuned_vs_native": {m: fp_paired(b, "tuned", m) for m in MODELS},
            "default_vs_native": {m: fp_paired(b, "default", m) for m in MODELS}}


def cross_model_spread(b: Bundle) -> dict:
    """POST HOC. Does the outcome depend less on the model when the agent reads through Cortrix (tuned) than with native tools?"""
    out = {}
    qa = b.per_cell["tuned-sonnet"]["keys"]
    same = sum(len({b.sessions[f"tuned-{m}"][k]["first_result_data_sha256"] for m in MODELS}) == 1 for k in qa)
    out["first_result_identical_across_models"] = [same, len(qa)]
    out["native_read_whole_file"] = {m: sum(int(b.sessions[f"native-{m}"][k]["read_whole_file"]) for k in qa) for m in MODELS}
    A = {m: b.per_cell[f"tuned-{m}"]["at05"] for m in MODELS}
    N = {m: b.per_cell[f"native-{m}"]["at05"] for m in MODELS}
    keys = sorted(A["sonnet"])
    assert all(sorted(X[m]) == keys for X in (A, N) for m in MODELS)

    def fp_spread(X, k):
        v = [X[m][k][1] for m in MODELS]
        return max(v) - min(v)
    fa, fn = [fp_spread(A, k) for k in keys], [fp_spread(N, k) for k in keys]
    lo, hi = sum(x < y for x, y in zip(fa, fn)), sum(x > y for x, y in zip(fa, fn))
    out["fp_spread_per_cell"] = {"mean_A": round(sum(fa) / len(fa), 3), "mean_native": round(sum(fn) / len(fn), 3),
                                 "cells_A_smaller_larger": [lo, hi], "sign_p": sign_p(lo, hi)}
    tot = lambda X, m, ks: sum(X[m][k][1] for k in ks)

    def gap(X, ks):
        t = [tot(X, m, ks) for m in MODELS]
        return max(t) - min(t)
    rng = random.Random(FP_SEED)
    diffs = sorted(gap(N, s) - gap(A, s) for s in ([rng.choice(keys) for _ in keys] for _ in range(FP_DRAWS)))
    out["fp_totals"] = {"A": {m: tot(A, m, keys) for m in MODELS}, "native": {m: tot(N, m, keys) for m in MODELS},
                        "gap_A": gap(A, keys), "gap_native": gap(N, keys),
                        "gap_native_minus_A_ci95": [diffs[int(.025 * FP_DRAWS)], diffs[int(.975 * FP_DRAWS) - 1]]}
    rs = []
    for k in keys:
        g = A["sonnet"][k][0] + A["sonnet"][k][2]
        if g:
            ra = [A[m][k][0] / g for m in MODELS]
            rn = [N[m][k][0] / g for m in MODELS]
            rs.append((max(ra) - min(ra), max(rn) - min(rn)))
    lo, hi = sum(x < y for x, y in rs), sum(x > y for x, y in rs)
    out["recall_spread_gold_cells"] = {"cells": len(rs), "mean_A": round(sum(x for x, _ in rs) / len(rs), 3),
                                       "mean_native": round(sum(y for _, y in rs) / len(rs), 3), "cells_A_smaller_larger": [lo, hi], "sign_p": sign_p(lo, hi)}
    agree = lambda X, k: len({X[m][k][0] + X[m][k][1] > 0 for m in MODELS}) == 1
    lo = sum(agree(A, k) and not agree(N, k) for k in keys)
    hi = sum(agree(N, k) and not agree(A, k) for k in keys)
    out["yes_no_agree"] = {"A": sum(agree(A, k) for k in keys), "native": sum(agree(N, k) for k in keys), "only_A_only_native": [lo, hi], "sign_p": sign_p(lo, hi)}
    return {"post_hoc": True, "arms_compared": "tuned (A) and native", "draws": FP_DRAWS, "seed": FP_SEED, **out}


def total_tokens(row: dict) -> int:
    """Tokens read by the model in one session: new input, cache reads and cache writes. Output tokens are not included."""
    return int(row["input_tokens"]) + int(row["cache_read_tokens"]) + int(row["cache_write_tokens"])


def session_stats(b: Bundle, label: str) -> dict:
    rows = [b.sessions[label][k] for k in b.per_cell[label]["keys"]]
    chars = [b.contract_chars[k] for k in b.per_cell[label]["keys"]] if b.contract_chars else None
    lat = [int(x) for r in rows for x in r["query_ms"].split(";") if x]
    med = lambda xs, nd=1: round(S.median(xs), nd) if xs else None
    out = {"sessions": len(rows), "valid": sum(int(r["valid"]) for r in rows), "cost_usd_api_equivalent": round(sum(float(r["cost_usd"]) for r in rows), 2),
           "tokens_median": S.median(total_tokens(r) for r in rows), "tokens_total": sum(total_tokens(r) for r in rows),
           "wall_seconds_median": med([float(r["wall_seconds"]) for r in rows]),
           "queries_mean": round(S.mean(int(r["queries"]) for r in rows), 2) if rows[0]["queries"] != "" else None,
           "query_ms_median": med(lat, 1) if lat else None,
           "first_call_ok": sum(int(r["first_call_ok"]) for r in rows) if rows[0]["first_call_ok"] != "" else None}
    if chars:
        out["by_contract_chars"] = {}
        for lo, hi in BUCKETS:
            sel = [(r, c) for r, c in zip(rows, chars) if lo <= c < hi]
            if sel:
                out["by_contract_chars"][bucket_name(lo, hi)] = {
                    "cells": len(sel), "tokens_median": S.median(total_tokens(r) for r, _ in sel),
                    "wall_seconds_median": med([float(r["wall_seconds"]) for r, _ in sel])}
    return out


def token_savings(b: Bundle) -> dict:
    """Tuned versus native on the cells whose contract has 100,000 characters or more (115 cells), and on all cells."""
    out = {}
    keys = b.per_cell["tuned-sonnet"]["keys"]
    big = [k for k in keys if b.contract_chars[k] >= 100000]
    for m in MODELS:
        t, n = b.sessions[f"tuned-{m}"], b.sessions[f"native-{m}"]
        row = {"cells_100k_plus": len(big)}
        for name, ks in (("over_100k_chars", big), ("all_cells", keys)):
            mt, mn = S.median(total_tokens(t[k]) for k in ks), S.median(total_tokens(n[k]) for k in ks)
            st, sn = sum(total_tokens(t[k]) for k in ks), sum(total_tokens(n[k]) for k in ks)
            row[name] = {"median_tuned": mt, "median_native": mn, "median_saving_pct": round(100 * (1 - mt / mn), 1),
                         "total_tuned": st, "total_native": sn, "total_saving_pct": round(100 * (1 - st / sn), 1)}
        out[m] = row
    return {"tokens": "input + cache read + cache write per session; negative saving means the tuned arm used more", "by_model": out}


def compute(bundle_path) -> dict:
    b = Bundle(bundle_path)
    return {"schema": "cuad-clause-finding-analysis/1",
            "arms": {f"{arm}-{m}": arm_summary(b, f"{arm}-{m}") for arm in ARMS for m in MODELS},
            "aupr_bootstrap": aupr_bootstrap(b), "false_alarms": false_alarms(b), "cross_model_spread": cross_model_spread(b),
            "sessions": {f"{arm}-{m}": session_stats(b, f"{arm}-{m}") for arm in ARMS for m in MODELS},
            "token_savings": token_savings(b)}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--out")
    ap.add_argument("--check", action="store_true", help="compare with the bundle's analysis.json")
    a = ap.parse_args(argv)
    result = compute(a.bundle)
    text = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    if a.out:
        Path(a.out).write_text(text)
    if a.check:
        published = json.loads((Path(a.bundle) / "analysis.json").read_text())
        if published != json.loads(text):
            diff = [k for k in result if published.get(k) != result[k]]
            raise SystemExit(f"recomputed analysis differs from analysis.json in: {diff}")
        print("analysis.json reproduced exactly")
    elif not a.out:
        print(text)


if __name__ == "__main__":
    main()
