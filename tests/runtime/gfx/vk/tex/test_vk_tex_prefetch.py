"""The prefetch thread of runtime/gfx/vk/tex/vk_tex_prefetch.c (pf_main, MKW_TEX_PREFETCH), cut from the real source and
run over a fake clock, a scripted race and a queue of registrations:

- while a race runs the thread makes nothing and counts the pause, 250 ms at a time; the queue waits and is made once
  the race ends (d8151502, #1023: the grind cost the 4-player game thread ~5 ms a frame).
- out of a race, each texture waits PF_DELAY_NS (300 ms) after its registration, in registration order, and one
  already due is made at once.

Usage: uv run pytest tests/runtime/gfx/vk/tex/test_vk_tex_prefetch.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/tex/vk_tex_prefetch.c"

HARNESS = r"""
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef int PlatOnce, PlatMutex, PlatCond;
#define PLAT_ONCE_INIT 0
#define PLAT_MUTEX_INIT 0
#define PLAT_COND_INIT 0
#define PF_QUEUE 8
#define PF_SEEN 16
#define PF_DELAY_NS 300000000ull
typedef struct { int id; } tex_t;
static _Thread_local int tex_pf_thread;

static uint64_t clock_ns, race_until_ns;
static jmp_buf idle;
static void plat_thread_background(void) {}
static void tex_par_solo_here(void) {}
static void plat_mutex_lock(PlatMutex *m) { (void)m; }
static void plat_mutex_unlock(PlatMutex *m) { (void)m; }
static uint64_t plat_now_ns(void) { return clock_ns; }
static void plat_sleep_ns(uint64_t ns) { clock_ns += ns; }
static int race_scene_on(void) { return clock_ns < race_until_ns; }

#include "pf.inc"

static void pf_log(void) {}
static void plat_cond_wait_ms(PlatCond *c, PlatMutex *m, int ms) { (void)c, (void)m, (void)ms; longjmp(idle, 1); }
static void prefetch_one(const tex_t *t) { printf("made %d %llu\n", t->id, (unsigned long long)(clock_ns / 1000000)); }

#include "main.inc"

int main(int argc, char **argv) {
    race_until_ns = (uint64_t)atoll(argv[1]) * 1000000ull;
    static struct { tex_t t; uint64_t at; } q[PF_QUEUE];
    PF.q = (void *)q;
    for (int i = 2; i < argc; i++)   // registration times in ms
        q[PF.n].t.id = i - 1, q[PF.n].at = (uint64_t)atoll(argv[i]) * 1000000ull, PF.n++;
    if (!setjmp(idle)) pf_main(NULL);
    printf("paused %llu\n", (unsigned long long)PF.race_paused_ms);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    state = srccut.between(SOURCE, "static struct {\n    PlatOnce once;", "// A capture replay has no game heap")
    state += "static void pf_log(void);\nstatic void plat_cond_wait_ms(PlatCond *c, PlatMutex *m, int ms);\n"
    state += "static void prefetch_one(const tex_t *t);\n"
    main = srccut.function(SOURCE, "static void pf_main(")
    return srccut.build(tmp_path_factory.mktemp("pf"), HARNESS, {"pf.inc": state, "main.inc": main})


def run(exe: Path, *args: int) -> list[str]:
    r = srccut.run(exe, *map(str, args))
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_nothing_is_made_while_a_race_runs(exe: Path) -> None:
    assert run(exe, 1000, 0, 100) == ["made 1 1000", "made 2 1000", "paused 1000"]  # d8151502, #1023


def test_out_of_a_race_each_waits_its_delay(exe: Path) -> None:
    assert run(exe, 0, 0, 100, 1000) == ["made 1 300", "made 2 400", "made 3 1300", "paused 0"]
