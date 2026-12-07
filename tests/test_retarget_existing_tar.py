"""ISS-221: retarget existing update tar so SLOT-MANIFEST matches the new version."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as U  # noqa: E402


def load_bundle():
    spec = importlib.util.spec_from_file_location(
        "make_update_bundle", ROOT / "scripts" / "make-update-bundle.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def make_fake_os_tar(tmp_path: Path, version: str) -> Path:
    """Tiny stand-in for StickLLM-os-*.tar with SLOT-MANIFEST + live/*."""
    slot = tmp_path / f"slot-{version}"
    for rel, blob in (
        ("live/vmlinuz", b"vmlinuz-" + version.encode()),
        ("live/initrd.img", b"initrd-" + version.encode()),
        ("live/filesystem.squashfs", b"squash-" + version.encode() + b"-pad"),
    ):
        p = slot / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    B = load_bundle()
    out = tmp_path / f"src-{version}"
    # seed only for packaging helper path via write_slot_tar
    B.write_slot_tar(slot, version, out / f"StickLLM-os-{version}.tar")
    return out / f"StickLLM-os-{version}.tar"


def test_retarget_rewrites_slot_manifest_version(tmp_path):
    src = make_fake_os_tar(tmp_path, "0.8.17")
    with tarfile.open(src, "r") as t:
        old = json.loads(t.extractfile("SLOT-MANIFEST").read().decode())
    assert old["version"] == "0.8.17"

    B = load_bundle()
    dest_dir = tmp_path / "retargeted"
    new_tar = B.retarget_existing_tar(src, "0.8.18", dest_dir)
    assert new_tar.name == "StickLLM-os-0.8.18.tar"

    with tarfile.open(new_tar, "r") as t:
        doc = json.loads(t.extractfile("SLOT-MANIFEST").read().decode())
        assert doc["version"] == "0.8.18"
        # same file digests (OS bits unchanged)
        assert doc["files"] == old["files"]

    # Stick install check
    extract = tmp_path / "extract"
    extract.mkdir()
    with tarfile.open(new_tar, "r") as t:
        t.extractall(extract, members=U.safe_members(t))
    U.verify_tree(extract, "0.8.18")
    with pytest.raises(U.UpdateError, match="different version"):
        U.verify_tree(extract, "0.8.17")


def test_build_from_existing_tar_signs_matching_payload(tmp_path):
    src = make_fake_os_tar(tmp_path, "0.8.17")
    B = load_bundle()
    seed = bytes(range(32))
    out = tmp_path / "bundle-018"
    url = "https://updates.stickllm.com/v1/lab/StickLLM-os-0.8.18.tar"
    doc = B.build_from_existing_tar(
        src, "0.8.18", url, seed, out, "0.8.16", "retarget test", allow_relabel=True
    )
    assert doc["payload"]["version"] == "0.8.18"
    assert doc["payload"]["os_image_url"] == url
    tar = out / "StickLLM-os-0.8.18.tar"
    assert tar.is_file()
    assert doc["payload"]["os_image_sha256"] == _sha(tar)
    assert doc["payload"]["os_image_bytes"] == tar.stat().st_size
    from stickllm_updater import ed25519, verify_manifest

    verify_manifest(doc, ed25519.public_key(seed))
    # stick tree check
    extract = tmp_path / "ex2"
    extract.mkdir()
    with tarfile.open(tar, "r") as t:
        t.extractall(extract, members=U.safe_members(t))
    U.verify_tree(extract, "0.8.18")


def test_naive_copy_would_fail_stick_check(tmp_path):
    """Document the bug: copying tar and only bumping outer version fails verify_tree."""
    src = make_fake_os_tar(tmp_path, "0.8.17")
    extract = tmp_path / "naive"
    extract.mkdir()
    with tarfile.open(src, "r") as t:
        t.extractall(extract, members=U.safe_members(t))
    with pytest.raises(U.UpdateError, match="different version"):
        U.verify_tree(extract, "0.8.18")
