"""The native Settings and Mods pages (runtime/ui/pages) without a window, GPU, runtime or mod:
test_pages_settings_mods.cpp is built with the pages' UI-free and drawing files (settings_rows.cpp, settings_view.cpp,
mods_view.cpp; not settings.cpp and mods.cpp, which bind them to the runtime), the UI kit's sources, ImGui's four .cpp
files and the rasteriser of tests/_lib/ui. It checks the settings rows' logic (the recorder's row copied, what a
press sends, which rows show), drives both pages over fake sources through the kit's input (tabs, the cascade of a
switch and its dependents, locked rows, sliders, the reset's question, a binding's capture; filters, switches, the
drawer, Options, Delete, the import's steps, a conflict) and compares the pages with golden PNGs in golden/ beside it
(pages_settings*.png, pages_mods*.png). A failed comparison leaves <name>.actual.png and <name>.diff.png in the test's
temporary folder (printed on failure).

Compiler: $CXX, else clang++, else g++, else `zig c++` (MKW_ZIG or zig on PATH). The pages' files must build without a
warning under -Wall -Wextra. Regenerate the goldens with UPDATE_GOLDEN=1 (rewritten in place, then compressed here: the
harness writes PNGs uncompressed); look at the PNGs before committing them. MKW_UI_PAGES_FULL=<folder> also writes
every picture at 1920 x 1080 there, to look at.

Usage: uv run pytest tests/runtime/ui/pages/test_pages_settings_mods.py
"""

from pathlib import Path

import pytest

import uibuild
from ui_sources import src, tree

PAGES = uibuild.ROOT / "runtime/ui/pages"
GOLDEN = uibuild.ROOT / "tests/runtime/ui/pages/golden"
VIEWS = ["settings_rows.cpp", "settings_view.cpp", "mods_view.cpp", "mods_meta.cpp", "explorer.cpp"]


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cxx = uibuild.find_cxx()
    if not cxx:
        pytest.skip("no C++ compiler (set CXX, or install clang++ or zig)")
    work = tmp_path_factory.mktemp("test_pages_settings_mods")
    base, log = uibuild.base(cxx)
    # runtime/plugin: mkw_plugin.h, the recorder's row (plain C, nothing of the runtime behind it)
    incs = [*uibuild.kit_includes(), *tree(PAGES), uibuild.ROOT / "runtime/plugin"]
    srcs = [*(src(PAGES, v) for v in VIEWS), Path(__file__).with_name("test_pages_settings_mods.cpp")]
    mine, log2 = uibuild.compile_all(cxx, uibuild.CXXFLAGS, srcs, incs)
    # Our own files build warning-free (ImGui's and the kit's own warnings are not these pages' to chase).
    ours = uibuild.our_warnings(log + log2, (*(str(src(PAGES, v)) for v in VIEWS), "settings_rows.h", "settings_view.h", "mods_view.h", "mods_meta.h", "test_pages_settings_mods.cpp"))
    assert not ours, "\n".join(ours)
    return uibuild.link(cxx, base + mine, work / "test_pages_settings_mods")


def test_ui_pages_settings_mods(exe: Path) -> None:
    uibuild.run_golden(exe, GOLDEN, ("pages_settings*.png", "pages_mods*.png"), "MKW_UI_PAGES_FULL")
