"""tools/analisis/bin/fields.py, the static census of who reads or writes a field, over a model module (ARM64 words
encoded here) and symbol database:

- --off: every direct [R, #OFF] load or store, by function.
- --via: the fields of a pointer loaded from [R, #VIA], followed through register copies until the register is
  redefined or a call clobbers it (x0-x18); --vcall: of x0 after a call through vtable slot VCALL; --ret: of x0 after a
  bl to a function; --arg: of an argument register from each listed function's entry (--funcs).

fields.py is run from its text with __file__ in the repo (its ROOT and recomp/nso.py), so a copy with a fix undone
(tools/tests/undo_fix.py) is what runs.

Usage: uv run pytest tests/tools/analisis/bin/test_fields.py
"""

from __future__ import annotations

from pathlib import Path
import sqlite3
import struct
import sys
from types import ModuleType, SimpleNamespace

import pytest

pytest.importorskip("capstone")
pytest.importorskip("numpy")

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "tools/analisis/bin/fields.py"

BASE = 0x8000000
RET, NOP = 0xD65F03C0, 0xD503201F


def ldr_x(t: int, n: int, off: int) -> int:
    return 0xF9400000 | (off // 8) << 10 | n << 5 | t


def ldr_w(t: int, n: int, off: int) -> int:
    return 0xB9400000 | (off // 4) << 10 | n << 5 | t


def str_w(t: int, n: int, off: int) -> int:
    return 0xB9000000 | (off // 4) << 10 | n << 5 | t


def ldrh(t: int, n: int, off: int) -> int:
    return 0x79400000 | (off // 2) << 10 | n << 5 | t


def mov(d: int, m: int) -> int:
    return 0xAA0003E0 | m << 16 | d


def bl(at: int, to: int) -> int:
    return 0x94000000 | ((to - at) >> 2 & 0x3FFFFFF)


def blr(n: int) -> int:
    return 0xD63F0000 | n << 5


# Each function 0x40 bytes, padded with nops. F0 at 0x000: direct accesses at 0x50c and others.
F = {
    "direct": [ldr_w(1, 0, 0x50C), str_w(2, 3, 0x50C), ldr_w(4, 5, 0x10), ldrh(6, 7, 0x50C - 0x50C % 2), RET],
    # P = [x0, #0x58]: read through x8, then a copy in x9; a bl clobbers both; x8 redefined
    "via": [ldr_x(8, 0, 0x58), ldr_w(1, 8, 8), mov(9, 8), ldr_w(2, 9, 8), bl(0x50, 0x0), ldr_w(3, 9, 8),
            ldr_x(8, 0, 0x58), ldr_x(8, 1, 0), ldr_w(4, 8, 8), RET],  # fmt: skip
    # vt = [x0]; fn = [vt, #0x1a8]; blr fn; x0's field 8 is the result's
    "vcall": [ldr_x(8, 0, 0), ldr_x(8, 8, 0x1A8), blr(8), ldr_w(1, 0, 8), RET],
    # bl helper (the "direct" function); x0's field 8 after it
    "ret": [ldr_w(1, 0, 8), bl(0xC4, 0x0), ldr_w(2, 0, 8), RET],
    # argument x1: its field 8, then x1 redefined
    "arg": [ldr_w(2, 1, 8), mov(1, 3), ldr_w(2, 1, 8), RET],
}
ORDER = ["direct", "via", "vcall", "ret", "arg"]


def image() -> bytes:
    out = b""
    for name in ORDER:
        words = F[name] + [NOP] * (16 - len(F[name]))
        out += b"".join(struct.pack("<I", w) for w in words)
    return out


def at(name: str) -> int:
    return BASE + 0x40 * ORDER.index(name)


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    mod = ModuleType("fields_under_test")
    mod.__file__ = str(ROOT / "tools/analisis/bin/fields.py")
    exec(compile(SOURCE.read_text(encoding="utf-8"), str(SOURCE), "exec"), mod.__dict__)
    img = image()
    monkeypatch.setattr(mod, "Nso", lambda _path: SimpleNamespace(image=bytearray(img)))
    return mod


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "bindb.sqlite"
    n = len(ORDER) * 0x40
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE module (name TEXT, base INTEGER, text_lo INTEGER, text_hi INTEGER)")
        c.execute("CREATE TABLE func (addr INTEGER, end INTEGER, module TEXT)")
        c.execute("CREATE TABLE call (site INTEGER, target INTEGER)")
        c.execute("INSERT INTO module VALUES ('main', ?, ?, ?)", (BASE, BASE, BASE + n))
        c.executemany("INSERT INTO func VALUES (?, ?, 'main')", [(at(f), at(f) + 0x40) for f in ORDER])
        c.execute("INSERT INTO call VALUES (?, ?)", (at("ret") + 4, at("direct")))
    c.close()
    return path


def run(tool: ModuleType, db: Path, tmp_path: Path, monkeypatch, capsys, *args: str) -> list[str]:  # noqa: ANN001
    monkeypatch.setattr(sys, "argv", ["fields.py", *args, "--db", str(db), "--exefs", str(tmp_path), "--list"])
    tool.main()
    return capsys.readouterr().out.splitlines()


def test_direct_accesses(tool, db, tmp_path, monkeypatch, capsys) -> None:  # noqa: ANN001
    out = run(tool, db, tmp_path, monkeypatch, capsys, "--off", "0x50c")
    assert out[0] == "1 functions; #0x50c] ldr: 1, #0x50c] ldrh: 1, #0x50c] str: 1"  # per field and kind, any base
    assert out[1] == "  main+0x0  3"


def test_via_follows_copies_until_a_call_or_a_redefinition(tool, db, tmp_path, monkeypatch, capsys) -> None:  # noqa: ANN001
    out = run(tool, db, tmp_path, monkeypatch, capsys, "--via", "0x58", "--field", "8")
    assert out[0] == "1 functions; #0x8] ldr: 1"
    # through x8 and its copy x9, not after the bl nor after x8 is loaded from elsewhere
    assert out[2:] == ["      main+0x44  ldr w1, [P, #0x8]", "      main+0x4c  ldr w2, [P, #0x8]"]


def test_vcall_result(tool, db, tmp_path, monkeypatch, capsys) -> None:  # noqa: ANN001
    out = run(tool, db, tmp_path, monkeypatch, capsys, "--vcall", "0x1a8", "--field", "8")
    assert out[1:] == ["  main+0x80  1", "      main+0x8c  ldr w1, [P, #0x8]"]


def test_ret_of_a_called_function(tool, db, tmp_path, monkeypatch, capsys) -> None:  # noqa: ANN001
    out = run(tool, db, tmp_path, monkeypatch, capsys, "--ret", "main+0x0", "--field", "8")
    assert out[1:] == ["  main+0xc0  1", "      main+0xc8  ldr w2, [P, #0x8]"]  # not the read before the call


def test_arg_from_the_entry(tool, db, tmp_path, monkeypatch, capsys) -> None:  # noqa: ANN001
    funcs = tmp_path / "funcs.txt"
    funcs.write_text("main+0x100\n", encoding="utf-8")
    out = run(tool, db, tmp_path, monkeypatch, capsys, "--arg", "1", "--funcs", str(funcs), "--field", "8")
    assert out[1:] == ["  main+0x100  1", "      main+0x100  ldr w2, [P, #0x8]"]


def test_arg_needs_funcs(tool, db, tmp_path, monkeypatch, capsys) -> None:  # noqa: ANN001
    with pytest.raises(SystemExit):
        run(tool, db, tmp_path, monkeypatch, capsys, "--arg", "1", "--field", "8")
