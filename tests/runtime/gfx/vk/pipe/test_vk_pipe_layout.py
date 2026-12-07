"""The descriptor type of each shader resource (runtime/gfx/vk/pipe/vk_pipe_layout.c descriptor_type), cut from the
source:

- a constant bank is a uniform buffer, and its word view for dynamic addresses (reflection flags 2) a storage buffer
  over the same range, which the shader bounds by .length() (86e4204f, #22: NVIDIA lost the device on the aliased
  uniform block it replaced).
- textures: a texel buffer, a separate sampled image or a combined image sampler; images: storage image or texel buffer.

Usage: uv run pytest tests/runtime/gfx/vk/pipe/test_vk_pipe_layout.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/pipe/vk_pipe_layout.c"

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>

typedef enum { VK_DESCRIPTOR_TYPE_SAMPLER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,
               VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER,
               VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,
               VK_DESCRIPTOR_TYPE_STORAGE_BUFFER } VkDescriptorType;   // Vulkan's values
enum { GFX_RES_UBO, GFX_RES_SSBO, GFX_RES_TEX, GFX_RES_IMG };
typedef struct { int type, flags, separate; } GfxShaderRes;
#define LOG_ONCE(m) (void)0

#include "type.inc"

int main(int argc, char **argv) {   // KIND TYPE FLAGS SEPARATE
    GfxShaderRes r = {atoi(argv[2]), atoi(argv[3]), atoi(argv[4])};
    VkDescriptorType t = descriptor_type(atoi(argv[1]), &r);
    printf("%d\n", (int)t);
    (void)argc;
    return 0;
}
"""

UBO, SSBO, TEX, IMG = 0, 1, 2, 3
COMBINED, SAMPLED, STORAGE_IMAGE, UNIFORM_TEXEL, STORAGE_TEXEL, UNIFORM, STORAGE = 1, 2, 3, 4, 5, 6, 7


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.function(SOURCE, "static VkDescriptorType descriptor_type(")
    return srccut.build(tmp_path_factory.mktemp("layout"), HARNESS, {"type.inc": cut})


@pytest.mark.parametrize(
    ("kind", "type_", "flags", "separate", "want"),
    [
        (UBO, 0, 0, 0, UNIFORM),
        (UBO, 0, 2, 0, STORAGE),  # 86e4204f, #22: the bank's word view
        (SSBO, 0, 0, 0, STORAGE),
        (TEX, 3, 0, 0, COMBINED),
        (TEX, 3, 0, 1, SAMPLED),
        (TEX, 2, 0, 0, UNIFORM_TEXEL),
        (IMG, 3, 0, 0, STORAGE_IMAGE),
        (IMG, 2, 0, 0, STORAGE_TEXEL),
    ],
)
def test_the_descriptor_type(exe: Path, kind: int, type_: int, flags: int, separate: int, want: int) -> None:
    r = srccut.run(exe, str(kind), str(type_), str(flags), str(separate))
    assert r.returncode == 0 and int(r.stdout) == want, r.stderr
