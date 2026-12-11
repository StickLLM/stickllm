#!/usr/bin/env python3
"""Several vaults, one passcode (v0.8.25).

The first vault keeps its existing home: stickllm-vault, mapper
``stickllm-vault``, mount ``/var/lib/stickllm/vault`` (chats, settings, add-ons).
It is registry id ``primary``. Turning on the registry moves no data.

Extra vaults are LUKS2+ext4 blob FILES inside a folder on an already-mounted
filesystem the user picked (same folder rules as ``stickllm-vault setup``).
Nothing here partitions, formats or wipes a block device.

Each extra vault: blob ``<folder>/stickllm-vault-<id>.img``, mapper
``stickllm-vault-<id>``, mount ``/var/lib/stickllm/vaults/<id>`` with
``models/`` inside. Role is models, data or both. Only the primary holds
chats and settings today; extra vaults with a models role add model folders.

Passcodes: one line each on stdin. Never env, argv or a file. A new passcode
reaches cryptsetup through a pipe (/dev/fd/N), never the disk.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import stat
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

GIB = 1024**3
KEYFILE = "\x00KEYFILE\x00"
ROLES = ("models", "data", "both")
PRIMARY_ID = "primary"
ID_RE = re.compile(r"^[a-z0-9]{6,16}$")
LABEL_MAX = 40
NONSPARSE_DEFAULT_GB = 4
NONSPARSE_MAX_INITIAL_GB = 8
FAT32_MAX_GB = 3
FAT_TYPES = ("vfat", "msdos", "fat", "fat32", "fuse.vfat")
# cryptsetup: 2 = no key available with this passphrase.
CRYPT_WRONG_PASS = 2


class VaultError(Exception):
    pass


class Runner:
    """Runs helper commands. Tests swap in a fake."""

    def run(
        self,
        argv: list[str],
        *,
        input: str | None = None,
        keyfile: str | None = None,
        env: dict | None = None,
        timeout: int = 600,
    ) -> tuple[int, str, str]:
        import subprocess

        fds: tuple[int, ...] = ()
        rfd = -1
        if keyfile is not None:
            rfd, wfd = os.pipe()
            try:
                os.write(wfd, keyfile.encode("utf-8"))
            finally:
                os.close(wfd)
            argv = [f"/dev/fd/{rfd}" if a == KEYFILE else a for a in argv]
            fds = (rfd,)
        try:
            p = subprocess.run(
                argv,
                input=input,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                pass_fds=fds,
                env=env,
            )
            return p.returncode, p.stdout or "", p.stderr or ""
        except Exception as exc:  # noqa: BLE001
            return 127, "", str(exc)
        finally:
            if rfd >= 0:
                os.close(rfd)


def _default_meta_dir() -> Path:
    env = os.environ.get("STICKLLM_VAULT_META")
    if env:
        return Path(env)
    data = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
    if os.path.ismount(str(data)):
        return data / "vault-meta"
    return Path("/var/lib/stickllm/vault-meta")


@dataclass
class Config:
    meta_dir: Path = field(default_factory=_default_meta_dir)
    vaults_root: Path = Path("/var/lib/stickllm/vaults")
    primary_mount: Path = Path("/var/lib/stickllm/vault")
    primary_mapper: str = "stickllm-vault"
    vault_bin: str = "/usr/local/bin/stickllm-vault"
    settings_bin: str = "/usr/local/bin/stickllm-usb-settings"
    reserve_mib: int = int(os.environ.get("STICKLLM_VAULT_RESERVE_MIB", "1024") or 1024)
    owner_user: str = "stickllm"
    model_group: str = "stickllm-llama"


def _clean_label(label: str, fallback: str) -> str:
    s = "".join(ch for ch in str(label or "") if ch.isprintable()).strip()
    return (s or fallback)[:LABEL_MAX]


def _role(role: str) -> str:
    r = str(role or "models").strip().lower()
    if r not in ROLES:
        raise VaultError(f"role must be one of {', '.join(ROLES)}")
    return r


def _read_int(path: Path) -> int:
    try:
        return int(re.sub(r"[^0-9]", "", path.read_text(encoding="utf-8")) or 0)
    except OSError:
        return 0


def _is_regular_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except OSError:
        return False


def _free_bytes(path: Path) -> int:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        st = os.statvfs(p)
    except OSError:
        return 0
    return st.f_bavail * st.f_frsize


class Vaults:
    def __init__(self, cfg: Config | None = None, runner: Runner | None = None,
                 now: Callable[[], float] = time.time):
        self.cfg = cfg or Config()
        self.r = runner or Runner()
        self.now = now

    # ---------- registry ----------
    @property
    def reg_path(self) -> Path:
        return self.cfg.meta_dir / "vaults.json"

    def _primary_blob(self) -> str:
        try:
            return (self.cfg.meta_dir / "container").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def load(self) -> dict:
        try:
            doc = json.loads(self.reg_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("vaults"), list):
                return doc
        except (OSError, ValueError):
            pass
        return {"version": 1, "vaults": []}

    def save(self, doc: dict) -> None:
        self.cfg.meta_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.reg_path.with_name(f".vaults.json.{os.getpid()}")
        tmp.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.reg_path)

    def migrate(self) -> dict:
        """Single-vault setup -> registry. Moves no data; idempotent."""
        doc = self.load()
        have = {v.get("id") for v in doc["vaults"]}
        migrated = False
        if self._primary_blob() and PRIMARY_ID not in have:
            doc["vaults"].insert(0, {
                "id": PRIMARY_ID,
                "label": "Main vault",
                "role": "both",
                "primary": True,
                "created": int(self.now()),
            })
            migrated = True
        if migrated or not self.reg_path.exists():
            self.save(doc)
        return {"ok": True, "migrated": migrated, "count": len(doc["vaults"])}

    def _extras(self, doc: dict) -> list[dict]:
        return [v for v in doc["vaults"] if not v.get("primary")]

    def _find(self, doc: dict, vid: str) -> dict:
        for v in doc["vaults"]:
            if v.get("id") == vid:
                return v
        raise VaultError(f"no vault with id {vid}")

    def _lock(self):
        self.cfg.meta_dir.mkdir(parents=True, exist_ok=True)
        fh = open(self.cfg.meta_dir / ".vaults.lock", "a+")
        fcntl.flock(fh, fcntl.LOCK_EX)
        return fh

    # ---------- per-vault paths / state ----------
    def mapper(self, v: dict) -> str:
        return self.cfg.primary_mapper if v.get("primary") else f"stickllm-vault-{v['id']}"

    def mount(self, v: dict) -> Path:
        return self.cfg.primary_mount if v.get("primary") else self.cfg.vaults_root / v["id"]

    def blob(self, v: dict) -> Path:
        return Path(self._primary_blob() if v.get("primary") else v.get("blob") or "")

    def models_dir(self, v: dict) -> Path:
        return self.mount(v) / "models"

    def is_open(self, v: dict) -> bool:
        rc, _, _ = self.r.run(["cryptsetup", "status", self.mapper(v)], timeout=30)
        return rc == 0

    def is_mounted(self, v: dict) -> bool:
        rc, _, _ = self.r.run(["findmnt", "-n", str(self.mount(v))], timeout=30)
        return rc == 0

    def state(self, v: dict) -> str:
        if v.get("wiped"):
            return "wiped"
        if self.is_mounted(v):
            return "unlocked"
        if not _is_regular_file(self.blob(v)):
            return "missing"
        return "locked"

    def describe(self, v: dict) -> dict:
        blob = self.blob(v)
        st = self.state(v)
        out = {
            "id": v["id"],
            "label": v.get("label") or v["id"],
            "role": v.get("role") or "models",
            "primary": bool(v.get("primary")),
            "blob": str(blob),
            "location": str(blob.parent) if str(blob) else "",
            "state": st,
            "mount": str(self.mount(v)),
            "models_dir": str(self.models_dir(v)),
            "unlock_fails": int(v.get("unlock_fails") or 0),
            "wipe_after": int(v.get("wipe_after") or 0),
        }
        try:
            s = os.stat(blob)
            out["size_bytes"] = s.st_size
            out["alloc_bytes"] = s.st_blocks * 512
            out["host_free_bytes"] = _free_bytes(blob.parent)
        except OSError:
            pass
        if st == "unlocked":
            try:
                fs = os.statvfs(self.mount(v))
                out["inside_free_bytes"] = fs.f_bavail * fs.f_frsize
                out["inside_total_bytes"] = fs.f_blocks * fs.f_frsize
            except OSError:
                pass
        return out

    def list(self) -> dict:
        self.migrate()
        doc = self.load()
        return {"ok": True, "vaults": [self.describe(v) for v in doc["vaults"]]}

    def models_dirs(self) -> list[str]:
        doc = self.load()
        out = []
        for v in self._extras(doc):
            if v.get("role", "models") in ("models", "both") and not v.get("wiped"):
                if self.is_mounted(v):
                    out.append(str(self.models_dir(v)))
        return out

    # ---------- cryptsetup helpers ----------
    def _crypt(self, args: list[str], passcode: str, *, keyfile: str | None = None,
               timeout: int = 300) -> tuple[int, str, str]:
        argv = ["cryptsetup", *args]
        if "--key-file=-" not in argv:
            argv.insert(2, "--key-file=-")
        return self.r.run(argv, input=passcode, keyfile=keyfile, timeout=timeout)

    def test_pass(self, dev: str, passcode: str) -> bool:
        rc, _, _ = self._crypt(["open", "--test-passphrase", dev], passcode, timeout=120)
        return rc == 0

    def keyslots(self, dev: str) -> set[int]:
        rc, out, _ = self.r.run(["cryptsetup", "luksDump", dev], timeout=60)
        if rc != 0:
            raise VaultError(f"cannot read key slots of {dev}")
        slots: set[int] = set()
        in_slots = False
        for line in out.splitlines():
            if line.startswith("Keyslots:"):
                in_slots = True
                continue
            if in_slots:
                if line and not line[0].isspace():
                    break
                m = re.match(r"^\s{1,3}(\d+): luks2", line)
                if m:
                    slots.add(int(m.group(1)))
        return slots

    def _assert_blob_file(self, blob: Path) -> None:
        if not _is_regular_file(blob):
            raise VaultError(f"refusing: {blob} is not a regular file")

    # ---------- host folder checks (shared with stickllm-vault setup) ----------
    def check_root(self, folder: str, create: bool) -> dict:
        argv = [self.cfg.vault_bin, "check-root"]
        if create:
            argv.append("--create")
        argv.append(folder)
        rc, out, err = self.r.run(argv, timeout=60)
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        if rc != 0 or not lines:
            msg = (err.strip().splitlines() or ["folder check failed"])[-1]
            raise VaultError(msg.replace("stickllm-vault: ", ""))
        return json.loads(lines[-1])

    # ---------- unlock / lock ----------
    def _prepare_mount(self, v: dict) -> None:
        mnt = self.mount(v)
        mnt.mkdir(parents=True, exist_ok=True)
        rc, _, err = self.r.run(
            ["mount", "-o", "nodev,nosuid", f"/dev/mapper/{self.mapper(v)}", str(mnt)], timeout=120
        )
        if rc != 0:
            raise VaultError(f"mount failed: {err.strip()[-200:]}")
        self._own_tree(v)

    def _own_tree(self, v: dict) -> None:
        mnt = self.mount(v)
        models = self.models_dir(v)
        models.mkdir(exist_ok=True)
        if os.path.islink(mnt) or os.path.islink(models):
            return
        try:
            import grp
            import pwd

            uid = pwd.getpwnam(self.cfg.owner_user).pw_uid
            gid = grp.getgrnam(self.cfg.model_group).gr_gid
            os.chown(mnt, uid, gid)
            os.chown(models, uid, gid)
        except (KeyError, PermissionError, OSError):
            return
        # The model server (stickllm-llama group) reads models; nobody else.
        os.chmod(mnt, 0o750)
        os.chmod(models, 0o2750)

    def _bump_fail(self, doc: dict, v: dict) -> dict:
        v["unlock_fails"] = int(v.get("unlock_fails") or 0) + 1
        wipe = int(v.get("wipe_after") or 0)
        res = {"id": v["id"], "ok": False, "state": "locked", "error": "wrong passcode",
               "unlock_fails": v["unlock_fails"]}
        if wipe > 0 and v["unlock_fails"] >= wipe:
            blob = self.blob(v)
            if _is_regular_file(blob):
                self.r.run(["cryptsetup", "luksErase", "--batch-mode", str(blob)], timeout=120)
            v["wiped"] = True
            res.update(state="wiped", error=f"vault wiped after {v['unlock_fails']} failed unlocks")
        self.save(doc)
        return res

    def unlock_one(self, doc: dict, v: dict, passcode: str) -> dict:
        vid = v["id"]
        if v.get("wiped"):
            return {"id": vid, "ok": False, "state": "wiped", "error": "vault was wiped"}
        if self.is_mounted(v):
            return {"id": vid, "ok": True, "state": "unlocked", "note": "already unlocked"}
        blob = self.blob(v)
        if not _is_regular_file(blob):
            self.r.run([self.cfg.vault_bin, "host-mount", str(blob)], timeout=120)
        if not _is_regular_file(blob):
            # A missing drive is not a wrong passcode: no fail count.
            return {"id": vid, "ok": False, "state": "missing",
                    "error": f"vault file not found: {blob} (connect the drive)"}
        try:
            if not self.is_open(v):
                rc, _, err = self._crypt(["open", "--type", "luks2", str(blob), self.mapper(v)],
                                         passcode, timeout=180)
                if rc == CRYPT_WRONG_PASS:
                    return self._bump_fail(doc, v)
                if rc != 0:
                    return {"id": vid, "ok": False, "state": "locked",
                            "error": f"cryptsetup open failed: {err.strip()[-200:]}"}
            self._prepare_mount(v)
        except VaultError as exc:
            return {"id": vid, "ok": False, "state": "locked", "error": str(exc)}
        if v.get("unlock_fails"):
            v["unlock_fails"] = 0
            self.save(doc)
        return {"id": vid, "ok": True, "state": "unlocked"}

    def lock_one(self, v: dict) -> dict:
        vid = v["id"]
        if self.is_mounted(v):
            self.r.run(["sync", "-f", str(self.mount(v))], timeout=120)
            rc, _, err = self.r.run(["umount", str(self.mount(v))], timeout=180)
            if rc != 0:
                return {"id": vid, "ok": False, "state": "unlocked",
                        "error": f"vault busy, not locked: {err.strip()[-200:]}"}
        if self.is_open(v):
            rc, _, err = self.r.run(["cryptsetup", "close", self.mapper(v)], timeout=120)
            if rc != 0:
                return {"id": vid, "ok": False, "state": "locked",
                        "error": f"cryptsetup close failed: {err.strip()[-200:]}"}
        return {"id": vid, "ok": True, "state": "locked"}

    def unlock_extras(self, passcode: str) -> dict:
        self.migrate()
        with self._lock():
            doc = self.load()
            res = [self.unlock_one(doc, v, passcode) for v in self._extras(doc)]
        return {"ok": all(r["ok"] for r in res), "vaults": res}

    def unlock_all(self, passcode: str) -> dict:
        env = dict(os.environ, STICKLLM_VAULT_PASS_STDIN="1")
        rc, _, err = self.r.run([self.cfg.vault_bin, "unlock"], input=passcode + "\n",
                                env=env, timeout=240)
        primary = {"id": PRIMARY_ID, "ok": rc == 0, "state": "unlocked" if rc == 0 else "locked"}
        if rc != 0:
            primary["error"] = (err.strip().splitlines() or ["unlock failed"])[-1]
        extras = self.unlock_extras(passcode)
        res = [primary] + extras["vaults"] if self._primary_blob() else extras["vaults"]
        return {"ok": all(r["ok"] for r in res), "vaults": res}

    def lock_extras(self) -> dict:
        with self._lock():
            doc = self.load()
            res = [self.lock_one(v) for v in self._extras(doc)]
        return {"ok": all(r["ok"] for r in res), "vaults": res}

    # ---------- add ----------
    def add(self, folder: str, size_gb: int, label: str, role: str, confirm: str,
            passcode: str) -> dict:
        if confirm != "ADD-VAULT":
            raise VaultError("typed confirm must be ADD-VAULT")
        role = _role(role)
        if size_gb < 1:
            raise VaultError("size_gb must be at least 1")
        self.migrate()
        pblob = self._primary_blob()
        if not pblob or not _is_regular_file(Path(pblob)):
            raise VaultError("create or connect the main vault first; extra vaults share its passcode")
        if not self.test_pass(pblob, passcode):
            raise VaultError("wrong passcode (it must match the main vault)")
        with self._lock():
            doc = self.load()
            info = self.check_root(folder, create=True)
            root = Path(info["root"])
            vid = secrets.token_hex(4)
            while any(v.get("id") == vid for v in doc["vaults"]):
                vid = secrets.token_hex(4)
            blob = root / f"stickllm-vault-{vid}.img"
            if blob.exists() or os.path.lexists(blob):
                raise VaultError(f"refusing: {blob} already exists")
            free = int(info.get("free") or 0)
            reserve = int(info.get("reserve_mib") or self.cfg.reserve_mib) * 1024 * 1024
            max_gb = (free - reserve) // GIB
            if max_gb < 1:
                raise VaultError("not enough free space for a vault here (need 1 GiB + reserve)")
            fstype = str(info.get("fstype") or "")
            requested = size_gb
            if fstype in FAT_TYPES:
                size_gb = min(size_gb, FAT32_MAX_GB)
            if not info.get("sparse", True) and size_gb > NONSPARSE_MAX_INITIAL_GB:
                # exFAT/FAT fill the whole file at mkfs: start small, grow later.
                size_gb = NONSPARSE_DEFAULT_GB
            size_gb = min(size_gb, max_gb)
            v = {
                "id": vid,
                "label": _clean_label(label, f"Vault {vid[:4]}"),
                "role": role,
                "blob": str(blob),
                "created": int(self.now()),
                "wipe_after": _read_int(self.cfg.meta_dir / "wipe_after"),
                "unlock_fails": 0,
            }
            with open(blob, "xb") as fh:
                fh.truncate(size_gb * GIB)
            try:
                self._assert_blob_file(blob)
                rc, _, err = self._crypt(
                    ["luksFormat", "--type", "luks2", "--pbkdf", "argon2id", "--batch-mode", str(blob)],
                    passcode, timeout=300)
                if rc != 0:
                    raise VaultError(f"luksFormat failed: {err.strip()[-200:]}")
                rc, _, err = self._crypt(["open", "--type", "luks2", str(blob), self.mapper(v)],
                                         passcode, timeout=180)
                if rc != 0:
                    raise VaultError(f"cryptsetup open failed: {err.strip()[-200:]}")
                rc, _, err = self.r.run(
                    ["mkfs.ext4", "-F", "-E", "nodiscard,lazy_itable_init=1,lazy_journal_init=1",
                     "-L", "STICKVAULT", f"/dev/mapper/{self.mapper(v)}"], timeout=3600)
                if rc != 0:
                    raise VaultError(f"mkfs.ext4 failed: {err.strip()[-200:]}")
                self._prepare_mount(v)
            except Exception:
                self.r.run(["umount", str(self.mount(v))], timeout=60)
                self.r.run(["cryptsetup", "close", self.mapper(v)], timeout=60)
                # Only the file this call created.
                try:
                    blob.unlink()
                except OSError:
                    pass
                raise
            doc["vaults"].append(v)
            self.save(doc)
        out = {"ok": True, "vault": self.describe(v), "size_gb": size_gb, "fstype": fstype}
        if size_gb != requested:
            out["size_gb_requested"] = requested
        return out

    # ---------- grow ----------
    def grow(self, vid: str, add_gb: int, confirm: str, passcode: str) -> dict:
        if confirm != "GROW-VAULT":
            raise VaultError("typed confirm must be GROW-VAULT")
        if add_gb < 1:
            raise VaultError("add_gb must be at least 1")
        with self._lock():
            doc = self.load()
            v = self._find(doc, vid)
            if v.get("primary"):
                env = dict(os.environ, STICKLLM_VAULT_CONFIRM="GROW-VAULT", STICKLLM_VAULT_PASS_STDIN="1")
                rc, out, err = self.r.run([self.cfg.vault_bin, "grow", str(add_gb)],
                                          input=passcode + "\n", env=env, timeout=1800)
                if rc != 0:
                    raise VaultError((err.strip().splitlines() or ["grow failed"])[-1])
                return {"ok": True, "vault": self.describe(v)}
            if not self.is_mounted(v):
                raise VaultError("unlock this vault before growing it")
            blob = self.blob(v)
            self._assert_blob_file(blob)
            info = self.check_root(str(blob.parent), create=False)
            reserve = int(info.get("reserve_mib") or self.cfg.reserve_mib) * 1024 * 1024
            free = int(info.get("free") or 0)
            need = add_gb * GIB
            if free < need + reserve:
                raise VaultError(
                    f"not enough free space to grow by {add_gb} GiB "
                    f"(max {(max(free - reserve, 0)) // GIB} GiB here)")
            cur = os.stat(blob).st_size
            new = cur + need
            if str(info.get("fstype") or "") in FAT_TYPES and new >= 4 * GIB - 1:
                raise VaultError("cannot grow past 4 GiB on FAT32")
            os.truncate(blob, new)
            rc, _, err = self._crypt(["resize", self.mapper(v)], passcode, timeout=300)
            if rc != 0:
                os.truncate(blob, cur)
                raise VaultError(f"cryptsetup resize failed: {err.strip()[-200:]}")
            rc, _, err = self.r.run(["resize2fs", f"/dev/mapper/{self.mapper(v)}"], timeout=1800)
            if rc != 0:
                raise VaultError(f"resize2fs failed: {err.strip()[-200:]}")
            return {"ok": True, "vault": self.describe(v), "size_bytes": new}

    # ---------- delete ----------
    def delete(self, vid: str, confirm: str, passcode: str) -> dict:
        if confirm != "DELETE_VAULT":
            raise VaultError("typed confirm must be DELETE_VAULT")
        with self._lock():
            doc = self.load()
            v = self._find(doc, vid)
            if v.get("primary"):
                raise VaultError("the main vault is deleted from Settings > Vault > Delete vault")
            blob = self.blob(v)
            if _is_regular_file(blob) and not v.get("wiped"):
                rc, _, _ = self.r.run(["cryptsetup", "isLuks", str(blob)], timeout=30)
                if rc == 0 and not self.test_pass(str(blob), passcode):
                    raise VaultError("wrong passcode; vault not deleted")
            lk = self.lock_one(v)
            if not lk["ok"]:
                raise VaultError(lk["error"])
            if _is_regular_file(blob):
                self.r.run(["cryptsetup", "luksErase", "--batch-mode", str(blob)], timeout=120)
                blob.unlink()
            try:
                self.mount(v).rmdir()
            except OSError:
                pass
            doc["vaults"] = [x for x in doc["vaults"] if x.get("id") != vid]
            self.save(doc)
        return {"ok": True, "deleted": vid, "blob": str(blob)}

    # ---------- move ----------
    def move(self, vid: str, folder: str, confirm: str, passcode: str = "") -> dict:
        if confirm != "MOVE-VAULT":
            raise VaultError("typed confirm must be MOVE-VAULT")
        with self._lock():
            doc = self.load()
            v = self._find(doc, vid)
            if v.get("primary"):
                raise VaultError("the main vault moves with Settings > Vault > Move vault")
            src = self.blob(v)
            self._assert_blob_file(src)
            info = self.check_root(folder, create=True)
            dst_dir = Path(info["root"])
            if dst_dir.resolve() == src.parent.resolve():
                raise VaultError("the vault is already in that folder")
            dst = dst_dir / src.name
            if os.path.lexists(dst):
                raise VaultError(f"refusing: {dst} already exists")
            s = os.stat(src)
            need = s.st_blocks * 512 if info.get("sparse", True) else s.st_size
            reserve = int(info.get("reserve_mib") or self.cfg.reserve_mib) * 1024 * 1024
            if int(info.get("free") or 0) < need + reserve:
                raise VaultError("not enough free space in the new folder")
            if str(info.get("fstype") or "") in FAT_TYPES and s.st_size >= 4 * GIB:
                raise VaultError("FAT32 cannot hold a vault file of 4 GiB or more")
            was_open = self.is_mounted(v)
            lk = self.lock_one(v)
            if not lk["ok"]:
                raise VaultError(lk["error"])
            part = dst.with_name(dst.name + ".part")
            rc, _, err = self.r.run(["cp", "--sparse=always", "--", str(src), str(part)], timeout=86400)
            ok = rc == 0 and _is_regular_file(part) and os.stat(part).st_size == s.st_size
            if ok:
                rc1, u1, _ = self.r.run(["cryptsetup", "luksUUID", str(src)], timeout=30)
                rc2, u2, _ = self.r.run(["cryptsetup", "luksUUID", str(part)], timeout=30)
                ok = rc1 == 0 and rc2 == 0 and u1.strip() and u1.strip() == u2.strip()
            if not ok:
                try:
                    part.unlink()
                except OSError:
                    pass
                raise VaultError(f"copy failed or did not verify; vault left in place {err.strip()[-160:]}")
            self.r.run(["sync", "-f", str(part)], timeout=600)
            os.replace(part, dst)
            v["blob"] = str(dst)
            self.save(doc)
            src.unlink()
        res = {"ok": True, "vault": self.describe(v), "from": str(src), "to": str(dst)}
        if was_open and passcode:
            doc2 = self.load()
            res["unlock"] = self.unlock_one(doc2, self._find(doc2, vid), passcode)
        return res

    # ---------- models into a vault ----------
    def place_model(self, src: str, vid: str, mode: str, confirm: str = "") -> dict:
        """Copy (import) or move a GGUF into an unlocked vault's models/.

        Lands as <name>.partial inside the vault, SHA-256 checked against the
        source, then renamed. Move removes the source only after that check.
        """
        if mode not in ("move", "import"):
            raise VaultError("mode must be move or import")
        if mode == "move" and confirm != "MOVE-MODEL":
            raise VaultError("typed confirm must be MOVE-MODEL")
        sp = Path(src)
        if not sp.name.lower().endswith(".gguf"):
            raise VaultError("only .gguf model files can be imported")
        if not _is_regular_file(sp):
            raise VaultError(f"not a regular file: {src}")
        doc = self.load()
        v = self._find(doc, vid)
        if str(v.get("role") or "models") not in ("models", "both"):
            raise VaultError("that vault holds data only, not models")
        if self.state(v) != "unlocked":
            raise VaultError(f"vault '{v.get('label') or vid}' is locked; unlock it first")
        dest_dir = self.models_dir(v)
        dest_dir.mkdir(exist_ok=True)
        if sp.resolve().parent == dest_dir.resolve():
            raise VaultError("that model is already in this vault")
        dest = dest_dir / sp.name
        if os.path.lexists(dest):
            raise VaultError(f"{sp.name} is already in this vault")
        size = os.stat(sp).st_size
        free = _free_bytes(dest_dir)
        if free < size + 256 * 1024 * 1024:
            need_gb = max(1, -(-(size + 256 * 1024 * 1024 - free) // GIB))
            return {"ok": False, "error": "vault_full",
                    "message": f"not enough room in the vault; grow it by at least {need_gb} GiB",
                    "grow_offer": {"id": vid, "need_gb": need_gb}}
        import hashlib

        part = dest.with_name(dest.name + ".partial")
        h_src = hashlib.sha256()
        try:
            with open(sp, "rb") as fi, open(part, "xb") as fo:
                while True:
                    buf = fi.read(8 << 20)
                    if not buf:
                        break
                    h_src.update(buf)
                    fo.write(buf)
                fo.flush()
                os.fsync(fo.fileno())
            h_dst = hashlib.sha256()
            with open(part, "rb") as fi:
                for buf in iter(lambda: fi.read(8 << 20), b""):
                    h_dst.update(buf)
            if h_src.hexdigest() != h_dst.hexdigest():
                raise VaultError("SHA-256 mismatch after copy; nothing moved")
            os.replace(part, dest)
        except BaseException:
            try:
                part.unlink()
            except OSError:
                pass
            raise
        digest = h_src.hexdigest()
        (dest_dir / f"{sp.name}.sha256").write_text(f"{digest}  {sp.name}\n", encoding="utf-8")
        if mode == "move":
            sp.unlink()
        return {"ok": True, "path": str(dest), "sha256": digest, "mode": mode, "vault": vid}

    def set_meta(self, vid: str, label: str | None, role: str | None) -> dict:
        with self._lock():
            doc = self.load()
            v = self._find(doc, vid)
            if label is not None:
                v["label"] = _clean_label(label, v.get("label") or vid)
            if role is not None:
                if v.get("primary") and _role(role) != "both":
                    raise VaultError("the main vault holds chats and settings; its role stays both")
                v["role"] = _role(role)
            self.save(doc)
        return {"ok": True, "vault": self.describe(v)}

    # ---------- re-key ----------
    def _participants(self) -> list[tuple[str, str]]:
        """(name, device-or-blob) for every LUKS volume on this passcode."""
        doc = self.load()
        parts: list[tuple[str, str]] = []
        pblob = self._primary_blob()
        if pblob:
            if not _is_regular_file(Path(pblob)):
                raise VaultError("main vault file is not reachable; connect its drive first")
            parts.append((PRIMARY_ID, pblob))
        for v in self._extras(doc):
            if v.get("wiped"):
                continue
            blob = self.blob(v)
            if not _is_regular_file(blob):
                self.r.run([self.cfg.vault_bin, "host-mount", str(blob)], timeout=120)
            if not _is_regular_file(blob):
                raise VaultError(
                    f"vault '{v.get('label') or v['id']}' is not connected; connect it or delete it "
                    "before changing the passcode (all vaults change together)")
            parts.append((v["id"], str(blob)))
        rc, out, _ = self.r.run([self.cfg.settings_bin, "part"], timeout=30)
        if rc == 0 and out.strip():
            parts.append(("usb-settings", out.strip().splitlines()[-1]))
        return parts

    def rekey(self, old: str, new: str) -> dict:
        if len(new) < 8:
            raise VaultError("new passcode must be at least 8 characters")
        if new == old:
            raise VaultError("new passcode is the same as the old one")
        with self._lock():
            parts = self._participants()
            if not parts:
                raise VaultError("no vaults to re-key")
            for name, dev in parts:
                if not self.test_pass(dev, old):
                    raise VaultError(f"current passcode does not open {name}; nothing changed")
            added: list[tuple[str, str, int]] = []

            def rollback(reason: str) -> dict:
                failed = []
                for name, dev, slot in reversed(added):
                    rc, _, _ = self._crypt(["luksKillSlot", "--batch-mode", dev, str(slot)], old)
                    if rc != 0:
                        failed.append(name)
                res = {"ok": False, "error": f"{reason}; nothing changed (old passcode still works)",
                       "rolled_back": [n for n, _, _ in added if n not in failed]}
                if failed:
                    res["error"] = f"{reason}; rollback incomplete for {', '.join(failed)}"
                    res["rollback_failed"] = failed
                return res

            for name, dev in parts:
                try:
                    before = self.keyslots(dev)
                except VaultError as exc:
                    return rollback(str(exc))
                rc, _, err = self._crypt(["luksAddKey", "--batch-mode", dev, KEYFILE], old, keyfile=new)
                if rc != 0:
                    return rollback(f"could not add the new passcode to {name}")
                try:
                    after = self.keyslots(dev)
                except VaultError as exc:
                    return rollback(str(exc))
                new_slots = sorted(after - before)
                if len(new_slots) != 1:
                    return rollback(f"unexpected key slots on {name}")
                added.append((name, dev, new_slots[0]))
            for name, dev, _ in added:
                if not self.test_pass(dev, new):
                    return rollback(f"new passcode did not open {name}")
            # Commit: every volume opens with the new passcode. Drop the old one.
            warnings = []
            for name, dev, _ in added:
                removed = False
                for _ in range(8):
                    if not self.test_pass(dev, old):
                        break
                    rc, _, _ = self._crypt(["luksRemoveKey", "--batch-mode", dev], old)
                    if rc != 0:
                        break
                    removed = True
                if self.test_pass(dev, old):
                    warnings.append(f"old passcode still opens {name}; run change passcode again")
                elif not removed:
                    warnings.append(f"old passcode slot on {name} was already gone")
            doc = self.load()
            for v in doc["vaults"]:
                v["unlock_fails"] = 0
            self.save(doc)
        return {"ok": True, "rekeyed": [n for n, _, _ in added], "warnings": warnings}


def _read_stdin_lines(n: int) -> list[str]:
    out = []
    for _ in range(n):
        line = sys.stdin.readline()
        out.append(line[:-1] if line.endswith("\n") else line)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="stickllm-vaults", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("migrate")
    sub.add_parser("models-dirs")
    sub.add_parser("unlock-all", help="passcode on stdin")
    sub.add_parser("unlock-extras", help="passcode on stdin")
    sub.add_parser("lock-extras")
    a = sub.add_parser("add", help="passcode on stdin")
    a.add_argument("--dir", required=True)
    a.add_argument("--size-gb", type=int, default=32)
    a.add_argument("--label", default="")
    a.add_argument("--role", default="models")
    a.add_argument("--confirm", default="")
    g = sub.add_parser("grow", help="passcode on stdin")
    g.add_argument("--id", required=True)
    g.add_argument("--add-gb", type=int, required=True)
    g.add_argument("--confirm", default="")
    d = sub.add_parser("delete", help="passcode on stdin")
    d.add_argument("--id", required=True)
    d.add_argument("--confirm", default="")
    m = sub.add_parser("move", help="passcode on stdin (optional, to reopen)")
    m.add_argument("--id", required=True)
    m.add_argument("--dir", required=True)
    m.add_argument("--confirm", default="")
    s = sub.add_parser("set")
    s.add_argument("--id", required=True)
    s.add_argument("--label")
    s.add_argument("--role")
    sub.add_parser("rekey", help="old then new passcode on stdin, one per line")
    pm = sub.add_parser("place-model")
    pm.add_argument("--src", required=True)
    pm.add_argument("--id", required=True)
    pm.add_argument("--mode", choices=("move", "import"), required=True)
    pm.add_argument("--confirm", default="")
    args = ap.parse_args(argv)
    vs = Vaults()
    try:
        if args.cmd == "list":
            res = vs.list()
        elif args.cmd == "migrate":
            res = vs.migrate()
        elif args.cmd == "models-dirs":
            res = {"ok": True, "dirs": vs.models_dirs()}
        elif args.cmd in ("unlock-all", "unlock-extras"):
            (pw,) = _read_stdin_lines(1)
            if not pw:
                raise VaultError("passcode required on stdin")
            res = vs.unlock_all(pw) if args.cmd == "unlock-all" else vs.unlock_extras(pw)
        elif args.cmd == "lock-extras":
            res = vs.lock_extras()
        elif args.cmd == "add":
            (pw,) = _read_stdin_lines(1)
            res = vs.add(args.dir, args.size_gb, args.label, args.role, args.confirm, pw)
        elif args.cmd == "grow":
            (pw,) = _read_stdin_lines(1)
            res = vs.grow(args.id, args.add_gb, args.confirm, pw)
        elif args.cmd == "delete":
            (pw,) = _read_stdin_lines(1)
            res = vs.delete(args.id, args.confirm, pw)
        elif args.cmd == "move":
            (pw,) = _read_stdin_lines(1)
            res = vs.move(args.id, args.dir, args.confirm, pw)
        elif args.cmd == "set":
            res = vs.set_meta(args.id, args.label, args.role)
        elif args.cmd == "place-model":
            res = vs.place_model(args.src, args.id, args.mode, args.confirm)
        elif args.cmd == "rekey":
            old, new = _read_stdin_lines(2)
            res = vs.rekey(old, new)
        else:  # pragma: no cover
            raise VaultError("unknown command")
    except VaultError as exc:
        res = {"ok": False, "error": str(exc)}
    except OSError as exc:
        res = {"ok": False, "error": f"{exc.__class__.__name__}: {exc.strerror or exc}"}
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
