"""Windows file calls of runtime/platform/win32_fs.c under the profile lock and the texture cache, cut from the real
source and built against the real Win32 (natively in the Windows CI, with llvm-mingw and Wine on Linux):

- plat_file_lock: the first lock of a profile's file is taken (1) and a second one, while the first lives, is refused
  (0), so two games started on one profile do not commit over each other's save (ecdc1abf); a file that cannot be
  created is -1.
- plat_file_list: a folder with no file of the extension is listed and empty (1), not unlistable (0), so the texture
  cache's start pass knows its size and enforces its cap (f0529143, #960); a missing folder is 0.

Usage: uv run pytest tests/runtime/platform/test_win32_fs.py
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "runtime/platform/win32_fs.c"
MINGW = ROOT / "build/win/llvm-mingw/bin/x86_64-w64-mingw32-clang"

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#include <windows.h>

#define WPATH 2048
#include "fs.inc"

static int print_name(const char *name, void *ctx) {
    (*(int *)ctx)++;
    printf("%s\n", name);
    return 1;
}

int main(int argc, char **argv) {
    const char *s = argv[1], *p = argv[2];
    if (!strcmp(s, "lock")) {
        int a = plat_file_lock(p);
        int b = plat_file_lock(p);
        printf("%d %d\n", a, b);
    } else {
        int n = 0;
        int r = plat_file_list(p, ".bin", print_name, &n);
        printf("%d %d\n", r, n);
    }
    (void)argc;
    return 0;
}
"""


@pytest.fixture(scope="module")
def runner() -> list[str]:
    if os.name == "nt":
        return []
    if not (MINGW.exists() and shutil.which("wine")):
        pytest.skip("Win32 calls: Windows, or llvm-mingw (tools/build/windeps.py) and Wine")
    return [shutil.which("wine") or "wine"]


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory, runner: list[str]) -> Path:
    cut = "".join(
        srccut.function(SOURCE, head) for head in ("int widen(", "int plat_file_lock(", "int plat_file_list(")
    )
    return srccut.build(
        tmp_path_factory.mktemp("winfs"), HARNESS, {"fs.inc": cut}, cc=None if runner == [] else str(MINGW)
    )


def run(exe: Path, runner: list[str], *args: str) -> str:
    if not runner:
        r = srccut.run(exe, *args)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    env = {**os.environ, "WINEPREFIX": str(ROOT / "build/test-cache/wine"), "WINEDEBUG": "-all", "DISPLAY": "",
           "WAYLAND_DISPLAY": "", "WINEDLLOVERRIDES": "mscoree,mshtml=;winemenubuilder.exe=d"}  # fmt: skip
    # Wine's first process can start services that inherit a capture pipe: files do not wait for them
    with tempfile.TemporaryFile() as out:
        win = ["Z:" + a.replace("/", "\\") if a.startswith("/") else a for a in args]
        p = subprocess.run([*runner, str(exe), *win], env=env, stdout=out, stderr=subprocess.DEVNULL, timeout=120)
        out.seek(0)
        assert p.returncode == 0
        return out.read().decode().replace("\r\n", "\n").strip()


def test_a_profile_is_locked_once(exe: Path, runner: list[str], tmp_path: Path) -> None:
    assert run(exe, runner, "lock", str(tmp_path / "instance.lock")) == "1 0"  # ecdc1abf
    assert run(exe, runner, "lock", str(tmp_path / "missing/instance.lock")) == "-1 -1"


def test_a_folder_without_matches_is_listed_empty(exe: Path, runner: list[str], tmp_path: Path) -> None:
    (tmp_path / "other.txt").write_bytes(b"x")
    assert run(exe, runner, "list", str(tmp_path)) == "1 0"  # f0529143, #960
    (tmp_path / "a.bin").write_bytes(b"x")
    assert run(exe, runner, "list", str(tmp_path)).splitlines() == ["a.bin", "1 1"]
    assert run(exe, runner, "list", str(tmp_path / "missing")) == "0 0"
