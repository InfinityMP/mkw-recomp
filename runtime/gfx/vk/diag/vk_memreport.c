// MKW_MEM_REPORT=1 (diagnosis, off by default): VK_EXT_device_memory_report where the driver offers it. Every memory
// object the driver makes, its own included (command buffers, descriptor pools, pipelines, swapchain), is counted live
// by object type and heap, and printed next to the "mem: vram os" line (vk_mem_log.c). That line's "not in VMA" is the
// process's dedicated memory past VMA's blocks: on the GTX 1050 Ti it grew from 0.5-1.0 GB to 1.9-2.2 GB with the frame
// wait a frame late (MKW_FENCE_LATE, w60tl 05/12/2026) and the card spilled to system memory; this says what it is.
#include <stdlib.h>
#include <string.h>

#include "cfg.h"
#include "host.h"
#include "vk.h"
#include "platform/platform.h"

#define MR_SLOTS (1u << 18)   // memory objects live at once; a full table drops the new ones (counted)
#define MR_TYPES 64           // VkObjectType values below this are counted by type, the rest as "other"
#define MR_HEAPS 4

typedef struct { uint64_t id, size; uint16_t type; uint8_t heap, used; } MrObj;

static MrObj *objs;
static int64_t live[MR_TYPES + 1][MR_HEAPS], nlive[MR_TYPES + 1][MR_HEAPS];
static uint64_t dropped, failed;
static PlatMutex lock = PLAT_MUTEX_INIT;
static VkDeviceDeviceMemoryReportCreateInfoEXT ci;
static VkPhysicalDeviceDeviceMemoryReportFeaturesEXT feat;

static MrObj *find(uint64_t id, int add) {
    uint32_t h = (uint32_t)((id * 0x9E3779B97F4A7C15ull) >> 46) & (MR_SLOTS - 1);
    for (uint32_t i = 0; i < MR_SLOTS; i++, h = (h + 1) & (MR_SLOTS - 1)) {
        MrObj *o = &objs[h];
        if (o->used == 1 && o->id == id) return o;
        if (o->used != 1) {
            if (!add) { if (!o->used) return NULL; continue; }   // 2 = a freed slot: keep probing for a lookup
            return o;
        }
    }
    return NULL;
}

static void VKAPI_PTR report(const VkDeviceMemoryReportCallbackDataEXT *d, void *user) {
    (void)user;
    uint32_t t = d->objectType < MR_TYPES ? (uint32_t)d->objectType : MR_TYPES;
    uint32_t heap = d->heapIndex < MR_HEAPS ? d->heapIndex : MR_HEAPS - 1;
    plat_mutex_lock(&lock);
    switch (d->type) {
    case VK_DEVICE_MEMORY_REPORT_EVENT_TYPE_ALLOCATE_EXT:
    case VK_DEVICE_MEMORY_REPORT_EVENT_TYPE_IMPORT_EXT: {
        MrObj *o = find(d->memoryObjectId, 1);
        if (!o) { dropped++; break; }
        *o = (MrObj){.id = d->memoryObjectId, .size = d->size, .type = (uint16_t)t, .heap = (uint8_t)heap, .used = 1};
        live[t][heap] += (int64_t)d->size, nlive[t][heap]++;
        break;
    }
    case VK_DEVICE_MEMORY_REPORT_EVENT_TYPE_FREE_EXT:
    case VK_DEVICE_MEMORY_REPORT_EVENT_TYPE_UNIMPORT_EXT: {
        MrObj *o = find(d->memoryObjectId, 0);
        if (!o) break;
        live[o->type][o->heap] -= (int64_t)o->size, nlive[o->type][o->heap]--;
        o->used = 2;
        break;
    }
    default: failed++; break;
    }
    plat_mutex_unlock(&lock);
}

