"""The native Get Mods page (runtime/ui/pages: get_mods_view.cpp, get_mods_parse.cpp) without a window, GPU, process or
runtime: test_get_mods.cpp is built with the page's drawing and parsing files (not get_mods.cpp and get_mods_gb.cpp,
which bind them to the runtime and the network), the UI kit's sources, ImGui's four .cpp files and the rasteriser of
tests/_lib/ui. It checks the reading of gamebanana.py's lines, drives the page over a fake GameBanana source through
the kit's input (the orders, the search through the on-screen keyboard, the pages, the categories, the NSFW choice and
what the pictures are asked as, a mod's drawer, its screenshots enlarged, an install behind its question, its progress
and its end, the 1-Click link, a failed list) and compares the page with golden PNGs in golden/ beside it
(pages_get_mods*.png). A failed comparison leaves <name>.actual.png and <name>.diff.png in the test's temporary folder
(printed on failure).

Compiler: $CXX, else clang++, else g++, else `zig c++` (MKW_ZIG or zig on PATH). The page's files must build without a
warning under -Wall -Wextra. Regenerate the goldens with UPDATE_GOLDEN=1 (rewritten in place, then compressed here: the
harness writes PNGs uncompressed); look at the PNGs before committing them. MKW_UI_PAGES_FULL=<folder> also writes
every picture at 1920 x 1080 there, to look at.

Usage: uv run pytest tests/runtime/ui/pages/get_mods/test_get_mods.py
"""

from pathlib import Path

import pytest

import uibuild
from ui_sources import src, tree

PAGES = uibuild.ROOT / "runtime/ui/pages"
GOLDEN = uibuild.ROOT / "tests/runtime/ui/pages/golden"
VIEWS = ["get_mods_view.cpp", "get_mods_parse.cpp"]


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cxx = uibuild.find_cxx()
    if not cxx:
        pytest.skip("no C++ compiler (set CXX, or install clang++ or zig)")
    work = tmp_path_factory.mktemp("test_get_mods")
    base, log = uibuild.base(cxx)
    # runtime/plugin: mkw_plugin.h, the recorder's row (plain C, nothing of the runtime behind it)
    incs = [*uibuild.kit_includes(), *tree(PAGES), uibuild.ROOT / "runtime/plugin"]
    srcs = [*(src(PAGES, v) for v in VIEWS), Path(__file__).with_name("test_get_mods.cpp")]
    mine, log2 = uibuild.compile_all(cxx, uibuild.CXXFLAGS, srcs, incs)
    # Our own files build warning-free (ImGui's and the kit's own warnings are not these pages' to chase).
    ours = uibuild.our_warnings(log + log2, (*(str(src(PAGES, v)) for v in VIEWS), "get_mods_view.h", "get_mods_parse.h", "test_get_mods.cpp"))
    assert not ours, "\n".join(ours)
    return uibuild.link(cxx, base + mine, work / "test_get_mods")


def test_pages_get_mods(exe: Path) -> None:
    uibuild.run_golden(exe, GOLDEN, ("pages_get_mods*.png",), "MKW_UI_PAGES_FULL")
