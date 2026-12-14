"""ISS-302 / KIND1 + ISS-299 / SHIPPROG1: Update Admin shows the build kind, refuses stable
for anything but a release build on every path, and reports per-step progress."""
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


@pytest.fixture()
def A(monkeypatch):
    spec = importlib.util.spec_from_file_location("update_admin_kind", ROOT / "tools" / "update-admin" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sent: list[tuple[int, dict]] = []
    monkeypatch.setattr(mod, "json_response", lambda _h, code, obj: sent.append((code, obj)))
    mod._sent = sent
    return mod


def _bundle(tmp_path: Path, sha="a" * 64) -> tuple[Path, Path]:
    b = tmp_path / "bundle"
    b.mkdir()
    (b / "manifest.json").write_text("{}", encoding="utf-8")
    pub = b / "signing-pubkey.json"
    pub.write_text('{"key_id": "prod-2026-12"}', encoding="utf-8")
    return b, pub


def _fake_verify(A, monkeypatch, sha="a" * 64):
    monkeypatch.setattr(A.updater, "load_pubkey", lambda p: b"k")
    monkeypatch.setattr(A.updater, "verify_manifest", lambda doc, pub: {"os_image_sha256": sha, "version": "0.8.26"})


# --- stable guard at publish (also behind /api/ship commit) ---

def test_stable_publish_refused_without_kind_record(A, tmp_path, monkeypatch):
    b, pub = _bundle(tmp_path)
    _fake_verify(A, monkeypatch)
    assert "no build-kind record" in A.stable_kind_problem(b, pub)
    A.Handler._publish(object(), {"channel": "stable", "confirm_stable": "PUBLISH-STABLE",
                                  "bundle_dir": str(b), "pubkey_file": str(pub), "dry_run": True})
    code, obj = A._sent[-1]
    assert code == 400 and obj["error"].startswith("NOT PUBLISHED") and "build-kind" in obj["error"]


def test_stable_publish_refused_for_lab_record(A, tmp_path, monkeypatch):
    b, pub = _bundle(tmp_path)
    _fake_verify(A, monkeypatch)
    A.write_kind_sidecar(b, "lab", "0.8.26", "a" * 64)
    assert A.stable_kind_problem(b, pub) == "this is a 'lab' build; only release builds go to stable"
    A.Handler._publish(object(), {"channel": "stable", "confirm_stable": "PUBLISH-STABLE",
                                  "bundle_dir": str(b), "pubkey_file": str(pub), "dry_run": True})
    assert A._sent[-1][0] == 400 and "only release builds go to stable" in A._sent[-1][1]["error"]


def test_release_record_must_belong_to_this_tar(A, tmp_path, monkeypatch):
    b, pub = _bundle(tmp_path)
    _fake_verify(A, monkeypatch, sha="b" * 64)
    A.write_kind_sidecar(b, "release", "0.8.26", "a" * 64)
    assert "different update file" in A.stable_kind_problem(b, pub)
    _fake_verify(A, monkeypatch, sha="a" * 64)
    assert A.stable_kind_problem(b, pub) == ""


def test_lab_publish_does_not_need_a_kind_record(A, tmp_path, monkeypatch):
    b, pub = _bundle(tmp_path)
    called = []
    monkeypatch.setattr(A, "stable_kind_problem", lambda *a: called.append(a) or "x")
    A.Handler._publish(object(), {"channel": "lab", "bundle_dir": str(b), "pubkey_file": str(pub), "dry_run": True})
    assert called == []
    assert "build-kind" not in json.dumps(A._sent[-1][1])


# --- stable guard at legacy /api/sign ---

def _sign_env(A, tmp_path, monkeypatch, kind=None):
    seed = tmp_path / "seed.bin"
    seed.write_bytes(b"\0" * 32)
    monkeypatch.setattr(A, "load_config", lambda: {"seed_path": str(seed)})
    monkeypatch.setattr(A, "seed_path_confirmed", lambda p: True)
    monkeypatch.setattr(A, "read_seed", lambda p: pytest.fail("seed must not be read when stable is refused"))
    if kind is not None:
        monkeypatch.setattr(A, "_bundle_module", lambda: SimpleNamespace(read_build_kind=lambda sq: kind,
                                                                          MIN_FROM_DEFAULT="0.8.16"))
    else:
        monkeypatch.setattr(A, "_bundle_module", lambda: SimpleNamespace(MIN_FROM_DEFAULT="0.8.16"))
    return seed


def test_legacy_sign_refuses_stable_from_old_tar(A, tmp_path, monkeypatch):
    _sign_env(A, tmp_path, monkeypatch)
    tar = tmp_path / "StickLLM-os-0.8.26.tar"
    tar.write_bytes(b"x")
    A.Handler._sign(object(), {"channel": "stable", "version": "0.8.26", "existing_tar": str(tar)})
    code, obj = A._sent[-1]
    assert code == 400 and "release bake" in obj["error"]


def test_legacy_sign_refuses_stable_for_lab_slot(A, tmp_path, monkeypatch):
    _sign_env(A, tmp_path, monkeypatch, kind="lab")
    slot = tmp_path / "slot"
    (slot / "live").mkdir(parents=True)
    A.Handler._sign(object(), {"channel": "stable", "version": "0.8.26", "slot_dir": str(slot)})
    code, obj = A._sent[-1]
    assert code == 400 and obj["error"] == "this is a 'lab' build; only release builds go to stable"


# --- existing prepare guard kept (ship) + progress shows where it stopped ---

def test_ship_prepare_still_refuses_lab_for_stable(A, tmp_path, monkeypatch):
    seed = tmp_path / "seed.bin"
    seed.write_bytes(b"\0" * 32)
    token = tmp_path / "token.txt"
    token.write_text("t", encoding="utf-8")
    monkeypatch.setattr(A, "DEFAULT_TOKEN", token)
    monkeypatch.setattr(A, "fetch_manifest", lambda ch: {"ok": True, "version": "0.8.18"})
    monkeypatch.setattr(A, "load_config", lambda: {"seed_path": str(seed)})
    monkeypatch.setattr(A, "save_config", lambda cfg: None)
    monkeypatch.setattr(A, "seed_path_confirmed", lambda p: True)
    monkeypatch.setattr(A, "read_seed", lambda p: pytest.fail("seed must not be read for a lab build on stable"))
    monkeypatch.setattr(A, "_bundle_module", lambda: SimpleNamespace(
        MIN_FROM_DEFAULT="0.8.16",
        prepare_slot_from_bake=lambda d, v: ({}, ["PASS  bake"]),
        read_build_kind=lambda sq: "lab"))
    A.Handler._ship(object(), {"phase": "prepare", "channel": "stable", "version": "0.8.26",
                               "bake_dir": str(tmp_path), "out_dir": str(tmp_path / "out")})
    code, obj = A._sent[-1]
    assert code == 400 and "only release builds go to stable" in obj["error"]
    steps = {s["id"]: s["state"] for s in A.progress_snapshot()["steps"]}
    assert steps == {"bake": "done", "kind": "failed", "sign": "pending", "verify": "pending"}
    assert not (tmp_path / "out" / A.KIND_SIDECAR).exists()


def test_guard_text_unchanged_in_prepare():
    src = (ROOT / "tools" / "update-admin" / "server.py").read_text(encoding="utf-8")
    assert 'if channel == "stable" and kind != "release":\n                    raise ValueError(f"this is a \'{kind}\' build; only release builds go to stable")' in src


# --- build kind display ---

def test_bake_build_kind_reads_in_background_and_caches(A, tmp_path, monkeypatch):
    iso = tmp_path / "StickLLM-v0.8.26-ab-source.iso"
    iso.write_bytes(b"iso")
    calls = []

    def read_iso(path, tmp_dir=None):
        calls.append(path)
        return "release\n", True

    monkeypatch.setattr(A, "_kind_checker", lambda: SimpleNamespace(read_iso=read_iso))
    assert A.bake_build_kind(str(tmp_path), "0.8.26")["state"] in ("reading", "done")
    for _ in range(100):
        res = A.bake_build_kind(str(tmp_path), "0.8.26")
        if res["state"] == "done":
            break
        time.sleep(0.02)
    assert res == {"state": "done", "kind": "release", "release_marker": True,
                   "message": "Build kind: release (can go to stable)"}
    assert len(calls) == 1


def test_bake_build_kind_missing_and_messages(A, tmp_path):
    assert A.bake_build_kind(str(tmp_path), "0.8.26")["state"] == "missing"
    assert A.bake_build_kind("", "0.8.26")["state"] == "missing"
    assert A.bake_build_kind(str(tmp_path), "bad")["state"] == "missing"
    assert "lab channel only" in A.kind_message("lab")
    assert "stable refuses" in A.kind_message("")


# --- SHIPPROG1 progress ---

def test_progress_client_reports_bytes_and_steps(A):
    class Inner:
        def put_file(self, key, path, ct, cache, progress=None):
            for done in (50, 100):
                progress(done, 100)

        def put_object(self, key, data, *a, **k):
            pass

        def head_object(self, key):
            return None

    seen = []
    A.progress_start("commit", A.COMMIT_STEPS)
    c = A.ProgressClient(Inner())
    c.put_file("k", "p", "ct", "cache", progress=lambda d, t: seen.append(d))
    assert seen == [50, 100]
    snap = A.progress_snapshot()
    assert snap["bytes_done"] == 100 and snap["bytes_total"] == 100
    assert [s["state"] for s in snap["steps"]] == ["done", "pending", "pending"]
    c.put_object("m", b"{}")
    assert c.head_object("x") is None
    A.progress_step("verify_host", "running")
    mid = A.progress_snapshot()
    assert 60 < mid["percent"] < 100
    A.progress_end(True)
    assert all(s["state"] == "done" for s in A.progress_snapshot()["steps"])


def test_progress_percent_counts_upload_bytes(A):
    A.progress_start("commit", A.COMMIT_STEPS)
    A.progress_step("upload_tar", "running")
    A.progress_bytes(25, 100)
    assert A.progress_snapshot()["percent"] == pytest.approx(100 * 0.25 / 3, abs=0.1)


def test_page_wires_kind_banner_stable_block_and_progress():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="kind-banner"' in html and 'id="ship-progress"' in html and "<progress" in html
    assert "/api/build-kind?dir=" in js and "/api/progress" in js
    assert "if (stableBlocked())" in js and "only release builds go to stable" in js
    assert js.count("withProgress(") >= 3
    src = (ROOT / "tools" / "update-admin" / "server.py").read_text(encoding="utf-8")
    assert 'path == "/api/build-kind"' in src and 'path == "/api/progress"' in src
