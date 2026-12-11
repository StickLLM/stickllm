"""Item 39 / DRVGATE1: Update Admin shows the image's NVIDIA driver and refuses stable when the
driver is behind NVIDIA's production branch without a recorded --allow-old-driver reason, on
every path (prepare, legacy /api/sign, /api/publish)."""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
STATIC = ROOT / "tools" / "update-admin" / "static"
SHA = "a" * 64


@pytest.fixture()
def A(monkeypatch):
    spec = importlib.util.spec_from_file_location("update_admin_driver", ROOT / "tools" / "update-admin" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sent: list[tuple[int, dict]] = []
    monkeypatch.setattr(mod, "json_response", lambda _h, code, obj: sent.append((code, obj)))
    mod._sent = sent
    return mod


def _rec(**kw):
    base = {"driver_version": "620.85.02", "cuda_runtime": "13.5.1", "gate": "pass", "status": "current",
            "latest_production_branch": "620.85.02", "latest_source": "nvidia-api", "allow_old_driver_reason": ""}
    base.update(kw)
    return base


BEHIND = dict(status="behind", latest_production_branch="620.92.01")


def _bundle(A, tmp_path, monkeypatch, *, kind="release", nvidia=None, sidecar_sha=SHA, write_driver=True):
    b = tmp_path / "bundle"
    b.mkdir()
    (b / "manifest.json").write_text("{}", encoding="utf-8")
    pub = b / "signing-pubkey.json"
    pub.write_text('{"key_id": "prod-2026-12"}', encoding="utf-8")
    monkeypatch.setattr(A.updater, "load_pubkey", lambda p: b"k")
    monkeypatch.setattr(A.updater, "verify_manifest", lambda doc, pub: {"os_image_sha256": SHA, "version": "0.8.27"})
    A.write_kind_sidecar(b, kind, "0.8.27", SHA)
    if write_driver:
        A.write_driver_sidecar(b, nvidia, "0.8.27", sidecar_sha)
    return b, pub


def _publish(A, b, pub, channel="stable"):
    A.Handler._publish(object(), {"channel": channel, "confirm_stable": "PUBLISH-STABLE",
                                  "bundle_dir": str(b), "pubkey_file": str(pub), "dry_run": True})
    return A._sent[-1]


# --- publish ---------------------------------------------------------------------------------

def test_stable_publish_refused_when_driver_behind_without_reason(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, nvidia=_rec(**BEHIND))
    assert "behind" in A.stable_driver_problem(b, pub)
    code, obj = _publish(A, b, pub)
    assert code == 400 and obj["error"].startswith("NOT PUBLISHED") and "620.92.01" in obj["error"]


def test_stable_publish_refused_without_driver_record(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, write_driver=False)
    code, obj = _publish(A, b, pub)
    assert code == 400 and "no NVIDIA driver record" in obj["error"]


def test_stable_publish_refused_for_image_baked_before_the_gate(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, nvidia=None)
    assert "baked before the driver gate" in A.stable_driver_problem(b, pub)


def test_driver_record_must_belong_to_this_tar(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, nvidia=_rec(), sidecar_sha="c" * 64)
    assert "different update file" in A.stable_driver_problem(b, pub)


def test_stable_publish_allowed_when_current_or_reason_recorded(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, nvidia=_rec())
    assert A.stable_driver_problem(b, pub) == ""
    b2 = tmp_path / "two"
    b2.mkdir()
    for f in ("manifest.json", "signing-pubkey.json", A.KIND_SIDECAR):
        (b2 / f).write_bytes((b / f).read_bytes())
    A.write_driver_sidecar(b2, _rec(gate="pass-with-reason", allow_old_driver_reason="620.92 breaks lab 3090", **BEHIND),
                           "0.8.27", SHA)
    assert A.stable_driver_problem(b2, b2 / "signing-pubkey.json") == ""


def test_kind_is_checked_before_driver(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, kind="lab", nvidia=_rec(**BEHIND))
    code, obj = _publish(A, b, pub)
    assert code == 400 and "only release builds go to stable" in obj["error"]


def test_lab_publish_does_not_need_a_driver_record(A, tmp_path, monkeypatch):
    b, pub = _bundle(A, tmp_path, monkeypatch, write_driver=False)
    called = []
    monkeypatch.setattr(A, "stable_driver_problem", lambda *a: called.append(a) or "x")
    monkeypatch.setattr(A, "stable_kind_problem", lambda *a: called.append(a) or "x")
    _publish(A, b, pub, channel="lab")
    assert called == []


# --- legacy /api/sign --------------------------------------------------------------------------

def _sign_env(A, tmp_path, monkeypatch, nvidia):
    seed = tmp_path / "seed.bin"
    seed.write_bytes(b"\0" * 32)
    monkeypatch.setattr(A, "load_config", lambda: {"seed_path": str(seed)})
    monkeypatch.setattr(A, "seed_path_confirmed", lambda p: True)
    monkeypatch.setattr(A, "read_seed", lambda p: pytest.fail("seed must not be read when stable is refused"))
    monkeypatch.setattr(A, "_bundle_module", lambda: SimpleNamespace(
        read_build_kind=lambda sq: "release", MIN_FROM_DEFAULT="0.8.16",
        read_squash_json=lambda sq, rel: {"nvidia": nvidia} if nvidia is not None else (_ for _ in ()).throw(FileNotFoundError(rel))))
    slot = tmp_path / "slot"
    (slot / "live").mkdir(parents=True)
    return slot


@pytest.mark.parametrize("nvidia,needle", [(_rec(**BEHIND), "behind"), (None, "no NVIDIA driver record")])
def test_legacy_sign_refuses_stable_on_driver(A, tmp_path, monkeypatch, nvidia, needle):
    slot = _sign_env(A, tmp_path, monkeypatch, nvidia)
    A.Handler._sign(object(), {"channel": "stable", "version": "0.8.27", "slot_dir": str(slot)})
    code, obj = A._sent[-1]
    assert code == 400 and obj["error"].startswith("Stable refused") and needle in obj["error"]


# --- /api/ship prepare -------------------------------------------------------------------------

def _ship_env(A, tmp_path, monkeypatch, nvidia, kind="release"):
    seed = tmp_path / "seed.bin"
    seed.write_bytes(b"\0" * 32)
    token = tmp_path / "token.txt"
    token.write_text("t", encoding="utf-8")
    monkeypatch.setattr(A, "DEFAULT_TOKEN", token)
    monkeypatch.setattr(A, "fetch_manifest", lambda ch: {"ok": True, "version": "0.8.18"})
    monkeypatch.setattr(A, "load_config", lambda: {"seed_path": str(seed)})
    monkeypatch.setattr(A, "save_config", lambda cfg: None)
    monkeypatch.setattr(A, "seed_path_confirmed", lambda p: True)
    monkeypatch.setattr(A, "read_seed", lambda p: pytest.fail("seed must not be read when stable is refused"))
    monkeypatch.setattr(A, "_bundle_module", lambda: SimpleNamespace(
        MIN_FROM_DEFAULT="0.8.16",
        prepare_slot_from_bake=lambda d, v: ({}, ["PASS  bake"]),
        read_build_kind=lambda sq: kind,
        read_squash_pubkey=lambda sq: {"key_id": "prod-2026-12"},
        read_squash_json=lambda sq, rel: {"nvidia": nvidia}))


def test_ship_prepare_refuses_stable_when_driver_behind(A, tmp_path, monkeypatch):
    _ship_env(A, tmp_path, monkeypatch, _rec(**BEHIND))
    A.Handler._ship(object(), {"phase": "prepare", "channel": "stable", "version": "0.8.27",
                               "bake_dir": str(tmp_path), "out_dir": str(tmp_path / "out")})
    code, obj = A._sent[-1]
    assert code == 400 and "stable refused" in obj["error"] and "620.92.01" in obj["error"]
    steps = {s["id"]: s["state"] for s in A.progress_snapshot()["steps"]}
    assert steps == {"bake": "done", "kind": "failed", "sign": "pending", "verify": "pending"}
    assert not (tmp_path / "out" / A.DRIVER_SIDECAR).exists()


def test_ship_prepare_lab_warns_but_continues(A, tmp_path, monkeypatch):
    _ship_env(A, tmp_path, monkeypatch, _rec(**BEHIND), kind="lab")
    seen = []
    monkeypatch.setattr(A, "read_seed", lambda p: seen.append(p) or (_ for _ in ()).throw(RuntimeError("stop here")))
    A.Handler._ship(object(), {"phase": "prepare", "channel": "lab", "version": "0.8.27",
                               "bake_dir": str(tmp_path), "out_dir": str(tmp_path / "out")})
    code, obj = A._sent[-1]
    assert seen, "lab prepare must get past the driver check"
    assert any(c.startswith("WARN  NVIDIA driver 620.85.02") and "stable would refuse" in c for c in obj["checks"])


def test_ship_prepare_passes_current_driver_into_checks(A, tmp_path, monkeypatch):
    _ship_env(A, tmp_path, monkeypatch, _rec())
    monkeypatch.setattr(A, "read_seed", lambda p: (_ for _ in ()).throw(RuntimeError("stop here")))
    A.Handler._ship(object(), {"phase": "prepare", "channel": "stable", "version": "0.8.27",
                               "bake_dir": str(tmp_path), "out_dir": str(tmp_path / "out")})
    checks = A._sent[-1][1]["checks"]
    assert "PASS  NVIDIA driver 620.85.02 (CUDA 13.5.1): current production branch" in checks


# --- display -----------------------------------------------------------------------------------

def test_bake_driver_info_reads_in_background(A, tmp_path, monkeypatch):
    iso = tmp_path / "StickLLM-v0.8.27-ab-source.iso"
    iso.write_bytes(b"iso")
    calls = []

    def extract(archive, member, dest):
        calls.append(member)
        dest.mkdir(parents=True, exist_ok=True)
        if member == "live/filesystem.squashfs":
            p = dest / "filesystem.squashfs"
            p.write_bytes(b"sq")
        else:
            p = dest / "build-manifest.json"
            p.write_text(json.dumps({"nvidia": _rec(**BEHIND)}), encoding="utf-8")
        return p

    monkeypatch.setattr(A, "_kind_checker", lambda: SimpleNamespace(_extract=extract))
    assert A.bake_driver_info(str(tmp_path), "0.8.27")["state"] in ("reading", "done")
    for _ in range(100):
        res = A.bake_driver_info(str(tmp_path), "0.8.27")
        if res["state"] == "done":
            break
        time.sleep(0.02)
    assert res["state"] == "done" and res["driver_version"] == "620.85.02" and res["status"] == "behind"
    assert res["stable_ok"] is False and "BEHIND production branch 620.92.01" in res["message"]
    assert calls == ["live/filesystem.squashfs", A.BUILD_MANIFEST_REL]


def test_bake_driver_info_missing(A, tmp_path):
    assert A.bake_driver_info(str(tmp_path), "0.8.27")["state"] == "missing"
    assert A.bake_driver_info("", "0.8.27")["state"] == "missing"
    assert A.bake_driver_info(str(tmp_path), "bad")["state"] == "missing"


def test_driver_payload_for_old_image(A):
    p = A.driver_payload(None)
    assert p["status"] == "missing" and p["stable_ok"] is False
    assert p["message"] == "NVIDIA driver: no record in this image"


def test_read_image_nvidia(A, tmp_path):
    mod = SimpleNamespace(read_squash_json=lambda sq, rel: {"nvidia": _rec()})
    assert A.read_image_nvidia(tmp_path / "x", mod)["driver_version"] == "620.85.02"
    gone = SimpleNamespace(read_squash_json=lambda sq, rel: (_ for _ in ()).throw(FileNotFoundError(rel)))
    assert A.read_image_nvidia(tmp_path / "x", gone) is None
    assert A.read_image_nvidia(tmp_path / "x", SimpleNamespace()) is None


def test_page_wires_driver_banner_and_stable_block():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="driver-banner"' in html
    assert html.index('id="kind-banner"') < html.index('id="driver-banner"')
    assert "/api/driver?dir=" in js and "if (driverBlocked())" in js and "--allow-old-driver" in js
    src = (ROOT / "tools" / "update-admin" / "server.py").read_text(encoding="utf-8")
    assert 'path == "/api/driver"' in src
    assert "stable_kind_problem(bundle_dir, pubkey_file) or stable_driver_problem(bundle_dir, pubkey_file)" in src
