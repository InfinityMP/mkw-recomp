"""Where the shadow's memory comes from (runtime/gfx/vk/mem/vk_mem_shadow_nc.c), the whole file built with the
device's memory types given on the command line:

- with a cached coherent type the shadow requires coherent memory and prefers cached; without one (ANV on Meteor
  Lake) it takes cached non-coherent memory, so it is not left in uncached memory at ~6 fps (9748e4f8, #283 #289);
  MKW_SHADOW_CACHED=0/1 forces either.
- a shadow on non-coherent memory flushes and invalidates by range (offsets from its import); a coherent one does not.

Usage: uv run pytest tests/runtime/gfx/vk/mem/test_vk_mem_shadow_nc.py
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/mem/vk_mem_shadow_nc.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t VkMemoryPropertyFlags;
enum { VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT = 1, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT = 2,
       VK_MEMORY_PROPERTY_HOST_COHERENT_BIT = 4, VK_MEMORY_PROPERTY_HOST_CACHED_BIT = 8 };
typedef struct { VkMemoryPropertyFlags propertyFlags; uint32_t heapIndex; } VkMemoryType;
typedef struct { uint32_t memoryTypeCount; VkMemoryType memoryTypes[32]; } VkPhysicalDeviceMemoryProperties;
typedef struct VmaX *VmaAllocator;
typedef struct VmaA *VmaAllocation;
typedef struct { VkMemoryPropertyFlags requiredFlags, preferredFlags; } VmaAllocationCreateInfo;
typedef struct { VmaAllocator vma; } VkCtx;
typedef struct { VmaAllocation salloc; uint64_t import_lo; int snc; } PoolRec;
static VkCtx ctx;
static VkCtx *vk_ctx(void) { return &ctx; }
static const char *cfg_get(const char *k) { return getenv(k); }
static void rt_log(const char *f, ...) { (void)f; }
static VkPhysicalDeviceMemoryProperties props;
static VkMemoryPropertyFlags given;   // the flags of the memory VMA gave the shadow
static void vmaGetMemoryProperties(VmaAllocator v, const VkPhysicalDeviceMemoryProperties **p) { (void)v; *p = &props; }
static void vmaGetAllocationMemoryProperties(VmaAllocator v, VmaAllocation a, VkMemoryPropertyFlags *f) { (void)v, (void)a; *f = given; }
static void vmaFlushAllocation(VmaAllocator v, VmaAllocation a, uint64_t off, uint64_t n) { (void)v, (void)a; printf("flush %llu %llu\n", (unsigned long long)off, (unsigned long long)n); }
static void vmaInvalidateAllocation(VmaAllocator v, VmaAllocation a, uint64_t off, uint64_t n) { (void)v, (void)a; printf("inval %llu %llu\n", (unsigned long long)off, (unsigned long long)n); }

#include "nc.inc"

int main(int argc, char **argv) {   // FLAGS...: the device's memory types
    for (int i = 1; i < argc; i++) props.memoryTypes[props.memoryTypeCount++].propertyFlags = (VkMemoryPropertyFlags)atoi(argv[i]);
    VmaAllocationCreateInfo ai = {0, 0};
    shadow_alloc_flags(&ctx, &ai);
    printf("required %u preferred %u\n", ai.requiredFlags, ai.preferredFlags);
    // VMA's choice: the first type with the required flags
    for (uint32_t i = 0; i < props.memoryTypeCount; i++)
        if ((props.memoryTypes[i].propertyFlags & ai.requiredFlags) == ai.requiredFlags) { given = props.memoryTypes[i].propertyFlags; break; }
    PoolRec r = {NULL, 0x10000, 0};
    shadow_alloc_note(&ctx, &r);
    shadow_flush(&r, 0x10100, 0x10200);
    shadow_inval(&r, 0x10300, 0x10340);
    shadow_inval(&r, 0x10300, 0x10300);
    return 0;
}
"""

DEVICE, VISIBLE, COHERENT, CACHED = 1, 2, 4, 8
MESA_IRIS_XE = [DEVICE, VISIBLE | COHERENT, VISIBLE | COHERENT | CACHED]
MESA_METEOR_LAKE = [DEVICE, VISIBLE | COHERENT, VISIBLE | CACHED]  # #283 #289: no cached coherent type


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    body = SOURCE.read_text(encoding="utf-8").split('#include "vk_mem_internal.h"', 1)[1]
    return srccut.build(tmp_path_factory.mktemp("nc"), HARNESS, {"nc.inc": body})


def run(exe: Path, types: list[int], cached: str | None = None) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k != "MKW_SHADOW_CACHED"} | (
        {"MKW_SHADOW_CACHED": cached} if cached else {}
    )
    r = srccut.subprocess.run([str(exe), *map(str, types)], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_a_cached_coherent_type_keeps_coherent(exe: Path) -> None:
    assert run(exe, MESA_IRIS_XE) == [f"required {VISIBLE | COHERENT} preferred {CACHED}"]


def test_without_one_the_shadow_is_cached_and_flushed(exe: Path) -> None:
    assert run(exe, MESA_METEOR_LAKE) == [  # 9748e4f8, #283
        f"required {VISIBLE | CACHED} preferred {COHERENT}",
        "flush 256 256",
        "inval 768 64",
    ]


@pytest.mark.parametrize(("cached", "required"), [("0", VISIBLE | COHERENT), ("1", VISIBLE | CACHED)])
def test_mkw_shadow_cached_forces_it(exe: Path, cached: str, required: int) -> None:
    assert run(exe, MESA_IRIS_XE, cached)[0].startswith(f"required {required} ")
