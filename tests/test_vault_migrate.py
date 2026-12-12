"""VM1 / ISS-130: vault move between USB and SSD (engine, wiring, UI)."""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay/usr/local/lib/stickllm_vault_migrate.py"
VAULT = ROOT / "overlay/usr/local/bin/stickllm-vault"
BOOT = ROOT / "overlay/usr/local/bin/stickllm-vault-boot"
CTL = ROOT / "overlay/usr/local/bin/stickllm-control"
APP = ROOT / "ui/app.js"
OV_APP = ROOT / "overlay/opt/stickllm/ui/app.js"
HTML = ROOT / "ui/index.html"
OV_HTML = ROOT / "overlay/opt/stickllm/ui/index.html"

PASS = "correct horse battery"


def _load_lib():
    name = "stickllm_vault_migrate_under_test"
    spec = importlib.util.spec_from_file_location(name, LIB)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


mig = _load_lib()


def _digest(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


class FakeMachine(mig.Host):
    """A tiny in-memory Linux box: LUKS blobs, mappers, mounts, rsync."""

    def __init__(self, root: Path, cfg):
        self.root = root
        self.cfg = cfg
        self.mappers = {}        # mapper name -> inode
        self.mounts = {}         # mountpoint str -> inode
        self.ro = set()
        self.calls = []
        self.hooks = []
        self.hook_stdin = []
        self.fstypes = {}        # path prefix -> fstype
        self.free = {}           # path prefix -> free bytes
        self.vault_used = 1000
        self.unsafe = set()
        self.fail = {}           # key -> remaining failures (int) or True
        self.alive = set()
        self.spawned = []
        self.cancel_after_progress = False
        self.rsync_rc = 0
        self.rsync_tail = ""
        self.fsck_rc = 0
        self.stream_started = False

    # content ----------------------------------------------------------
    def content(self, ino) -> Path:
        d = self.root / "contents" / str(ino)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def ino(self, path: Path) -> int:
        return os.stat(path).st_ino

    def make_vault(self, blob: Path, files: dict, passphrase=PASS, recovery=True):
        blob.parent.mkdir(parents=True, exist_ok=True)
        header = {"slots": [_digest(passphrase)], "recovery": recovery}
        blob.write_bytes(b"LUKS:" + json.dumps(header).encode() + b"\n" + b"\0" * 64)
        ino = self.ino(blob)
        c = self.content(ino)
        for rel, data in files.items():
            p = c / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(data)
        return ino

    def open_live(self, blob: Path):
        ino = self.ino(blob)
        self.mappers[self.cfg.mapper_name] = ino
        self.mounts[str(self.cfg.mnt)] = ino
        return ino

    def header(self, blob: Path):
        raw = Path(blob).read_bytes()
        if not raw.startswith(b"LUKS:"):
            return None
        return json.loads(raw[5:raw.index(b"\n")])

    def _should_fail(self, key) -> bool:
        v = self.fail.get(key)
        if not v:
            return False
        if v is True:
            return True
        self.fail[key] = v - 1
        return True

    # Host interface ----------------------------------------------------
    def is_mount(self, path):
        return str(path) in self.mounts

    def fstype(self, path):
        best = ""
        for pre, ft in self.fstypes.items():
            if str(path).startswith(pre) and len(pre) >= len(best):
                best = pre
        return self.fstypes.get(best, "ext4")

    def disk_usage(self, path):
        if str(path) == str(self.cfg.mnt):
            return (10_000, self.vault_used, 9_000)
        best, val = "", 10**9
        for pre, free in self.free.items():
            if str(path).startswith(pre) and len(pre) >= len(best):
                best, val = pre, free
        return (10**9, 0, val)

    def pid_alive(self, pid):
        return pid in self.alive

    def kill(self, pid, sig):
        self.calls.append(("kill", pid, int(sig)))

    def spawn_detached(self, argv, stdin_bytes, unit, log_path):
        self.spawned.append({"argv": list(argv), "stdin": stdin_bytes, "unit": unit})
        self.alive.add(4242)
        return 4242

    def stream(self, cmd, on_text, should_cancel):
        self.calls.append(tuple(cmd))
        src = Path(cmd[-2].rstrip("/"))
        dst = Path(cmd[-1].rstrip("/"))
        s_ino = self.mounts[str(src)]
        d_ino = self.mounts[str(dst)]
        sd, dd = self.content(s_ino), self.content(d_ino)
        on_text("      1,000  50%   10.0MB/s    0:00:01\r")
        if self.cancel_after_progress:
            self.cancel_after_progress = False
            should_cancel_flag.append(True)
        if should_cancel():
            return -15, ""
        if self.rsync_rc:
            return self.rsync_rc, self.rsync_tail
        shutil.copytree(sd, dd, dirs_exist_ok=True)
        on_text("      2,000 100%   10.0MB/s    0:00:02 (xfr#1, to-chk=0/1)\n")
        return 0, ""

    def run(self, cmd, input_text=None, timeout=None):
        cmd = list(cmd)
        self.calls.append(tuple(cmd))
        prog = cmd[0]
        R = mig.Result
        if prog == self.cfg.vault_bin:
            return self._hook(cmd[2:], input_text)
        if prog == "cryptsetup":
            return self._cryptsetup(cmd[1:], input_text)
        if prog == "mkfs.ext4":
            if self._should_fail("mkfs"):
                return R(1, "", "mkfs failed")
            name = cmd[-1].split("/")[-1]
            self.content(self.mappers[name]).mkdir(parents=True, exist_ok=True)
            return R(0)
        if prog == "e2fsck":
            return R(self.fsck_rc, "", "")
        if prog == "mount":
            if cmd[1] == "-o":
                if "remount,ro" in cmd[2]:
                    if self._should_fail("remount_ro"):
                        return R(32, "", "busy")
                    self.ro.add(cmd[3])
                else:
                    self.ro.discard(cmd[3])
                return R(0)
            dev, mp = cmd[1], cmd[2]
            name = dev.split("/")[-1]
            if name not in self.mappers or self._should_fail("mount:" + name):
                return R(32, "", "mount failed")
            self.mounts[mp] = self.mappers[name]
            return R(0)
        if prog == "umount":
            mp = cmd[1]
            if self._should_fail("umount:" + mp) or mp not in self.mounts:
                return R(32, "", "target is busy")
            del self.mounts[mp]
            self.ro.discard(mp)
            return R(0)
        if prog == "sync":
            return R(0)
        if prog == "findmnt":
            return R(0, self.fstype(cmd[-1]) + "\n")
        return R(127, "", "unknown " + prog)

    def _cryptsetup(self, a, pw):
        R = mig.Result
        op = a[0]
        if op == "isLuks":
            return R(0 if self.header(a[1]) else 1)
        if op == "luksHeaderBackup":
            if self._should_fail("luksHeaderBackup"):
                return R(1, "", "nope")
            Path(a[3]).write_text(json.dumps(self.header(a[1])))
            return R(0)
        if op == "luksHeaderRestore":
            h = Path(a[4]).read_text()
            Path(a[2]).write_bytes(b"LUKS:" + h.encode() + b"\n" + b"\0" * 8)
            return R(0)
        if op == "luksFormat":
            Path(a[-1]).write_bytes(b"LUKS:" + json.dumps({"slots": [_digest(pw)], "recovery": False}).encode() + b"\n")
            return R(0)
        if op == "luksAddKey":
            blob = a[-2]
            h = self.header(blob)
            h["slots"].append("keyfile")
            Path(blob).write_bytes(b"LUKS:" + json.dumps(h).encode() + b"\n")
            return R(0)
        if op == "open":
            test = "--test-passphrase" in a
            rest = [x for x in a[1:] if not x.startswith("--") and x != "luks2"]
            blob = rest[0]
            name = None if test else rest[1]
            h = self.header(blob)
            if h is None or _digest(pw or "") not in h["slots"]:
                return R(2, "", "No key available")
            if test:
                return R(0)
            if self._should_fail("open:" + name):
                return R(5, "", "open failed")
            self.mappers[name] = self.ino(Path(blob))
            return R(0)
        if op == "close":
            name = a[1].split("/")[-1]
            ino = self.mappers.get(name)
            if ino is None or self._should_fail("close:" + name):
                return R(4, "", "not active")
            if ino in self.mounts.values():
                return R(5, "", "busy")
            del self.mappers[name]
            return R(0)
        if op == "status":
            return R(0 if a[1].split("/")[-1] in self.mappers else 4)
        return R(1, "", "unknown cryptsetup op " + op)

    def _hook(self, a, stdin):
        R = mig.Result
        op = a[0]
        self.hooks.append((op, tuple(a[1:])))
        if op == "check-root":
            if a[1] in self.unsafe:
                return R(1, "", "stickllm-vault: refusing system path")
            return R(0, "ok\n")
        if op == "write-meta":
            meta = self.cfg.meta_dir(self)
            meta.mkdir(parents=True, exist_ok=True)
            (meta / "root").write_text(a[1] + "\n")
            (meta / "container").write_text(a[2] + "\n")
            return R(0, "ok\n")
        if op == "sync-settings":
            self.hook_stdin.append(stdin)
        return R(0, "ok\n")


should_cancel_flag = []


@pytest.fixture(autouse=True)
def _small_gib(monkeypatch):
    monkeypatch.setattr(mig, "GIB", 1 << 12)
    monkeypatch.setattr(mig, "MIB", 1 << 6)
    should_cancel_flag.clear()


@pytest.fixture
def box(tmp_path):
    cfg = mig.Config(
        run=str(tmp_path / "run"),
        mnt=str(tmp_path / "mnt-vault"),
        mapper_name="stickllm-vault",
        data_mnt=str(tmp_path / "data"),
        meta_dir=str(tmp_path / "data" / "vault-meta"),
        vault_bin="/fake/stickllm-vault",
        keyfile=str(tmp_path / "data" / "vault.key"),
        reserve_bytes=4096,
    )
    m = FakeMachine(tmp_path, cfg)
    cfg.run.mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "ssd" / "stick").mkdir(parents=True)
    m.mounts[str(cfg.data_mnt)] = 1
    m.fstypes[str(tmp_path / "data")] = "ext4"
    m.fstypes[str(tmp_path / "ssd")] = "ext4"
    m.free[str(tmp_path / "data")] = 10**9
    m.free[str(tmp_path / "ssd")] = 10**9
    return m


