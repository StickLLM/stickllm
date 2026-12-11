"""VKEY2 (ISS-314) against real LUKS2 headers on throwaway image files.

Linux, root and cryptsetup only (e.g. WSL). Every image is a sparse file under
pytest's tmp_path; the item-33 HybridRunner asserts every path stays inside it
and never names /dev/sd*, /dev/nvme* or /dev/loop*. The "USB settings
partition" is an image file too. Real cryptsetup does luksAddKey, luksKillSlot,
luksDump and test-passphrase; device-mapper open and mount are stood in for.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fcntl", reason="stickllm_vaults is Linux-only (fcntl)")

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("item33_real_for_vkey2",
                                               ROOT / "tests/test_vault_recovery_real_luks.py")
rl = importlib.util.module_from_spec(_spec)
sys.modules["item33_real_for_vkey2"] = rl
_spec.loader.exec_module(rl)
sv = rl.sv
OLD, NEW, PHRASE, R = rl.OLD, rl.NEW, rl.PHRASE, rl.R
RS = hashlib.sha256((PHRASE + "\n").encode()).hexdigest()
opens, nslots, header_sha, make_luks, add_key = rl.opens, rl.nslots, rl.header_sha, rl.make_luks, rl.add_key

pytestmark = rl.pytestmark


class Crash(Exception):
    pass


class Runner(rl.HybridRunner):
    def __init__(self, tmp: Path, settings: Path):
        super().__init__(tmp)
        self.settings = str(settings)
        self.fail_kill_once: str | None = None
        self.crash_after_kill: str | None = None

    def run(self, argv, *, input=None, keyfile=None, env=None, timeout=600):
        a = list(argv)
        if Path(a[0]).name == "stickllm-usb-settings" and a[1] == "part":
            self.calls.append(a)
            return 0, self.settings + "\n", ""
        if Path(a[0]).name == "cryptsetup" and a[1] == "luksKillSlot":
            dev = a[-2]
            if self.fail_kill_once == dev:
                self.fail_kill_once = None
                self.calls.append(a)
                return 1, "", "simulated write failure"
            res = super().run(argv, input=input, keyfile=keyfile, env=env, timeout=timeout)
            if self.crash_after_kill == dev and res[0] == 0:
                self.crash_after_kill = None
                raise Crash("power cut after a kill")
            return res
        return super().run(argv, input=input, keyfile=keyfile, env=env, timeout=timeout)


def opens_file(dev: str, path: Path) -> bool:
    p = subprocess.run(["cryptsetup", "open", "--test-passphrase", "--key-file", str(path), dev],
                       capture_output=True, text=True)
    return p.returncode == 0


def put_key(dev: str, auth: str, key: str, tmp: Path) -> None:
    f = tmp / ".k"
    f.write_text(key)
    add_key(dev, auth, f)
    f.unlink()


@pytest.fixture()
def env(tmp_path):
    meta = tmp_path / "meta"
    meta.mkdir()
    (tmp_path / "primary-mnt").mkdir()
    (tmp_path / "ssd").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    keyfile = data / "vault.key"
    keyfile.write_bytes(os.urandom(64))
    # Main vault and USB settings as a pre-v0.8.27 stick leaves them.
    pblob = tmp_path / "ssd" / "stickllm-vault.img"
    make_luks(pblob, OLD)
    add_key(str(pblob), OLD, keyfile)
    put_key(str(pblob), OLD, R, tmp_path)
    settings = tmp_path / "usb-settings.img"
    make_luks(settings, OLD, size_mib=24)
    add_key(str(settings), OLD, keyfile)
    put_key(str(settings), OLD, RS, tmp_path)
    (meta / "recovery.sha256").write_text(RS + "\n")
    (meta / "container").write_text(str(pblob) + "\n")
    runner = Runner(tmp_path, settings)
    cfg = sv.Config(meta_dir=meta, vaults_root=tmp_path / "vaults",
                    primary_mount=tmp_path / "primary-mnt",
                    vault_bin="/usr/local/bin/stickllm-vault",
                    settings_bin="/usr/local/bin/stickllm-usb-settings",
                    owner_user="no-such-user-stickllm", keyfile_paths=(str(keyfile),))
    vs = sv.Vaults(cfg, runner, now=lambda: 1_700_000_000)
    runner.mounts.add(str(tmp_path / "primary-mnt"))
    vs.write_escrow(R, [])
    extra = vs.add(str(tmp_path / "x"), 1, "x", "models", "ADD-VAULT", OLD)["vault"]["blob"]
    return vs, runner, tmp_path, pblob, settings, extra, keyfile


def devs(env):
    _, _, _, pblob, settings, extra, _ = env
    return [str(pblob), str(settings), extra]


def headers(env) -> dict:
    return {d: header_sha(d) for d in devs(env)}


def ways_in(env) -> dict:
    """Which keys open each volume (passcode, phrase forms, the key file)."""
    vs, _, _, _, _, _, keyfile = env
    return {d: (opens(d, OLD), opens(d, R), opens(d, RS), opens_file(d, keyfile), nslots(d))
            for d in devs(env)}


def test_real_dry_run_changes_no_header_then_secure_removes_only_the_weak_slots(env):
    vs, runner, tmp, pblob, settings, extra, keyfile = env
    before = headers(env)
    dry = vs.secure_keys(OLD, dry_run=True)
    assert dry["ok"] and not dry["already_secured"]
    assert headers(env) == before, "the check writes no header"
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] and res["secured"] and res["warnings"] == []
    for d in devs(env):
        assert opens(d, OLD) and opens(d, R), d
        assert not opens(d, RS) and not opens_file(d, keyfile), d
        assert nslots(d) == 2, d
    assert header_sha(extra) == before[extra], "a vault without weak slots is not rewritten"
    assert not keyfile.exists() and not (tmp / "meta/recovery.sha256").exists()
    assert vs.verify_keys(OLD, PHRASE)["ok"]


def test_real_wrong_passcode_leaves_every_header_byte_identical(env):
    vs, runner, tmp, pblob, settings, extra, keyfile = env
    before = headers(env)
    with pytest.raises(sv.VaultError, match="passcode does not open"):
        vs.secure_keys("wrong wrong 1", dry_run=True)
    vs.secure_keys(OLD, dry_run=True)
    with pytest.raises(sv.VaultError, match="passcode does not open"):
        vs.secure_keys("wrong wrong 1", "SECURE-KEYS")
    assert headers(env) == before
    assert keyfile.is_file() and (tmp / "meta/recovery.sha256").is_file()


def test_real_already_secured_rewrites_nothing(env):
    vs, runner, tmp, pblob, settings, extra, keyfile = env
    vs.secure_keys(OLD, dry_run=True)
    vs.secure_keys(OLD, "SECURE-KEYS")
    before = headers(env)
    assert vs.secure_keys(OLD, dry_run=True)["already_secured"]
    assert vs.secure_keys(OLD, "SECURE-KEYS")["already_secured"]
    assert headers(env) == before


def test_real_rollback_puts_every_key_back(env):
    vs, runner, tmp, pblob, settings, extra, keyfile = env
    before = ways_in(env)
    assert before[str(pblob)] == (True, True, False, True, 3)
    assert before[str(settings)] == (True, False, True, True, 3)
    vs.secure_keys(OLD, dry_run=True)
    # The main vault's key-file slot is killed first; then a settings kill fails.
    runner.fail_kill_once = str(settings)
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] is False and res["rolled_back"] and "rollback_failed" not in res
    assert ways_in(env) == before, "same keys open the same volumes, same slot count"
    assert keyfile.is_file() and (tmp / "meta/recovery.sha256").is_file()


def test_real_interrupted_run_never_locks_out_and_resumes(env):
    vs, runner, tmp, pblob, settings, extra, keyfile = env
    vs.secure_keys(OLD, dry_run=True)
    runner.crash_after_kill = str(pblob)
    with pytest.raises(Crash):
        vs.secure_keys(OLD, "SECURE-KEYS")
    for d in devs(env):
        assert opens(d, OLD) and opens(d, R), d
    assert not opens_file(str(pblob), keyfile) and opens_file(str(settings), keyfile)
    assert keyfile.is_file()
    dry = vs.secure_keys(OLD, dry_run=True)
    by = {v["name"]: v for v in dry["volumes"]}
    assert by["primary"]["remove_slots"] == [] and len(by["usb-settings"]["remove_slots"]) == 2
    assert not by["usb-settings"]["add_phrase"], "phrase slot from the first run is reused"
    assert vs.secure_keys(OLD, "SECURE-KEYS")["secured"]
    for d in devs(env):
        assert opens(d, OLD) and opens(d, R) and not opens(d, RS) and not opens_file(d, keyfile), d
        assert nslots(d) == 2, d
    assert not keyfile.exists()


def test_real_recover_with_the_phrase_after_securing(env):
    vs, runner, tmp, pblob, settings, extra, keyfile = env
    vs.secure_keys(OLD, dry_run=True)
    vs.secure_keys(OLD, "SECURE-KEYS")
    vs.lock_extras()
    runner.mounts.clear()
    res = vs.recover(PHRASE, NEW)
    assert res["ok"] and res["warnings"] == [] and "usb-settings" in res["rekeyed"]
    for d in devs(env):
        assert opens(d, NEW) and not opens(d, OLD) and opens(d, R), d
