"""The NVN sampler to Vulkan sampler translation of runtime/gfx/vk/tex/vk_tex_slots.c (make_sampler, compare_op), cut
from the real source with NVN's enums from runtime/gfx/nvn/procs/nvn.h and Vulkan's types stubbed:

- filters: the min filter's linear and mipmap halves; a sampler without mipmaps stays on its base level (maxLod is
  minLod + 0.25), a max LOD past 1000 is unclamped, and the bias is clamped to the device's limit.
- wrap modes: clamp and clamp to edge to edge; the mirror clamps to mirror clamp to edge only where the device has it
  (mirrored repeat otherwise); the border modes to the border, the three standard colours by name and any other as a
  custom colour only with customBorderColorWithoutFormat (transparent black otherwise).
- MKW_ANISO raises the anisotropy of linear mipmapped samplers only, capped at the device's limit; a compare sampler
  maps its function and takes no min/max reduction.

Usage: uv run pytest tests/runtime/gfx/vk/tex/test_vk_tex_slots.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/tex/vk_tex_slots.c"
NVN = ROOT / "runtime/gfx/nvn/procs/nvn.h"

HARNESS = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "nvn_enums.inc"
typedef struct { uint8_t minf, magf, ws, wt, wr, cmp_mode, cmp_func, reduction; float lod_min, lod_max, lod_bias, aniso,
                 border[4], lod_snap; } samp_par;

typedef enum { VK_FILTER_NEAREST, VK_FILTER_LINEAR } VkFilter;
enum { VK_SAMPLER_MIPMAP_MODE_NEAREST, VK_SAMPLER_MIPMAP_MODE_LINEAR };
typedef enum { VK_SAMPLER_ADDRESS_MODE_REPEAT, VK_SAMPLER_ADDRESS_MODE_MIRRORED_REPEAT, VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
               VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_BORDER, VK_SAMPLER_ADDRESS_MODE_MIRROR_CLAMP_TO_EDGE } VkSamplerAddressMode;
typedef enum { VK_COMPARE_OP_NEVER, VK_COMPARE_OP_LESS, VK_COMPARE_OP_EQUAL, VK_COMPARE_OP_LESS_OR_EQUAL,
               VK_COMPARE_OP_GREATER, VK_COMPARE_OP_NOT_EQUAL, VK_COMPARE_OP_GREATER_OR_EQUAL, VK_COMPARE_OP_ALWAYS } VkCompareOp;
enum { VK_BORDER_COLOR_FLOAT_TRANSPARENT_BLACK = 0, VK_BORDER_COLOR_FLOAT_OPAQUE_BLACK = 2,
       VK_BORDER_COLOR_FLOAT_OPAQUE_WHITE = 4, VK_BORDER_COLOR_FLOAT_CUSTOM_EXT = 1000287003 };
enum { VK_SAMPLER_REDUCTION_MODE_MIN = 1, VK_SAMPLER_REDUCTION_MODE_MAX = 2 };
enum { VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO = 31, VK_STRUCTURE_TYPE_SAMPLER_CUSTOM_BORDER_COLOR_CREATE_INFO_EXT = 2,
       VK_STRUCTURE_TYPE_SAMPLER_REDUCTION_MODE_CREATE_INFO = 3, VK_SUCCESS = 0, VK_TRUE = 1 };
#define VK_LOD_CLAMP_NONE 1000.0f
typedef int VkResult;
typedef uint64_t VkSampler;
typedef struct { int sType; const void *pNext; int borderColor_unused; union { float float32[4]; } customBorderColor; } VkSamplerCustomBorderColorCreateInfoEXT;
typedef struct { int sType; const void *pNext; int reductionMode; } VkSamplerReductionModeCreateInfo;
typedef struct {
    int sType; const void *pNext; VkFilter magFilter, minFilter; int mipmapMode;
    VkSamplerAddressMode addressModeU, addressModeV, addressModeW; float mipLodBias; int anisotropyEnable;
    float maxAnisotropy; int compareEnable; VkCompareOp compareOp; float minLod, maxLod; int borderColor;
} VkSamplerCreateInfo;
typedef struct { void *device; struct { struct { float maxSamplerLodBias, maxSamplerAnisotropy; } limits; } props; } VkCtx;
static struct { int init, mirror_clamp_edge, minmax, border_no_format; } sf = {1};
static void sampler_features(VkCtx *c) { (void)c; }
static const char *aniso = "0";
static const char *cfg_value(const char *k) { (void)k; return aniso; }
static void rt_fatal(const char *f, ...) { printf("fatal %s\n", f); exit(3); }
static VkResult vkCreateSampler(void *d, const VkSamplerCreateInfo *s, const void *a, VkSampler *out) {
    (void)d, (void)a;
    const int *next = s->pNext;
    int custom = -1, reduction = 0;
    for (; next; next = ((const VkSamplerReductionModeCreateInfo *)next)->pNext) {
        if (*next == VK_STRUCTURE_TYPE_SAMPLER_CUSTOM_BORDER_COLOR_CREATE_INFO_EXT)
            custom = (int)(((const VkSamplerCustomBorderColorCreateInfoEXT *)next)->customBorderColor.float32[0] * 100);
        if (*next == VK_STRUCTURE_TYPE_SAMPLER_REDUCTION_MODE_CREATE_INFO)
            reduction = ((const VkSamplerReductionModeCreateInfo *)next)->reductionMode;
    }
    printf("filter %d %d mip %d wrap %d %d %d lod %g %g bias %g aniso %d %g cmp %d %d border %d custom %d red %d\n",
           s->magFilter, s->minFilter, s->mipmapMode, s->addressModeU, s->addressModeV, s->addressModeW, s->minLod,
           s->maxLod, s->mipLodBias, s->anisotropyEnable, s->maxAnisotropy, s->compareEnable, s->compareOp,
           s->borderColor, custom, reduction);
    *out = 1;
    return VK_SUCCESS;
}

#include "slots.inc"

int main(int argc, char **argv) {
    VkCtx c = {0};
    c.props.limits.maxSamplerLodBias = 15, c.props.limits.maxSamplerAnisotropy = 16;
    sf.mirror_clamp_edge = atoi(argv[1]), sf.minmax = 1, sf.border_no_format = atoi(argv[2]);
    aniso = argv[3];
    samp_par d = {0};
    int v[8];
    sscanf(argv[4], "%d,%d,%d,%d,%d,%d,%d,%d", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6], &v[7]);
    d.minf = v[0], d.magf = v[1], d.ws = v[2], d.wt = v[3], d.wr = v[4], d.cmp_mode = v[5], d.cmp_func = v[6],
    d.reduction = v[7];
    sscanf(argv[5], "%f,%f,%f,%f", &d.lod_min, &d.lod_max, &d.lod_bias, &d.aniso);
    sscanf(argv[6], "%f,%f,%f,%f", &d.border[0], &d.border[1], &d.border[2], &d.border[3]);
    make_sampler(&c, &d);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    enums = "".join(
        srccut.between(NVN, f"typedef enum {{\n    {first}", f"}} {name};") + f"}} {name};\n"
        for first, name in (
            ("NVN_MIN_FILTER_NEAREST", "NVNminFilter"),
            ("NVN_MAG_FILTER_NEAREST", "NVNmagFilter"),
            ("NVN_WRAP_MODE_CLAMP", "NVNwrapMode"),
            ("NVN_COMPARE_FUNC_NEVER", "NVNcompareFunc"),
            ("NVN_SAMPLER_REDUCTION_AVERAGE", "NVNsamplerReduction"),
        )  # fmt: skip
    )
    cut = srccut.function(SOURCE, "static VkCompareOp compare_op(") + srccut.function(
        SOURCE, "static VkSampler make_sampler("
    )
    return srccut.build(tmp_path_factory.mktemp("samp"), HARNESS, {"nvn_enums.inc": enums, "slots.inc": cut})


def sampler(exe: Path, par: str, lod: str = "0,1001,0,1", border: str = "0,0,0,0", *, mirror: int = 1,
            custom: int = 1, aniso: str = "0") -> dict[str, str]:  # fmt: skip
    r = srccut.run(exe, str(mirror), str(custom), aniso, par, lod, border)
    assert r.returncode == 0, r.stdout + r.stderr
    words = r.stdout.split()
    return {"filter": " ".join(words[1:3]), "mip": words[4], "wrap": " ".join(words[6:9]), "lod": " ".join(words[10:12]),
            "bias": words[13], "aniso": " ".join(words[15:17]), "cmp": " ".join(words[18:20]), "border": words[21],
            "custom": words[23], "red": words[25]}  # fmt: skip


# NVN: min 0 nearest, 1 linear, 2-5 mipmapped (3, 5 linear; 4, 5 linear between levels); wrap 0 clamp, 1 repeat,
# 2 mirror clamp, 3 mirror clamp to edge, 4 mirror clamp to border, 5 clamp to border, 6 mirrored repeat, 7 to edge
def test_filters_and_lod(exe: Path) -> None:
    s = sampler(exe, "5,1,1,1,1,0,0,0", "1,1001,20,1")
    assert (s["filter"], s["mip"], s["lod"], s["bias"]) == ("1 1", "1", "1 1000", "15")
    s = sampler(exe, "1,0,1,1,1,0,0,0", "2,8,-3,1")
    assert (s["filter"], s["mip"], s["lod"], s["bias"]) == ("0 1", "0", "2 2.25", "-3")
    assert sampler(exe, "4,0,1,1,1,0,0,0", "3,1,0,1")["lod"] == "3 3"  # a max under the min is the min
    assert sampler(exe, "2,0,1,1,1,0,0,0")["filter"] == "0 0"


def test_wrap_modes(exe: Path) -> None:
    assert sampler(exe, "0,0,0,7,1,0,0,0")["wrap"] == "2 2 0"
    assert sampler(exe, "0,0,2,3,6,0,0,0")["wrap"] == "4 4 1"
    assert sampler(exe, "0,0,2,3,6,0,0,0", mirror=0)["wrap"] == "1 1 1"


def test_border_colours(exe: Path) -> None:
    for colour, want in (("0,0,0,0", "0"), ("0,0,0,1", "2"), ("1,1,1,1", "4")):
        s = sampler(exe, "0,0,5,1,1,0,0,0", border=colour)
        assert (s["border"], s["custom"]) == (want, "-1")
    s = sampler(exe, "0,0,1,4,1,0,0,0", border="0.5,0,0,1")
    assert (s["wrap"], s["border"], s["custom"]) == ("0 3 0", "1000287003", "50")
    assert (sampler(exe, "0,0,5,1,1,0,0,0", border="0.5,0,0,1", custom=0)["border"]) == "0"
    assert sampler(exe, "0,0,1,1,1,0,0,0", border="0.5,0,0,1")["border"] == "0"  # no border mode: none set


def test_anisotropy(exe: Path) -> None:
    assert sampler(exe, "5,1,1,1,1,0,0,0", aniso="8")["aniso"] == "1 8"
    assert sampler(exe, "5,1,1,1,1,0,0,0", "0,1001,0,32", aniso="8")["aniso"] == "1 16"  # the device's cap
    assert sampler(exe, "1,1,1,1,1,0,0,0", aniso="8")["aniso"] == "0 0"  # not mipmapped
    assert sampler(exe, "4,1,1,1,1,0,0,0", aniso="8")["aniso"] == "0 0"  # mipmapped, nearest
    assert sampler(exe, "5,1,1,1,1,0,0,0")["aniso"] == "0 0"


def test_compare_and_reduction(exe: Path) -> None:
    for func, op in ((1, 0), (2, 1), (4, 3), (7, 6), (8, 7)):
        assert sampler(exe, f"1,1,1,1,1,1,{func},1")["cmp"] == f"1 {op}"
    assert sampler(exe, "1,1,1,1,1,1,4,1")["red"] == "0"  # a compare sampler takes no reduction
    assert sampler(exe, "1,1,1,1,1,0,0,1")["red"] == "1"
    assert sampler(exe, "1,1,1,1,1,0,0,2")["red"] == "2"
