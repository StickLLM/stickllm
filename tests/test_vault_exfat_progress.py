"""ISS-112 / VT2: target FS detection, 4-8 GiB exFAT initial size, and live vault creation progress."""
import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "overlay/usr/local/bin/stickllm-vault"
CTL = ROOT / "overlay/usr/local/bin/stickllm-control"
APP = ROOT / "ui/app.js"
OV_APP = ROOT / "overlay/opt/stickllm/ui/app.js"
CSS = ROOT / "ui/style.css"
OV_CSS = ROOT / "overlay/opt/stickllm/ui/style.css"


def _load_control(name="stickllm_control_iss112"):
    if "fcntl" not in sys.modules:
        fake = types.ModuleType("fcntl")
        fake.LOCK_EX = 2
        fake.LOCK_NB = 4
        fake.LOCK_UN = 8
        fake.flock = lambda *a, **k: None
        sys.modules["fcntl"] = fake
    loader = importlib.machinery.SourceFileLoader(name, str(CTL))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_vault_script_detects_fs_caps_exfat_and_uses_fast_mkfs():
    src = VAULT.read_text(encoding="utf-8")
    assert 'NONSPARSE_DEFAULT_GB="${STICKLLM_VAULT_NONSPARSE_GB:-4}"' in src
    assert 'NONSPARSE_MAX_INITIAL_GB="${STICKLLM_VAULT_NONSPARSE_MAX_GB:-8}"' in src
    assert "FAT32_MAX_GB=3" in src
    assert "fstype_for_path()" in src
    assert "dir_supports_sparse()" in src
    assert "write_setup_progress()" in src

    setup = src.split("cmd_setup()", 1)[1].split("cmd_grow()", 1)[0]
    assert 'echo "TARGET_FSTYPE:' in setup
    assert 'echo "TARGET_SPARSE:' in setup
    assert "mkfs.ext4 -F -E nodiscard,lazy_itable_init=1,lazy_journal_init=1 -L STICKVAULT" in setup
    # Do not promise vault expansion in non-sparse creation copy.
    assert "grow later" not in setup.lower()
    # Emit structured stages throughout setup.
    for stage in ('"preparing"', '"encrypting"', '"keys"', '"formatting"', '"mounting"', '"syncing"', '"done"'):
        assert stage in setup
    # Clean up mapper + blob if mkfs.ext4 fails so retries are not wedged.
    assert "mkfs.ext4 failed on mapper (blob file removed)" in setup

    grow = src.split("cmd_grow()", 1)[1].split("vault_target()", 1)[0]
    assert "4294967295" in grow


