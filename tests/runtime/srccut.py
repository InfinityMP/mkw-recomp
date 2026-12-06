"""Cut a piece of runtime/ out of its real source and build it alone with a harness: the C test that answers a runtime
question in seconds instead of a game run (tools/runner/need.py runs the tests that cite a changed file before any).

A test names its source by repo path (`SOURCE = ROOT / "runtime/..."`, which is how need.py finds it), cuts the
function or section it checks, writes stubs and a main that `#include` the cut, and asserts on what it prints:

    exe = srccut.build(tmp, HARNESS, {"lazy_fault.inc": srccut.function(SOURCE, "static int lazy_fault(")})
    assert srccut.run(exe).returncode == 0

The cut is the source of the moment, so a fix in runtime/ is tested as written; a test written before the fix fails
on main for the bug's reason.
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]


def compiler() -> str:
    """The C compiler at hand; the test is skipped without one."""
    cc = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("no C compiler")
    return cc


def _close(text: str, open_at: int) -> int:
    """Index just past the brace matching text[open_at], skipping strings, characters and comments."""
    depth, i, n = 0, open_at, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            i = text.find("\n", i)
            i = n if i < 0 else i
        elif text.startswith("/*", i):
            i = text.index("*/", i + 2) + 1
        elif c in "\"'":
            i += 1
            while text[i] != c:
                i += 2 if text[i] == "\\" else 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced braces")


def function(source: Path, head: str) -> str:
    """The definition that starts with `head` (e.g. "static int lazy_fault("), through its closing brace."""
    text = source.read_text(encoding="utf-8")
    start = text.index(head)
    return text[start : _close(text, text.index("{", start))] + "\n"


def between(source: Path, begin: str, end: str) -> str:
    """The text from the line `begin` starts on up to `end` (a section marked by comments)."""
    text = source.read_text(encoding="utf-8")
    start = text.rfind("\n", 0, text.index(begin)) + 1
    return text[start : text.index(end, start)]


def build(tmp: Path, harness: str, cuts: dict[str, str], name: str = "t", flags: tuple[str, ...] = ("-std=gnu11",)
          ) -> Path:
    """Writes each cut under its file name and the harness as main.c in tmp, builds them, returns the program."""
    for file, text in cuts.items():
        (tmp / file).write_text(text, encoding="utf-8")
    (tmp / "main.c").write_text(harness, encoding="utf-8")
    exe = tmp / f"{name}.exe"
    subprocess.run([compiler(), *flags, str(tmp / "main.c"), "-I", str(tmp), "-o", str(exe)], check=True, timeout=60)
    return exe


def run(exe: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=30)
