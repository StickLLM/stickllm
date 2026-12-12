"""A0PRE1: Data-side package signing uses the same Ed25519 update key process."""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import a0_data_package_sign as S  # noqa: E402
import stickllm_ed25519 as ed25519  # noqa: E402


def test_sign_and_verify_round_trip(tmp_path):
    seed = ed25519.new_seed() if hasattr(ed25519, "new_seed") else None
    if seed is None:
        # RFC 8032: derive from 32 random-ish but fixed test bytes (not a production key).
        seed = bytes(range(32))
    pub = ed25519.public_key(seed)
    seed_path = tmp_path / "seed.bin"
    seed_path.write_bytes(seed)
    pkg = tmp_path / "a0-pkg.bin"
    pkg.write_bytes(b"field-a0-package-bytes")
    out = tmp_path / "manifest.json"
    payload = S.build_payload(
        version="v2.15",
        config_digest="sha256:" + "a" * 64,
        amd64_digest="sha256:" + "b" * 64,
        package_sha256=S.sha256_file(pkg)[0],
        package_bytes=pkg.stat().st_size,
        package_url="https://updates.stickllm.com/downloads/a0-data-seed/v2.15/pkg.bin",
    )
    doc = S.sign_payload(payload, seed)
    out.write_text(json.dumps(doc), encoding="utf-8")
    got = S.verify_package_manifest(doc, pub)
    assert got["kind"] == "a0-data-package"
    assert got["package_bytes"] == len(b"field-a0-package-bytes")


def test_verify_rejects_tampered_payload(tmp_path):
    seed = bytes((i * 3) % 256 for i in range(32))
    pub = ed25519.public_key(seed)
    payload = S.build_payload(
        version="v2.15",
        config_digest="sha256:" + "a" * 64,
        amd64_digest="sha256:" + "b" * 64,
        package_sha256="c" * 64,
        package_bytes=12,
        package_url="https://updates.stickllm.com/downloads/a0-data-seed/v2.15/pkg.bin",
    )
    doc = S.sign_payload(payload, seed)
    doc["payload"]["package_bytes"] = 999
    try:
        S.verify_package_manifest(doc, pub)
        ok = False
    except S.SignError as exc:
        ok = "invalid" in str(exc).lower()
    assert ok is True


def test_cli_sign_verify(tmp_path):
    seed = bytes((i * 7) % 256 for i in range(32))
    seed_path = tmp_path / "seed.bin"
    seed_path.write_bytes(seed)
    pkg = tmp_path / "pkg.bin"
    pkg.write_bytes(b"xyz")
    man = tmp_path / "m.json"
    pub_path = tmp_path / "update-pubkey.json"
    pub_path.write_text(
        json.dumps(
            {
                "alg": "ed25519",
                "key_id": "test",
                "public_key": base64.b64encode(ed25519.public_key(seed)).decode("ascii"),
            }
        ),
        encoding="utf-8",
    )
    rc = S.main(
        [
            "sign",
            "--seed-file",
            str(seed_path),
            "--version",
            "v2.15",
            "--config-digest",
            "sha256:" + "a" * 64,
            "--amd64-digest",
            "sha256:" + "b" * 64,
            "--package",
            str(pkg),
            "--url",
            "https://updates.stickllm.com/downloads/a0-data-seed/v2.15/pkg.bin",
            "--out",
            str(man),
        ]
    )
    assert rc == 0
    assert man.is_file()
    rc2 = S.main(["verify", "--manifest", str(man), "--pubkey-file", str(pub_path)])
    assert rc2 == 0
