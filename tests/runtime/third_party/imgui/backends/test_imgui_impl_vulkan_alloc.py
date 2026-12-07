"""ImGui's Vulkan back end survives a failed vertex buffer allocation (test_imgui_impl_vulkan_alloc.cpp).

Why: in #950 and #1103 the AMD driver crashed in vkMapMemory when the menu opened: the back end freed the old buffer,
the new allocation could fail unchecked, and the freed handle was mapped. Built against fake Vulkan functions, no GPU.
Usage: uv run pytest tests/runtime/third_party/imgui/backends/test_imgui_impl_vulkan_alloc.py (needs the Vulkan headers: VULKAN_SDK or the system's)
"""

import os
import subprocess
from pathlib import Path

import pytest

import uibuild


def vulkan_include() -> Path | None:
    for base in (os.environ.get("VULKAN_SDK"), "/usr"):
        if base and (Path(base) / "include/vulkan/vulkan.h").is_file():
            return Path(base) / "include"
    return None


def test_failed_allocation_skips_the_frame(tmp_path: Path) -> None:
    cxx = uibuild.find_cxx()
    inc = vulkan_include()
    if not cxx or not inc:
        pytest.skip("needs a C++ compiler and the Vulkan headers")
    # ImGui's core from the harness's objects (the same files and flags); the back end and the fake Vulkan here
    base, _ = uibuild.compile_all(cxx, uibuild.CXXFLAGS, uibuild.harness()[:4], uibuild.kit_includes())
    srcs = [uibuild.IMGUI / "backends/imgui_impl_vulkan.cpp", Path(__file__).with_name("test_imgui_impl_vulkan_alloc.cpp")]
    mine, _ = uibuild.compile_all(cxx, [*uibuild.CXXFLAGS, "-DIMGUI_IMPL_VULKAN_NO_PROTOTYPES"], srcs,
                                  [uibuild.IMGUI, inc])  # fmt: skip
    out = uibuild.link(cxx, base + mine, tmp_path / "test_imgui_impl_vulkan_alloc")
    run = subprocess.run([out], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0 and "PASS" in run.stdout, run.stdout + run.stderr
