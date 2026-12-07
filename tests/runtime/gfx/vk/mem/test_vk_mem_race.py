"""The shadow race checks of runtime/gfx/vk/mem/vk_mem_race.c (race_level, race_note, race_check, race_log,
watch_init, watch_copy), cut from the real source over a model shadow pool, guest memory and fence counters:

- MKW_SHADOW_RACE=1 logs a copy that changes bytes a submission not done yet reads (not the one being synced) with
  how many differ and where; MKW_FENCE_EARLY with its precise guard (MKW_FENCE_EARLY_GUARD unset or 2) returns the
  newest such submission's fence for the copy to wait on; MKW_SHADOW_RACE=frame counts by the reader's frame age.
- notes are kept per pool, a range already noted for the same fence is not noted again, and finished ones go.
- MKW_SHADOW_WATCH=<lo>-<hi>[,...] logs every change a copy makes inside its ranges, and how much of it is to zero.

Usage: uv run pytest tests/runtime/gfx/vk/mem/test_vk_mem_race.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/mem/vk_mem_race.c"

HARNESS = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int PlatMutex;
#define PLAT_MUTEX_INIT 0
static void plat_mutex_lock(PlatMutex *m) { (void)m; }
static void plat_mutex_unlock(PlatMutex *m) { (void)m; }
typedef struct { uint8_t *smap; uint64_t import_lo, import_hi; } PoolRec;
static const char *knobs[3];   // MKW_SHADOW_RACE, MKW_FENCE_EARLY, MKW_FENCE_EARLY_GUARD, MKW_SHADOW_WATCH
static const char *watch_knob;
static const char *cfg_get(const char *name) {
    if (!strcmp(name, "MKW_SHADOW_RACE")) return knobs[0];
    if (!strcmp(name, "MKW_FENCE_EARLY")) return knobs[1];
    if (!strcmp(name, "MKW_FENCE_EARLY_GUARD")) return knobs[2];
    if (!strcmp(name, "MKW_SHADOW_WATCH")) return watch_knob;
    return NULL;
}
static void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    printf("log ");
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
}
static void rt_fatal(const char *fmt, ...) { (void)fmt; exit(3); }
static uint64_t cur_fence, done_fence, vk_exec_presented;
static uint64_t vk_exec_recording_fence(void) { return cur_fence; }
static uint64_t vk_sync_fence_done(void) { return done_fence; }
static uint8_t guest[0x3000];
static void mem_copy_out(uint8_t *dst, uint64_t addr, uint64_t len) { memcpy(dst, guest + addr, len); }
static void vk_mem_grow(void **arr, int *cap, size_t elem) {
    *cap = *cap ? *cap * 2 : 4;
    *arr = realloc(*arr, (size_t)*cap * elem);
}

#include "race.inc"

static uint8_t shadow[0x1000];
static PoolRec pool = {shadow, 0x1000, 0x2000}, other = {shadow, 0x1000, 0x2000};

static void sync_shadow(void) { memcpy(shadow, guest + 0x1000, 0x1000); }
static void poke(uint64_t lo, uint64_t n, uint8_t v) { memset(guest + lo, v, n); }

int main(int argc, char **argv) {
    for (int i = 0; i < 3 && i + 2 < argc; i++) knobs[i] = argv[i + 2][0] == '-' ? NULL : argv[i + 2];
    printf("level %d\n", race_level());
    const char *w = argv[1];
    if (!strcmp(w, "level")) return 0;
    if (!strcmp(w, "log")) {   // MKW_SHADOW_RACE=1
        cur_fence = 5, race_note(&pool, 0x1100, 0x1200);
        race_note(&pool, 0x1110, 0x1180);   // inside one already noted for fence 5: not again
        cur_fence = 6, race_note(&other, 0x1100, 0x1200);   // another pool, the same range
        race_log(1);
        done_fence = 3;
        poke(0x1150, 16, 0xAA);
        printf("wait %llu\n", (unsigned long long)race_check(&pool, 0x1000, 0x2000, 7, NULL));
        printf("wait %llu\n", (unsigned long long)race_check(&pool, 0x1000, 0x2000, 5, NULL));   // its own sync
        printf("wait %llu\n", (unsigned long long)race_check(&pool, 0x1200, 0x1300, 7, NULL));   // outside the range
        done_fence = 5;
        printf("wait %llu\n", (unsigned long long)race_check(&pool, 0x1000, 0x2000, 7, NULL));   // done by now
        race_log(2);
    } else if (!strcmp(w, "guard")) {   // MKW_FENCE_EARLY: the newest fence whose range changes
        cur_fence = 5, race_note(&pool, 0x1100, 0x1200);
        cur_fence = 6, race_note(&pool, 0x1180, 0x1280);
        cur_fence = 7, race_note(&pool, 0x1400, 0x1500);   // unchanged bytes
        done_fence = 4;
        poke(0x1190, 4, 0x11);
        printf("wait %llu\n", (unsigned long long)race_check(&pool, 0x1000, 0x2000, 9, NULL));
        static uint8_t old[0x1000];   // a merge: old holds the shadow's bytes from before, the shadow the new ones
        memcpy(old, shadow, sizeof old);
        sync_shadow();
        printf("merge wait %llu\n", (unsigned long long)race_check(&pool, 0x1000, 0x2000, 9, old));
        memcpy(old, shadow, sizeof old);
        printf("unchanged merge wait %llu\n", (unsigned long long)race_check(&pool, 0x1000, 0x2000, 9, old));
        race_log(3);
    } else if (!strcmp(w, "frame")) {   // MKW_SHADOW_RACE=frame
        vk_exec_presented = 10, cur_fence = 5, race_note(&pool, 0x1100, 0x1200);   // frame 10 read it
        vk_exec_presented = 11, cur_fence = 6, race_note(&pool, 0x1300, 0x1400);   // frame 11 read it
        race_note(&other, 0x1100, 0x1200);   // another pool's range: not this copy's
        done_fence = 6;   // done: frame mode keeps them anyway
        poke(0x1100, 8, 0x22), poke(0x1300, 3, 0x33);
        race_check(&pool, 0x1000, 0x2000, 7, NULL);   // at frame 11: 8 bytes under the frame before, 3 under this one
        vk_exec_presented = 14;
        sync_shadow();
        poke(0x1100, 8, 0x44);
        race_check(&pool, 0x1000, 0x2000, 8, NULL);   // frame 10's note is 4 frames old: gone
        vk_exec_presented = 130;
        race_check(&pool, 0x1000, 0x1001, 9, NULL);   // 120 frames on: the summary line
    } else if (!strcmp(w, "watch")) {
        watch_knob = argv[5];
        watch_init();
        printf("hi %#llx in %d %d %d\n", (unsigned long long)watch_hi, watched_range(0x1000, 0x1001),
               watched_range(0x2000, 0x2100), watched_range(0x2fff, 0x3000));
        poke(0x1010, 4, 0), poke(0x1014, 2, 0x55);
        memset(shadow, 0x77, 0x40);
        watch_copy(&pool, 0x1000, 0x1100, 4);
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "#define RACE_LINES", "uint64_t watch_hi;")
    cut = cut.replace(srccut.function(SOURCE, "void race_wait("), "")  # Vulkan's timeline wait: the guard's caller
    cut += srccut.between(SOURCE, "uint64_t watch_hi;", "void watch_event(")
    return srccut.build(tmp_path_factory.mktemp("race"), HARNESS, {"race.inc": cut})


def run(exe: Path, *args: str) -> list[str]:
    r = srccut.run(exe, *args)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if not line.startswith("log mem: shadow copies over")]


@pytest.mark.parametrize(
    ("knobs", "level"),
    [
        (("-", "-", "-"), 0),
        (("1", "-", "-"), 1),
        (("0", "-", "-"), 0),
        (("frame", "-", "-"), 3),
        (("-", "1", "-"), 2),  # MKW_FENCE_EARLY with its precise guard by default
        (("-", "1", "2"), 2),
        (("-", "1", "1"), 0),  # the coarse guard: no notes
        (("-", "0", "-"), 0),
    ],
)
def test_level(exe: Path, knobs: tuple[str, str, str], level: int) -> None:
    assert run(exe, "level", *knobs)[0] == f"level {level}"


def test_log_mode(exe: Path) -> None:
    assert run(exe, "log", "1", "-", "-")[1:] == [
        "log mem: shadow race at frame 1: 0 copies over ranges a running submission reads, 0 bytes changed; "
        "2 ranges noted; 0 copies waited for it, 0.0 ms",  # one per pool: the range inside one already noted is not
        "log srace: f0 copy sync 7 (done 3) over [0x1100, 0x1200) read by 5: 16 bytes differ in [0x1150, 0x115f]",
        "wait 5",
        "wait 0",  # the submission being synced reads its own bytes
        "wait 0",
        "wait 0",
        "log mem: shadow race at frame 2: 1 copies over ranges a running submission reads, 16 bytes changed; "
        "1 ranges noted; 0 copies waited for it, 0.0 ms",  # the finished note of this pool went; the other pool's stays
    ]


def test_guard_waits_for_the_newest_reader(exe: Path) -> None:
    out = run(exe, "guard", "-", "1", "-")
    assert out[1:4] == ["wait 6", "merge wait 6", "unchanged merge wait 0"]
    # each changed note a hit (fence 5 then 6, twice), no bytes counted and no srace lines with the guard
    assert "4 copies over ranges a running submission reads, 0 bytes" in out[4] and "srace:" not in "".join(out)


def test_frame_mode_counts_by_age(exe: Path) -> None:
    out = run(exe, "frame", "frame", "-", "-")
    assert out[1:] == [
        "log srace-frame: f11 copy for submission 7 changes 8 bytes in [0x1100, 0x1107] that frame f10 read "
        "(pool [0x1000, 0x2000))",
        "log mem: shadow race by frame at frame 130: 8.0 KiB copied in, 0.8 KiB noted as read; changed under an "
        "earlier submission of the same frame 3 bytes (1 copies), under the frame before 8 bytes (1), under the one "
        "before that 0 bytes (0); 0 ranges noted",
        "log srace-top: f130 page 0x1000 of pool [0x1000, 0x2000) (4 KiB): 8 bytes in 1 copies under the frame before",
        "log srace-top: f130 1 pages in all, 0 bytes in pages past the first 256",
    ]


def test_watch(exe: Path) -> None:
    out = run(exe, "watch", "-", "-", "-", "1000-1020,2f00-3000")
    assert out[1:] == [
        "log mem: shadow changes over [0x1000, 0x1020) logged (MKW_SHADOW_WATCH)",
        "log mem: shadow changes over [0x2f00, 0x3000) logged (MKW_SHADOW_WATCH)",
        "hi 0x3000 in 1 0 1",
        "log swatch: f0 sync 4 (done 0) copy [0x1000, 0x1020): 32 bytes change from 0x1000, 30 of them to zero",
    ]
