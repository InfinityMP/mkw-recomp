"""The FSR 3.1 glue of runtime/gfx/vk/exec/vk_tmp_ffx.cpp (context_for, vram_of, message, surface), cut from the real
source and built as C++ over stand-ins for the FidelityFX API and Vulkan types, with a fake provider that counts the
contexts it makes:

- up to three upscaling contexts are kept, one per output size and HDR state: a frame reuses one whose output matches
  and whose maximum render size holds its own (the game's dynamic resolution renders smaller), says when the context
  changed (the dispatch then resets the history), and a fourth size sends the least recently used one to the completion
  thread (vk_tmp_defer) instead of destroying it under a submission still recording.
- a context the provider refuses is no context (no dispatch on it), logged 4 times at most; the older single library
  (amd_fidelityfx_vk.dll) gets the deprecated backend descriptor, the loader the current one.
- the VRAM a context takes is logged in MiB, rounded (#880); the provider's messages become ASCII, 40 at most.

Usage: uv run pytest tests/runtime/gfx/vk/exec/test_vk_tmp_ffx.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/exec/vk_tmp_ffx.cpp"

HARNESS = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

// ---- stand-ins: Vulkan
typedef void *VkDevice, *VkPhysicalDevice, *VkImage, *VkCommandBuffer;
typedef void (*PFN_vkVoidFunction)(void);
enum VkFormat {
    VK_FORMAT_UNDEFINED, VK_FORMAT_B10G11R11_UFLOAT_PACK32, VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R16G16_SFLOAT,
    VK_FORMAT_R32_SFLOAT, VK_FORMAT_D32_SFLOAT, VK_FORMAT_D32_SFLOAT_S8_UINT, VK_FORMAT_R8G8B8A8_UNORM,
    VK_FORMAT_R8G8B8A8_SRGB, VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_FORMAT_R8_UNORM
};
static PFN_vkVoidFunction vkGetDeviceProcAddr(VkDevice d, const char *n) { (void)d, (void)n; return nullptr; }
static void vkDeviceWaitIdle(VkDevice d) { (void)d; }
struct VkCtx { VkDevice device; VkPhysicalDevice phys; };
static VkCtx the_ctx = {(VkDevice)1, (VkPhysicalDevice)2};
static const VkCtx *vk_ctx() { return &the_ctx; }
struct VkTmpRes { VkImage image; VkFormat format; uint32_t w, h; };

// ---- stand-ins: the FidelityFX API
typedef void *ffxContext;
typedef uint32_t ffxReturnCode_t;
enum { FFX_API_RETURN_OK, FFX_API_RETURN_ERROR };
struct ffxApiHeader { uint64_t type; ffxApiHeader *pNext; };
typedef ffxApiHeader ffxQueryDescHeader;
typedef ffxReturnCode_t (*PfnFfxCreateContext)(ffxContext *, ffxApiHeader *, const void *);
typedef ffxReturnCode_t (*PfnFfxDestroyContext)(ffxContext *, const void *);
typedef ffxReturnCode_t (*PfnFfxConfigure)(ffxContext *, const ffxApiHeader *);
typedef ffxReturnCode_t (*PfnFfxQuery)(ffxContext *, ffxApiHeader *);
typedef ffxReturnCode_t (*PfnFfxDispatch)(ffxContext *, const ffxApiHeader *);
struct FfxApiEffectMemoryUsage { uint64_t totalUsageInBytes, aliasableUsageInBytes; };
struct FfxApiDimensions2D { uint32_t width, height; };
enum {
    FFX_API_CREATE_CONTEXT_DESC_TYPE_UPSCALE = 1, FFX_API_CREATE_CONTEXT_DESC_TYPE_BACKEND_VK,
    FFX_API_CREATE_CONTEXT_DESC_TYPE_BACKEND_VK_DEPRECATED, FFX_API_QUERY_DESC_TYPE_UPSCALE_GPU_MEMORY_USAGE,
    FFX_UPSCALE_ENABLE_DYNAMIC_RESOLUTION = 1 << 4, FFX_UPSCALE_ENABLE_HIGH_DYNAMIC_RANGE = 1 << 5,
    FFX_API_MESSAGE_TYPE_ERROR = 0, FFX_API_MESSAGE_TYPE_WARNING = 1,
};
enum {
    FFX_API_SURFACE_FORMAT_UNKNOWN, FFX_API_SURFACE_FORMAT_R11G11B10_FLOAT, FFX_API_SURFACE_FORMAT_R16G16B16A16_FLOAT,
    FFX_API_SURFACE_FORMAT_R16G16_FLOAT, FFX_API_SURFACE_FORMAT_R32_FLOAT, FFX_API_SURFACE_FORMAT_R8G8B8A8_UNORM,
    FFX_API_SURFACE_FORMAT_R8G8B8A8_SRGB, FFX_API_SURFACE_FORMAT_R10G10B10A2_UNORM
};
struct ffxCreateContextDescUpscale {
    ffxApiHeader header;
    uint32_t flags;
    FfxApiDimensions2D maxRenderSize, maxUpscaleSize;
    void (*fpMessage)(uint32_t, const wchar_t *);
};
struct ffxCreateBackendVKDesc {
    ffxApiHeader header;
    struct { VkDevice vkDevice; VkPhysicalDevice vkPhysicalDevice; PFN_vkVoidFunction (*vkDeviceProcAddr)(VkDevice, const char *); } deviceContext;
};
struct ffxCreateBackendVKDesc_DEPRECATED {
    ffxApiHeader header;
    VkDevice vkDevice;
    VkPhysicalDevice vkPhysicalDevice;
    PFN_vkVoidFunction (*vkDeviceProcAddr)(VkDevice, const char *);
};
struct ffxQueryDescUpscaleGetGPUMemoryUsage { ffxApiHeader header; FfxApiEffectMemoryUsage *gpuMemoryUsageUpscaler; };
struct FfxApiResourceDescription { uint32_t type, format, width, height, depth, mipCount, flags, usage; };
struct FfxApiResource { void *resource; FfxApiResourceDescription description; uint32_t state; };
enum { FFX_API_RESOURCE_TYPE_TEXTURE2D, FFX_API_RESOURCE_FLAGS_NONE, FFX_API_RESOURCE_USAGE_UAV,
       FFX_API_RESOURCE_USAGE_READ_ONLY, FFX_API_RESOURCE_STATE_COMMON };
static FfxApiResource ffxApiGetResourceVK(void *image, FfxApiResourceDescription d, uint32_t state) {
    return {image, d, state};
}

// ---- the runtime around it
static char logbuf[256];
static int nlogs;
static void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(logbuf, sizeof logbuf, fmt, ap);
    va_end(ap);
    nlogs++;
    printf("log %s\n", logbuf);
}
static void (*deferred_fn)(void *);
static void *deferred_arg;
static int ndeferred;
static void vk_tmp_defer(void (*fn)(void *), void *arg) { deferred_fn = fn, deferred_arg = arg, ndeferred++; }

namespace {
#include "ffx.inc"
}

// ---- a fake provider
static intptr_t next_ctx = 0x100;
static int refuse, created, destroyed;
static uint64_t last_backend, vram_bytes;
static ffxReturnCode_t fake_create(ffxContext *c, ffxApiHeader *h, const void *a) {
    (void)a;
    last_backend = h->pNext ? h->pNext->type : 0;
    if (refuse) return FFX_API_RETURN_ERROR;
    *c = (ffxContext)next_ctx++;
    created++;
    return FFX_API_RETURN_OK;
}
static ffxReturnCode_t fake_destroy(ffxContext *c, const void *a) { (void)c, (void)a; destroyed++; return 0; }
static ffxReturnCode_t fake_query(ffxContext *c, ffxApiHeader *h) {
    (void)c;
    ((ffxQueryDescUpscaleGetGPUMemoryUsage *)h)->gpuMemoryUsageUpscaler->totalUsageInBytes = vram_bytes;
    return FFX_API_RETURN_OK;
}

static void frame(uint32_t mw, uint32_t mh, uint32_t ow, uint32_t oh, int hdr) {
    int changed = -1;
    int ok = context_for(mw, mh, ow, oh, hdr, &changed);
    printf("%ux%u->%ux%u%s: ok %d changed %d slot %d ctx %llx made %d\n", mw, mh, ow, oh, hdr ? " hdr" : "", ok,
           changed, U.cur, (unsigned long long)(intptr_t)U.ctx, created);
}

int main(int argc, char **argv) {
    (void)argc;
    A.create = fake_create, A.destroy = fake_destroy, A.query = fake_query;
    if (!strcmp(argv[1], "cache")) {
        frame(1280, 720, 1920, 1080, 0);   // made
        frame(1280, 720, 1920, 1080, 0);   // the same
        frame(960, 540, 1920, 1080, 0);    // dynamic resolution, smaller: the same
        frame(1600, 900, 1920, 1080, 0);   // larger than it was made for: another
        frame(1280, 720, 1920, 1080, 0);   // the first again (fits 1600x900 too: the first match)
        frame(1280, 720, 1920, 1080, 1);   // HDR: another
        printf("deferred %d\n", ndeferred);
        frame(640, 360, 1280, 720, 0);     // a fourth: the least used goes (slot 1, the 1600x900 one)
        printf("deferred %d arg %llx\n", ndeferred, (unsigned long long)(intptr_t)deferred_arg);
        deferred_fn(deferred_arg);
        printf("destroyed %d\n", destroyed);
    } else if (!strcmp(argv[1], "refuse")) {
        frame(1280, 720, 1280, 720, 0);   // a good one first: a refused one must not leave it current
        refuse = 1;
        for (int i = 0; i < 6; i++) frame(1280, 720, 1920, 1080, 0);
        refuse = 0;
        frame(1280, 720, 1920, 1080, 0);
    } else if (!strcmp(argv[1], "backend")) {
        frame(1280, 720, 1920, 1080, 0);
        printf("backend %llu\n", (unsigned long long)last_backend);
        A.legacy = 1;
        frame(1280, 720, 2560, 1440, 0);
        printf("backend %llu\n", (unsigned long long)last_backend);
    } else if (!strcmp(argv[1], "vram")) {
        vram_bytes = (uint64_t)atoll(argv[2]);
        frame(1280, 720, 1920, 1080, 0);
    } else if (!strcmp(argv[1], "message")) {
        message(FFX_API_MESSAGE_TYPE_ERROR, L"bad \x00e9t\x00e9");
        message(FFX_API_MESSAGE_TYPE_WARNING, L"slow");
        for (int i = 0; i < 50; i++) message(FFX_API_MESSAGE_TYPE_WARNING, L"again");
        printf("logs %d\n", nlogs);
    } else if (!strcmp(argv[1], "surface")) {
        const VkFormat f[] = {VK_FORMAT_B10G11R11_UFLOAT_PACK32, VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R16G16_SFLOAT,
                              VK_FORMAT_R32_SFLOAT, VK_FORMAT_D32_SFLOAT, VK_FORMAT_D32_SFLOAT_S8_UINT,
                              VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_R8G8B8A8_SRGB, VK_FORMAT_A2B10G10R10_UNORM_PACK32,
                              VK_FORMAT_R8_UNORM};
        for (VkFormat x : f) printf("%u ", surface(x));
        printf("\n");
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # from the provider's table to the end of context_for: the Windows-only shader substitution starts after it
    cut = srccut.between(SOURCE, "struct FfxApi {", "#ifdef _WIN32\n// Diagnostic source-shader")
    flags = ("-x", "c++", "-std=c++17", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable")
    return srccut.build(tmp_path_factory.mktemp("ffx"), HARNESS, {"ffx.inc": cut}, flags=flags)


def run(exe: Path, *args: str) -> list[str]:
    r = srccut.run(exe, *args)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if not line.startswith("log ffx: FSR upscaling context")]


def test_contexts_kept_per_output_and_hdr(exe: Path) -> None:
    assert run(exe, "cache") == [
        "1280x720->1920x1080: ok 1 changed 1 slot 0 ctx 100 made 1",
        "1280x720->1920x1080: ok 1 changed 0 slot 0 ctx 100 made 1",
        "960x540->1920x1080: ok 1 changed 0 slot 0 ctx 100 made 1",
        "1600x900->1920x1080: ok 1 changed 1 slot 1 ctx 101 made 2",
        "1280x720->1920x1080: ok 1 changed 1 slot 0 ctx 100 made 2",
        "1280x720->1920x1080 hdr: ok 1 changed 1 slot 2 ctx 102 made 3",
        "deferred 0",
        "640x360->1280x720: ok 1 changed 1 slot 1 ctx 103 made 4",
        "deferred 1 arg 101",  # to the completion thread, not destroyed under the recording
        "destroyed 1",
    ]


def test_a_refused_context_is_no_context(exe: Path) -> None:
    out = run(exe, "refuse")
    assert out[:3] == [
        "1280x720->1280x720: ok 1 changed 1 slot 0 ctx 100 made 1",
        "log ffx: upscaling context 1280x720 -> 1920x1080 could not be created (1)",
        "1280x720->1920x1080: ok 0 changed 1 slot 1 ctx 0 made 1",
    ]
    assert sum(line.startswith("log ffx: upscaling context") for line in out) == 4
    assert out[-1] == "1280x720->1920x1080: ok 1 changed 1 slot 1 ctx 101 made 2"


def test_the_older_library_gets_the_deprecated_backend(exe: Path) -> None:
    out = run(exe, "backend")
    assert out[1] == "backend 2" and out[3] == "backend 3"  # BACKEND_VK, then BACKEND_VK_DEPRECATED


@pytest.mark.parametrize(
    ("used", "said"),
    [(0, ""), (3 << 20, ", 3 MiB of VRAM"), ((3 << 20) + (1 << 19), ", 4 MiB of VRAM"), (700 << 10, ", 1 MiB of VRAM")],
)
def test_vram_in_mib(exe: Path, used: int, said: str) -> None:
    r = srccut.run(exe, "vram", str(used))
    assert f"log ffx: FSR upscaling context 1280x720 -> 1920x1080{said}\n" in r.stdout


def test_messages_ascii_and_capped(exe: Path) -> None:
    out = run(exe, "message")
    assert out[:2] == ["log ffx: error: bad ?t?", "log ffx: warning: slow"]
    assert out[-1] == "logs 40"


def test_surface_formats(exe: Path) -> None:
    # R11G11B10F, RGBA16F, RG16F, R32F three times (the depth as R32F, D32, D32S8), RGBA8, sRGB, RGB10A2, unknown
    assert run(exe, "surface") == ["1 2 3 4 4 4 5 6 7 0 "]
