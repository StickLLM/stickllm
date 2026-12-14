"""Item 33: one passcode and one recovery phrase for every vault.

Every vault carries two key slots (passcode, phrase). Migration of v0.8.25
vaults only adds a slot after an explicit unlock. Passcode change, recovery and
phrase reset are all-or-nothing; an unplugged vault is flagged and finished on
its next attach. The fake runner from the item-24 tests stands in for
cryptsetup; blob files are real sparse files under tmp_path.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("fcntl", reason="stickllm_vaults is Linux-only (fcntl)")

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("mv_item24", ROOT / "tests/test_v0825_multi_vault.py")
mv = importlib.util.module_from_spec(_spec)
sys.modules["mv_item24"] = mv
_spec.loader.exec_module(mv)
sv = mv.sv

OLD = mv.OLD
NEW = mv.NEW
PHRASE = "abandon ability able about above absent absorb abstract absurd abuse access accident"
PHRASE2 = "zoo zone youth young yellow year wrong write wrist wrap worth world"
R = hashlib.sha256(PHRASE.encode()).hexdigest()
RS = hashlib.sha256((PHRASE + "\n").encode()).hexdigest()
R2 = hashlib.sha256(PHRASE2.encode()).hexdigest()


class Crash(Exception):
    pass


class Fake(mv.FakeRunner):
    def __init__(self, tmp):
        super().__init__(tmp)
        self.crash_after: tuple[str, str] | None = None

    def _crypt(self, a, input, keyfile):
        if a[0] == "open" and "--test-passphrase" in a and "--key-slot" in a:
            slot = int(a[a.index("--key-slot") + 1])
            d = self._get(a[-1])
            if not d:
                return 4, "", "no device"
            key = "file:" + a[a.index("--key-file") + 1] if "--key-file" in a else input
            return (0, "", "") if d["slots"].get(slot) == key else (2, "", "No key")
        res = super()._crypt(a, input, keyfile)
        dev = a[-2] if a[0] == "luksAddKey" else a[-1]
        if self.crash_after == (a[0], dev):
            self.crash_after = None
            raise Crash("power cut")
        return res

    def slots(self, dev) -> dict:
        return dict(self.dev[str(dev)]["slots"])

    def crypt_calls(self, sub: str) -> list[list[str]]:
        return [c[0] for c in self.calls if Path(c[0][0]).name == "cryptsetup" and c[0][1] == sub]


@pytest.fixture()
def env(tmp_path):
    return make_env(tmp_path)


def make_env(tmp_path):
    meta = tmp_path / "meta"
    meta.mkdir()
    (tmp_path / "primary-mnt").mkdir()
    host = tmp_path / "ssd"
    host.mkdir()
    pblob = host / "stickllm-vault.img"
    with open(pblob, "wb") as fh:
        fh.truncate(64 << 20)
    (meta / "container").write_text(str(pblob) + "\n")
    (meta / "recovery.sha256").write_text(RS + "\n")
    keyfile = tmp_path / "data" / "vault.key"
    keyfile.parent.mkdir()
    keyfile.write_bytes(os.urandom(64))
    runner = Fake(tmp_path)
    # Main vault as stickllm-vault setup leaves it: passcode, stick key file, phrase.
    runner.dev[str(pblob)] = {"slots": {0: OLD, 1: f"file:{keyfile}", 2: R}, "uuid": "uuid-p"}
    cfg = sv.Config(
        meta_dir=meta,
        vaults_root=tmp_path / "vaults",
        primary_mount=tmp_path / "primary-mnt",
        vault_bin="/usr/local/bin/stickllm-vault",
        settings_bin="/usr/local/bin/stickllm-usb-settings",
        owner_user="no-such-user-stickllm",
        keyfile_paths=(str(keyfile),),
    )
    vs = sv.Vaults(cfg, runner, now=lambda: 1_700_000_000, gen_phrase=lambda: PHRASE2)
    return vs, runner, tmp_path, pblob


def unlock_primary(vs, runner, tmp):
    runner.mounts.add(str(tmp / "primary-mnt"))


def lock_all(vs, runner):
    vs.lock_extras()
    runner.mounts.clear()


def legacy_extra(vs, runner, tmp, name="old1"):
    """A v0.8.25 extra vault: passcode slot only, registered, locked."""
    vid = f"{name}aaaa"[:8]
    d = tmp / name
    d.mkdir()
    blob = d / f"stickllm-vault-{vid}.img"
    with open(blob, "wb") as fh:
        fh.truncate(16 << 20)
    runner.dev[str(blob)] = {"slots": {0: OLD}, "uuid": f"uuid-{vid}"}
    vs.migrate()
    doc = vs.load()
    doc["vaults"].append({"id": vid, "label": name, "role": "models", "blob": str(blob),
                          "created": 1, "wipe_after": 0, "unlock_fails": 0})
    vs.save(doc)
    return vid, blob


def secrets_never_leak(runner):
    for argv, _, envd in runner.calls:
        for s in (OLD, NEW, PHRASE, PHRASE2, R, RS, R2):
            assert all(s not in x for x in argv), f"secret in argv: {argv[:3]}"
            if envd:
                assert all(s not in str(v) for v in envd.values()), "secret in env"


def no_destructive_calls(runner):
    for sub in ("luksKillSlot", "luksRemoveKey", "luksErase", "luksFormat"):
        assert runner.crypt_calls(sub) == [], f"migration must not call {sub}"


def with_escrow(vs, runner, tmp):
    unlock_primary(vs, runner, tmp)
    vs.write_escrow(R, [])


# ---------- key derivation ----------

def test_recovery_key_matches_stickllm_vault_setup():
    # setup: printf '%s' "$recovery" | sha256sum  (slot)
    #        printf '%s\n' "$recovery" | sha256sum (vault-meta/recovery.sha256)
    assert sv.recovery_key(PHRASE) == R
    assert sv.settings_recovery_key(PHRASE) == RS
    assert sv.recovery_key("  " + PHRASE.upper().replace(" ", "   ") + "\n") == R
    with pytest.raises(sv.VaultError, match="12 words"):
        sv.recovery_key(" ".join(PHRASE.split()[:11]))


def test_escrow_needs_unlocked_main_vault_and_is_private(env):
    vs, runner, tmp, _ = env
    with pytest.raises(sv.VaultError, match="unlock the main vault"):
        vs.write_escrow(R, [])
    assert vs.read_escrow() == {}
    with_escrow(vs, runner, tmp)
    assert vs.read_escrow() == {"key": R, "previous": []}
    if os.name == "posix":
        assert (vs.escrow_path.stat().st_mode & 0o777) == 0o600
        assert (vs.escrow_path.parent.stat().st_mode & 0o777) == 0o700
    runner.mounts.clear()
    assert vs.read_escrow() == {}, "never read while the main vault is locked"


# ---------- new vaults ----------

def test_new_vault_gets_existing_phrase_slot_no_new_phrase(env):
    vs, runner, tmp, _ = env
    with_escrow(vs, runner, tmp)
    res = vs.add(str(tmp / "big"), 1, "big", "models", "ADD-VAULT", OLD)
    blob = res["vault"]["blob"]
    assert res["recovery"] == "ok" and res["vault"]["recovery"] == "ok"
    assert sorted(runner.slots(blob).values()) == sorted([OLD, R])
    assert "recovery_phrase" not in json.dumps(res) and PHRASE not in json.dumps(res)
    secrets_never_leak(runner)


def test_new_vault_while_main_locked_is_pending_then_added_on_unlock(env):
    vs, runner, tmp, _ = env
    res = vs.add(str(tmp / "big"), 1, "big", "models", "ADD-VAULT", OLD)
    vid, blob = res["vault"]["id"], res["vault"]["blob"]
    assert res["recovery"] == "pending" and list(runner.slots(blob).values()) == [OLD]
    lock_all(vs, runner)
    with_escrow(vs, runner, tmp)
    out = vs.unlock_all(OLD)
    by = {v["id"]: v for v in out["vaults"]}
    assert by[vid]["ok"] and by[vid]["recovery"] == "added"
    assert runner.opens(blob, R) and runner.opens(blob, OLD)
    assert vs.load()["vaults"][1]["recovery"] == "ok"


# ---------- migration of v0.8.25 vaults ----------

def test_migration_adds_phrase_slot_only_after_unlock_and_keeps_slots(env):
    vs, runner, tmp, pblob = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with_escrow(vs, runner, tmp)
    before = runner.slots(blob)
    pbefore = runner.slots(pblob)
    vs.list()
    assert runner.crypt_calls("luksAddKey") == [], "listing never migrates"
    out = vs.unlock_all(OLD)
    by = {v["id"]: v for v in out["vaults"]}
    assert by[vid]["recovery"] == "added"
    after = runner.slots(blob)
    assert {k: v for k, v in after.items() if k in before} == before, "existing slots untouched"
    assert sorted(after.values()) == sorted([OLD, R])
    assert runner.slots(pblob) == pbefore, "main vault already had the phrase"
    no_destructive_calls(runner)
    secrets_never_leak(runner)


def test_migration_already_migrated_is_a_no_op(env):
    vs, runner, tmp, _ = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with_escrow(vs, runner, tmp)
    vs.unlock_all(OLD)
    n = len(runner.crypt_calls("luksAddKey"))
    lock_all(vs, runner)
    unlock_primary(vs, runner, tmp)
    out = vs.unlock_all(OLD)
    assert {v["id"]: v for v in out["vaults"]}[vid]["recovery"] == "ok"
    assert len(runner.crypt_calls("luksAddKey")) == n, "no second slot"
    assert len(runner.slots(blob)) == 2


def test_migration_wrong_passcode_adds_nothing(env):
    vs, runner, tmp, _ = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with_escrow(vs, runner, tmp)
    out = vs.unlock_extras("wrong wrong 1")
    assert not out["ok"]
    assert runner.crypt_calls("luksAddKey") == []
    assert runner.slots(blob) == {0: OLD}
    assert vs.ensure_recovery_all("wrong wrong 1")["vaults"] == [
        {"id": "primary", "recovery": "ok"}], "locked vaults are skipped"
    no_destructive_calls(runner)


def test_migration_without_stored_key_asks_for_phrase_and_adds_nothing(env):
    vs, runner, tmp, _ = env
    vid, blob = legacy_extra(vs, runner, tmp)
    unlock_primary(vs, runner, tmp)  # v0.8.25 main vault: no stored recovery key
    out = vs.unlock_all(OLD)
    assert out["ok"] and out["recovery_needs_phrase"] is True
    assert vs.list()["recovery_needs_phrase"] is True
    assert runner.crypt_calls("luksAddKey") == []
    assert runner.slots(blob) == {0: OLD}


def test_migration_interrupted_after_slot_write_resumes_without_duplicate(env):
    vs, runner, tmp, _ = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with_escrow(vs, runner, tmp)
    runner.crash_after = ("luksAddKey", str(blob))
    with pytest.raises(Crash):
        vs.unlock_all(OLD)
    assert sorted(runner.slots(blob).values()) == sorted([OLD, R])
    assert vs.load()["vaults"][1].get("recovery") != "ok", "registry not yet updated"
    lock_all(vs, runner)
    unlock_primary(vs, runner, tmp)
    out = vs.unlock_all(OLD)
    assert {v["id"]: v for v in out["vaults"]}[vid]["recovery"] == "ok"
    assert len(runner.slots(blob)) == 2
    assert vs.load()["vaults"][1]["recovery"] == "ok"
    no_destructive_calls(runner)


def test_migration_add_failure_marks_pending_and_never_blocks_unlock(env):
    vs, runner, tmp, _ = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with_escrow(vs, runner, tmp)
    runner.fail.add(("luksAddKey", str(blob)))
    out = vs.unlock_all(OLD)
    by = {v["id"]: v for v in out["vaults"]}
    assert out["ok"] and by[vid]["state"] == "unlocked" and by[vid]["recovery"] == "pending"
    assert runner.slots(blob) == {0: OLD}
    no_destructive_calls(runner)


def test_migrate_recovery_dry_run_changes_nothing(env):
    vs, runner, tmp, _ = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with_escrow(vs, runner, tmp)
    runner.fail.add(("luksAddKey", str(blob)))
    vs.unlock_all(OLD)
    runner.fail.clear()
    res = vs.ensure_recovery_all(OLD, dry_run=True)
    assert res["dry_run"] and {r["id"]: r["recovery"] for r in res["vaults"]}[vid] == "would_add"
    assert runner.slots(blob) == {0: OLD}
    assert vs.ensure_recovery_all(OLD)["vaults"][1]["recovery"] == "added"


# ---------- enroll (v0.8.25 main vault: phrase typed once) ----------

def test_enroll_checks_phrase_and_passcode_then_migrates(env):
    vs, runner, tmp, pblob = env
    vid, blob = legacy_extra(vs, runner, tmp)
    with pytest.raises(sv.VaultError, match="unlock the vaults first"):
        vs.enroll_recovery(PHRASE, OLD)
    unlock_primary(vs, runner, tmp)
    vs.unlock_all(OLD)
    with pytest.raises(sv.VaultError, match="does not open the main vault"):
        vs.enroll_recovery(PHRASE2, OLD)
    with pytest.raises(sv.VaultError, match="wrong passcode"):
        vs.enroll_recovery(PHRASE, "wrong wrong 1")
    assert vs.read_escrow() == {} and runner.crypt_calls("luksAddKey") == []
    dry = vs.enroll_recovery(PHRASE, OLD, dry_run=True)
    assert {r["id"]: r["recovery"] for r in dry["vaults"]} == {"primary": "ok", vid: "would_add"}
    assert vs.read_escrow() == {} and runner.crypt_calls("luksAddKey") == []
    res = vs.enroll_recovery(PHRASE, OLD)
    assert res["ok"] and {r["id"]: r["recovery"] for r in res["vaults"]}[vid] == "added"
    assert vs.read_escrow()["key"] == R
    assert sorted(runner.slots(blob).values()) == sorted([OLD, R])
    assert vs.enroll_recovery(PHRASE, OLD)["ok"], "second enroll is harmless"
    assert len(runner.slots(blob)) == 2
    no_destructive_calls(runner)
    secrets_never_leak(runner)


# ---------- passcode change with an unplugged vault ----------

def test_rekey_flags_unplugged_vault_and_finishes_on_attach(env):
    vs, runner, tmp, pblob = env
    with_escrow(vs, runner, tmp)
    a = vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)["vault"]
    ablob = Path(a["blob"])
    away = ablob.with_suffix(".away")
    ablob.rename(away)
    res = vs.rekey(OLD, NEW)
    assert res["ok"] and res["pending"] == [a["id"]]
    assert runner.opens(str(pblob), NEW) and not runner.opens(str(pblob), OLD)
    assert runner.opens(str(pblob), R), "phrase slot survives a passcode change"
    assert vs.load()["vaults"][1]["rekey_pending"] is True
    doc = vs.load()
    doc["vaults"][1]["wipe_after"] = 1
    vs.save(doc)
    away.rename(ablob)
    lock_all(vs, runner)
    unlock_primary(vs, runner, tmp)
    out = vs.unlock_all(NEW)
    by = {v["id"]: v for v in out["vaults"]}
    assert by[a["id"]]["ok"] and by[a["id"]]["state"] == "unlocked"
    assert runner.opens(str(ablob), NEW) and not runner.opens(str(ablob), OLD)
    assert runner.opens(str(ablob), R)
    v = vs.load()["vaults"][1]
    assert not v.get("rekey_pending") and not v.get("wiped") and v["unlock_fails"] == 0
    secrets_never_leak(runner)


def test_pending_vault_without_stored_key_is_never_counted_or_wiped(env):
    vs, runner, tmp, _ = env
    with_escrow(vs, runner, tmp)
    a = vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)["vault"]
    ablob = Path(a["blob"])
    ablob.rename(ablob.with_suffix(".away"))
    vs.rekey(OLD, NEW)
    ablob.with_suffix(".away").rename(ablob)
    doc = vs.load()
    doc["vaults"][1]["wipe_after"] = 1
    vs.save(doc)
    lock_all(vs, runner)  # main vault locked: no recovery key to finish with
    for _ in range(3):
        r = vs.unlock_extras(NEW)["vaults"][0]
        assert r["rekey_pending"] and "previous passcode" in r["error"]
    v = vs.load()["vaults"][1]
    assert not v.get("wiped") and int(v.get("unlock_fails") or 0) == 0
    assert runner.erased == [] and runner.opens(str(ablob), OLD)


def test_rekey_dry_run_changes_nothing(env):
    vs, runner, tmp, pblob = env
    with_escrow(vs, runner, tmp)
    vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)
    before = {d: dict(v["slots"]) for d, v in runner.dev.items()}
    res = vs.rekey(OLD, NEW, dry_run=True)
    assert res["dry_run"] and set(res["would_rekey"]) >= {"primary"}
    assert {d: v["slots"] for d, v in runner.dev.items()} == before


# ---------- recovery with the phrase ----------

def _two_vaults_and_settings(vs, runner, tmp):
    with_escrow(vs, runner, tmp)
    a = vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)["vault"]
    b = vs.add(str(tmp / "b"), 1, "b", "data", "ADD-VAULT", OLD)["vault"]
    runner.settings_part = "/dev/sdz3"
    runner.dev["/dev/sdz3"] = {"slots": {0: OLD, 1: RS}, "uuid": "uuid-s"}
    lock_all(vs, runner)
    return a, b


def test_recover_sets_new_passcode_on_every_vault(env):
    vs, runner, tmp, pblob = env
    a, b = _two_vaults_and_settings(vs, runner, tmp)
    res = vs.recover(PHRASE, NEW)
    assert res["ok"] and set(res["rekeyed"]) == {"primary", a["id"], b["id"], "usb-settings"}
    assert res["warnings"] == []
    for dev in (str(pblob), a["blob"], b["blob"], "/dev/sdz3"):
        assert runner.opens(dev, NEW) and not runner.opens(dev, OLD), dev
    for dev in (str(pblob), a["blob"], b["blob"]):
        assert runner.opens(dev, R), dev
    assert runner.opens("/dev/sdz3", RS)
    assert any(v.startswith("file:") for v in runner.slots(pblob).values()), "stick key file kept"
    assert res["unlock"]["ok"]
    secrets_never_leak(runner)


def test_recover_wrong_phrase_changes_nothing(env):
    vs, runner, tmp, _ = env
    _two_vaults_and_settings(vs, runner, tmp)
    before = {d: dict(v["slots"]) for d, v in runner.dev.items()}
    with pytest.raises(sv.VaultError, match="does not open the main vault"):
        vs.recover(PHRASE2, NEW)
    assert {d: v["slots"] for d, v in runner.dev.items()} == before


def test_recover_dry_run_and_rollback(env):
    vs, runner, tmp, _ = env
    a, b = _two_vaults_and_settings(vs, runner, tmp)
    before = {d: dict(v["slots"]) for d, v in runner.dev.items()}
    dry = vs.recover(PHRASE, NEW, dry_run=True)
    assert dry["dry_run"] and len(dry["would_rekey"]) == 4
    assert {d: v["slots"] for d, v in runner.dev.items()} == before
    runner.fail.add(("luksAddKey", b["blob"]))
    res = vs.recover(PHRASE, NEW)
    assert res["ok"] is False and "nothing changed" in res["error"]
    assert {d: v["slots"] for d, v in runner.dev.items()} == before


def test_recover_refuses_unmigrated_vault_unless_skipped(env):
    vs, runner, tmp, pblob = env
    vid, blob = legacy_extra(vs, runner, tmp)
    before = {d: dict(v["slots"]) for d, v in runner.dev.items()}
    with pytest.raises(sv.VaultError, match="no recovery slot yet"):
        vs.recover(PHRASE, NEW)
    assert {d: v["slots"] for d, v in runner.dev.items()} == before
    doc = vs.load()
    doc["vaults"][1]["wipe_after"] = 1
    vs.save(doc)
    res = vs.recover(PHRASE, NEW, skip_unrecoverable=True)
    assert res["ok"] and res["skipped"] == [vid]
    assert runner.opens(str(pblob), NEW) and runner.slots(blob) == {0: OLD}
    v = vs.load()["vaults"][1]
    assert v["rekey_pending"] and not v.get("wiped") and runner.erased == []


def test_recover_keeps_unidentified_slots_when_key_file_is_missing(env):
    vs, runner, tmp, pblob = env
    for p in vs.cfg.keyfile_paths:
        Path(p).rename(p + ".away")
    res = vs.recover(PHRASE, NEW)
    assert res["ok"] and any("could not tell" in w for w in res["warnings"])
    assert runner.opens(str(pblob), OLD), "ambiguous: nothing killed"
    assert runner.opens(str(pblob), NEW) and runner.opens(str(pblob), R)


def test_recover_stores_phrase_key_for_v0825_main_vault(env):
    vs, runner, tmp, pblob = env
    res = vs.recover(PHRASE, NEW)
    assert res["ok"] and res.get("recovery_stored") is True
    assert vs.read_escrow()["key"] == R


# ---------- new recovery phrase ----------

def test_reset_phrase_rekeys_every_vault_and_shows_phrase_once(env):
    vs, runner, tmp, pblob = env
    a, b = _two_vaults_and_settings(vs, runner, tmp)
    unlock_primary(vs, runner, tmp)
    with pytest.raises(sv.VaultError, match="NEW-PHRASE"):
        vs.reset_phrase(OLD, "yes")
    with pytest.raises(sv.VaultError, match="does not open"):
        vs.reset_phrase("wrong wrong 1", "NEW-PHRASE")
    dry = vs.reset_phrase(OLD, "NEW-PHRASE", dry_run=True)
    assert dry["dry_run"] and "recovery_phrase" not in dry
    res = vs.reset_phrase(OLD, "NEW-PHRASE")
    assert res["ok"] and res["recovery_phrase"] == PHRASE2 and res["warnings"] == []
    for dev in (str(pblob), a["blob"], b["blob"]):
        assert runner.opens(dev, R2) and not runner.opens(dev, R) and runner.opens(dev, OLD), dev
    # VKEY2: the settings partition takes the vault phrase key; no new digest on DATA.
    s2 = hashlib.sha256((PHRASE2 + "\n").encode()).hexdigest()
    assert runner.opens("/dev/sdz3", R2) and not runner.opens("/dev/sdz3", RS)
    assert not runner.opens("/dev/sdz3", s2)
    assert vs.read_escrow() == {"key": R2, "previous": []}
    assert (tmp / "meta/recovery.sha256").read_text().strip() == RS, "legacy file left as it was"
    assert any(v.startswith("file:") for v in runner.slots(pblob).values())
    secrets_never_leak(runner)


def test_reset_phrase_rollback_keeps_old_phrase(env):
    vs, runner, tmp, pblob = env
    a, b = _two_vaults_and_settings(vs, runner, tmp)
    unlock_primary(vs, runner, tmp)
    before = {d: dict(v["slots"]) for d, v in runner.dev.items()}
    runner.fail.add(("luksAddKey", b["blob"]))
    res = vs.reset_phrase(OLD, "NEW-PHRASE")
    assert res["ok"] is False and "old recovery phrase still works" in res["error"]
    assert {d: v["slots"] for d, v in runner.dev.items()} == before
    assert vs.read_escrow()["key"] == R
    assert (tmp / "meta/recovery.sha256").read_text().strip() == RS


def test_reset_phrase_with_unplugged_vault_finishes_on_attach(env):
    vs, runner, tmp, pblob = env
    with_escrow(vs, runner, tmp)
    a = vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)["vault"]
    ablob = Path(a["blob"])
    ablob.rename(ablob.with_suffix(".away"))
    res = vs.reset_phrase(OLD, "NEW-PHRASE")
    assert res["ok"] and res["pending"] == [a["id"]]
    assert vs.read_escrow() == {"key": R2, "previous": [R]}
    ablob.with_suffix(".away").rename(ablob)
    lock_all(vs, runner)
    unlock_primary(vs, runner, tmp)
    out = vs.unlock_all(OLD)
    assert {v["id"]: v for v in out["vaults"]}[a["id"]]["ok"]
    assert runner.opens(str(ablob), R2) and not runner.opens(str(ablob), R)
    assert not vs.load()["vaults"][1].get("phrase_pending")


def test_reset_phrase_needs_stored_key(env):
    vs, runner, tmp, _ = env
    unlock_primary(vs, runner, tmp)
    with pytest.raises(sv.VaultError, match="current recovery phrase once"):
        vs.reset_phrase(OLD, "NEW-PHRASE")


# ---------- self-test helper ----------

def test_verify_keys_reports_each_vault(env):
    vs, runner, tmp, pblob = env
    with_escrow(vs, runner, tmp)
    vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)
    res = vs.verify_keys(OLD, PHRASE)
    assert res["ok"] and all(r["passcode"] and r["recovery"] for r in res["volumes"])
    assert vs.verify_keys()["ok"], "stored key only (no secrets): self-test mode"
    vid, blob = legacy_extra(vs, runner, tmp, "leg")
    res = vs.verify_keys(OLD, PHRASE)
    assert not res["ok"]
    row = {r["name"]: r for r in res["volumes"]}[vid]
    assert row["passcode"] and row["recovery"] is False and row["slots"] == 1
    runner.mounts.clear()
    assert not vs.verify_keys()["ok"], "no secret and no stored key: nothing proven"


# ---------- wiring ----------

def test_cli_reads_phrase_from_stdin_only():
    src = mv.LIB.read_text(encoding="utf-8")
    assert "--phrase" not in src and "STICKLLM_VAULT_PHRASE" not in src
    main = src.split("def main(", 1)[1]
    for cmd in ("recover", "enroll-recovery", "reset-phrase", "migrate-recovery", "verify-keys"):
        assert f'"{cmd}"' in main
    assert 'phrase, new = _read_stdin_lines(2)' in main


def test_control_exposes_recovery_actions_with_stdin_secrets():
    ctl = (ROOT / "overlay/usr/local/bin/stickllm-control").read_text(encoding="utf-8")
    for action in ("vault_recover", "vault_recovery_enroll", "vault_reset_phrase", "vault_verify_keys"):
        assert f'"{action}"' in ctl.split("VAULTS_ACTIONS = (", 1)[1].split(")", 1)[0]
    body = ctl.split("def vaults_action(", 1)[1].split("\ndef ", 1)[0]
    assert 'extra_vaults_cli(["recover"' in body and "[phrase, new]" in body
    assert "--phrase" not in body
    gw = (ROOT / "overlay/usr/local/bin/stickllm-gateway").read_text(encoding="utf-8")
    assert '"vault_recover"' in gw and '"vault_reset_phrase"' in gw


def test_setup_stores_phrase_key_inside_the_vault():
    vault = (ROOT / "overlay/usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
    setup = vault.split("cmd_setup() {", 1)[1].split("\n}\n", 1)[0]
    assert 'write_recovery_escrow "$rec_key"' in setup
    assert setup.index('write_recovery_escrow "$rec_key"') > setup.index("ensure_dirs_in_vault")
    assert setup.index('write_recovery_escrow "$rec_key"') < setup.index("unset PASS PASS2 rec_key")
    fn = vault.split("write_recovery_escrow() {", 1)[1].split("\n}\n", 1)[0]
    assert ".stickllm-keys" in fn and "umask 077" in fn and "$MNT_POINT" in fn


@pytest.mark.skipif(sys.platform != "linux", reason="runs the bash function")
def test_setup_escrow_file_is_what_stickllm_vaults_reads(tmp_path):
    import subprocess

    vault = (ROOT / "overlay/usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
    fn = "write_recovery_escrow() {" + vault.split("write_recovery_escrow() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
    mnt = tmp_path / "vault"
    mnt.mkdir()
    script = fn + f'findmnt() {{ return 0; }}\nchown() {{ :; }}\nMNT_POINT="{mnt}"\n' \
        'write_recovery_escrow "$1"\nwrite_recovery_escrow "not-hex"\n'
    subprocess.run(["bash", "-c", script, "x", R], check=True)
    doc = json.loads((mnt / ".stickllm-keys/recovery.json").read_text())
    assert doc == {"version": 1, "key": R, "previous": []}
    assert (mnt / ".stickllm-keys/recovery.json").stat().st_mode & 0o777 == 0o600
    assert (mnt / ".stickllm-keys").stat().st_mode & 0o777 == 0o700
    cfg = sv.Config(meta_dir=tmp_path / "m", primary_mount=mnt)
    r = mv.FakeRunner(tmp_path)
    r.mounts.add(str(mnt))
    assert sv.Vaults(cfg, r).read_escrow() == {"key": R, "previous": []}
