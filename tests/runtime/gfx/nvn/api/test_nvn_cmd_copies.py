"""The recording copies of runtime/gfx/nvn/api/nvn_cmd_copies.c, cut from the real source (with its real nvn_hmap.h) and
driven through their entry points with a fake replay counter:

- the block cache (MKW_COPY_CACHE): blocks of 256 KiB or more come back to the next request that fits in up to half as
  much again, the smallest such first; at most 24 blocks and 64 MiB are kept, the oldest going first; smaller blocks and
  MKW_COPY_CACHE=0 go to the allocator.
- adding control memory again releases the copies recorded in it, by 64 KiB block and by overlap; a copy recorded with
  no control memory goes in its own index by command memory, which releasing control memory leaves alone (#961: the
  1.8.0 buffer recorded each frame with no control memory left its copy live forever).
- a released copy a queued submission still reads is kept until the replay passes that submission; a submission of a
  copy that an earlier queued one reads gets a clone, unless the copy holds no deferred binds or it is the same submit.
- a copy's records are checked: OP_BEGIN first, OP_END last and at the end, no jump or call, sizes 8-byte multiples.
- a large recording's buffer becomes its copy (MKW_REC_HANDOVER) only with the cache on; a queue order stream is framed
  by OP_BEGIN and OP_END and freed once replayed.

Usage: uv run pytest tests/runtime/gfx/nvn/api/test_nvn_cmd_copies.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/api/nvn_cmd_copies.c"
HMAP = ROOT / "runtime/gfx/nvn/api/nvn_hmap.h"

HARNESS = r"""
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "nvn_hmap.h"

typedef int PlatMutex;
#define PLAT_MUTEX_INIT 0
static void plat_mutex_lock(PlatMutex *m) { (void)m; }
static void plat_mutex_unlock(PlatMutex *m) { (void)m; }
static void plat_mutex_lock_shared(PlatMutex *m) { (void)m; }
static void plat_mutex_unlock_shared(PlatMutex *m) { (void)m; }
static int knob_cache = 1, knob_handover = 1;
static int rt_knob(const char *name, const char *def) {
    (void)def;
    return !strcmp(name, "COPY_CACHE") ? knob_cache : knob_handover;
}
#define RT_KNOB_ON(mode) ((mode) == 2 ? 0 : (mode) == 3 ? 1 : (mode))
static void rt_log(const char *fmt, ...) { (void)fmt; }
#define NVN_LOG(...) ((void)0)
static void rt_fatal(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    printf("fatal: ");
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    exit(3);
}
static const char *cfg_get(const char *name) { (void)name; return NULL; }
static uint64_t replayed_now;
static uint64_t gfx_replayed_submits(void) { return replayed_now; }
static uint64_t cmd_pin_count(void) { return 0; }
typedef struct { int x; } tex_t;
typedef struct { uint32_t op, size; } op_hdr;
enum { OP_END, OP_JUMP, OP_BEGIN, OP_CALL, OP_DRAW, OP_COUNT_ };

#include "copies.inc"

#define KIB 1024u
#define MIB (1024u * 1024u)

// a recording of k draw records of 16 bytes between OP_BEGIN and OP_END; *n its size
static uint8_t *recording(int k, size_t *n) {
    *n = 8 + 16 * (size_t)k + 8;
    uint8_t *p = calloc(1, *n);
    op_hdr b = {OP_BEGIN, 8}, d = {OP_DRAW, 16}, e = {OP_END, 8};
    memcpy(p, &b, 8);
    for (int i = 0; i < k; i++) memcpy(p + 8 + 16 * i, &d, 8);
    memcpy(p + *n - 8, &e, 8);
    return p;
}

static uint8_t *copy_at(int by_command, uintptr_t lo, uintptr_t hi) {
    size_t n;
    uint8_t *r = recording(2, &n), *c = cmd_copy_flatten(r, n);
    free(r);
    cmd_copy_add(by_command, lo, hi, c);
    return c;
}

