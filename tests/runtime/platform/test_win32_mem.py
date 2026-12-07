"""The lazy tables of runtime/platform/win32_mem.c (plat_mem_alloc_lazy, lazy_table_fault), cut from the real source
and built on any host against a scripted VirtualAlloc: a reservation is committed 64 KiB at a time at its first touch,
the last chunk cut at the reservation's end, a fault outside every table left to the next handler, a failed commit a
fatal error with the address instead of a fault retried forever, and no more than 32 tables. Also the exception
names the crash log gives (crash_reason).

Usage: uv run pytest tests/runtime/platform/test_win32_mem.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "runtime/platform/win32_mem.c"

HARNESS = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef long LONG;
typedef unsigned long DWORD;
enum { MEM_RESERVE = 1, MEM_COMMIT = 2, PAGE_READWRITE = 4 };
enum {
    EXCEPTION_ACCESS_VIOLATION = 1, EXCEPTION_ILLEGAL_INSTRUCTION, EXCEPTION_INT_DIVIDE_BY_ZERO,
    EXCEPTION_PRIV_INSTRUCTION, EXCEPTION_STACK_OVERFLOW, EXCEPTION_IN_PAGE_ERROR, EXCEPTION_BREAKPOINT,
};
static LONG InterlockedIncrement(volatile LONG *p) { return ++*p; }
static void MemoryBarrier(void) {}
static DWORD GetLastError(void) { return 1455; }   // ERROR_COMMITMENT_LIMIT
static uintptr_t next_base = 0x10000000, last_c, last_n;
static int commits, fail;
static void *VirtualAlloc(void *at, size_t n, int type, int prot) {
    (void)prot;
    if (type == MEM_RESERVE) {
        uintptr_t p = next_base;
        next_base += (n + 0xffff) & ~(size_t)0xffff;
        return (void *)p;
    }
    if (fail) return NULL;
    commits++, last_c = (uintptr_t)at, last_n = n;
    return at;
}
static void rt_fatal(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    puts("");
    exit(3);
}

#include "lazy.inc"
#include "reason.inc"

int main(int argc, char **argv) {
    uintptr_t t = (uintptr_t)plat_mem_alloc_lazy(0x31000);   // 3 chunks and a 4 KiB page
    assert(t == 0x10000000);
    assert(lazy_table_fault(t + 0x12345) && last_c == t + 0x10000 && last_n == 0x10000);
    assert(lazy_table_fault(t) && last_c == t && last_n == 0x10000);
    assert(lazy_table_fault(t + 0x30fff) && last_c == t + 0x30000 && last_n == 0x1000);   // cut at the end
    assert(!lazy_table_fault(t + 0x31000) && !lazy_table_fault(t - 1) && commits == 3);
    assert(!strcmp(crash_reason(EXCEPTION_STACK_OVERFLOW), "stack overflow"));
    assert(!strcmp(crash_reason(EXCEPTION_ACCESS_VIOLATION), "access violation"));
    assert(crash_reason(EXCEPTION_BREAKPOINT) == NULL);
    if (argc > 1 && !strcmp(argv[1], "full")) {
        for (int i = 1; i < 32; i++) assert(plat_mem_alloc_lazy(0x1000));
        assert(!plat_mem_alloc_lazy(0x1000));   // 32 tables at most
    }
    if (argc > 1 && !strcmp(argv[1], "fail")) fail = 1, lazy_table_fault(t + 0x20000);
    puts("ok");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {
        "lazy.inc": srccut.between(SOURCE, "#define LZ_MAX", "void rt_fatal(")
        + srccut.function(SOURCE, "static int lazy_table_fault("),
        "reason.inc": srccut.function(SOURCE, "static const char *crash_reason("),
    }
    return srccut.build(tmp_path_factory.mktemp("win32_mem"), HARNESS, cuts, flags=("-std=gnu11", "-Wall", "-Werror"))


def test_lazy_commit_by_chunks(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout == "ok\n", r.stdout + r.stderr


def test_at_most_32_tables(exe: Path) -> None:
    assert srccut.run(exe, "full").stdout == "ok\n"


def test_failed_commit_is_fatal_with_the_address(exe: Path) -> None:
    r = srccut.run(exe, "fail")
    assert r.returncode == 3
    assert "commit of 0x10020000+0x10000 for an access at 0x10020000 failed (error 1455)" in r.stdout
