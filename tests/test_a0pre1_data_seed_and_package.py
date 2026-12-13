"""A0PRE1 wiring: Data seed dry-run/stage + Data-side package stage/verify/switch."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import a0_data_package as P  # noqa: E402
import a0_data_seed as S  # noqa: E402
import stickllm_firstboot as F  # noqa: E402


PIN = {
    "image": "agent0ai/agent-zero",
    "version": "v2.15",
    "amd64_digest": "sha256:" + "b" * 64,
    "config_digest": "sha256:" + "a" * 64,
}


def _write_pin(path: Path) -> Path:
    path.write_text(
        "\n".join(f"{k}={v}" for k, v in PIN.items()) + "\n",
        encoding="utf-8",
    )
    return path


def _make_bundle(dir_path: Path, *, extra_bytes: int = 64) -> Path:
    dir_path.mkdir(parents=True, exist_ok=True)
    part = dir_path / "agent-zero.tar.part-000"
    payload = b"A0PRE1-bundle-part" + (b"\x00" * extra_bytes)
    part.write_bytes(payload)
    digest = "sha256:" + hashlib.sha256(payload).hexdigest()
    doc = {
        "format": 1,
        "config_digest": PIN["config_digest"],
        "amd64_digest": PIN["amd64_digest"],
        "parts": [{"name": part.name, "size": len(payload), "sha256": digest}],
    }
    (dir_path / "bundle.json").write_text(json.dumps(doc), encoding="utf-8")
    return dir_path


def _make_seed(dir_path: Path) -> Path:
    overlay = dir_path / "overlay2" / "layer1"
    (overlay / "diff").mkdir(parents=True)
    (overlay / "diff" / "bulk").write_text("seed-layer", encoding="utf-8")
    (dir_path / "image").mkdir(parents=True)
    (dir_path / "image" / "imagedb").mkdir(parents=True)
    (dir_path / "stickllm-docker.json").write_text(
        json.dumps(
            {
                "format": 1,
                "config_digest": PIN["config_digest"],
                "amd64_digest": PIN["amd64_digest"],
                "version": PIN["version"],
            }
        ),
        encoding="utf-8",
    )
    return dir_path


def test_dry_run_stages_bundle_under_5gib(tmp_path):
    pin = _write_pin(tmp_path / "agent-zero.pin")
    bundle = _make_bundle(tmp_path / "bundle")
    data = tmp_path / "data"
    data.mkdir()
    # Put bundle where build-ab-image would extract it.
    dest = data / "stickllm" / "agent-zero"
    dest.mkdir(parents=True)
    for p in bundle.iterdir():
        (dest / p.name).write_bytes(p.read_bytes())
    report = S.stage(
        data_root=data,
        pin_path=pin,
        bundle_dir=dest,
        dry_run=True,
    )
    assert report["ok"] is True
    assert report["form"] == "compressed-bundle"
    assert report["skips_docker_load"] is False
    assert report["bundle"]["bytes"] < S.A0_FLASH_ALLOC_BYTES


def test_stage_writes_preinstalled_marker(tmp_path):
    pin = _write_pin(tmp_path / "agent-zero.pin")
    data = tmp_path / "data"
    bundle = _make_bundle(data / "stickllm" / "agent-zero")
    report = S.stage(data_root=data, pin_path=pin, bundle_dir=bundle, dry_run=False)
    assert report["ok"] is True
    pre = S.read_preinstalled(data)
    assert pre is not None
    assert pre["form"] == "compressed-bundle"
    assert pre["config_digest"] == PIN["config_digest"]
    assert (data / "stickllm" / "agent-zero" / "PREINSTALLED.json").is_file()


def test_stage_data_seed_skips_load_and_fits_budget(tmp_path):
    pin = _write_pin(tmp_path / "agent-zero.pin")
    data = tmp_path / "data"
    seed = _make_seed(tmp_path / "seed-src")
    report = S.stage(
        data_root=data,
        pin_path=pin,
        seed_dir=seed,
        dry_run=False,
    )
    assert report["form"] == "data-seed"
    assert report["skips_docker_load"] is True
    assert report["bundle_staged"] is False
    assert (data / "stickllm" / "a0-seed" / "overlay2").is_dir()
    # PREINSTALLED only — no compressed tar.parts on Data when seed is present.
    az = data / "stickllm" / "agent-zero"
    assert (az / "PREINSTALLED.json").is_file()
    assert not (az / "bundle.json").exists()
    assert list(az.glob("agent-zero.tar.part-*")) == []
    pre = S.read_preinstalled(data)
    assert S.skips_docker_load(pre) is True
    assert pre.get("bundle_staged") is False


def test_stage_expanded_seed_does_not_copy_provided_bundle(tmp_path):
    """Even if a bundle dir is passed, expanded seed path must not stage tar.parts."""
    pin = _write_pin(tmp_path / "agent-zero.pin")
    data = tmp_path / "data"
    bundle = _make_bundle(tmp_path / "bundle-src")
    seed = _make_seed(tmp_path / "seed-src")
    report = S.stage(
        data_root=data,
        pin_path=pin,
        bundle_dir=bundle,
        seed_dir=seed,
        dry_run=False,
    )
    assert report["bundle_staged"] is False
    az = data / "stickllm" / "agent-zero"
    assert list(az.glob("agent-zero.tar.part-*")) == []
    assert not (az / "bundle.json").exists()


def test_oversized_seed_refused(tmp_path, monkeypatch):
    pin = _write_pin(tmp_path / "agent-zero.pin")
    seed = _make_seed(tmp_path / "seed-src")
    # Pretend budget is tiny.
    monkeypatch.setattr(S, "A0_FLASH_ALLOC_BYTES", 10)
    try:
        S.verify_seed_tree(seed, PIN)
        raised = False
    except S.SeedError:
        raised = True
    assert raised is True


def test_seed_exactly_15gib_ok_and_plus_one_byte_fails(tmp_path, monkeypatch):
    """Budget is 15 GiB inclusive; 15 GiB + 1 byte must refuse."""
    seed = _make_seed(tmp_path / "seed-src")
    budget = S.A0_FLASH_ALLOC_BYTES
    assert budget == 16106127360

    def _exact(_dir):
        return budget

    def _plus_one(_dir):
        return budget + 1

    monkeypatch.setattr(S, "seed_tree_bytes", _exact)
    monkeypatch.setattr(S, "seed_tree_manifest_hash", lambda _d: "a" * 64)
    ok = S.verify_seed_tree(seed, PIN)
    assert ok["ok"] is True
    assert ok["bytes"] == budget
    assert ok["manifest_sha256"] == "a" * 64

    monkeypatch.setattr(S, "seed_tree_bytes", _plus_one)
    try:
        S.verify_seed_tree(seed, PIN)
        raised = False
    except S.SeedError as exc:
        raised = True
        assert "15 GiB" in str(exc)
        assert str(budget + 1) in str(exc)
    assert raised is True


def test_seed_tree_bytes_counts_hardlinks_once(tmp_path):
    import os

    seed = _make_seed(tmp_path / "seed-src")
    before = S.seed_tree_bytes(seed)
    target = seed / "overlay2" / "blob.bin"
    target.write_bytes(b"x" * 1000)
    link = seed / "overlay2" / "blob-link.bin"
    try:
        os.link(target, link)
    except OSError:
        # Windows without privilege: skip hardlink proof.
        return
    after = S.seed_tree_bytes(seed)
    assert after == before + 1000  # hardlink not double-counted
    assert link.stat().st_nlink >= 2


def test_package_stage_verify_switch_rollback(tmp_path):
    pin_path = _write_pin(tmp_path / "agent-zero.pin")
    data = tmp_path / "data"
    live = _make_bundle(data / "stickllm" / "agent-zero", extra_bytes=8)
    S.stage(data_root=data, pin_path=pin_path, bundle_dir=live, dry_run=False)

    new_pin = dict(PIN)
    new_pin["config_digest"] = "sha256:" + "c" * 64
    new_pin["amd64_digest"] = "sha256:" + "d" * 64
    new_pin_path = tmp_path / "new.pin"
    new_pin_path.write_text(
        "\n".join(f"{k}={v}" for k, v in new_pin.items()) + "\n", encoding="utf-8"
    )
    src = tmp_path / "new-bundle"
    # Build bundle matching new pin.
    src.mkdir()
    part = src / "agent-zero.tar.part-000"
    payload = b"new-a0-package"
    part.write_bytes(payload)
    digest = "sha256:" + hashlib.sha256(payload).hexdigest()
    (src / "bundle.json").write_text(
        json.dumps(
            {
                "format": 1,
                "config_digest": new_pin["config_digest"],
                "amd64_digest": new_pin["amd64_digest"],
                "parts": [{"name": part.name, "size": len(payload), "sha256": digest}],
            }
        ),
        encoding="utf-8",
    )

    assert P.pin_disagrees(data, new_pin) is True
    staged = P.stage_package(data, new_pin, src, kind="compressed-bundle", dry_run=False)
    assert staged["ok"] is True
    assert staged["vault_touched"] is False
    verified = P.verify_staged(data, new_pin)
    assert verified["ok"] is True
    switched = P.switch_prepare(data, new_pin, dry_run=False)
    assert switched["switched"] is True
    pre = S.read_preinstalled(data)
    assert pre["config_digest"] == new_pin["config_digest"]
    rolled = P.rollback_previous(data, dry_run=False)
    assert rolled["rolled_back"] is True
    pre2 = S.read_preinstalled(data)
    assert pre2["config_digest"] == PIN["config_digest"]


def test_offline_fallback_needs_install_without_staging(tmp_path):
    pin_path = _write_pin(tmp_path / "agent-zero.pin")
    data = tmp_path / "data"
    live = _make_bundle(data / "stickllm" / "agent-zero")
    S.stage(data_root=data, pin_path=pin_path, bundle_dir=live, dry_run=False)
    new_pin = dict(PIN)
    new_pin["config_digest"] = "sha256:" + "e" * 64
    fb = P.offline_fallback(data, new_pin)
    assert fb["action"] == "needs_install"


def test_firstboot_preinstall_gate_when_data_seed(tmp_path):
    data = tmp_path / "data"
    seed = _make_seed(data / "stickllm" / "a0-seed")
    assert seed.is_dir()
    bundle = data / "stickllm" / "agent-zero"
    bundle.mkdir(parents=True)
    (bundle / "PREINSTALLED.json").write_text(
        json.dumps(
            {
                "form": "data-seed",
                "skips_docker_load": True,
                "config_digest": PIN["config_digest"],
            }
        ),
        encoding="utf-8",
    )
    assert F.a0_data_seed_skips_load(data) is True
    man = {"agent_zero_loaded_bytes": 8_601_000_000, "model_copy_bytes": 0}
    gate = F.space_gate(3 * F.GIB, man, data_mnt=data)
    assert gate["ok"] is True
    assert gate["a0_preinstall_skip_load"] is True
    assert gate["required_bytes"] == F.preinstall_gate_required_bytes()
    # Without seed marker, same avail fails the load-sized gate.
    gate2 = F.space_gate(3 * F.GIB, man, data_mnt=tmp_path / "empty")
    assert gate2["ok"] is False
    assert gate2["a0_preinstall_skip_load"] is False


def test_effective_seed_dir_prefers_data_seed(tmp_path, monkeypatch):
    import stickllm_agent as A

    data = tmp_path / "data"
    seed = _make_seed(data / "stickllm" / "a0-seed")
    monkeypatch.setenv("STICKLLM_DATA_MNT", str(data))
    monkeypatch.setattr(A, "DATA_MNT", data)
    monkeypatch.setattr(A, "DATA_A0_SEED", seed)
    monkeypatch.setattr(A, "SEED_DIR", tmp_path / "missing-os-seed")
    monkeypatch.delenv("STICKLLM_A0_SEED_DIR", raising=False)
    monkeypatch.delenv("STICKLLM_A0_DOCKER_DIR", raising=False)
    assert A.effective_seed_dir() == seed
    assert A.seed_ready() is True
    assert A.seed_matches_pin(PIN) is True


def test_build_ab_image_calls_a0_data_seed():
    text = (ROOT / "scripts" / "lib" / "build-ab-image.sh").read_text(encoding="utf-8")
    assert "a0_data_seed.py" in text
    assert "A0_DATA_SEED" in text
    assert "PREINSTALLED.json" in text
    assert "STICKLLM_A0_SEED=1" not in text
