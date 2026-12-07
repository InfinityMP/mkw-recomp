"""tools/test/replay.sh copied into a model tree whose helpers (gpu_ok.sh, avail.sh, job.sh) are stand-ins:

- it does not start with less than 8500 MB available by default, the floor of the other scripts (dbf523bc: a serial
  replay of build/cap/race peaked at 7.6 GB), nor below MIN_AVAIL when given.
- it refuses a runtime/ newer than build/mkw (build first), and replays serial and chunked, one job each.

Usage: uv run pytest tests/tools/test/test_replay.py
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="a bash script for Linux")

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/test/replay.sh"

STUBS = {
    "tools/run/gpu_ok.sh": "exit 0",
    "tools/run/avail.sh": 'echo "$AVAIL"',  # MB available, from the test
    "tools/run/job.sh": 'echo "job $2 MKW_REPLAY_PAR=$MKW_REPLAY_PAR" >> "$JOBS"',
}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / "tools/test").mkdir(parents=True)
    shutil.copy(SOURCE, tmp_path / "tools/test/replay.sh")
    for rel, body in STUBS.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"#!/usr/bin/env bash\n{body}\n")
        p.chmod(0o755)
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime/a.c").write_text("int a;\n")
    old = time.time() - 60
    os.utime(tmp_path / "runtime/a.c", (old, old))
    (tmp_path / "build").mkdir()
    (tmp_path / "build/mkw").write_text("")
    (tmp_path / "cap").mkdir()
    return tmp_path


def replay(tree: Path, avail: int, **env: str) -> subprocess.CompletedProcess[str]:
    e = {k: v for k, v in os.environ.items() if k not in ("MIN_AVAIL", "MODES", "REPEAT")}
    e |= {"AVAIL": str(avail), "JOBS": str(tree / "jobs.txt"), **env}
    cmd = ["bash", str(tree / "tools/test/replay.sh"), str(tree / "cap")]
    return subprocess.run(cmd, env=e, capture_output=True, text=True, timeout=60, check=False)


@pytest.mark.parametrize(("avail", "starts"), [(8200, False), (8500, True), (16000, True)])
def test_the_memory_floor(tree: Path, avail: int, starts: bool) -> None:
    r = replay(tree, avail)
    assert (r.returncode == 0) == starts, r.stdout + r.stderr  # dbf523bc
    if not starts:
        assert "need 8500" in r.stderr and not (tree / "jobs.txt").exists()


def test_min_avail_moves_the_floor(tree: Path) -> None:
    assert replay(tree, 8200, MIN_AVAIL="8000").returncode == 0


def test_serial_and_chunked_one_job_each(tree: Path) -> None:
    assert replay(tree, 9000).returncode == 0
    jobs = (tree / "jobs.txt").read_text().splitlines()
    assert jobs == ["job replay-serial MKW_REPLAY_PAR=0", "job replay-par MKW_REPLAY_PAR=1"]


def test_a_runtime_newer_than_the_build_stops(tree: Path) -> None:
    old = time.time() - 30
    os.utime(tree / "build/mkw", (old, old))
    (tree / "runtime/a.c").touch()
    r = replay(tree, 9000)
    assert r.returncode == 1 and "build first" in r.stderr
