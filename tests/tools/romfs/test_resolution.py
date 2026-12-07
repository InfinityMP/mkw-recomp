"""tools/romfs/resolution.py over a model RomFS: general_format's archive (zstd SARC) holding the graphics config BYML
with the resolution fields, run as the tool is and its overlay read back.

- the archive is found by name whatever the version's number in it: 1.8.0 renamed Product_100 to Product_180
  (a369b139, #195).
- --3d-internal asks for rendered lines: docked For3D = lines / 0.65 (720 -> 1108), handheld For3D = the lines
  themselves (723a724b, #195: handheld renders all of For3D).
- 2 players (For3DForDiv, not ForDiv4) get the rendered lines themselves, not 1/0.65 of them (9ceda138, #868: split
  screen at 2.37x the chosen pixels).
- --screen, --upscale and the manifest line the runtime's overlay loader checks.

Usage: uv run pytest tests/tools/romfs/test_resolution.py
"""

from __future__ import annotations

from compression import zstd
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/romfs/resolution.py"
MEMBER = "Gyml/GamePerformanceGraphicsConfigGParam/30_Extendted.game__GamePerformanceGraphicsConfigGParam.bgyml"
FIELDS = {
    "ResolutionLowFor3D": 1080,
    "ResolutionLowFor3DForDiv": 900,
    "ResolutionLowFor3DForDiv4": 900,
    "ResolutionLowScreen": 1080,
    "ResolutionMiddleFor3D": 1440,
    "ResolutionMiddleScreenForDiv": 900,
}


def byml() -> bytes:
    """A little-endian BYML v7: the root dictionary of FIELDS (ints) and PostProcess {IsEnableUpscale: true}."""
    keys = [*FIELDS, "PostProcess", "IsEnableUpscale"]
    names = b"".join(k.encode() + b"\0" for k in keys)
    table = bytearray(struct.pack("<I", 0xC2 | len(keys) << 8))
    pos = 4 + 4 * len(keys)
    for k in keys:
        table += struct.pack("<I", pos)
        pos += len(k) + 1
    table += names
    table += b"\0" * (-len(table) % 4)
    keys_off = 16
    root_off = keys_off + len(table)
    root = bytearray(struct.pack("<I", 0xC1 | (len(FIELDS) + 1) << 8))
    sub_off = root_off + 4 + 8 * (len(FIELDS) + 1)
    for idx, v in enumerate(FIELDS.values()):
        root += struct.pack("<I", idx | 0xD1 << 24) + struct.pack("<I", v)
    root += struct.pack("<I", len(FIELDS) | 0xC1 << 24) + struct.pack("<I", sub_off)
    sub = struct.pack("<I", 0xC1 | 1 << 8) + struct.pack("<I", (len(FIELDS) + 1) | 0xD0 << 24) + struct.pack("<I", 1)
    return b"YB" + struct.pack("<HIII", 7, keys_off, 0, root_off) + bytes(table) + bytes(root) + sub


def sarc(name: str, data: bytes) -> bytes:
    """A SARC of one member, as tools/shaders/extract.py sarc_members reads it."""
    sfat = b"SFAT" + struct.pack("<HHI", 12, 1, 0x65) + struct.pack("<4I", 0, 0x01000000, 0, len(data))
    sfnt = b"SFNT" + struct.pack("<HH", 8, 0) + name.encode() + b"\0"
    sfnt += b"\0" * (-len(sfnt) % 4)
    start = 0x14 + len(sfat) + len(sfnt)
    pad = b"\0" * (-start % 0x80)
    start += len(pad)
    head = b"SARC" + struct.pack("<HHIIHH", 0x14, 0xFEFF, start + len(data), start, 0x100, 0)
    return head + sfat + sfnt + pad + data


@pytest.fixture(scope="module")
def romfs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("romfs")
    gyml = root / "System/GymlArchive"
    gyml.mkdir(parents=True)
    (gyml / "general_format.Product_180.sarc.zs").write_bytes(zstd.compress(sarc(MEMBER, byml())))
    (gyml / "other.Product_180.sarc.zs").write_bytes(b"not this one")
    return root


def patch(romfs: Path, out: Path, *args: str, mode: str = "") -> tuple[dict[str, int], int, str]:
    """Runs the tool; the fields of the overlay it wrote, PostProcess.IsEnableUpscale and its manifest line."""
    env = {**os.environ, "MKW_OPERATION_MODE": mode}
    env["PYTHONPATH"] = os.pathsep.join(str(ROOT / d) for d in ("tools/shaders", "tools/prepare"))  # for a copy too
    cmd = [sys.executable, str(SOURCE), "--romfs", str(romfs), "--out", str(out), *args]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    rel = "System/GymlArchive/general_format.Product_180.sarc.zs"
    data = (out / rel).read_bytes()
    raw = zstd.decompress(data)
    b = raw[raw.index(b"YB") :]
    fields = {}
    root_off = struct.unpack_from("<I", b, 12)[0]
    for k, name in enumerate(FIELDS):
        fields[name] = struct.unpack_from("<I", b, root_off + 4 + 8 * k + 4)[0]
    sub_off = struct.unpack_from("<I", b, root_off + 4 + 8 * len(FIELDS) + 4)[0]
    upscale = struct.unpack_from("<I", b, sub_off + 8)[0]
    manifest = (out / "manifest.tsv").read_text()
    want = f"{rel}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}\t"
    assert manifest.startswith(want), manifest
    return fields, upscale, rel


def test_the_archive_is_found_by_name_in_1_8_0(romfs: Path, tmp_path: Path) -> None:
    fields, _, rel = patch(romfs, tmp_path, "--3d", "720")
    assert rel.endswith("Product_180.sarc.zs")  # #195
    assert fields["ResolutionLowFor3D"] == fields["ResolutionLowFor3DForDiv4"] == 720


def test_3d_internal_docked_and_handheld(romfs: Path, tmp_path: Path) -> None:
    docked, _, _ = patch(romfs, tmp_path / "d", "--3d-internal", "720", mode="docked")
    assert docked["ResolutionLowFor3D"] == docked["ResolutionMiddleFor3D"] == 1108  # 720 / 0.65
    handheld, _, _ = patch(romfs, tmp_path / "h", "--3d-internal", "720", mode="handheld")
    assert handheld["ResolutionLowFor3D"] == 720  # #195: handheld renders all of For3D


def test_two_players_get_the_rendered_lines(romfs: Path, tmp_path: Path) -> None:
    f, _, _ = patch(romfs, tmp_path, "--3d-internal", "720", mode="docked")
    assert f["ResolutionLowFor3DForDiv"] == 720  # #868: each half at all its lines
    assert f["ResolutionLowFor3DForDiv4"] == 1108


def test_screen_and_upscale_only_when_given(romfs: Path, tmp_path: Path) -> None:
    f, upscale, _ = patch(romfs, tmp_path / "s", "--screen", "720", "--upscale", "0")
    assert f["ResolutionLowScreen"] == f["ResolutionMiddleScreenForDiv"] == 720
    assert f["ResolutionLowFor3D"] == 1080 and upscale == 0
    _, upscale, _ = patch(romfs, tmp_path / "n", "--screen", "720")
    assert upscale == 1
