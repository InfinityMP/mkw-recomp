"""tools/i18n/fill_mod_strings.py fills only empty entries, and a run that fills a Hindi text rebuilds the Devanagari
syllable table and fonts (devanagari_font.py): the build and the setup stop on a syllable the table lacks, which
failed #1115's gate once. A run with no Hindi text filled leaves them alone.

Usage: uv run pytest tests/tools/i18n/test_fill_mod_strings.py
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/i18n"))
import fill_mod_strings  # noqa: E402

PO = 'msgid ""\nmsgstr ""\n"Language: {lang}\\n"\n\nmsgctxt "UI_GB_PREVIEW"\nmsgid "Preview"\nmsgstr "{text}"\n'


def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, files: dict[str, str]) -> list[list[str]]:
    for lang, text in files.items():
        (tmp_path / f"{lang}.po").write_text(PO.format(lang=lang, text=text), encoding="utf-8")
    monkeypatch.setattr(fill_mod_strings, "I18N", tmp_path)
    monkeypatch.setattr(fill_mod_strings, "T", {"UI_GB_PREVIEW": {lang: f"<{lang}>" for lang in files}})
    ran: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **_: ran.append(cmd))
    fill_mod_strings.main()
    return ran


def test_a_hindi_text_filled_rebuilds_the_syllables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran = run(monkeypatch, tmp_path, {"hi": "", "es": ""})
    assert '"<hi>"' in (tmp_path / "hi.po").read_text(encoding="utf-8")
    assert len(ran) == 1 and Path(ran[0][-1]) == ROOT / "tools/i18n/devanagari_font.py"  # a Windows path has \


def test_no_hindi_text_filled_leaves_them(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran = run(monkeypatch, tmp_path, {"hi": "ya traducido", "es": ""})
    assert '"ya traducido"' in (tmp_path / "hi.po").read_text(encoding="utf-8") and ran == []
