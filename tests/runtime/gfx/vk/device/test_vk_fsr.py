"""FSR's intermediate images (runtime/gfx/vk/device/vk_fsr.c ensure_images), cut from the source with Vulkan stood in:

- a size change waits for the device holding the queue lock, as a submission does: vkDeviceWaitIdle needs every queue
  externally synchronized (784a87d4, from totk-pc-recomp 43704c0); the same size keeps the images without a wait.
- an image or view that cannot be made leaves none, and the size unset.

Usage: uv run pytest tests/runtime/gfx/vk/device/test_vk_fsr.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/device/vk_fsr.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

// a fix undone (tools/tests/undo_fix.py) leaves its stub unused
#pragma GCC diagnostic ignored "-Wunused-function"

#define SLOTS 3
typedef uintptr_t VkDevice, VkImage, VkImageView, VkSampler, VkPipeline, VkPipelineLayout, VkDescriptorSetLayout;
typedef struct VmaA *VmaAllocation;
typedef struct VmaX *VmaAllocator;
typedef void (*PFN_vkCmdPushDescriptorSetKHR)(void);
typedef struct { VkDevice device; VmaAllocator vma; } VkCtx;
typedef int VkResult;
enum { VK_SUCCESS = 0, VK_ERROR_OUT_OF_DEVICE_MEMORY = -2 };
#define VK_NULL_HANDLE 0
enum { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, VK_IMAGE_TYPE_2D,
       VK_FORMAT_R16G16B16A16_SFLOAT, VK_SAMPLE_COUNT_1_BIT, VK_IMAGE_TILING_OPTIMAL, VK_IMAGE_USAGE_STORAGE_BIT = 8,
       VK_IMAGE_USAGE_SAMPLED_BIT = 4, VK_IMAGE_USAGE_TRANSFER_SRC_BIT = 1, VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE,
       VK_IMAGE_VIEW_TYPE_2D, VK_IMAGE_ASPECT_COLOR_BIT };
typedef struct { uint32_t width, height, depth; } VkExtent3D;
typedef struct { int sType, imageType, format; VkExtent3D extent; uint32_t mipLevels, arrayLayers; int samples, tiling, usage; } VkImageCreateInfo;
typedef struct { int aspect; uint32_t base, levels, layer, layers; } VkImageSubresourceRange;
typedef struct { int sType; VkImage image; int viewType, format; VkImageSubresourceRange subresourceRange; } VkImageViewCreateInfo;
typedef struct { int usage; } VmaAllocationCreateInfo;

static int locked, waits, waits_unlocked, live, fail_at = -1, made;
static void vk_queue_lock(void) { locked++; }
static void vk_queue_unlock(void) { locked--; }
static void vkDeviceWaitIdle(VkDevice d) { (void)d; waits++, waits_unlocked += !locked; }
static VkResult vmaCreateImage(VmaAllocator v, const VkImageCreateInfo *ci, const VmaAllocationCreateInfo *ai, VkImage *img, VmaAllocation *a, void *x) {
    (void)v, (void)ci, (void)ai, (void)a, (void)x;
    if (made++ == fail_at) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    *img = (VkImage)made, live++;
    return VK_SUCCESS;
}
static void vmaDestroyImage(VmaAllocator v, VkImage i, VmaAllocation a) { (void)v, (void)i, (void)a; live--; }
static VkResult vkCreateImageView(VkDevice d, const VkImageViewCreateInfo *vi, const void *x, VkImageView *v) {
    (void)d, (void)x, *v = vi->image + 100;
    return VK_SUCCESS;
}
static void vkDestroyImageView(VkDevice d, VkImageView v, const void *x) { (void)d, (void)v, (void)x; }

#include "fsr.inc"

int main(int argc, char **argv) {   // [FAIL_AT]: the image that cannot be made on the resize
    VkCtx c = {1, NULL};
    int a = ensure_images(&c, 1280, 720), b = ensure_images(&c, 1280, 720);
    int w1 = waits;
    if (argc > 1) fail_at = made + atoi(argv[1]);
    int d = ensure_images(&c, 1920, 1080);
    printf("%d %d %d %d %d %d %d %ux%u\n", a, b, d, w1, waits, waits_unlocked, live, F.w, F.h);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "static struct {", "} F;") + "} F;\n"
    cut += srccut.function(SOURCE, "static void free_images(") + srccut.function(SOURCE, "static int ensure_images(")
    return srccut.build(tmp_path_factory.mktemp("fsr"), HARNESS, {"fsr.inc": cut})


@pytest.mark.parametrize(("fail", "says"), [(None, "1 1 1 1 2 0 2 1920x1080"), ("1", "1 1 0 1 2 0 0 0x0")])
def test_a_resize_waits_under_the_queue_lock(exe: Path, fail: str | None, says: str) -> None:
    r = srccut.run(exe, *([fail] if fail else []))
    # made, kept, remade; waits after the first two, after the resize, without the lock; images alive; size
    assert r.returncode == 0 and r.stdout.strip() == says, r.stderr  # 784a87d4
