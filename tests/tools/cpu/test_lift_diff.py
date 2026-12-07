"""The lifter's newer instruction classes against Unicorn (tools/cpu/lift_diff.py, 300 random cases): every case runs,
none differs. Skipped without unicorn (the CI runs it with `uv run --with unicorn`).

Why: since the page marks (f435b690) every lifted store also writes RT_MARKS_BASE, which lift_diff's harness does not
map, and the tool died with a segmentation fault on its first store case; nothing ran it (07/12/2026).

Usage: uv run --with unicorn pytest tests/tools/cpu/test_lift_diff.py
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/cpu/lift_diff.py"


def test_newer_classes_match_unicorn() -> None:
    pytest.importorskip("unicorn")
    r = subprocess.run([sys.executable, str(SOURCE), "--n", "300"], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, f"exit {r.returncode}\n{r.stdout[-3000:]}{r.stderr[-3000:]}"
