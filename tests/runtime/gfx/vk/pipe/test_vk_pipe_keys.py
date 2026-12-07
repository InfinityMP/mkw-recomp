"""The boot prewarm's crash mark (prewarm_mark in runtime/gfx/vk/pipe/vk_pipe_keys.c), cut from the real source and
run on real files: a start that dies while the prewarm builds pipelines leaves `<keys>.prewarm` naming the GPU and
driver and counting the deaths in a row; the prewarm is skipped from the second (#983: with one, a Steam Deck closed
from outside during its first prewarm skipped it in 25 of the next 36 starts). A mark from before the count is one
death, and another GPU or driver starts over.

Usage: uv run pytest tests/runtime/gfx/vk/pipe/test_vk_pipe_keys.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/vk/pipe/vk_pipe_keys.c"

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint32_t vendorID, deviceID, driverVersion; char deviceName[256]; } VkPhysicalDeviceProperties;
typedef struct { VkPhysicalDeviceProperties props; } VkCtx;
static VkCtx ctx = {{0x1002, 0x163f, 5, "AMD Custom GPU 0405 (RADV VANGOGH)"}};
static VkCtx *vk_ctx(void) { return &ctx; }
static struct { char path[512]; } K;
static void rt_log(const char *fmt, ...) { (void)fmt; }
static void *plat_file_read(const char *path, uint64_t *n) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    char *b = malloc(4096);
    *n = fread(b, 1, 4096, f);
    fclose(f);
    return b;
}
static int plat_file_write_atomic(const char *path, const void *buf, size_t n) {
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    fwrite(buf, 1, n, f);
    return fclose(f) == 0;
}

#include "mark.inc"

int main(int argc, char **argv) {   // KEYS_PATH [DRIVER]: one start, prints whether the prewarm runs
    snprintf(K.path, sizeof K.path, "%s", argv[1]);
    if (argc > 2) ctx.props.driverVersion = (uint32_t)atoi(argv[2]);
    char mark[600];
    printf("%d\n", prewarm_mark(mark, sizeof mark));
    return 0;
}
"""

WHO = "1002:163f AMD Custom GPU 0405 (RADV VANGOGH) driver 5\n"


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    mark = srccut.between(SOURCE, "#define PREWARM_DEATHS", "static void prewarm_unmark(")
    return srccut.build(tmp_path_factory.mktemp("pipe_keys"), HARNESS, {"mark.inc": mark},
                        flags=("-std=gnu11", "-Wall", "-Werror"))  # fmt: skip


def start(exe: Path, keys: Path, *driver: str) -> str:
    r = srccut.run(exe, str(keys), *driver)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_skipped_from_the_second_death(exe: Path, tmp_path: Path) -> None:
    keys, mark = tmp_path / "pipes.keys", tmp_path / "pipes.prewarm"
    assert start(exe, keys) == "1" and mark.read_text() == WHO + "died 1\n"
    assert start(exe, keys) == "1" and mark.read_text() == WHO + "died 2\n"  # one death: tried again (#983)
    assert start(exe, keys) == "0" and mark.read_text() == WHO + "died 2\n"  # two in a row: skipped


def test_mark_from_before_the_count_is_one_death(exe: Path, tmp_path: Path) -> None:
    keys, mark = tmp_path / "pipes.keys", tmp_path / "pipes.prewarm"
    mark.write_bytes(WHO.encode())
    assert start(exe, keys) == "1" and mark.read_text() == WHO + "died 2\n"


def test_another_driver_starts_over(exe: Path, tmp_path: Path) -> None:
    keys, mark = tmp_path / "pipes.keys", tmp_path / "pipes.prewarm"
    mark.write_bytes((WHO + "died 2\n").encode())  # bytes: Windows' text mode would write \r\n
    assert start(exe, keys, "6") == "1" and mark.read_text().endswith("driver 6\ndied 1\n")
