import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


P = load("publish_update", "publish-update.py")
B = load("make_update_bundle", "make-update-bundle.py")
import r2_s3  # noqa: E402
import stickllm_updater as U  # noqa: E402

SEED = bytes(range(32))


def make_bundle(tmp_path, channel="lab", version="0.8.17", seed=SEED):
    slot = tmp_path / "slot"
    for rel in U.SLOT_FILES:
        f = slot / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 100 + rel.encode())
    out = tmp_path / "bundle"
    url = f"https://updates.stickllm.com/v1/{channel}/StickLLM-os-{version}.tar"
    B.build(slot, version, url, seed, out, "0.8.16")
    return out


def pubkey_file(tmp_path, seed, key_id):
    p = tmp_path / "pub.json"
    p.write_text(json.dumps({"alg": "ed25519", "key_id": key_id,
                             "public_key": base64.b64encode(U.ed25519.public_key(seed)).decode()}))
    return p


class FakeClient:
    def __init__(self, existing=()):
        self.objects = {k: b"old" for k in existing}
        self.puts = []

    def head_object(self, key):
        return {"content-length": str(len(self.objects[key]))} if key in self.objects else None

    def put_object(self, key, data, *a, **k):
        self.objects[key] = data
        self.puts.append(key)

    def put_file(self, key, path, *a, progress=None, **k):
        self.objects[key] = Path(path).read_bytes()
        self.puts.append(key)

    def delete_object(self, key):
        self.objects.pop(key, None)


def test_lab_publish_uploads_tar_before_manifest(tmp_path):
    bundle = make_bundle(tmp_path)
    plan = P.plan(bundle, "lab", pubkey_file(tmp_path, SEED, "lab-test"))
    c = FakeClient()
    P.publish(plan, c, log=lambda *_: None)
    assert c.puts == ["v1/lab/StickLLM-os-0.8.17.tar", "v1/lab/manifest.json"]


def test_lab_signed_manifest_can_never_go_to_stable(tmp_path):
    bundle = make_bundle(tmp_path, channel="stable")
    with pytest.raises(P.PublishError, match="LAB key"):
        P.plan(bundle, "stable", pubkey_file(tmp_path, SEED, "lab-test"), confirm_stable=P.STABLE_CONFIRM)


def test_stable_needs_production_key_and_explicit_confirm(tmp_path):
    bundle = make_bundle(tmp_path, channel="stable")
    pub = pubkey_file(tmp_path, SEED, "prod-2026-12")
    with pytest.raises(P.PublishError, match="confirm-stable"):
        P.plan(bundle, "stable", pub)
    assert P.plan(bundle, "stable", pub, confirm_stable=P.STABLE_CONFIRM)["manifest_key"] == "v1/stable/manifest.json"


def test_wrong_key_wrong_url_or_tampered_tar_is_refused(tmp_path):
    bundle = make_bundle(tmp_path)
    with pytest.raises(P.PublishError, match="verify"):
        P.plan(bundle, "lab", pubkey_file(tmp_path, bytes(32), "lab-other"))
    pub = pubkey_file(tmp_path, SEED, "lab-test")
    with pytest.raises(P.PublishError, match="os_image_url"):
        P.plan(make_bundle(tmp_path / "s", channel="stable"), "lab", pub)
    tar = next(bundle.glob("*.tar"))
    tar.write_bytes(tar.read_bytes() + b"tamper")
    with pytest.raises(P.PublishError, match="SHA-256"):
        P.plan(bundle, "lab", pub)


def test_existing_tar_is_never_overwritten_and_manifest_not_touched(tmp_path):
    plan = P.plan(make_bundle(tmp_path), "lab", pubkey_file(tmp_path, SEED, "lab-test"))
    c = FakeClient(existing=["v1/lab/StickLLM-os-0.8.17.tar"])
    with pytest.raises(P.PublishError, match="never overwritten"):
        P.publish(plan, c, log=lambda *_: None)
    assert c.puts == []


def test_credential_parsing_by_shape_and_never_echoed():
    key, secret = "a" * 32, "b" * 64
    text = f"Token\nsomebearertoken123\n\nAccess\n{key}\n\nSecret\n{secret}\n\nEndpoint\nhttps://abc123.r2.cloudflarestorage.com\n"
    creds = r2_s3.parse_credentials(text)
    assert creds.endpoint_host == "abc123.r2.cloudflarestorage.com"
    assert key not in repr(creds) and secret not in repr(creds)
    with pytest.raises(r2_s3.R2Error) as exc:
        r2_s3.parse_credentials(f"Access\n{key}\n")
    assert key not in str(exc.value)


def test_sigv4_matches_aws_documented_example():
    creds = r2_s3.Credentials("AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "examplebucket.s3.amazonaws.com")
    import datetime as dt
    h = r2_s3.sign_headers(
        creds, "GET", "/test.txt", {}, {"range": "bytes=0-9"},
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        now=dt.datetime(2013, 5, 24, tzinfo=dt.timezone.utc), region="us-east-1")
    assert h["authorization"].endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
