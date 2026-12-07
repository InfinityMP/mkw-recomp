#!/usr/bin/env python3
"""A fix or a feature in the code comes with a test: a `fix`/`feat` commit that changes runtime/, tools/, sm86/ or
recomp/ and nothing under tests/ is refused unless its message says why with a `No-test: <reason>` line.

Why: tests/ only had tests of what was written after them (Adrià 07/12/2026: "solo hay tests de lo nuevo puesto");
nothing asked for one, so a fix went in without the test that would have caught it or will catch its return.
The reason is free text (a GPU-only path, a game run, a comment), read in review.

Usage: tools/git/commit-msg calls `notest.py --message FILE` on the staged files;
       the CI calls `notest.py --range BASE..HEAD` on every commit of a pull request.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CODE = ("runtime/", "tools/", "sm86/", "recomp/")
TYPES = re.compile(r"^(fix|feat)(\([^)]*\))?!?:")
WAIVER = re.compile(r"^No-test: *\S", re.MULTILINE)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def refusal(message: str, files: list[str]) -> str | None:
    """Why the commit needs a test (None when it does not or has one)."""
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    subject = lines[0] if lines else ""
    if not TYPES.match(subject) or WAIVER.search("\n".join(lines)):
        return None
    code = [f for f in files if f.startswith(CODE) and not f.endswith(".md")]
    if not code or any(f.startswith("tests/") for f in files):
        return None
    return (f"'{subject}' changes {', '.join(code[:3])}{' ...' if len(code) > 3 else ''} and no test under tests/: "
            "add the test that fails without the change (tools/tests/layout.py says where), or a line "
            "'No-test: <why>' in the message")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--message", help="the commit message file (commit-msg hook): checks the staged files")
    ap.add_argument("--range", help="BASE..HEAD: checks every commit in it (the CI)")
    args = ap.parse_args()
    out = []
    if args.message:
        files = git("diff", "--cached", "--name-only").split()
        if r := refusal(Path(args.message).read_text(encoding="utf-8"), files):
            out.append(r)
    if args.range:
        for sha in git("rev-list", "--no-merges", args.range).split():
            files = git("diff-tree", "--no-commit-id", "--name-only", "-r", sha).split()
            if r := refusal(git("log", "-1", "--format=%B", sha), files):
                out.append(f"{sha[:10]}: {r}")
    for r in out:
        print(f"no test: {r}", file=sys.stderr)
    return 1 if out else 0


if __name__ == "__main__":
    sys.exit(main())