static void cache(void) {
    copy_prefix *a = block_get(300 * KIB);
    printf("cap %llu made %llu\n", (unsigned long long)a->cap, (unsigned long long)block_made);
    block_put(a);
    copy_prefix *b = block_get(256 * KIB);   // 384 KiB kept fits a request of 256 KiB (up to 1.5x)
    printf("reused %d hits %llu kept %d\n", b == a, (unsigned long long)block_hits, nblocks);
    block_put(b);
    copy_prefix *c = block_get(800 * KIB);   // 384 KiB is too small
    printf("too small reused %d made %llu\n", c == a, (unsigned long long)block_made);
    copy_prefix *d = block_get(256 * KIB);
    block_put(c);
    block_put(d);
    copy_prefix *e = block_get(260 * KIB);   // both kept fit only... 384 KiB yes, ~960 KiB no (over 1.5x)
    printf("fit %llu\n", (unsigned long long)e->cap);
    block_put(e);
    copy_prefix *f = block_get(700 * KIB);   // the 960 KiB one; the 384 KiB one is too small
    printf("fit %llu\n", (unsigned long long)f->cap);
    copy_prefix *s = block_get(100 * KIB);
    printf("small cap %llu\n", (unsigned long long)s->cap);
    block_put(s);
    printf("kept %d\n", nblocks);
}

static void pick(void) {   // kept 448 KiB (older) and 384 KiB: a 300 KiB request takes the smaller
    copy_prefix *x = block_get(350 * KIB), *y = block_get(300 * KIB);
    block_put(x);
    block_put(y);
    copy_prefix *z = block_get(300 * KIB);
    printf("smaller %d\n", z == y);
    copy_prefix *w = block_get(256 * KIB);   // 448 KiB is more than half again 256 KiB: a new block
    printf("new %d made %llu\n", w != x, (unsigned long long)block_made);
}

static void bounds(void) {
    copy_prefix *v[30];
    for (int i = 0; i < 30; i++) v[i] = block_get(256 * KIB + (size_t)i * 64 * KIB);   // 30 distinct sizes
    for (int i = 0; i < 30; i++) block_put(v[i]);
    printf("kept %d bytes %llu oldest %llu\n", nblocks, (unsigned long long)block_bytes,
           (unsigned long long)blocks[0]->cap);
}

static void bytes(void) {   // 3 blocks of ~34 MiB: two would pass 64 MiB, so each one kept sends the older away
    copy_prefix *big[3];
    for (int i = 0; i < 3; i++) big[i] = block_get(30 * MIB);
    for (int i = 0; i < 3; i++) block_put(big[i]);
    printf("kept %d newest %d bytes %llu\n", nblocks, blocks[0] == big[2], (unsigned long long)block_bytes);
}

static void release(void) {
    uint8_t *a = copy_at(0, 0x10000, 0x10100), *b = copy_at(0, 0x30000, 0x50000), *c = copy_at(1, 0x10000, 0x10100);
    printf("live %d %d %d n %llu\n", nvn_handle_live((uintptr_t)a), nvn_handle_live((uintptr_t)b),
           nvn_handle_live((uintptr_t)c), (unsigned long long)ncopies);
    cmd_copies_release(0, 0x10100, 0x30000);   // touches neither a (ends at 0x10100) nor b (starts at 0x30000)
    printf("live %d %d %d\n", nvn_handle_live((uintptr_t)a), nvn_handle_live((uintptr_t)b), nvn_handle_live((uintptr_t)c));
    cmd_copies_release(0, 0x100ff, 0x10101);   // a, one byte in; not c, keyed by command memory
    printf("live %d %d %d\n", nvn_handle_live((uintptr_t)a), nvn_handle_live((uintptr_t)b), nvn_handle_live((uintptr_t)c));
    cmd_copies_release(0, 0x2ff00, 0x30001);   // b, from a range that starts a page before it
    printf("live %d %d %d\n", nvn_handle_live((uintptr_t)a), nvn_handle_live((uintptr_t)b), nvn_handle_live((uintptr_t)c));
    cmd_copies_release(1, 0x10000, 0x20000);
    printf("live %d %d %d n %llu bytes %llu\n", nvn_handle_live((uintptr_t)a), nvn_handle_live((uintptr_t)b),
           nvn_handle_live((uintptr_t)c), (unsigned long long)ncopies, (unsigned long long)copy_bytes);
}

static void zombies_(void) {
    uint8_t *a = copy_at(0, 0x10000, 0x10100), *b = copy_at(0, 0x20000, 0x20100);
    uint64_t now = cmd_submit_next();   // 1
    cmd_copy_touch((uintptr_t)a, now, "t");
    cmd_copy_touch((uintptr_t)b, now, "t");
    replayed_now = 0;
    cmd_copies_release(0, 0x10000, 0x10100);   // submit 1 still queued: kept
    printf("zombies %u live %d\n", nzombies, nvn_handle_live((uintptr_t)a));
    cmd_copies_release(0, 0x50000, 0x50100);   // a sweep before submit 1 is replayed frees nothing
    printf("zombies %u\n", nzombies);
    replayed_now = 1;
    cmd_copies_release(0, 0x50000, 0x50100);   // now it goes
    printf("zombies %u\n", nzombies);
    cmd_copies_release(0, 0x20000, 0x20100);   // b: its last use already replayed, freed at once
    printf("zombies %u\n", nzombies);
}

