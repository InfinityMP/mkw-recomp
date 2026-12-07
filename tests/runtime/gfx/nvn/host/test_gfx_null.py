"""The null back end's counter reports (runtime/gfx/nvn/host/gfx_null.c null_report), cut from the source:

- a report writes {0, the current GetSystemTick ticks} (rt_ticks), the clock the game's frame pacing reads, not
  kern_now_ns divided by the tick (6343c114: Auto frame rate flipped between 30 and 60 and ran slow); a GPU-only
  address is left alone, and one in no memory pool is fatal.

Usage: uv run pytest tests/runtime/gfx/nvn/host/test_gfx_null.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/host/gfx_null.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// a fix undone (tools/tests/undo_fix.py) leaves its stub unused
#pragma GCC diagnostic ignored "-Wunused-function"

typedef struct { uint64_t counter, timestamp; } NVNcounterData;
#define RT_TICK_NS 52
static uint64_t rt_ticks(void) { return 1000; }
static uint64_t kern_now_ns(void) { return 99999; }   // another clock: its ticks are not the game's
static uint64_t gpu_only;
static int nvn_gpu_only(uint64_t a) { return a == gpu_only; }
static NVNcounterData pool[2];
static const void *nvn_pool_find(uint64_t a, uint64_t n) { (void)n; return a >= (uint64_t)(uintptr_t)pool && a < (uint64_t)(uintptr_t)(pool + 2) ? pool : NULL; }
static void rt_fatal(const char *m, ...) { printf("fatal %s\n", m); exit(0); }

#include "null.inc"

int main(int argc, char **argv) {
    pool[0].counter = pool[1].counter = 5;
    gpu_only = (uint64_t)(uintptr_t)&pool[1];
    null_report((uint64_t)(uintptr_t)&pool[0]);
    null_report((uint64_t)(uintptr_t)&pool[1]);
    printf("%llu %llu %llu\n", (unsigned long long)pool[0].counter, (unsigned long long)pool[0].timestamp, (unsigned long long)pool[1].counter);
    if (argc > 1) null_report(16);   // in no pool
    (void)argv;
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.function(SOURCE, "static void *null_cpu_addr(") + srccut.function(SOURCE, "static void null_report(")
    return srccut.build(tmp_path_factory.mktemp("null"), HARNESS, {"null.inc": cut})


def test_a_report_is_the_current_tick(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout.split() == ["0", "1000", "5"], r.stderr  # 6343c114


def test_a_report_in_no_pool_is_fatal(exe: Path) -> None:
    r = srccut.run(exe, "x")
    assert r.stdout.splitlines()[-1].startswith("fatal gfx: null back end: %s at")
