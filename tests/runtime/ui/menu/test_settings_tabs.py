"""The game language row and the presentation note of the settings menu (runtime/ui/menu/settings_tabs.cpp), cut from
the real source with ui_text_lang (runtime/gfx/nvn/host/ui_text.c) and built as C++ without ImGui: the row's values
are what reaches MKW_LANG and the game.

- row_game_lang: Chinese is offered as zh-Hans and zh-Hant, the codes the game reads (#1012: zh-CN reached it), and
  Brazilian Portuguese as pt-BR (d655a8e7); Polish and Thai only when this copy of the game ships them; a value set by
  an alias (en-GB, zh-CN) selects its language's row.
- present_note: "in use" under Presentation only when the swapchain got another mode than the setting.

Usage: uv run pytest tests/runtime/ui/menu/test_settings_tabs.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

import srccut

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "runtime/ui/menu/settings_tabs.cpp"
UI_TEXT = ROOT / "runtime/gfx/nvn/host/ui_text.c"

HARNESS = r"""
// C headers: the Windows CI's clang is older than the MSVC STL's <cstdio> accepts (STL1000)
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IDS(X) X(UI_MENU_LANGNAME_EN) X(UI_MENU_LANGNAME_JA) X(UI_MENU_LANGNAME_FR) X(UI_MENU_LANGNAME_DE) \
    X(UI_MENU_LANGNAME_IT) X(UI_MENU_LANGNAME_ES) X(UI_MENU_LANGNAME_NL) X(UI_MENU_LANGNAME_PT) \
    X(UI_MENU_LANGNAME_PT_BR) X(UI_MENU_LANGNAME_RU) X(UI_MENU_LANGNAME_ZH_HANS) X(UI_MENU_LANGNAME_ZH_HANT) \
    X(UI_MENU_LANGNAME_KO) X(UI_MENU_LANGNAME_CA) X(UI_MENU_LANGNAME_GL) X(UI_MENU_LANGNAME_EU) X(UI_MENU_LANGNAME_TR) \
    X(UI_MENU_LANGNAME_VI) X(UI_MENU_LANGNAME_UK) X(UI_MENU_LANGNAME_ID) X(UI_MENU_LANGNAME_AR) X(UI_MENU_LANGNAME_HI) \
    X(UI_MENU_LANGNAME_PL) X(UI_MENU_LANGNAME_TH) X(UI_MENU_GAME_LANG_AUTO) X(UI_MENU_GAME_LANG) \
    X(UI_MENU_GAME_LANG_DESC) X(UI_MENU_PRESENT_MAILBOX) X(UI_MENU_PRESENT_VSYNC) X(UI_MENU_PRESENT_IMMEDIATE) \
    X(UI_MENU_PRESENT_IN_USE)
#define ENUM(x) x,
#define NAME(x) #x,
enum UiTextId { IDS(ENUM) };
static const char *const names[] = {IDS(NAME)};
static const char *menu_text(UiTextId id) { return id == UI_MENU_PRESENT_IN_USE ? "in use: %s" : names[id]; }

static const char *lang_set = "", *present_set = "mailbox", *present_got = "";
static bool polish;
static const char *cfg_value(const char *k) { return !strcmp(k, "MKW_LANG") ? lang_set : present_set; }
static int romfs_has_language(const char *code) { return polish && !strcmp(code, "pl"); }
static const char *gfx_window_present_mode(void) { return present_got; }
static const char *const *row_vals;
static int row_n, row_cur;
static void opt_choice_list(const char *key, UiTextId label, const char *const *vals, const char *const *nm, int n,
                            UiTextId desc, int cur) {
    (void)key, (void)label, (void)nm, (void)desc;
    static const char *keep[64];
    for (int i = 0; i < n; i++) keep[i] = vals[i];
    row_vals = keep, row_n = n, row_cur = cur;
}

#include "ui_text_lang.inc"
#include "pieces.inc"

static int has(const char *code) {
    for (int i = 0; i < row_n; i++)
        if (!strcmp(row_vals[i], code)) return 1;
    return 0;
}

static const char *selected(const char *set) {
    lang_set = set;
    row_game_lang();
    return row_cur < 0 ? "none" : row_vals[row_cur];
}

int main() {
    row_game_lang();
    assert(has("zh-Hans") && has("zh-Hant") && !has("zh-CN") && !has("zh-TW"));   // the game's codes (#1012)
    assert(has("pt-BR") && has("pt") && !has("pl") && !has("th") && row_cur == 0 && !*row_vals[0]);
    int n = row_n;
    polish = true;
    row_game_lang();
    assert(has("pl") && !has("th") && row_n == n + 1);
    assert(!strcmp(selected("pl"), "pl"));
    assert(!strcmp(selected("en-GB"), "en-US"));                                     // an alias: its language
    assert(!strcmp(selected("zh-CN"), "zh-Hans"));
    assert(!strcmp(selected("pt-BR"), "pt-BR") && !strcmp(selected(""), ""));
    assert(!strcmp(selected("xx"), "none"));

    assert(present_note() == nullptr);                                               // no swapchain yet
    present_got = "fifo";
    assert(!strcmp(present_note(), "in use: UI_MENU_PRESENT_VSYNC"));                // asked mailbox, got VSync
    present_set = "fifo";
    assert(present_note() == nullptr);
    present_got = "other";
    assert(present_note() == nullptr && settings_present_name("other") == nullptr);
    puts("ok");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    pieces = srccut.function(SOURCE, "static void row_game_lang(") + srccut.between(
        SOURCE, "const char *settings_present_name(", "static void hdr_rows(void);"
    )
    cuts = {"ui_text_lang.inc": srccut.function(UI_TEXT, "const char *ui_text_lang("), "pieces.inc": pieces}
    return srccut.build(tmp_path_factory.mktemp("settings_tabs"), HARNESS, cuts,
                        flags=("-x", "c++", "-std=c++17", "-Wall", "-Werror", "-Wno-format-security"))  # fmt: skip


def test_language_row_and_present_note(exe: Path) -> None:
    r = srccut.run(exe)
    assert r.returncode == 0 and r.stdout == "ok\n", r.stdout + r.stderr
