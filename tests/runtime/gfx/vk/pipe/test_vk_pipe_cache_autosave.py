"""The pipeline cache autosave (runtime/gfx/vk/pipe/vk_pipe_cache.c) waits longer between saves for a large cache.
Why: each save rewrites the whole driver cache; NVIDIA's 140-162 MB one was rewritten every 20 s, 8 MB/s on the disk
for as long as the game built pipelines (#1140). autosave_wait_ms is cut out of the source and built alone.
Usage: uv run pytest tests/runtime/gfx/vk/pipe/test_vk_pipe_cache_autosave.py
"""

import subprocess

import pytest
import srccut

SOURCE = srccut.ROOT / "runtime/gfx/vk/pipe/vk_pipe_cache.c"
HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "wait.inc"
int main(int argc, char **argv) {
    (void)argc;
    printf("%llu\n", (unsigned long long)autosave_wait_ms((size_t)strtoull(argv[1], NULL, 10), strtoull(argv[2], NULL, 10)));
    return 0;
}
"""
MB = 1 << 20


@pytest.fixture(scope="module")
def wait_ms(tmp_path_factory: pytest.TempPathFactory):
    tmp = tmp_path_factory.mktemp("pipe_autosave")
    define = srccut.between(SOURCE, "#define AUTOSAVE_BYTES_PER_S", "\n")
    cut = srccut.function(SOURCE, "static uint64_t autosave_wait_ms(size_t written, uint64_t ivl_ms) {")
    exe = srccut.build(tmp, HARNESS, {"wait.inc": define + "\n" + cut}, "pipe_autosave")

    def run(written: int, ivl_ms: int = 20000) -> int:
        out = subprocess.run(
            [str(exe), str(written), str(ivl_ms)], capture_output=True, text=True, check=True, timeout=10
        )
        return int(out.stdout)

    return run


def test_a_small_cache_keeps_the_interval(wait_ms) -> None:
    assert wait_ms(0) == 20000
    assert wait_ms(5 * MB) == 20000


def test_the_issue_cache_writes_at_most_512_kib_per_second(wait_ms) -> None:
    # #1140: 158,301 KB saved every 20 s on a GTX 1660 SUPER
    size = 158301 << 10
    assert wait_ms(size) >= 300000
    assert size * 1000 / wait_ms(size) <= (512 << 10) * 1.001  # the wait is rounded down to the ms


def test_a_longer_interval_asked_is_kept(wait_ms) -> None:
    assert wait_ms(158 * MB, 600000) == 600000
