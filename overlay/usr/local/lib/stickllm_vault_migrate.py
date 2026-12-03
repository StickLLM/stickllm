#!/usr/bin/env python3
"""StickLLM vault move (USB <-> SSD).

Moves the one live vault between the USB STICKLLM-DATA partition and a folder
on the host SSD. Two actions only: "Move vault to SSD" and "Move vault to
USB". There is no sync, no merge and no delete handling.

How a move works (logical copy, not a byte copy of the blob):

  1. Preflight   free space, destination safety, existing vault at the target.
  2. Quiesce     stop add-ons, remount the live vault read-only so nothing can
                 write while we copy (writers get an error, never silent loss).
  3. Copy        new LUKS2 blob at <dest>/stickllm-vault.img.migrating, same
                 keyslots (header clone), fresh ext4, rsync the files in.
  4. Verify      fsck the copy, re-open it with the passcode.
  5. Cutover     close the old vault, back up any vault already at the target
                 (.backup-<stamp>), rename the new blob into place, open it,
                 point meta / location / computers record at it, then rename
                 the old blob to .migrated-<stamp>.
  6. Cleanup     restart add-ons on the new vault.

Never two live vaults: the old blob and any replaced blob are renamed away
from stickllm-vault.img (find-vault only matches that name and *.img, and
these names do not end in .img).

The passcode is only ever passed on stdin: to `migrate-start`, then to the
detached worker, then to cryptsetup. It is never in argv, the environment, a
file, the journal or a log.

Crash safety: a journal under the vault meta dir records the phase. Before
cutover a crash is rolled back (old vault untouched). During cutover the
reconciler (run at boot, no passcode needed) looks at which files exist and
either finishes or undoes the rename sequence. The rename of the new blob into
place is the point of no return.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

try:  # POSIX only; tests on Windows run without it.
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore

GIB = 1 << 30
MIB = 1 << 20
BLOB_NAME = "stickllm-vault.img"
TMP_SUFFIX = ".migrating"
NONSPARSE_FSTYPES = {"exfat", "vfat", "msdos", "fat", "fat32", "fuse.exfat", "fuse.vfat"}
FAT32_FSTYPES = {"vfat", "msdos", "fat", "fat32", "fuse.vfat"}
FAT32_MAX_GIB = 3
RESERVE_BYTES = 1 * GIB
MIN_GIB = 1
CONFIRM_WORD = "MOVE-VAULT"

PHASE_LABELS = {
    "queued": "Starting",
    "preparing": "Preparing the new vault",
    "quiescing": "Pausing the vault",
    "copying": "Copying your files",
    "verifying": "Checking the copy",
    "cutover": "Switching to the new vault",
    "cleanup": "Finishing up",
    "done": "Done",
}
PHASE_RANGE = {
    "queued": (0, 1),
    "preparing": (1, 6),
    "quiescing": (6, 8),
    "copying": (8, 90),
    "verifying": (90, 96),
    "cutover": (96, 99),
    "cleanup": (99, 100),
    "done": (100, 100),
}
ACTIVE_STATES = ("starting", "running")


class MigrateError(Exception):
    def __init__(self, message: str, code: str = "failed"):
        super().__init__(message)
        self.code = code


class Cancelled(Exception):
    pass


class Result:
    def __init__(self, rc: int = 0, stdout: str = "", stderr: str = ""):
        self.rc = rc
        self.stdout = stdout
        self.stderr = stderr

    @property
    def ok(self) -> bool:
        return self.rc == 0


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------


class Config:
    def __init__(
        self,
        run: Optional[str] = None,
        mnt: Optional[str] = None,
        mapper_name: Optional[str] = None,
        data_mnt: Optional[str] = None,
        meta_dir: Optional[str] = None,
        vault_bin: Optional[str] = None,
        mig_mapper_name: Optional[str] = None,
        keyfile: Optional[str] = None,
        reserve_bytes: int = RESERVE_BYTES,
    ):
        env = os.environ
        self.run = Path(run or env.get("STICKLLM_RUN", "/run/stickllm"))
        self.mnt = Path(mnt or env.get("STICKLLM_VAULT_MNT", "/var/lib/stickllm/vault"))
        self.mapper_name = mapper_name or env.get("STICKLLM_VAULT_MAPPER", "stickllm-vault")
        self.mig_mapper_name = mig_mapper_name or (self.mapper_name + "-mig")
        self.data_mnt = Path(data_mnt or env.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
        self._meta_dir = meta_dir or env.get("STICKLLM_VAULT_META", "")
        self.vault_bin = vault_bin or env.get("STICKLLM_VAULT_BIN", "/usr/local/bin/stickllm-vault")
        self._keyfile = keyfile
        self.reserve_bytes = reserve_bytes

    @property
    def mapper(self) -> str:
        return "/dev/mapper/" + self.mapper_name

    @property
    def mig_mapper(self) -> str:
        return "/dev/mapper/" + self.mig_mapper_name

    @property
    def mig_mnt(self) -> Path:
        return self.run / "vault-mig"

    @property
    def state_file(self) -> Path:
        return self.run / "vault-job.json"

    @property
    def lock_file(self) -> Path:
        return self.run / "vault-job.lock"

    @property
    def log_file(self) -> Path:
        return self.run / "vault-job.log"

    def meta_dir(self, host: "Host") -> Path:
        if self._meta_dir:
            return Path(self._meta_dir)
        if host.is_mount(str(self.data_mnt)):
            return self.data_mnt / "vault-meta"
        return Path("/var/lib/stickllm/vault-meta")

    def keyfile(self, host: "Host") -> Path:
        if self._keyfile:
            return Path(self._keyfile)
        if host.is_mount(str(self.data_mnt)):
            return self.data_mnt / "vault.key"
        return Path("/var/lib/stickllm/vault.key")


# --------------------------------------------------------------------------
# Host: everything that touches the machine, so tests can swap it out.
# --------------------------------------------------------------------------


class Host:
    """Real implementation. Tests subclass this with an in-memory machine."""

    def run(self, cmd: Sequence[str], input_text: Optional[str] = None, timeout: Optional[float] = None) -> Result:
        try:
            p = subprocess.run(
                list(cmd),
                input=input_text.encode("utf-8") if isinstance(input_text, str) else input_text,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as e:
            return Result(127, "", str(e))
        except subprocess.TimeoutExpired:
            return Result(124, "", "timed out")
        return Result(
            p.returncode,
            p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"),
        )

    def stream(
        self,
        cmd: Sequence[str],
        on_text: Callable[[str], None],
        should_cancel: Callable[[], bool],
    ) -> Tuple[int, str]:
        """Run cmd, feed merged stdout/stderr text to on_text, stop on cancel."""
        proc = subprocess.Popen(
            list(cmd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        tail = ""
        fd = proc.stdout.fileno()  # type: ignore[union-attr]
        cancelled = False
        while True:
            if should_cancel():
                cancelled = True
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
                break
            ready, _, _ = select.select([fd], [], [], 0.5)
            if ready:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                text = chunk.decode("utf-8", "replace")
                tail = (tail + text)[-4096:]
                on_text(text)
            elif proc.poll() is not None:
                break
        try:
            rc = proc.wait(timeout=30 if cancelled else None)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()
            rc = proc.wait()
        return rc, tail

    def spawn_detached(self, argv: Sequence[str], stdin_bytes: bytes, unit: str, log_path: str) -> int:
        """Start the worker outside the caller's cgroup, passphrase on stdin."""
        attempts: List[List[str]] = []
        if shutil.which("systemd-run"):
            attempts.append(["systemd-run", "--scope", "--quiet", "--collect", "--unit=" + unit, *argv])
        attempts.append(list(argv))
        last_pid = 0
        for cmd in attempts:
            log = open(log_path, "ab")
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                    close_fds=True,
                )
            finally:
                log.close()
            try:
                assert proc.stdin is not None
                proc.stdin.write(stdin_bytes)
                proc.stdin.close()
            except OSError:
                pass
            last_pid = proc.pid
            time.sleep(0.4)
            rc = proc.poll()
            if rc is None or rc == 0:
                return proc.pid
        return last_pid

    def is_mount(self, path: str) -> bool:
        return os.path.ismount(path)

    def disk_usage(self, path: str) -> Tuple[int, int, int]:
        """(total, used, free) bytes of the filesystem holding path."""
        st = os.statvfs(path)
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
        return total, used, free

    def fstype(self, path: str) -> str:
        r = self.run(["findmnt", "-n", "-o", "FSTYPE", "--target", path])
        return r.stdout.strip().splitlines()[0].strip().lower() if r.ok and r.stdout.strip() else ""

    def pid_alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        cmdline = Path("/proc/%d/cmdline" % pid)
        if cmdline.exists():
            try:
                return "stickllm_vault_migrate" in cmdline.read_text(errors="replace")
            except OSError:
                return True
        return True

    def kill(self, pid: int, sig: int) -> None:
        os.kill(pid, sig)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def now_stamp(ts: Optional[float] = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime(ts if ts is not None else time.time()))


