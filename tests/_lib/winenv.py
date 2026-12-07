"""The environment the tests that run a Windows program under Wine give it: one Wine prefix kept in
build/test-cache/wine (a new one per run spent ~20 of a test's 23 s in wineboot, 07/12/2026), created when missing, no
display and no Mono or Gecko prompts.

    env = {**os.environ, **winenv.wine_env()}

Why the folder is made here: Wine refuses a WINEPREFIX whose folder does not exist ("wine: chdir to ... No such file
or directory"), which a fresh clone or worktree has not (07/12/2026, four tests failing in a new worktree).
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PREFIX = ROOT / "build/test-cache/wine"


def wine_env() -> dict[str, str]:
    PREFIX.mkdir(parents=True, exist_ok=True)
    return {
        "WINEPREFIX": str(PREFIX),
        "WINEDEBUG": "-all",
        "DISPLAY": "",
        "WAYLAND_DISPLAY": "",
        "WINEDLLOVERRIDES": "mscoree,mshtml=;winemenubuilder.exe=d",
    }
