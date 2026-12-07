"""The window decisions of runtime/gfx/nvn/host/gfx_window_sdl.c, cut from the real source against a scripted SDL:

- wsys_hdr_of: HDR as SDL reports it for the window; SDR on X11, unknown (the surface decides) inside gamescope
  (bfa056a1) and anywhere with MKW_HDR_FORCE=1 (#788: a Wayland window SDL called SDR on a display in HDR).
- steam_video_driver: started by Steam on a Wayland desktop, SDL's X11 driver (Steam can give it the controller) only
  when the picture is SDR: MKW_HDR off or no display in HDR (ae4170f6); native Wayland keeps HDR otherwise.
- set_pixel_size: the window size setting is in pixels: divided by the window's pixel density, not the display's
  text scale (dcd8cbbe: 2560x1440 at 125 % opened 2048x1152 on Windows).

Usage: uv run pytest tests/runtime/gfx/nvn/host/test_gfx_window_sdl.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "runtime/gfx/nvn/host/gfx_window_sdl.c"

HARNESS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { int has_hdr, hdr; float white, headroom, density; int w, h; } SDL_Window;
typedef uint32_t SDL_PropertiesID, SDL_DisplayID;
enum { SDL_PROP_WINDOW_HDR_ENABLED_BOOLEAN = 1, SDL_PROP_WINDOW_SDR_WHITE_LEVEL_FLOAT, SDL_PROP_WINDOW_HDR_HEADROOM_FLOAT,
       SDL_PROP_DISPLAY_HDR_ENABLED_BOOLEAN, SDL_INIT_VIDEO = 0x20 };
#define SDL_HINT_VIDEO_DRIVER "SDL_VIDEO_DRIVER"
static SDL_Window *cur;
static const char *driver = "wayland", *gamescope, *force, *hdr_mode = "auto", *steam_drv;
static int display_hdr, inits;
static SDL_PropertiesID SDL_GetWindowProperties(SDL_Window *w) { cur = w; return 7; }
static bool SDL_HasProperty(SDL_PropertiesID p, int k) { (void)p, (void)k; return cur->has_hdr; }
static bool SDL_GetBooleanProperty(SDL_PropertiesID p, int k, bool d) {
    (void)d;
    return p == 9 ? display_hdr : k == SDL_PROP_WINDOW_HDR_ENABLED_BOOLEAN && cur->hdr;
}
static float SDL_GetFloatProperty(SDL_PropertiesID p, int k, float d) {
    (void)p, (void)d;
    return k == SDL_PROP_WINDOW_SDR_WHITE_LEVEL_FLOAT ? cur->white : cur->headroom;
}
static const char *SDL_GetCurrentVideoDriver(void) { return driver; }
static const char *SDL_getenv(const char *k) { (void)k; return gamescope; }
static const char *cfg_get(const char *k) { (void)k; return force; }
static const char *cfg_value(const char *k) { (void)k; return hdr_mode; }
static const char *cfg_steam_video_driver(void) { return steam_drv; }
static void rt_log(const char *fmt, ...) { (void)fmt; }
static bool SDL_SetHint(const char *k, const char *v) { (void)k, (void)v; return true; }
static bool SDL_ResetHint(const char *k) { (void)k; return true; }
static bool SDL_InitSubSystem(int f) { (void)f; inits++; return true; }
static void SDL_QuitSubSystem(int f) { (void)f; }
static SDL_DisplayID *SDL_GetDisplays(int *n) {
    static SDL_DisplayID ids[2] = {1, 2};
    *n = 2;
    return ids;
}
static SDL_PropertiesID SDL_GetDisplayProperties(SDL_DisplayID id) { (void)id; return 9; }
static void SDL_free(void *p) { (void)p; }
static SDL_Window *g_win;
static float SDL_GetWindowPixelDensity(SDL_Window *w) { return w->density; }
static bool SDL_SetWindowSize(SDL_Window *w, int x, int y) { w->w = x, w->h = y; return true; }

#include "pieces.inc"

static int hdr(SDL_Window *w) {
    float white, head;
    return wsys_hdr_of(w, &white, &head);
}

int main(void) {
    SDL_Window win = {1, 1, 203, 4.5f, 1, 0, 0};
    float white, head;
    assert(wsys_hdr_of(&win, &white, &head) == 1 && white == 203 && head == 4.5f);
    assert(wsys_hdr_of(NULL, &white, &head) == -1);
    win.hdr = 0;
    assert(hdr(&win) == 0);                              // Wayland says SDR
    force = "1";
    assert(hdr(&win) == -1);                             // MKW_HDR_FORCE: the surface decides (#788)
    force = "0";
    assert(hdr(&win) == 0);
    force = NULL, driver = "x11";
    assert(hdr(&win) == 0);                              // X11 never knows: SDR
    gamescope = "gamescope-0";
    assert(hdr(&win) == -1);                             // inside gamescope: the surface decides
    win.has_hdr = 0;
    assert(hdr(&win) == -1);

    assert(steam_video_driver() == NULL && inits == 0);  // not started by Steam
    steam_drv = "x11";
    assert(!strcmp(steam_video_driver(), "x11"));        // no display in HDR: X11 for Steam's controller
    display_hdr = 1;
    assert(steam_video_driver() == NULL);                // a display in HDR: native Wayland keeps it
    hdr_mode = "off";
    int asked = inits;
    assert(!strcmp(steam_video_driver(), "x11") && inits == asked);   // MKW_HDR off: SDR, no display query

    SDL_Window w = {0, 0, 0, 0, 1.0f, 0, 0};
    g_win = &w;
    set_pixel_size(2560, 1440);
    assert(w.w == 2560 && w.h == 1440);                  // Windows: density 1 whatever the text scale
    w.density = 1.25f;
    set_pixel_size(2560, 1440);
    assert(w.w == 2048 && w.h == 1152);                  // a scaled Wayland window: its units
    w.density = 0;
    set_pixel_size(1280, 720);
    assert(w.w == 1280);                                 // no density reported: 1
    puts("ok");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    heads = ("int wsys_hdr_of(", "static const char *steam_video_driver(", "static void set_pixel_size(")
    pieces = "".join(srccut.function(SOURCE, h) for h in heads)
    return srccut.build(tmp_path_factory.mktemp("gfx_window_sdl"), HARNESS, {"pieces.inc": pieces},
                        flags=("-std=gnu11", "-Wall", "-Werror"))  # fmt: skip


def test_window_decisions(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout == "ok\n", r.stdout + r.stderr
