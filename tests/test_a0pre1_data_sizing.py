"""A0PRE1: flash Data sizing under Nink's ~5 GiB A0 budget (no 14–18 GiB Data)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import a0_data_preinstall as A  # noqa: E402
import stickllm_layout as L  # noqa: E402


def test_a0_flash_alloc_is_about_5_gib():
    assert A.A0_FLASH_ALLOC_MIB == 5 * 1024
    assert A.A0_FLASH_ALLOC_BYTES == 5 * A.GIB


def test_12gib_data_fits_model_plus_5gib_a0():
    # model ~4.07 GiB + 5 GiB A0 + 0.5 GiB FS ≈ 9.6 GiB < 12 GiB
    payload = A.payload_bytes()
    assert A.fits_flash_data(payload, A.CURRENT_DATA_FLASH_MIB)
    assert A.CURRENT_DATA_FLASH_MIB == L.DATA_FLASH_MIB
    assert A.recommend_data_flash_mib() == 12 * 1024


def test_expanded_8_6gb_graph_does_not_fit_5gib_budget():
    assert A.AGENT_ZERO_LOADED_BYTES > A.A0_FLASH_ALLOC_BYTES
    assert A.expanded_graph_fits_flash_alloc() is False
    # Historical path: packing the full loaded graph would need larger Data — rejected.
    assert not A.fits_flash_data(
        A.payload_bytes(a0_bytes=A.AGENT_ZERO_LOADED_BYTES),
        A.CURRENT_DATA_FLASH_MIB,
    )


def test_image_bytes_stay_at_todays_26_58gb_class():
    cur = A.image_bytes_for_data_mib(A.CURRENT_DATA_FLASH_MIB)
    assert cur == L.image_bytes()
    assert abs(cur / 1e9 - 26.58) < 0.05
    # With 5 GiB A0 budget we do not grow the IMG.
    assert A.image_bytes_for_data_mib(A.recommend_data_flash_mib()) == cur


def test_free_space_gate_shrinks_when_preinstalled():
    load_need = A.load_gate_required_bytes()
    pre_need = A.preinstall_gate_required_bytes()
    # Today's load gate is ~11.4 GiB; preinstall gate is writable+headroom only (~2.5 GiB).
    assert load_need > 11 * A.GIB
    assert pre_need < 3 * A.GIB
    assert pre_need < load_need


def test_size_report_nink_5gib():
    rep = A.size_report()
    assert rep["current_fits"] is True
    assert rep["recommended_data_flash_mib"] == 12 * 1024
    assert rep["image_bytes_unchanged"] is True
    assert rep["expanded_graph_fits_5gib_alloc"] is False
    assert "5 GiB" in rep["note"]
    assert "STICKLLM_A0_SEED=0" in rep["note"]


def test_ab_still_forces_a0_seed_off():
    live = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text(encoding="utf-8")
    head = live.split("# 0.8.16: ISO bakes", 1)[0]
    assert "STICKLLM_A0_SEED=0" in head
    assert 'STICKLLM_LAYOUT:-iso}" == "ab"' in head or "STICKLLM_LAYOUT:-iso}" in head
