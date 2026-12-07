#!/usr/bin/env python3
"""Source files without a test, ranked by how often they were fixed: where a test pays first.

Why: tests/ only covered what was written after it (07/12/2026); the order to fill it in is where bugs happened,
the `fix` commits that touched each file, not a coverage percentage (Adrià 07/12/2026, "por historial de fallos").
A file counts as tested when tools/tests/affected.py finds a test for it (its mirror or a citation by path).
runtime/probes/ is left out: the --probe-* self-tests are tests already, and a fix that touched one is a fix of the
code it checks, which counts on its own (Adrià 07/12/2026).

Usage: uv run tools/tests/gaps.py [--since 2026-10-01] [--top 40] [PREFIX...]   (default prefixes: runtime tools sm86 recomp)
       --zones   one line per folder two levels deep: files, tested, fix commits on untested files
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/tests"))
import affected  # noqa: E402

CODE = (".c", ".cpp", ".py", ".sh")  # a header's fix is tested through the sources that include it
SELF_TESTS = ("runtime/probes/",)  # the --probe-* self-tests, built into the binary


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def fixes(since: str, prefixes: list[str]) -> Counter[str]:
    """fix commits per file since the date."""
    out = git("log", f"--since={since}", "--no-merges", "-E", "--grep=^fix", "--name-only", "--format=", "--",
              *prefixes)  # fmt: skip
    return Counter(f for f in out.splitlines() if f.endswith(CODE))


def sources(prefixes: list[str]) -> list[str]:
    files = git("ls-files", "--", *prefixes).splitlines()
    return [f for f in files if f.endswith(CODE) and "/third_party/" not in f and not f.startswith(("tests/", *SELF_TESTS))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("prefixes", nargs="*", default=["runtime", "tools", "sm86", "recomp"])
    ap.add_argument("--since", default="2026-10-01")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--zones", action="store_true")
    args = ap.parse_args()
    files = sources(args.prefixes)
    fixed = fixes(args.since, args.prefixes)
    tested = {f: bool(affected.tests_for(ROOT, [f])) for f in files}
    if args.zones:
        zones: dict[str, list[int]] = {}
        for f in files:
            z = zones.setdefault("/".join(f.split("/")[:2]), [0, 0, 0])
            z[0] += 1
            z[1] += tested[f]
            z[2] += 0 if tested[f] else fixed[f]
        print("untested-fixes  tested/files  zone")
        for z, (n, t, fx) in sorted(zones.items(), key=lambda kv: -kv[1][2]):
            print(f"{fx:14}  {t:5}/{n:<6}  {z}")
        return 0
    gaps = sorted((f for f in files if not tested[f] and fixed[f]), key=lambda f: -fixed[f])
    print(f"{len(gaps)} untested files with fix commits since {args.since} (of {len(files)} files, "
          f"{sum(tested.values())} tested)")  # fmt: skip
    for f in gaps[: args.top]:
        print(f"{fixed[f]:4}  {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
