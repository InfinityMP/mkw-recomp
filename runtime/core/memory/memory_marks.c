// Page marks: the write tracking of the guest's memory from the marks the lifted code sets (RT_MARK, cpu/cpu.h)
// instead of the OS's write watch (GetWriteWatch, PAGEMAP_SCAN). On Windows the OS query took the replay thread
// 1.2-2.0 ms a frame (100-130 queries over 300-400 MiB, 44 runs of 06/12/2026) and a reset flushes TLBs; on Linux a
// reset write-protects the pages again and the game's next write to each faults. A mark is one byte store after the
// guest's store; reading them is a scan of one byte per 4 KiB page. The idea is Longshot's (builder/rt/a64.h A64_MARK
// and host/rx_backend.c; GPL-3.0, the idea only: docs/project/research.md).
//
// MKW_PAGE_MARKS: 0 (default) the OS answers, the marks are kept and never read; 1 the marks answer; ab or ba: the
// marks answer in the B or A blocks of MKW_AB (rt_knob; at each switch the new source reports every page written since
// it last answered, a superset: some pages go up twice once); check: the OS answers, the marks are read and cleared
// alongside, and every page the OS reports that no mark covers is counted (the first ones logged with their address):
// a writer that does not mark, host code writing the guest's memory without mem_mark. A page the OS reported with no
// mark that the GPU's write is then stamped on (mem_marks_covered at its fence) is counted apart: the OS saw the GPU
// write into imported memory before its fence, the marks see it at the fence, so nobody is missing. The table is there
// in every mode: the lifted code always marks. (A trap on such pages, read-only until their next write, failed: the
// GPU driver could no longer import them, and NVIDIA's present crashed, marks-trap 06/12/2026.)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cfg.h"
#include "cpu/cpu.h"
#include "host.h"
#include "platform/platform.h"
#include "memory_int.h"

#define PAGE 0x1000ull
#define MARKS_SIZE (RT_ADDRESS_LIMIT / PAGE)

static uint8_t *const marks = (uint8_t *)(uintptr_t)RT_MARKS_BASE;
#define MODE_CHECK 4
static int mode;   // rt_knob's 0 the OS, 1 the marks, 2 ab, 3 ba; MODE_CHECK
static uint8_t *missed_tab;   // check: a byte per page reported with no mark, until a GPU stamp or the next window
static uint64_t chk_queries, chk_os_pages, chk_missed, chk_extra, chk_gpu_late;
static PlatMutex chk_lock = PLAT_MUTEX_INIT;
// check: the query ranges with the most pages missed since the last log, and their lowest missed page (chk_lock)
#define TOP_N 12
static struct { uint64_t addr, size, missed, first; } top[TOP_N];
static int ntop;

int mem_marks_init(void) {
    if (!plat_mem_reserve(RT_MARKS_BASE, MARKS_SIZE, 0) || !plat_mem_commit(RT_MARKS_BASE, MARKS_SIZE)) return 0;
    plat_mem_name(marks, MARKS_SIZE, "mkw page marks");
    return 1;
}

void mem_marks_config(void) {
    const char *e = cfg_get("MKW_PAGE_MARKS");
    mode = e && !strcmp(e, "check") ? MODE_CHECK : rt_knob("PAGE_MARKS", "0");
    if (mode == MODE_CHECK) missed_tab = plat_mem_alloc_lazy(MARKS_SIZE);
    static const char *const what[] = {"", "answer the write tracking", "answer in the B blocks", "answer in the A blocks",
                                       "checked against the OS"};
    if (mode) rt_log("mem: page marks %s (MKW_PAGE_MARKS)", what[mode]);
}

void mem_mark(uint64_t addr, uint64_t n) {
    if (!n || addr >= RT_ADDRESS_LIMIT) return;
    uint64_t last = addr + n - 1 < RT_ADDRESS_LIMIT ? addr + n - 1 : RT_ADDRESS_LIMIT - 1;
    memset(marks + addr / PAGE, 1, last / PAGE - addr / PAGE + 1);
}

// A write the replay's generation table already took (vk_mem_gen.c written_stamp: the GPU's writes at their fence,
// host copies that call vk_guest_written): it needs no mark, since the table is the only reader of the write tracking,
// and a mark would send the mirror's own bytes up again. Check mode marks it, so the check counts only the writers that
// are in neither, and counts the pages the OS reported before this stamp.
void mem_marks_covered(uint64_t addr, uint64_t n) {
    if (mode != MODE_CHECK || !n || addr >= RT_ADDRESS_LIMIT) return;
    mem_mark(addr, n);
    uint64_t late = 0, last = addr + n - 1 < RT_ADDRESS_LIMIT ? addr + n - 1 : RT_ADDRESS_LIMIT - 1;
    for (uint64_t i = addr / PAGE; missed_tab && i <= last / PAGE; i++)
        if (missed_tab[i] && __atomic_exchange_n(missed_tab + i, 0, __ATOMIC_RELAXED)) late++;
    if (late) {
        plat_mutex_lock(&chk_lock);
        chk_gpu_late += late;
        plat_mutex_unlock(&chk_lock);
    }
}

