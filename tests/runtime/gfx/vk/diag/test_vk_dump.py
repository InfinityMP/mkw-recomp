"""The readback allocator of the frame dump and MKW_RTSTATS (runtime/gfx/vk/diag/vk_dump.c dvma), cut from the source:

- vk_dump_shutdown destroys it and resets its once, so a second device (the probes, a restart) gets one of its own,
  not the first device's, and the shutdown frees it after the workers that hold its buffers (baac6d12).

Usage: uv run pytest tests/runtime/gfx/vk/diag/test_vk_dump.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/diag/vk_dump.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef uintptr_t VkDevice, VkPhysicalDevice, VkInstance;
typedef struct Vma { VkDevice dev; } *VmaAllocator;
typedef struct { VkPhysicalDevice physicalDevice; VkDevice device; VkInstance instance; uint32_t vulkanApiVersion; } VmaAllocatorCreateInfo;
typedef struct { VkPhysicalDevice phys; VkDevice device; VkInstance instance; } VkCtx;
#define VK_API_VERSION_1_3 0
#define VK_SUCCESS 0
static VkCtx ctx;
static const VkCtx *vk_ctx(void) { return &ctx; }
static int destroyed;
static int vmaCreateAllocator(const VmaAllocatorCreateInfo *ai, VmaAllocator *out) {
    *out = malloc(sizeof **out), (*out)->dev = ai->device;
    return VK_SUCCESS;
}
static void vmaDestroyAllocator(VmaAllocator v) { free(v), destroyed++; }
static void rt_fatal(const char *m) { puts(m); exit(3); }
typedef struct { volatile int32_t state; } PlatOnce;
#define PLAT_ONCE_INIT {0}
static void plat_once(PlatOnce *o, void (*fn)(void *), void *arg) {
    if (!o->state) o->state = 1, fn(arg);
}

#include "dvma.inc"

int main(void) {
    ctx.device = 1;
    int a = (int)dvma()->dev;
    vk_dump_shutdown();
    ctx.device = 2;
    VmaAllocator v = dvma();
    printf("%d %d %d\n", a, v ? (int)v->dev : 0, destroyed);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "static VmaAllocator dvma_;", "#define MAX_ENTS")
    return srccut.build(tmp_path_factory.mktemp("dump"), HARNESS, {"dvma.inc": cut})


def test_a_second_device_gets_its_own_allocator(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout.split() == ["1", "2", "1"], r.stdout + r.stderr  # baac6d12
