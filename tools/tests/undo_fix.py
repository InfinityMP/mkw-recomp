#!/usr/bin/env python3
"""Runs a test against a copy of its source with a fix undone: the test is worth keeping when some case fails.

Why: a test of old code (tests-by-fix-history, 07/12/2026) should catch the bugs that were fixed there; undoing each
fix in the real file would touch the working tree. The copy and a copy of the test pointed at it go to a temporary
folder; the source and the test stay as they are.

The undo comes on stdin as blocks, each OLD text found exactly once in the source and replaced by NEW:

    <<<<
    for (int i = 0; i < n; i++) destroy_idle(list[i]);
    ====
    for (int i = 0; i < n; i++) destroy_tex(list[i]);
    >>>>

The test names its source as `NAME = ROOT / "runtime/..."` (srccut tests do); that line is pointed at the copy.

Usage: uv run tools/tests/undo_fix.py TEST SOURCE [--label NAME] < blocks
Exit: 0 some case fails (the fix is caught), 1 every case passes, 2 the undo, the test copy, the cut or the build
failed (no case ran: undo less, or keep the markers the test cuts by).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BLOCK = re.compile(r"^<<<<\n(.*?)^====\n(.*?)^>>>>$", re.M | re.S)


def undo(text: str, blocks: str) -> str:
    """text with each block's old part replaced by its new part; raises ValueError when one is missing or repeated."""
    pairs = BLOCK.findall(blocks)
    if not pairs:
        raise ValueError("no <<<< ==== >>>> block on stdin")
    for old, new in pairs:
        old, new = old.removesuffix("\n"), new.removesuffix("\n")  # a block's text need not end a line
        if text.count(old) != 1:
            raise ValueError(f"found {text.count(old)} times, not once:\n{old}")
        text = text.replace(old, new)
    return text


def point_test(test: str, rel: str, copy: Path) -> str:
    """The test's text with ROOT at the repo and its line naming rel at the copy."""
    # replacements by function: a Windows path's backslashes are not escapes
    text, n = re.subn(rf'^(\w+) = ROOT / "{re.escape(rel)}"$', lambda m: f'{m[1]} = Path(r"{copy}")', test, flags=re.M)
    if n != 1:
        raise ValueError(f'the test has no single line NAME = ROOT / "{rel}"')
    return root_at_repo(text)


def root_at_repo(text: str) -> str:
    """text with its first `ROOT = ...` line at the repo (a copy elsewhere cannot count parents of its own path)."""
    return re.sub(r"^ROOT = .*$", lambda _: f'ROOT = Path(r"{ROOT}")', text, count=1, flags=re.M)


def conftest(test: Path) -> str | None:
    """The conftest.py beside test with ROOT at the repo, for the test's copy (its fixtures: the cut headers of
    tests/runtime/gfx/vk/device), or None when there is none."""
    c = test.parent / "conftest.py"
    return root_at_repo(c.read_text(encoding="utf-8")) if c.is_file() else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("test", type=Path)
    ap.add_argument("source", type=Path)
    ap.add_argument("--label", default="", help="printed before the result (the fix's commit)")
    a = ap.parse_args()
    source = a.source.resolve()
    rel = source.relative_to(ROOT).as_posix()
    label = a.label or rel
    with tempfile.TemporaryDirectory(prefix="undo_fix_") as tmp:
        copy = Path(tmp) / source.name
        try:
            copy.write_text(undo(source.read_text(encoding="utf-8"), sys.stdin.read()), encoding="utf-8")
            test = Path(tmp) / a.test.name
            test.write_text(point_test(a.test.read_text(encoding="utf-8"), rel, copy), encoding="utf-8")
            if (fixtures := conftest(a.test)) is not None:
                (Path(tmp) / "conftest.py").write_text(fixtures, encoding="utf-8")
        except ValueError as e:
            print(f"{label}: {e}", file=sys.stderr)
            return 2
        env = dict(os.environ, PYTHONPATH=str(ROOT / "tests/_lib"))
        cmd = [sys.executable, "-m", "pytest", "-q", "-n", "0", "-p", "no:cacheprovider", "--rootdir", tmp, str(test)]
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=tmp)
    lines = r.stdout.splitlines()
    failed = [ln.split("::", 1)[1].split(" - ")[0] for ln in lines if ln.startswith("FAILED") and "::" in ln]
    summary = lines[-1] if lines else r.stderr.strip()[-200:]
    if r.returncode and not failed:  # the cut or the build broke: no case ran, so nothing was caught
        print(f"{label}: no case ran (a cut marker or the build broke): {summary}\n{r.stdout[-3000:]}")
        return 2
    print(f"{label}: {'caught' if failed else 'NOT caught'}: {summary}")
    for f in failed:
        print(f"  {f}")
    return 0 if failed else 1


if __name__ == "__main__":
    sys.exit(main())
