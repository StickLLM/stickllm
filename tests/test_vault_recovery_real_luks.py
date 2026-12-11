"""Item 33 against real LUKS2 headers on throwaway image files.

Runs only on Linux as root with cryptsetup (e.g. WSL). Every image is a sparse
file under pytest's tmp_path; no block device, loop device or real vault is
touched. Real cryptsetup does the header work (luksFormat, luksAddKey,
luksKillSlot, luksRemoveKey, luksDump, test-passphrase). Device-mapper open,
mount and the stickllm-vault helper are stood in for, since they need a kernel
mapping. Fast pbkdf2 keeps each slot quick; the product uses argon2id.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fcntl", reason="stickllm_vaults is Linux-only (fcntl)")

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay/usr/local/lib/stickllm_vaults.py"
_spec = importlib.util.spec_from_file_location("stickllm_vaults_real", LIB)
sv = importlib.util.module_from_spec(_spec)
sys.modules["stickllm_vaults_real"] = sv
_spec.loader.exec_module(sv)

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("cryptsetup") is None or os.geteuid() != 0,
    reason="needs Linux, root and cryptsetup (header ops on image files only)",
)

OLD = "correct horse 1"
NEW = "battery staple 2"
PHRASE = "abandon ability able about above absent absorb abstract absurd abuse access accident"
PHRASE2 = "zoo zone youth young yellow year wrong write wrist wrap worth world"
R = hashlib.sha256(PHRASE.encode()).hexdigest()
R2 = hashlib.sha256(PHRASE2.encode()).hexdigest()
FAST = ["--pbkdf", "pbkdf2", "--pbkdf-force-iterations", "1000"]
REAL = {"luksFormat", "luksAddKey", "luksKillSlot", "luksRemoveKey", "luksDump", "isLuks",
        "luksUUID", "luksErase"}


class Crash(Exception):
    pass


class HybridRunner(sv.Runner):
    def __init__(self, tmp: Path):
        self.tmp = tmp.resolve()
        self.mounts: set[str] = set()
        self.mappers: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.crash_after: tuple[str, str] | None = None

    def _inside_tmp(self, argv: list[str]) -> None:
        for a in argv:
            if a.startswith("/") and not a.startswith("/dev/fd/") and not a.startswith("/usr/"):
                assert Path(a).resolve().is_relative_to(self.tmp), f"outside the test dir: {a}"
            assert not a.startswith("/dev/sd") and not a.startswith("/dev/nvme") \
                and not a.startswith("/dev/loop"), f"block device: {a}"

    def run(self, argv, *, input=None, keyfile=None, env=None, timeout=600):
        a = list(argv)
        self.calls.append(a)
        tool = Path(a[0]).name
        if tool == "cryptsetup":
            sub = a[1]
            if sub == "open" and "--test-passphrase" not in a:
                dev, mapper = a[-2], a[-1]
                test = [x for x in a if x != mapper]
                test.insert(2, "--test-passphrase")
                rc, out, err = self._real(test, input, keyfile, timeout)
                if rc == 0:
                    self.mappers[mapper] = dev
                return rc, out, err
            if sub == "status":
                return (0, "", "") if a[-1] in self.mappers else (4, "", "")
            if sub == "close":
                self.mappers.pop(a[-1], None)
                return 0, "", ""
            if sub == "resize":
                return 0, "", ""
            if sub == "open" or sub in REAL:
                if sub in ("luksFormat", "luksAddKey"):
                    if "--pbkdf" in a:
                        i = a.index("--pbkdf")
                        del a[i:i + 2]
                    a[2:2] = FAST
                rc, out, err = self._real(a, input, keyfile, timeout)
                dev = a[-2] if sub == "luksAddKey" else a[-1]
                if self.crash_after == (sub, dev):
                    self.crash_after = None
                    raise Crash("power cut")
                return rc, out, err
            raise AssertionError(f"unexpected cryptsetup {a}")
        if tool == "findmnt":
            return (0, a[-1], "") if a[-1] in self.mounts else (1, "", "")
        if tool == "mount":
            self.mounts.add(a[-1])
            return 0, "", ""
        if tool == "umount":
            self.mounts.discard(a[-1])
            return 0, "", ""
        if tool in ("sync", "mkfs.ext4", "resize2fs"):
            return 0, "", ""
        if tool == "stickllm-vault":
            if a[1] == "check-root":
                folder = Path(a[-1])
                folder.mkdir(parents=True, exist_ok=True)
                st = os.statvfs(folder)
                return 0, json.dumps({"ok": True, "root": str(folder), "fstype": "ext4",
                                      "sparse": True, "free": st.f_bavail * st.f_frsize,
                                      "reserve_mib": 1}) + "\n", ""
            if a[1] == "host-mount":
                return 1, "", "not connected"
            if a[1] == "unlock":
                blob = (self.tmp / "meta/container").read_text().strip()
                pw = (input or "").rstrip("\n")
                if opens(blob, pw):
                    self.mounts.add(str(self.tmp / "primary-mnt"))
                    return 0, "", ""
                return 1, "", "wrong passcode"
        if tool == "stickllm-usb-settings":
            return 3, "", ""
        raise AssertionError(f"unexpected command {a}")

    def _real(self, a, input, keyfile, timeout):
        self._inside_tmp(a)
        return super().run(a, input=input, keyfile=keyfile, timeout=timeout)


def cs(*args, key: str | None = None, check=True) -> subprocess.CompletedProcess:
    argv = ["cryptsetup", *args]
    if key is not None:
        argv.insert(2, "--key-file=-")
    return subprocess.run(argv, input=key, capture_output=True, text=True, check=check)


def opens(dev: str, key: str, slot: int | None = None) -> bool:
    extra = ["--key-slot", str(slot)] if slot is not None else []
    return cs("open", "--test-passphrase", *extra, dev, key=key, check=False).returncode == 0


def nslots(dev: str) -> int:
    out = cs("luksDump", dev).stdout
    body = out.split("Keyslots:", 1)[1].split("Tokens:", 1)[0]
    return sum(1 for ln in body.splitlines() if ln[:4].strip().rstrip(":").isdigit()
               and ln.rstrip().endswith("luks2"))


def header_sha(dev: str) -> str:
    with open(dev, "rb") as fh:
        return hashlib.sha256(fh.read(16 << 20)).hexdigest()


def make_luks(path: Path, pw: str, size_mib: int = 40) -> None:
    with open(path, "wb") as fh:
        fh.truncate(size_mib << 20)
    cs("luksFormat", "--type", "luks2", *FAST, "--batch-mode", str(path), key=pw)


def add_key(dev: str, auth: str, new_key_file: Path) -> None:
    cs("luksAddKey", *FAST, "--batch-mode", dev, str(new_key_file), key=auth)


@pytest.fixture()
def env(tmp_path):
    meta = tmp_path / "meta"
    meta.mkdir()
    (tmp_path / "primary-mnt").mkdir()
    (tmp_path / "ssd").mkdir()
    pblob = tmp_path / "ssd" / "stickllm-vault.img"
    keyfile = tmp_path / "data" / "vault.key"
    keyfile.parent.mkdir()
    keyfile.write_bytes(os.urandom(64))
    # Main vault as stickllm-vault setup leaves it: passcode, stick key file, phrase.
    make_luks(pblob, OLD)
    add_key(str(pblob), OLD, keyfile)
    rk = tmp_path / ".rk"
    rk.write_text(R)
    add_key(str(pblob), OLD, rk)
    rk.unlink()
    (meta / "container").write_text(str(pblob) + "\n")
    runner = HybridRunner(tmp_path)
    cfg = sv.Config(meta_dir=meta, vaults_root=tmp_path / "vaults",
                    primary_mount=tmp_path / "primary-mnt",
                    vault_bin="/usr/local/bin/stickllm-vault",
                    settings_bin="/usr/local/bin/stickllm-usb-settings",
                    owner_user="no-such-user-stickllm", keyfile_paths=(str(keyfile),))
    vs = sv.Vaults(cfg, runner, now=lambda: 1_700_000_000, gen_phrase=lambda: PHRASE2)
    return vs, runner, tmp_path, pblob


def legacy_extra(vs, tmp, name="old1aaaa"):
    d = tmp / name
    d.mkdir()
    blob = d / f"stickllm-vault-{name}.img"
    make_luks(blob, OLD)
    vs.migrate()
    doc = vs.load()
    doc["vaults"].append({"id": name, "label": name, "role": "models", "blob": str(blob),
                          "created": 1, "wipe_after": 0, "unlock_fails": 0})
    vs.save(doc)
    return blob


def relock(vs, runner, tmp):
    vs.lock_extras()
    runner.mounts.clear()
    runner.mounts.add(str(tmp / "primary-mnt"))


def test_real_migration_adds_one_slot_and_keeps_the_passcode_slot(env):
    vs, runner, tmp, pblob = env
    blob = legacy_extra(vs, tmp)
    runner.mounts.add(str(tmp / "primary-mnt"))
    vs.write_escrow(R, [])
    before = header_sha(str(blob))
    out = vs.unlock_all("wrong wrong 1")
    assert not out["ok"] and header_sha(str(blob)) == before, "wrong passcode: header untouched"
    assert vs.ensure_recovery_all(OLD, dry_run=True)["vaults"] == [{"id": "primary", "recovery": "ok"}]
    assert header_sha(str(blob)) == before
    out = vs.unlock_all(OLD)
    assert {v["id"]: v for v in out["vaults"]}["old1aaaa"]["recovery"] == "added"
    assert nslots(str(blob)) == 2
    assert opens(str(blob), OLD, slot=0), "original passcode slot unchanged"
    assert opens(str(blob), R) and not opens(str(blob), R, slot=0)
    relock(vs, runner, tmp)
    after = header_sha(str(blob))
    out = vs.unlock_all(OLD)
    assert {v["id"]: v for v in out["vaults"]}["old1aaaa"]["recovery"] == "ok"
    assert header_sha(str(blob)) == after, "already migrated: header not rewritten"
    assert not any(c[1] in ("luksKillSlot", "luksRemoveKey", "luksErase") for c in runner.calls
                   if Path(c[0]).name == "cryptsetup")


def test_real_interrupted_migration_resumes_without_a_second_slot(env):
    vs, runner, tmp, _ = env
    blob = legacy_extra(vs, tmp)
    runner.mounts.add(str(tmp / "primary-mnt"))
    vs.write_escrow(R, [])
    runner.crash_after = ("luksAddKey", str(blob))
    with pytest.raises(Crash):
        vs.unlock_all(OLD)
    assert nslots(str(blob)) == 2 and opens(str(blob), R)
    relock(vs, runner, tmp)
    out = vs.unlock_all(OLD)
    assert {v["id"]: v for v in out["vaults"]}["old1aaaa"]["recovery"] == "ok"
    assert nslots(str(blob)) == 2


def test_real_enroll_then_rekey_recover_and_new_phrase(env):
    vs, runner, tmp, pblob = env
    blob = legacy_extra(vs, tmp)
    runner.mounts.add(str(tmp / "primary-mnt"))
    out = vs.unlock_all(OLD)
    assert out["recovery_needs_phrase"] and nslots(str(blob)) == 1
    with pytest.raises(sv.VaultError):
        vs.enroll_recovery(PHRASE2, OLD)
    assert nslots(str(blob)) == 1
    assert vs.enroll_recovery(PHRASE, OLD)["ok"]
    assert opens(str(blob), R) and opens(str(blob), OLD)

    added = vs.add(str(tmp / "new"), 1, "new", "models", "ADD-VAULT", OLD)
    nblob = added["vault"]["blob"]
    assert added["recovery"] == "ok" and opens(nblob, R) and nslots(nblob) == 2

    res = vs.rekey(OLD, NEW)
    assert res["ok"] and res["warnings"] == []
    for dev in (str(pblob), str(blob), nblob):
        assert opens(dev, NEW) and not opens(dev, OLD) and opens(dev, R), dev

    vs.lock_extras()
    runner.mounts.clear()
    pkeys = header_sha(str(pblob))
    with pytest.raises(sv.VaultError):
        vs.recover(PHRASE2, OLD)
    assert header_sha(str(pblob)) == pkeys
    res = vs.recover(PHRASE, OLD)
    assert res["ok"] and res["warnings"] == [] and res["unlock"]["ok"]
    for dev in (str(pblob), str(blob), nblob):
        assert opens(dev, OLD) and not opens(dev, NEW) and opens(dev, R), dev
    assert nslots(str(pblob)) == 3, "passcode + stick key file + phrase"

    res = vs.reset_phrase(OLD, "NEW-PHRASE")
    assert res["ok"] and res["recovery_phrase"] == PHRASE2 and res["warnings"] == []
    for dev in (str(pblob), str(blob), nblob):
        assert opens(dev, R2) and not opens(dev, R) and opens(dev, OLD), dev
    assert vs.verify_keys(OLD, PHRASE2)["ok"]
    assert vs.verify_keys()["ok"]


def test_real_rollback_leaves_every_header_as_it_was(env):
    vs, runner, tmp, pblob = env
    runner.mounts.add(str(tmp / "primary-mnt"))
    vs.write_escrow(R, [])
    a = vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", OLD)["vault"]["blob"]
    b = vs.add(str(tmp / "b"), 1, "b", "models", "ADD-VAULT", OLD)["vault"]["blob"]
    real_run = runner.run

    def fail_b(argv, **kw):
        if Path(argv[0]).name == "cryptsetup" and argv[1] == "luksAddKey" and argv[-2] == b:
            return 1, "", "simulated write failure"
        return real_run(argv, **kw)

    runner.run = fail_b
    slots_before = {d: nslots(d) for d in (str(pblob), a, b)}
    res = vs.rekey(OLD, NEW)
    assert res["ok"] is False and "nothing changed" in res["error"]
    for d in (str(pblob), a, b):
        assert nslots(d) == slots_before[d] and opens(d, OLD) and not opens(d, NEW), d
    res = vs.reset_phrase(OLD, "NEW-PHRASE")
    assert res["ok"] is False
    for d in (str(pblob), a, b):
        assert nslots(d) == slots_before[d] and opens(d, R) and not opens(d, R2), d
