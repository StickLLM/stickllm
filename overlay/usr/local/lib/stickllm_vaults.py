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

One recovery phrase (item 33): every vault carries two key slots, the shared
passcode and the shared recovery phrase. The phrase's slot key is
sha256(phrase) in hex, the same key ``stickllm-vault setup`` gives the main
vault. That key is kept inside the main vault (``.stickllm-keys/recovery.json``,
root 0600) so a vault added or attached later gets the slot without showing a
new phrase. Adding the recovery slot to an existing vault only ever ADDS a key
slot after the passcode opened it; it never removes, changes or formats.

Key material on the plain DATA partition (VKEY2): sticks set up before v0.8.27
keep ``vault.key`` (a key slot on the main vault and the USB settings) and
``vault-meta/recovery.sha256`` (the settings partition's phrase slot) there.
Nothing here writes either. ``secure-keys`` removes them on request only: after
a passcode unlock, a dry run first, and a check that the passcode and the phrase
both open every vault, it kills the slots they open, then shreds the two files.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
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
RECOVERY_DIR = ".stickllm-keys"
RECOVERY_FILE = "recovery.json"
PHRASE_WORDS = 12
NEW_PHRASE_CONFIRM = "NEW-PHRASE"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SECURE_CONFIRM = "SECURE-KEYS"
SECURE_PLAN = "secure-plan.json"
SECURE_PLAN_MAX_AGE = 3600
SETTINGS_DIGEST = "recovery.sha256"


class VaultError(Exception):
    pass


def _norm_phrase(phrase: str) -> str:
    norm = " ".join(str(phrase or "").lower().split())
    if len(norm.split()) != PHRASE_WORDS:
        raise VaultError(f"a recovery phrase is {PHRASE_WORDS} words")
    return norm


def recovery_key(phrase: str) -> str:
    """Key slot material for the phrase (``printf '%s' phrase | sha256sum``)."""
    return hashlib.sha256(_norm_phrase(phrase).encode("utf-8")).hexdigest()


def settings_recovery_key(phrase: str) -> str:
    """The USB settings partition's phrase slot on sticks set up before v0.8.27:
    vault-meta/recovery.sha256, sha256(phrase + newline). Newer settings
    partitions take ``recovery_key`` like every vault."""
    return hashlib.sha256((_norm_phrase(phrase) + "\n").encode("utf-8")).hexdigest()


def _new_phrase() -> str:
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from stickllm_bip39 import mnemonic

    return mnemonic(PHRASE_WORDS)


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
    # Stick key file (stickllm-vault stick_keyfile_path): a slot on the main
    # vault and the USB settings that is neither the passcode nor the phrase.
    keyfile_paths: tuple[str, ...] = (
        str(Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data")) / "vault.key"),
        "/var/lib/stickllm/vault.key",
    )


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
                 now: Callable[[], float] = time.time,
                 gen_phrase: Callable[[], str] = _new_phrase):
        self.cfg = cfg or Config()
        self.r = runner or Runner()
        self.now = now
        self.gen_phrase = gen_phrase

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
            "recovery": str(v.get("recovery") or ("ok" if v.get("primary") else "unknown")),
            "rekey_pending": bool(v.get("rekey_pending")),
            "phrase_pending": bool(v.get("phrase_pending")),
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
        out = {"ok": True, "vaults": [self.describe(v) for v in doc["vaults"]]}
        if self._primary_blob() and self.is_mounted(self._primary()):
            # Main vault open but its recovery key is not stored (v0.8.25 and
            # older): the user types the phrase once (``enroll-recovery``).
            out["recovery_needs_phrase"] = not self.read_escrow()
            # Offered only while the vaults are unlocked; nothing changes here.
            out["secure_keys_offer"] = bool(self.weak_files())
        return out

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

    def _slot_opens(self, dev: str, slot: int, key: str) -> bool:
        rc, _, _ = self._crypt(["open", "--test-passphrase", "--key-slot", str(slot), dev], key,
                               timeout=120)
        return rc == 0

    def _slot_opens_keyfile(self, dev: str, slot: int, path: str) -> bool:
        rc, _, _ = self.r.run(["cryptsetup", "open", "--test-passphrase", "--key-slot", str(slot),
                               "--key-file", path, dev], timeout=120)
        return rc == 0

    def _opens_keyfile(self, dev: str, path: str) -> bool:
        return any(self._slot_opens_keyfile(dev, s, path) for s in sorted(self.keyslots(dev)))

    def _add_key(self, dev: str, auth: str, new: str) -> int:
        """Add ``new`` as one key slot, authorised by ``auth``. Returns the slot."""
        before = self.keyslots(dev)
        rc, _, _ = self._crypt(["luksAddKey", "--batch-mode", dev, KEYFILE], auth, keyfile=new)
        if rc != 0:
            raise VaultError("could not add the key slot")
        new_slots = sorted(self.keyslots(dev) - before)
        if len(new_slots) != 1:
            raise VaultError("unexpected key slots after adding one")
        return new_slots[0]

    def _remove_key(self, dev: str, key: str) -> bool:
        """Remove every slot that ``key`` opens. True when none is left."""
        for _ in range(8):
            if not self.test_pass(dev, key):
                return True
            rc, _, _ = self._crypt(["luksRemoveKey", "--batch-mode", dev], key)
            if rc != 0:
                break
        return not self.test_pass(dev, key)

    def _old_passcode_slots(self, dev: str, keep: set[int], known_keys: list[str]) -> set[int]:
        """Slots that are not ``keep``, not a known key and not the stick key file."""
        rest = self.keyslots(dev) - keep
        keyfiles = [p for p in self.cfg.keyfile_paths if _is_regular_file(Path(p))]
        out = set()
        for slot in sorted(rest):
            if any(self._slot_opens(dev, slot, k) for k in known_keys if k):
                continue
            if any(self._slot_opens_keyfile(dev, slot, p) for p in keyfiles):
                continue
            out.add(slot)
        return out

    # ---------- recovery key kept inside the main vault ----------
    def _primary(self) -> dict:
        return {"id": PRIMARY_ID, "primary": True}

    @property
    def escrow_path(self) -> Path:
        return self.cfg.primary_mount / RECOVERY_DIR / RECOVERY_FILE

    def read_escrow(self) -> dict:
        """{key, previous} while the main vault is unlocked, else {}."""
        if not self.is_mounted(self._primary()):
            return {}
        try:
            doc = json.loads(self.escrow_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(doc, dict) or not HEX64_RE.match(str(doc.get("key") or "")):
            return {}
        prev = [p for p in doc.get("previous") or [] if HEX64_RE.match(str(p))]
        return {"key": doc["key"], "previous": prev}

    def write_escrow(self, key: str, previous: list[str]) -> None:
        if not self.is_mounted(self._primary()):
            raise VaultError("unlock the main vault first")
        d = self.escrow_path.parent
        if os.path.islink(self.cfg.primary_mount) or os.path.islink(d):
            raise VaultError("refusing: recovery key folder is a symlink")
        d.mkdir(mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        prev = [p for p in dict.fromkeys(previous) if p != key]
        tmp = d / f".{RECOVERY_FILE}.{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": 1, "key": key, "previous": prev}) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.escrow_path)

    def _read_settings_digest(self) -> str:
        """Legacy vault-meta/recovery.sha256 (sticks set up before v0.8.27). Read only."""
        try:
            s = (self.cfg.meta_dir / SETTINGS_DIGEST).read_text(encoding="utf-8").strip()
        except OSError:
            return ""
        return s if HEX64_RE.match(s) else ""

    def _keyfiles(self) -> list[str]:
        return [p for p in dict.fromkeys(self.cfg.keyfile_paths) if _is_regular_file(Path(p))]

    def weak_files(self) -> list[str]:
        """Key-equivalent files in plain text: vault.key and recovery.sha256."""
        out = self._keyfiles()
        d = self.cfg.meta_dir / SETTINGS_DIGEST
        if _is_regular_file(d):
            out.append(str(d))
        return out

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
                if v.get("rekey_pending") and not self.test_pass(str(blob), passcode):
                    done = self._finish_pending_rekey(doc, v, passcode)
                    if not done["ok"]:
                        return done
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
        if v.get("unlock_fails") or v.get("rekey_pending"):
            v["unlock_fails"] = 0
            v.pop("rekey_pending", None)
            self.save(doc)
        return {"id": vid, "ok": True, "state": "unlocked"}

    def _finish_pending_rekey(self, doc: dict, v: dict, passcode: str) -> dict:
        """The passcode changed while this vault's drive was unplugged.

        Open it with the stored recovery key, add the current passcode, then
        drop the one slot that is neither the phrase nor the new passcode.
        A failure here is never a wrong passcode: no fail count, no wipe.
        """
        vid = v["id"]
        blob = str(self.blob(v))
        stuck = {"id": vid, "ok": False, "state": "locked", "rekey_pending": True,
                 "error": "this vault was unplugged when the passcode changed and still uses the "
                          "previous passcode; unlock the main vault first, or recover with the phrase"}
        esc = self.read_escrow()
        keys = [k for k in [esc.get("key", "")] + esc.get("previous", []) if k]
        auth = next((k for k in keys if self.test_pass(blob, k)), "")
        if not auth:
            return stuck
        try:
            slot = self._add_key(blob, auth, passcode)
        except VaultError:
            return stuck
        if not self.test_pass(blob, passcode):
            self._crypt(["luksKillSlot", "--batch-mode", blob, str(slot)], auth)
            return stuck
        old = self._old_passcode_slots(blob, {slot}, keys)
        if len(old) == 1:
            self._crypt(["luksKillSlot", "--batch-mode", blob, str(old.pop())], passcode)
        v.pop("rekey_pending", None)
        v["unlock_fails"] = 0
        self.save(doc)
        return {"id": vid, "ok": True}

    def _ensure_recovery(self, doc: dict, v: dict, passcode: str, esc: dict) -> str:
        """Give an unlocked vault the recovery slot. Adds only, never removes,
        except the previous phrase's slot after an explicit phrase reset."""
        blob = str(self.blob(v))
        if v.get("wiped") or not esc or not _is_regular_file(Path(blob)):
            return str(v.get("recovery") or "pending")
        key = esc["key"]
        state = "ok"
        if not self.test_pass(blob, key):
            if not self.test_pass(blob, passcode):
                return str(v.get("recovery") or "pending")
            try:
                self._add_key(blob, passcode, key)
            except VaultError:
                v["recovery"] = "pending"
                self.save(doc)
                return "pending"
            if not self.test_pass(blob, key):
                v["recovery"] = "pending"
                self.save(doc)
                return "pending"
            state = "added"
        if v.get("phrase_pending"):
            if all(self._remove_key(blob, p) for p in esc.get("previous", [])):
                v.pop("phrase_pending", None)
        if v.get("recovery") != "ok" or state == "added":
            v["recovery"] = "ok"
            self.save(doc)
        return state

    def ensure_recovery_all(self, passcode: str, *, dry_run: bool = False) -> dict:
        """Add the recovery slot to every unlocked vault that lacks it."""
        esc = self.read_escrow()
        if not esc:
            return {"ok": True, "recovery": "needs_phrase", "vaults": []}
        res = []
        with self._lock():
            doc = self.load()
            for v in doc["vaults"]:
                if v.get("wiped") or not self.is_mounted(v):
                    continue
                blob = str(self.blob(v))
                if dry_run:
                    has = self.test_pass(blob, esc["key"])
                    res.append({"id": v["id"], "recovery": "ok" if has else "would_add"})
                    continue
                res.append({"id": v["id"], "recovery": self._ensure_recovery(doc, v, passcode, esc)})
        return {"ok": all(r["recovery"] in ("ok", "added", "would_add") for r in res),
                "dry_run": dry_run, "vaults": res}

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
        out = {"ok": all(r["ok"] for r in res), "vaults": res}
        # Migration of v0.8.25 vaults: after this explicit unlock, add the
        # recovery slot to every open vault that lacks it. Never fails unlock.
        try:
            rec = self.ensure_recovery_all(passcode)
        except (VaultError, OSError) as exc:
            rec = {"recovery": "error", "error": str(exc)[:200], "vaults": []}
        by = {r["id"]: r["recovery"] for r in rec.get("vaults", [])}
        for r in res:
            if r["id"] in by:
                r["recovery"] = by[r["id"]]
        if rec.get("recovery") == "needs_phrase":
            out["recovery_needs_phrase"] = True
        if PRIMARY_ID in by:
            out["primary_recovery"] = by[PRIMARY_ID]
        return out

    def unlock_all(self, passcode: str) -> dict:
        env = dict(os.environ, STICKLLM_VAULT_PASS_STDIN="1")
        rc, _, err = self.r.run([self.cfg.vault_bin, "unlock"], input=passcode + "\n",
                                env=env, timeout=240)
        primary = {"id": PRIMARY_ID, "ok": rc == 0, "state": "unlocked" if rc == 0 else "locked"}
        if rc != 0:
            primary["error"] = (err.strip().splitlines() or ["unlock failed"])[-1]
        extras = self.unlock_extras(passcode)
        if "primary_recovery" in extras:
            primary["recovery"] = extras["primary_recovery"]
        res = [primary] + extras["vaults"] if self._primary_blob() else extras["vaults"]
        out = {"ok": all(r["ok"] for r in res), "vaults": res}
        if extras.get("recovery_needs_phrase"):
            out["recovery_needs_phrase"] = True
        return out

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
                v["recovery"] = "pending"
                esc = self.read_escrow()
                if esc:
                    try:
                        self._add_key(str(blob), passcode, esc["key"])
                        if self.test_pass(str(blob), esc["key"]):
                            v["recovery"] = "ok"
                    except VaultError:
                        pass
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
        out = {"ok": True, "vault": self.describe(v), "size_gb": size_gb, "fstype": fstype,
               "recovery": v["recovery"]}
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
    def _participants(self, allow_missing: bool = False) -> tuple[list[tuple[str, str]], list[dict]]:
        """(name, device-or-blob) for every LUKS volume on this passcode, plus
        the extra vaults whose drive is not connected (only with allow_missing)."""
        doc = self.load()
        parts: list[tuple[str, str]] = []
        missing: list[dict] = []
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
                if allow_missing:
                    missing.append(v)
                    continue
                raise VaultError(
                    f"vault '{v.get('label') or v['id']}' is not connected; connect it or delete it "
                    "before changing the passcode (all vaults change together)")
            parts.append((v["id"], str(blob)))
        rc, out, _ = self.r.run([self.cfg.settings_bin, "part"], timeout=30)
        if rc == 0 and out.strip():
            parts.append(("usb-settings", out.strip().splitlines()[-1]))
        return parts, missing

    def _add_all(self, plan: list[tuple[str, str, str, str]], what: str,
                 keep: str) -> tuple[list[tuple[str, str, int, str]], dict | None]:
        """Add one key slot to every volume, or none.

        plan: (name, device, authorising key, new key). On any failure the
        slots added so far are killed again and an error result comes back.
        """
        added: list[tuple[str, str, int, str]] = []

        def rollback(reason: str) -> dict:
            failed = []
            for name, dev, slot, auth in reversed(added):
                rc, _, _ = self._crypt(["luksKillSlot", "--batch-mode", dev, str(slot)], auth)
                if rc != 0:
                    failed.append(name)
            res = {"ok": False, "error": f"{reason}; nothing changed ({keep})",
                   "rolled_back": [n for n, _, _, _ in added if n not in failed]}
            if failed:
                res["error"] = f"{reason}; rollback incomplete for {', '.join(failed)}"
                res["rollback_failed"] = failed
            return res

        for name, dev, auth, new in plan:
            try:
                slot = self._add_key(dev, auth, new)
            except VaultError:
                return added, rollback(f"could not add the new {what} to {name}")
            added.append((name, dev, slot, auth))
        for (name, dev, _, _), (_, _, _, new) in zip(added, plan):
            if not self.test_pass(dev, new):
                return added, rollback(f"new {what} did not open {name}")
        return added, None

    def _mark(self, ids: set[str], flag: str, reset_fails: bool = True) -> None:
        doc = self.load()
        for v in doc["vaults"]:
            if reset_fails:
                v["unlock_fails"] = 0
            if v.get("id") in ids:
                v[flag] = True
        self.save(doc)

    def rekey(self, old: str, new: str, *, dry_run: bool = False) -> dict:
        if len(new) < 8:
            raise VaultError("new passcode must be at least 8 characters")
        if new == old:
            raise VaultError("new passcode is the same as the old one")
        with self._lock():
            parts, missing = self._participants(allow_missing=True)
            if not parts:
                raise VaultError("no vaults to re-key")
            # An unplugged vault is re-keyed on its next attach through the
            # recovery key; without that key all vaults must be connected.
            esc = self.read_escrow()
            for v in missing:
                if not esc or v.get("recovery") != "ok":
                    raise VaultError(
                        f"vault '{v.get('label') or v['id']}' is not connected; connect it or delete "
                        "it before changing the passcode (all vaults change together)")
            for name, dev in parts:
                if not self.test_pass(dev, old):
                    raise VaultError(f"current passcode does not open {name}; nothing changed")
            pending = [v["id"] for v in missing]
            if dry_run:
                return {"ok": True, "dry_run": True, "would_rekey": [n for n, _ in parts],
                        "pending": pending}
            added, err = self._add_all([(n, d, old, new) for n, d in parts], "passcode",
                                       "old passcode still works")
            if err:
                return err
            # Commit: every volume opens with the new passcode. Drop the old one.
            warnings = []
            for name, dev, _, _ in added:
                had = self.test_pass(dev, old)
                if not self._remove_key(dev, old):
                    warnings.append(f"old passcode still opens {name}; run change passcode again")
                elif not had:
                    warnings.append(f"old passcode slot on {name} was already gone")
            self._mark(set(pending), "rekey_pending")
        res = {"ok": True, "rekeyed": [n for n, _, _, _ in added], "warnings": warnings}
        if pending:
            res["pending"] = pending
        return res

    # ---------- recovery phrase ----------
    def recover(self, phrase: str, new: str, *, dry_run: bool = False,
                skip_unrecoverable: bool = False) -> dict:
        """Forgotten passcode: the phrase opens every vault; set a new passcode on all."""
        if len(new) < 8:
            raise VaultError("new passcode must be at least 8 characters")
        rkey, skey = recovery_key(phrase), settings_recovery_key(phrase)
        with self._lock():
            parts, missing = self._participants(allow_missing=True)
            if not parts or parts[0][0] != PRIMARY_ID:
                raise VaultError("no main vault to recover; connect its drive first")
            plan, skipped, warnings = [], [], []
            for name, dev in parts:
                auth = next((k for k in (rkey, skey) if self.test_pass(dev, k)), "")
                if auth:
                    plan.append((name, dev, auth, new))
                elif name == PRIMARY_ID:
                    raise VaultError("that recovery phrase does not open the main vault; nothing changed")
                elif name == "usb-settings":
                    warnings.append("the USB settings partition does not take the phrase; "
                                    "it keeps the old passcode")
                else:
                    skipped.append(name)
            if skipped and not skip_unrecoverable:
                raise VaultError(
                    f"the recovery phrase does not open {', '.join(skipped)} (no recovery slot yet); "
                    "nothing changed")
            pending = [v["id"] for v in missing]
            if dry_run:
                return {"ok": True, "dry_run": True, "would_rekey": [n for n, _, _, _ in plan],
                        "skipped": skipped, "pending": pending, "warnings": warnings}
            added, err = self._add_all(plan, "passcode", "the old passcode and the phrase still work")
            if err:
                return err
            for name, dev, slot, _ in added:
                old = self._old_passcode_slots(dev, {slot}, [rkey, skey])
                if len(old) == 1:
                    rc, _, _ = self._crypt(["luksKillSlot", "--batch-mode", dev, str(old.pop())], new)
                    if rc != 0:
                        warnings.append(f"the old passcode may still open {name}")
                elif old:
                    warnings.append(f"could not tell which key slot held the old passcode on {name}; "
                                    "it may still open it")
            self._mark(set(pending) | set(skipped), "rekey_pending")
        res = {"ok": True, "rekeyed": [n for n, _, _, _ in added], "skipped": skipped,
               "pending": pending, "warnings": warnings}
        res["unlock"] = self.unlock_all(new)
        if self.is_mounted(self._primary()) and not self.read_escrow():
            self.write_escrow(rkey, [])
            res["recovery_stored"] = True
            res["recovery_added"] = self.ensure_recovery_all(new).get("vaults", [])
        return res

    def enroll_recovery(self, phrase: str, passcode: str, *, dry_run: bool = False) -> dict:
        """v0.8.25 and older never stored the phrase key: type the phrase once."""
        rkey = recovery_key(phrase)
        pblob = self._primary_blob()
        if not pblob or not self.is_mounted(self._primary()):
            raise VaultError("unlock the vaults first")
        if not self.test_pass(pblob, passcode):
            raise VaultError("wrong passcode; nothing changed")
        if not self.test_pass(pblob, rkey):
            raise VaultError("that recovery phrase does not open the main vault; nothing changed")
        esc = self.read_escrow()
        if esc and esc["key"] != rkey:
            raise VaultError("a different recovery phrase is already set up; nothing changed")
        if dry_run:
            res = []
            for v in self.load()["vaults"]:
                if v.get("wiped") or not self.is_mounted(v):
                    continue
                has = self.test_pass(str(self.blob(v)), rkey)
                res.append({"id": v["id"], "recovery": "ok" if has else "would_add"})
            return {"ok": True, "dry_run": True, "vaults": res}
        self.write_escrow(rkey, esc.get("previous", []) if esc else [])
        rec = self.ensure_recovery_all(passcode)
        return {"ok": rec["ok"], "stored": True, "vaults": rec["vaults"]}

    def reset_phrase(self, passcode: str, confirm: str, *, dry_run: bool = False) -> dict:
        """New recovery phrase on every vault, or none. Shown once in the result."""
        if confirm != NEW_PHRASE_CONFIRM:
            raise VaultError(f"typed confirm must be {NEW_PHRASE_CONFIRM}")
        with self._lock():
            esc = self.read_escrow()
            if not esc:
                raise VaultError("unlock the vaults and enter the current recovery phrase once first")
            parts, missing = self._participants(allow_missing=True)
            for name, dev in parts:
                if not self.test_pass(dev, passcode):
                    raise VaultError(f"passcode does not open {name}; nothing changed")
            pending = [v["id"] for v in missing]
            if dry_run:
                return {"ok": True, "dry_run": True, "would_rekey": [n for n, _ in parts],
                        "pending": pending}
            phrase = self.gen_phrase()
            nkey = recovery_key(phrase)
            # The settings partition takes the same key as every vault; no
            # phrase digest is written to the plain DATA partition (VKEY2).
            plan = [(n, d, passcode, nkey) for n, d in parts]
            added, err = self._add_all(plan, "recovery phrase", "the old recovery phrase still works")
            if err:
                return err
            old_keys = [esc["key"]] + esc["previous"]
            old_skey = self._read_settings_digest()
            # Unplugged vaults still carry the old phrase slot until they attach.
            self.write_escrow(nkey, old_keys if pending else [])
            warnings = []
            for name, dev, _, _ in added:
                olds = old_keys + [old_skey] if name == "usb-settings" else old_keys
                if not all(self._remove_key(dev, k) for k in olds if k):
                    warnings.append(f"the old recovery phrase still opens {name}")
            doc = self.load()
            for v in doc["vaults"]:
                if v.get("id") in pending:
                    v["phrase_pending"] = True
                elif any(n == v.get("id") for n, _, _, _ in added):
                    v.pop("phrase_pending", None)
                    v["recovery"] = "ok"
            self.save(doc)
        return {"ok": True, "recovery_phrase": phrase, "rekeyed": [n for n, _, _, _ in added],
                "pending": pending, "warnings": warnings}

    def verify_keys(self, passcode: str = "", phrase: str = "") -> dict:
        """Read-only: does every vault open with the passcode and with the phrase?"""
        rkey = recovery_key(phrase) if phrase else self.read_escrow().get("key", "")
        parts, missing = self._participants(allow_missing=True)
        rows = []
        for name, dev in parts:
            row: dict = {"name": name, "slots": len(self.keyslots(dev))}
            if passcode:
                row["passcode"] = self.test_pass(dev, passcode)
            if name == "usb-settings":
                # Before v0.8.27 its phrase slot was sha256(phrase + newline).
                skey = settings_recovery_key(phrase) if phrase else ""
                if rkey and self.test_pass(dev, rkey):
                    row["recovery"] = True
                elif phrase:
                    row["recovery"] = self.test_pass(dev, skey)
            elif rkey:
                row["recovery"] = self.test_pass(dev, rkey)
            rows.append(row)
        vault_rows = [r for r in rows if r["name"] != "usb-settings"]
        ok = bool(vault_rows) and bool(passcode or rkey) and all(
            r.get("passcode", True) and r.get("recovery", True) for r in rows
        ) and all(r["slots"] >= 2 for r in vault_rows)
        return {"ok": ok, "checked_passcode": bool(passcode), "checked_recovery": bool(rkey),
                "volumes": rows, "missing": [v["id"] for v in missing]}

    # ---------- Secure my vaults: drop key material on plain DATA (VKEY2) ----------
    @property
    def secure_plan_path(self) -> Path:
        return self.cfg.meta_dir / SECURE_PLAN

    def _secure_survey(self, passcode: str) -> tuple[list[dict], str]:
        """Read only. Per volume: the slots the passcode, the phrase and the
        plain-text keys open. ``weak`` maps a slot to (kind, source); the source
        is what a rollback needs to put that slot back and never leaves here."""
        if not self._primary_blob():
            raise VaultError("no main vault; nothing to secure")
        if not self.is_mounted(self._primary()):
            raise VaultError("unlock the vaults with your passcode first; nothing changed")
        esc = self.read_escrow()
        if not esc:
            raise VaultError("this stick does not have your recovery phrase stored yet: add it under "
                             "Recovery phrase (Add phrase to all vaults) first; nothing changed")
        rkey = esc["key"]
        parts, missing = self._participants(allow_missing=True)
        if missing:
            names = ", ".join(str(v.get("label") or v["id"]) for v in missing)
            raise VaultError(f"connect every vault first ({names} not connected); nothing changed")
        keyfiles = self._keyfiles()
        digest = self._read_settings_digest()
        rows = []
        for name, dev in parts:
            if not self.test_pass(dev, passcode):
                raise VaultError(f"passcode does not open {name}; nothing changed")
            slots = sorted(self.keyslots(dev))
            pslots = [s for s in slots if self._slot_opens(dev, s, passcode)]
            rslots = [s for s in slots if s not in pslots and self._slot_opens(dev, s, rkey)]
            weak: dict[int, tuple[str, str]] = {}
            other = []
            for s in slots:
                if s in pslots or s in rslots:
                    continue
                src = next((p for p in keyfiles if self._slot_opens_keyfile(dev, s, p)), "")
                if src:
                    weak[s] = ("key_file", src)
                elif digest and self._slot_opens(dev, s, digest):
                    weak[s] = ("phrase_digest", digest)
                else:
                    other.append(s)
            if not rslots and name != "usb-settings":
                raise VaultError(f"the recovery phrase does not open {name} yet; lock and unlock the "
                                 "vaults to add it, then try again; nothing changed")
            rows.append({"name": name, "dev": dev, "passcode_slots": pslots, "phrase_slots": rslots,
                         "weak": weak, "other_slots": other, "add_phrase": not rslots})
        return rows, rkey

    @staticmethod
    def _secure_view(rows: list[dict]) -> list[dict]:
        return [{"name": r["name"], "passcode_slots": r["passcode_slots"],
                 "phrase_slots": r["phrase_slots"], "remove_slots": sorted(r["weak"]),
                 "remove_kinds": sorted({k for k, _ in r["weak"].values()}),
                 "add_phrase": r["add_phrase"], "kept_other_slots": r["other_slots"]} for r in rows]

    @staticmethod
    def _secure_fp(rows: list[dict], files: list[str]) -> str:
        doc = {"volumes": [[r["name"], r["dev"], sorted(r["weak"]), r["add_phrase"]] for r in rows],
               "files": files}
        return hashlib.sha256(json.dumps(doc, sort_keys=True).encode("utf-8")).hexdigest()

    def _write_secure_plan(self, fp: str) -> None:
        self.cfg.meta_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.secure_plan_path.with_name(f".{SECURE_PLAN}.{os.getpid()}")
        tmp.write_text(json.dumps({"version": 1, "fp": fp, "at": int(self.now())}) + "\n",
                       encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.secure_plan_path)

    def _secure_plan_ok(self, fp: str) -> bool:
        try:
            doc = json.loads(self.secure_plan_path.read_text(encoding="utf-8"))
            age = self.now() - int(doc.get("at") or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            return False
        return doc.get("fp") == fp and 0 <= age <= SECURE_PLAN_MAX_AGE

    def _drop_secure_plan(self) -> None:
        try:
            self.secure_plan_path.unlink()
        except OSError:
            pass

    def secure_keys(self, passcode: str, confirm: str = "", *, dry_run: bool = False) -> dict:
        """Opt-in: stop vault.key and recovery.sha256 on DATA opening anything.

        All or nothing. Nothing is removed until the passcode and the phrase
        both open every vault and the USB settings. Then the slots the plain
        files open are killed, everything is checked again, and only then are
        the two small files shredded. Any failure before that puts every
        killed slot back. Never formats; never touches vault contents.
        """
        if not dry_run and confirm != SECURE_CONFIRM:
            raise VaultError(f"typed confirm must be {SECURE_CONFIRM}")
        with self._lock():
            rows, rkey = self._secure_survey(passcode)
            files = self.weak_files()
            view = self._secure_view(rows)
            if not files and not any(r["weak"] or r["add_phrase"] for r in rows):
                self._drop_secure_plan()
                return {"ok": True, "already_secured": True, "dry_run": dry_run,
                        "volumes": view, "remove_files": []}
            fp = self._secure_fp(rows, files)
            if dry_run:
                self._write_secure_plan(fp)
                return {"ok": True, "dry_run": True, "already_secured": False, "volumes": view,
                        "remove_files": files}
            if not self._secure_plan_ok(fp):
                raise VaultError("run the check (--dry-run) first: no recent check, or the vaults "
                                 "changed since it; nothing changed")
            return self._secure_apply(rows, rkey, passcode, files, view)

    def _secure_apply(self, rows: list[dict], rkey: str, passcode: str, files: list[str],
                      view: list[dict]) -> dict:
        plan = [(r["name"], r["dev"], passcode, rkey) for r in rows if r["add_phrase"]]
        added, err = self._add_all(plan, "recovery phrase", "nothing removed")
        if err:
            err["secured"] = False
            return err
        killed: list[tuple[str, str, str, str]] = []

        def rollback(reason: str) -> dict:
            failed = []
            for name, dev, kind, src in reversed(killed):
                if kind == "key_file":
                    rc, _, _ = self._crypt(["luksAddKey", "--batch-mode", dev, src], passcode)
                    ok = rc == 0 and self._opens_keyfile(dev, src)
                else:
                    try:
                        self._add_key(dev, passcode, src)
                        ok = self.test_pass(dev, src)
                    except VaultError:
                        ok = False
                if not ok:
                    failed.append(name)
            for name, dev, slot, _ in reversed(added):
                rc, _, _ = self._crypt(["luksKillSlot", "--batch-mode", dev, str(slot)], passcode)
                if rc != 0:
                    failed.append(name)
            res = {"ok": False, "secured": False, "rolled_back": True,
                   "error": f"{reason}; nothing changed (passcode, phrase and the old key files "
                            "work as before)"}
            if failed:
                res["error"] = f"{reason}; rollback incomplete for {', '.join(sorted(set(failed)))}"
                res["rollback_failed"] = sorted(set(failed))
            return res

        for r in rows:
            if not (self.test_pass(r["dev"], passcode) and self.test_pass(r["dev"], rkey)):
                return rollback(f"the passcode and the recovery phrase do not both open {r['name']}")
        removed_slots = []
        for r in rows:
            for slot, (kind, src) in sorted(r["weak"].items()):
                if slot in r["passcode_slots"] or slot in r["phrase_slots"]:
                    return rollback(f"key slot {slot} on {r['name']} is also a way in")
                rc, _, _ = self._crypt(["luksKillSlot", "--batch-mode", r["dev"], str(slot)], passcode)
                if rc != 0:
                    return rollback(f"could not remove key slot {slot} on {r['name']}")
                killed.append((r["name"], r["dev"], kind, src))
                removed_slots.append({"name": r["name"], "slot": slot, "kind": kind})
        keyfiles = self._keyfiles()
        digest = self._read_settings_digest()
        for r in rows:
            dev = r["dev"]
            if not (self.test_pass(dev, passcode) and self.test_pass(dev, rkey)):
                return rollback(f"the passcode or the recovery phrase no longer opens {r['name']}")
            if any(self._opens_keyfile(dev, p) for p in keyfiles) or (
                    digest and self.test_pass(dev, digest)):
                return rollback(f"a plain-text key still opens {r['name']}")
        removed, warnings = [], []
        for f in files:
            try:
                _shred_small_file(Path(f))
                removed.append(f)
            except OSError as exc:
                warnings.append(f"could not remove {f} ({exc.strerror or exc}); "
                                "it no longer opens any vault")
        self._drop_secure_plan()
        return {"ok": True, "secured": True, "volumes": view, "removed_slots": removed_slots,
                "added_phrase": [n for n, _, _, _ in added], "removed_files": removed,
                "warnings": warnings}


def _shred_small_file(path: Path, limit: int = 4096) -> None:
    """Overwrite a small key file in place, sync, unlink. Never a symlink,
    never anything bigger than a key file."""
    fd = os.open(path, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            raise OSError(22, "not a small regular key file")
        data = os.urandom(st.st_size)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.unlink(path)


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
    rk = sub.add_parser("rekey", help="old then new passcode on stdin, one per line")
    rk.add_argument("--dry-run", action="store_true")
    rc_ = sub.add_parser("recover", help="recovery phrase then new passcode on stdin")
    rc_.add_argument("--dry-run", action="store_true")
    rc_.add_argument("--skip-unrecoverable", action="store_true")
    en = sub.add_parser("enroll-recovery", help="recovery phrase then passcode on stdin")
    en.add_argument("--dry-run", action="store_true")
    mr = sub.add_parser("migrate-recovery", help="passcode on stdin; add the recovery slot")
    mr.add_argument("--dry-run", action="store_true")
    rp = sub.add_parser("reset-phrase", help="passcode on stdin; prints the new phrase once")
    rp.add_argument("--confirm", default="")
    rp.add_argument("--dry-run", action="store_true")
    vk = sub.add_parser("verify-keys", help="optional passcode, then optional phrase, on stdin")
    vk.add_argument("--no-secrets", action="store_true",
                    help="read nothing from stdin; check the stored recovery key only")
    sk = sub.add_parser("secure-keys",
                        help="passcode on stdin; remove vault.key / recovery.sha256 slots and files "
                             "(run --dry-run first)")
    sk.add_argument("--confirm", default="")
    sk.add_argument("--dry-run", action="store_true")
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
            res = vs.rekey(old, new, dry_run=args.dry_run)
        elif args.cmd == "recover":
            phrase, new = _read_stdin_lines(2)
            res = vs.recover(phrase, new, dry_run=args.dry_run,
                             skip_unrecoverable=args.skip_unrecoverable)
        elif args.cmd == "enroll-recovery":
            phrase, pw = _read_stdin_lines(2)
            res = vs.enroll_recovery(phrase, pw, dry_run=args.dry_run)
        elif args.cmd == "migrate-recovery":
            (pw,) = _read_stdin_lines(1)
            if not pw:
                raise VaultError("passcode required on stdin")
            res = vs.ensure_recovery_all(pw, dry_run=args.dry_run)
        elif args.cmd == "reset-phrase":
            (pw,) = _read_stdin_lines(1)
            res = vs.reset_phrase(pw, args.confirm, dry_run=args.dry_run)
        elif args.cmd == "verify-keys":
            pw, phrase = ("", "") if args.no_secrets else _read_stdin_lines(2)
            res = vs.verify_keys(pw, phrase)
        elif args.cmd == "secure-keys":
            (pw,) = _read_stdin_lines(1)
            if not pw:
                raise VaultError("passcode required on stdin")
            res = vs.secure_keys(pw, args.confirm, dry_run=args.dry_run)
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
