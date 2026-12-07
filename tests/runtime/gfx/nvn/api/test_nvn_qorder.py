"""Whether the game's two queues are ordered by their event waits (runtime/gfx/nvn/api/nvn_qorder.c mode), cut from
the source with perf.c's rt_knob:

- on by default (7cee2258, #430: in submit order a split-screen race drew every view with the last view's culling);
  MKW_QUEUE_WAITS=0 is a census only, "ab" in the B blocks, "auto" with multiple views; read once.

Usage: uv run pytest tests/runtime/gfx/nvn/api/test_nvn_qorder.py
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/api/nvn_qorder.c"
KNOB = ROOT / "runtime/core/diag/perf.c"

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *cfg_get(const char *k) { return getenv(k); }
static void rt_log(const char *f, ...) { (void)f; }

#include "mode.inc"

int main(void) {
    int a = mode();
    setenv("MKW_QUEUE_WAITS", "0", 1);   // read once: a later change does not count
    int b = mode();
    printf("%d %d\n", a, b);
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.function(KNOB, "int rt_knob(") + srccut.function(SOURCE, "static int mode(void)")
    harness = (
        HARNESS.replace('setenv("MKW_QUEUE_WAITS", "0", 1)', '_putenv("MKW_QUEUE_WAITS=0")')
        if os.name == "nt"
        else HARNESS
    )
    return srccut.build(tmp_path_factory.mktemp("qorder"), harness, {"mode.inc": cut})


@pytest.mark.parametrize(("value", "mode"), [(None, 1), ("0", 0), ("1", 1), ("ab", 2), ("auto", 3)])
def test_the_queue_order_mode(exe: Path, monkeypatch: pytest.MonkeyPatch, value: str | None, mode: int) -> None:
    monkeypatch.delenv("MKW_QUEUE_WAITS", raising=False)
    if value is not None:
        monkeypatch.setenv("MKW_QUEUE_WAITS", value)
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout.split() == [str(mode), str(mode)], r.stderr  # 7cee2258, #430
