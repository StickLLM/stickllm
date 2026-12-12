"""A0PRE1: slot-capacity sizing — OTA delivers A0 in the OS slot, not by rewriting Data."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import a0_data_preinstall as A  # noqa: E402
import stickllm_layout as L  # noqa: E402


def test_layout_slots_are_6gib_ota_cannot_repartition():
    assert L.OS_MIB == A.OS_SLOT_MIB_NEW == 6 * 1024
    text = (ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_layout.py").read_text(
        encoding="utf-8"
    )
    assert "OTA cannot repartition" in text


def test_preferred_5gib_a0_does_not_fit_6gib_slot_with_os():
    r = A.recommend_a0_slot_bytes(A.OS_SLOT_MIB_NEW)
    assert r["fits_preferred_5gib"] is False
    assert r["too_large_for_slot"] is True
    # Remaining after ~2.17 GiB OS is under 5 GiB.
    assert r["remaining_bytes"] < A.A0_PREFERRED_ALLOC_BYTES
    assert r["recommended_a0_bytes"] == r["remaining_bytes"]


def test_preferred_5gib_a0_fits_legacy_10gib_slot():
    r = A.recommend_a0_slot_bytes(A.OS_SLOT_MIB_LEGACY)
    assert r["fits_preferred_5gib"] is True
    assert r["recommended_a0_bytes"] == A.A0_PREFERRED_ALLOC_BYTES


def test_compressed_gzip_class_may_fit_6gib_slot():
    # Registry gzip ~3.2 GB + ~2.17 GiB OS ≈ 5.2 GiB < 6 GiB (tight; FS overhead reserved).
    assert A.a0_fits_slot(A.AGENT_ZERO_BUNDLE_BYTES, A.OS_SLOT_MIB_NEW) is True


def test_expanded_docker_graph_fits_neither_slot_size():
    assert A.expanded_graph_fits_slot(slot_mib=A.OS_SLOT_MIB_NEW) is False
    assert A.expanded_graph_fits_slot(slot_mib=A.OS_SLOT_MIB_LEGACY) is False


def test_data_flash_and_img_unchanged_by_slot_a0_budget():
    assert A.CURRENT_DATA_FLASH_MIB == L.DATA_FLASH_MIB == 12 * 1024
    assert A.image_bytes_for_slots() == L.image_bytes()
    assert abs(A.image_bytes_for_slots() / 1e9 - 26.58) < 0.05


def test_preinstall_data_gate_is_writable_only():
    assert A.preinstall_gate_required_bytes() < 3 * A.GIB
    assert A.load_gate_required_bytes() > 11 * A.GIB


def test_size_report_flags_slot_delivery():
    rep = A.size_report()
    assert rep["delivery"] == "os-slot-squashfs-seed"
    assert "Data never rewritten" in rep["field_constraint"]
    assert rep["slot_6gib"]["too_large_for_slot"] is True
    assert rep["gzip_bundle_fits_6gib_slot"] is True
    assert "OS squashfs" in rep["note"]


def test_ab_still_forces_a0_seed_off_today():
    # Current tip still disables seed for ab; design says re-enable for A0PRE1.
    live = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text(encoding="utf-8")
    head = live.split("# 0.8.16: ISO bakes", 1)[0]
    assert "STICKLLM_A0_SEED=0" in head
