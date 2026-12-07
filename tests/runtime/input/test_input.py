"""The gamepad reading of runtime/input/input.c that decides without SDL devices, cut from the real source:

- gate: after a menu, text entry or plugin overlay closes, only the buttons held at the first poll stay ignored, each
  until it is let go (#582: a stuck button or drifting stick kept every control dead after the menu closed).
- dead_zone_for / dead_zone_get: an Xbox controller gets Microsoft's dead zones (7849 and 8689 of 32767) unless the
  player set one (7e184017), Steam's virtual pad the default, a set value clamped to 0-40 % and read live.
- stick: a round dead zone with the tilt past it rescaled to the whole range, y flipped to the game's.
- stick_bits: the stick directions as buttons past half tilt.

Usage: uv run pytest tests/runtime/input/test_input.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "runtime/input/input.c"

HARNESS = r"""
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { STICK_MAX = 32767, STICK_DIR = 16384 };
enum { B_SL_LEFT = 16, B_SL_UP, B_SL_RIGHT, B_SL_DOWN, B_SR_LEFT, B_SR_UP, B_SR_RIGHT, B_SR_DOWN };
typedef int SDL_GamepadType;
enum { SDL_GAMEPAD_TYPE_STANDARD = 1, SDL_GAMEPAD_TYPE_XBOX360, SDL_GAMEPAD_TYPE_XBOXONE, SDL_GAMEPAD_TYPE_PS5 };
typedef struct { SDL_GamepadType type; uint16_t vendor; } SDL_Gamepad;
static SDL_GamepadType SDL_GetGamepadType(SDL_Gamepad *g) { return g->type; }
static uint16_t SDL_GetGamepadVendor(SDL_Gamepad *g) { return g->vendor; }
static const char *set_dz;
static unsigned version = 1;
static const char *cfg_get(const char *k) { (void)k; return set_dz; }
static double cfg_double(const char *k) { (void)k; return set_dz ? atof(set_dz) : 8; }
static unsigned cfg_version(void) { return version; }
static int plat_cas32(volatile int32_t *p, int32_t want, int32_t old) {
    if (*p != old) return 0;
    *p = want;
    return 1;
}

static float dead_zone = -1;
static unsigned dead_zone_seen;
#include "dead_zone.inc"
#include "stick.inc"
#include "stick_bits.inc"
#include "gate.inc"

#define NEAR(a, b) (fabsf((a) - (b)) < 1e-4f)

static void dead_zones(void) {
    SDL_Gamepad xbox = {SDL_GAMEPAD_TYPE_XBOXONE, 0x045e}, steam = {SDL_GAMEPAD_TYPE_XBOX360, 0x28de};
    SDL_Gamepad ps5 = {SDL_GAMEPAD_TYPE_PS5, 0x054c};
    assert(NEAR(dead_zone_for(&xbox, 0), 7849 / 32767.f) && NEAR(dead_zone_for(&xbox, 1), 8689 / 32767.f));
    assert(NEAR(dead_zone_for(&steam, 0), 0.08f));   // Steam Input applied its own already
    assert(NEAR(dead_zone_for(&ps5, 1), 0.08f));
    set_dz = "15", version++;
    assert(NEAR(dead_zone_for(&xbox, 0), 0.15f));    // the player's value wins
    set_dz = "90", version++;
    assert(NEAR(dead_zone_for(&ps5, 0), 0.4f));
    set_dz = "-3", version++;
    assert(NEAR(dead_zone_for(&ps5, 0), 0.f));
    set_dz = NULL, version++;
}

static void sticks(void) {
    int32_t o[2];
    stick(2000, -2000, 0.1f, o);
    assert(o[0] == 0 && o[1] == 0);                  // inside the round dead zone (a per-axis one let it through)
    stick(32767, 0, 0.1f, o);
    assert(o[0] == 32767 && o[1] == 0);
    stick(-32768, 0, 0.1f, o);
    assert(o[0] == -32767);
    stick(0, -32767, 0.1f, o);
    assert(o[0] == 0 && o[1] == 32767);              // SDL's y down is the game's up
    stick(4000, 0, 0.1f, o);                         // just past it: a small move, not a jump to the dead zone's edge
    assert(o[0] > 0 && o[0] < 1500);
    uint64_t b = 0;
    stick_bits(&b, -20000, 20000, B_SL_LEFT);
    assert(b == (1ull << B_SL_LEFT | 1ull << B_SL_UP));
    b = 0;
    stick_bits(&b, 16000, -16000, B_SR_LEFT);
    assert(b == 0);
}

static void gates(void) {
    volatile int32_t flag = 1;
    wait_t w = {0};
    uint64_t b = 0x5;
    int32_t ax[4] = {100, 200, 300, 400};
    assert(gate(&flag, &w, &b, ax) == 1);            // open: the caller zeroes all
    flag = 2;
    uint64_t stuck = 1ull << 0 | 1ull << B_SL_LEFT;  // A held when it closed, the left stick drifting left
    b = stuck;
    assert(gate(&flag, &w, &b, ax) == 0 && b == 0 && ax[0] == 0 && ax[1] == 0 && ax[2] == 300);
    b = stuck | 1ull << 1;                           // B pressed while A and the drift stay: B goes through (#582)
    ax[0] = -30000, ax[2] = 500;
    assert(gate(&flag, &w, &b, ax) == 0 && b == 1ull << 1 && ax[0] == 0 && ax[2] == 500);
    b = 1ull << B_SL_LEFT;                           // A let go, the drift stays
    assert(gate(&flag, &w, &b, ax) == 0 && b == 0 && flag == 2);
    b = 1ull << B_SL_LEFT | 1ull << 0;               // A pressed again: it counts now
    assert(gate(&flag, &w, &b, ax) == 0 && b == 1ull << 0 && flag == 2);
    b = 1ull << 0;                                   // nothing left held: the wait ends
    assert(gate(&flag, &w, &b, ax) == 0 && b == 1ull << 0 && flag == 0);
}

int main(void) {
    dead_zones();
    sticks();
    gates();
    puts("ok");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cuts = {
        "dead_zone.inc": srccut.function(SOURCE, "static float dead_zone_get(")
        + srccut.function(SOURCE, "static float dead_zone_for("),
        "stick.inc": srccut.function(SOURCE, "static void stick("),
        "stick_bits.inc": srccut.function(SOURCE, "static void stick_bits("),
        "gate.inc": srccut.between(SOURCE, "typedef struct { uint64_t held; int armed; } wait_t;", "void input_poll("),
    }
    return srccut.build(tmp_path_factory.mktemp("input"), HARNESS, cuts, flags=("-std=gnu11", "-Wall", "-Werror"))


def test_input_pieces(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout == "ok\n", r.stdout + r.stderr