def _src_on_usb(box, files=None):
    cfg = box.cfg
    blob = cfg.data_mnt / "vault" / mig.BLOB_NAME
    box.make_vault(blob, files or {"chats/a.txt": "hello", "settings/s.json": "{}"})
    box.open_live(blob)
    meta = cfg.meta_dir(box)
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "container").write_text(str(blob) + "\n")
    (meta / "root").write_text(str(blob.parent) + "\n")
    (cfg.keyfile(box)).write_text("keyfilebytes")
    return blob


def _mover(box):
    return mig.Mover(box.cfg, box)


def _run_job(box, mover, kind, dst, size, replace=False, job_id="job1", pw=PASS):
    st = {"job_id": job_id, "state": "starting", "pid": 4242, "started": 1, "new_size_gib": size}
    mig.atomic_write_json(box.cfg.state_file, st)
    box.alive.add(4242)
    return mover.run_job(job_id, kind, str(dst), size, replace, pw)


def _blobs(folder: Path):
    return sorted(p.name for p in folder.iterdir() if p.is_file())


# --------------------------------------------------------------------------
# preflight
# --------------------------------------------------------------------------


def test_preflight_ssd_ok(box, tmp_path):
    _src_on_usb(box)
    pf = _mover(box).preflight("ssd", str(tmp_path / "ssd" / "stick"))
    assert pf["ok"], pf
    assert pf["dest"]["blob"].endswith("stickllm-vault.img")
    assert pf["dest"]["new_size_gib"] >= 1
    assert pf["needs_replace"] is False
    assert pf["confirm_word"] == "MOVE-VAULT"


