"""The command-buffer recording of runtime/gfx/nvn/api/nvn_api_cmd.c, cut from the real source with the guest CPU's
arguments, the recording copies' index and the recording buffer's allocator scripted:

- #961: a recording made without control memory keys its copy where it began in the command memory, and adding that
  command memory again releases it; before, its copy had no key and stayed live (1-2 MiB a frame on 1.8.0). With
  control memory the key is the control memory, and a pool without storage keys nothing.
- the game's memory callback is asked for only where the hardware would: a recording that starts without command
  memory, or ends without control memory.
- the command memory the game sees used is what the hardware would take (BEGIN and END count nothing), bounded by
  what it gave.
- push constants: compute ones go to stage 5 whatever stage the game passes (photo mode pushes them with stage 0),
  graphics ones keep the stage's low 3 bits, and offset and size are clamped to the 256 bytes of bank c24.
- #749: a recording buffer the system cannot give ends with a message that says the system is out of memory.

Usage: uv run pytest tests/runtime/gfx/nvn/api/test_nvn_api_cmd.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/api/nvn_api_cmd.c"
OBJ_H = ROOT / "runtime/gfx/nvn/api/nvn_obj.h"

HARNESS = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint64_t x[8]; } Cpu;
static uint64_t arg_x(const Cpu *c, int i) { return c->x[i]; }
static void *arg_p(const Cpu *c, int i) { return (void *)(uintptr_t)c->x[i]; }
static void ret_x(Cpu *c, uint64_t v) { c->x[0] = v; }
typedef void *PFNNVNCOMMANDBUFFERMEMORYCALLBACKPROC;
typedef struct NVNdevice NVNdevice;
typedef struct { void *mem; } pool_t;
enum { NVN_COMMAND_BUFFER_MEMORY_EVENT_OUT_OF_COMMAND_MEMORY, NVN_COMMAND_BUFFER_MEMORY_EVENT_OUT_OF_CONTROL_MEMORY };
#define FITS(T, H)
#define NVN_API(n) __attribute__((unused)) static void n(Cpu *c)

#include "obj_ops.inc"
#include "obj_push.inc"
#include "obj_cmd.inc"
static cmd_t *cmd_of(const Cpu *c) { return arg_p(c, 0); }
static const op_hdr *nvn_op_next(const op_hdr *h) { return (const op_hdr *)(const void *)((const uint8_t *)h + h->size); }

// the runtime around it: a log, the fatal error, the census hooks
static void rt_log(const char *f, ...) { (void)f; }
static void rt_fatal(const char *f, ...) {
    __builtin_va_list ap;
    __builtin_va_start(ap, f);
    printf("fatal: ");
    vprintf(f, ap);
    printf("\n");
    __builtin_va_end(ap);
    exit(3);
}
static int seqwatch_probe(void) { return 0; }
static uint64_t plat_now_ns(void) { return 0; }
static void nvn_rc_begin(const void *cmd) { (void)cmd; }
static void nvn_rc_end(const void *cmd, const uint8_t *copy) { (void)cmd, (void)copy; }

// the recording buffer (refused when no_memory is set) and the copies' index, each call printed
static int no_memory;
static uint8_t *cmd_seg_resize(uint8_t *seg, size_t used, size_t cap, size_t *got) {
    (void)used;
    if (no_memory) return NULL;
    *got = cap;
    return realloc(seg, cap);
}
static int cmd_copy_takes(size_t n) { (void)n; return 0; }
static uint8_t *cmd_copy_take(uint8_t *seg, size_t n) { (void)seg, (void)n; return NULL; }
static uint8_t *cmd_copy_flatten(const uint8_t *p, size_t n) {
    uint8_t *b = malloc(n);
    memcpy(b, p, n);
    return b;
}
static uintptr_t base;   // addresses printed relative to it
static void cmd_copy_add(int by_command, uintptr_t lo, uintptr_t hi, uint8_t *copy) {
    (void)copy;
    if (hi <= lo) printf("add none\n");
    else printf("add %s %#lx %#lx\n", by_command ? "cmd" : "ctl", (unsigned long)(lo - base), (unsigned long)(hi - base));
}
static void cmd_copies_release(int by_command, uintptr_t lo, uintptr_t hi) {
    printf("release %s %#lx %#lx\n", by_command ? "cmd" : "ctl", (unsigned long)(lo - base), (unsigned long)(hi - base));
}
static void memory_event(Cpu *c, cmd_t *o, int event, uint64_t min) {
    (void)c, (void)o;
    printf("callback %s %llu\n", event == NVN_COMMAND_BUFFER_MEMORY_EVENT_OUT_OF_COMMAND_MEMORY ? "command" : "control",
           (unsigned long long)min);
}

#include "reserve.inc"
#include "rec.inc"
#include "memory.inc"
#include "push.inc"

static cmd_t cmd;
static Cpu cpu(uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4) {
    Cpu c = {{(uintptr_t)&cmd, a1, a2, a3, a4}};
    return c;
}
static uint8_t storage[0x10000];
static pool_t pool = {storage}, bare = {NULL};

static void add_command(const pool_t *p, uint64_t off, uint64_t size) {
    Cpu c = cpu((uintptr_t)p, off, size, 0);
    nvnCommandBufferAddCommandMemory(&c);
}
static void add_control(uint64_t off, uint64_t size) {
    Cpu c = cpu((uintptr_t)storage + off, size, 0, 0);
    nvnCommandBufferAddControlMemory(&c);
}
static void record(int pushes) {   // one recording of n 16-byte graphics pushes
    Cpu c = cpu(0, 0, 0, 0);
    nvnCommandBufferBeginRecording(&c);
    uint8_t data[16] = {0};
    for (int i = 0; i < pushes; i++) {
        Cpu p = cpu(0, 0, 16, (uintptr_t)data);
        nvnCommandBufferPushGraphicsConstants(&p);
    }
    c = cpu(0, 0, 0, 0);
    nvnCommandBufferEndRecording(&c);
}
static uint64_t used(void) {
    Cpu c = cpu(0, 0, 0, 0);
    nvnCommandBufferGetCommandMemoryUsed(&c);
    return c.x[0];
}
static void push(int compute, uint64_t stage, uint64_t off, uint64_t size) {
    static uint8_t data[512];
    for (int i = 0; i < 512; i++) data[i] = (uint8_t)i;
    uint8_t *at = cmd.cur;
    Cpu c = cpu(stage, off, size, (uintptr_t)data);
    if (compute) nvnCommandBufferPushComputeConstants(&c);
    else nvnCommandBufferPushGraphicsConstants(&c);
    if (cmd.cur == at) { printf("none\n"); return; }
    const op_hdr *h = (const op_hdr *)(const void *)at;
    const p_push_const *r = (const p_push_const *)(const void *)(h + 1);
    printf("op %d stage %d offset %d size %d first %d\n", h->op == OP_PUSH_CONST, r->stage, r->offset, r->size,
           r->size ? r->data[0] : -1);
}

int main(int argc, char **argv) {
    (void)argc;
    base = (uintptr_t)storage;
    const char *s = argv[1];
    if (!strcmp(s, "no-control")) {   // the 1.8.0 buffer: command memory only, recorded every frame
        add_command(&pool, 0x200, 0x1000);
        record(1);
        record(2);
        add_command(&pool, 0x200, 0x1000);
    }
    if (!strcmp(s, "control")) {
        add_command(&pool, 0x200, 0x1000);
        add_control(0x4000, 0x400);
        record(1);
        record(1);
        add_control(0x4000, 0x400);
    }
    if (!strcmp(s, "bare-pool")) {
        add_command(&bare, 0x200, 0x1000);
        record(1);
    }
    if (!strcmp(s, "callbacks")) {    // no memory at all: both callbacks with the minimum sizes
        record(0);
        add_command(&pool, 0, 0x1000);
        add_control(0x4000, 0x400);
        record(0);
    }
    if (!strcmp(s, "used")) {
        add_command(&pool, 0, 0x30);
        add_control(0x4000, 0x400);
        printf("used %llu\n", (unsigned long long)used());
        record(0);
        printf("used %llu\n", (unsigned long long)used());
        record(1);
        printf("used %llu\n", (unsigned long long)used());
        record(1);
        printf("used %llu\n", (unsigned long long)used());
    }
    if (!strcmp(s, "push")) {
        add_command(&pool, 0, 0x1000);
        Cpu c = cpu(0, 0, 0, 0);
        nvnCommandBufferBeginRecording(&c);
        push(1, 0, 0, 32);     // photo mode: compute with stage 0
        push(0, 9, 16, 16);    // a graphics stage past 7: its low bits
        push(0, 0, 240, 64);   // past the bank's end: clamped to 16
        push(0, 0, 256, 16);   // at its end: nothing
    }
    if (!strcmp(s, "oom")) {
        add_command(&pool, 0, 0x1000);
        no_memory = 1;
        record(0);
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {
        "obj_ops.inc": srccut.between(OBJ_H, "typedef struct { uint32_t op, size; } op_hdr;", "// Payload"),
        "obj_push.inc": srccut.between(OBJ_H, "enum { NVN_C24_BYTES", "// src: NVN 55 *Deferred binds"),
        "obj_cmd.inc": srccut.between(OBJ_H, "// Command records live in host memory", "FITS(cmd_t"),
        "reserve.inc": srccut.between(SOURCE, "#define OP_RESERVE", "// ---------- memory callbacks")
        + srccut.between(SOURCE, "static void put_hdr(", "// The game sums nvnCommandBufferGetCommandMemoryUsed"),
        "rec.inc": srccut.function(SOURCE, "void *cmd_rec("),
        "memory.inc": srccut.between(
            SOURCE, "NVN_API(nvnCommandBufferAddCommandMemory)", "// NVNboolean nvnCommandBufferIsRecording"
        ),
        "push.inc": srccut.between(SOURCE, "#define PUSH_STAGE_CS", "// ---------- submit"),
    }
    return srccut.build(tmp_path_factory.mktemp("nvn_api_cmd"), HARNESS, cuts, flags=("-std=gnu11", "-Wall", "-Werror"))


def out(exe: Path, case: str) -> list[str]:
    r = srccut.run(exe, case)
    return r.stdout.splitlines() + ([f"exit {r.returncode}"] if r.returncode else [])


def test_without_control_memory_the_copy_is_keyed_by_its_command_memory(exe: Path) -> None:
    # #961: each copy keyed where its recording began (the second after the first's 40-byte push record), both
    # released when the game adds that command memory again
    assert out(exe, "no-control") == [
        "release cmd 0x200 0x1200",
        "callback control 256",
        "add cmd 0x200 0x201",
        "callback control 256",
        "add cmd 0x228 0x229",
        "release cmd 0x200 0x1200",
    ]


def test_with_control_memory_the_copy_is_keyed_by_it(exe: Path) -> None:
    # each recording reported as 64 bytes of control memory; adding it again releases them
    assert out(exe, "control") == [
        "release cmd 0x200 0x1200",
        "release ctl 0x4000 0x4400",
        "add ctl 0x4000 0x4001",
        "add ctl 0x4040 0x4041",
        "release ctl 0x4000 0x4400",
    ]


def test_a_pool_without_storage_keys_nothing(exe: Path) -> None:
    assert out(exe, "bare-pool") == ["callback control 256", "add none"]


def test_the_memory_callbacks_where_the_hardware_asks(exe: Path) -> None:
    assert out(exe, "callbacks") == [
        "callback command 512",
        "callback control 256",
        "add none",
        "release cmd 0 0x1000",
        "release ctl 0x4000 0x4400",
        "add ctl 0x4000 0x4001",
    ]


def test_command_memory_used_counts_no_begin_or_end_and_stays_in_what_was_given(exe: Path) -> None:
    # a 16-byte push is a 40-byte record (header, its four fields, the data); the game gave 0x30
    used = [line for line in out(exe, "used") if line.startswith("used")]
    assert used == ["used 0", "used 0", "used 40", "used 48"]


def test_push_constants_stage_and_clamp(exe: Path) -> None:
    assert out(exe, "push")[1:] == [
        "op 1 stage 5 offset 0 size 32 first 0",
        "op 1 stage 1 offset 16 size 16 first 0",
        "op 1 stage 0 offset 240 size 16 first 0",
        "none",
    ]


def test_a_buffer_the_system_cannot_give_says_out_of_memory(exe: Path) -> None:
    lines = out(exe, "oom")
    assert lines[-1] == "exit 3"
    assert "the system is out of memory" in lines[-2]  # #749, #773
