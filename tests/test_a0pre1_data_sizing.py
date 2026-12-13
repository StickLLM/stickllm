"""A0PRE1: Data-partition sizing — expanded A0 on Data, OS slots stay OS-only."""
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


def test_flash_budget_is_15gib():
    assert A.A0_FLASH_ALLOC_BYTES == 15 * 1024 * A.MIB == 16106127360


def test_typical_expanded_a0_plus_model_fits_17gib_data():
    assert A.a0_fits_data_flash(A.A0_LAYOUT_BYTES) is True
    assert A.expanded_graph_fits_data() is True
    assert A.data_payload_bytes() < A.CURRENT_DATA_FLASH_MIB * A.MIB
    assert A.recommend_data_flash_mib() == A.CURRENT_DATA_FLASH_MIB


def test_gzip_bundle_fits_17gib_data():
    assert A.a0_fits_data_flash(A.AGENT_ZERO_BUNDLE_BYTES) is True


def test_15gib_ceiling_plus_model_does_not_fit_17gib_data():
    # Refuse ceiling is 15 GiB for the seed alone; layout still sizes ~8.6 + model.
    assert A.a0_fits_data_flash(A.A0_FLASH_ALLOC_BYTES) is False


def test_img_size_under_17gib_data_for_32gb_stick():
    assert A.CURRENT_DATA_FLASH_MIB == L.DATA_FLASH_MIB == 17 * 1024
    assert A.image_bytes_for_data_mib(A.CURRENT_DATA_FLASH_MIB) == L.image_bytes()
    # ~29.75 GiB raw image (~31.9 GB decimal) — fits a 32 GB stick (~29.8 GiB usable).
    ib = L.image_bytes()
    assert abs(ib / A.GIB - 29.75) < 0.05
    assert ib < A.MIN_STICK_BYTES  # image smaller than 32 GB marketing minimum


def test_preinstall_data_gate_is_writable_only():
    assert A.preinstall_gate_required_bytes() < 3 * A.GIB
    assert A.load_gate_required_bytes() > 11 * A.GIB


def test_size_report_flags_expanded_data_delivery():
    rep = A.size_report()
    assert rep["delivery"] == "data-partition-preload-expanded"
    assert rep["os_seed_reenable"] is False
    assert rep["a0_expanded_fits_17gib_data"] is True
    assert rep["a0_flash_alloc_bytes"] == 16106127360
    assert rep["data_flash_mib_current"] == 17 * 1024
    assert rep["min_stick_bytes"] == 32 * (1000**3)
    assert "pre-expanded" in rep["field_constraint"]
    assert "Do not put A0 in OS squashfs" in rep["field_constraint"]


def test_ab_keeps_a0_seed_forced_off():
    # Product decision: do NOT re-enable OS slot seed for ab.
    live = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text(encoding="utf-8")
    head = live.split("# 0.8.16: ISO bakes", 1)[0]
    assert "STICKLLM_A0_SEED=0" in head