def test_preflight_requires_unlocked_vault(box, tmp_path):
    _src_on_usb(box)
    del box.mounts[str(box.cfg.mnt)]
    pf = _mover(box).preflight("ssd", str(tmp_path / "ssd" / "stick"))
    assert not pf["ok"] and pf["error_code"] == "locked"


def test_preflight_only_two_kinds(box, tmp_path):
    _src_on_usb(box)
    pf = _mover(box).preflight("sync", str(tmp_path / "ssd" / "stick"))
    assert not pf["ok"] and pf["error_code"] == "bad_kind"


def test_preflight_ssd_destination_cannot_be_the_usb(box):
    _src_on_usb(box)
    pf = _mover(box).preflight("ssd", str(box.cfg.data_mnt / "other"))
    assert not pf["ok"] and pf["error_code"] == "not_ssd"


def test_preflight_usb_destination_must_be_data(box, tmp_path):
    blob = tmp_path / "ssd" / "stick" / mig.BLOB_NAME
    box.make_vault(blob, {"x": "1"})
    box.open_live(blob)
    meta = box.cfg.meta_dir(box)
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "container").write_text(str(blob) + "\n")
    mover = _mover(box)
    pf = mover.preflight("usb", str(tmp_path / "ssd" / "elsewhere"))
    assert not pf["ok"] and pf["error_code"] == "not_usb"
    pf = mover.preflight("usb", None)
    assert pf["ok"], pf
    assert pf["dest"]["folder"] == str(box.cfg.data_mnt / "vault")


def test_preflight_space_checked_sparse_and_nonsparse(box, tmp_path):
    _src_on_usb(box)
    ssd = str(tmp_path / "ssd")
    box.free[ssd] = 100
    pf = _mover(box).preflight("ssd", str(tmp_path / "ssd" / "stick"))
    assert not pf["ok"] and pf["error_code"] == "space"
    box.fstypes[ssd] = "exfat"
    box.free[ssd] = 5 * mig.GIB
    box.vault_used = 6 * mig.GIB
    pf = _mover(box).preflight("ssd", str(tmp_path / "ssd" / "stick"))
    assert not pf["ok"] and pf["error_code"] == "space"
    box.free[ssd] = 50 * mig.GIB
    pf = _mover(box).preflight("ssd", str(tmp_path / "ssd" / "stick"))
    assert pf["ok"], pf
    assert any("sparse" in w for w in pf["warnings"])


