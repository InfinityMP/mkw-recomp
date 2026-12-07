"""Texture copy regions of runtime/gfx/vk/exec/vk_exec_xfer.c, cut from the real source with the texture formats and
images scripted:

- sub_extent_blocks: a compressed buffer-to-image copy covers whole blocks, or reaches the level's edge (Vulkan VUIDs
  00207/00208): MKW copies 511x511 texels of BC7 into a 512x512 level (98e8b0a8); an uncompressed or ASTC-decoded
  region is kept as it is.
- sub_resolve: a copy of a level below the ones dropped from a huge image is skipped, and a kept level is moved down
  by the levels dropped (4a5fa6a1: Adreno / Turnip); a region outside its level, a texture expanded or decoded on
  upload, or depth-stencil, is skipped; a zero size defaults to the rest of the level where the caller asks.

Usage: uv run pytest tests/runtime/gfx/vk/exec/test_vk_exec_xfer.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/exec/vk_exec_xfer.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t VkImageAspectFlags;
enum { VK_IMAGE_ASPECT_COLOR_BIT = 1, VK_IMAGE_ASPECT_DEPTH_BIT = 2, VK_IMAGE_ASPECT_STENCIL_BIT = 4 };
enum { VK_IMAGE_TYPE_1D, VK_IMAGE_TYPE_2D, VK_IMAGE_TYPE_3D };
typedef struct { uint32_t width, height, depth; } VkExtent3D;
typedef struct { uint32_t aspect, drop, width, height, depth, levels, layers, type; } VkTexImage;
typedef struct { struct { int format; } d; } tex_t;
typedef struct { uint8_t set_levels, set_layers; uint32_t base_level, min_layer; } view_t;
typedef struct { int xoffset, yoffset, zoffset, width, height, depth; } NVNcopyRegion;
typedef struct { int vk, ideal, expand_rgb, astc_bw, astc_bh; } TexVkFormat;
enum { W_FORMAT, W_REGION };
#define warn_once(w, ...) (printf("skip: " __VA_ARGS__), printf("\n"))
static void rt_log(const char *f, ...) { printf("log: %.22s\n", f); }   // which line, not its numbers
static int32_t plat_inc32(volatile int32_t *p) { return ++*p; }

// formats: 1 RGBA8, 2 BC7 (4x4 blocks of 16 bytes), 3 ASTC 8x8 decoded on upload, 4 RGB expanded on upload
static int tex_vk_format(int f, TexVkFormat *o) {
    *o = (TexVkFormat){f, f, f == 4, f == 3 ? 8 : 0, f == 3 ? 8 : 0};
    return f >= 1 && f <= 4;
}
static int nvn_fmt_bpb(int f, int *bw, int *bh) {
    *bw = *bh = f == 2 ? 4 : f == 3 ? 8 : 1;
    return f == 2 || f == 3 ? 16 : 4;
}
static VkTexImage image = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 512, 512, 1, 10, 1, VK_IMAGE_TYPE_2D};
static const VkTexImage *vk_texture_get(const tex_t *t) { (void)t; return &image; }

#include "xfer.inc"

int main(int argc, char **argv) {
    // argv: format, drop, view level, x y w h, defaults_to_level
    tex_t t = {{atoi(argv[1])}};
    image.drop = (uint32_t)atoi(argv[2]);
    view_t v = {1, 0, (uint32_t)atoi(argv[3]), 0};
    NVNcopyRegion r = {atoi(argv[4]), atoi(argv[5]), 0, atoi(argv[6]), atoi(argv[7]), 1};
    Sub s;
    if (!sub_resolve(&t, &v, 1, &r, argc > 8, &s, 1)) return printf("none\n"), 0;
    VkExtent3D e = sub_extent(&s), b = sub_extent_blocks(&s);
    printf("level %u at %d,%d %ux%u blocks %ux%u\n", s.level, s.x, s.y, e.width, e.height, b.width, b.height);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = (
        srccut.function(SOURCE, "static uint32_t max1(")
        + srccut.between(SOURCE, "typedef struct {\n    const VkTexImage *img;", "// Resolves tex, its view")
        + srccut.function(SOURCE, "static int sub_resolve(")
        + srccut.function(SOURCE, "static VkExtent3D sub_extent(")
        + srccut.function(SOURCE, "static VkExtent3D sub_extent_blocks(")
    )
    flags = ("-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function")
    return srccut.build(tmp_path_factory.mktemp("vk_exec_xfer"), HARNESS, {"xfer.inc": cut}, flags=flags)


def out(exe: Path, *args: str) -> list[str]:
    r = srccut.run(exe, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


@pytest.mark.parametrize(
    ("args", "line"),
    [
        (("2", "0", "0", "0", "0", "511", "511"), "level 0 at 0,0 511x511 blocks 512x512"),  # BC7 511 of 512
        (("2", "0", "0", "8", "0", "5", "4"), "level 0 at 8,0 5x4 blocks 8x4"),  # within the level
        (("2", "0", "7", "0", "0", "3", "3"), "level 7 at 0,0 3x3 blocks 4x4"),  # level 7 is 4x4
        (("2", "0", "9", "0", "0", "1", "1"), "level 9 at 0,0 1x1 blocks 1x1"),  # 1x1: the level's edge
        (("1", "0", "0", "0", "0", "511", "511"), "level 0 at 0,0 511x511 blocks 511x511"),  # uncompressed
        (("3", "0", "0", "0", "0", "511", "511"), "level 0 at 0,0 511x511 blocks 511x511"),  # ASTC decoded
    ],
)
def test_compressed_copies_cover_whole_blocks(exe: Path, args: tuple[str, ...], line: str) -> None:
    assert out(exe, *args) == [line]


def test_a_level_below_the_dropped_ones_is_skipped(exe: Path) -> None:
    assert out(exe, "1", "2", "1", "0", "0", "16", "16") == ["log: vk: copy touches level", "none"]


def test_a_kept_level_moves_down_by_the_dropped(exe: Path) -> None:
    # NVN level 3 of an image whose first 2 levels were dropped: image level 1 (256x256)
    assert out(exe, "1", "2", "3", "0", "0", "256", "256") == ["level 1 at 0,0 256x256 blocks 256x256"]


def test_regions_outside_the_level_or_formats_not_copied_are_skipped(exe: Path) -> None:
    assert out(exe, "1", "0", "1", "200", "0", "100", "10")[-1] == "none"  # past 256
    assert out(exe, "4", "0", "0", "0", "0", "8", "8") == [
        "skip: copy of format 0x4 texture (decoded or expanded on upload): skipped",
        "none",
    ]


def test_zero_size_defaults_to_the_rest_of_the_level(exe: Path) -> None:
    assert out(exe, "1", "0", "1", "56", "0", "0", "0", "rest") == ["level 1 at 56,0 200x256 blocks 200x256"]
    assert out(exe, "1", "0", "1", "56", "0", "0", "0")[-1] == "none"