def test_control_fstype_and_live_progress_percent(tmp_path, monkeypatch):
    ctl = _load_control("stickllm_control_iss112_prog")
    assert ctl._fstype_is_sparse("exfat") is False
    assert ctl._fstype_is_sparse("vfat") is False
    assert ctl._fstype_is_sparse("fuse.exfat") is False
    assert ctl._fstype_is_sparse("ext4") is True
    assert ctl._fstype_is_sparse("xfs") is True
    assert ctl._fstype_is_sparse("ntfs3") is True

    prog_file = tmp_path / "vault-setup-progress.json"
    now = int(time.time())
    four_gib = 4 * (1024**3)
    prog_file.write_text(
        json.dumps(
            {
                "active": True,
                "stage": "formatting",
                "stage_label": "Formatting encrypted vault (4 GiB)",
                "error": "",
                "size_gb": 4,
                "size_bytes": four_gib,
                "fstype": "exfat",
                "sparse": False,
                "disk": "sda",
                "format_start_sectors": 1000,
                "started_at": now - 30,
                "updated_at": now,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(ctl, "VAULT_SETUP_PROGRESS_FILE", prog_file)
    # Half of 4 GiB = 2 GiB = 4,194,304 sectors of 512 B.
    half_sectors = (2 * (1024**3)) // 512
    monkeypatch.setattr(ctl, "_read_disk_write_sectors", lambda disk: 1000 + half_sectors if disk == "sda" else None)

    out = ctl._vault_setup_progress()
    assert out["active"] is True
    assert out["stage"] == "formatting"
    assert out["size_gb"] == 4
    assert out["fstype"] == "exfat"
    assert out["sparse"] is False
    assert out["written_bytes"] == 2 * (1024**3)
    # 50% of formatting maps onto 15% + 0.5 * 81% = 55.5%.
    assert 54.0 <= out["percent"] <= 57.0
    assert out["elapsed_sec"] >= 29


def test_setup_status_nonblocking_while_vault_creating(tmp_path, monkeypatch):
    ctl = _load_control("stickllm_control_iss112_nonblock")
    prog_file = tmp_path / "vault-setup-progress.json"
    vault_json = tmp_path / "vault.json"
    now = int(time.time())
    prog_file.write_text(
        json.dumps(
            {
                "active": True,
                "stage": "encrypting",
                "stage_label": "Encrypting vault header",
                "size_gb": 4,
                "size_bytes": 4 * (1024**3),
                "fstype": "exfat",
                "sparse": False,
                "started_at": now - 5,
                "updated_at": now,
            }
        ),
        encoding="utf-8",
    )
    vault_json.write_text(json.dumps({"status": "mapper-open", "mounted": False}), encoding="utf-8")
    monkeypatch.setattr(ctl, "RUN", tmp_path)
    monkeypatch.setattr(ctl, "VAULT_SETUP_PROGRESS_FILE", prog_file)
    monkeypatch.setattr(ctl, "SETUP_FILE", tmp_path / "missing-setup.json")
    monkeypatch.setattr(ctl, "VAULT_LOCATION_FILE", tmp_path / "missing-loc.json")
    monkeypatch.setattr(ctl, "MNT", tmp_path / "data")
    monkeypatch.setattr(ctl, "_data_mounted", lambda: False)

    def _forbid_subprocess(*_a, **_k):
        raise AssertionError("setup_status must not call _vault_status_cached while setup is active")

    monkeypatch.setattr(ctl, "_vault_status_cached", _forbid_subprocess)
    st = ctl.setup_status()
    assert st["ok"] is True
    assert st["vault_unlocked"] is False
    assert st["vault_setup_progress"]["active"] is True
    assert st["vault_setup_progress"]["stage"] == "encrypting"
    assert st["vault_setup_progress"]["size_gb"] == 4


def test_ui_suggest_vault_size_and_overlay_mirror():
    assert APP.read_bytes() == OV_APP.read_bytes(), "overlay/opt/stickllm/ui/app.js out of sync"
    assert CSS.read_bytes() == OV_CSS.read_bytes(), "overlay/opt/stickllm/ui/style.css out of sync"
    src = APP.read_text(encoding="utf-8")
    assert "VAULT_NONSPARSE_DEFAULT_GIB = 4" in src
    assert "VAULT_NONSPARSE_MAX_GIB = 8" in src
    assert "wizSizeWrap" in src
    assert "vaultBusyBar" in src
    assert "vault_fs_info" in src
    assert "vault_setup_progress" in src
    assert "for (let i = 0; i < 900 && !createSettled; i++)" in src

    assert "function stickVaultDefaultGiB" in src
    assert "stick_capacity_gb" in (ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control").read_text(
        encoding="utf-8", errors="replace"
    )

    # Execute the exact JS helper via node to verify all sizing rules.
    block = src.split("const VAULT_DEFAULT_GIB = 32;", 1)[1].split("function applySuggestedVaultSize", 1)[0]
    js = (
        "const VAULT_DEFAULT_GIB = 32;\n"
        + block
        + """
const assert = require('assert');
assert.strictEqual(suggestVaultSizeGiB(100, 32, { fstype: 'exfat', sparse: false }), 4);
assert.strictEqual(suggestVaultSizeGiB(100, 8, { fstype: 'exfat', sparse: false, explicit: true }), 8);
assert.strictEqual(suggestVaultSizeGiB(100, 32, { fstype: 'exfat', sparse: false, explicit: true }), 8);
assert.strictEqual(suggestVaultSizeGiB(100, 32, { fstype: 'vfat', sparse: false }), 3);
assert.strictEqual(suggestVaultSizeGiB(100, 32, { fstype: 'ext4', sparse: true }), 32);
assert.strictEqual(suggestVaultSizeGiB(10, 32, { fstype: 'ext4', sparse: true }), 9);
assert.strictEqual(suggestVaultSizeGiB(1.5, 32, { fstype: 'exfat', sparse: false }), 0);
// VS3 capacity-aware stick DATA defaults (picker stays 8/16/32)
assert.strictEqual(stickVaultDefaultGiB(16), 8);
assert.strictEqual(stickVaultDefaultGiB(32), 8);
assert.strictEqual(stickVaultDefaultGiB(58), 16);
assert.strictEqual(stickVaultDefaultGiB(64), 16);
assert.strictEqual(stickVaultDefaultGiB(116), 32);
assert.strictEqual(stickVaultDefaultGiB(128), 32);
assert.strictEqual(stickVaultDefaultGiB(NaN), 8);
assert.strictEqual(stickCapacityGiBFromDrive({ stick_capacity_gb: 116.1, total_gb: 90 }), 116.1);
assert.strictEqual(stickCapacityGiBFromDrive({ total_gb: 90 }), 90);
assert.strictEqual(suggestVaultSizeGiB(100, stickVaultDefaultGiB(116), { fstype: 'ext4', sparse: true, explicit: true }), 32);
console.log('JS_SIZE_OK');
"""
    )
    res = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
    assert "JS_SIZE_OK" in res.stdout