def test_preflight_fat32_limit(box, tmp_path):
    _src_on_usb(box)
    box.fstypes[str(tmp_path / "ssd")] = "vfat"
    box.vault_used = 5 * mig.GIB
    pf = _mover(box).preflight("ssd", str(tmp_path / "ssd" / "stick"))
    assert not pf["ok"] and pf["error_code"] == "fat32_limit"


def test_preflight_unsafe_root_refused(box, tmp_path):
    _src_on_usb(box)
    folder = str(tmp_path / "ssd" / "stick")
    box.unsafe.add(folder)
    pf = _mover(box).preflight("ssd", folder)
    assert not pf["ok"] and pf["error_code"] == "unsafe"
    assert "system path" in pf["error"]


def test_preflight_same_location_refused(box, tmp_path):
    blob = tmp_path / "ssd" / "stick" / mig.BLOB_NAME
    box.make_vault(blob, {"x": "1"})
    box.open_live(blob)
    meta = box.cfg.meta_dir(box)
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "container").write_text(str(blob) + "\n")
    pf = _mover(box).preflight("ssd", str(blob.parent))
    assert not pf["ok"] and pf["error_code"] == "same"


def test_preflight_reports_vault_already_at_destination(box, tmp_path):
    _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    box.make_vault(dest / mig.BLOB_NAME, {"old": "x"})
    pf = _mover(box).preflight("ssd", str(dest))
    assert pf["ok"] and pf["needs_replace"] is True
    assert ".backup-" in pf["dest"]["existing_vault"]["backup_to"]
    assert any("backup" in w for w in pf["warnings"])


# --------------------------------------------------------------------------
# start (passcode handling)
# --------------------------------------------------------------------------


def test_start_passcode_goes_on_stdin_only(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    res = _mover(box).start("ssd", str(dest), None, False, PASS)
    assert res["ok"], res
    sp = box.spawned[0]
    assert PASS.encode() in sp["stdin"]
    assert PASS not in " ".join(sp["argv"])
    assert "run" in sp["argv"]
    for p in (box.cfg.state_file,):
        assert PASS not in p.read_text()
    assert all(PASS not in " ".join(c) for c in box.calls if c and c[0] != "cryptsetup")
    assert src.exists()


def test_start_rejects_wrong_passcode_and_missing_passcode(box, tmp_path):
    _src_on_usb(box)
    dest = str(tmp_path / "ssd" / "stick")
    res = _mover(box).start("ssd", dest, None, False, "nope")
    assert res["ok"] is False and res["error_code"] == "bad_passcode"
    res = _mover(box).start("ssd", dest, None, False, "")
    assert res["ok"] is False and res["error_code"] == "no_passcode"
    assert not box.spawned


def test_start_requires_replace_confirmation(box, tmp_path):
    _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    box.make_vault(dest / mig.BLOB_NAME, {"old": "x"})
    res = _mover(box).start("ssd", str(dest), None, False, PASS)
    assert res["ok"] is False and res["error_code"] == "replace_required"
    assert not box.spawned
    res = _mover(box).start("ssd", str(dest), None, True, PASS)
    assert res["ok"], res
    assert "--replace" in box.spawned[0]["argv"]


def test_second_start_refused_while_one_is_running(box, tmp_path):
    _src_on_usb(box)
    dest = str(tmp_path / "ssd" / "stick")
    m = _mover(box)
    assert m.start("ssd", dest, None, False, PASS)["ok"]
    again = m.start("ssd", dest, None, False, PASS)
    assert again["ok"] is False and again["error_code"] == "busy"


# --------------------------------------------------------------------------
# full run
# --------------------------------------------------------------------------


def test_move_usb_to_ssd_end_to_end(box, tmp_path):
    cfg = box.cfg
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "done", out
    final = dest / mig.BLOB_NAME
    assert final.is_file()
    # One live vault: old blob renamed away, nothing left half-made.
    assert not src.exists()
    left = [n for n in _blobs(src.parent) if n.startswith(mig.BLOB_NAME)]
    assert len(left) == 1 and ".migrated-" in left[0]
    assert _blobs(dest) == [mig.BLOB_NAME]
    # Same keyslots, recovery slot carried by header clone.
    h = box.header(final)
    assert _digest(PASS) in h["slots"] and h["recovery"] is True
    assert out["recovery_phrase_carried"] is True
    # Live vault now is the moved one, mounted read-write, files present.
    assert cfg.mapper_name in box.mappers
    assert box.mappers[cfg.mapper_name] == box.ino(final)
    assert str(cfg.mnt) in box.mounts and str(cfg.mnt) not in box.ro
    live = box.content(box.mounts[str(cfg.mnt)])
    assert (live / "chats" / "a.txt").read_text() == "hello"
    assert (live / "settings" / "s.json").read_text() == "{}"
    # Pointers.
    meta = cfg.meta_dir(box)
    assert (meta / "container").read_text().strip() == str(final)
    assert (meta / "root").read_text().strip() == str(dest)
    ops = [h[0] for h in box.hooks]
    for needed in ("check-root", "stop-addons", "drop-view", "write-meta", "json-state", "sync-settings", "refresh-view"):
        assert needed in ops, ops
    assert ops.index("stop-addons") < ops.index("drop-view") < ops.index("write-meta") < ops.index("refresh-view")
    assert box.hook_stdin == [PASS + "\n"]
    # Side mapper and temp blob gone, journal closed.
    assert cfg.mig_mapper_name not in box.mappers
    assert not (dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)).exists()
    jr = json.loads((meta / "migration-journal.json").read_text())
    assert jr["phase"] == "done" and jr["outcome"] == "completed"
    assert PASS not in (meta / "migration-journal.json").read_text()
    st = json.loads(cfg.state_file.read_text())
    assert st["state"] == "done" and st["percent"] == 100
    assert PASS not in cfg.state_file.read_text()


