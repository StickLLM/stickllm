"""ISS-297 (b): Update Admin reads a seed it found itself only after the operator confirms that exact path."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def admin(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("update_admin_server", ROOT / "tools" / "update-admin" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(mod, "CONFIG_PATH", tmp_path / "cfg" / "update-admin.json")
    monkeypatch.setattr(mod, "removable_drives", lambda: [])
    return mod


def _seed(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(32))
    return path


@pytest.fixture()
def no_reads(monkeypatch):
    """Fail the test if any file is read via Path.read_bytes while active."""
    reads: list[str] = []
    real = Path.read_bytes

    def spy(self):
        reads.append(str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", spy)
    return reads


def test_remembered_path_is_not_read_until_confirmed(admin, tmp_path, no_reads):
    seed = _seed(tmp_path / "usb" / "update-signing-seed.bin")
    admin.save_config({"seed_path": str(seed)})
    key = admin.auto_detect_key()
    assert key["needs_confirm"] and not key["ok"]
    assert key["path"] == str(seed.resolve())
    assert "fingerprint" not in key and "key_id" not in key
    assert str(seed) not in no_reads and str(seed.resolve()) not in no_reads
    with pytest.raises(admin.SeedNotConfirmed):
        admin.read_seed(seed)
    with pytest.raises(admin.SeedNotConfirmed):
        admin.seed_info(seed)
    assert not any(Path(p).name == seed.name for p in no_reads)


def test_confirmed_path_is_used_and_a_new_path_asks_again(admin, tmp_path):
    first = _seed(tmp_path / "usb1" / "update-signing-seed.bin")
    admin.confirm_seed_path(first)
    key = admin.auto_detect_key()
    assert key["ok"] and key["fingerprint"] and key["path"] == str(first)
    second = _seed(tmp_path / "usb2" / "update-signing-seed.bin")
    cfg = admin.load_config()
    cfg["seed_path"] = str(second)
    admin.save_config(cfg)
    key = admin.auto_detect_key()
    assert key["needs_confirm"] and key["path"] == str(second.resolve())
    with pytest.raises(admin.SeedNotConfirmed):
        admin.read_seed(second)


def test_scanned_drive_path_needs_confirmation(admin, tmp_path, monkeypatch, no_reads):
    drive = tmp_path / "E"
    seed = _seed(drive / "stickllm-update-key-prod-2026-12" / "update-signing-seed.bin")
    monkeypatch.setattr(admin, "removable_drives", lambda: [str(drive)])
    key = admin.auto_detect_key()
    assert key["needs_confirm"] and key["source"] == "scanned" and key["path"] == str(seed.resolve())
    assert not any(Path(p).name == seed.name for p in no_reads)
    assert admin.load_config().get("confirmed_seed_path") in (None, "")


def test_every_seed_read_goes_through_the_gate():
    src = (ROOT / "tools" / "update-admin" / "server.py").read_text(encoding="utf-8")
    assert src.count(".read_bytes()") == 2  # read_seed() and the static-file handler
    assert "return bytearray(Path(seed_path).read_bytes())" in src
    assert "seed_path.read_bytes()" not in src
    assert "/api/confirm-seed-path" in src
    js = (ROOT / "tools" / "update-admin" / "static" / "app.js").read_text(encoding="utf-8")
    assert "/api/confirm-seed-path" in js and "btn-confirm-key" in js
