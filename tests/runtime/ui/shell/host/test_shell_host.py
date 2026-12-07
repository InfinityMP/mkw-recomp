"""The start screen's style at each font rebuild (runtime/ui/shell/host/shell_host.cpp BuildFonts), the lines cut from
the source with a model of ImGui's style: ScaleAllSizes truncates each size (ImTrunc), and NewFrame asserts once
WindowBorderHoverPadding is 0.

- each rebuild scales a fresh style, not the last one's: rescaling the live style shrank the sizes the look leaves
  alone at every resize, 4 -> 2 -> 1 -> 0, and ImGui aborted (5f7c6118, #1099).

Not here: the key events of Settings > Controls (f6f7cc21, #1080), inside the window's SDL event loop.

Usage: uv run pytest tests/runtime/ui/shell/host/test_shell_host.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/ui/shell/host/shell_host.cpp"

HARNESS = r"""
// C headers: the Windows CI's clang is older than the MSVC STL's <cstdio> accepts (STL1000)
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

struct ImGuiStyle {   // ImGui's defaults and its truncating ScaleAllSizes, for the sizes the look leaves alone
    float WindowBorderHoverPadding = 4.0f, WindowRounding = 0.0f;
    void ScaleAllSizes(float s) {
        WindowBorderHoverPadding = truncf(WindowBorderHoverPadding * s);
        WindowRounding = truncf(WindowRounding * s);
    }
};
namespace ImGui {
static ImGuiStyle live;
static ImGuiStyle &GetStyle() { return live; }
}
static void launcher_look_style(ImGuiStyle &s) { s.WindowRounding = 6.0f; }   // the look sets its own sizes

static void rebuild(float scale) {
#include "style.inc"
}

int main(int argc, char **argv) {   // SCALE...: one rebuild at each
    for (int i = 1; i < argc; i++) rebuild((float)atof(argv[i]));
    printf("%g %g\n", ImGui::GetStyle().WindowBorderHoverPadding, ImGui::GetStyle().WindowRounding);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "    ImGuiStyle style;", "    rt_log(\"launcher: fonts at")
    flags = ("-x", "c++", "-std=c++17", "-Wall", "-Werror", "-Wno-unused-function")
    return srccut.build(tmp_path_factory.mktemp("shell"), HARNESS, {"style.inc": cut}, flags=flags)


@pytest.mark.parametrize(
    ("scales", "says"),
    [
        (["0.67"], "2 4"),
        (["0.67", "0.58", "0.66"], "2 3"),  # 5f7c6118, #1099: the third rebuild of the report
        (["0.67", "0.58", "0.66", "1", "2"], "8 12"),
    ],
)
def test_each_rebuild_scales_a_fresh_style(exe: Path, scales: list[str], says: str) -> None:
    r = srccut.run(exe, *scales)
    assert r.returncode == 0 and r.stdout.strip() == says, r.stderr
