"""One AArch64 word for the lifter's differential tests: its shape, and which registers hold its memory operand's base and
index (capstone).

Why: a differential test of the lifter (lift_game_diff.py, tests/runtime/core/memory/test_memory_marks.py) points the base register into
its test memory and keeps the index small, so the lifted C touches that memory and not a random address.
A shape groups the words of one form (mnemonic and operands, registers and numbers abstracted) so a test can take a few
of each. Module only: `from memop import mem_regs, shape` with tools/cpu on sys.path.
"""

from __future__ import annotations

import re

from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
from capstone.arm64 import ARM64_OP_MEM

_CS: Cs | None = None
REG_TOKEN = re.compile(r"\b(?:[xwvqdshbz]\d{1,2}|[xw]zr|sp|wsp)\b")
NUM_TOKEN = re.compile(r"#?-?(?:0x[0-9a-f]+|\d+(?:\.\d+)?(?:e[+-]?\d+)?)\b")
# capstone's names for registers that are not "xN"
ALIAS = {"sp": 31, "wsp": 31, "fp": 29, "lr": 30, "x29": 29, "x30": 30}


def _num(name: str | None) -> int | None:
    if name is None:
        return None
    if name in ALIAS:
        return ALIAS[name]
    return int(name[1:]) if name[1:].isdigit() else None


def mem_regs(w: int, pc: int = 0x1000) -> tuple[int | None, int | None]:
    """(base, index) register numbers of the word's memory operand (31 = SP for a base), or (None, None)."""
    return mem_operand(w, pc)[:2]


def mem_operand(w: int, pc: int = 0x1000) -> tuple[int | None, int | None, int]:
    """(base, index, displacement) of the word's memory operand; (None, None, 0) without one."""
    global _CS
    if _CS is None:
        _CS = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        _CS.detail = True
    ins = next(_CS.disasm(w.to_bytes(4, "little"), pc), None)
    for o in ins.operands if ins else ():
        if o.type == ARM64_OP_MEM:
            name = lambda r: ins.reg_name(r) if r else None  # noqa: E731
            return _num(name(o.mem.base)), _num(name(o.mem.index)), o.mem.disp
    return None, None, 0


def shape(text: str) -> str:
    """The disassembly with registers and numbers abstracted: one key per form of an instruction."""
    return NUM_TOKEN.sub("#", REG_TOKEN.sub(lambda m: m.group(0)[0] if m.group(0)[0] in "xwvqdshbz" else m.group(0),
                                           text))  # fmt: skip
