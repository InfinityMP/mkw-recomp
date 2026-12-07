"""The NVN to Vulkan pieces of runtime/gfx/vk/pipe/vk_pipeline.c that decide without a GPU, cut from the real source
(the NVN primitive enum from runtime/gfx/nvn/procs/nvn.h) against stand-in Vulkan enums in Vulkan's own order:

- vk_compute_shared_limit: MKW_VK_SHARED_LIMIT lowers the device's maxComputeSharedMemorySize, never raises it
  (78fe6d10, 7600d5d3: shared memory past the device limit is cut; 1.8.0's motion bake sized to it, #1059).
- depth_convert / depth_clip_next: without VK_EXT_depth_clip_control a -1..1 depth program is converted in its
  SPIR-V, and one that cannot be has no pipeline (#913); with it, the clip control rides in pNext instead.
- compare_op, stencil_op, polygon_mode, blend_factor, blend_op: NVN's numbering to Vulkan's.
- vk_pipeline_topology and topology_class: quads strips as triangle strips, polygons as fans, the classes a static
  topology fixes.

Usage: uv run pytest tests/runtime/gfx/vk/pipe/test_vk_pipeline.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/pipe/vk_pipeline.c"
NVN_H = ROOT / "runtime/gfx/nvn/procs/nvn.h"

HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef enum {   // Vulkan's own order: compare_op and stencil_op subtract 1 from NVN's
    VK_COMPARE_OP_NEVER, VK_COMPARE_OP_LESS, VK_COMPARE_OP_EQUAL, VK_COMPARE_OP_LESS_OR_EQUAL, VK_COMPARE_OP_GREATER,
    VK_COMPARE_OP_NOT_EQUAL, VK_COMPARE_OP_GREATER_OR_EQUAL, VK_COMPARE_OP_ALWAYS,
} VkCompareOp;
typedef enum {
    VK_STENCIL_OP_KEEP, VK_STENCIL_OP_ZERO, VK_STENCIL_OP_REPLACE, VK_STENCIL_OP_INCREMENT_AND_CLAMP,
    VK_STENCIL_OP_DECREMENT_AND_CLAMP, VK_STENCIL_OP_INVERT, VK_STENCIL_OP_INCREMENT_AND_WRAP,
    VK_STENCIL_OP_DECREMENT_AND_WRAP,
} VkStencilOp;
typedef enum { VK_POLYGON_MODE_FILL, VK_POLYGON_MODE_LINE, VK_POLYGON_MODE_POINT } VkPolygonMode;
typedef enum {
    VK_BLEND_FACTOR_ZERO, VK_BLEND_FACTOR_ONE, VK_BLEND_FACTOR_SRC_COLOR, VK_BLEND_FACTOR_ONE_MINUS_SRC_COLOR,
    VK_BLEND_FACTOR_DST_COLOR, VK_BLEND_FACTOR_ONE_MINUS_DST_COLOR, VK_BLEND_FACTOR_SRC_ALPHA,
    VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA, VK_BLEND_FACTOR_DST_ALPHA, VK_BLEND_FACTOR_ONE_MINUS_DST_ALPHA,
    VK_BLEND_FACTOR_CONSTANT_COLOR, VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_COLOR, VK_BLEND_FACTOR_CONSTANT_ALPHA,
    VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_ALPHA, VK_BLEND_FACTOR_SRC_ALPHA_SATURATE, VK_BLEND_FACTOR_SRC1_COLOR,
    VK_BLEND_FACTOR_ONE_MINUS_SRC1_COLOR, VK_BLEND_FACTOR_SRC1_ALPHA, VK_BLEND_FACTOR_ONE_MINUS_SRC1_ALPHA,
} VkBlendFactor;
typedef enum { VK_BLEND_OP_ADD, VK_BLEND_OP_SUBTRACT, VK_BLEND_OP_REVERSE_SUBTRACT, VK_BLEND_OP_MIN, VK_BLEND_OP_MAX }
    VkBlendOp;
typedef enum {
    VK_PRIMITIVE_TOPOLOGY_POINT_LIST, VK_PRIMITIVE_TOPOLOGY_LINE_LIST, VK_PRIMITIVE_TOPOLOGY_LINE_STRIP,
    VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_FAN,
    VK_PRIMITIVE_TOPOLOGY_LINE_LIST_WITH_ADJACENCY, VK_PRIMITIVE_TOPOLOGY_LINE_STRIP_WITH_ADJACENCY,
    VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST_WITH_ADJACENCY, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP_WITH_ADJACENCY,
    VK_PRIMITIVE_TOPOLOGY_PATCH_LIST,
} VkPrimitiveTopology;
typedef struct { int unused; } VkPipelineViewportDepthClipControlCreateInfoEXT;
typedef struct { struct { struct { uint32_t maxComputeSharedMemorySize; } limits; } props; int has_depth_clip_control; }
    VkCtx;
typedef struct { int unused; } GfxShader;
#include "nvn_prim.inc"

static VkCtx ctx = {{{49152}}, 0};
static VkCtx *vk_ctx(void) { return &ctx; }
static struct { int f_fill_non_solid; } P = {1};
static const char *shared_env;
static const char *cfg_get(const char *k) { (void)k; return shared_env; }
static int logs;
static void rt_log(const char *fmt, ...) { (void)fmt; logs++; }
static int32_t plat_xchg32(volatile int32_t *p, int32_t v) { int32_t o = *p; *p = v; return o; }
static int convertible = 1;
static uint32_t *spirv_depth_minus_w(const uint32_t *w, uint64_t n, uint64_t *out_n) {
    if (!convertible) return NULL;
    uint32_t *d = malloc((n + 1) * 4);
    memcpy(d, w, n * 4), d[n] = 0xdead;
    *out_n = n + 1;
    return d;
}
static const uint8_t *gfx_shader_key(const GfxShader *sh) { (void)sh; return NULL; }

#define LOG_ONCE(...) do { static volatile int32_t once_; if (!plat_xchg32(&once_, 1)) rt_log(__VA_ARGS__); } while (0)
#include "pieces.inc"

int main(void) {
    assert(vk_compute_shared_limit() == 49152);
    shared_env = "32768";
    assert(vk_compute_shared_limit() == 32768);
    shared_env = "65536";
    assert(vk_compute_shared_limit() == 49152);       // never past the device's
    shared_env = NULL;

    static const uint32_t spirv[2] = {0x07230203, 1};
    const uint32_t *code = spirv;
    uint64_t words = 2;
    uint32_t *owned = NULL;
    VkPipelineViewportDepthClipControlCreateInfoEXT clip = {0};
    assert(depth_convert(0, NULL, &code, &words, &owned) == 0 && code == spirv);   // 0..1 depth: as it is
    assert(depth_convert(1, NULL, &code, &words, &owned) == 1 && words == 3 && code[2] == 0xdead && owned == code);
    assert(depth_clip_next(&clip) == NULL);
    convertible = 0, code = spirv, words = 2;
    assert(depth_convert(1, NULL, &code, &words, &owned) == -1 && logs == 1);    // no pipeline (#913)
    ctx.has_depth_clip_control = 1, code = spirv;
    assert(depth_convert(1, NULL, &code, &words, &owned) == 0 && code == spirv && depth_clip_next(&clip) == &clip);
    free(owned);

    assert(compare_op(1) == VK_COMPARE_OP_NEVER && compare_op(4) == VK_COMPARE_OP_LESS_OR_EQUAL);
    assert(compare_op(8) == VK_COMPARE_OP_ALWAYS && compare_op(0) == VK_COMPARE_OP_ALWAYS);
    assert(stencil_op(3) == VK_STENCIL_OP_REPLACE && stencil_op(8) == VK_STENCIL_OP_DECREMENT_AND_WRAP);
    assert(stencil_op(9) == VK_STENCIL_OP_KEEP);
    assert(polygon_mode(0) == VK_POLYGON_MODE_POINT && polygon_mode(1) == VK_POLYGON_MODE_LINE);
    assert(polygon_mode(2) == VK_POLYGON_MODE_FILL && polygon_mode(3) == VK_POLYGON_MODE_FILL);
    P.f_fill_non_solid = 0;
    assert(polygon_mode(0) == VK_POLYGON_MODE_FILL);  // without fillModeNonSolid
    assert(blend_factor(6) == VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA && blend_factor(9) == VK_BLEND_FACTOR_DST_COLOR);
    assert(blend_factor(0x12) == VK_BLEND_FACTOR_SRC1_ALPHA && blend_factor(0x64) == VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_ALPHA);
    logs = 0;
    assert(blend_factor(0x50) == VK_BLEND_FACTOR_ONE && blend_factor(0x51) == VK_BLEND_FACTOR_ONE && logs == 1);
    assert(blend_op(1) == VK_BLEND_OP_ADD && blend_op(3) == VK_BLEND_OP_REVERSE_SUBTRACT && blend_op(5) == VK_BLEND_OP_MAX);

    assert(vk_pipeline_topology(NVN_DRAW_PRIMITIVE_QUAD_STRIP) == VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP);
    assert(vk_pipeline_topology(NVN_DRAW_PRIMITIVE_POLYGON) == VK_PRIMITIVE_TOPOLOGY_TRIANGLE_FAN);
    assert(vk_pipeline_topology(NVN_DRAW_PRIMITIVE_LINE_LOOP) == VK_PRIMITIVE_TOPOLOGY_LINE_STRIP);
    assert(vk_pipeline_topology(NVN_DRAW_PRIMITIVE_QUADS) == VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST);
    assert(vk_pipeline_topology(NVN_DRAW_PRIMITIVE_PATCHES) == VK_PRIMITIVE_TOPOLOGY_PATCH_LIST);
    assert(topology_class(VK_PRIMITIVE_TOPOLOGY_POINT_LIST) == 0);
    assert(topology_class(VK_PRIMITIVE_TOPOLOGY_LINE_STRIP_WITH_ADJACENCY) == 1);
    assert(topology_class(VK_PRIMITIVE_TOPOLOGY_TRIANGLE_FAN) == 2);
    assert(topology_class(VK_PRIMITIVE_TOPOLOGY_PATCH_LIST) == 3);
    puts("ok");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    prim = "typedef enum {\n" + srccut.between(NVN_H, "NVN_DRAW_PRIMITIVE_POINTS = 0x0", "} NVNdrawPrimitive;")
    pieces = "".join(
        srccut.function(SOURCE, head)
        for head in ("uint32_t vk_compute_shared_limit(", "int depth_convert(", "const void *depth_clip_next(")
    ) + srccut.between(SOURCE, "static VkBlendFactor blend_factor(", "// Optimal-tiling (o = 1)")
    cuts = {"nvn_prim.inc": prim + "} NVNdrawPrimitive;\n", "pieces.inc": pieces}
    return srccut.build(tmp_path_factory.mktemp("vk_pipeline"), HARNESS, cuts,
                        flags=("-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function"))  # fmt: skip


def test_pipeline_pieces(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout == "ok\n", r.stdout + r.stderr
