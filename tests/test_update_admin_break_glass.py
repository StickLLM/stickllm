"""ISS-339 / UABG1: Update Admin break-glass uses the same seed gate as update signing."""
from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def admin(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "update_admin_break_glass", ROOT / "tools" / "update-admin" / "server.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(mod, "CONFIG_PATH", tmp_path / "cfg" / "update-admin.json")
    monkeypatch.setattr(mod, "BREAK_GLASS_LOG", tmp_path / "cfg" / "break-glass-grants.log")
    monkeypatch.setattr(mod, "removable_drives", lambda: [])
    return mod


def _seed_matching_pubkey(admin, path: Path) -> tuple[Path, dict]:
    """Write a 32-byte seed and point DEFAULT_BREAK_GLASS_PUBKEY at a matching doc."""
    path.parent.mkdir(parents=True, exist_ok=True)
    seed = os.urandom(32)
    path.write_bytes(seed)
    pub = admin.ed.public_key(seed)
    doc = {
        "alg": "ed25519",
        "key_id": "test-break-glass-key",
        "public_key": base64.b64encode(pub).decode(),
    }
    pub_path = path.parent / "update-pubkey.json"
    pub_path.write_text(json.dumps(doc), encoding="utf-8")
    return path, {"doc": doc, "pub_path": pub_path, "seed_bytes": seed}


def test_break_glass_requires_confirm(admin, tmp_path, monkeypatch):
    seed, meta = _seed_matching_pubkey(admin, tmp_path / "usb" / "update-signing-seed.bin")
    monkeypatch.setattr(admin, "DEFAULT_BREAK_GLASS_PUBKEY", meta["pub_path"])
    out = tmp_path / "grant.json"
    with pytest.raises(admin.SeedNotConfirmed):
        admin.sign_break_glass_grant(
            seed_path=seed,
            stick_id="aabbccddeeff00112233445566778899",
            version="0.8.29",
            build_kind="lab",
            action="root_shell_boxed",
            token_ttl=900,
            action_args={},
            out_path=out,
            pubkey_path=meta["pub_path"],
        )
    assert not out.exists()
    assert not admin.BREAK_GLASS_LOG.exists()


def test_break_glass_signs_and_logs_without_secrets(admin, tmp_path, monkeypatch):
    seed, meta = _seed_matching_pubkey(admin, tmp_path / "usb" / "update-signing-seed.bin")
    monkeypatch.setattr(admin, "DEFAULT_BREAK_GLASS_PUBKEY", meta["pub_path"])
    admin.confirm_seed_path(seed)
    out = tmp_path / "out" / "grant.json"
    result = admin.sign_break_glass_grant(
        seed_path=seed,
        stick_id="aabbccddeeff00112233445566778899",
        version="0.8.29",
        build_kind="lab",
        action="root_shell_boxed",
        token_ttl=900,
        action_args={},
        out_path=out,
        pubkey_path=meta["pub_path"],
    )
    assert result["ok"]
    assert out.is_file()
    grant = json.loads(out.read_text(encoding="utf-8"))
    assert grant["payload"]["action"] == "root_shell_boxed"
    assert grant["payload"]["args"]["ttl_seconds"] == 300
    assert "sig" in grant
    assert "sudo -n /usr/local/sbin/stickllm-break-glass redeem" in result["steps"]
    log_text = admin.BREAK_GLASS_LOG.read_text(encoding="utf-8")
    line = json.loads(log_text.strip().splitlines()[-1])
    assert line["stick_id"] == "aabbccddeeff00112233445566778899"
    assert line["action"] == "root_shell_boxed"
    assert line["ttl_seconds"] == 900
    assert "sig" not in line and "seed" not in line and "public_key" not in str(line)
    # Seed bytes must not appear in the grant file or log.
    seed_hex = meta["seed_bytes"].hex()
    assert seed_hex not in out.read_text(encoding="utf-8")
    assert seed_hex not in log_text


def test_break_glass_refuses_bad_shell_ttl(admin, tmp_path, monkeypatch):
    seed, meta = _seed_matching_pubkey(admin, tmp_path / "usb" / "update-signing-seed.bin")
    monkeypatch.setattr(admin, "DEFAULT_BREAK_GLASS_PUBKEY", meta["pub_path"])
    admin.confirm_seed_path(seed)
    with pytest.raises(admin.bg.BreakGlassError):
        admin.sign_break_glass_grant(
            seed_path=seed,
            stick_id="aabbccddeeff00112233445566778899",
            version="0.8.29",
            build_kind="lab",
            action="root_shell_boxed",
            token_ttl=900,
            action_args={"ttl_seconds": 900},
            out_path=tmp_path / "grant.json",
            pubkey_path=meta["pub_path"],
        )


def test_ui_and_routes_wire_break_glass():
    src = (ROOT / "tools" / "update-admin" / "server.py").read_text(encoding="utf-8")
    assert "/api/break-glass/sign" in src
    assert "sign_break_glass_grant" in src
    assert "read_seed(seed_path)" in src
    assert src.count(".read_bytes()") == 2  # still only read_seed + static
    html = (ROOT / "tools" / "update-admin" / "static" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "tools" / "update-admin" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'id="break-glass-panel"' in html
    assert "/api/break-glass/sign" in js
    assert "btn-break-glass" in js
