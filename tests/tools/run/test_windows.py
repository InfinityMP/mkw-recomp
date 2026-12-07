"""tools/run/windows.py, the bounded native Windows run, over a fake game process (its Popen replaced) on any system:

- the name, --env, --seconds/--timeout and, for a race, --why are checked before anything starts; a race also goes
  through need.py's refusals (MKW_RUN_NEED) and the game's profile lock, so a second instance's message box cannot
  eat the whole unattended timeout.
- a race sets the time-trial hooks (MKW_QUICK_RACE, MKW_SEQ_*, MKW_TRACE=perf,present, MKW_GPU_GUARD...) and asks
  the game for 30 s more than the window; --env adds to or overrides them; the other modes pass --<mode>.
- the log and NAME.json go to the run folder and an existing run is never overwritten; the manifest keeps the command,
  the MKW_ environment, the exit code, and 124 with timed_out when the game outlives --timeout (it is killed).

The source is run from its text with __file__ in the repo (its sys.path points at tools/runner), so a copy with a fix
undone (tools/tests/undo_fix.py) is what runs.

Usage: uv run pytest tests/tools/run/test_windows.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import types

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/run/windows.py"


class FakeGame:
    """Stands for the game's process: records how it was started, writes a line to its log, exits with `code` or
    outlives any timeout when `hang`."""

    started: list[FakeGame] = []
    code = 0
    hang = False

    def __init__(self, command: list[str], cwd: Path, env: dict[str, str], stdout, stderr) -> None:  # noqa: ANN001
        self.command, self.cwd, self.env, self.pid, self.killed = command, cwd, env, 4242, False
        stdout.write(b"[host] fake game\n")
        FakeGame.started.append(self)

    def wait(self, timeout: float | None = None) -> int:
        if FakeGame.hang and not self.killed:
            raise subprocess.TimeoutExpired(self.command, timeout or 0)
        return 137 if self.killed else FakeGame.code

    def kill(self) -> None:
        self.killed = True


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):  # noqa: ANN201
    """main() of windows.py with Popen faked, the run folder in tmp_path and need.py's refusals as the test sets them."""
    monkeypatch.setenv("MKW_RUN_DIR", str(tmp_path / "run"))
    for k in [k for k in os.environ if k.startswith("MKW_") and k != "MKW_RUN_DIR"]:
        monkeypatch.delenv(k)
    monkeypatch.setattr(sys, "platform", "win32")
    msvcrt = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=lambda fd, mode, n: None)
    monkeypatch.setitem(sys.modules, "msvcrt", msvcrt)
    FakeGame.started, FakeGame.code, FakeGame.hang = [], 0, False
    # __file__ in the repo even for a copy of the source: its sys.path finds tools/runner from there
    ns: dict = {"__file__": str(ROOT / "tools/run/windows.py"), "__name__": "windows_under_test"}
    exec(compile(SOURCE.read_text(encoding="utf-8"), str(SOURCE), "exec"), ns)
    ns["subprocess"] = types.SimpleNamespace(
        Popen=FakeGame, TimeoutExpired=subprocess.TimeoutExpired, STDOUT=subprocess.STDOUT
    )
    monkeypatch.setattr(ns["need"], "refusals", lambda env, run_dir, name: ns.get("refuse", []))
    game = tmp_path / "game"
    game.mkdir()
    exe = game / "mkw.exe"
    exe.write_bytes(b"")

    def main(*argv: str) -> int:
        monkeypatch.setattr(sys, "argv", ["windows.py", *argv, "--exe", str(exe)])
        return ns["main"]()

    return types.SimpleNamespace(main=main, ns=ns, game=game, run=tmp_path / "run", msvcrt=msvcrt)


def refused(tool, *argv: str) -> None:  # noqa: ANN001
    with pytest.raises(SystemExit) as e:
        tool.main(*argv)
    assert e.value.code == 2
    assert not FakeGame.started


