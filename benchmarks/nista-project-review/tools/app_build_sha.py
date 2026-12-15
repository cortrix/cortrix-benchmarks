"""Compute the application build hash with the algorithm the application itself uses (pm_mvp/app.py, BUILD_SHA).

  python3 tools/app_build_sha.py            # hash of benchmarks/nista-project-review/app
  python3 tools/app_build_sha.py <dir>      # hash of another copy of the application tree

The hash covers every .py, .js, .css, .html, .yml, .json, .ts and .mjs file below the directory (tests and __pycache__ excluded),
as sorted relative path plus file SHA-256. runner/manifest.py records it in the run manifest, and the application reports the same
value as `build_sha` in its health endpoint, so a result can be tied to the exact application files.
"""
import hashlib
import sys
from pathlib import Path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_sha(root: Path) -> str:
    root = Path(root)
    return sha("".join(
        str(p.relative_to(root)) + ":" + sha(p.read_bytes()) + "\n"
        for p in sorted(root.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts and "tests" not in p.parts
        and p.suffix in (".py", ".js", ".css", ".html", ".yml", ".json", ".ts", ".mjs")).encode())


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[1] / "app"
    print(build_sha(Path(sys.argv[1]) if len(sys.argv) > 1 else default))
