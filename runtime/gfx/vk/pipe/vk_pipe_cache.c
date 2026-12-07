// The pipeline cache file: load at the first use, saves while the game runs (autosave) and at exit; split from
// vk_pipeline.c (see vk_pipe_internal.h).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cfg.h"
#include "host.h"
#include "platform/platform.h"
#include "vk_pipe_internal.h"


// The cache file lives in the selected game folder, so every installation (the main build and each private fork) has its own:
// forks that shared build\v121's cache broke each other's runs (2026-10-22).
static void cache_path_init(void) {
    const char *cfg_path = cfg_get("MKW_PIPELINE_CACHE");
    if (cfg_path && *cfg_path && strlen(cfg_path) < sizeof P.cache_path) {
        strcpy(P.cache_path, cfg_path);
        return;
    }
    P.cache_path[0] = 0;
    snprintf(P.cache_path, sizeof P.cache_path, "%s/pipeline-cache.bin", cfg_game_dir());
}

// The cache's own leftovers: a run killed while saving it leaves a full-size temporary file (plat_file_write_atomic).
static void cache_tmp_cleanup(void) {
    int n = P.cache_path[0] ? plat_file_atomic_cleanup(P.cache_path) : 0;
    if (n) rt_log("vk_pipeline: deleted %d unfinished cache writes of ended runs", n);
}

// The size of the driver's cache when it was loaded or last written: a save that finds the same size writes nothing.
// The autosave's trigger counts pipelines built, cache hits included, so every boot saved the cache its prewarm had
// only read and every exit saved it again: 14 of 19 saves in six Windows runs wrote the same 415,172 KiB, each one a
// 405 MiB malloc, 71-159 ms of copy under the driver's cache lock and 309-426 ms of write and flush (23/11/2026).
// It takes an unchanged size for an unchanged cache. Vulkan only promises the size query a maximum, but a cache only
// gains entries: Mesa's common cache (RADV, ANV, NVK, the Deck) counts the bytes it would write over objects it never
// drops, and NVIDIA 616.56's grew by 56-349 KiB at every save that followed new builds; AMD's and Intel's Windows
// drivers were not measured. A save skipped wrongly costs those pipelines' compiles at the next boot, whose prewarm
// rebuilds them from the key file.
// Set by cache_load before the autosave thread starts, then under save_lock.
static size_t cache_written;

// Cache data whose header names another device or driver is dropped before Vulkan sees it.
void cache_load(VkCtx *c) {
    cache_path_init();
    cache_tmp_cleanup();
    void *data = NULL;
    size_t size = 0;
    FILE *f = P.cache_path[0] ? fopen(P.cache_path, "rb") : NULL;
    if (f) {
        fseek(f, 0, SEEK_END);
        long len = ftell(f);
        fseek(f, 0, SEEK_SET);
        if (len > (long)sizeof(VkPipelineCacheHeaderVersionOne) && (data = malloc((size_t)len)) &&
            fread(data, 1, (size_t)len, f) == (size_t)len)
            size = (size_t)len;
        fclose(f);
        VkPipelineCacheHeaderVersionOne h;
        if (size) memcpy(&h, data, sizeof h);
        if (size && (h.headerVersion != VK_PIPELINE_CACHE_HEADER_VERSION_ONE || h.vendorID != c->props.vendorID ||
                     h.deviceID != c->props.deviceID || memcmp(h.pipelineCacheUUID, c->props.pipelineCacheUUID, VK_UUID_SIZE))) {
            rt_log("vk_pipeline: %s was written by another device or driver; starting empty", P.cache_path);
            size = 0;
        }
    }
    VkPipelineCacheCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO, .initialDataSize = size,
                                    .pInitialData = size ? data : NULL};
    if (vkCreatePipelineCache(c->device, &ci, NULL, &P.cache) != VK_SUCCESS) {
        ci.initialDataSize = 0, ci.pInitialData = NULL;
        if (vkCreatePipelineCache(c->device, &ci, NULL, &P.cache) != VK_SUCCESS) P.cache = VK_NULL_HANDLE;
    }
    free(data);
    // what the driver would write now, not the file's size: it may keep the same entries in other bytes
    if (P.cache && vkGetPipelineCacheData(c->device, P.cache, &cache_written, NULL) != VK_SUCCESS) cache_written = 0;
}

static PlatMutex save_lock = PLAT_MUTEX_INIT;   // one cache save at a time; shutdown takes it to destroy the cache

