"""ISS-346 / A0BOOT1: bake boot-gate script is present and fail-closed on markers."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "lib" / "a0_bake_boot_gate.sh"
BUILD_AB = ROOT / "scripts" / "lib" / "build-ab-image.sh"
RCA = ROOT / "docs" / "A0-CHAIN-RCA-0.8.29.md"


def test_a0boot1_gate_script_exists_and_requires_http_200():
    text = GATE.read_text(encoding="utf-8")
    assert "A0BOOT1" in text or "ISS-346" in text
    assert "HTTP 200" in text or 'http=200' in text or '"200"' in text
    assert "A0SYM1" in text
    assert "A0BIN1" in text
    assert "--seed" in text and "--entrypoint" in text


def test_a0boot1_wired_opt_in_in_build_ab_image():
    text = BUILD_AB.read_text(encoding="utf-8")
    assert "A0_BAKE_BOOT_GATE" in text
    assert "a0_bake_boot_gate.sh" in text


def test_a0_chain_rca_doc_present():
    text = RCA.read_text(encoding="utf-8")
    assert "A0SYM1" in text and "A0SUP1" in text
    assert "copy_tree_preserving_hardlinks" in text
    assert "START_OK" in text
