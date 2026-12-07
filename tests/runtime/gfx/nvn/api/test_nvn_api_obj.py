"""The window's present interval of runtime/gfx/nvn/api/nvn_api_obj.c, cut from the source with the log counted:

- nvnWindowSetPresentInterval logs the first 16 changes only, the 16th saying where the rest are counted, and keeps
  every value (abb6f092: the game's own choice alternates 1 and 2 at 30-60 fps, 1269 lines in one run); a call with
  the same value logs nothing.

Not here: the shadow map trace of nvnTextureInitialize reads its setting after the cheap test (38afeac3), a call
order inside the whole texture initialization.

Usage: uv run pytest tests/runtime/gfx/nvn/api/test_nvn_api_obj.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/api/nvn_api_obj.c"

HARNESS = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint64_t x[31]; } Cpu;
static uint64_t arg_x(const Cpu *c, int i) { return c->x[i]; }
static void *arg_p(const Cpu *c, int i) { return (void *)(uintptr_t)c->x[i]; }
#define NVN_API(n) static void n(Cpu *c)
#define WN(c) ((win_t *)arg_p(c, 0))
typedef struct { int32_t interval; } win_t;

static int logs;
static char last[256];
__attribute__((format(printf, 1, 2))) static void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(last, sizeof last, fmt, ap);
    va_end(ap);
    logs++;
}
static const char *ldr_describe(uint64_t pc, char *buf, size_t n) { snprintf(buf, n, "%#llx", (unsigned long long)pc); return buf; }

#include "interval.inc"

int main(int argc, char **argv) {   // N: N calls alternating 1 and 2, then one more 2 (no change)
    win_t w = {1};
    Cpu c = {{(uint64_t)(uintptr_t)&w}};
    int n = atoi(argv[1]);
    for (int i = 0; i < n; i++) {
        c.x[1] = i % 2 ? 1 : 2;
        nvnWindowSetPresentInterval(&c);
    }
    int before = logs;
    nvnWindowSetPresentInterval(&c);
    printf("%d %d %d\n", logs, logs - before, w.interval);
    printf("%s\n", last);
    (void)argc;
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = srccut.function(SOURCE, "NVN_API(nvnWindowSetPresentInterval)")
    return srccut.build(tmp_path_factory.mktemp("obj"), HARNESS, {"interval.inc": cut})


@pytest.mark.parametrize(("calls", "logged"), [(1, 1), (15, 15), (16, 16), (1269, 16)])
def test_the_interval_logs_its_first_16_changes(exe: Path, calls: int, logged: int) -> None:
    r = srccut.run(exe, str(calls))
    head, last = r.stdout.splitlines()
    assert r.returncode == 0 and head == f"{logged} 0 {1 if calls % 2 == 0 else 2}"  # abb6f092
    assert last.endswith("speed lines") == (logged == 16)