// Writes P.cache to its file when its size changed (cache_written). Any thread but the render thread.
void cache_save(void) {
    if (!P.ready || !P.cache || !P.cache_path[0]) return;
    // Not under P.lock: the driver synchronises P.cache, and holding P.lock through the copy and the file write (about
    // 60 ms on the 1.4.3 fight) stopped every pipeline lookup of the replay, a freeze at each 20 s autosave.
    plat_mutex_lock(&save_lock);
    if (!P.cache) {   // vk_pipeline_shutdown destroyed it
        plat_mutex_unlock(&save_lock);
        return;
    }
    size_t size = 0;
    void *data = NULL;
    uint64_t t0 = plat_now_ms();
    if (vkGetPipelineCacheData(P.device, P.cache, &size, NULL) == VK_SUCCESS && size && size == cache_written) {
        rt_log("vk_pipeline: cache unchanged, %zu KB: not written (size asked in %llu ms)", size >> 10,
               (unsigned long long)(plat_now_ms() - t0));
    } else if (size && (data = malloc(size)) && vkGetPipelineCacheData(P.device, P.cache, &size, data) == VK_SUCCESS) {
        uint64_t t1 = plat_now_ms();
        if (plat_file_write_atomic(P.cache_path, data, size)) cache_written = size;
        else rt_log("vk_pipeline: cannot write %s", P.cache_path);
        // one line per save (every 20 s at most): when and how long, against the frame times (#533)
        rt_log("vk_pipeline: cache saved, %zu KB: copy %llu ms, write %llu ms%s", size >> 10,
               (unsigned long long)(t1 - t0), (unsigned long long)(plat_now_ms() - t1), race_scene_on() ? " (in a race)" : "");
    }
    free(data);
    plat_mutex_unlock(&save_lock);
}

// The game never shuts the device down (boot.c and the window end the process), so the cache is saved while it
// runs: at most every 20 s, outside races, and only after the count of pipelines built changed (cache hits included);
// vk_pipeline_save then writes it only when its size changed (cache_written). New pipeline keys are appended every 2 s.
static void autosave_once(void) {
    static uint64_t last_n, last_ms, last_keys;
    if (!P.ready) return;
    uint64_t now = plat_now_ms();
    if (*(volatile uint32_t *)&K.pend_n && now - last_keys >= 2000) last_keys = now, keys_flush();
    // MKW_PIPE_AUTOSAVE_S (perf-deck, default 20; 0 = never while running): each save copies the whole driver cache
    // (92 MB on the Deck after a few races) under the driver's cache lock and writes it out, ~1 s hitches there.
    static int64_t ivl = -1;
    if (ivl < 0) {
        const char *e = cfg_get("MKW_PIPE_AUTOSAVE_S");
        char *end = NULL;
        long s = e && *e ? strtol(e, &end, 10) : 20;
        if (e && *e && (*end || s < 0)) {   // atoi made a typo ("off") mean 0, the save turned off silently
            rt_log("vk_pipeline: MKW_PIPE_AUTOSAVE_S='%s' is not a number of seconds: default 20", e);
            s = 20;
        }
        ivl = (int64_t)s * 1000;
        if (ivl != 20000) rt_log("vk_pipeline: autosave %s (MKW_PIPE_AUTOSAVE_S)", ivl > 0 ? e : "off while running");
    }
    if (ivl <= 0 || now - last_ms < (uint64_t)ivl) return;
    // Not in a race (#533, perf-deck: 0.3-1.1 s hitches mid-race on the Deck): the copy holds the driver's cache lock,
    // which the replay's fast links wait on. The keys above still go every 2 s; the cache follows at the next menu.
    if (race_scene_on()) return;
    VkPipeStats s;
    vk_pipeline_stats(&s);
    if (s.graphics + s.compute == last_n) return;
    last_n = s.graphics + s.compute, last_ms = now;
    vk_pipeline_save();
}

// On its own thread: the save (vkGetPipelineCacheData and the file write, about 60 ms) and the key appends (a flush to
// the disk each) ran on the present thread, and the render thread waited for it to take the next frame.
static void autosave_main(void *arg) {
    plat_thread_background();   // off the frame's fast cores (MKW_FAST_CORES)
    (void)arg;
    plat_thread_priority(PLAT_PRIO_BELOW_NORMAL);
    for (;;) {
        plat_sleep_ms(500);
        autosave_once();
    }
}

void vk_pipeline_autosave(void) {
    static int32_t started;
    if (!P.ready || plat_xchg32(&started, 1)) return;
    if (!plat_thread_spawn(autosave_main, NULL, "pipe autosave", 0))
        rt_log("vk_pipeline: cannot start the autosave thread; the cache is saved at exit only");
}

// vk_pipeline_shutdown, after the pipelines: not while the autosave thread copies the cache.
void cache_destroy(void) {
    plat_mutex_lock(&save_lock);
    if (P.cache) vkDestroyPipelineCache(P.device, P.cache, NULL);
    P.cache = VK_NULL_HANDLE;
    plat_mutex_unlock(&save_lock);
}