static void clones(void) {
    uint8_t *a = copy_at(0, 0x10000, 0x10100);
    uint64_t h = (uintptr_t)a, out;
    replayed_now = 0;
    cmd_copies_claim_async(&h, &out, 1, 1);
    printf("first %d clones %llu\n", out == h, (unsigned long long)n_clones);
    cmd_copies_claim_async(&h, &out, 1, 1);   // the same submit again: no clone
    printf("same %d clones %llu\n", out == h, (unsigned long long)n_clones);
    cmd_copies_claim_async(&h, &out, 1, 2);   // submit 1 still queued, deferred binds unknown: a clone
    printf("queued %d clones %llu zombies %u same bytes %d\n", out == h, (unsigned long long)n_clones, nzombies,
           !memcmp((uint8_t *)(uintptr_t)out, a, nvn_copy_size(h)) && nvn_copy_size(out) == nvn_copy_size(h));
    cmd_copy_set_deferred(h, 0);   // holds none: shared
    cmd_copies_claim_async(&h, &out, 1, 3);
    printf("no deferred %d clones %llu\n", out == h, (unsigned long long)n_clones);
    replayed_now = 3;
    cmd_copy_set_deferred(h, 1);
    cmd_copies_claim_async(&h, &out, 1, 4);   // everything replayed
    printf("replayed %d clones %llu zombies %u\n", out == h, (unsigned long long)n_clones, nzombies);
    uint64_t gone = h + 8;
    cmd_copies_claim_async(&gone, &out, 1, 5);
}

static void records(const char *what) {
    size_t n;
    uint8_t *r = recording(3, &n);
    op_hdr *d = (op_hdr *)(void *)(r + 8);
    if (!strcmp(what, "jump")) d->op = OP_JUMP;
    if (!strcmp(what, "call")) d->op = OP_CALL;
    if (!strcmp(what, "odd")) d->size = 12;
    if (!strcmp(what, "unknown")) d->op = OP_COUNT_;
    if (!strcmp(what, "nobegin")) ((op_hdr *)(void *)r)->op = OP_DRAW;
    if (!strcmp(what, "short")) n -= 8;   // the end record cut off
    if (!strcmp(what, "tail")) {           // bytes after OP_END
        r = realloc(r, n + 16);
        memset(r + n, 0, 16);
        n += 16;
    }
    uint8_t *c = cmd_copy_flatten(r, n);
    printf("ok %zu %d\n", (size_t)nvn_copy_size((uintptr_t)c), !memcmp(c, r, n));
}

static void handover(void) {
    printf("takes %d %d\n", cmd_copy_takes(256 * KIB), cmd_copy_takes(256 * KIB - 8));
    size_t got;
    uint8_t *seg = cmd_seg_resize(NULL, 0, 300 * KIB, &got), *r;
    size_t n;
    r = recording(5, &n);
    memcpy(seg, r, n);
    seg = cmd_seg_resize(seg, n, 600 * KIB, &got);   // grown: the records move with it
    uint8_t *c = cmd_copy_take(seg, n);
    printf("same %d size %zu records %d room %d\n", c == seg, (size_t)nvn_copy_size((uintptr_t)c), !memcmp(c, r, n),
           got >= 600 * KIB);
}

static void stream(void) {
    uint8_t *ops = nvn_stream_alloc(32);
    memset(ops, 0x5a, 32);
    uint64_t h = nvn_stream_commit(ops, 32);
    const op_hdr *b = (const op_hdr *)(uintptr_t)h, *e = (const op_hdr *)(uintptr_t)(h + 40);
    printf("begin %u %u end %u %u size %llu zombies %u\n", b->op, b->size, e->op, e->size,
           (unsigned long long)nvn_copy_size(h), nzombies);
    replayed_now = nsubmits;
    cmd_copies_release(0, 0x90000, 0x90100);
    printf("zombies %u\n", nzombies);
}

