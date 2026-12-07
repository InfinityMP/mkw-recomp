"""The native UI's smaller core pages (runtime/ui/pages: setup, update, profiles, whats_new, about, tools, titles)
without a window, GPU or runtime: test_pages_misc.cpp is built with the pages' drawing files (*_view.cpp, pages_titles.cpp),
the UI kit's sources, ImGui's four .cpp files and the rasteriser of tests/_lib/ui. Each page is fed a fake snapshot of
the state the runtime would give it; the test checks what a press answers (the setup's start and cancel, the update's
buttons, a profile's rename through the on-screen keyboard and its removal behind a question, the tools' jobs) and
compares every page with a golden PNG in golden/ beside it (pages_misc_*.png). A failed comparison leaves <name>.actual.png
and <name>.diff.png in the test's temporary folder (printed on failure).

menu_text is the English of i18n/ui/mkw.pot: the test writes it into stub_text.cpp, so the pages' own text is what is
drawn, and a changed English text is a changed golden. Regenerate the goldens with UPDATE_GOLDEN=1 (rewritten in place,
then compressed) and look at the PNGs before committing them.

Compiler: $CXX, else clang++, else g++, else `zig c++` (MKW_ZIG or zig on PATH). The pages' files must build without a
warning under -Wall -Wextra.

Usage: uv run pytest tests/runtime/ui/pages/test_pages_misc.py
"""

from pathlib import Path

import pytest

import uibuild
from ui_sources import src, tree

PAGES = uibuild.ROOT / "runtime/ui/pages"
GOLDEN = uibuild.ROOT / "tests/runtime/ui/pages/golden"
VIEWS = [
    "setup_view.cpp",
    "update_view.cpp",
    "profiles_view.cpp",
    "whats_new_view.cpp",
    "whats_new_notes.cpp",
    "about_view.cpp",
    "tools_view.cpp",
    "pages_titles.cpp",
]


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cxx = uibuild.find_cxx()
    if not cxx:
        pytest.skip("no C++ compiler (set CXX, or install clang++ or zig)")
    work = tmp_path_factory.mktemp("ui_pages_misc")
    base, log = uibuild.base(cxx)
    rt = uibuild.ROOT / "runtime"
    incs = [*uibuild.kit_includes(), *tree(PAGES), rt, rt / "gfx/nvn/host", rt / "core/base"]
    srcs = [*(src(PAGES, v) for v in VIEWS), uibuild.menu_text_stub(), Path(__file__).with_name("test_pages_misc.cpp")]
    mine, log2 = uibuild.compile_all(cxx, uibuild.CXXFLAGS, srcs, incs)
    # Our own files build warning-free (ImGui's and the kit's own warnings are not these pages' to chase).
    ours = uibuild.our_warnings(log + log2, (str(PAGES), "test_pages_misc.cpp"))
    assert not ours, "\n".join(ours)
    return uibuild.link(cxx, base + mine, work / "test_pages_misc")


def test_pages_misc(exe: Path) -> None:
    uibuild.run_golden(exe, GOLDEN, ("pages_misc_*.png",))
