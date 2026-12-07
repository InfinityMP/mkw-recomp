#!/usr/bin/env python3
"""The tests that check some files: the ones in the mirror of each file (tools/tests/layout.py) and the ones that
name it by its repo path (a cut-out test's SOURCE), plus any test among the files themselves.

Why: the pre-commit hook and tools/runner/need.py run the tests of what changed before a commit or a game run;
until 07/12/2026 the hook knew two folders by hand (tests/launcher, test_cfg) and need.py only the citations.

Usage: uv run tools/tests/affected.py FILE...          prints one test per line
       uv run tools/tests/affected.py --staged --run    runs the tests of the staged files (pre-commit)
"""

from __future__ import annotations

import argparse
from pathlib import Path
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def mirrored(root: Path, f: str) -> list[Path]:
    """tests/<dir>/test_<stem>[_aspect].py of a source file, and test_<dir>* for its folder's whole-folder tests."""
    p = Path(f)
    if p.parts[:1] == ("tests",):
        return []
    folder = root / "tests" / p.parent
    if not folder.is_dir():
        return []
    stem = p.name.split(".")[0]
    return [t for t in folder.glob("test_*.py") if t.stem in (f"test_{stem}", f"test_{p.parent.name}")
            or t.stem.startswith((f"test_{stem}_", f"test_{p.parent.name}_"))]


def citing(root: Path, files: list[str]) -> list[Path]:
    """Tests under tests/ that name one of the files by its path (how a cut-out test points at its source)."""
    out = []
    for t in sorted((root / "tests").rglob("test_*.py")):
        try:
            text = t.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(f in text for f in files):
            out.append(t)
    return out


def tests_for(root: Path, files: list[str]) -> list[str]:
    """Repo-relative test files that check the files, sorted, each once."""
    found = set(citing(root, files))
    for f in files:
        found.update(mirrored(root, f))
        p = Path(f)
        if p.parts[:1] == ("tests",) and p.name.startswith("test_"):
            if p.suffix == ".py":
                found.add(root / p)
            else:  # a harness program: the test_*.py whose name starts its name
                found.update(t for t in (root / p.parent).glob("test_*.py") if p.stem.startswith(t.stem))
    return sorted({t.relative_to(root).as_posix() for t in found if t.exists()})


def staged(root: Path) -> list[str]:
    out = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], cwd=root, check=True,
                         capture_output=True, text=True).stdout
    return out.split()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--staged", action="store_true", help="the files staged for the commit")
    ap.add_argument("--run", action="store_true", help="run them with pytest instead of printing them")
    args = ap.parse_args()
    files = args.files + (staged(ROOT) if args.staged else [])
    tests = tests_for(ROOT, files)
    if not args.run:
        print("\n".join(tests))
        return 0
    if not tests:
        return 0
    print(f"tests of the changed files: {len(tests)}", file=sys.stderr)
    r = subprocess.run(["uv", "run", "--quiet", "pytest", "-q", *tests], cwd=ROOT).returncode
    return r or gcc_pass(tests)


def gcc_pass(tests: list[str]) -> int:
    """The cut-out tests again built by gcc, which evaluates a call's arguments right to left as MSVC's ABI does (clang
    left to right): a harness that prints a value beside the call that changes it passes here and fails in the Windows
    CI (3 times on 07/12/2026). Skipped on Windows and without gcc."""
    cut = [t for t in tests if "import srccut" in (ROOT / t).read_text(encoding="utf-8")]
    if os.name == "nt" or not cut or not shutil.which("gcc"):
        return 0
    print(f"the same {len(cut)} cut-out tests built by gcc (arguments evaluated right to left)", file=sys.stderr)
    env = dict(os.environ, SRCCUT_CC="gcc")
    return subprocess.run(["uv", "run", "--quiet", "pytest", "-q", *cut], cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
