"""Release signing guards (docs/UPDATE-SHIP.md): image key, min-from rule, post-sign verify."""
from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as U  # noqa: E402

SEED = bytes(range(32))
OTHER_SEED = bytes(range(1, 33))


def _mod():
    spec = importlib.util.spec_from_file_location("make_update_bundle", ROOT / "scripts" / "make-update-bundle.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _key_doc(seed: bytes, key_id: str) -> dict:
    return {"alg": "ed25519", "key_id": key_id, "public_key": base64.b64encode(U.ed25519.public_key(seed)).decode()}


def _fake_image(mod, monkeypatch, version: str, image_seed: bytes):
    files = {
        mod.SQUASH_VERSION_REL: json.dumps({"version": version}).encode(),
        mod.SQUASH_PUBKEY_REL: json.dumps(_key_doc(image_seed, "image-key")).encode(),
    }
    monkeypatch.setattr(mod, "read_squash_file", lambda squash, rel: files[rel])


def _slot(tmp_path: Path) -> Path:
    slot = tmp_path / "slot"
    (slot / "live").mkdir(parents=True)
    for rel, body in (("live/vmlinuz", b"k"), ("live/initrd.img", b"i"), ("live/filesystem.squashfs", b"s" * 4096)):
        (slot / rel).write_bytes(body)
    return slot


def test_min_from_rule_is_the_first_ab_image():
    assert _mod().MIN_FROM_DEFAULT == "0.8.16"


def test_seed_matching_the_image_key_signs(tmp_path, monkeypatch):
    mod = _mod()
    _fake_image(mod, monkeypatch, "0.8.30", SEED)
    doc = mod.build(_slot(tmp_path), "0.8.30", "https://u/x.tar", SEED, tmp_path / "out", mod.MIN_FROM_DEFAULT)
    U.verify_manifest(doc, U.ed25519.public_key(SEED))


def test_seed_not_matching_the_image_key_is_refused_before_writing(tmp_path, monkeypatch):
    mod = _mod()
    _fake_image(mod, monkeypatch, "0.8.30", SEED)
    with pytest.raises(mod.SignerMismatch):
        mod.build(_slot(tmp_path), "0.8.30", "https://u/x.tar", OTHER_SEED, tmp_path / "out", "0.8.16")
    assert not (tmp_path / "out").exists()


def test_handover_signs_with_the_old_key_only_when_named(tmp_path, monkeypatch):
    mod = _mod()
    _fake_image(mod, monkeypatch, "0.8.30", SEED)
    old = tmp_path / "old-pubkey.json"
    old.write_text(json.dumps(_key_doc(OTHER_SEED, "old-key")))
    slot = _slot(tmp_path)
    mod.build(slot, "0.8.30", "https://u/x.tar", OTHER_SEED, tmp_path / "out", "0.8.16", handover_pubkey=old)
    with pytest.raises(mod.SignerMismatch):
        mod.build(slot, "0.8.30", "https://u/x.tar", SEED, tmp_path / "out2", "0.8.16", handover_pubkey=old)


def test_verify_bundle_passes_and_catches_wrong_key_and_wrong_osa(tmp_path, monkeypatch):
    mod = _mod()
    _fake_image(mod, monkeypatch, "0.8.30", SEED)
    slot = _slot(tmp_path)
    url = "https://updates.stickllm.com/v1/lab/StickLLM-os-0.8.30.tar"
    out = tmp_path / "out"
    mod.build(slot, "0.8.30", url, SEED, out, "0.8.16")
    osa = json.loads((slot / "SLOT-MANIFEST").read_text())
    other = tmp_path / "other.json"
    other.write_text(json.dumps(_key_doc(OTHER_SEED, "other")))
    ok, lines = mod.verify_bundle(out, "0.8.30", url, _key_doc(SEED, "image-key"), "0.8.16", osa, [other])
    assert ok, lines
    assert any("other key does not accept it" in line for line in lines)
    ok, _ = mod.verify_bundle(out, "0.8.30", url, _key_doc(OTHER_SEED, "other"), "0.8.16", osa, [])
    assert not ok
    bad_osa = {"version": "0.8.30", "files": dict(osa["files"], **{"live/vmlinuz": "0" * 64})}
    ok, lines = mod.verify_bundle(out, "0.8.30", url, _key_doc(SEED, "image-key"), "0.8.16", bad_osa, [])
    assert not ok and any(line.startswith("FAIL  tar slot files equal OS-A") for line in lines)


def test_update_admin_never_defaults_min_from_to_published():
    src = (ROOT / "tools" / "update-admin" / "server.py").read_text(encoding="utf-8")
    assert 'min_from = str(published["version"])' not in src
    assert "MIN_FROM_DEFAULT" in src and "prepare_slot_from_bake" in src and "verify_bundle" in src


def test_launcher_runs_its_own_checkout_and_requires_main():
    bat = (ROOT / "tools" / "update-admin" / "Update-Admin.bat").read_text(encoding="utf-8")
    assert 'set "REPO=%~dp0..\\.."' in bat
    assert "stickllm-v0812-int-wt" not in bat
    assert 'not "%BR%"=="main"' in bat
