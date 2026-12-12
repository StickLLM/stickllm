"""A0PRE1: flash Data sizing helpers (no layout constant change yet)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import a0_data_preinstall as A  # noqa: E402
import stickllm_layout as L  # noqa: E402


def test_current_12gib_data_does_not_fit_loaded_a0_plus_model():
    payload = A.payload_bytes()
    assert not A.fits_flash_data(payload, A.CURRENT_DATA_FLASH_MIB)
    assert A.CURRENT_DATA_FLASH_MIB == L.DATA_FLASH_MIB


def test_recommend_data_flash_for_docker_loaded_size():
    # 8.6 GB loaded + 4.07 GiB model + 1 GiB overhead → 14 GiB Data (mathematical min).
    mib = A.recommend_data_flash_mib(a0_bytes=A.AGENT_ZERO_LOADED_BYTES)
    assert mib == 14 * 1024
    assert A.fits_flash_data(A.payload_bytes(), mib)
    # Prefer +2 GiB margin in bake wiring (open question) → 16 GiB.
    assert A.fits_flash_data(A.payload_bytes(), 16 * 1024)


def test_recommend_data_flash_for_seed_du_upper():
    mib = A.recommend_data_flash_mib(a0_bytes=A.AGENT_ZERO_SEED_DU_UPPER_BYTES)
    assert mib == 16 * 1024
    assert A.fits_flash_data(
        A.payload_bytes(a0_bytes=A.AGENT_ZERO_SEED_DU_UPPER_BYTES), 18 * 1024
    )


def test_image_bytes_grows_with_data_partition():
    cur = A.image_bytes_for_data_mib(A.CURRENT_DATA_FLASH_MIB)
    assert cur == L.image_bytes()
    bigger = A.image_bytes_for_data_mib(16 * 1024)
    # +4 GiB Data → +4 GiB image
    assert bigger - cur == 4 * A.GIB
    # ~30.87 GB class
    assert 30.5e9 < bigger < 31.5e9


def test_size_report_notes_no_os_seed():
    rep = A.size_report()
    assert rep["current_fits"] is False
    assert "STICKLLM_A0_SEED=0" in rep["note"]
    assert rep["recommended_data_flash_mib"] == 14 * 1024


def test_ab_still_forces_a0_seed_off():
    live = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text(encoding="utf-8")
    head = live.split("# 0.8.16: ISO bakes", 1)[0]
    assert "STICKLLM_A0_SEED=0" in head
    assert 'STICKLLM_LAYOUT:-iso}" == "ab"' in head or "STICKLLM_LAYOUT:-iso}" in head
