"""Integer vertex inputs and fragment outputs (runtime/gfx/nvn/host/gfx_spirv_io.c spirv_int_io), cut from the source
and run on SPIR-V written by hand; spirv-val checks the result where it is on PATH:

- a fragment shader's colour output at a location in the mask becomes a uvec4 (ivec4) Output, and each value stored
  to it is bitcast first, so the bits reach an integer target unchanged (6c9b4166, #64: a float output into an
  R8_UINT target is undefined in Vulkan, the race's mesh draws on Intel Arc).
- a vertex input in the mask becomes a uvec4 Input whose loads are bitcast back to vec4, as before; a module where no
  variable of that storage class is in the mask is left to the caller (NULL).

Usage: uv run pytest tests/runtime/gfx/nvn/host/test_gfx_spirv_io.py
"""

from __future__ import annotations

from pathlib import Path
import shutil
import struct
import subprocess

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/host/gfx_spirv_io.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static void rt_fatal(const char *m) { fprintf(stderr, "%s\n", m); exit(3); }

#include "io.inc"

int main(int argc, char **argv) {   // IN OUT UMASK SMASK STORAGE_CLASS
    FILE *f = fopen(argv[1], "rb");
    static uint32_t w[4096];
    uint64_t n = fread(w, 4, 4096, f), on = 0;
    fclose(f);
    uint32_t *o = spirv_int_io(w, n, (uint32_t)atoi(argv[3]), (uint32_t)atoi(argv[4]), (uint32_t)atoi(argv[5]), &on);
    if (!o) return 2;
    f = fopen(argv[2], "wb");
    fwrite(o, 4, (size_t)on, f);
    fclose(f);
    (void)argc;
    return 0;
}
"""

INPUT, OUTPUT = 1, 3
OP_TYPE_INT, OP_TYPE_VECTOR, OP_TYPE_POINTER, OP_VARIABLE, OP_LOAD, OP_STORE, OP_BITCAST = 21, 23, 32, 59, 61, 62, 124


def op(code: int, *args: int) -> list[int]:
    return [((len(args) + 1) << 16) | code, *args]


def shader(stage: str) -> list[int]:
    """A fragment shader storing vec4(1.5) to the output at location 0, or a vertex shader loading the input at
    location 0 (id 6 either way)."""
    frag = stage == "fs"
    sc = OUTPUT if frag else INPUT
    w = [0x07230203, 0x00010300, 0, 12, 0]
    w += op(17, 1) + op(14, 0, 1)  # Shader; Logical GLSL450
    w += op(15, 4 if frag else 0, 9, 0x6E69616D, 0, 6)  # entry point "main" with its interface variable
    if frag:
        w += op(16, 9, 7)  # OriginUpperLeft
    w += op(71, 6, 30, 0)  # Location 0
    w += op(19, 1) + op(33, 2, 1) + op(22, 3, 32) + op(23, 4, 3, 4)  # void, fn, float, vec4
    w += op(32, 5, sc, 4) + op(59, 5, 6, sc)  # the variable
    w += op(43, 3, 7, struct.unpack("<I", struct.pack("<f", 1.5))[0]) + op(44, 4, 8, 7, 7, 7, 7)
    w += op(54, 1, 9, 0, 2) + op(248, 10)
    w += op(OP_STORE, 6, 8) if frag else op(OP_LOAD, 4, 11, 6)
    return w + op(253) + op(56)


def instructions(words: list[int]) -> list[tuple[int, list[int]]]:
    out, i = [], 5
    while i < len(words):
        n = words[i] >> 16
        out.append((words[i] & 0xFFFF, words[i + 1 : i + n]))
        i += n
    return out


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "enum { IOP_TYPE_INT", "uint32_t *spirv_int_io(") + srccut.function(
        SOURCE, "uint32_t *spirv_int_io("
    )
    return srccut.build(tmp_path_factory.mktemp("spirvio"), HARNESS, {"io.inc": cut})


def patch(exe: Path, tmp_path: Path, words: list[int], umask: int, sc: int) -> list[int] | None:
    src, dst = tmp_path / "in.spv", tmp_path / "out.spv"
    src.write_bytes(struct.pack(f"<{len(words)}I", *words))
    r = subprocess.run([str(exe), str(src), str(dst), str(umask), "0", str(sc)], capture_output=True, timeout=30)
    if r.returncode == 2:
        return None
    assert r.returncode == 0, r.stderr
    validator = shutil.which("spirv-val")
    if validator:
        v = subprocess.run([validator, "--target-env", "vulkan1.1", str(dst)], capture_output=True, text=True)
        assert v.returncode == 0, v.stdout + v.stderr
    data = dst.read_bytes()
    return list(struct.unpack(f"<{len(data) // 4}I", data))


def uint_vec4_pointer(ins: list[tuple[int, list[int]]], var: int) -> bool:
    types = {a[0]: (o, a) for o, a in ins if o in (OP_TYPE_INT, OP_TYPE_VECTOR, OP_TYPE_POINTER)}
    ptr = next(a[0] for o, a in ins if o == OP_VARIABLE and a[1] == var)
    _, (_, _, vec) = types[ptr]
    _, (_, comp, n) = types[vec]
    return n == 4 and types[comp][0] == OP_TYPE_INT and types[comp][1][2] == 0


def test_an_integer_output_stores_its_bits(exe: Path, tmp_path: Path) -> None:
    out = patch(exe, tmp_path, shader("fs"), 1, OUTPUT)  # 6c9b4166, #64
    assert out is not None
    ins = instructions(out)
    assert uint_vec4_pointer(ins, 6)
    store = next(k for k, (o, _) in enumerate(ins) if o == OP_STORE)
    o, a = ins[store - 1]
    assert o == OP_BITCAST and a[2] == 8 and ins[store][1] == [6, a[1]]


def test_an_integer_input_loads_its_bits(exe: Path, tmp_path: Path) -> None:
    out = patch(exe, tmp_path, shader("vs"), 1, INPUT)
    assert out is not None
    ins = instructions(out)
    assert uint_vec4_pointer(ins, 6)
    load = next(k for k, (o, _) in enumerate(ins) if o == OP_LOAD)
    o, a = ins[load + 1]
    assert o == OP_BITCAST and a[:2] == [4, 11] and a[2] == ins[load][1][1]


@pytest.mark.parametrize(("stage", "umask", "sc"), [("fs", 2, OUTPUT), ("fs", 1, INPUT), ("vs", 0, INPUT)])
def test_nothing_to_retype(exe: Path, tmp_path: Path, stage: str, umask: int, sc: int) -> None:
    assert patch(exe, tmp_path, shader(stage), umask, sc) is None
