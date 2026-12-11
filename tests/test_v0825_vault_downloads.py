"""v0.8.25 item 25: download / import / move models into a vault.

- Destination picker: clear models folder (default) or an unlocked vault.
- Vault downloads land as <file>.partial inside the vault and are renamed
  there: no RAM stage, no USB mirror, no clear-text copy on the host.
- Locked vault: clear refusal. Too small: refusal with a grow offer.
- Import (copy) / Move (MOVE-MODEL) of a GGUF: SHA-256 checked, no leftovers.
"""

from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_v0825_multi_vault import OLD, FakeRunner, sv  # noqa: E402


def _control():
    ld = importlib.machinery.SourceFileLoader(
        "stickllm_control_v0825dl", str(ROOT / "overlay/usr/local/bin/stickllm-control")
    )
    spec = importlib.util.spec_from_loader(ld.name, ld)
    mod = importlib.util.module_from_spec(spec)
    ld.exec_module(mod)
    return mod


@pytest.fixture()
def vaults(tmp_path):
    meta = tmp_path / "meta"
    meta.mkdir()
    host = tmp_path / "ssd"
    host.mkdir()
    pblob = host / "stickllm-vault.img"
    with open(pblob, "wb") as fh:
        fh.truncate(64 << 20)
    (meta / "container").write_text(str(pblob) + "\n")
    runner = FakeRunner(tmp_path)
    runner.luks(str(pblob), OLD)
    cfg = sv.Config(meta_dir=meta, vaults_root=tmp_path / "vaults", primary_mount=tmp_path / "primary-mnt",
                    owner_user="no-such-user-stickllm")
    vs = sv.Vaults(cfg, runner)
    res = vs.add(str(tmp_path / "big"), 1, "Big", "models", "ADD-VAULT", OLD)
    (tmp_path / "vaults" / res["vault"]["id"] / "models").mkdir(parents=True, exist_ok=True)
    return vs, runner, res["vault"]["id"], tmp_path


def test_download_target_unlocked_locked_and_full(vaults, monkeypatch):
    vs, runner, vid, tmp = vaults
    ctl = _control()
    monkeypatch.setattr(ctl, "_vaults_obj", lambda: vs)
    dest, refusal = ctl.download_vault_target(vid, 1 << 20)
    assert refusal is None and dest == tmp / "vaults" / vid / "models"

    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 3 * 1024**3)
    dest, refusal = ctl.download_vault_target(vid, 5 * 1024**3)
    assert dest is None and refusal["error"] == "vault_full"
    assert refusal["grow_offer"] == {"id": vid, "need_gb": 3}

    vs.lock_extras()
    runner.mounts.clear()
    dest, refusal = ctl.download_vault_target(vid, 1 << 20)
    assert dest is None and refusal["error"] == "vault_locked"
    assert "locked" in refusal["message"] and "Unlock" in refusal["message"]


def test_vault_download_job_skips_ram_stage_and_mirror(vaults, monkeypatch):
    vs, runner, vid, tmp = vaults
    ctl = _control()
    monkeypatch.setattr(ctl, "_vaults_obj", lambda: vs)
    monkeypatch.setattr(ctl, "RUN", tmp / "run")
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: tmp / "clear-models")
    monkeypatch.setattr(ctl, "_catalog_sha_index", lambda: {})
    job = ctl._build_download_job({
        "repo": "org/model", "file": "m.gguf", "bytes": 1 << 20, "vault": vid, "accept_unverified": True,
    })
    assert job["ok"], job
    assert job["dest"] == str(tmp / "vaults" / vid / "models") and job["vault"] == vid

    ram = tmp / "ramstage"

    class Stage:
        def can_land_download(self, need):
            return True, ram, "fits in RAM"

        def acquire_ram_busy(self, *a, **k):
            raise AssertionError("vault download must not take the RAM stage")

        def start_async_usb_drain(self, *a, **k):
            raise AssertionError("vault download must not mirror")

    seen = {}
    monkeypatch.setattr(ctl, "_stage_mod", lambda: Stage())
    monkeypatch.setattr(ctl, "_sync_ram_stage_prefs_from_vault", lambda: None)
    monkeypatch.setattr(ctl, "write_download_sidecar", lambda j: seen.setdefault("side", dict(j)))
    monkeypatch.setattr(ctl, "read_hf_token", lambda: "")

    class P:
        def __init__(self, cmd, **kw):
            seen["cmd"], seen["env"] = cmd, kw.get("env") or {}

    monkeypatch.setattr(ctl.subprocess, "Popen", P)
    ctl._start_download_job(job)
    vault_models = str(tmp / "vaults" / vid / "models")
    assert job["land"] == "vault"
    i = seen["cmd"].index("--dest")
    assert seen["cmd"][i + 1] == vault_models
    assert seen["env"]["STICKLLM_MODELS_DIR"] == vault_models
    assert "STICKLLM_DOWNLOAD_MIRROR" not in seen["env"]
    assert seen["side"]["dest"] == vault_models


