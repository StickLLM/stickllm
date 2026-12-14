"""A0PRE1: build.sh must forward the Data seed into the A/B assemble container."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_SH = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")


def test_ab_assemble_accepts_seed_volume_env():
    assert "A0_DATA_SEED_VOLUME" in BUILD_SH
    assert "A0_DATA_SEED_DOCKER_PATH" in BUILD_SH
    assert 'A0_DATA_SEED=${SEED_IN_VOL}' in BUILD_SH or 'A0_DATA_SEED="${SEED_IN_VOL}"' in BUILD_SH
    assert "${A0_DATA_SEED_VOLUME}:/a0-seed-vol:ro" in BUILD_SH


def test_ab_assemble_bind_mounts_host_seed_when_no_volume():
    assert 'A0_DATA_SEED=/a0-data-seed' in BUILD_SH
    assert "a0-data-seed:ro" in BUILD_SH


def test_host_gate_still_uses_a0_data_seed_dir():
    assert "--seed-dir" in BUILD_SH
    assert "--require-seed-dir" in BUILD_SH
