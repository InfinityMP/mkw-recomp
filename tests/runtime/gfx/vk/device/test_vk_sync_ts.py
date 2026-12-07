"""The GPU timing of the part being recorded (runtime/gfx/vk/device/vk_sync_ts.c), cut from the source:

- vk_ts_pending says whether the part being recorded has an open timestamp pair, so a chunk of MKW_REPLAY_PAR is
  ended (and its pair closed) on the thread that recorded it (13c1382f); none before vk_ts_begin, none after
  vk_ts_end, and none when timing is off (vk_ts_open gives -1).

Usage: uv run pytest tests/runtime/gfx/vk/device/test_vk_sync_ts.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/device/vk_sync_ts.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef void *VkCommandBuffer;
static int open_gives = 3, closed = -9;
static int ts_cur = -1;
static int vk_ts_open(VkCommandBuffer cb) { (void)cb; return open_gives; }
static void vk_ts_close(VkCommandBuffer cb, int pair, uint64_t fence) { (void)cb, (void)fence; closed = pair; }

#include "ts.inc"

int main(int argc, char **argv) {   // the pair vk_ts_open gives (-1: timing off)
    open_gives = atoi(argv[1]);
    int a = vk_ts_pending();
    vk_ts_begin(NULL);
    int b = vk_ts_pending();
    vk_ts_end(NULL, 7);
    int d = vk_ts_pending();
    printf("%d %d %d %d\n", a, b, d, closed);
    (void)argc;
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.between(SOURCE, "void vk_ts_begin(", "// An empty submission")
    return srccut.build(tmp_path_factory.mktemp("ts"), HARNESS, {"ts.inc": cut})


@pytest.mark.parametrize(("pair", "says"), [("3", "0 1 0 3"), ("0", "0 1 0 0"), ("-1", "0 0 0 -1")])
def test_a_part_with_an_open_pair(exe: Path, pair: str, says: str) -> None:
    r = srccut.run(exe, pair)
    assert r.returncode == 0 and r.stdout.strip() == says, r.stderr  # 13c1382f
