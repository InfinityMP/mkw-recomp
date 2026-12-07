"""tools/shaders/glsl_cpu.py runs a model translated fragment shader on the CPU for one pixel, with the constant bank of a
model MKW_DUMP_UBO dump:

- the bank's values reach the shader through its vectors (cbN.d) and the bounded word read the translator emits for a
  dynamic index (cbNw_at: 86e4204f, #22), which gives 0 past the bank's 64 KiB.
- the pass is found by its number among others, and a bank that ends its pass keeps its last line (the cut before the
  next pass took its newline, and the bank's last rows read 0); gl_FragCoord is the pixel asked for.

glsl_cpu.py is a script: it runs from a model folder (its build/spirv and scratchpad are relative to the working one).

Usage: uv run pytest tests/tools/shaders/test_glsl_cpu.py
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/shaders/glsl_cpu.py"

SHADER = """#version 450
layout(location = 0) out vec4 out_color0;
void main() {
    uint i = floatBitsToUint(uintBitsToFloat(cb0.d[0][1]));
    out_color0[0] = uintBitsToFloat(cb0w_at(i));
    out_color0[1] = uintBitsToFloat(cb0w_at(99999u));
    out_color0[2] = gl_FragCoord[0];
    out_color0[3] = uintBitsToFloat(cb0.d[1][2]);
}
"""

PASSES = """pass 0006: draw
    fs ubo c0 addr 0x1000 size 0x100
      [0] 0 0 0 0 [1] 9 9 9 9
pass 0007: draw
    fs ubo c0 addr 0x2000 size 0x100
      [0] 0 8.40779e-45 0 0 [1] 0 0 2.5 0.75
pass 0008: draw
"""


@pytest.mark.skipif(not shutil.which("gcc"), reason="glsl_cpu.py compiles with gcc")
def test_a_pixel_with_the_dumps_bank(tmp_path: Path) -> None:
    (tmp_path / "build/spirv").mkdir(parents=True)
    (tmp_path / "build/spirv/k1.glsl").write_bytes(SHADER.encode())
    (tmp_path / "passes.txt").write_bytes(PASSES.encode())
    r = subprocess.run([sys.executable, str(SOURCE), "k1", "passes.txt", "7", "12.5", "3"], cwd=tmp_path,
                       capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 0, r.stderr
    # word 6 is d[1][2] (2.5): the index 6 came from d[0][1] (8.40779e-45 is 6 as a float's bits)
    assert r.stdout.split() == ["out0", "2.5", "0", "12.5", "2.5"]
