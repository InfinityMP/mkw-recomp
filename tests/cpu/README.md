# tests/cpu

The CPU side of the recompiled game without the game: the lifter's C (`recomp/lifter.py`, as the x86 build lifts it)
built with `runtime/cpu/cpu.h` and run on random registers and memory.

| File | What it checks |
|---|---|
| `test_lift_marks.py` | Page marks (`MKW_PAGE_MARKS`, `runtime/core/memory/memory_marks.c`): every store the lifter makes from random words of the load/store group and `DC ZVA` (a few of each shape, ~1 300 cases) marks each 4 KiB page it changes, with the access aligned and, for all but atomics and exclusives, 1-15 bytes before a page's end (a store crossing into the next page marks both); a store without a mark is caught (control). `mem_mark` and `marks_written` cut out of `memory_marks.c`: ranges across pages, the address limit, order, `max`, a reset that clears only what it reported. ~4 s; breaking `RT_MARK_N`, `ST128` or `DC ZVA`'s mark fails it. Needs a clang with `simd_fp.h`'s builtins (`tests/runtime/srccut.py` `project_clang`) |
