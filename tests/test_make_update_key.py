import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
spec = importlib.util.spec_from_file_location("make_update_key", ROOT / "scripts" / "make-update-key.py")
K = importlib.util.module_from_spec(spec)
spec.loader.exec_module(K)

import stickllm_updater as U  # noqa: E402


def test_key_matches_updater_and_bundle_formats(tmp_path):
    res = K.make_key(tmp_path, "prod-test")
    seed = Path(res["seed_path"]).read_bytes()
    assert len(seed) == 32
    pub_file = Path(res["pub_path"])
    assert U.load_pubkey(pub_file) == K.ed.public_key(seed)
    doc = json.loads(pub_file.read_text())
    assert doc["alg"] == "ed25519" and doc["key_id"] == "prod-test"
    manifest = U.sign_manifest({"version": "9.9.9", "os_image_url": "https://u.test/x.tar", "os_image_sha256": "0" * 64, "os_image_bytes": 1, "min_version_to_update_from": "0.8.16", "data_format": 1}, seed)
    assert U.verify_manifest(manifest, U.load_pubkey(pub_file))["version"] == "9.9.9"
    assert res["fingerprint"].count(":") == 7


def test_refuses_to_overwrite_and_leaves_existing_key_untouched(tmp_path):
    first = K.make_key(tmp_path, "prod-test")
    before = Path(first["seed_path"]).read_bytes()
    with pytest.raises(K.KeyError_):
        K.make_key(tmp_path, "prod-test")
    assert Path(first["seed_path"]).read_bytes() == before


def test_refuses_repo_and_onedrive_folders(tmp_path, monkeypatch):
    with pytest.raises(K.KeyError_):
        K.make_key(ROOT / "out", "x")
    with pytest.raises(K.KeyError_):
        K.make_key(tmp_path / "OneDrive" / "Documents", "x")
    od = tmp_path / "od"
    od.mkdir()
    monkeypatch.setenv("OneDrive", str(od))
    with pytest.raises(K.KeyError_):
        K.make_key(od, "x")
    assert not any(od.iterdir())


def test_private_key_is_never_printed(tmp_path, capsys):
    rc = K.main(["--out-dir", str(tmp_path), "--key-id", "prod-test"])
    out = capsys.readouterr()
    assert rc == 0
    seed = (tmp_path / "stickllm-update-key-prod-test" / K.SEED_NAME).read_bytes()
    for blob in (seed.hex(), base64.b64encode(seed).decode(), str(seed)):
        assert blob not in out.out + out.err
    pub = json.loads((tmp_path / "stickllm-update-key-prod-test" / K.PUB_NAME).read_text())["public_key"]
    assert pub in out.out and "Fingerprint" in out.out
    assert K.main(["--out-dir", str(tmp_path), "--key-id", "prod-test"]) == 1
