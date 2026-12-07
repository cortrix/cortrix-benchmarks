"""Shared test helpers: path setup and synthetic CUAD-shaped data. No real CUAD data is needed."""
import json
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent
RUNNER = BENCH / "runner"
sys.path.insert(0, str(RUNNER))

CONTEXT = "Alpha  beta\n\ngamma   delta. Epsilon zeta eta theta."


def write_test_json(path, title="Synthetic Contract", context=CONTEXT, qas=None):
    qas = qas if qas is not None else [{"id": f"{title}__Parties", "question": "q", "answers": [], "is_impossible": True}]
    Path(path).write_text(json.dumps({"version": "synthetic", "data": [{"title": title, "paragraphs": [{"context": context, "qas": qas}]}]}))
    return str(path)
