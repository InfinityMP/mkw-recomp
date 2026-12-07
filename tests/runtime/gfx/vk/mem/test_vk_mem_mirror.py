"""The VRAM mirror's copy lists in runtime/gfx/vk/mem/vk_mem_mirror.c, cut from the real source with the command
buffer scripted (each vkCmdCopyBuffer printed):

- range_add joins a range to the last one when it continues it in the same pool.
- copy_ranges records one copy command per pool, its ranges sorted, overlapping and adjacent ones merged, clamped to
  the pool's size (past it nothing), towards the mirror or back.
- a shadowed pool's mirror never claims writes its shadow does not hold yet: its generation is capped at the
  shadow's before the copies, so those pages go again at the next sync (#61, 6671d96d: the menu labels drew another
  frame's glyphs).

Usage: uv run pytest tests/runtime/gfx/vk/mem/test_vk_mem_mirror.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/mem/vk_mem_mirror.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int VkBuffer, VkCommandBuffer;
typedef struct { uint64_t srcOffset, dstOffset, size; } VkBufferCopy;
typedef struct PoolRec { int id; uint64_t import_lo, import_hi; VkBuffer buf, mbuf; const void *smap; uint64_t mgen, sgen; } PoolRec;
typedef struct { PoolRec *r; uint64_t off, size; } MRange;
static void vk_mem_grow(void **p, int *cap, size_t elem) {
    *cap = *cap ? *cap * 2 : 2;
    *p = realloc(*p, (size_t)*cap * elem);
}
static VkBufferCopy *mregions;
static int cregions;
static void vkCmdCopyBuffer(VkCommandBuffer cb, VkBuffer from, VkBuffer to, uint32_t n, const VkBufferCopy *r) {
    (void)cb;
    printf("copy %d->%d", from, to);
    for (uint32_t i = 0; i < n; i++) printf(" %llx+%llx", (unsigned long long)r[i].srcOffset, (unsigned long long)r[i].size);
    printf("\n");
}
typedef int PlatMutex;
static PlatMutex gen_lock;
static void gen_lock_x(void) {}
static void plat_mutex_unlock(PlatMutex *m) { (void)m; }

#include "ranges.inc"

static void cap_gens(MRange *a, int n) {
#include "cap.inc"
}

int main(int argc, char **argv) {
    (void)argc;
    // pool 1: 0x1000 bytes (buffers 10, mirror 11); pool 2: 0x10000 (20, 21)
    PoolRec p1 = {1, 0x100000, 0x101000, 10, 11, NULL, 0, 0}, p2 = {2, 0x200000, 0x210000, 20, 21, NULL, 0, 0};
    PoolRec *pa = &p1, *pb = &p2;
    if (pa > pb) pa = &p2, pb = &p1;   // copy_ranges orders pools by address
    MRange *a = NULL;
    int n = 0, cap = 0;
    if (!strcmp(argv[1], "add")) {
        range_add(&a, &n, &cap, &p1, 0x100, 0x100);
        range_add(&a, &n, &cap, &p1, 0x200, 0x80);   // continues it
        range_add(&a, &n, &cap, &p2, 0x280, 0x10);   // another pool
        range_add(&a, &n, &cap, &p1, 0x400, 0x10);   // a gap
        for (int i = 0; i < n; i++) printf("%d:%llx+%llx ", a[i].r->id, (unsigned long long)a[i].off, (unsigned long long)a[i].size);
        printf("\n");
    }
    if (!strcmp(argv[1], "copy")) {
        range_add(&a, &n, &cap, &p1, 0x800, 0x100);
        range_add(&a, &n, &cap, &p2, 0x40, 0x40);
        range_add(&a, &n, &cap, &p1, 0x100, 0x200);
        range_add(&a, &n, &cap, &p1, 0x200, 0x200);   // overlaps the one before
        range_add(&a, &n, &cap, &p1, 0xf80, 0x200);   // past the pool's end: clamped
        range_add(&a, &n, &cap, &p1, 0x2000, 0x10);   // wholly past it: nothing
        range_add(&a, &n, &cap, &p2, 0x80, 0x40);     // adjacent to p2's first
        uint64_t bytes = 0, copies = 0;
        int rec = copy_ranges(0, a, n, argc > 2, &bytes, &copies);
        printf("cmds %d bytes %llx regions %llu first %d\n", rec, (unsigned long long)bytes, (unsigned long long)copies,
               pa->id);
    }
    if (!strcmp(argv[1], "cap")) {
        static int shadow;
        PoolRec s1 = {1, 0, 0, 0, 0, &shadow, 9, 7}, s2 = {2, 0, 0, 0, 0, &shadow, 5, 7}, s3 = {3, 0, 0, 0, 0, NULL, 9, 0};
        MRange r[3] = {{&s1, 0, 1}, {&s2, 0, 1}, {&s3, 0, 1}};
        cap_gens(r, 3);
        printf("%llu %llu %llu\n", (unsigned long long)s1.mgen, (unsigned long long)s2.mgen, (unsigned long long)s3.mgen);
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {
        "ranges.inc": srccut.function(SOURCE, "static void range_add(")
        + srccut.function(SOURCE, "static int range_cmp(")
        + srccut.function(SOURCE, "static int copy_ranges("),
        "cap.inc": srccut.between(
            SOURCE, "    gen_lock_x();\n    for (int i = 0; i < n; i++) {", "    // #43 (RX 6650"
        ),
    }
    flags = ("-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function")
    return srccut.build(tmp_path_factory.mktemp("vk_mem_mirror"), HARNESS, cuts, flags=flags)


def out(exe: Path, *args: str) -> list[str]:
    r = srccut.run(exe, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_a_range_that_continues_the_last_joins_it(exe: Path) -> None:
    assert out(exe, "add") == ["1:100+180 2:280+10 1:400+10 "]


@pytest.mark.parametrize(
    ("direction", "pool1", "pool2"), [((), "11->10", "21->20"), (("to-mirror",), "10->11", "20->21")]
)
def test_one_copy_per_pool_merged_and_clamped(exe: Path, direction: tuple[str, ...], pool1: str, pool2: str) -> None:
    lines = out(exe, "copy", *direction)
    one, two = f"copy {pool1} 100+300 800+100 f80+80", f"copy {pool2} 40+80"
    assert lines[:2] == ([one, two] if lines[2].endswith("first 1") else [two, one])  # pools in address order
    assert lines[2].startswith("cmds 2 bytes 500 regions 4 ")


def test_a_shadowed_pools_mirror_claims_no_more_than_its_shadow(exe: Path) -> None:
    # #61: 9 capped at the shadow's 7; 5 kept; a pool without a shadow kept
    assert out(exe, "cap") == ["7 5 9"]
