"""The dispatch's slow path and its fatal error (runtime/cpu/dispatch.c), cut out of the source with model host
functions and setjmp owners:

- an address with no lifted function and no host function goes to rt_sj_resume before failing, so a guest longjmp
  back into a live setjmp owner continues there (5dbc49d7, discussion 193: 1.8.0 in Thai died at "no function at
  guest pc main+0x1bb0b34"); one outside every owner, or before init, still fails; a host function is called.
- rt_fatal logs its message and then the memory in use, process and system, and exits with 70 (a256676d: a fatal
  after a failed allocation read the same as any other).

Usage: uv run pytest tests/runtime/cpu/test_dispatch.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "runtime/cpu/dispatch.c"

HARNESS = r"""
#include <setjmp.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint64_t pc; } Cpu;
typedef void (*GuestFn)(Cpu *);
#define HOST_CAP 8192
static struct { uint64_t addr; GuestFn fn; } g_host[HOST_CAP];
static bool g_ready = true;

// the fatal's log and the platform's memory figures
static void rt_log_raw(const char *s, size_t n) { fwrite(s, 1, n, stdout); }
static void rt_vlogf(const char *fmt, va_list ap) { vprintf(fmt, ap); }
static void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    putchar('\n');
}
static void plat_process_memory(uint64_t *res, uint64_t *prv) { *res = 300ull << 20, *prv = 200ull << 20; }
static void plat_mem_info(float *used, float *total, float *proc) { *used = 7000, *total = 16000, *proc = 500; }
static void plat_commit_info(uint64_t *com, uint64_t *lim) { *com = 9000, *lim = 20000; }

// a live setjmp owner over [0x1000, 0x1100): rt_sj_resume jumps back to it and does not return
static jmp_buf owner;
static void rt_sj_resume(Cpu *c) {
    if (c->pc >= 0x1000 && c->pc < 0x1100) longjmp(owner, 1);
}
__attribute__((noreturn)) static void dispatch_fail(Cpu *c) {
    printf("fail %#llx\n", (unsigned long long)c->pc);
    exit(0);
}
static void host_fn(Cpu *c) { printf("host %#llx\n", (unsigned long long)c->pc); }

#include "dispatch.inc"

int main(int argc, char **argv) {
    Cpu c = {strtoull(argv[2], NULL, 0)};
    if (argv[1][0] == 'f') rt_fatal("dispatch: %s %d", "bad", 5);
    if (argv[1][0] == 'n') g_ready = false;
    uint64_t at = 0x7000;
    g_host[host_hash(at)].addr = at, g_host[host_hash(at)].fn = host_fn;
    if (setjmp(owner)) {
        printf("resumed %#llx\n", (unsigned long long)c.pc);
        return 0;
    }
    dispatch_slow(&c);
    (void)argc;
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cut = "".join(
        srccut.function(SOURCE, head)
        for head in ("void rt_fatal(", "static uint64_t host_hash(", "static GuestFn host_lookup(")
    )
    slow = srccut.function(SOURCE, "__attribute__((noinline)) static void dispatch_slow(")
    return srccut.build(tmp_path_factory.mktemp("dispatch"), HARNESS, {"dispatch.inc": cut + slow})


@pytest.mark.parametrize(
    ("mode", "pc", "says"),
    [
        ("d", "0x1050", "resumed 0x1050"),  # mid-owner: the longjmp's return address (5dbc49d7)
        ("d", "0x10fc", "resumed 0x10fc"),
        ("d", "0x1100", "fail 0x1100"),  # past the owner
        ("d", "0x7000", "host 0x7000"),
        ("n", "0x7000", "fail 0x7000"),  # before init no host lookup
    ],
)
def test_the_slow_path(exe: Path, mode: str, pc: str, says: str) -> None:
    r = srccut.run(exe, mode, pc)
    assert r.returncode == 0 and r.stdout.strip() == says, r.stdout + r.stderr


def test_a_fatal_logs_the_memory_in_use_and_exits_70(exe: Path) -> None:
    r = srccut.run(exe, "f", "0")
    lines = r.stdout.splitlines()
    assert r.returncode == 70 and lines[0] == "FATAL: dispatch: bad 5"
    assert lines[1].startswith("FATAL: memory: process 300 MiB resident, 200 MiB private; system 7000 of 16000 MiB")
