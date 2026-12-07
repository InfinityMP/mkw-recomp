"""The capture replay's decisions in runtime/gfx/cap/cap_replay.c, cut from the real source (whole functions, and the
sections of cap_replay_main between their comments) with the back end and the process scripted:

- save_png: 1.8.0's RGB10A2 presents keep each channel's top 8 bits (be50805b), BGRA is swapped, alpha is opaque, and
  other formats are not saved.
- pin: one tex_t copy per serial, the same copy after the table grows.
- MKW_REPLAY_PREWARM makes MKW_PIPE_SYNC default to 0, as the prewarm needs; set to 1 by hand the prewarm is skipped
  with a word (47e28d83). A replay without it builds pipelines in order.
- a capture of another guest layout starts the replay over with the capture's bases, and only fails if that cannot
  be done (#1014).
- MapVirtual requests naming a pool the capture freed or never made unmap their pages instead of stopping the replay
  (#710: captures taken late in a session).

Usage: uv run pytest tests/runtime/gfx/cap/test_cap_replay.py
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "runtime/gfx/cap/cap_replay.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void rt_log(const char *f, ...) {
    __builtin_va_list ap;
    __builtin_va_start(ap, f);
    printf("log: ");
    vprintf(f, ap);
    printf("\n");
    __builtin_va_end(ap);
}
static void rt_fatal(const char *f, ...) {
    __builtin_va_list ap;
    __builtin_va_start(ap, f);
    printf("fatal: ");
    vprintf(f, ap);
    printf("\n");
    __builtin_va_end(ap);
    exit(3);
}
static int plat_setenv(const char *name, const char *value) {
#ifdef _WIN32
    return _putenv_s(name, value) == 0;
#else
    return setenv(name, value, 1) == 0;
#endif
}

enum { NVN_FORMAT_RGBA8 = 1, NVN_FORMAT_RGBA8_SRGB, NVN_FORMAT_BGRA8, NVN_FORMAT_BGRA8_SRGB, NVN_FORMAT_RGB10A2,
       NVN_FORMAT_R16F };
typedef struct { uint64_t serial; struct { int format; uint32_t width, height; } d; } tex_t;
typedef struct { int unused; } view_t;
typedef struct { int width, height, depth; } NVNcopyRegion;
typedef struct { const void *physical_pool; int64_t physical_offset, virtual_offset; uint64_t size; int32_t storage_class;
                 uint32_t padding; } nvn_mapping_t;
typedef struct pool_t pool_t;
static uint32_t texels[4];   // what the GPU image holds, 2x2
static void finish(void) {}
static void read_texels(const tex_t *t, const view_t *v, const NVNcopyRegion *r, void *out, uint64_t pitch, uint64_t n) {
    (void)t, (void)v, (void)r, (void)pitch;
    memcpy(out, texels, n);
}
static int map_virtual(pool_t *p, int n, const void *req) {
    (void)p;
    const nvn_mapping_t *r = req;
    for (int k = 0; k < n; k++) printf("map %p\n", r[k].physical_pool);
    return 1;
}
typedef struct {
    void (*finish)(void);
    void (*read_texels)(const tex_t *, const view_t *, const NVNcopyRegion *, void *, uint64_t, uint64_t);
    int (*pool_map_virtual)(pool_t *, int, const void *);
} GfxBackend;
static const GfxBackend backend = {finish, read_texels, map_virtual};
static uint8_t png[16];
static void rt_write_png(const char *path, const uint8_t *px, uint32_t w, uint32_t h) {
    (void)path;
    memcpy(png, px, 4ull * w * h);
}
static void vk_pipeline_async_enable(void) { printf("async %s\n", getenv("MKW_PIPE_SYNC")); }
static void vk_pipeline_prewarm(void) { printf("prewarm\n"); }
static int relayout_ok;
static int mem_relayout_reexec(uint64_t heap, uint64_t alias) {
    printf("reexec %#llx %#llx\n", (unsigned long long)heap, (unsigned long long)alias);
    return relayout_ok;
}
static const void *feed[2];   // what the capture stream gives next, record by record
static int nfeed;
static void cap_in_read(void *in, void *p, uint64_t n) { (void)in; memmove(p, feed[nfeed++], n); }

#include "fns.inc"

static void env(void) {
#include "env.inc"
}
typedef struct { struct { uint64_t base; } heap, alias, stack; } RtGuestLayout;
static void layout(uint64_t heap_here, uint64_t heap_there) {
    RtGuestLayout here = {{heap_here}, {0x2000}, {0x3000}};
    const RtGuestLayout *L = &here;
    struct { uint64_t heap_base, alias_base, stack_base; } m = {heap_there, 0x2000, 0x3000};
#include "layout.inc"
    printf("replays\n");
}
static void mapv(nvn_mapping_t *req, int n) {   // a CAP_MAPV record: the pool and count, then the requests
    static uint8_t buf[4096];
    void *in = NULL;
    uint64_t head[2] = {0x9000, (uint64_t)n};
    feed[0] = head, feed[1] = req;
    const GfxBackend *b = &backend;
    switch (1) {
#include "mapv.inc"
    }
}

int main(int argc, char **argv) {
    (void)argc;
    const char *s = argv[1];
    if (!strcmp(s, "png")) {
        tex_t t = {1, {atoi(argv[2]), 2, 2}};
        texels[0] = 0x3FFu << 20 | 0x200u << 10 | 0x004u;   // RGB10A2: R 4, G 512, B 1023 (A 0)
        texels[1] = 0x00332211u;                             // as 8-bit: R 0x11, G 0x22, B 0x33, A 0
        save_png(&backend, &t, "x.png");
        for (int i = 0; i < 8; i++) printf("%02x", png[i]);
        printf("\n");
    }
    if (!strcmp(s, "pin")) {   // 5000 serials: the table grows from 4096; each serial keeps its first copy
        const tex_t *first[5000];
        for (uint64_t i = 0; i < 5000; i++) {
            tex_t t = {i + 1, {(int)i, 0, 0}};
            first[i] = pin(&t);
        }
        int same = 0;
        for (uint64_t i = 0; i < 5000; i++) {
            tex_t t = {i + 1, {-1, 0, 0}};
            const tex_t *p = pin(&t);
            same += p == first[i] && p->d.format == (int)i;
        }
        printf("%d %llu\n", same, (unsigned long long)npins);
    }
    if (!strcmp(s, "env")) env();
    if (!strcmp(s, "layout")) {
        relayout_ok = argc > 3;
        layout(0x1000, strtoull(argv[2], NULL, 0));
    }
    if (!strcmp(s, "mapv")) {   // pools A and B made, B freed; requests naming A, B, C (never made) and none
        live_add(0xA0), live_add(0xB0), live_del(0xB0);
        nvn_mapping_t r[4] = {{(void *)0xA0}, {(void *)0xB0}, {(void *)0xC0}, {NULL}};
        mapv(r, 4);
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {
        "fns.inc": srccut.between(SOURCE, "static tex_t **pins;", "static int usage(void)")
        + srccut.function(SOURCE, "static void env_default("),
        "env.inc": srccut.between(SOURCE, "    const char *pw = getenv(", "    const char *par = getenv("),
        "layout.inc": srccut.between(SOURCE, "    if (m.heap_base != L->heap.base", "    // DeviceSetDepthMode"),
        "mapv.inc": srccut.between(SOURCE, "        case CAP_MAPV: {", "        case CAP_TEXREG: {").replace(
            "case CAP_MAPV:", "case 1:"
        ),
    }
    flags = ("-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function")
    return srccut.build(tmp_path_factory.mktemp("cap_replay"), HARNESS, cuts, flags=flags)


def out(exe: Path, *args: str, **env: str) -> list[str]:
    old = {k: os.environ.pop(k, None) for k in ("MKW_REPLAY_PREWARM", "MKW_PIPE_SYNC", *env)}
    os.environ.update(env)
    try:
        r = srccut.run(exe, *args)
    finally:
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    return r.stdout.splitlines() + ([f"exit {r.returncode}"] if r.returncode else [])


@pytest.mark.parametrize(
    ("fmt", "pixels"),
    [
        ("5", "0180ffff" + "843200ff"),  # RGB10A2: each channel's top 8 bits (the second texel read as one too)
        ("3", "f80004ff" + "332211ff"),  # BGRA: R and B swapped, alpha opaque
        ("1", "0400f8ff" + "112233ff"),  # RGBA8 as it is, alpha opaque
    ],
)
def test_presents_saved_as_8_bit_rgba(exe: Path, fmt: str, pixels: str) -> None:
    assert out(exe, "png", fmt) == [pixels]


def test_other_present_formats_are_not_saved(exe: Path) -> None:
    lines = out(exe, "png", "6")
    assert lines[0].startswith("log: cap: present of NVN format 0x6 not saved")
    assert lines[1] == "0" * 16


def test_one_copy_per_serial_after_the_table_grows(exe: Path) -> None:
    assert out(exe, "pin") == ["5000 5000"]


def test_replay_builds_pipelines_in_order_by_default(exe: Path) -> None:
    assert out(exe, "env") == ["async 1"]


def test_prewarm_makes_pipelines_asynchronous(exe: Path) -> None:
    assert out(exe, "env", MKW_REPLAY_PREWARM="1") == ["async 0", "prewarm"]


def test_prewarm_with_pipe_sync_by_hand_says_why_it_skips(exe: Path) -> None:
    lines = out(exe, "env", MKW_REPLAY_PREWARM="1", MKW_PIPE_SYNC="1")
    assert lines == ["async 1", "log: cap: MKW_REPLAY_PREWARM needs MKW_PIPE_SYNC=0: no prewarm"]


def test_same_layout_replays(exe: Path) -> None:
    assert out(exe, "layout", "0x1000") == ["replays"]


def test_another_layout_starts_over_with_the_captures_bases(exe: Path) -> None:
    lines = out(exe, "layout", "0x5000", "reexec-ok")
    assert lines[0].startswith("log: cap: guest layout differs") and lines[1:] == ["reexec 0x5000 0x2000", "replays"]


def test_another_layout_that_cannot_start_over_fails(exe: Path) -> None:
    lines = out(exe, "layout", "0x5000")
    assert lines[-2:] == [
        "fatal: cap: guest layout differs from the capture's (heap 0x1000 here, 0x5000 there)",
        "exit 3",
    ]


def test_mapvirtual_naming_a_freed_pool_unmaps(exe: Path) -> None:
    lines = out(exe, "mapv")
    assert lines[0].startswith("log: cap: MapVirtual requests naming a pool the capture never made")
    maps = [line.split()[1] for line in lines[1:]]
    assert len(maps) == 4 and maps[0].lower().endswith("a0")  # A kept; B (freed), C (never made) and none unmap
    assert all(m.lower() in ("(nil)", "0000000000000000", "0x0", "0") for m in maps[1:])