def test_move_back_to_usb(box, tmp_path):
    blob = tmp_path / "ssd" / "stick" / mig.BLOB_NAME
    box.make_vault(blob, {"chats/a.txt": "hi"})
    box.open_live(blob)
    meta = box.cfg.meta_dir(box)
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "container").write_text(str(blob) + "\n")
    m = _mover(box)
    pf = m.preflight("usb", None)
    out = _run_job(box, m, "usb", box.cfg.data_mnt / "vault", pf["dest"]["new_size_gib"])
    assert out["state"] == "done", out
    final = box.cfg.data_mnt / "vault" / mig.BLOB_NAME
    assert (meta / "container").read_text().strip() == str(final)
    assert (box.content(box.mounts[str(box.cfg.mnt)]) / "chats" / "a.txt").read_text() == "hi"
    assert not blob.exists()


def test_existing_destination_vault_is_backed_up_not_deleted(box, tmp_path):
    _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    old_ino = box.make_vault(dest / mig.BLOB_NAME, {"old/file": "keep me"}, passphrase="other pass")
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"], replace=True)
    assert out["state"] == "done", out
    names = _blobs(dest)
    backups = [n for n in names if ".backup-" in n]
    assert len(backups) == 1 and mig.BLOB_NAME in names
    backup = dest / backups[0]
    assert box.ino(backup) == old_ino
    assert (box.content(old_ino) / "old" / "file").read_text() == "keep me"
    assert _digest(PASS) in box.header(dest / mig.BLOB_NAME)["slots"]
    assert out["replaced_backup"] == str(backup)
    # The backup does not look like a vault to find-vault.
    assert not backup.name.endswith(".img")


def test_fresh_format_fallback_when_header_clone_fails(box, tmp_path):
    _src_on_usb(box)
    box.fail["luksHeaderBackup"] = True
    dest = tmp_path / "ssd" / "stick"
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "done", out
    assert out["recovery_phrase_carried"] is False
    assert "recovery phrase" in out["warning"]
    h = box.header(dest / mig.BLOB_NAME)
    # VKEY2: the plain-text vault.key on DATA never becomes a slot on a new header.
    assert _digest(PASS) in h["slots"] and "keyfile" not in h["slots"]


# --------------------------------------------------------------------------
# failures and cancel: old vault must be untouched, writable, add-ons back
# --------------------------------------------------------------------------


def _assert_old_vault_intact(box, src, meta_expected):
    cfg = box.cfg
    assert src.is_file()
    assert box.mappers.get(cfg.mapper_name) == box.ino(src)
    assert box.mounts.get(str(cfg.mnt)) == box.ino(src)
    assert str(cfg.mnt) not in box.ro
    assert (cfg.meta_dir(box) / "container").read_text().strip() == meta_expected
    assert cfg.mig_mapper_name not in box.mappers
    assert str(cfg.mig_mnt) not in box.mounts
    assert box.hooks[-2][0] == "refresh-view" or "refresh-view" in [h[0] for h in box.hooks]