def atomic_write_json(path: Path, doc: Dict[str, Any], mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    data = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    os.replace(tmp, path)


def read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def is_nonsparse(fstype: str) -> bool:
    return (fstype or "").strip().lower() in NONSPARSE_FSTYPES


def is_fat32(fstype: str) -> bool:
    return (fstype or "").strip().lower() in FAT32_FSTYPES


def gib_ceil(n: float) -> int:
    return int(math.ceil(n / GIB))


def under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def friendly_copy_error(tail: str) -> str:
    low = (tail or "").lower()
    if "no space left" in low or "enospc" in low:
        return "The destination ran out of space while copying."
    if "input/output error" in low or "i/o error" in low:
        return "The drive reported an error while copying. It may have been unplugged."
    if "read-only file system" in low:
        return "The destination became read-only while copying."
    return "Copying files failed."


_PROGRESS_RE = re.compile(r"(?:^|\s)([\d,]{1,20})\s+(\d{1,3})%")


def parse_rsync_progress(text: str) -> Optional[int]:
    """Bytes copied from the newest `--info=progress2` line in text, if any."""
    best: Optional[int] = None
    for line in re.split(r"[\r\n]+", text):
        m = _PROGRESS_RE.search(line)
        if m:
            try:
                best = int(m.group(1).replace(",", ""))
            except ValueError:
                pass
    return best


# --------------------------------------------------------------------------
# Job state (UI polling) and journal (crash recovery)
# --------------------------------------------------------------------------


class JobState:
    def __init__(self, cfg: Config, doc: Optional[Dict[str, Any]] = None):
        self.cfg = cfg
        self.doc: Dict[str, Any] = doc or {}
        self._last_write = 0.0
        self._started = time.time()

    def write(self, force: bool = True) -> None:
        now = time.time()
        if not force and now - self._last_write < 0.5:
            return
        self._last_write = now
        self.doc["updated"] = int(now)
        atomic_write_json(self.cfg.state_file, self.doc, 0o600)

    def update(self, **kw: Any) -> None:
        self.doc.update(kw)
        self.write()

    def set_phase(self, phase: str, message: Optional[str] = None) -> None:
        lo, _hi = PHASE_RANGE[phase]
        self.doc.update(
            phase=phase,
            label=PHASE_LABELS[phase],
            message=message or PHASE_LABELS[phase],
            percent=lo,
            eta_seconds=None,
        )
        self.write()

    def copy_progress(self, done: int, total: int, started: float) -> None:
        lo, hi = PHASE_RANGE["copying"]
        frac = min(1.0, done / total) if total > 0 else 0.0
        elapsed = max(0.001, time.time() - started)
        rate = done / elapsed
        eta = int((total - done) / rate) if rate > 0 and total > done else None
        self.doc.update(
            percent=int(lo + (hi - lo) * frac),
            bytes_done=int(done),
            bytes_total=int(total),
            rate_bps=int(rate),
            eta_seconds=eta,
        )
        self.write(force=False)


class Journal:
    def __init__(self, cfg: Config, host: Host):
        self.path = cfg.meta_dir(host) / "migration-journal.json"
        self.doc: Dict[str, Any] = {}

    def load(self) -> Optional[Dict[str, Any]]:
        self.doc = read_json(self.path) or {}
        return self.doc or None

    def start(self, doc: Dict[str, Any]) -> None:
        self.doc = dict(doc)
        self.save()

    def save(self) -> None:
        atomic_write_json(self.path, self.doc, 0o600)

    def update(self, **kw: Any) -> None:
        self.doc.update(kw)
        self.save()


# --------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------


class Mover:
    def __init__(self, cfg: Optional[Config] = None, host: Optional[Host] = None):
        self.cfg = cfg or Config()
        self.host = host or Host()
        self.cancel_requested = False
        self.job: Optional[JobState] = None
        self.journal: Optional[Journal] = None
        self.cut: Dict[str, bool] = {}
        self._pass = ""
        self._ro = False
        self._addons_stopped = False

    # -- discovery ---------------------------------------------------------

    def source_blob(self) -> Optional[Path]:
        meta = self.cfg.meta_dir(self.host)
        try:
            raw = (meta / "container").read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return Path(raw) if raw else None

    def _wipe_after(self) -> str:
        try:
            raw = (self.cfg.meta_dir(self.host) / "wipe_after").read_text(encoding="utf-8")
        except OSError:
            return "0"
        digits = re.sub(r"[^0-9]", "", raw)
        return digits or "0"

    def classify(self, path: Path) -> str:
        return "usb" if under(path, self.cfg.data_mnt) else "ssd"

    def default_dest(self, kind: str) -> Optional[Path]:
        if kind == "usb":
            return self.cfg.data_mnt / "vault"
        return None

    # -- preflight ---------------------------------------------------------

    def preflight(
        self,
        kind: str,
        dst: Optional[str] = None,
        size_gb: Optional[int] = None,
        in_job: bool = False,
    ) -> Dict[str, Any]:
        cfg, host = self.cfg, self.host
        errors: List[Dict[str, str]] = []
        warnings: List[str] = []

        def err(code: str, msg: str) -> None:
            errors.append({"code": code, "message": msg})

        out: Dict[str, Any] = {"ok": False, "kind": kind, "confirm_word": CONFIRM_WORD}
        if kind not in ("ssd", "usb"):
            err("bad_kind", "Choose Move vault to SSD or Move vault to USB.")
            return self._finish_preflight(out, errors, warnings)

        active = None if in_job else self._active_job()
        if active:
            err("busy", "A vault move is already running.")
            return self._finish_preflight(out, errors, warnings)

        if not host.is_mount(str(cfg.mnt)):
            err("locked", "Unlock the vault first. The move needs the vault open.")
        src = self.source_blob()
        if src is None:
            err("no_vault", "No vault is set up on this computer.")
        elif not src.is_file():
            err("no_source", "The vault file could not be found: %s" % src)

        dst_dir: Optional[Path] = None
        if dst:
            dst_dir = Path(dst.rstrip("/") or "/")
            if dst_dir.name == BLOB_NAME:
                dst_dir = dst_dir.parent
        else:
            dst_dir = self.default_dest(kind)
        if dst_dir is None:
            err("no_dest", "Choose a folder on the SSD for the vault.")

        if kind == "usb" and not host.is_mount(str(cfg.data_mnt)):
            err("no_usb", "The StickLLM USB data partition is not available.")
        if dst_dir is not None and kind == "usb" and not under(dst_dir, cfg.data_mnt):
            err("not_usb", "The USB destination must be on the StickLLM data partition.")
        if dst_dir is not None and kind == "ssd" and under(dst_dir, cfg.data_mnt):
            err("not_ssd", "Pick a folder on the SSD, not on the StickLLM USB.")

        if src is not None:
            out["source"] = {
                "blob": str(src),
                "where": self.classify(src),
                "size_bytes": src.stat().st_size if src.is_file() else 0,
            }

        if dst_dir is not None and not errors:
            self._check_dest(out, errors, warnings, src, dst_dir, size_gb)
        elif dst_dir is not None:
            out["dest"] = {"folder": str(dst_dir), "blob": str(dst_dir / BLOB_NAME)}
        return self._finish_preflight(out, errors, warnings)

    def _finish_preflight(self, out: Dict[str, Any], errors: List[Dict[str, str]], warnings: List[str]) -> Dict[str, Any]:
        out["errors"] = errors
        out["warnings"] = warnings
        out["ok"] = not errors
        if errors:
            out["error"] = errors[0]["message"]
            out["error_code"] = errors[0]["code"]
        return out

    def _check_dest(
        self,
        out: Dict[str, Any],
        errors: List[Dict[str, str]],
        warnings: List[str],
        src: Optional[Path],
        dst_dir: Path,
        size_gb: Optional[int],
    ) -> None:
        cfg, host = self.cfg, self.host

        def err(code: str, msg: str) -> None:
            errors.append({"code": code, "message": msg})

        final = dst_dir / BLOB_NAME
        dest: Dict[str, Any] = {"folder": str(dst_dir), "blob": str(final)}
        out["dest"] = dest

        if src is not None and final.exists() and final.resolve() == src.resolve():
            err("same", "The vault is already in that folder.")
            return

        probe = dst_dir if dst_dir.is_dir() else dst_dir.parent
        if not probe.is_dir():
            err("no_folder", "That folder is not available: %s" % dst_dir)
            return

        ok, why = self.check_root(str(dst_dir))
        if not ok:
            err("unsafe", why or "That folder cannot be used for the vault.")
            return

        fstype = host.fstype(str(probe))
        dest["fstype"] = fstype
        sparse = not is_nonsparse(fstype)
        dest["sparse"] = sparse

        _total, used_fs, _free_unused = (0, 0, 0)
        try:
            _total, used_fs, _free_unused = host.disk_usage(str(cfg.mnt))
        except OSError:
            err("no_usage", "Could not read how much space the vault uses.")
            return
        _t, _u, free = host.disk_usage(str(probe))

        cur_bytes = src.stat().st_size if src is not None and src.is_file() else 0
        cur_gib = max(MIN_GIB, gib_ceil(cur_bytes))
        need_min_gib = max(MIN_GIB, gib_ceil(used_fs * 1.15 + GIB))
        usable_gib = int((free - cfg.reserve_bytes) // GIB)

        if is_fat32(fstype):
            if need_min_gib > FAT32_MAX_GIB:
                err(
                    "fat32_limit",
                    "That drive is formatted FAT32, which cannot hold a vault bigger than %d GiB. "
                    "Your vault needs about %d GiB." % (FAT32_MAX_GIB, need_min_gib),
                )
                return
            max_gib = FAT32_MAX_GIB
        else:
            max_gib = max(need_min_gib, cur_gib)

        if sparse:
            if free < used_fs * 1.15 + cfg.reserve_bytes:
                err(
                    "space",
                    "Not enough free space at the destination. Needs about %s, has %s free."
                    % (_fmt(used_fs * 1.15 + cfg.reserve_bytes), _fmt(free)),
                )
                return
            default_gib = max(need_min_gib, min(cur_gib, max_gib))
        else:
            if usable_gib < need_min_gib:
                err(
                    "space",
                    "Not enough free space at the destination. The vault needs about %d GiB "
                    "(plus 1 GiB spare) and this drive has %s free." % (need_min_gib, _fmt(free)),
                )
                return
            default_gib = min(max(need_min_gib, int(math.ceil(need_min_gib * 1.5))), usable_gib, max_gib)
            warnings.append(
                "This drive (%s) cannot create sparse files, so the vault takes its full size on disk "
                "and creating it can take a while." % (fstype.upper() or "unknown")
            )

        if size_gb:
            want = int(size_gb)
            if want < need_min_gib:
                err("size_small", "The new vault must be at least %d GiB to hold your files." % need_min_gib)
                return
            if is_fat32(fstype) and want > FAT32_MAX_GIB:
                err("fat32_limit", "FAT32 cannot hold a vault bigger than %d GiB." % FAT32_MAX_GIB)
                return
            if not sparse and want > usable_gib:
                err("space", "That size does not fit. This drive has room for about %d GiB." % max(0, usable_gib))
                return
            new_gib = want
        else:
            new_gib = default_gib

        dest["new_size_gib"] = new_gib
        dest["min_size_gib"] = need_min_gib
        dest["free_bytes"] = free
        out["used_bytes"] = used_fs

        existing: Optional[Dict[str, Any]] = None
        if final.exists():
            is_luks = self.host.run(["cryptsetup", "isLuks", str(final)]).ok
            try:
                size = final.stat().st_size
            except OSError:
                size = 0
            stamp = now_stamp()
            existing = {
                "path": str(final),
                "size_bytes": size,
                "is_luks": is_luks,
                "backup_to": str(self._unique(dst_dir / (BLOB_NAME + ".backup-" + stamp))),
            }
            warnings.append(
                "A vault is already in that folder. It will be kept as a backup "
                "(%s) and replaced by the vault you are moving." % Path(existing["backup_to"]).name
            )
        dest["existing_vault"] = existing
        out["needs_replace"] = existing is not None

        speed = 45 * MIB if sparse else 25 * MIB
        out["estimate_seconds"] = int(used_fs / speed) + 60
        warnings.append(
            "The vault is read-only during the move and add-ons are paused. "
            "Keep both drives plugged in and the computer on."
        )
        if src is not None:
            warnings.append(
                "The old vault file is kept next to where it was (renamed .migrated-<date>) "
                "so you can delete it after checking the new one."
            )

    def check_root(self, folder: str) -> Tuple[bool, str]:
        r = self.host.run([self.cfg.vault_bin, "migrate-hook", "check-root", folder], timeout=60)
        if r.ok:
            return True, ""
        lines = [ln for ln in (r.stderr or "").splitlines() if ln.strip() and not ln.startswith("NOTE")]
        msg = lines[-1] if lines else "That folder cannot be used for the vault."
        return False, re.sub(r"^stickllm-vault:\s*", "", msg)

    def _unique(self, p: Path) -> Path:
        if not p.exists():
            return p
        for i in range(2, 100):
            cand = p.with_name("%s-%d" % (p.name, i))
            if not cand.exists():
                return cand
        return p.with_name("%s-%s" % (p.name, uuid.uuid4().hex[:6]))

    # -- job state / start / status / cancel ------------------------------

    def _read_state(self) -> Optional[Dict[str, Any]]:
        return read_json(self.cfg.state_file)

    def _live(self, st: Dict[str, Any]) -> bool:
        pid = int(st.get("pid") or 0)
        if self.host.pid_alive(pid):
            return True
        # The worker has not reported its pid yet.
        return st.get("state") == "starting" and pid == 0 and time.time() - float(st.get("started") or 0) < 20

    def _active_job(self) -> Optional[Dict[str, Any]]:
        st = self._read_state()
        if not st or st.get("state") not in ACTIVE_STATES:
            return None
        return st if self._live(st) else None

    def start(
        self,
        kind: str,
        dst: Optional[str],
        size_gb: Optional[int],
        replace_existing: bool,
        passphrase: str,
    ) -> Dict[str, Any]:
        if not passphrase:
            return {"ok": False, "error": "Enter the vault passcode.", "error_code": "no_passcode"}
        lock = self._take_lock()
        try:
            self._clear_stale_job()
            pf = self.preflight(kind, dst, size_gb)
            if not pf["ok"]:
                return pf
            if pf.get("needs_replace") and not replace_existing:
                return {
                    "ok": False,
                    "error": "A vault is already in that folder. Confirm replacing it.",
                    "error_code": "replace_required",
                    "preflight": pf,
                }
            src = self.source_blob()
            assert src is not None
            r = self.host.run(
                ["cryptsetup", "open", "--test-passphrase", "--type", "luks2", str(src), "--key-file=-"],
                input_text=passphrase,
                timeout=120,
            )
            if not r.ok:
                return {"ok": False, "error": "That passcode was not accepted.", "error_code": "bad_passcode"}

            job_id = uuid.uuid4().hex[:12]
            dest = pf["dest"]
            job = JobState(
                self.cfg,
                {
                    "job_id": job_id,
                    "state": "starting",
                    "kind": kind,
                    "phase": "queued",
                    "label": PHASE_LABELS["queued"],
                    "message": "Starting the move",
                    "percent": 0,
                    "cancellable": True,
                    "source": str(src),
                    "dest": dest["blob"],
                    "dest_folder": dest["folder"],
                    "new_size_gib": dest["new_size_gib"],
                    "replace_existing": bool(pf.get("needs_replace")),
                    "started": int(time.time()),
                    "pid": 0,
                },
            )
            job.write()
            argv = [
                sys.executable or "python3",
                os.path.abspath(__file__),
                "run",
                "--job-id", job_id,
                "--kind", kind,
                "--dst", dest["folder"],
                "--size", str(dest["new_size_gib"]),
            ]
            if pf.get("needs_replace"):
                argv.append("--replace")
            self.cfg.run.mkdir(parents=True, exist_ok=True)
            pid = self.host.spawn_detached(
                argv,
                (passphrase + "\n").encode("utf-8"),
                "stickllm-vault-move-" + job_id,
                str(self.cfg.log_file),
            )
            cur = self._read_state()
            if cur and not cur.get("pid"):
                cur["pid"] = pid
                atomic_write_json(self.cfg.state_file, cur)
            return {"ok": True, "job_id": job_id, "state": "starting", "dest": dest["blob"], "preflight": pf}
        finally:
            self._release_lock(lock)

    def _take_lock(self) -> Any:
        self.cfg.run.mkdir(parents=True, exist_ok=True)
        if fcntl is None or not hasattr(fcntl, "flock") or not hasattr(fcntl, "LOCK_EX"):
            return None
        f = open(self.cfg.lock_file, "a+")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    def _release_lock(self, f: Any) -> None:
        if f is None:
            return
        try:
            fcntl.flock(f, fcntl.LOCK_UN)  # type: ignore[union-attr]
        finally:
            f.close()

    def _clear_stale_job(self) -> None:
        st = self._read_state()
        if st and st.get("state") in ACTIVE_STATES and not self._live(st):
            self.reconcile(live=True)
            st = self._read_state()
            if st and st.get("state") in ACTIVE_STATES:
                st.update(state="failed", error="The move stopped unexpectedly.", cancellable=False)
                atomic_write_json(self.cfg.state_file, st)

    def status(self) -> Dict[str, Any]:
        st = self._read_state()
        if not st:
            return {"ok": True, "state": "idle"}
        if st.get("state") in ACTIVE_STATES and not self._live(st):
            # Worker died. Undo or finish whatever it left behind.
            rec = self.reconcile(live=True)
            st = self._read_state() or st
            if st.get("state") in ACTIVE_STATES:
                st.update(state="failed", error="The move stopped unexpectedly. " + rec.get("message", ""))
                atomic_write_json(self.cfg.state_file, st)
        out = dict(st)
        out["ok"] = True
        out.pop("pid", None)
        return out

    def cancel(self) -> Dict[str, Any]:
        st = self._read_state()
        if not st or st.get("state") not in ACTIVE_STATES:
            return {"ok": False, "error": "No vault move is running.", "error_code": "idle"}
        if not st.get("cancellable", True):
            return {
                "ok": False,
                "error": "Too late to cancel: the move is switching to the new vault. It finishes in a moment.",
                "error_code": "not_cancellable",
            }
        pid = int(st.get("pid") or 0)
        st["cancel_requested"] = True
        st["message"] = "Cancelling…"
        atomic_write_json(self.cfg.state_file, st)
        if pid and self.host.pid_alive(pid):
            try:
                self.host.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        return {"ok": True, "state": "cancelling"}

    # -- the worker --------------------------------------------------------

    def request_cancel(self, *_a: Any) -> None:
        if self.cut.get("point_of_no_return") or self.cut.get("started"):
            return
        self.cancel_requested = True

    def _check_cancel(self) -> None:
        if self.cancel_requested:
            raise Cancelled()

    def run_job(
        self,
        job_id: str,
        kind: str,
        dst_folder: str,
        size_gb: int,
        replace: bool,
        passphrase: str,
    ) -> Dict[str, Any]:
        """Worker entry point. Returns the final state document."""
        cfg = self.cfg
        self._pass = passphrase
        self.cut = {}
        self.job = JobState(cfg, read_json(cfg.state_file) or {"job_id": job_id})
        self.job.doc.update(state="running", pid=os.getpid(), cancellable=True)
        self.job.write()
        self.journal = Journal(cfg, self.host)
        src = self.source_blob()
        final = Path(dst_folder) / BLOB_NAME
        tmp = Path(dst_folder) / (BLOB_NAME + TMP_SUFFIX)
        stamp = now_stamp()
        backup = self._unique(Path(dst_folder) / (BLOB_NAME + ".backup-" + stamp)) if replace else None
        quarantine = None
        if src is not None:
            quarantine = self._unique(src.with_name(src.name + ".migrated-" + stamp))
        self.paths = {"src": src, "final": final, "tmp": tmp, "backup": backup, "quarantine": quarantine}
        try:
            if src is None:
                raise MigrateError("No vault is set up on this computer.")
            self.journal.start(
                {
                    "version": 1,
                    "job_id": job_id,
                    "kind": kind,
                    "phase": "preparing",
                    "src": str(src),
                    "src_root": str(src.parent),
                    "final": str(final),
                    "dest_root": dst_folder,
                    "tmp": str(tmp),
                    "backup": str(backup) if backup else "",
                    "dst_had_existing": bool(replace),
                    "quarantine": str(quarantine),
                    "started": int(time.time()),
                }
            )
            self._pipeline(kind, Path(dst_folder), size_gb, replace)
            return self._finish_ok()
        except Cancelled:
            return self._abort("canceled", "Move cancelled. Your vault was not changed.")
        except MigrateError as e:
            return self._abort("failed", str(e))
        except Exception as e:  # noqa: BLE001
            return self._abort("failed", "Unexpected problem: %s" % type(e).__name__)
        finally:
            self._pass = ""

    # pipeline pieces -------------------------------------------------------

    def _pipeline(self, kind: str, dst_dir: Path, size_gb: int, replace: bool) -> None:
        cfg, host, job, jr = self.cfg, self.host, self.job, self.journal
        assert job is not None and jr is not None
        src: Path = self.paths["src"]
        tmp: Path = self.paths["tmp"]
        final: Path = self.paths["final"]

        # 1. Preparing: re-check, make the new LUKS blob.
        job.set_phase("preparing", "Checking the destination")
        pf = self.preflight(kind, str(dst_dir), size_gb, in_job=True)
        if not pf["ok"]:
            raise MigrateError(pf.get("error") or "Preflight failed.")
        try:
            dst_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise MigrateError("Could not create the destination folder (%s)." % e.strerror)
        if tmp.exists():
            tmp.unlink()
        self._check_cancel()

        job.set_phase("preparing", "Creating the new encrypted vault")
        hdr = cfg.run / (".vault-mig-header-" + str(job.doc.get("job_id", "x")))
        self._create_blob(src, tmp, size_gb, hdr)
        self._check_cancel()

        # 2. Open the new vault on the side and format it.
        self._open_new(tmp)
        self._check_cancel()

        # 3. Quiesce the live vault.
        jr.update(phase="quiescing")
        job.set_phase("quiescing", "Pausing add-ons and making the vault read-only")
        self._quiesce()
        self._check_cancel()

        # 4. Copy.
        jr.update(phase="copying")
        job.set_phase("copying", "Copying your files")
        self._copy(pf.get("used_bytes") or 0)
        self._check_cancel()

        # 5. Verify.
        jr.update(phase="verifying")
        job.set_phase("verifying", "Checking the copy")
        self._verify(tmp)
        self._check_cancel()

        # 6. Cutover. After this point cancel is refused.
        self._cutover(replace)

        # 7. Cleanup.
        job.set_phase("cleanup", "Restarting add-ons")
        self._post_cutover(kind)

    def _create_blob(self, src: Path, tmp: Path, size_gb: int, hdr: Path) -> None:
        host = self.host
        size_bytes = size_gb * GIB
        self.paths["tmp_created"] = True
        try:
            with open(tmp, "wb") as f:
                f.truncate(size_bytes)
        except OSError as e:
            raise MigrateError("Could not create the new vault file (%s)." % (e.strerror or e))
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass

        carried = False
        if hdr.exists():
            hdr.unlink()
        r = host.run(["cryptsetup", "luksHeaderBackup", str(src), "--header-backup-file", str(hdr)], timeout=120)
        if r.ok:
            r = host.run(
                ["cryptsetup", "luksHeaderRestore", "--batch-mode", str(tmp), "--header-backup-file", str(hdr)],
                timeout=120,
            )
            carried = r.ok
        try:
            if hdr.exists():
                hdr.unlink()
        except OSError:
            pass

        if not carried:
            self._fresh_format(tmp)
        else:
            self.job.doc["recovery_phrase_carried"] = True  # type: ignore[union-attr]
            self.job.write()  # type: ignore[union-attr]
        self.paths["header_cloned"] = carried

    def _fresh_format(self, tmp: Path) -> None:
        """New LUKS with the passcode and the stick key file. No recovery slot."""
        cfg, host = self.cfg, self.host
        pw = self._pass
        r = host.run(
            ["cryptsetup", "luksFormat", "--type", "luks2", "--pbkdf", "argon2id",
             "--batch-mode", "--key-file=-", str(tmp)],
            input_text=pw,
            timeout=600,
        )
        if not r.ok:
            raise MigrateError("Could not set up encryption on the new vault.")
        kf = cfg.keyfile(host)
        if kf.is_file():
            host.run(
                ["cryptsetup", "luksAddKey", "--batch-mode", "--key-file=-", str(tmp), str(kf)],
                input_text=pw,
                timeout=600,
            )
        self.job.doc["recovery_phrase_carried"] = False  # type: ignore[union-attr]
        self.job.doc["warning"] = (  # type: ignore[union-attr]
            "The recovery phrase could not be carried over. Your passcode still works; "
            "set a new recovery phrase after the move."
        )
        self.job.write()  # type: ignore[union-attr]

    def _open_new(self, tmp: Path) -> None:
        cfg, host = self.cfg, self.host
        gb = int(self.job.doc.get("new_size_gib") or 1)  # type: ignore[union-attr]
        open_cmd = ["cryptsetup", "open", "--type", "luks2", "--key-file=-", str(tmp), cfg.mig_mapper_name]
        r = host.run(open_cmd, input_text=self._pass, timeout=300)
        if not r.ok and self.paths.get("header_cloned"):
            self._fresh_format(tmp)
            r = host.run(open_cmd, input_text=self._pass, timeout=300)
        if not r.ok:
            raise MigrateError("The new vault would not open with your passcode.")
        self.paths["mig_open"] = True
        timeout = min(3600, 300 + 45 * max(1, gb))
        r = host.run(
            ["mkfs.ext4", "-F", "-q", "-E", "nodiscard,lazy_itable_init=1,lazy_journal_init=1",
             "-L", "STICKVAULT", cfg.mig_mapper],
            timeout=timeout,
        )
        if not r.ok:
            raise MigrateError("Could not format the new vault.")
        try:
            cfg.mig_mnt.mkdir(parents=True, exist_ok=True)
            os.chmod(cfg.mig_mnt, 0o700)
        except OSError:
            pass
        r = host.run(["mount", cfg.mig_mapper, str(cfg.mig_mnt)], timeout=120)
        if not r.ok:
            raise MigrateError("Could not mount the new vault.")
        self.paths["mig_mounted"] = True

    def _hook(self, *args: str, stdin: Optional[str] = None, timeout: float = 900) -> Result:
        return self.host.run([self.cfg.vault_bin, "migrate-hook", *args], input_text=stdin, timeout=timeout)

    def _quiesce(self) -> None:
        cfg, host = self.cfg, self.host
        self._addons_stopped = True
        self._hook("stop-addons", timeout=900)
        self._check_cancel()
        r = host.run(["sync"], timeout=300)
        r = host.run(["mount", "-o", "remount,ro", str(cfg.mnt)], timeout=60)
        if not r.ok:
            raise MigrateError(
                "The vault is busy, so it could not be paused safely. "
                "Close anything using the vault and try again."
            )
        self._ro = True

    def _copy(self, used_bytes: int) -> None:
        cfg, host, job = self.cfg, self.host, self.job
        assert job is not None
        total = max(1, int(used_bytes))
        started = time.time()
        buf = {"text": ""}

        def on_text(text: str) -> None:
            buf["text"] = (buf["text"] + text)[-512:]
            done = parse_rsync_progress(buf["text"])
            if done is not None:
                job.copy_progress(done, total, started)

        rc, tail = host.stream(
            ["rsync", "-aHAX", "--numeric-ids", "-x", "--exclude=/lost+found",
             "--info=progress2", str(cfg.mnt) + "/", str(cfg.mig_mnt) + "/"],
            on_text,
            lambda: self.cancel_requested,
        )
        if self.cancel_requested:
            raise Cancelled()
        if rc != 0:
            raise MigrateError(friendly_copy_error(tail))
        job.doc.update(percent=PHASE_RANGE["copying"][1], bytes_done=total, bytes_total=total)
        job.write()

    def _verify(self, tmp: Path) -> None:
        cfg, host = self.cfg, self.host
        host.run(["sync"], timeout=300)
        r = host.run(["umount", str(cfg.mig_mnt)], timeout=300)
        if not r.ok:
            raise MigrateError("Could not finish writing the new vault.")
        self.paths["mig_mounted"] = False
        r = host.run(["e2fsck", "-fn", cfg.mig_mapper], timeout=1800)
        if r.rc not in (0,):
            raise MigrateError("The copy did not pass its integrity check. Your vault was not changed.")
        r = host.run(["cryptsetup", "close", cfg.mig_mapper_name], timeout=120)
        if not r.ok:
            raise MigrateError("Could not close the new vault after checking it.")
        self.paths["mig_open"] = False
        r = host.run(
            ["cryptsetup", "open", "--test-passphrase", "--type", "luks2", str(tmp), "--key-file=-"],
            input_text=self._pass,
            timeout=300,
        )
        if not r.ok:
            raise MigrateError("The new vault did not accept your passcode. Your vault was not changed.")

    # cutover --------------------------------------------------------------

    def _cutover(self, replace: bool) -> None:
        cfg, host, job, jr = self.cfg, self.host, self.job, self.journal
        assert job is not None and jr is not None
        src: Path = self.paths["src"]
        tmp: Path = self.paths["tmp"]
        final: Path = self.paths["final"]
        backup: Optional[Path] = self.paths["backup"]
        self.cut = {"started": True}
        job.doc["cancellable"] = False
        job.set_phase("cutover", "Switching to the new vault")
        jr.update(phase="cutover")
        try:
            # B1: drop the live vault.
            self._hook("drop-view", timeout=120)
            self.cut["view_dropped"] = True
            host.run(["sync"], timeout=300)
            r = host.run(["umount", str(cfg.mnt)], timeout=120)
            if not r.ok:
                raise MigrateError("The old vault is still in use, so the switch was stopped. Nothing was lost.")
            self.cut["src_unmounted"] = True
            r = host.run(["cryptsetup", "close", cfg.mapper_name], timeout=120)
            if not r.ok:
                raise MigrateError("The old vault could not be closed, so the switch was stopped. Nothing was lost.")
            self.cut["src_closed"] = True

            # B2: keep a vault that was already at the destination.
            if replace and final.exists():
                assert backup is not None
                os.rename(final, backup)
                self.cut["dst_backed_up"] = True

            # B3: the point of no return.
            os.rename(tmp, final)
            self.cut["renamed_final"] = True
            self.cut["point_of_no_return"] = True
            jr.update(step="renamed")

            # B4: open the moved vault at the normal mount.
            r = host.run(
                ["cryptsetup", "open", "--type", "luks2", "--key-file=-", str(final), cfg.mapper_name],
                input_text=self._pass,
                timeout=300,
            )
            if not r.ok:
                raise MigrateError("The moved vault would not open.")
            self.cut["dst_open"] = True
            cfg.mnt.mkdir(parents=True, exist_ok=True)
            r = host.run(["mount", cfg.mapper, str(cfg.mnt)], timeout=120)
            if not r.ok:
                raise MigrateError("The moved vault would not mount.")
            self.cut["dst_mounted"] = True

            # B5: pointers.
            r = self._hook("write-meta", str(final.parent), str(final), timeout=120)
            if not r.ok:
                raise MigrateError("Could not record the new vault location.")
            self.cut["meta_written"] = True
            jr.update(step="meta")
        except MigrateError:
            # The old blob is still on disk and untouched, so undo the switch.
            self._rollback_cutover()
            raise

        # B6: retire the old blob. Not fatal if it fails.
        quarantine: Optional[Path] = self.paths["quarantine"]
        retired = False
        if quarantine is not None and src.exists() and src.resolve() != final.resolve():
            try:
                os.rename(src, quarantine)
                retired = True
                jr.update(step="retired")
            except OSError:
                job.doc["warning"] = (
                    "The old vault file could not be renamed. Delete or move %s yourself so only one vault is left."
                    % src
                )
        job.doc["old_vault"] = str(quarantine) if retired else str(src)
        job.doc["old_vault_retired"] = retired
        if backup is not None and self.cut.get("dst_backed_up"):
            job.doc["replaced_backup"] = str(backup)
        job.write()

    def _rollback_cutover(self) -> None:
        """Put the old vault back exactly as it was. Best effort, in reverse order."""
        cfg, host = self.cfg, self.host
        c = self.cut
        src: Path = self.paths["src"]
        tmp: Path = self.paths["tmp"]
        final: Path = self.paths["final"]
        backup: Optional[Path] = self.paths["backup"]
        try:
            if c.get("dst_mounted"):
                host.run(["umount", str(cfg.mnt)], timeout=120)
            if c.get("dst_open"):
                host.run(["cryptsetup", "close", cfg.mapper_name], timeout=120)
            if c.get("renamed_final") and final.exists() and not tmp.exists():
                os.rename(final, tmp)
            if c.get("dst_backed_up") and backup is not None and backup.exists() and not final.exists():
                os.rename(backup, final)
            if c.get("src_closed"):
                host.run(
                    ["cryptsetup", "open", "--type", "luks2", "--key-file=-", str(src), cfg.mapper_name],
                    input_text=self._pass,
                    timeout=300,
                )
            if c.get("src_unmounted") or c.get("src_closed"):
                host.run(["mount", cfg.mapper, str(cfg.mnt)], timeout=120)
            elif host.is_mount(str(cfg.mnt)):
                host.run(["mount", "-o", "remount,rw", str(cfg.mnt)], timeout=60)
            if c.get("meta_written"):
                self._hook("write-meta", str(src.parent), str(src), timeout=120)
            self._ro = False
            self.cut = {}
        except OSError:
            pass

    def _post_cutover(self, kind: str) -> None:
        pw = self._pass
        self._hook("json-state", "unlocked", "vault moved", timeout=60)
        self._hook("sync-settings", stdin=pw + "\n", timeout=300)
        self._hook("refresh-view", timeout=600)
        self._addons_stopped = False
        self._ro = False

    # finishing ------------------------------------------------------------

    def _cleanup_side(self) -> None:
        cfg, host = self.cfg, self.host
        if self.paths.get("mig_mounted"):
            host.run(["umount", str(cfg.mig_mnt)], timeout=120)
        if self.paths.get("mig_open") or host.run(["cryptsetup", "status", cfg.mig_mapper_name]).ok:
            host.run(["cryptsetup", "close", cfg.mig_mapper_name], timeout=120)
        try:
            if cfg.mig_mnt.is_dir():
                cfg.mig_mnt.rmdir()
        except OSError:
            pass
        tmp: Path = self.paths["tmp"]
        try:
            if tmp.exists() and not self.cut.get("renamed_final"):
                tmp.unlink()
        except OSError:
            pass

    def _finish_ok(self) -> Dict[str, Any]:
        assert self.job is not None and self.journal is not None
        self._cleanup_side()
        self.journal.update(phase="done", outcome="completed", finished=int(time.time()))
        self.job.doc.update(
            state="done",
            phase="done",
            label=PHASE_LABELS["done"],
            message="Your vault now lives at %s" % self.paths["final"],
            percent=100,
            eta_seconds=None,
            cancellable=False,
            moved_to=str(self.paths["final"]),
        )
        self.job.write()
        return self.job.doc

    def _abort(self, outcome: str, message: str) -> Dict[str, Any]:
        job = self.job
        try:
            self._undo_before_cutover()
        except Exception:  # noqa: BLE001
            pass
        if self.cut:
            # Rollback did not finish. Leave the journal open so the boot-time
            # reconcile can finish the job without a passcode.
            message += " The vault will be repaired the next time the stick starts."
        elif self.journal is not None:
            try:
                self.journal.update(phase="done", outcome="rolled_back", finished=int(time.time()), error=message)
            except OSError:
                pass
        if job is not None:
            job.doc.update(
                state="canceled" if outcome == "canceled" else "failed",
                message=message,
                error=None if outcome == "canceled" else message,
                cancellable=False,
                eta_seconds=None,
            )
            try:
                job.write()
            except OSError:
                pass
            return job.doc
        return {"state": "failed", "error": message}

    def _undo_before_cutover(self) -> None:
        host, cfg = self.host, self.cfg
        self._cleanup_side()
        if self._ro and host.is_mount(str(cfg.mnt)) and not self.cut.get("src_unmounted"):
            host.run(["mount", "-o", "remount,rw", str(cfg.mnt)], timeout=60)
            self._ro = False
        if self._addons_stopped and host.is_mount(str(cfg.mnt)):
            self._hook("refresh-view", timeout=600)
            self._addons_stopped = False
        if host.is_mount(str(cfg.mnt)):
            self._hook("json-state", "unlocked", "vault move stopped", timeout=60)

    # -- boot / crash reconcile -------------------------------------------

    def reconcile(self, live: bool = False) -> Dict[str, Any]:
        """Finish or undo an interrupted move. Needs no passcode."""
        cfg, host = self.cfg, self.host
        running = self._active_job()
        if running:
            return {"ok": True, "action": "busy", "message": "A vault move is still running."}
        jr = Journal(cfg, host)
        doc = jr.load()
        if not doc or doc.get("phase") in (None, "", "done"):
            st = self._read_state()
            if doc and st and st.get("state") in ACTIVE_STATES and st.get("job_id") == doc.get("job_id"):
                ok = doc.get("outcome") == "completed"
                st.update(
                    state="done" if ok else "failed",
                    cancellable=False,
                    error=None if ok else (doc.get("error") or "The move did not finish."),
                )
                atomic_write_json(cfg.state_file, st)
            return {"ok": True, "action": "none", "message": "Nothing to recover."}
        phase = str(doc.get("phase"))
        src = Path(doc.get("src") or "")
        final = Path(doc.get("final") or "")
        tmp = Path(doc.get("tmp") or "")
        backup = Path(doc["backup"]) if doc.get("backup") else None
        quarantine = Path(doc["quarantine"]) if doc.get("quarantine") else None
        had_existing = bool(doc.get("dst_had_existing"))

        host.run(["umount", str(cfg.mig_mnt)], timeout=60)
        host.run(["cryptsetup", "close", cfg.mig_mapper_name], timeout=60)

        action = "rolled_back"
        message = "An interrupted vault move was undone. Your vault was not changed."
        if phase == "cutover":
            new_in_place = (
                final.is_file()
                and not tmp.exists()
                and (not had_existing or (backup is not None and backup.exists()))
            )
            if new_in_place:
                action = "completed"
                message = "An interrupted vault move was finished. Your vault is at %s." % final
                self._reconcile_forward(doc, src, final, quarantine, live)
            else:
                self._reconcile_back(doc, src, tmp, final, backup, live)
        else:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            if live and host.is_mount(str(cfg.mnt)):
                host.run(["mount", "-o", "remount,rw", str(cfg.mnt)], timeout=60)
        jr.update(phase="done", outcome=action, finished=int(time.time()), reconciled=True)
        st = self._read_state()
        if st and st.get("state") in ACTIVE_STATES and st.get("job_id") == doc.get("job_id"):
            st.update(
                state="done" if action == "completed" else "failed",
                message=message,
                error=None if action == "completed" else message,
                cancellable=False,
            )
            atomic_write_json(cfg.state_file, st)
        return {"ok": True, "action": action, "message": message}

    def _reconcile_forward(self, doc: Dict[str, Any], src: Path, final: Path, quarantine: Optional[Path], live: bool) -> None:
        self._hook("write-meta", str(final.parent), str(final), timeout=120)
        if quarantine is not None and src.exists() and src.resolve() != final.resolve():
            try:
                os.rename(src, quarantine)
            except OSError:
                pass

    def _reconcile_back(
        self,
        doc: Dict[str, Any],
        src: Path,
        tmp: Path,
        final: Path,
        backup: Optional[Path],
        live: bool,
    ) -> None:
        host, cfg = self.host, self.cfg
        try:
            if tmp.exists():
                tmp.unlink()
            if backup is not None and backup.exists() and not final.exists():
                os.rename(backup, final)
        except OSError:
            pass
        if src.is_file():
            self._hook("write-meta", str(src.parent), str(src), timeout=120)
            if live and host.is_mount(str(cfg.mnt)):
                host.run(["mount", "-o", "remount,rw", str(cfg.mnt)], timeout=60)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _fmt(n: float) -> str:
    n = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return ("%.0f %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024
    return "%.1f TiB" % n


def _emit(doc: Dict[str, Any], rc: int = 0) -> int:
    sys.stdout.write(json.dumps(doc) + "\n")
    sys.stdout.flush()
    return rc


def _read_pass() -> str:
    data = sys.stdin.read()
    if sys.stdin.isatty():
        data = data.rstrip("\n")
    elif data.endswith("\n"):
        data = data[:-1]
    return data


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="stickllm-vault migrate")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--kind", choices=["ssd", "usb"], required=True)
        p.add_argument("--dst", default="")
        p.add_argument("--size", type=int, default=0)

    p = sub.add_parser("preflight")
    common(p)
    p = sub.add_parser("start")
    common(p)
    p.add_argument("--replace", action="store_true")
    p = sub.add_parser("run")
    common(p)
    p.add_argument("--job-id", required=True)
    p.add_argument("--replace", action="store_true")
    sub.add_parser("status")
    sub.add_parser("cancel")
    sub.add_parser("reconcile")

    a = ap.parse_args(list(argv) if argv is not None else None)
    mover = Mover()
    if a.cmd == "preflight":
        res = mover.preflight(a.kind, a.dst or None, a.size or None)
        return _emit(res, 0 if res.get("ok") else 1)
    if a.cmd == "start":
        res = mover.start(a.kind, a.dst or None, a.size or None, a.replace, _read_pass())
        return _emit(res, 0 if res.get("ok") else 1)
    if a.cmd == "status":
        return _emit(mover.status())
    if a.cmd == "cancel":
        res = mover.cancel()
        return _emit(res, 0 if res.get("ok") else 1)
    if a.cmd == "reconcile":
        return _emit(mover.reconcile())
    if a.cmd == "run":
        passphrase = _read_pass()
        signal.signal(signal.SIGTERM, mover.request_cancel)
        signal.signal(signal.SIGINT, mover.request_cancel)
        sys.stderr.write("vault-move: job %s starting\n" % a.job_id)
        res = mover.run_job(a.job_id, a.kind, a.dst, a.size or 1, a.replace, passphrase)
        sys.stderr.write("vault-move: job %s %s\n" % (a.job_id, res.get("state")))
        return 0 if res.get("state") == "done" else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
