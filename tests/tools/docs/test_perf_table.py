"""tools/docs/perf_table.py, the order of docs/project/performance.md's table, over a model document:

- pre-release first, then the numbered versions by number (0.1.6 before 0.1.10), then builds from source; inside a
  version the lowest internal resolution first ("720p to 2160p" counts as 720p, none last); ties keep their order.
- --check says so and fails on an unsorted table without touching it; the text around the table stays as it was.

perf_table.py is loaded from its file (SOURCE), so a copy with a fix undone (tools/tests/undo_fix.py) is what runs.

Usage: uv run pytest tests/tools/docs/test_perf_table.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/docs/perf_table.py"

HEAD = "# Performance\n\nReports.\n\n| Version | GPU | CPU | OS | Internal resolution | fps |\n|---|---|---|---|---|---|\n"
TAIL = "\nNotes after the table.\n"


def row(version: str, res: str, gpu: str = "G") -> str:
    return f"| {version} | {gpu} | C | Linux | {res} | 60 |"


@pytest.fixture
def tool(tmp_path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("perf_table_under_test", SOURCE)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.DOC = tmp_path / "performance.md"
    return mod


def run(tool: ModuleType, monkeypatch: pytest.MonkeyPatch, rows: list[str], *argv: str) -> tuple[int, list[str]]:
    tool.DOC.write_text(HEAD + "\n".join(rows) + "\n" + TAIL, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["perf_table.py", *argv])
    code = tool.main()
    text = tool.DOC.read_text(encoding="utf-8")
    assert text.startswith(HEAD) and text.endswith(TAIL)
    return code, text[len(HEAD) : -len(TAIL)].splitlines()


def test_sorted_by_version_then_resolution(tool: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        row("source 0a1b2c3", "1080p"),
        row("0.1.10", "1080p"),
        row("0.1.6", "2160p"),
        row("0.1.10", "720p to 2160p"),
        row("pre-release", "1080p"),
        row("0.1.6", "-"),
        row("0.1.6", "1440p"),
    ]
    code, out = run(tool, monkeypatch, rows)
    assert code == 0
    assert out == [
        row("pre-release", "1080p"),
        row("0.1.6", "1440p"),
        row("0.1.6", "2160p"),
        row("0.1.6", "-"),
        row("0.1.10", "720p to 2160p"),
        row("0.1.10", "1080p"),
        row("source 0a1b2c3", "1080p"),
    ]


def test_ties_keep_their_order(tool: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [row("0.1.9", "1080p", "B"), row("0.1.9", "1080p", "A"), row("0.1.8", "1080p")]
    assert run(tool, monkeypatch, rows)[1] == [rows[2], rows[0], rows[1]]


def test_check_fails_without_touching(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [row("0.1.10", "1080p"), row("0.1.9", "1080p")]
    code, out = run(tool, monkeypatch, rows, "--check")
    assert code == 1 and out == rows
    assert "not sorted" in capsys.readouterr().err
    assert run(tool, monkeypatch, rows[::-1], "--check") == (0, rows[::-1])