int main(int argc, char **argv) {
    if (argc > 2) knob_cache = atoi(argv[2]);
    if (argc > 3) knob_handover = atoi(argv[3]);
    const char *w = argv[1];
    if (!strcmp(w, "cache")) cache();
    else if (!strcmp(w, "bounds")) bounds();
    else if (!strcmp(w, "bytes")) bytes();
    else if (!strcmp(w, "pick")) pick();
    else if (!strcmp(w, "release")) release();
    else if (!strcmp(w, "zombies")) zombies_();
    else if (!strcmp(w, "clones")) clones();
    else if (!strcmp(w, "handover")) handover();
    else if (!strcmp(w, "stream")) stream();
    else records(w);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    text = SOURCE.read_text(encoding="utf-8")
    cut = text[text.index("#define COPY_MAGIC") :]  # the whole file after its includes
    hmap = HMAP.read_text(encoding="utf-8")
    return srccut.build(tmp_path_factory.mktemp("copies"), HARNESS, {"copies.inc": cut, "nvn_hmap.h": hmap})


def run(exe: Path, *args: str) -> list[str]:
    r = srccut.run(exe, *args)
    assert r.returncode in (0, 3), r.stderr
    return r.stdout.splitlines()


def test_cache_gives_a_kept_block_to_a_request_it_fits(exe: Path) -> None:
    assert run(exe, "cache") == [
        "cap 393216 made 1",  # 300 KiB and an eighth, in 64 KiB steps
        "reused 1 hits 1 kept 0",
        "too small reused 0 made 2",
        "fit 393216",  # the smallest that fits: 384 KiB, not 960 KiB
        "fit 983040",
        "small cap 0",  # under 256 KiB: the allocator's, not kept
        "kept 1",
    ]


def test_cache_takes_the_smallest_block_that_fits(exe: Path) -> None:
    assert run(exe, "pick") == ["smaller 1", "new 1 made 3"]


def test_cache_off_keeps_nothing(exe: Path) -> None:
    out = run(exe, "cache", "0")
    # hits and kept, not the address: the allocator may give the block it was just given back (Windows' heap does)
    assert out[0] == "cap 0 made 0" and out[1].endswith(" hits 0 kept 0")


def cap(kib: int) -> int:
    """block_get's room for a request of kib KiB: an eighth more, in 64 KiB steps."""
    return (kib * 1024 * 9 // 8 + 0xFFFF) & ~0xFFFF


def test_cache_keeps_24_blocks_the_oldest_going_first(exe: Path) -> None:
    caps = [cap(256 + i * 64) for i in range(30)]
    assert run(exe, "bounds") == [f"kept 24 bytes {sum(caps[6:])} oldest {caps[6]}"]


def test_cache_keeps_at_most_64_mib(exe: Path) -> None:
    assert run(exe, "bytes") == [f"kept 1 newest 1 bytes {cap(30 * 1024)}"]


def test_release_by_overlap_and_by_the_right_index(exe: Path) -> None:
    assert run(exe, "release") == [
        "live 1 1 1 n 3",
        "live 1 1 1",
        "live 0 1 1",  # #961: the copy keyed by command memory stays
        "live 0 0 1",
        "live 0 0 0 n 0 bytes 0",
    ]


def test_a_copy_still_queued_waits_for_the_replay(exe: Path) -> None:
    assert run(exe, "zombies") == ["zombies 1 live 0", "zombies 1", "zombies 0", "zombies 0"]


def test_a_copy_an_earlier_submit_reads_is_cloned(exe: Path) -> None:
    out = run(exe, "clones")
    assert out[-1].endswith("is not a live recording (released or never recorded)")  # a handle never recorded
    assert out[:-1] + ["fatal"] == [
        "first 1 clones 0",
        "same 1 clones 0",
        "queued 0 clones 1 zombies 1 same bytes 1",
        "no deferred 1 clones 1",
        "replayed 1 clones 1 zombies 0",
        "fatal",
    ]


@pytest.mark.parametrize("bad", ["jump", "call", "odd", "unknown", "nobegin", "short", "tail"])
def test_a_corrupt_recording_stops_at_its_copy(exe: Path, bad: str) -> None:
    out = run(exe, bad)
    assert len(out) == 1 and out[0].startswith("fatal: nvn: "), out


def test_a_good_recording_is_copied_whole(exe: Path) -> None:
    assert run(exe, "good") == ["ok 64 1"]


def test_handover_takes_large_buffers_with_the_cache_on(exe: Path) -> None:
    assert run(exe, "handover") == ["takes 1 0", "same 1 size 96 records 1 room 1"]
    assert run(exe, "handover", "0")[0] == "takes 0 0"  # no cache, no handover
    assert run(exe, "handover", "1", "0")[0] == "takes 0 0"


def test_a_stream_is_framed_and_freed_once_replayed(exe: Path) -> None:
    assert run(exe, "stream") == ["begin 2 8 end 0 8 size 48 zombies 1", "zombies 0"]
