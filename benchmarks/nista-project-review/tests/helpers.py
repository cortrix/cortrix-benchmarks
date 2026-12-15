"""Shared paths for the offline tests."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
for sub in ("tools", "runner", "runner/data", "runner/grading", "runner/answering"):
    sys.path.insert(0, str(ROOT / sub))
