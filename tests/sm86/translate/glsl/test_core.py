"""The translator's core (sm86/translate/glsl/core.py) on instructions built by hand with the fields the decoder gives
(no SASS assembler in the repo, no game programs): the pieces its fix commits changed.

- brx_targets: a switch's BRX lands only on its jump table's pcs (#36: one case per instruction took amdllpc minutes),
  also with an instruction without Rd between the LDC and the BRX (813ae887: DEPBAR.LE stopped the translation);
  any other shape keeps every pc.
- Builder.insn: FMUL .D2-.M8 scale the product (74b2fd4d), MEMBAR is a barrier (3cd0d744), KILL demotes (#22).
- translate: a vertex program starts with the position at (0, 0, 0, 1) (#26), and in a compute program with BAR a
  predicated EXIT marks the lane exited instead of returning (#174).
- inline_single_call and compute_shape.

Usage: uv run pytest tests/sm86/translate/glsl/test_core.py
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "sm86/translate/glsl/core.py"
sys.path[:0] = [str(ROOT / "sm86/translate"), str(ROOT / "sm86/translate/frontend")]
from glsl import core  # noqa: E402
from program import Insn, Sph  # noqa: E402


@dataclass
class Item:  # sass_decode's ItemValue as the translator reads it
    value: int
    symbols: list[str] = field(default_factory=list)
    slot_values: list[tuple[SimpleNamespace, int]] = field(default_factory=list)


def signed(value: int, width: int = 24) -> Item:
    return Item(value & ((1 << width) - 1), slot_values=[(SimpleNamespace(width=width), value)])


def ins(op: str, pc: int = 0, **fields: int | str | Item) -> Insn:
    f = {k: v if isinstance(v, Item) else Item(0, [v]) if isinstance(v, str) else Item(v) for k, v in fields.items()}
    for p in ("Pg", "Pp"):  # a predicate comes with its @not
        if p in f:
            f.setdefault(f"{p}@not", Item(0))
    return Insn(pc, 0, SimpleNamespace(mnemonic=op, cls=SimpleNamespace(name=op)), f)


def ldc(pc: int, rd: int, bank: int, word: int) -> Insn:
    bank_addr = Item(0, slot_values=[(SimpleNamespace(width=5), bank), (SimpleNamespace(width=14), word)])
    return ins("LDC", pc, Rd=rd, Ra=255, ConstBankAddress0_Sb_bank=bank_addr)


def brx(pc: int, ra: int) -> Insn:
    return ins("BRX", pc, Ra=ra, Ra_offset=signed(-(pc + 16) // 4))  # the offset cancels pc + 16, as ptxas makes it


def program(*heads: Insn, upto: int = 0x80) -> list[Insn]:
    """heads, then MOVs at the following pcs up to `upto` (the cases a switch may land on)."""
    tail = [ins("MOV", pc, Rd=1, Rb=2) for pc in range(heads[-1].pc + 16, upto, 16)]
    return [*heads, *tail]


TABLE = struct.pack("<2I", 0x40, 0x60)


def test_brx_lands_on_its_jump_table() -> None:
    insns = program(ldc(0x00, 0, 1, 0), brx(0x10, 0))
    assert core.brx_targets(insns, TABLE) == {0x40, 0x60}


def test_brx_past_an_instruction_without_rd() -> None:
    insns = program(ldc(0x00, 0, 1, 0), ins("DEPBAR", 0x10), brx(0x20, 0))
    assert core.brx_targets(insns, TABLE) == {0x40, 0x60}


def test_brx_without_the_table_shape_keeps_every_pc() -> None:
    pcs = set(range(0, 0x80, 16))
    assert core.brx_targets(program(ins("MOV", 0x00, Rd=0, Rb=3), brx(0x10, 0)), TABLE) == pcs
    assert core.brx_targets(program(ldc(0x00, 0, 3, 0), brx(0x10, 0)), TABLE) == pcs  # a table outside c[1]
    assert core.brx_targets(program(ldc(0x00, 0, 1, 0), brx(0x10, 0)), struct.pack("<I", 0x400)) == pcs


def test_fmul_scale() -> None:
    b = core.Builder(None, "ps")
    for scale, factor in (("D2", "0.5"), ("D8", "0.125"), ("M4", "4.0")):
        out = b.insn(ins("FMUL", Rd=1, Ra=2, Rb=3, scale=scale))
        assert out == f"r1 = floatBitsToUint((uintBitsToFloat(r2) * uintBitsToFloat(r3) * {factor}));"


def test_membar_and_kill() -> None:
    b = core.Builder(None, "ps")
    assert b.insn(ins("MEMBAR", sco="CTA")) == "groupMemoryBarrier();"
    assert b.insn(ins("MEMBAR", sco="GPU")) == "memoryBarrier();"
    assert b.insn(ins("KILL", Pp=7)) == "if (true) demote;" and b.uses_demote


def test_vertex_position_starts_at_w_one() -> None:
    src, _ = core.translate(Sph("vs", (0,) * 32), [ins("EXIT")], "vs")
    main = src[src.index("void main() {") :]
    assert "gl_Position = vec4(0.0, 0.0, 0.0, 1.0);" in main
    assert main.index("gl_Position = vec4(0.0") < main.index("return;")


def test_exit_before_a_barrier_marks_the_lane_exited() -> None:
    insns = [ins("EXIT", 0x00, Pg=0), ins("BAR", 0x10, barmode="SYNC"), ins("EXIT", 0x20)]
    src, _ = core.translate(None, insns, "cs", (64, 1, 1, 0))
    assert "bool exited = false;" in src
    assert "if (p0) { exited = true; }" in src and "barrier();" in src
    src, _ = core.translate(None, [ins("EXIT", 0x00, Pg=0), ins("EXIT", 0x10)], "cs", (64, 1, 1, 0))
    assert "exited" not in src and "if (p0) { return; }" in src  # without BAR it returns


def test_inline_single_call() -> None:
    insns = [ins("CALL", 0x00, Sa=signed(8)), ins("MOV", 0x10, Rd=1, Rb=2), ins("EXIT", 0x20),
             ins("MOV", 0x30, Rd=3, Rb=4), ins("RET", 0x40)]  # fmt: skip
    assert [i.pc for i in core.inline_single_call(insns)] == [0x30, 0x10, 0x20]
    insns[0] = ins("CALL", 0x00, Sa=signed(8), Pg=1)
    assert core.inline_single_call(insns) == insns  # a predicated call stays


def test_compute_shape() -> None:
    control = bytearray(0xD8)
    assert core.compute_shape(bytes(control)) == (1, 1, 1, 0)
    struct.pack_into("<4I", control, 0x58, 8, 8, 0, 0x400)
    assert core.compute_shape(bytes(control)) == (8, 8, 1, 0x400)
