"""SM86 instructions built by hand with the fields sass_decode gives, for the translator's tests (there is no SASS
assembler in the repo and no game programs in the CI): `ins("IABS", Rd=1, Rb=2)` is what the decoder would hand
glsl.core.Builder.insn. Importing it puts sm86/translate and its frontend on the path, as translate.py does.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "sm86/translate/frontend", ROOT / "sm86/translate"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from program import Insn  # noqa: E402


@dataclass
class Item:  # sass_decode's ItemValue as the translator reads it
    value: int
    symbols: list[str] = field(default_factory=list)
    slot_values: list[tuple[SimpleNamespace, int]] = field(default_factory=list)


def signed(value: int, width: int = 24) -> Item:
    """A signed field (a branch offset): its raw bits and the value the decoder reads from them."""
    return Item(value & ((1 << width) - 1), slot_values=[(SimpleNamespace(width=width), value)])


def ins(op: str, pc: int = 0, **fields: int | str | Item) -> Insn:
    """An instruction of mnemonic op at pc: an int field is its value, a str one its symbol; each predicate (Pg, Pp,
    Pr) comes with its @not."""
    f = {k: v if isinstance(v, Item) else Item(0, [v]) if isinstance(v, str) else Item(v) for k, v in fields.items()}
    for p in ("Pg", "Pp", "Pr", "UPp", "UPr"):
        if p in f:
            f.setdefault(f"{p}@not", Item(0))
    return Insn(pc, 0, SimpleNamespace(mnemonic=op, cls=SimpleNamespace(name=op)), f)
