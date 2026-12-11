"""v0.8.27 release notes must state the known limits plainly (ISS-314, ISS-315, ISS-316)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTES = ROOT / "docs" / "RELEASE-NOTES-0.8.27.md"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _pin_version() -> str:
    m = re.search(r"^VERSION=(\S+)$", _read("live-build/nvidia-driver.pin"), re.M)
    assert m
    return m.group(1)


def _issue_block(iss: str) -> str:
    text = _read("ISSUES.md")
    start = text.index(f"### {iss} ")
    end = text.find("\n### ", start + 1)
    return text[start:end if end > 0 else None]


def test_notes_name_the_pinned_driver():
    assert _pin_version() in NOTES.read_text(encoding="utf-8")


def test_notes_say_which_gpus_are_dropped():
    notes = NOTES.read_text(encoding="utf-8")
    assert "drops Maxwell, Pascal and Volta" in notes
    for gpu in ("GTX 9xx", "GTX 10xx", "TITAN V", "V100"):
        assert gpu in notes, gpu
    assert "item 41" in notes and "ISS-316" in notes


def test_notes_flag_promote_and_vault_limits():
    notes = NOTES.read_text(encoding="utf-8")
    assert "ISS-315" in notes and "unproven" in notes
    assert "ISS-314" in notes and "opt-in" in notes


def test_item41_is_open_and_not_in_this_release():
    block = _issue_block("ISS-316")
    assert "item 41" in block
    status = re.search(r"^\| \*\*Status\*\* \| (.+?) \|$", block, re.M).group(1)
    assert status.startswith("Open") and "not in v0.8.27" in status


def test_changelog_and_next_carry_the_driver_drop():
    changelog = _read("CHANGELOG.md")
    unreleased = changelog[: changelog.index("\n## ", 1)]
    nxt = _read("docs/NEXT-0.8.27.md")
    for text in (unreleased, nxt):
        assert "Maxwell / Pascal / Volta" in text
        assert "V100" in text and "ISS-316" in text
    assert "RELEASE-NOTES-0.8.27.md" in nxt
