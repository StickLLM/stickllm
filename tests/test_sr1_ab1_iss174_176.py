"""SR1 / ISS-174 (stale /run state after an identity change) and AB1 / ISS-176 (About llama.cpp row)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))

import stickllm_experimental as exp  # noqa: E402
from sticklink import methodc_peer as peer  # noqa: E402


def _seed(run: Path) -> None:
    for name in peer.VOLATILE_STATE_FILES:
        (run / name).write_text("x" * 40, encoding="utf-8")


def test_new_identity_clears_stale_resume_state(tmp_path):
    _seed(tmp_path)
    (tmp_path / peer.VOLATILE_OWNER_FILE).write_text("lab-dev\n", encoding="utf-8")
    gone = peer.reconcile_volatile_state("prod-dev", tmp_path)
    assert sorted(gone) == sorted(peer.VOLATILE_STATE_FILES)
    for name in peer.VOLATILE_STATE_FILES:
        assert not (tmp_path / name).exists()
    assert (tmp_path / peer.VOLATILE_OWNER_FILE).read_text().strip() == "prod-dev"


def test_missing_owner_marker_is_treated_as_foreign(tmp_path):
    _seed(tmp_path)
    assert peer.reconcile_volatile_state("prod-dev", tmp_path)
    assert not (tmp_path / "sticklink-resume.token").exists()


def test_same_identity_keeps_state(tmp_path):
    _seed(tmp_path)
    (tmp_path / peer.VOLATILE_OWNER_FILE).write_text("prod-dev\n", encoding="utf-8")
    assert peer.reconcile_volatile_state("prod-dev", tmp_path) == []
    assert (tmp_path / "sticklink-resume.token").exists()


def test_peer_calls_reconcile_before_mint():
    src = (LIB / "sticklink" / "methodc_peer.py").read_text(encoding="utf-8")
    assert src.index("reconcile_volatile_state(str(ids.get") < src.index("stick_priv, stick_pub = load_or_create_stick_noise()")


def test_about_llama_row_uses_experimental_source(tmp_path):
    missing = tmp_path / "none.json"
    assert exp.llama_cpp_version_label(missing) == "b12617"
    marker = tmp_path / "m.json"
    marker.write_text(json.dumps({"tag": "b13000", "commit": "ABCDEF1234"}), encoding="utf-8")
    assert exp.llama_cpp_version_label(marker) == "b13000 (abcdef1)"
    marker.write_text(json.dumps({"tag": "b13000"}), encoding="utf-8")
    assert exp.llama_cpp_version_label(marker) == "b13000"


def test_system_info_does_not_probe_the_cpu_binary():
    src = (ROOT / "overlay/usr/local/bin/stickllm-control").read_text(encoding="utf-8")
    start = src.index("def system_info()")
    body = src[start:src.index("def llama_fewer_layers", start)]
    assert "llama_cpp_version_label" in body
    assert "--version" not in body