def test_cancel_during_copy_changes_nothing(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    box.cancel_after_progress = True

    orig = box.stream

    def stream(cmd, on_text, should_cancel):
        def sc():
            if should_cancel_flag:
                m.request_cancel()
            return should_cancel()
        return orig(cmd, on_text, sc)

    box.stream = stream
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "canceled", out
    assert _blobs(dest) == []
    _assert_old_vault_intact(box, src, str(src))
    assert json.loads((box.cfg.meta_dir(box) / "migration-journal.json").read_text())["phase"] == "done"


def test_copy_failure_reports_plain_reason_and_restores_vault(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    box.rsync_rc = 11
    box.rsync_tail = "rsync: write failed: No space left on device (28)"
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "failed"
    assert "ran out of space" in out["error"]
    assert _blobs(dest) == []
    _assert_old_vault_intact(box, src, str(src))


def test_fsck_failure_stops_before_switch(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    box.fsck_rc = 4
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "failed" and "integrity" in out["error"]
    assert _blobs(dest) == []
    _assert_old_vault_intact(box, src, str(src))
    assert not any(h[0] == "drop-view" for h in box.hooks)


def test_busy_vault_cannot_be_paused(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    box.fail["remount_ro"] = True
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "failed" and "busy" in out["error"]
    _assert_old_vault_intact(box, src, str(src))


def test_cutover_umount_busy_rolls_back(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    box.fail["umount:" + str(box.cfg.mnt)] = 1
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"])
    assert out["state"] == "failed"
    assert _blobs(dest) == []
    _assert_old_vault_intact(box, src, str(src))


def test_new_vault_fails_to_open_after_rename_rolls_back_everything(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    old_ino = box.make_vault(dest / mig.BLOB_NAME, {"old": "x"}, passphrase="other pass")
    box.fail["open:" + box.cfg.mapper_name] = 1
    m = _mover(box)
    pf = m.preflight("ssd", str(dest))
    out = _run_job(box, m, "ssd", dest, pf["dest"]["new_size_gib"], replace=True)
    assert out["state"] == "failed", out
    # Destination vault is back under its own name, our copy is gone.
    assert _blobs(dest) == [mig.BLOB_NAME]
    assert box.ino(dest / mig.BLOB_NAME) == old_ino
    _assert_old_vault_intact(box, src, str(src))
    assert json.loads((box.cfg.meta_dir(box) / "migration-journal.json").read_text())["phase"] == "done"


def test_cancel_is_refused_once_switch_over_begins(box):
    mover = _mover(box)
    mover.cut = {"started": True}
    mover.request_cancel()
    assert mover.cancel_requested is False
    mig.atomic_write_json(box.cfg.state_file, {"job_id": "j", "state": "running", "pid": 4242, "cancellable": False})
    box.alive.add(4242)
    res = mover.cancel()
    assert res["ok"] is False and res["error_code"] == "not_cancellable"


def test_cancel_signals_worker_and_idle_cancel_errors(box):
    mover = _mover(box)
    assert mover.cancel()["error_code"] == "idle"
    mig.atomic_write_json(box.cfg.state_file, {"job_id": "j", "state": "running", "pid": 4242, "cancellable": True})
    box.alive.add(4242)
    assert mover.cancel()["ok"] is True
    assert ("kill", 4242, 15) in box.calls
    assert json.loads(box.cfg.state_file.read_text())["cancel_requested"] is True


# --------------------------------------------------------------------------
# reconcile (boot, no passcode)
# --------------------------------------------------------------------------


def _journal(box, **kw):
    cfg = box.cfg
    meta = cfg.meta_dir(box)
    meta.mkdir(parents=True, exist_ok=True)
    doc = {"job_id": "jj", "kind": "ssd", "phase": "cutover", "dst_had_existing": False, "backup": "", "quarantine": ""}
    doc.update(kw)
    (meta / "migration-journal.json").write_text(json.dumps(doc))
    return meta


def test_reconcile_before_cutover_removes_temp_and_keeps_old(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)
    tmp.write_bytes(b"partial")
    _journal(box, phase="copying", src=str(src), final=str(dest / mig.BLOB_NAME), tmp=str(tmp))
    out = _mover(box).reconcile()
    assert out["action"] == "rolled_back"
    assert not tmp.exists() and src.exists()
    assert json.loads((box.cfg.meta_dir(box) / "migration-journal.json").read_text())["phase"] == "done"


def test_reconcile_cutover_crash_before_rename_goes_back(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)
    tmp.write_bytes(b"copy")
    old = dest / (mig.BLOB_NAME + ".backup-x")
    box.make_vault(old, {"o": "1"})
    _journal(box, src=str(src), final=str(dest / mig.BLOB_NAME), tmp=str(tmp),
             backup=str(old), dst_had_existing=True)
    out = _mover(box).reconcile()
    assert out["action"] == "rolled_back"
    assert not tmp.exists()
    assert (dest / mig.BLOB_NAME).is_file() and not old.exists()
    assert (box.cfg.meta_dir(box) / "container").read_text().strip() == str(src)


def test_reconcile_cutover_crash_before_backup_keeps_destination_vault(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    final = dest / mig.BLOB_NAME
    ino = box.make_vault(final, {"o": "1"})
    tmp = dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)
    tmp.write_bytes(b"copy")
    _journal(box, src=str(src), final=str(final), tmp=str(tmp),
             backup=str(dest / (mig.BLOB_NAME + ".backup-x")), dst_had_existing=True)
    out = _mover(box).reconcile()
    assert out["action"] == "rolled_back"
    assert box.ino(final) == ino and not tmp.exists()


def test_reconcile_cutover_crash_after_rename_finishes_the_move(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    final = dest / mig.BLOB_NAME
    box.make_vault(final, {"moved": "1"})
    quarantine = src.with_name(src.name + ".migrated-x")
    _journal(box, src=str(src), final=str(final), tmp=str(dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)),
             quarantine=str(quarantine))
    out = _mover(box).reconcile()
    assert out["action"] == "completed"
    assert not src.exists() and quarantine.exists()
    assert (box.cfg.meta_dir(box) / "container").read_text().strip() == str(final)


def test_reconcile_cutover_after_rename_with_backup_finishes(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    final = dest / mig.BLOB_NAME
    box.make_vault(final, {"moved": "1"})
    bak = dest / (mig.BLOB_NAME + ".backup-x")
    box.make_vault(bak, {"old": "1"})
    _journal(box, src=str(src), final=str(final), tmp=str(dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)),
             backup=str(bak), dst_had_existing=True, quarantine=str(src.with_name(src.name + ".migrated-x")))
    out = _mover(box).reconcile()
    assert out["action"] == "completed"
    assert bak.exists()


def test_reconcile_noop_when_nothing_pending_or_still_running(box):
    m = _mover(box)
    assert m.reconcile()["action"] == "none"
    _journal(box, phase="done", outcome="completed")
    assert m.reconcile()["action"] == "none"
    _journal(box, phase="copying")
    mig.atomic_write_json(box.cfg.state_file, {"job_id": "jj", "state": "running", "pid": 4242})
    box.alive.add(4242)
    assert m.reconcile()["action"] == "busy"


def test_status_recovers_when_worker_died(box, tmp_path):
    src = _src_on_usb(box)
    dest = tmp_path / "ssd" / "stick"
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / (mig.BLOB_NAME + mig.TMP_SUFFIX)
    tmp.write_bytes(b"partial")
    _journal(box, phase="copying", job_id="jj", src=str(src), final=str(dest / mig.BLOB_NAME), tmp=str(tmp))
    mig.atomic_write_json(box.cfg.state_file, {"job_id": "jj", "state": "running", "pid": 999, "started": 1})
    st = _mover(box).status()
    assert st["state"] == "failed"
    assert not tmp.exists()
    assert "pid" not in st


def test_status_idle_and_hides_pid(box):
    assert _mover(box).status() == {"ok": True, "state": "idle"}
    mig.atomic_write_json(box.cfg.state_file, {"job_id": "j", "state": "done", "pid": 1, "percent": 100})
    st = _mover(box).status()
    assert st["state"] == "done" and "pid" not in st


def test_parse_rsync_progress():
    assert mig.parse_rsync_progress("  1,234,567  45%   50.00MB/s    0:00:30 (xfr#12, to-chk=0/100)\r") == 1234567
    assert mig.parse_rsync_progress("sending incremental file list\n") is None
    assert mig.parse_rsync_progress("    100  10%\r    900  90%\r") == 900


def test_blob_names_used_for_leftovers_never_match_find_vault():
    # find-vault only treats exact stickllm-vault.img or names ending in .img as vaults.
    for tail in (".migrated-20261202-101500", ".backup-20261202-101500", mig.TMP_SUFFIX):
        assert not (mig.BLOB_NAME + tail).endswith(".img")


# --------------------------------------------------------------------------
# wiring: bash, control, boot, UI
# --------------------------------------------------------------------------


def _bash():
    for cand in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")):
        if not cand or not Path(cand).exists():
            continue
        try:
            ok = subprocess.run([cand, "-c", "true"], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if ok:
            return cand
    return None


def test_vault_script_syntax_and_dispatch():
    bash = _bash()
    if bash:
        r = subprocess.run([bash, "-n", str(VAULT)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        r = subprocess.run([bash, "-n", str(BOOT)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    src = VAULT.read_text(encoding="utf-8")
    for sub in ("preflight", "start", "status", "cancel", "reconcile"):
        assert f"migrate-{sub}) cmd_migrate {sub}" in src
    assert "migrate-hook) cmd_migrate_hook" in src
    assert 'MIGRATE_LIB="${STICKLLM_MIGRATE_LIB:-/usr/local/lib/stickllm_vault_migrate.py}"' in src
    hook = src.split("cmd_migrate_hook()", 1)[1].split("usage()", 1)[0]
    for op in ("check-root)", "stop-addons)", "drop-view)", "refresh-view)", "json-state)", "write-meta)", "sync-settings)"):
        assert op in hook
    # Passcode comes in on stdin, never as argument / env, for the hook and engine.
    assert "IFS= read -r pass" in hook
    assert "STICKLLM_VAULT_PASS" not in src.split("cmd_migrate()", 1)[1].split("cmd_migrate_hook()", 1)[0]
    # wipe_after survives a move.
    assert 'WIPE_AFTER="${keep:-$DEFAULT_WIPE_AFTER}"' in hook
    # Unlock finishes or undoes a cut-short move first.
    assert "migrate_reconcile_if_pending" in src.split("cmd_unlock()", 1)[1].split("\n}", 1)[0]


def test_boot_script_reconciles_without_blocking():
    src = BOOT.read_text(encoding="utf-8")
    assert "migrate-reconcile" in src and "|| true" in src.split("migrate-reconcile", 1)[1].split("\n", 1)[0]
    assert src.index("migrate-reconcile") < src.index('echo "unlocked"')


def _load_control():
    if "fcntl" not in sys.modules:
        fake = types.ModuleType("fcntl")
        fake.LOCK_EX = 2
        fake.LOCK_NB = 4
        fake.LOCK_UN = 8
        fake.flock = lambda *a, **k: None
        sys.modules["fcntl"] = fake
    name = "stickllm_control_vm1"
    loader = importlib.machinery.SourceFileLoader(name, str(CTL))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_control_start_sends_passcode_on_stdin_and_needs_typed_confirm(monkeypatch):
    ctl = _load_control()
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = list(argv)
        seen["input"] = kw.get("input")
        return types.SimpleNamespace(returncode=0, stdout=json.dumps({"ok": True, "job_id": "abc"}) + "\n", stderr="")

    monkeypatch.setattr(ctl.subprocess, "run", fake_run)
    res = ctl.handle("vault_migrate_start", {"kind": "ssd", "dst": "/mnt/x/stick", "passcode": PASS, "confirm": "MOVE-VAULT", "replace": True})
    assert res["ok"] and res["job_id"] == "abc"
    assert seen["input"] == PASS
    assert PASS not in " ".join(seen["argv"])
    assert seen["argv"][:2] == ["/usr/local/bin/stickllm-vault", "migrate-start"]
    assert "--replace" in seen["argv"] and "--kind" in seen["argv"]

    seen.clear()
    bad = ctl.handle("vault_migrate_start", {"kind": "ssd", "dst": "/mnt/x", "passcode": PASS, "confirm": "nope"})
    assert bad["ok"] is False and not seen
    bad = ctl.handle("vault_migrate_start", {"kind": "sync", "dst": "/mnt/x", "passcode": PASS, "confirm": "MOVE-VAULT"})
    assert bad["ok"] is False and not seen
    bad = ctl.handle("vault_migrate_start", {"kind": "ssd", "dst": "/dev/sda1", "passcode": PASS, "confirm": "MOVE-VAULT"})
    assert bad["ok"] is False and not seen


def test_control_status_and_cancel_actions(monkeypatch):
    ctl = _load_control()
    calls = []

    def fake_parse(cmd, timeout=60, *, parse_error):
        calls.append(cmd)
        if "migrate-status" in cmd:
            return {"ok": True, "state": "done", "job_id": "j1"}
        return {"ok": True}

    monkeypatch.setattr(ctl, "parse_vault_json", fake_parse)
    invalidated = []
    monkeypatch.setattr(ctl, "gguf_index_invalidate", lambda: invalidated.append(1))
    assert ctl.handle("vault_migrate_status", {})["state"] == "done"
    assert ctl.handle("vault_migrate_status", {})["state"] == "done"
    assert len(invalidated) == 1
    assert ctl.handle("vault_migrate_cancel", {})["ok"]
    pre = ctl.handle("vault_migrate_preflight", {"kind": "usb"})
    assert pre["ok"] and calls[-1][1] == "migrate-preflight" and "usb" in calls[-1]
    assert "vault_migrate_start" in ctl._GGUF_INVALIDATE_ACTIONS


def test_ui_has_move_vault_panel_and_copies_match():
    for html in (HTML, OV_HTML):
        text = html.read_text(encoding="utf-8")
        for needle in ('id="moveVaultPanel"', 'id="mvSsdBtn"', 'id="mvUsbBtn"', 'id="mvGo"', 'id="mvCancel"', 'id="mvPass"', 'id="mvType"', 'id="mvReplaceOk"'):
            assert needle in text, needle
        assert "Move vault to SSD" in text and "Move vault to USB" in text
        # Only the two actions; no sync / merge wording.
        panel = text.split('id="moveVaultPanel"', 1)[1].split("</details>", 1)[0].lower()
        assert "sync" not in panel.replace("syncing", "") and "merge" not in panel
    assert HTML.read_bytes() == OV_HTML.read_bytes()
    assert APP.read_bytes() == OV_APP.read_bytes()
    js = APP.read_text(encoding="utf-8")
    for action in ("vault_migrate_preflight", "vault_migrate_start", "vault_migrate_status", "vault_migrate_cancel"):
        assert action in js
    assert 'confirm: MV_WORD' in js and 'const MV_WORD = "MOVE-VAULT"' in js
    assert 'openFolderPicker("vault_move"' in js and 'purpose === "vault_move"' in js
    # The passcode is cleared right after it is sent.
    assert '$("#mvPass").value = ""' in js
