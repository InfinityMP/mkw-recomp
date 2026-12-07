"""tools/run/job.sh without the host's job runner, with systemctl and systemd-run stood in on PATH:

- a user systemd that answers show-environment gets the run in a unit capped at JOB_MEM (7G) without swap, also on a
  "degraded" session where is-system-running fails (40d5a613); the display variables go with it (e72a5f0a: a run
  started with nohup, no cap, stalled the desktop at its boot).
- run is a scope named after the run, start a service; without a user systemd the command runs as is.

Usage: uv run pytest tests/tools/run/test_job.py
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="a bash script for Linux")

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/run/job.sh"

# systemctl: show-environment answers when SYSTEMD_UP is 1; is-system-running says "degraded" and fails, as on a
# desktop with a failed unit. systemd-run prints its arguments.
SYSTEMCTL = """#!/usr/bin/env bash
case "$*" in
  *show-environment*) [ "${SYSTEMD_UP:-1}" = 1 ] ;;
  *is-system-running*) echo degraded; exit 1 ;;
  *) exit 1 ;;
esac
"""
SYSTEMD_RUN = '#!/usr/bin/env bash\necho "systemd-run $*"\n'


@pytest.fixture
def path(tmp_path: Path) -> Path:
    for name, text in (("systemctl", SYSTEMCTL), ("systemd-run", SYSTEMD_RUN)):
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    return tmp_path


def job(path: Path, *args: str, **env: str) -> str:
    drop = ("JOB_RUNNER", "JOB_MEM", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE")
    base = {k: v for k, v in os.environ.items() if k not in drop}
    e = {**base, "PATH": f"{path}:/usr/bin:/bin", "JOB_RUNNER": str(path / "none"), **env}
    r = subprocess.run(["bash", str(SOURCE), *args], env=e, capture_output=True, text=True, timeout=30, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_a_run_goes_into_a_capped_scope_on_a_degraded_session(path: Path) -> None:
    out = job(path, "run", "race", "echo", "hi", DISPLAY=":1")  # 40d5a613
    assert out.startswith("systemd-run --user --quiet --collect -p MemoryMax=7G -p MemorySwapMax=0 -E DISPLAY --scope")
    assert "--unit=job-race-" in out and out.endswith(" echo hi")


def test_a_start_is_a_service_with_the_cap_given(path: Path) -> None:
    out = job(path, "start", "race", "sleep", "1", JOB_MEM="2G")
    assert "-p MemoryMax=2G" in out and "--same-dir --unit=job-race sleep 1" in out  # e72a5f0a


def test_without_a_user_systemd_the_command_runs_as_is(path: Path) -> None:
    assert job(path, "run", "race", "echo", "hi", SYSTEMD_UP="0") == "hi"
