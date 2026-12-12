"""A0PRE1: Data-partition sizing — A0 on Data, OS slots stay OS-only."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import a0_data_preinstall as A  # noqa: E402
import stickllm_layout as L  # noqa: E402


def test_layout_slots_os_only_ota_cannot_repartition():
    assert L.OS_MIB == A.OS_SLOT_MIB_NEW == 6 * 1024
    text = (ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_layout.py").read_text(
        encoding="utf-8"
    )
    assert "OTA cannot repartition" in text


def test_preferred_5gib_a0_plus_model_fits_12gib_data():
    assert A.a0_fits_data_flash(A.A0_FLASH_ALLOC_BYTES) is True
    assert A.data_payload_bytes() < A.CURRENT_DATA_FLASH_MIB * A.MIB
    assert A.recommend_data_flash_mib() == A.CURRENT_DATA_FLASH_MIB


def test_gzip_bundle_fits_12gib_data():
    assert A.a0_fits_data_flash(A.AGENT_ZERO_BUNDLE_BYTES) is True


def test_expanded_docker_graph_does_not_fit_12gib_data():
    assert A.expanded_graph_fits_data() is False
    # Would need a larger Data flash if we baked expanded overlay2 (rejected).
    assert A.recommend_data_flash_mib(a0_bytes=A.AGENT_ZERO_LOADED_BYTES) > A.CURRENT_DATA_FLASH_MIB


def test_img_unchanged_under_5gib_data_budget():
    assert A.CURRENT_DATA_FLASH_MIB == L.DATA_FLASH_MIB == 12 * 1024
    assert A.image_bytes_for_data_mib(A.CURRENT_DATA_FLASH_MIB) == L.image_bytes()
    assert abs(A.image_bytes_for_data_mib(A.CURRENT_DATA_FLASH_MIB) / 1e9 - 26.58) < 0.05


def test_preinstall_data_gate_is_writable_only():
    assert A.preinstall_gate_required_bytes() < 3 * A.GIB
    assert A.load_gate_required_bytes() > 11 * A.GIB


def test_size_report_flags_data_delivery_not_slot_seed():
    rep = A.size_report()
    assert rep["delivery"] == "data-partition-preload"
    assert rep["os_seed_reenable"] is False
    assert rep["a0_preferred_5gib_fits_12gib_data"] is True
    assert rep["expanded_8_6gb_fits_12gib_data"] is False
    assert rep["data_flash_raise_needed"] is False
    assert "Data-side" in rep["field_constraint"]
    assert "Do not put A0 in OS squashfs" in rep["field_constraint"]


def test_ab_keeps_a0_seed_forced_off():
    # Product decision: do NOT re-enable OS slot seed for ab.
    live = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text(encoding="utf-8")
    head = live.split("# 0.8.16: ISO bakes", 1)[0]
    assert "STICKLLM_A0_SEED=0" in head