// The marked pages of [addr, addr + size) (page aligned), up to max, in address order; reset clears each one reported
// with an exchange, so a mark set meanwhile by a store is never lost (it is either reported now or stays).
static uint64_t marks_written(uint64_t addr, uint64_t size, uint64_t *pages, uint64_t max, int reset) {
    uint64_t got = 0, i = addr / PAGE, end = (addr + size + PAGE - 1) / PAGE;
    while (i < end && got < max) {
        if (!(i & 7) && i + 8 <= end) {   // eight pages at a time while none is marked
            uint64_t w;
            memcpy(&w, marks + i, 8);
            if (!w) { i += 8; continue; }
        }
        if (marks[i]) {
            if (reset) __atomic_exchange_n(marks + i, 0, __ATOMIC_ACQ_REL);
            pages[got++] = i * PAGE;
        }
        i++;
    }
    return got;
}

static void check(uint64_t addr, uint64_t size, const uint64_t *os, uint64_t n_os, const uint64_t *mk, uint64_t n_mk) {
    uint64_t missed = 0, j = 0;
    for (uint64_t k = 0; k < n_os; k++) {
        while (j < n_mk && mk[j] < os[k]) j++;
        if (j < n_mk && mk[j] == os[k]) continue;
        if (chk_missed + missed < 32)
            rt_log("mem: page marks: %#llx written with no mark (query %#llx+%#llx)", (unsigned long long)os[k],
                   (unsigned long long)addr, (unsigned long long)size);
        if (missed_tab) __atomic_store_n(missed_tab + os[k] / PAGE, 1, __ATOMIC_RELAXED);
        missed++;
    }
    plat_mutex_lock(&chk_lock);
    chk_queries++, chk_os_pages += n_os, chk_missed += missed, chk_extra += n_mk + missed - n_os;
    if (missed) {
        int i = 0, low = 0;
        while (i < ntop && (top[i].addr != addr || top[i].size != size)) i++;
        if (i == ntop && ntop < TOP_N) top[ntop++] = (typeof(top[0])){addr, size, 0, ~0ull};
        else if (i == ntop) {   // full: the range with the fewest gives its place
            for (int k = 1; k < TOP_N; k++) low = top[k].missed < top[low].missed ? k : low;
            i = low, top[i] = (typeof(top[0])){addr, size, 0, ~0ull};
        }
        top[i].missed += missed;
        for (uint64_t k = 0, j2 = 0; k < n_os; k++) {   // the lowest missed page of this query
            while (j2 < n_mk && mk[j2] < os[k]) j2++;
            if (!(j2 < n_mk && mk[j2] == os[k])) {
                if (os[k] < top[i].first) top[i].first = os[k];
                break;
            }
        }
    }
    plat_mutex_unlock(&chk_lock);
}

uint64_t mem_marks_written(uint64_t addr, uint64_t size, uint64_t *pages, uint64_t max, int reset) {
    if (mode != MODE_CHECK && RT_KNOB_ON(mode)) return marks_written(addr, size, pages, max, reset);
    uint64_t n = plat_mem_written(addr, size, pages, max, reset);
    if (mode != MODE_CHECK || n == UINT64_MAX || n == max) return n;   // a full answer has pages left past it
    uint64_t mk_max = size / PAGE + 1, *mk = malloc(mk_max * sizeof *mk);
    if (!mk) return n;
    uint64_t m = marks_written(addr, size, mk, mk_max, reset);
    check(addr, size, pages, n, mk, m);
    free(mk);
    return n;
}

void mem_marks_log(void) {
    if (mode != MODE_CHECK) return;
    plat_mutex_lock(&chk_lock);
    rt_log("mem: page marks check: %llu queries, %llu pages the OS reported, %llu of them with no mark (%llu of those "
           "then stamped as the GPU's writes at their fence), %llu marked the OS did not report",
           (unsigned long long)chk_queries, (unsigned long long)chk_os_pages, (unsigned long long)chk_missed,
           (unsigned long long)chk_gpu_late, (unsigned long long)chk_extra);
    for (int i = 0; i < ntop; i++)
        rt_log("mem: page marks check: query %#llx+%#llx, %llu pages with no mark (lowest %#llx)",
               (unsigned long long)top[i].addr, (unsigned long long)top[i].size, (unsigned long long)top[i].missed,
               (unsigned long long)top[i].first);
    chk_queries = chk_os_pages = chk_missed = chk_extra = chk_gpu_late = 0, ntop = 0;
    plat_mutex_unlock(&chk_lock);
}
