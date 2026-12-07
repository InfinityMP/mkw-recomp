"""The device's timestamps (runtime/gfx/nvn/api/nvn_ext.c), cut from the source:

- nvnDeviceGetTimestampInNanoseconds turns a counter's GetSystemTick ticks into ns and keeps the raw value it read in
  nvn_timestamp_last, which MKW_FRAME_TRACE (game.c) reads as the frame's GPU end time (6343c114: Auto frame rate
  flipped between 30 and 60 and ran slow); the current timestamp is rt_ticks in ns.

Usage: uv run pytest tests/runtime/gfx/nvn/api/test_nvn_ext.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/api/nvn_ext.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>

typedef struct { uint64_t x[8]; } Cpu;
typedef struct { uint64_t counter, timestamp; } NVNcounterData;
#define RT_TICK_NS 52   // 19.2 MHz ticks, rounded
#define NVN_API(n) static void n(Cpu *c)
static void *arg_p(const Cpu *c, int i) { return (void *)(uintptr_t)c->x[i]; }
static void ret_x(Cpu *c, uint64_t v) { c->x[0] = v; }
static uint64_t rt_ticks(void) { return 1000; }

#include "ts.inc"

int main(void) {
    NVNcounterData d = {0, 777};
    Cpu c = {{0, (uint64_t)(uintptr_t)&d}};
    nvnDeviceGetTimestampInNanoseconds(&c);
    uint64_t ns = c.x[0];
    nvnDeviceGetCurrentTimestampInNanoseconds(&c);
    printf("%llu %llu %llu\n", (unsigned long long)ns, (unsigned long long)nvn_timestamp_last, (unsigned long long)c.x[0]);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "static uint64_t ticks_to_ns(", "// ---------- memory pools and buffers")
    return srccut.build(tmp_path_factory.mktemp("ext"), HARNESS, {"ts.inc": cut})


def test_a_counter_timestamp_in_ns_and_kept_raw(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout.split() == [str(777 * 52), "777", str(1000 * 52)], r.stderr  # 6343c114
