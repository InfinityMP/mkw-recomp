"""The native UI's file explorer (runtime/ui/pages/explorer/explorer.cpp) without a window, GPU, runtime or disk:
test_explorer.cpp is built with explorer.cpp (not explorer_fs.cpp, which binds it to the machine), the UI kit's
sources, ImGui's four .cpp files and the rasteriser of tests/_lib/ui. It checks the path rules, drives the explorer
over a fake disk through the kit's input (where it opens, A into a folder, B back and out, a file and a folder picked,
Y, LB / RB, Start for the system's file manager, a folder gone or refused, the browse mode's floor) and compares it with
golden PNGs in golden/ beside it (pages_explorer*.png). A failed comparison leaves <name>.actual.png and <name>.diff.png in the test's
temporary folder (printed on failure).

Compiler: $CXX, else clang++, else g++, else `zig c++` (MKW_ZIG or zig on PATH). The pages' files must build without a
warning under -Wall -Wextra. Regenerate the goldens with UPDATE_GOLDEN=1 (rewritten in place, then compressed here: the
harness writes PNGs uncompressed); look at the PNGs before committing them. MKW_UI_PAGES_FULL=<folder> also writes
every picture at 1920 x 1080 there, to look at.

Usage: uv run pytest tests/runtime/ui/pages/explorer/test_explorer.py
"""

from pathlib import Path

import pytest

import uibuild
from ui_sources import src, tree

PAGES = uibuild.ROOT / "runtime/ui/pages"
GOLDEN = uibuild.ROOT / "tests/runtime/ui/pages/golden"
VIEWS = ["explorer.cpp"]


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cxx = uibuild.find_cxx()
    if not cxx:
        pytest.skip("no C++ compiler (set CXX, or install clang++ or zig)")
    work = tmp_path_factory.mktemp("test_explorer")
    base, log = uibuild.base(cxx)
    # runtime/plugin: mkw_plugin.h, the recorder's row (plain C, nothing of the runtime behind it)
    incs = [*uibuild.kit_includes(), *tree(PAGES), uibuild.ROOT / "runtime/plugin"]
    srcs = [*(src(PAGES, v) for v in VIEWS), Path(__file__).with_name("test_explorer.cpp")]
    mine, log2 = uibuild.compile_all(cxx, uibuild.CXXFLAGS, srcs, incs)
    # Our own files build warning-free (ImGui's and the kit's own warnings are not these pages' to chase).
    ours = uibuild.our_warnings(log + log2, (*(str(src(PAGES, v)) for v in VIEWS), "explorer.h", "test_explorer.cpp"))
    assert not ours, "\n".join(ours)
    return uibuild.link(cxx, base + mine, work / "test_explorer")


def test_pages_explorer(exe: Path) -> None:
    uibuild.run_golden(exe, GOLDEN, ("pages_explorer*.png",), "MKW_UI_PAGES_FULL")
