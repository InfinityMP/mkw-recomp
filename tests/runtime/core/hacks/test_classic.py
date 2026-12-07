"""Classic Grand Prix's recheck before it writes (runtime/core/hacks/classic.c live_still_matches), cut from the source
over model memory: the scan takes seconds, so a place it found may have been freed or reused by the time it writes
(1d3ed31e).

- a hit whose three words still hold the game's values, or Classic's, is written; one with a word changed is not.
- a word in memory that is no longer readable, or whose readable range ends inside it, stops the hit.

Usage: uv run pytest tests/runtime/core/hacks/test_classic.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "runtime/core/hacks/classic.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { PLAT_PROT_NONE, PLAT_PROT_READ, PLAT_PROT_RW };
typedef struct { uint32_t orig, classic; uint16_t group; uint8_t kind; } ClassicSlot;
typedef struct { uint64_t at; int first, count, stride; } LiveHit;
static uint32_t mem[64];
static int unreadable = -1, short_end = -1;   // the word index that is not readable / whose range ends inside it
static int plat_mem_state(uint64_t at, uint64_t end, uint64_t *range_end) {
    int k = (int)((at - (uint64_t)(uintptr_t)mem) / 4);
    *range_end = k == short_end ? at + 2 : end;
    return k == unreadable ? PLAT_PROT_NONE : k % 2 ? PLAT_PROT_READ : PLAT_PROT_RW;
}

#include "recheck.inc"

int main(int argc, char **argv) {
    static const ClassicSlot sl[] = {{0, 0, 0, 0}, {10, 110, 1, 0}, {11, 111, 1, 0}, {12, 112, 1, 0}};
    LiveHit h = {(uint64_t)(uintptr_t)&mem[4], 1, 3, 12};   // words 4, 7, 10
    const char *s = argv[1];
    uint32_t v[3] = {10, 11, 12};
    if (!strcmp(s, "classic")) v[0] = 110, v[1] = 111, v[2] = 112;
    if (!strcmp(s, "mixed")) v[1] = 111;
    if (!strcmp(s, "reused")) v[2] = 0xdead;
    mem[4] = v[0], mem[7] = v[1], mem[10] = v[2];
    if (!strcmp(s, "unmapped")) unreadable = 7;
    if (!strcmp(s, "short")) short_end = 10;
    printf("%d\n", live_still_matches(&h, sl));
    (void)argc;
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {"recheck.inc": srccut.function(SOURCE, "static int live_still_matches(")}
    return srccut.build(tmp_path_factory.mktemp("classic"), HARNESS, cuts, flags=("-std=gnu11", "-Wall", "-Werror"))


@pytest.mark.parametrize(
    ("case", "written"),
    [("orig", 1), ("classic", 1), ("mixed", 0), ("reused", 0), ("unmapped", 0), ("short", 0)],
)
def test_a_hit_is_written_only_while_it_still_holds(exe: Path, case: str, written: int) -> None:
    r = srccut.run(exe, case)
    assert r.returncode == 0, r.stderr
    assert int(r.stdout) == written
