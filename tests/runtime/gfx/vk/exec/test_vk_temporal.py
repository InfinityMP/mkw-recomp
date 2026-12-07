"""Sizes the temporal upscaler (DLSS, FSR) works with in runtime/gfx/vk/exec/vk_temporal.c, cut from the real source
(functions, and the sections of run_upscaler and dlss_feature between their comments):

- split_target: three- and four-player views share the full-size upscale image with one dispatch per quadrant, each
  upscaled into its quadrant, not the whole image (#949); two players (no upscale), a scene at full resolution or a
  frame that is not a quadrant's share keep the whole target.
- the upscaler's picture above 16:9: DLSS keeps one ratio for both sides, so it upscales to the scene's shape at the
  output's height and the blit stretches the rest (#893: 1120x630 into 2520x1080 failed every evaluation); within 3 %
  it is the same shape; FSR keeps the output's.
- the DLSS feature's render size is the setting's share of the game's screen, not of the retargeted output (#952:
  2628x1479 for 1707x960 frames failed every evaluation), within the frame and the output; a share that would be DLAA
  for a frame that is not gets the frame's own size.

Usage: uv run pytest tests/runtime/gfx/vk/exec/test_vk_temporal.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/exec/vk_temporal.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint32_t w, h; } Img;
enum { VK_TMP_OFF, VK_TMP_DLSS, VK_TMP_FSR };
static struct { int engine; } T;
static int permille;
static int romfs_resolution_scene_permille(void) { return permille; }
static int vk_tmp_scene_permille(void) { return permille; }

#include "fns.inc"

static void shape(uint32_t w, uint32_t h, uint32_t ow, uint32_t oh) {
#include "shape.inc"
    printf("%ux%u\n", uw, uh);
}
static void feature(uint32_t w, uint32_t h, uint32_t sw, uint32_t sh, uint32_t ow, uint32_t oh) {
#include "feature.inc"
    printf("%ux%u\n", mw, mh);
}

int main(int argc, char **argv) {
    (void)argc;
    const char *s = argv[1];
    permille = atoi(argv[2]);
    uint32_t a[6] = {0};
    for (int i = 0; i < 6 && 3 + i < argc; i++) a[i] = (uint32_t)atoi(argv[3 + i]);
    if (!strcmp(s, "split")) {
        Img in = {a[0], a[1]}, out = {a[2], a[3]};
        int r = split_target(&in, &out);
        printf("%d %ux%u\n", r, out.w, out.h);
    }
    if (!strcmp(s, "shape")) T.engine = (int)a[4], shape(a[0], a[1], a[2], a[3]);
    if (!strcmp(s, "feature")) feature(a[0], a[1], a[2], a[3], a[4], a[5]);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {
        "fns.inc": srccut.function(SOURCE, "static int split_target(const Img *in, Img *out) {")
        + srccut.function(SOURCE, "static int perf_quality("),
        "shape.inc": srccut.between(SOURCE, "    uint32_t uw = ow, uh = oh;", "    // the camera: this frame's"),
        "feature.inc": srccut.between(SOURCE, "    int pm = vk_tmp_scene_permille();", "    ftick++;"),
    }
    flags = ("-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function")
    return srccut.build(tmp_path_factory.mktemp("vk_temporal"), HARNESS, cuts, flags=flags)


def out(exe: Path, *args: object) -> str:
    r = srccut.run(exe, *map(str, args))
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize(
    ("pm", "inp", "target", "line"),
    [
        (667, (640, 360), (1920, 1080), "1 960x540"),  # four players at 1080p quality: a quadrant each (#949)
        (667, (1280, 720), (1920, 1080), "0 1920x1080"),  # one view: the whole image
        (1000, (640, 360), (1920, 1080), "0 1920x1080"),  # full resolution: no upscale
        (667, (500, 360), (1920, 1080), "0 1920x1080"),  # not a quadrant's share
    ],
)
def test_split_screen_views_upscale_into_their_quadrant(exe: Path, pm: int, inp, target, line: str) -> None:
    assert out(exe, "split", pm, *inp, *target) == line


@pytest.mark.parametrize(
    ("args", "line"),
    [
        ((1120, 630, 2520, 1080, 1), "1920x1080"),  # #893: the scene's 16:9 at the output's height
        ((1280, 720, 1920, 1080, 1), "1920x1080"),  # same shape
        ((832, 464, 1280, 720, 1), "1280x720"),  # within 3 %: the dynamic resolution's rounding
        ((1280, 720, 1920, 1200, 1), "1920x1080"),  # taller output: the scene's shape at its width
        ((1120, 630, 2520, 1080, 2), "2520x1080"),  # FSR: the output's
    ],
)
def test_dlss_upscales_to_the_scenes_shape(exe: Path, args, line: str) -> None:
    assert out(exe, "shape", 0, *args) == line


@pytest.mark.parametrize(
    ("pm", "args", "line"),
    [
        (667, (1707, 960, 2560, 1440, 3940, 2216), "1708x961"),  # #952: of the screen, not the retargeted output
        (667, (1280, 720, 2560, 1440, 2560, 1440), "1708x961"),  # a smaller frame runs on the setting's feature
        (500, (1707, 960, 2560, 1440, 3940, 2216), "1707x960"),  # never under the frame
        (1000, (2560, 1440, 2560, 1440, 3840, 1820), "2560x1440"),  # "native" of a screen under a retargeted output
        (1000, (1280, 720, 1280, 720, 1300, 730), "1280x720"),  # DLAA's band for a frame that is in it
        (0, (1600, 900, 2560, 1440, 2560, 1440), "1600x900"),  # no setting: the frame's
    ],
)
def test_dlss_feature_render_size(exe: Path, pm: int, args, line: str) -> None:
    assert out(exe, "feature", pm, *args) == line