@pytest.mark.parametrize(
    "argv",
    [
        ("bad/name", "--why", "x"),
        ("ok", "--why", "x", "--env", "FOO=1"),  # not an MKW_ key
        ("ok", "--why", "x", "--env", "MKW_X"),  # no value
        ("ok", "--why", "x", "--env", "MKW_=1"),
        ("ok", "--why", "x", "--seconds", "0"),
        ("ok", "--why", "x", "--timeout", "-1"),
        ("ok",),  # a race without --why
    ],
)
def test_arguments_checked_before_anything_starts(tool, argv: tuple[str, ...]) -> None:  # noqa: ANN001
    refused(tool, *argv)


def test_not_on_linux(tool, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(sys, "platform", "linux")
    refused(tool, "ok", "--why", "x")


def test_need_refusals_stop_a_race(tool) -> None:  # noqa: ANN001
    tool.ns["refuse"] = ["need.py: MKW_RUN_NEED missing"]
    refused(tool, "r1", "--why", "x")
    tool.ns["refuse"] = ["need.py: MKW_RUN_NEED missing"]
    assert tool.main("p1", "--mode", "selftest") == 0  # only races go through need.py


def test_a_held_profile_lock_stops_a_race(tool) -> None:  # noqa: ANN001
    (tool.game / "profile").mkdir()
    (tool.game / "profile/instance.lock").write_bytes(b"\0")

    def held(fd: int, mode: int, n: int) -> None:
        raise OSError("locked")

    tool.msvcrt.locking = held
    refused(tool, "r1", "--why", "x")


def test_race_settings_and_manifest(tool) -> None:  # noqa: ANN001
    code = tool.main("r1", "--why", "expect X", "--seconds", "20", "--env", "MKW_TRACE=perf", "--env", "MKW_AB=6")
    assert code == 0
    (game,) = FakeGame.started
    assert game.command[1:] == ["--seconds", "50"]  # the window and 30 s to reach the race
    assert Path(game.cwd) == tool.game
    env = game.env
    assert env["MKW_QUICK_RACE"] == "tt" and env["MKW_SEQ_EXIT"] == "20" and env["MKW_GPU_GUARD"] == "1"
    assert env["MKW_TRACE"] == "perf" and env["MKW_AB"] == "6"  # --env overrides and adds
    assert Path(env["MKW_GAME_DIR"]) == tool.game
    manifest = json.loads((tool.run / "r1.json").read_text(encoding="utf-8"))
    assert manifest["why"] == "expect X" and manifest["exit_code"] == 0 and not manifest["timed_out"]
    assert all(k.startswith("MKW_") for k in manifest["environment"])
    assert (tool.run / "r1.log").read_bytes() == b"[host] fake game\n"


def test_other_modes_pass_their_flag_and_no_race_hooks(tool) -> None:  # noqa: ANN001
    FakeGame.code = 3
    assert tool.main("p1", "--mode", "probe-vkexec") == 3
    (game,) = FakeGame.started
    assert game.command[1:] == ["--probe-vkexec"]
    assert "MKW_QUICK_RACE" not in game.env


def test_an_existing_run_is_kept(tool) -> None:  # noqa: ANN001
    tool.run.mkdir(parents=True)
    (tool.run / "r1.log").write_text("evidence", encoding="utf-8")
    refused(tool, "r1", "--why", "x")
    assert (tool.run / "r1.log").read_text(encoding="utf-8") == "evidence"


def test_a_game_past_its_timeout_is_killed(tool) -> None:  # noqa: ANN001
    FakeGame.hang = True
    assert tool.main("t1", "--mode", "selftest", "--timeout", "5") == 124
    assert FakeGame.started[0].killed
    manifest = json.loads((tool.run / "t1.json").read_text(encoding="utf-8"))
    assert manifest["timed_out"] and manifest["exit_code"] == 124
