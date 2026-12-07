"""The headless rasteriser of Dear ImGui draw data (tests/_lib/ui/raster.cpp, golden.cpp) that the UI kit's
golden-image tests stand on: built with ImGui's four .cpp files and test_raster.cpp, it draws shapes, text, a clipped
rectangle and the fill rule's shared edge on a context with no back end and compares each with a PNG in
golden/ beside it. A failed comparison leaves <name>.actual.png and <name>.diff.png in the test's temporary
folder (printed on failure).

Compiler: $CXX, else clang++, else g++, else `zig c++` (MKW_ZIG or zig on PATH). Regenerate the goldens with
UPDATE_GOLDEN=1 (they are rewritten in place; review the PNGs before committing).

Usage: uv run pytest tests/_lib/ui/test_raster.py
"""

import subprocess
from pathlib import Path

import pytest

import uibuild

GOLDEN = Path(__file__).resolve().parent / "golden"


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cxx = uibuild.find_cxx()
    if not cxx:
        pytest.skip("no C++ compiler (set CXX, or install clang++ or zig)")
    work = tmp_path_factory.mktemp("ui_raster")
    base, log = uibuild.compile_all(cxx, uibuild.CXXFLAGS, uibuild.harness(), uibuild.kit_includes())
    mine, log2 = uibuild.compile_all(cxx, uibuild.CXXFLAGS, [uibuild.HARNESS / "test_raster.cpp"],
                                     uibuild.kit_includes())  # fmt: skip
    # Our own files build warning-free (ImGui's own warnings are not ours to chase).
    ours = uibuild.our_warnings(log + log2, (str(uibuild.HARNESS), "test_raster.cpp"))
    assert not ours, "\n".join(ours)
    return uibuild.link(cxx, base + mine, work / "test_raster")


def test_ui_raster(exe: Path) -> None:
    out_dir = exe.parent / "out"
    r = subprocess.run([str(exe), str(GOLDEN), str(out_dir)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"{r.stdout}{r.stderr}\n(diff images in {out_dir})"
    assert r.stdout.strip().endswith("ok")
