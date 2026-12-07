"""The checks of runtime/gfx/nvn/host/gfx_shader.c on the prepared shader cache, cut from the real source:

- reflection_valid: a .res.json is one JSON object naming its stage (vs, ps, cs, task, mesh) with no NUL inside; one an
  interrupted write left zero-filled (3647 of 21924 in one cache) is refused instead of read as a vertex shader with no
  resources.
- spirv_complete: every instruction after the header has a word count and the last ends at the module's end.
- gfx_shader_first_store: a compute program's first-invocation reset form, kept for an indirect dispatch only when
  the translator marked it safe there (#524, #1065).
- gfx_shader_key_hex.

Usage: uv run pytest tests/runtime/gfx/nvn/host/test_gfx_shader.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/host/gfx_shader.c"

HARNESS = r"""
#include <assert.h>
#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct { int first_store, first_store_indirect; } GfxShader;
#include "pieces.inc"

static int res(const char *s) { return reflection_valid(s, strlen(s)); }

int main(void) {
    assert(res("{\"stage\": \"cs\", \"ssbos\": []}"));
    assert(res("  {\"stage\":\"mesh\"}\n"));
    assert(res("{\"stage\": \"task\"}") && res("{\"stage\": \"vs\"}") && res("{\"stage\": \"ps\"}"));
    assert(!res("{\"stage\": \"gs\"}"));
    assert(!res("{\"ssbos\": []}"));                       // no stage
    assert(!res("\"stage\": \"cs\""));                     // not an object
    assert(!res("") && !res("{}"));
    static const char zeroed[16] = {'{', '"'};             // an interrupted write: zeros after the first bytes
    assert(!reflection_valid(zeroed, sizeof zeroed));
    const char nul[] = "{\"stage\": \"cs\"}\0}";
    assert(!reflection_valid(nul, sizeof nul - 1));

    uint32_t m[9] = {0x07230203, 0x10000, 0, 8, 0, 2u << 16 | 17, 1, 1u << 16 | 253, 0};
    assert(spirv_complete(m, 8));
    assert(!spirv_complete(m, 9));                          // a zero word: no count
    assert(!spirv_complete(m, 6));                          // the last instruction runs past the end
    assert(spirv_complete(m, 7));                           // cut between two instructions: complete
    assert(spirv_complete(m, 5));                           // header only

    GfxShader s = {2, 0};
    assert(gfx_shader_first_store(&s, 0) == 2 && gfx_shader_first_store(&s, 1) == 0);
    s.first_store_indirect = 1;
    assert(gfx_shader_first_store(&s, 1) == 2);

    uint8_t key[32] = {0x0f, 0xde, 0x43};
    char hex[65];
    gfx_shader_key_hex(key, hex);
    assert(strlen(hex) == 64 && !strncmp(hex, "0fde4300", 8));
    puts("ok");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    heads = ("static int reflection_valid(", "static int spirv_complete(", "int gfx_shader_first_store(",
             "void gfx_shader_key_hex(")  # fmt: skip
    pieces = "".join(srccut.function(SOURCE, h) for h in heads)
    return srccut.build(tmp_path_factory.mktemp("gfx_shader"), HARNESS, {"pieces.inc": pieces},
                        flags=("-std=gnu11", "-Wall", "-Werror"))  # fmt: skip


def test_cache_checks(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout == "ok\n", r.stdout + r.stderr