// Called while the device is set up: adds the extension and its feature to the chain, and returns the create info to
// put first in VkDeviceCreateInfo's pNext (NULL when off or not offered).
void *vk_memreport_setup(int offered, const char **ext, uint32_t *n_ext, void ***tail) {
    if (rt_knob("MEM_REPORT", "0") != 1) return NULL;
    if (!offered) {   // the GTX 1050 Ti's Windows driver (05/12/2026) does not offer it
        rt_log("vk: MKW_MEM_REPORT: the driver does not offer VK_EXT_device_memory_report");
        return NULL;
    }
    objs = calloc(MR_SLOTS, sizeof *objs);
    if (!objs) return NULL;
    ext[(*n_ext)++] = VK_EXT_DEVICE_MEMORY_REPORT_EXTENSION_NAME;
    feat = (VkPhysicalDeviceDeviceMemoryReportFeaturesEXT){
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DEVICE_MEMORY_REPORT_FEATURES_EXT, .deviceMemoryReport = VK_TRUE};
    **tail = &feat, *tail = &feat.pNext;
    ci = (VkDeviceDeviceMemoryReportCreateInfoEXT){.sType = VK_STRUCTURE_TYPE_DEVICE_DEVICE_MEMORY_REPORT_CREATE_INFO_EXT,
                                                   .pfnUserCallback = report};
    rt_log("vk: driver memory report on (MKW_MEM_REPORT)");
    return &ci;
}

static const char *type_name(uint32_t t) {
    switch (t) {
    case VK_OBJECT_TYPE_UNKNOWN: return "driver";
    case VK_OBJECT_TYPE_DEVICE: return "device";
    case VK_OBJECT_TYPE_QUEUE: return "queue";
    case VK_OBJECT_TYPE_COMMAND_BUFFER: return "cmdbuf";
    case VK_OBJECT_TYPE_DEVICE_MEMORY: return "memory";
    case VK_OBJECT_TYPE_BUFFER: return "buffer";
    case VK_OBJECT_TYPE_IMAGE: return "image";
    case VK_OBJECT_TYPE_QUERY_POOL: return "querypool";
    case VK_OBJECT_TYPE_SHADER_MODULE: return "shader";
    case VK_OBJECT_TYPE_PIPELINE_CACHE: return "pipecache";
    case VK_OBJECT_TYPE_PIPELINE: return "pipeline";
    case VK_OBJECT_TYPE_DESCRIPTOR_SET_LAYOUT: return "dslayout";
    case VK_OBJECT_TYPE_DESCRIPTOR_POOL: return "descpool";
    case VK_OBJECT_TYPE_DESCRIPTOR_SET: return "descset";
    case VK_OBJECT_TYPE_COMMAND_POOL: return "cmdpool";
    case VK_OBJECT_TYPE_SEMAPHORE: return "semaphore";
    case VK_OBJECT_TYPE_FENCE: return "fence";
    case VK_OBJECT_TYPE_EVENT: return "event";
    case VK_OBJECT_TYPE_SAMPLER: return "sampler";
    default: return NULL;
    }
}

// One line per heap with memory: MiB live and objects by type, largest first (types under 1 MiB left out).
void vk_memreport_log(void) {
    if (!objs) return;
    int64_t b[MR_TYPES + 1][MR_HEAPS], n[MR_TYPES + 1][MR_HEAPS];
    uint64_t drop, fail;
    plat_mutex_lock(&lock);
    memcpy(b, live, sizeof b), memcpy(n, nlive, sizeof n), drop = dropped, fail = failed;
    plat_mutex_unlock(&lock);
    for (uint32_t h = 0; h < MR_HEAPS; h++) {
        int64_t all = 0;
        for (uint32_t t = 0; t <= MR_TYPES; t++) all += b[t][h];
        if (all < 1048576) continue;
        char s[640];
        int o = snprintf(s, sizeof s, "mem: driver report heap%u: %.0f MiB live;", h, all / 1048576.0);
        uint8_t done[MR_TYPES + 1] = {0};
        for (;;) {
            int best = -1;
            for (uint32_t t = 0; t <= MR_TYPES; t++)
                if (!done[t] && b[t][h] >= 1048576 && (best < 0 || b[t][h] > b[best][h])) best = (int)t;
            if (best < 0 || o >= (int)sizeof s - 48) break;
            done[best] = 1;
            const char *nm = best < MR_TYPES ? type_name((uint32_t)best) : "other";
            o += nm ? snprintf(s + o, sizeof s - o, " %s %.0f (%lld)", nm, b[best][h] / 1048576.0, (long long)n[best][h])
                    : snprintf(s + o, sizeof s - o, " type%d %.0f (%lld)", best, b[best][h] / 1048576.0,
                               (long long)n[best][h]);
        }
        rt_log("%s%s", s, drop || fail ? " (some objects dropped or failed)" : "");
    }
}
