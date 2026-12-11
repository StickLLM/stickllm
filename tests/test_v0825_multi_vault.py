"""v0.8.25 item 24: several vaults, one passcode (stickllm_vaults.py).

A fake runner stands in for cryptsetup/mount so unlock, wipe, re-key and
rollback can be checked slot by slot. Blob files are real (sparse) files.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay/usr/local/lib/stickllm_vaults.py"
spec = importlib.util.spec_from_file_location("stickllm_vaults", LIB)
sv = importlib.util.module_from_spec(spec)
sys.modules["stickllm_vaults"] = sv
spec.loader.exec_module(sv)

OLD = "correct horse 1"
NEW = "battery staple 2"


class FakeRunner:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.dev: dict[str, dict] = {}  # path -> {"slots": {n: pass}, "uuid": str}
        self.mappers: dict[str, str] = {}
        self.mounts: set[str] = set()
        self.calls: list[tuple[list[str], str | None, dict | None]] = []
        self.fail: set[tuple[str, str]] = set()
        self.settings_part = ""
        self.erased: list[str] = []

    def luks(self, path: str, pw: str) -> None:
        self.dev[str(path)] = {"slots": {0: pw}, "uuid": f"uuid-{len(self.dev)}"}

    def _get(self, path: str) -> dict | None:
        # Follow a blob across rename (os.replace) by inode.
        if str(path) in self.dev:
            return self.dev[str(path)]
        try:
            ino = os.stat(path).st_ino
        except OSError:
            return None
        for k, d in list(self.dev.items()):
            try:
                if os.stat(k).st_ino == ino:
                    self.dev[str(path)] = d
                    return d
            except OSError:
                continue
        for k in list(self.dev):
            if k.endswith(".part") and not os.path.exists(k) and str(path) == k[:-5]:
                self.dev[str(path)] = self.dev.pop(k)
                return self.dev[str(path)]
        return None

    def opens(self, path: str, pw: str) -> bool:
        d = self._get(path)
        return bool(d) and pw in d["slots"].values()

    def run(self, argv, *, input=None, keyfile=None, env=None, timeout=600):
        self.calls.append((list(argv), input, env))
        a = list(argv)
        tool = Path(a[0]).name
        if tool == "cryptsetup":
            return self._crypt(a[1:], input, keyfile)
        if tool == "findmnt":
            return (0, a[-1], "") if a[-1] in self.mounts else (1, "", "")
        if tool == "mount":
            self.mounts.add(a[-1])
            return 0, "", ""
        if tool == "umount":
            if ("umount", a[-1]) in self.fail:
                return 32, "", "target is busy"
            self.mounts.discard(a[-1])
            return 0, "", ""
        if tool in ("sync", "mkfs.ext4", "resize2fs"):
            return 0, "", ""
        if tool == "cp":
            src, dst = a[-2], a[-1]
            Path(dst).write_bytes(Path(src).read_bytes())
            os.truncate(dst, os.stat(src).st_size)
            self.dev[dst] = dict(self.dev[src])
            return 0, "", ""
        if tool == "stickllm-vault":
            return self._vault(a[1:], input)
        if tool == "stickllm-usb-settings":
            if a[1] == "part" and self.settings_part:
                return 0, self.settings_part + "\n", ""
            return 3, "", ""
        raise AssertionError(f"unexpected command {a}")

    def _vault(self, a, input):
        if a[0] == "check-root":
            folder = Path(a[-1])
            if "--create" in a:
                folder.mkdir(parents=True, exist_ok=True)
            st = os.statvfs(folder)
            return 0, json.dumps({"ok": True, "root": str(folder), "fstype": "ext4", "sparse": True,
                                  "free": st.f_bavail * st.f_frsize, "reserve_mib": 1024}) + "\n", ""
        if a[0] == "host-mount":
            return 1, "", "not connected"
        if a[0] == "unlock":
            blob = (self.tmp / "meta/container").read_text().strip()
            pw = (input or "").rstrip("\n")
            if self.opens(blob, pw):
                self.mounts.add(str(self.tmp / "primary-mnt"))
                return 0, "", ""
            return 1, "", "stickllm-vault: wrong passcode"
        raise AssertionError(a)

    def _crypt(self, a, input, keyfile):
        sub = a[0]
        rest = [x for x in a[1:] if not x.startswith("--") and x not in ("luks2", "argon2id")]
        if sub == "status":
            return (0, "", "") if a[1] in self.mappers else (4, "", "")
        if sub == "close":
            self.mappers.pop(a[1], None)
            return 0, "", ""
        if sub == "luksFormat":
            path = rest[-1]
            assert os.path.isfile(path), "luksFormat must only ever target a regular file"
            self.luks(path, input)
            return 0, "", ""
        if sub == "open":
            if "--test-passphrase" in a:
                return (0, "", "") if self.opens(rest[-1], input) else (2, "", "No key available")
            path, mapper = rest[-2], rest[-1]
            if not self.opens(path, input):
                return 2, "", "No key available with this passphrase."
            self.mappers[mapper] = path
            return 0, "", ""
        if sub == "luksDump":
            d = self.dev[rest[-1]]
            body = "\n".join(f"  {n}: luks2" for n in sorted(d["slots"]))
            return 0, f"LUKS header information\nKeyslots:\n{body}\nTokens:\n", ""
        if sub == "luksAddKey":
            dev, newkey = rest[-2], rest[-1]
            assert newkey == sv.KEYFILE, "new key must come through the pipe placeholder"
            if ("luksAddKey", dev) in self.fail or not self.opens(dev, input):
                return 1, "", "add failed"
            d = self.dev[dev]
            slot = next(n for n in range(32) if n not in d["slots"])
            d["slots"][slot] = keyfile
            return 0, "", ""
        if sub == "luksKillSlot":
            dev, slot = rest[-2], int(rest[-1])
            self.dev[dev]["slots"].pop(slot, None)
            return 0, "", ""
        if sub == "luksRemoveKey":
            dev = rest[-1]
            d = self.dev[dev]
            for n, pw in sorted(d["slots"].items()):
                if pw == input:
                    del d["slots"][n]
                    return 0, "", ""
            return 2, "", "No key"
        if sub == "luksErase":
            self.erased.append(rest[-1])
            self.dev[rest[-1]]["slots"].clear()
            return 0, "", ""
        if sub == "isLuks":
            return (0, "", "") if rest[-1] in self.dev else (1, "", "")
        if sub == "luksUUID":
            return 0, self.dev[rest[-1]]["uuid"] + "\n", ""
        if sub == "resize":
            return 0, "", ""
        raise AssertionError(f"unexpected cryptsetup {a}")


@pytest.fixture()
def env(tmp_path):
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
    cfg = sv.Config(
        meta_dir=meta,
        vaults_root=tmp_path / "vaults",
        primary_mount=tmp_path / "primary-mnt",
        vault_bin="/usr/local/bin/stickllm-vault",
        settings_bin="/usr/local/bin/stickllm-usb-settings",
        owner_user="no-such-user-stickllm",
    )
    vs = sv.Vaults(cfg, runner, now=lambda: 1_700_000_000)
    return vs, runner, tmp_path, pblob


def add(vs, tmp, name, role="models", label=None):
    res = vs.add(str(tmp / name), 1, label or name, role, "ADD-VAULT", OLD)
    assert res["ok"], res
    return res["vault"]["id"], Path(res["vault"]["blob"])


def no_secret_leaks(runner):
    for argv, _, envd in runner.calls:
        for s in (OLD, NEW):
            assert all(s not in x for x in argv), f"passcode in argv: {argv[:3]}"
            if envd:
                assert all(s not in str(v) for v in envd.values()), "passcode in env"


def test_migration_single_vault_moves_no_data(env):
    vs, runner, tmp, pblob = env
    before = (pblob.stat().st_mtime_ns, pblob.stat().st_size)
    r = vs.migrate()
    assert r == {"ok": True, "migrated": True, "count": 1}
    doc = json.loads((tmp / "meta/vaults.json").read_text())
    assert doc["vaults"][0]["id"] == "primary" and doc["vaults"][0]["primary"] is True
    assert "blob" not in doc["vaults"][0], "primary blob stays in vault-meta/container"
    assert (pblob.stat().st_mtime_ns, pblob.stat().st_size) == before
    assert vs.migrate()["migrated"] is False
    lst = vs.list()["vaults"]
    assert lst[0]["blob"] == str(pblob) and lst[0]["role"] == "both"


def test_add_requires_confirm_and_main_passcode(env):
    vs, runner, tmp, _ = env
    with pytest.raises(sv.VaultError, match="ADD-VAULT"):
        vs.add(str(tmp / "x"), 1, "x", "models", "yes", OLD)
    with pytest.raises(sv.VaultError, match="wrong passcode"):
        vs.add(str(tmp / "x"), 1, "x", "models", "ADD-VAULT", "not the passcode")
    assert not list((tmp / "x").glob("*.img")) if (tmp / "x").exists() else True
    vid, blob = add(vs, tmp, "big1")
    assert blob.is_file() and blob.parent == tmp / "big1"
    assert runner.opens(str(blob), OLD)
    assert runner.mappers[f"stickllm-vault-{vid}"] == str(blob)
    assert str(tmp / "vaults" / vid) in runner.mounts
    no_secret_leaks(runner)


def test_add_failure_removes_only_new_blob(env):
    vs, runner, tmp, pblob = env
    (tmp / "keep").mkdir()
    (tmp / "keep" / "user-file.gguf").write_bytes(b"x")
    orig = runner._crypt

    def boom(a, input, keyfile):
        if a[0] == "luksFormat":
            return 1, "", "format failed"
        return orig(a, input, keyfile)

    runner._crypt = boom
    with pytest.raises(sv.VaultError, match="luksFormat failed"):
        vs.add(str(tmp / "keep"), 1, "k", "models", "ADD-VAULT", OLD)
    assert sorted(p.name for p in (tmp / "keep").iterdir()) == ["user-file.gguf"]
    assert pblob.is_file()


def test_unlock_all_reports_missing_vault_without_blocking_others(env):
    vs, runner, tmp, _ = env
    a, ablob = add(vs, tmp, "a")
    b, bblob = add(vs, tmp, "b")
    vs.lock_extras()
    runner.mounts.clear()
    bblob.rename(bblob.with_suffix(".away"))
    res = vs.unlock_all(OLD)
    by = {v["id"]: v for v in res["vaults"]}
    assert by["primary"]["ok"] and by[a]["ok"] and by[a]["state"] == "unlocked"
    assert by[b]["state"] == "missing" and not by[b]["ok"]
    doc = vs.load()
    assert all(int(v.get("unlock_fails") or 0) == 0 for v in doc["vaults"]), "missing drive is not a wrong passcode"
    assert vs.models_dirs() == [str(tmp / "vaults" / a / "models")]
    no_secret_leaks(runner)


def test_wrong_pin_wipe_hits_named_vault_only(env):
    vs, runner, tmp, pblob = env
    a, ablob = add(vs, tmp, "a")
    b, bblob = add(vs, tmp, "b")
    vs.lock_extras()
    runner.mounts.clear()
    doc = vs.load()
    for v in doc["vaults"]:
        if v["id"] == a:
            v["wipe_after"] = 2
    vs.save(doc)
    runner.dev[str(bblob)]["slots"] = {0: "other pass 9"}  # b not on this passcode
    runner.dev[str(ablob)]["slots"] = {0: "other pass 9"}
    for _ in range(2):
        vs.unlock_extras(OLD)
    assert runner.erased == [str(ablob)]
    st = {v["id"]: v for v in vs.load()["vaults"]}
    assert st[a]["wiped"] is True and not st[b].get("wiped")
    assert st[b]["unlock_fails"] == 2
    assert runner.opens(str(pblob), OLD)


def test_rekey_all_vaults_and_settings(env):
    vs, runner, tmp, pblob = env
    a, ablob = add(vs, tmp, "a")
    b, bblob = add(vs, tmp, "b", role="data")
    runner.settings_part = "/dev/sdz3"
    runner.luks("/dev/sdz3", OLD)
    res = vs.rekey(OLD, NEW)
    assert res["ok"] and res["warnings"] == []
    assert set(res["rekeyed"]) == {"primary", a, b, "usb-settings"}
    for dev in (str(pblob), str(ablob), str(bblob), "/dev/sdz3"):
        assert runner.opens(dev, NEW) and not runner.opens(dev, OLD), dev
    no_secret_leaks(runner)


def test_rekey_rolls_back_when_one_vault_fails(env):
    vs, runner, tmp, pblob = env
    a, ablob = add(vs, tmp, "a")
    b, bblob = add(vs, tmp, "b")
    runner.fail.add(("luksAddKey", str(bblob)))
    slots_before = {d: dict(v["slots"]) for d, v in runner.dev.items()}
    res = vs.rekey(OLD, NEW)
    assert res["ok"] is False and "nothing changed" in res["error"]
    for dev in (str(pblob), str(ablob), str(bblob)):
        assert runner.opens(dev, OLD) and not runner.opens(dev, NEW), dev
    assert {d: v["slots"] for d, v in runner.dev.items()} == slots_before
    no_secret_leaks(runner)


def test_rekey_refuses_when_a_vault_is_not_connected(env):
    vs, runner, tmp, pblob = env
    a, ablob = add(vs, tmp, "a")
    ablob.rename(ablob.with_suffix(".away"))
    with pytest.raises(sv.VaultError, match="not connected"):
        vs.rekey(OLD, NEW)
    assert runner.opens(str(pblob), OLD) and not runner.opens(str(pblob), NEW)


def test_rekey_wrong_old_passcode_changes_nothing(env):
    vs, runner, tmp, pblob = env
    add(vs, tmp, "a")
    with pytest.raises(sv.VaultError, match="does not open"):
        vs.rekey("wrong wrong 1", NEW)
    assert not any(c[0][1] == "luksAddKey" for c in runner.calls if Path(c[0][0]).name == "cryptsetup")


def test_delete_removes_named_vault_only(env):
    vs, runner, tmp, pblob = env
    a, ablob = add(vs, tmp, "a")
    b, bblob = add(vs, tmp, "b")
    with pytest.raises(sv.VaultError, match="DELETE_VAULT"):
        vs.delete(a, "delete", OLD)
    with pytest.raises(sv.VaultError, match="wrong passcode"):
        vs.delete(a, "DELETE_VAULT", "bad pass 123")
    assert ablob.is_file()
    vs.delete(a, "DELETE_VAULT", OLD)
    assert not ablob.exists() and bblob.is_file() and pblob.is_file()
    assert [v["id"] for v in vs.load()["vaults"]] == ["primary", b]
    with pytest.raises(sv.VaultError, match="main vault"):
        vs.delete("primary", "DELETE_VAULT", OLD)


def test_move_copies_verifies_then_switches(env):
    vs, runner, tmp, _ = env
    a, ablob = add(vs, tmp, "a")
    res = vs.move(a, str(tmp / "elsewhere"), "MOVE-VAULT", OLD)
    new = tmp / "elsewhere" / ablob.name
    assert res["ok"] and new.is_file() and not ablob.exists()
    assert vs.load()["vaults"][1]["blob"] == str(new)
    assert res["unlock"]["ok"] and runner.mappers[f"stickllm-vault-{a}"] == str(new)
    assert not list((tmp / "elsewhere").glob("*.part"))


def test_grow_extra_checks_free_space(env):
    vs, runner, tmp, _ = env
    a, ablob = add(vs, tmp, "a")
    size = ablob.stat().st_size
    vs.grow(a, 1, "GROW-VAULT", OLD)
    assert ablob.stat().st_size == size + sv.GIB
    with pytest.raises(sv.VaultError, match="not enough free space"):
        vs.grow(a, 10**7, "GROW-VAULT", OLD)
    assert ablob.stat().st_size == size + sv.GIB


def test_cli_reads_passcode_from_stdin_only():
    src = LIB.read_text(encoding="utf-8")
    assert "--passcode" not in src and "--pass" not in src.replace("--test-passphrase", "")
    assert "os.environ.get(\"STICKLLM_VAULT_PASS\"" not in src
    assert re.search(r"sys\.stdin\.readline", src)
    # Nothing here ever targets a block device for formatting.
    assert "_assert_blob_file(blob)" in src.split("def add", 1)[1].split("luksFormat", 1)[0]


def test_control_and_scripts_never_put_passcode_in_env():
    ctl = (ROOT / "overlay/usr/local/bin/stickllm-control").read_text(encoding="utf-8")
    vault = (ROOT / "overlay/usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
    sets = (ROOT / "overlay/usr/local/bin/stickllm-usb-settings").read_text(encoding="utf-8")
    assert 'env["STICKLLM_VAULT_PASS"]' not in ctl
    assert 'env["STICKLLM_VAULT_PASS2"]' not in ctl
    assert "STICKLLM_VAULT_PASS:-" not in vault and "STICKLLM_VAULT_PASS2" not in vault
    assert 'STICKLLM_VAULT_PASS="$pass"' not in vault
    assert "STICKLLM_VAULT_PASS:-" not in sets
    # rekey-vault-pass no longer writes the passcode to a temp file
    rk = sets.split("cmd_rekey_vault_pass()", 1)[1].split("\n}\n", 1)[0]
    assert "mktemp" not in rk and "<(printf" in rk
    # vault cap is free space, not 2000 GiB / 500 GiB
    assert "MAX_SIZE_GB=2000" not in vault and "add_gb <= 500" not in vault