def test_downloader_writes_partial_inside_dest_then_renames():
    src = (ROOT / "overlay/usr/local/bin/stickllm-download-model").read_text(encoding="utf-8")
    assert 'TMP="${DEST}.partial"' in src
    assert "/var/lib/stickllm/*" in src.split("case \"$DEST_OVERRIDE\" in", 1)[1].split("esac", 1)[0]


def test_import_and_move_into_vault_verified_no_leftovers(vaults, tmp_path):
    vs, runner, vid, tmp = vaults
    usb = tmp / "usb"
    usb.mkdir()
    a = usb / "a.gguf"
    a.write_bytes(b"GGUF" + bytes(range(256)) * 4096)
    res = vs.place_model(str(a), vid, "import")
    dest = tmp / "vaults" / vid / "models" / "a.gguf"
    assert res["ok"] and dest.read_bytes() == a.read_bytes() and a.exists()
    assert res["sha256"] == hashlib.sha256(a.read_bytes()).hexdigest()
    assert not list(dest.parent.glob("*.partial"))

    b = usb / "b.gguf"
    b.write_bytes(b"GGUF-b" * 1000)
    with pytest.raises(sv.VaultError, match="MOVE-MODEL"):
        vs.place_model(str(b), vid, "move", "yes")
    res = vs.place_model(str(b), vid, "move", "MOVE-MODEL")
    assert res["ok"] and not b.exists()
    assert (dest.parent / "b.gguf.sha256").read_text().startswith(res["sha256"])

    c = usb / "c.gguf"
    c.write_bytes(b"GGUF-c" * 1000)
    real_replace = sv.os.replace

    def broken_replace(s, d):
        raise OSError("disk went away")

    sv.os.replace = broken_replace
    try:
        with pytest.raises(OSError):
            vs.place_model(str(c), vid, "move", "MOVE-MODEL")
    finally:
        sv.os.replace = real_replace
    assert c.exists(), "source kept when the copy did not complete"
    assert not list(dest.parent.glob("*.partial")) and not (dest.parent / "c.gguf").exists()

    vs.lock_extras()
    runner.mounts.clear()
    with pytest.raises(sv.VaultError, match="locked"):
        vs.place_model(str(c), vid, "import")


def test_move_model_no_longer_copies_back_to_host():
    src = (ROOT / "overlay/usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
    body = src.split("cmd_move_model() {", 1)[1].split("\n}\n", 1)[0]
    assert 'cp -f "$dest" "$host_models/$base"' not in body


def test_list_movable_includes_ssd_and_usb_models(tmp_path, monkeypatch):
    ctl = _control()
    ssd = tmp_path / "ssd-models"
    usb = tmp_path / "data" / "models"
    for d in (ssd, usb):
        d.mkdir(parents=True)
    (ssd / "big.gguf").write_bytes(b"x" * 2_000_000)
    (usb / "small.gguf").write_bytes(b"x" * 2_000_000)
    (ssd / "tiny.gguf").write_bytes(b"x" * 10)
    monkeypatch.setattr(ctl, "model_dirs", lambda: [ssd, usb, Path("/var/lib/stickllm/vault/models")])
    monkeypatch.setattr(ctl, "MNT", tmp_path / "data")
    items = ctl.host_movable_models({str(usb / "small.gguf")})
    assert [(i["name"], i["source"]) for i in items] == [("big.gguf", "ssd")]


def test_ui_has_destination_picker_and_import():
    for rel in ("ui/app.js", "overlay/opt/stickllm/ui/app.js"):
        js = (ROOT / rel).read_text(encoding="utf-8")
        assert "dlVaultPick" in js and "model_import" in js and "vault_full" in js
