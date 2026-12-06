"""Offline tests for simplified Update Admin helpers (no R2, no USB)."""
from __future__ import annotations

import importlib.util
import json
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))


def load_admin():
    spec = importlib.util.spec_from_file_location(
        "update_admin_server", ROOT / "tools" / "update-admin" / "server.py"
    )
    mod = importlib.util.module_from_spec(spec)
    # Avoid serving / opening browser on import — main is gated.
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_version_higher():
    A = load_admin()
    assert A._version_higher("0.8.19", "0.8.18")
    assert A._version_higher("0.9.0", "0.8.99")
    assert not A._version_higher("0.8.18", "0.8.18")
    assert not A._version_higher("0.8.17", "0.8.18")


def test_bump_patch():
    A = load_admin()
    assert A._bump_patch("0.8.18") == "0.8.19"


def _make_os_tar(folder: Path, ver: str, payload: bytes) -> Path:
    slot_files = {
        "live/vmlinuz": b"v-" + ver.encode(),
        "live/initrd.img": b"i-" + ver.encode(),
        "live/filesystem.squashfs": payload,
    }
    for rel, blob in slot_files.items():
        p = folder / "slot" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    import stickllm_updater as U
    from ab_image_tool import write_slot_manifest

    write_slot_manifest(folder / "slot", ver)
    tar_path = folder / f"StickLLM-os-{ver}.tar"
    with tarfile.open(tar_path, "w") as tar:
        tar.add(folder / "slot" / "SLOT-MANIFEST", arcname="SLOT-MANIFEST")
        for rel in U.SLOT_FILES:
            tar.add(folder / "slot" / rel, arcname=rel)
    return tar_path


def test_find_newest_os_tar(tmp_path, monkeypatch):
    A = load_admin()
    out = tmp_path / "out"
    older = out / "old"
    newer = out / "new"
    older.mkdir(parents=True)
    newer.mkdir(parents=True)

    _make_os_tar(older, "0.8.17", b"old-squash")
    import time

    time.sleep(0.05)
    t2 = _make_os_tar(newer, "0.8.18", b"new-squash")
    monkeypatch.setattr(A, "ROOT", tmp_path)
    found = A.find_newest_os_tar()
    assert found["ok"] is True
    assert found["name"] == "StickLLM-os-0.8.18.tar"
    assert found["slot_version"] == "0.8.18"
    assert Path(found["path"]) == t2.resolve()


def test_inspect_os_tar_override_path(tmp_path):
    A = load_admin()
    folder = tmp_path / "override"
    folder.mkdir()
    tar = _make_os_tar(folder, "0.8.17", b"real-017")
    good = A.inspect_os_tar(tar)
    assert good["ok"] is True
    assert good["name"] == "StickLLM-os-0.8.17.tar"
    assert good["slot_version"] == "0.8.17"
    assert good["bytes"] == tar.stat().st_size
    missing = A.inspect_os_tar(tmp_path / "nope.tar")
    assert missing["ok"] is False
    assert "not found" in missing["message"].lower()
    empty = A.inspect_os_tar("")
    assert empty["ok"] is False


def test_ready_payload_without_usb(monkeypatch, tmp_path):
    A = load_admin()
    monkeypatch.setattr(A, "ROOT", tmp_path)
    monkeypatch.setattr(A, "auto_detect_key", lambda: {"ok": False, "message": "Insert your USB key"})
    monkeypatch.setattr(A, "find_newest_os_tar", lambda: {"ok": False, "message": "No tar"})
    monkeypatch.setattr(
        A,
        "fetch_manifest",
        lambda ch: {"ok": True, "channel": ch, "version": "0.8.18"} if ch == "stable" else {"ok": False, "http": 404},
    )
    monkeypatch.setattr(A, "DEFAULT_TOKEN", tmp_path / "missing-token")
    doc = A.ready_payload()
    assert doc["ok"] is True
    assert doc["key"]["ok"] is False
    assert doc["suggested_version"] == "0.8.19"
    assert doc["default_channel"] == "stable"
