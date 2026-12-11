"""VKEY2 (ISS-314): Secure my vaults.

vault.key and vault-meta/recovery.sha256 on the plain DATA partition are key
slots on the main vault and the USB settings partition (sticks set up before
v0.8.27). ``secure-keys`` is opt-in: after a passcode unlock, a dry run first,
and only once the passcode and the phrase open every vault, it kills those
slots and then shreds the two files. All or nothing with rollback. The fake
runner from the item-33 tests stands in for cryptsetup.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("fcntl", reason="stickllm_vaults is Linux-only (fcntl)")

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("item33_for_vkey2", ROOT / "tests/test_vault_one_recovery_phrase.py")
t = importlib.util.module_from_spec(_spec)
sys.modules["item33_for_vkey2"] = t
_spec.loader.exec_module(t)
sv, mv = t.sv, t.mv
OLD, NEW, PHRASE, R, RS = t.OLD, t.NEW, t.PHRASE, t.R, t.RS
SETTINGS = "/dev/sdz3"


class Crash(Exception):
    pass


class F(t.Fake):
    """Adds what secure-keys needs: a key file path as the new key (rollback),
    failing / crashing kills, and a crash hook on any cryptsetup step."""

    def __init__(self, tmp):
        super().__init__(tmp)
        self.crash_on_kill: tuple[str, int] | None = None

    def _crypt(self, a, input, keyfile):
        if a[0] == "luksAddKey" and a[-1] != sv.KEYFILE:
            dev, path = a[-2], a[-1]
            if ("luksAddKey", dev) in self.fail or not self.opens(dev, input):
                return 1, "", "add failed"
            d = self.dev[dev]
            slot = next(n for n in range(32) if n not in d["slots"])
            d["slots"][slot] = f"file:{path}"
            return 0, "", ""
        if a[0] == "luksKillSlot":
            dev, slot = a[-2], int(a[-1])
            if ("luksKillSlot", dev) in self.fail:
                self.fail.discard(("luksKillSlot", dev))
                return 1, "", "kill failed"
            if not self.opens(dev, input):
                return 2, "", "No key"
            self.dev[dev]["slots"].pop(slot, None)
            if self.crash_on_kill == (dev, slot):
                self.crash_on_kill = None
                raise Crash("power cut after kill")
            return 0, "", ""
        return super()._crypt(a, input, keyfile)


def make_env(tmp_path):
    vs, _, tmp, pblob = t.make_env(tmp_path)
    runner = F(tmp)
    runner.dev = {str(pblob): {"slots": {0: OLD, 1: f"file:{vs.cfg.keyfile_paths[0]}", 2: R},
                               "uuid": "uuid-p"}}
    vs.r = runner
    t.with_escrow(vs, runner, tmp)
    a = vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)["vault"]
    # USB settings as stickllm-usb-settings left it before v0.8.27.
    runner.settings_part = SETTINGS
    runner.dev[SETTINGS] = {"slots": {0: OLD, 1: f"file:{vs.cfg.keyfile_paths[0]}", 2: RS},
                            "uuid": "uuid-s"}
    runner.calls.clear()
    return vs, runner, tmp, pblob, a


@pytest.fixture()
def env(tmp_path):
    return make_env(tmp_path)


def keyfile(vs) -> Path:
    return Path(vs.cfg.keyfile_paths[0])


def digest(vs) -> Path:
    return vs.cfg.meta_dir / "recovery.sha256"


def snapshot(runner) -> dict:
    return {d: sorted(map(str, v["slots"].values())) for d, v in runner.dev.items()}


def weak_open(runner, vs, dev) -> bool:
    return runner.opens(dev, f"file:{keyfile(vs)}") or runner.opens(dev, RS)


def no_secret_in(obj):
    s = json.dumps(obj)
    for x in (OLD, NEW, PHRASE, R, RS):
        assert x not in s


def kills(runner):
    return runner.crypt_calls("luksKillSlot")


# ---------- dry run ----------

def test_dry_run_reports_the_plan_and_changes_nothing(env):
    vs, runner, tmp, pblob, a = env
    before = snapshot(runner)
    res = vs.secure_keys(OLD, dry_run=True)
    assert res["ok"] and res["dry_run"] and not res["already_secured"]
    by = {v["name"]: v for v in res["volumes"]}
    assert by["primary"]["remove_slots"] == [1] and by["primary"]["remove_kinds"] == ["key_file"]
    assert by["usb-settings"]["remove_slots"] == [1, 2] and by["usb-settings"]["add_phrase"]
    assert by["usb-settings"]["remove_kinds"] == ["key_file", "phrase_digest"]
    assert by[a["id"]]["remove_slots"] == [] and not by[a["id"]]["add_phrase"]
    assert set(res["remove_files"]) == {str(keyfile(vs)), str(digest(vs))}
    assert snapshot(runner) == before
    assert runner.crypt_calls("luksAddKey") == [] and kills(runner) == []
    assert keyfile(vs).is_file() and digest(vs).is_file()
    assert vs.secure_plan_path.is_file()
    no_secret_in(res)
    no_secret_in(json.loads(vs.secure_plan_path.read_text()))
    t.secrets_never_leak(runner)


def test_real_run_needs_confirm_and_a_recent_matching_dry_run(env):
    vs, runner, tmp, pblob, a = env
    before = snapshot(runner)
    with pytest.raises(sv.VaultError, match="SECURE-KEYS"):
        vs.secure_keys(OLD, "yes")
    with pytest.raises(sv.VaultError, match="dry-run"):
        vs.secure_keys(OLD, "SECURE-KEYS")
    vs.secure_keys(OLD, dry_run=True)
    vs.now = lambda: 1_700_000_000 + sv.SECURE_PLAN_MAX_AGE + 1
    with pytest.raises(sv.VaultError, match="dry-run"):
        vs.secure_keys(OLD, "SECURE-KEYS")
    vs.now = lambda: 1_700_000_000
    vs.secure_keys(OLD, dry_run=True)
    runner.dev[SETTINGS]["slots"][5] = f"file:{keyfile(vs)}"  # header changed after the check
    with pytest.raises(sv.VaultError, match="changed since"):
        vs.secure_keys(OLD, "SECURE-KEYS")
    del runner.dev[SETTINGS]["slots"][5]
    assert snapshot(runner) == before and kills(runner) == []
    assert keyfile(vs).is_file() and digest(vs).is_file()


# ---------- the action ----------

def test_secure_removes_weak_slots_then_files_and_keeps_both_ways_in(env):
    vs, runner, tmp, pblob, a = env
    vs.secure_keys(OLD, dry_run=True)
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] and res["secured"] and res["warnings"] == []
    assert res["added_phrase"] == ["usb-settings"]
    assert sorted((r["name"], r["slot"]) for r in res["removed_slots"]) == [
        ("primary", 1), ("usb-settings", 1), ("usb-settings", 2)]
    for dev in (str(pblob), a["blob"], SETTINGS):
        assert runner.opens(dev, OLD) and runner.opens(dev, R), dev
        assert not weak_open(runner, vs, dev), dev
    assert sorted(runner.slots(pblob).values()) == sorted([OLD, R])
    assert sorted(runner.slots(SETTINGS).values()) == sorted([OLD, R])
    assert not keyfile(vs).exists() and not digest(vs).exists()
    assert not vs.secure_plan_path.exists()
    assert vs.verify_keys(OLD, PHRASE)["ok"] and vs.verify_keys()["ok"]
    assert vs.list()["secure_keys_offer"] is False
    no_secret_in(res)
    t.secrets_never_leak(runner)
    # The phrase still recovers every volume, settings included.
    t.lock_all(vs, runner)
    rec = vs.recover(PHRASE, NEW)
    assert rec["ok"] and "usb-settings" in rec["rekeyed"] and rec["warnings"] == []
    for dev in (str(pblob), a["blob"], SETTINGS):
        assert runner.opens(dev, NEW) and not runner.opens(dev, OLD) and runner.opens(dev, R), dev


def test_files_are_removed_only_after_every_slot_is_verified(env, monkeypatch):
    vs, runner, tmp, pblob, a = env
    order = []
    real_kill = runner._crypt

    def spy(a_, input, keyfile_):
        if a_[0] == "luksKillSlot":
            order.append(("kill", keyfile(vs).exists(), digest(vs).exists()))
        return real_kill(a_, input, keyfile_)

    runner._crypt = spy
    real_shred = sv._shred_small_file
    monkeypatch.setattr(sv, "_shred_small_file",
                        lambda p, **k: (order.append(("shred", str(p))), real_shred(p, **k)))
    vs.secure_keys(OLD, dry_run=True)
    assert vs.secure_keys(OLD, "SECURE-KEYS")["ok"]
    first_shred = next(i for i, o in enumerate(order) if o[0] == "shred")
    assert all(o[0] == "kill" and o[1] and o[2] for o in order[:first_shred])
    assert all(o[0] == "shred" for o in order[first_shred:])


def test_wrong_passcode_changes_nothing(env):
    vs, runner, tmp, pblob, a = env
    before = snapshot(runner)
    with pytest.raises(sv.VaultError, match="passcode does not open primary"):
        vs.secure_keys("wrong wrong 1", dry_run=True)
    assert not vs.secure_plan_path.exists()
    vs.secure_keys(OLD, dry_run=True)
    with pytest.raises(sv.VaultError, match="passcode does not open"):
        vs.secure_keys("wrong wrong 1", "SECURE-KEYS")
    assert snapshot(runner) == before
    assert runner.crypt_calls("luksAddKey") == [] and kills(runner) == []
    assert keyfile(vs).is_file() and digest(vs).is_file()
    assert all(int(v.get("unlock_fails") or 0) == 0 for v in vs.load()["vaults"])


def test_already_secured_is_a_no_op(env):
    vs, runner, tmp, pblob, a = env
    vs.secure_keys(OLD, dry_run=True)
    vs.secure_keys(OLD, "SECURE-KEYS")
    before = snapshot(runner)
    runner.calls.clear()
    dry = vs.secure_keys(OLD, dry_run=True)
    assert dry["ok"] and dry["already_secured"] and dry["remove_files"] == []
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] and res["already_secured"]
    assert snapshot(runner) == before
    assert runner.crypt_calls("luksAddKey") == [] and kills(runner) == []


def test_new_style_stick_is_already_secured(tmp_path):
    vs, runner, tmp, pblob, a = make_env(tmp_path)
    runner.dev[str(pblob)]["slots"].pop(1)
    runner.dev[SETTINGS]["slots"] = {0: OLD, 1: R}
    keyfile(vs).rename(tmp / "elsewhere.bin")
    digest(vs).rename(tmp / "elsewhere.sha")
    assert vs.list()["secure_keys_offer"] is False
    assert vs.secure_keys(OLD, dry_run=True)["already_secured"]


# ---------- rollback ----------

def test_rollback_when_a_kill_fails_restores_every_way_in(env):
    vs, runner, tmp, pblob, a = env
    before = snapshot(runner)
    vs.secure_keys(OLD, dry_run=True)
    runner.fail.add(("luksKillSlot", SETTINGS))
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] is False and res["rolled_back"] and "nothing changed" in res["error"]
    assert "rollback_failed" not in res
    assert snapshot(runner) == before, "same keys open the same volumes"
    assert keyfile(vs).is_file() and digest(vs).is_file()
    assert runner.opens(str(pblob), f"file:{keyfile(vs)}")
    assert runner.opens(SETTINGS, RS) and not runner.opens(SETTINGS, R)
    t.secrets_never_leak(runner)


def test_rollback_when_the_final_check_fails(env, monkeypatch):
    vs, runner, tmp, pblob, a = env
    before = snapshot(runner)
    vs.secure_keys(OLD, dry_run=True)
    real = vs._opens_keyfile
    monkeypatch.setattr(vs, "_opens_keyfile",
                        lambda dev, p: True if dev == a["blob"] else real(dev, p))
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] is False and "still opens" in res["error"] and res["rolled_back"]
    assert snapshot(runner) == before
    assert keyfile(vs).is_file() and digest(vs).is_file()


def test_rollback_when_adding_the_phrase_to_settings_fails(env):
    vs, runner, tmp, pblob, a = env
    before = snapshot(runner)
    vs.secure_keys(OLD, dry_run=True)
    runner.fail.add(("luksAddKey", SETTINGS))
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] is False and res["secured"] is False and "nothing removed" in res["error"]
    assert snapshot(runner) == before and kills(runner) == []
    assert keyfile(vs).is_file() and digest(vs).is_file()


def test_failed_rollback_is_reported(env):
    vs, runner, tmp, pblob, a = env
    vs.secure_keys(OLD, dry_run=True)
    runner.fail.add(("luksKillSlot", SETTINGS))
    real = runner._crypt

    def no_readd(a_, input, kf):
        if a_[0] == "luksAddKey" and a_[-1] != sv.KEYFILE:
            return 1, "", "disk gone"
        return real(a_, input, kf)

    runner._crypt = no_readd
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["ok"] is False and res["rollback_failed"] == ["primary"]
    assert runner.opens(str(pblob), OLD) and runner.opens(str(pblob), R), "never locked out"
    assert keyfile(vs).is_file() and digest(vs).is_file(), "files kept when not secured"


# ---------- interrupted ----------

def test_interrupted_after_a_kill_resumes_and_never_locks_out(env):
    vs, runner, tmp, pblob, a = env
    vs.secure_keys(OLD, dry_run=True)
    runner.crash_on_kill = (str(pblob), 1)
    with pytest.raises(Crash):
        vs.secure_keys(OLD, "SECURE-KEYS")
    for dev in (str(pblob), a["blob"], SETTINGS):
        assert runner.opens(dev, OLD) and runner.opens(dev, R), dev
    assert keyfile(vs).is_file() and digest(vs).is_file()
    with pytest.raises(sv.VaultError, match="changed since"):
        vs.secure_keys(OLD, "SECURE-KEYS")
    dry = vs.secure_keys(OLD, dry_run=True)
    by = {v["name"]: v for v in dry["volumes"]}
    assert by["primary"]["remove_slots"] == [] and by["usb-settings"]["remove_slots"] == [1, 2]
    assert not by["usb-settings"]["add_phrase"], "phrase slot from the first run is reused"
    assert vs.secure_keys(OLD, "SECURE-KEYS")["secured"]
    assert sorted(runner.slots(SETTINGS).values()) == sorted([OLD, R])
    assert not keyfile(vs).exists() and not digest(vs).exists()


def test_interrupted_while_removing_files_finishes_next_time(env, monkeypatch):
    vs, runner, tmp, pblob, a = env
    vs.secure_keys(OLD, dry_run=True)
    real = sv._shred_small_file
    seen = []

    def cut(p, **k):
        if seen:
            raise Crash("power cut during shred")
        seen.append(p)
        return real(p, **k)

    monkeypatch.setattr(sv, "_shred_small_file", cut)
    with pytest.raises(Crash):
        vs.secure_keys(OLD, "SECURE-KEYS")
    monkeypatch.setattr(sv, "_shred_small_file", real)
    left = vs.weak_files()
    assert len(left) == 1
    dry = vs.secure_keys(OLD, dry_run=True)
    assert all(v["remove_slots"] == [] for v in dry["volumes"]) and dry["remove_files"] == left
    res = vs.secure_keys(OLD, "SECURE-KEYS")
    assert res["secured"] and res["removed_slots"] == [] and res["removed_files"] == left
    assert vs.weak_files() == []


# ---------- refusals ----------

def test_needs_a_passcode_unlock_and_the_stored_phrase(env):
    vs, runner, tmp, pblob, a = env
    t.lock_all(vs, runner)
    with pytest.raises(sv.VaultError, match="unlock the vaults"):
        vs.secure_keys(OLD, dry_run=True)
    assert "secure_keys_offer" not in vs.list(), "not offered while locked"
    t.unlock_primary(vs, runner, tmp)
    vs.escrow_path.unlink()
    with pytest.raises(sv.VaultError, match="recovery phrase stored"):
        vs.secure_keys(OLD, dry_run=True)
    assert keyfile(vs).is_file()


def test_unplugged_vault_or_vault_without_phrase_refuses(env):
    vs, runner, tmp, pblob, a = env
    ablob = Path(a["blob"])
    ablob.rename(ablob.with_suffix(".away"))
    with pytest.raises(sv.VaultError, match="connect every vault"):
        vs.secure_keys(OLD, dry_run=True)
    ablob.with_suffix(".away").rename(ablob)
    t.legacy_extra(vs, runner, tmp, "leg")
    with pytest.raises(sv.VaultError, match="does not open"):
        vs.secure_keys(OLD, dry_run=True)
    assert not vs.secure_plan_path.exists()


def test_unknown_slots_are_kept(env):
    vs, runner, tmp, pblob, a = env
    runner.dev[str(pblob)]["slots"][7] = "some other passcode"
    dry = vs.secure_keys(OLD, dry_run=True)
    assert {v["name"]: v for v in dry["volumes"]}["primary"]["kept_other_slots"] == [7]
    vs.secure_keys(OLD, "SECURE-KEYS")
    assert runner.slots(pblob)[7] == "some other passcode"


def test_offer_shows_only_after_unlock_with_weak_files(env):
    vs, runner, tmp, pblob, a = env
    assert vs.list()["secure_keys_offer"] is True
    out = vs.unlock_all(OLD)
    assert out["ok"]
    t.lock_all(vs, runner)
    assert "secure_keys_offer" not in vs.list()


def test_shred_refuses_symlinks_and_big_files(tmp_path):
    big = tmp_path / "big"
    big.write_bytes(b"x" * 5000)
    with pytest.raises(OSError):
        sv._shred_small_file(big)
    assert big.is_file()
    small = tmp_path / "k"
    small.write_bytes(b"k" * 64)
    link = tmp_path / "link"
    link.symlink_to(small)
    with pytest.raises(OSError):
        sv._shred_small_file(link)
    assert small.read_bytes() == b"k" * 64 and link.is_symlink()
    sv._shred_small_file(small)
    assert not small.exists()


# ---------- CLI ----------

def test_cli_reads_passcode_from_stdin_and_needs_confirm(env, monkeypatch, capsys):
    vs, runner, tmp, pblob, a = env
    monkeypatch.setattr(sv, "Vaults", lambda: vs)
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(OLD + "\n"))
    assert sv.main(["secure-keys", "--dry-run"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] and OLD not in json.dumps(out)
    monkeypatch.setattr(sys, "stdin", io.StringIO(OLD + "\n"))
    assert sv.main(["secure-keys"]) == 1
    assert "SECURE-KEYS" in json.loads(capsys.readouterr().out)["error"]
    monkeypatch.setattr(sys, "stdin", io.StringIO(OLD + "\n"))
    assert sv.main(["secure-keys", "--confirm", "SECURE-KEYS"]) == 0
    assert json.loads(capsys.readouterr().out)["secured"]
    src = mv.LIB.read_text(encoding="utf-8")
    assert "--passcode" not in src.split("def main(", 1)[1]
