"""The target history of runtime/gfx/vk/exec/vk_exec_rt.c (tfr_note, tfr_recent), cut from the source: whether a
draw's target was rendered recently enough that skipping the draw while its pipeline builds costs nothing.

- a pass that renders one layer per frame in turn (12 layers: each once in 12 frames) is recent, not a one-shot draw
  whose frame waits for its pipeline (c18ae203: 35-97 ms waits in free roam on an RTX 5070 Ti).
- a target last rendered more than 16 frames ago, or never, is not; nor is one rendered only in this frame.
- per subresource: another layer of the same image does not count.

Usage: uv run pytest tests/runtime/gfx/vk/exec/test_vk_exec_rt.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/exec/vk_exec_rt.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef void *VkImage;
typedef struct { VkImage image; uint32_t level, base_layer; } VkExecTarget;
typedef int PlatMutex;
#define PLAT_MUTEX_INIT 0
static void plat_mutex_lock(PlatMutex *m) { (void)m; }
static void plat_mutex_unlock(PlatMutex *m) { (void)m; }
static void plat_mutex_lock_shared(PlatMutex *m) { (void)m; }
static void plat_mutex_unlock_shared(PlatMutex *m) { (void)m; }

#include "tfr.inc"

// a fixed handle: the slots the 12 layers hash to do not depend on where the program loads (none collide)
#define IMG ((VkImage)(uintptr_t)0x7f3a12345000ull)

int main(int argc, char **argv) {
    const char *s = argv[1];
    VkExecTarget layer[12];
    for (int i = 0; i < 12; i++) layer[i] = (VkExecTarget){IMG, 0, (uint32_t)i};
    if (!strcmp(s, "rotate")) {   // 12 layers, one a frame, for 60 frames; then is layer 0 recent at frame 61?
        for (uint64_t f = 1; f <= 60; f++) tfr_note(&layer[(f - 1) % 12], f);
        printf("%d %d\n", tfr_recent(&layer[0], 61), tfr_recent(&layer[0], 49 + 1));
    }
    if (!strcmp(s, "gap")) {      // rendered at frame 10; asked at 11, 26, 27 and 200
        tfr_note(&layer[0], 10);
        printf("%d %d %d %d\n", tfr_recent(&layer[0], 11), tfr_recent(&layer[0], 26), tfr_recent(&layer[0], 27),
               tfr_recent(&layer[0], 200));
    }
    if (!strcmp(s, "same")) {     // never before, noted in this frame: not recent; rendered at 5 and now at 8: recent
        tfr_note(&layer[3], 8);
        int first = tfr_recent(&layer[3], 8);
        tfr_note(&layer[4], 5), tfr_note(&layer[4], 8);
        printf("%d %d %d\n", first, tfr_recent(&layer[4], 8), tfr_recent(&layer[5], 9));
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {"tfr.inc": srccut.between(SOURCE, "#define RECENT_FRAMES", "int vk_exec_targets_recent(")}
    return srccut.build(tmp_path_factory.mktemp("rt"), HARNESS, cuts, flags=("-std=gnu11", "-Wall", "-Werror"))


def out(exe: Path, case: str) -> list[int]:
    r = srccut.run(exe, case)
    assert r.returncode == 0, r.stderr
    return [int(x) for x in r.stdout.split()]


def test_a_layer_rendered_in_turn_is_recent(exe: Path) -> None:
    assert out(exe, "rotate") == [1, 1]  # last rendered 12 frames before (c18ae203)


def test_older_than_16_frames_is_a_one_shot(exe: Path) -> None:
    assert out(exe, "gap") == [1, 1, 0, 0]


def test_this_frame_alone_or_another_layer_is_not_recent(exe: Path) -> None:
    assert out(exe, "same") == [0, 1, 0]
