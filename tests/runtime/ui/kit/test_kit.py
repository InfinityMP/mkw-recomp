"""The UI kit (runtime/ui/kit) without a window, GPU or back end: test_kit.cpp is built with the kit's sources, ImGui's
four .cpp files and the rasteriser of tests/_lib/ui, then checks the kit's logic (theme contrast, stage fit, wrap
and trim, toast timing, focus and navigation, pointer taps and drags, the modal stack, the on-screen keyboard, the
controllers' families and glyphs) and compares every page of the kit's gallery with a golden PNG in golden/ beside it
(kit_*.png). A failed comparison leaves <name>.actual.png and <name>.diff.png in the test's temporary folder (printed
on failure).

Compiler: $CXX, else clang++, else g++, else `zig c++` (MKW_ZIG or zig on PATH). The kit's own files must build
without a warning under -Wall -Wextra. Regenerate the goldens with UPDATE_GOLDEN=1 (rewritten in place, then
compressed here: the harness writes PNGs uncompressed, 2 MB a page); look at the PNGs before committing them.
MKW_UI_KIT_FULL=<folder> also writes every page at 1920 x 1080 there, to look at.

Usage: uv run pytest tests/runtime/ui/kit/test_kit.py
"""

from pathlib import Path

import pytest

import uibuild

GOLDEN = Path(__file__).resolve().parent / "golden"


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cxx = uibuild.find_cxx()
    if not cxx:
        pytest.skip("no C++ compiler (set CXX, or install clang++ or zig)")
    work = tmp_path_factory.mktemp("ui_kit")
    base, log = uibuild.base(cxx)
    mine, log2 = uibuild.compile_all(cxx, uibuild.CXXFLAGS, [Path(__file__).with_name("test_kit.cpp")],
                                     uibuild.kit_includes())  # fmt: skip
    # Our own files build warning-free (ImGui's own warnings are not ours to chase).
    ours = uibuild.our_warnings(log + log2, (str(uibuild.KIT), str(uibuild.HARNESS), "test_kit.cpp"))
    assert not ours, "\n".join(ours)
    return uibuild.link(cxx, base + mine, work / "test_kit")


def test_ui_kit(exe: Path) -> None:
    uibuild.run_golden(exe, GOLDEN, ("kit_*.png",), "MKW_UI_KIT_FULL")
