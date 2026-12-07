"""tools/github/symbolize.py's module download (module_file) over a model release and its zip:

- the module is found in the release's asset by its file name in any folder and case, copied out once and then read
  from the cache.
- a crash in mkwgame says that no release holds it (it is built on the player's PC) and which FATAL line to read
  instead, not only that the zip lacks it (eac8d5e5); another missing module or asset says which.

symbolize.py runs as if from its place in the repo (its ROOT finds ghapi.py), also a copy with a fix undone
(tools/tests/undo_fix.py).

Usage: uv run pytest tests/tools/github/test_symbolize.py
"""

from __future__ import annotations

import io
from pathlib import Path
from types import ModuleType
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/github/symbolize.py"


@pytest.fixture
def tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    mod = ModuleType("symbolize_under_test")
    mod.__file__ = str(ROOT / "tools/github/symbolize.py")
    exec(compile(SOURCE.read_text(encoding="utf-8"), str(SOURCE), "exec"), mod.__dict__)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mkw-v0.1.20/SDL3.dll", b"MZ sdl")
        z.writestr("mkw-v0.1.20/mkw.exe", b"MZ mkw")
    assets = [{"name": "mkw-v0.1.20-windows-x64.zip", "browser_download_url": "https://example.invalid/w.zip"}]
    monkeypatch.setattr(mod.ghapi, "api", lambda _path: {"assets": assets})
    monkeypatch.setattr(mod, "HttpRange", lambda _url: io.BytesIO(buf.getvalue()))
    monkeypatch.setattr(mod, "CACHE", tmp_path / "cache")
    return mod


def test_a_module_is_found_by_name_and_cached(tool: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tool.module_file("o/r", "v0.1.20", "windows-x64.zip", "sdl3.dll")
    assert path.read_bytes() == b"MZ sdl"
    monkeypatch.setattr(tool.ghapi, "api", lambda _path: pytest.fail("read from GitHub again"))
    assert tool.module_file("o/r", "v0.1.20", "windows-x64.zip", "sdl3.dll") == path


def test_mkwgame_is_not_in_any_release(tool: ModuleType) -> None:
    with pytest.raises(SystemExit) as e:
        tool.module_file("o/r", "v0.1.20", "windows-x64.zip", "mkwgame.dll")
    assert "built on the player's PC" in str(e.value) and "main+0x" in str(e.value)  # eac8d5e5


def test_another_missing_module_or_asset(tool: ModuleType) -> None:
    with pytest.raises(SystemExit, match="no vulkan-1.dll in mkw-v0.1.20-windows-x64.zip"):
        tool.module_file("o/r", "v0.1.20", "windows-x64.zip", "vulkan-1.dll")
    with pytest.raises(SystemExit, match="no asset ending in linux-x64.tar.gz"):
        tool.module_file("o/r", "v0.1.20", "linux-x64.tar.gz", "SDL3.dll")
