"""Stage large model files from slow USB into tmpfs RAM before Load / after Download.

First byte still comes off USB once (sequential copy). That avoids the engine
doing many small random reads against flash while loading into VRAM — which is
what makes USB Loads crawl in the high-90% range.

Staged copies live on a RAM-backed tmpfs (/tmp or /dev/shm — not tiny /run) and
are never mlock'd. They are deleted on Unload, when switching models, or when
MemAvailable gets tight so RAM stays available for KV / other work.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

RUN = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
MIN_STAGE_BYTES = int(float(os.environ.get("STICKLLM_STAGE_MIN_GB", "2")) * (1024**3))
# Keep headroom for OS + KV / activations after the copy / under pressure.
HEADROOM_BYTES = int(float(os.environ.get("STICKLLM_STAGE_HEADROOM_GB", "10")) * (1024**3))
PROGRESS = RUN / "stage-progress.json"
RAM_BUSY = RUN / "ram-busy.json"
USB_DRAIN = RUN / "usb-drain.json"
USB_DRAIN_PID = RUN / "usb-drain.pid"
USB_DRAIN_STOP = RUN / "usb-drain.stop"
# ISS-094: live flag for ram+usb download + USB→RAM Load stage (default off).
RAM_STAGE_PREFS = RUN / "ram-stage.json"


def _read_ram_stage_prefs(path: Path | None = None) -> dict:
    p = path or RAM_STAGE_PREFS
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}


def _ram_cache_explicit() -> bool | None:
    """True/False when the user or environment chose; None when unset."""
    env = str(os.environ.get("STICKLLM_RAM_CACHE", "") or "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    doc = _read_ram_stage_prefs()
    if "enabled" in doc:
        return bool(doc.get("enabled"))
    return None


def ram_cache_enabled() -> bool:
    """ISS-094: opt-in RAM download land + Load stage. Default False (SSD-friendly)."""
    return bool(_ram_cache_explicit())


BAKED_MODEL_ROOT = "/opt/stickllm/models"


def ram_cache_enabled_for(path: str | Path | None) -> bool:
    """Load-stage gate: honours an explicit choice, else on for baked USB models.

    Baked models sit on the USB stick; random reads there stall Load for
    minutes, so staging into RAM is the default for them (not for SSD models).
    """
    explicit = _ram_cache_explicit()
    if explicit is not None:
        return explicit
    if path is None:
        return False
    try:
        p = str(path)
    except Exception:
        return False
    return p == BAKED_MODEL_ROOT or p.startswith(BAKED_MODEL_ROOT + "/")


def set_ram_cache_enabled(enabled: bool, *, persist_path: Path | None = None) -> dict:
    """Write live RUN flag; optionally also persist beside vault settings."""
    enabled = bool(enabled)
    doc = {"enabled": enabled, "updated": int(time.time())}
    payload = json.dumps(doc, indent=2) + "\n"
    written: list[str] = []
    for path in (RAM_STAGE_PREFS, persist_path):
        if path is None:
            continue
        try:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            try:
                os.chmod(path, 0o666)
            except OSError:
                pass
            written.append(str(path))
        except OSError as e:
            return {
                "ok": False,
                "error": str(e),
                "enabled": enabled,
                "written": written,
            }
    return {"ok": True, "enabled": enabled, "written": written}


def ram_cache_status() -> dict:
    """Prefs + occupancy for UI / Clear RAM cache."""
    keep = active_stage_keep_names()
    staged = stage_dir_bytes()
    return {
        "ok": True,
        "enabled": ram_cache_enabled(),
        "staged_bytes": staged,
        "active_names": sorted(keep),
        "active_loaded_from_ram": bool(keep),
        "dirs": [str(d) for d in _all_stage_dirs() if d.is_dir()],
    }


def clear_ram_cache(*, force_active: bool = False) -> dict:
    """Free unused RAM stage copies. Keeps actively loaded staged basenames unless force_active."""
    keep = set() if force_active else active_stage_keep_names()
    out = free_stage(keep=keep, reason="clear-all" if force_active else "clear-unused")
    out["enabled"] = ram_cache_enabled()
    out["kept"] = sorted(keep)
    out["active_kept"] = bool(keep)
    out["staged_bytes_after"] = stage_dir_bytes()
    if keep and not force_active:
        out["warning"] = (
            "Active model is loaded from RAM cache — unload it first to clear that copy too."
        )
    return out


def _mem_available() -> int:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return 0


def _fs_free(path: Path) -> int:
    """Free bytes on the filesystem that would hold staged copies."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        st = os.statvfs(str(path))
        return int(st.f_bavail) * int(st.f_frsize)
    except OSError:
        try:
            st = os.statvfs(str(path.parent if path.name else path))
            return int(st.f_bavail) * int(st.f_frsize)
        except OSError:
            return 0


def stage_dir_for(need_bytes: int = 0) -> Path:
    """Pick a tmpfs big enough for this model. /run is often only ~6G — skip it."""
    env = os.environ.get("STICKLLM_MODEL_STAGE", "").strip()
    if env:
        return Path(env)
    need = max(int(need_bytes), MIN_STAGE_BYTES)
    candidates = (
        Path("/tmp/stickllm/model-stage"),
        Path("/dev/shm/stickllm-model-stage"),
        RUN / "model-stage",
    )
    best: Path | None = None
    best_free = -1
    for candidate in candidates:
        try:
            free = _fs_free(candidate)
        except OSError:
            free = 0
        if free >= need and free > best_free:
            best = candidate
            best_free = free
    if best is not None:
        return best
    # Last resort: largest free mount (caller may still refuse via should_stage).
    for candidate in candidates:
        free = _fs_free(candidate)
        if free > best_free:
            best = candidate
            best_free = free
    return best or Path("/tmp/stickllm/model-stage")


# Module default for free_stage / progress readers (updated when a stage starts).
STAGE_DIR = stage_dir_for(0)

def _write_progress(doc: dict) -> None:
    RUN.mkdir(parents=True, exist_ok=True)
    payload = dict(doc)
    payload["updated"] = int(time.time())
    tmp = PROGRESS.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o666)
        except OSError:
            pass
        tmp.replace(PROGRESS)
        try:
            os.chmod(PROGRESS, 0o666)
        except OSError:
            pass
    except OSError:
        pass


def clear_progress() -> None:
    try:
        PROGRESS.unlink(missing_ok=True)
    except OSError:
        pass


def _all_stage_dirs() -> list[Path]:
    env = os.environ.get("STICKLLM_MODEL_STAGE", "").strip()
    out: list[Path] = []
    if env:
        out.append(Path(env))
    for p in (
        Path("/tmp/stickllm/model-stage"),
        Path("/dev/shm/stickllm-model-stage"),
        RUN / "model-stage",
        STAGE_DIR,
    ):
        if p not in out:
            out.append(p)
    return out


def stage_dir_bytes() -> int:
    total = 0
    for d in _all_stage_dirs():
        try:
            if not d.is_dir():
                continue
            for p in d.iterdir():
                try:
                    if p.is_file():
                        total += p.stat().st_size
                except OSError:
                    pass
        except OSError:
            pass
    return total


def sibling_parts(path: Path) -> list[Path]:
    """GGUF split set (00001-of-N) or a single file."""
    import re

    name = path.name
    m = re.match(r"^(?P<stem>.+)-(?P<idx>\d{5})-of-(?P<total>\d{5})\.gguf$", name, re.I)
    if not m:
        return [path]
    total = int(m.group("total"))
    stem = m.group("stem")
    out: list[Path] = []
    for i in range(1, total + 1):
        p = path.parent / f"{stem}-{i:05d}-of-{total:05d}.gguf"
        if p.is_file():
            out.append(p)
    return out or [path]


def _path_is_staged(p: Path) -> bool:
    s = str(p)
    markers = ("/model-stage/", "/stickllm-model-stage/", "/stickllm/model-stage/")
    if any(m in s for m in markers):
        return True
    try:
        rp = p.resolve()
        for d in _all_stage_dirs():
            try:
                if d.resolve() == rp.parent.resolve() or d.resolve() in rp.parents:
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def active_stage_keep_names() -> set[str]:
    """Basenames currently referenced by model.env (do not free while loaded)."""
    keep: set[str] = set()
    env = RUN / "model.env"
    try:
        for line in env.read_text(encoding="utf-8").splitlines():
            if not line.startswith("STICKLLM_MODEL="):
                continue
            p = Path(line.split("=", 1)[1].strip())
            if _path_is_staged(p):
                keep.add(p.name)
                for sib in sibling_parts(p):
                    keep.add(sib.name)
    except OSError:
        pass
    return keep


def free_stage(*, keep: set[str] | None = None, reason: str = "reclaim") -> dict:
    """Delete staged tmpfs copies. Never mlock — this is how RAM is given back."""
    keep = keep or set()
    freed = 0
    removed: list[str] = []
    try:
        any_dir = False
        for d in _all_stage_dirs():
            if not d.is_dir():
                continue
            any_dir = True
            for p in list(d.iterdir()):
                if p.name in keep:
                    continue
                try:
                    if p.is_file():
                        sz = p.stat().st_size
                        p.unlink()
                        freed += sz
                        removed.append(p.name)
                except OSError:
                    pass
        left = stage_dir_bytes() > 0
        if not left:
            clear_progress()
        if not any_dir and not removed:
            clear_progress()
            return {"ok": True, "freed_bytes": 0, "removed": [], "reason": reason}
    except OSError as e:
        return {"ok": False, "error": str(e), "freed_bytes": freed, "removed": removed, "reason": reason}
    return {"ok": True, "freed_bytes": freed, "removed": removed, "reason": reason}


def reclaim_if_low_ram(*, need_extra: int = 0, force: bool = False) -> dict:
    """Free staged copies when MemAvailable is tight (or force=True).

    Keeps the currently loaded staged file while model.env still points at it,
    unless force=True (Unload / explicit clear).
    """
    avail = _mem_available()
    threshold = HEADROOM_BYTES + max(0, int(need_extra))
    if not force and avail >= threshold:
        return {
            "ok": True,
            "freed": False,
            "reason": "enough-ram",
            "avail": avail,
            "threshold": threshold,
            "staged_bytes": stage_dir_bytes(),
        }
    keep: set[str] = set() if force else active_stage_keep_names()
    # Under hard pressure, free even the active stage — engine must fall back
    # only after Unload; if still loaded, keep active names unless force.
    if not force and avail < HEADROOM_BYTES // 2:
        # Critical: free everything except we still keep active to avoid tearing
        # the running mmap out from under llama/ninfer mid-request.
        keep = active_stage_keep_names()
    out = free_stage(keep=keep, reason="pressure" if not force else "force")
    out.update(
        {
            "freed": bool(out.get("freed_bytes")),
            "avail_before": avail,
            "avail_after": _mem_available(),
            "threshold": threshold,
            "kept": sorted(keep),
        }
    )
    return out


def path_on_usb(path: Path) -> bool:
    """True when the file's block device reports TRAN=usb (or live DATA stick)."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    # Live StickLLM DATA / host USB mounts are almost always flash.
    s = str(resolved)
    if "/mnt/stickllm-data" in s or "/mnt/stickllm-host" in s or "/run/live/" in s:
        return True
    if s == BAKED_MODEL_ROOT or s.startswith(BAKED_MODEL_ROOT + "/") or str(path).startswith(BAKED_MODEL_ROOT + "/"):
        return True
    try:
        import subprocess

        r = subprocess.run(
            ["findmnt", "-n", "-o", "SOURCE", "-T", str(resolved)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        src = (r.stdout or "").strip()
        if not src:
            return False
        # SOURCE like /dev/sdc3 or /dev/mapper/...
        node = src.split("[", 1)[0].strip()
        if node.startswith("/dev/"):
            base = Path(node).name
            # strip partition digits: sdc3 → sdc
            while base and base[-1].isdigit():
                base = base[:-1]
            if not base:
                return False
            tran = Path(f"/sys/block/{base}/device/../../../").resolve()
            # Prefer lsblk
            r2 = subprocess.run(
                ["lsblk", "-no", "TRAN", f"/dev/{base}"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return "usb" in (r2.stdout or "").lower()
    except Exception:
        return False
    return False


def can_land_download(need_bytes: int) -> tuple[bool, Path | None, str]:
    """ISS-070: can the download land in tmpfs (and still persist to USB)?

    When True, caller should write the primary download into the returned dir and
    mirror a durable copy onto the USB models folder — avoiding USB-at-100% on
    download and again on a later USB→RAM stage.

    ISS-094: gated by ram_cache_enabled() (default off).
    """
    if not ram_cache_enabled():
        return False, None, "ram-cache-disabled"
    # ISS-071: soft-lock — another ram+usb / stage Load owns the headroom window.
    busy = ram_busy_status()
    if busy.get("held"):
        return False, None, f"ram-busy:{busy.get('reason') or 'held'}"
    need = max(int(need_bytes or 0), MIN_STAGE_BYTES)
    avail = _mem_available()
    want = need + HEADROOM_BYTES
    if avail < want:
        return False, None, f"low-ram need={want} avail={avail}"
    d = stage_dir_for(need)
    fs_free = _fs_free(d)
    if fs_free < need:
        return False, None, f"low-tmpfs need={need} free={fs_free} dir={d}"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return False, None, f"mkdir-failed:{e}"
    return True, d, f"ok need={need} avail={avail} dir={d}"


def _download_owner_alive(owner: str) -> bool:
    """True if a download process still owns this ISS-071 lock."""
    owner = str(owner or "")
    # Live pid files from GGUF/HF or NInfer download wrappers.
    for name in ("download.pid", "ninfer-model-download.pid"):
        try:
            pid = int((RUN / name).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if pid > 1:
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                pass
    # Fallback: matching downloader still in the process table.
    needles = []
    if owner.startswith("gguf-dl:"):
        needles.append("stickllm-download-model")
    if owner.startswith("ninfer-dl:"):
        needles.extend(("download-model.sh", "ninfer-model-download"))
    if not needles and ("download" in owner or owner.startswith("gguf-dl") or owner.startswith("ninfer-dl")):
        needles.extend(("stickllm-download-model", "download-model.sh", "ninfer-model-download"))
    if not needles:
        return False
    try:
        import subprocess

        for needle in needles:
            r = subprocess.run(
                ["pgrep", "-f", needle],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if (r.stdout or "").strip():
                return True
    except Exception:
        pass
    return False


def reclaim_stale_ram_busy(*, force: bool = False) -> dict:
    """ISS-089: drop leftover ram-busy when the download/Load owner is gone."""
    cur = ram_busy_status(reclaim=False)
    if not cur.get("held"):
        return {"ok": True, "reclaimed": False, "reason": "not-held"}
    reason = str(cur.get("reason") or "")
    owner = str(cur.get("owner") or "")
    # Stage-load owners are short-lived; only auto-reclaim download locks unless forced.
    is_download = "download" in reason.lower() or owner.startswith(("gguf-dl:", "ninfer-dl:"))
    if not force and not is_download:
        return {"ok": True, "reclaimed": False, "reason": "not-download"}
    if not force and _download_owner_alive(owner):
        return {"ok": True, "reclaimed": False, "reason": "owner-alive", "owner": owner}
    # Also stop a finished/orphan USB drain so Load is not blocked on stale persist.
    try:
        stop_async_usb_drain()
    except Exception:
        pass
    out = release_ram_busy(owner=owner, force=True)
    out["reclaimed"] = bool(out.get("released"))
    out["stale_owner"] = owner
    out["stale_reason"] = reason
    return out


def ram_busy_status(*, reclaim: bool = True) -> dict:
    """ISS-071 soft RAM-busy lock status."""
    if reclaim:
        try:
            reclaim_stale_ram_busy()
        except Exception:
            pass
    try:
        raw = json.loads(RAM_BUSY.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("held"):
            return raw
    except Exception:
        pass
    return {"held": False}


def acquire_ram_busy(reason: str, *, owner: str = "") -> tuple[bool, str]:
    """Acquire soft lock for ram+usb download / stage Load. Same owner may re-enter."""
    RUN.mkdir(parents=True, exist_ok=True)
    reclaim_stale_ram_busy()
    cur = ram_busy_status(reclaim=False)
    if cur.get("held"):
        if owner and str(cur.get("owner") or "") == owner:
            return True, "reentrant"
        return False, f"busy:{cur.get('reason') or cur.get('owner') or 'held'}"
    doc = {
        "held": True,
        "reason": reason or "ram-busy",
        "owner": owner or "",
        "since": int(time.time()),
    }
    try:
        tmp = RAM_BUSY.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o666)
        except OSError:
            pass
        tmp.replace(RAM_BUSY)
        try:
            os.chmod(RAM_BUSY, 0o666)
        except OSError:
            pass
    except OSError as e:
        return False, str(e)
    return True, "acquired"


def release_ram_busy(*, owner: str = "", force: bool = False) -> dict:
    """Release soft RAM-busy lock (ISS-071)."""
    cur = ram_busy_status(reclaim=False)
    if not cur.get("held"):
        try:
            RAM_BUSY.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": True, "released": False, "reason": "not-held"}
    if owner and not force and str(cur.get("owner") or "") not in ("", owner):
        return {"ok": False, "released": False, "reason": "owner-mismatch", "held_by": cur.get("owner")}
    try:
        RAM_BUSY.unlink(missing_ok=True)
    except OSError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "released": True, "was": cur}


def reserve_stage_file(path: Path, size: int) -> dict:
    """ISS-071: pre-size (fallocate) the full artifact on tmpfs so peers cannot steal bytes."""
    path = Path(path)
    need = max(0, int(size or 0))
    out: dict = {"ok": False, "path": str(path), "bytes": need}
    if need <= 0:
        out["ok"] = True
        out["reason"] = "noop"
        return out
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        out["error"] = str(e)
        return out
    # If a growing partial already exists, only extend — never shrink progress.
    try:
        if path.is_file():
            cur = path.stat().st_size
            if cur >= need:
                out["ok"] = True
                out["reason"] = "already-sized"
                out["bytes"] = cur
                return out
    except OSError:
        pass
    try:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as e:
        out["error"] = str(e)
        return out
    try:
        try:
            if hasattr(os, "posix_fallocate"):
                os.posix_fallocate(fd, 0, need)
            else:
                os.ftruncate(fd, need)
        except OSError as e:
            # Some tmpfs builds reject fallocate — truncate still reserves inode size.
            try:
                os.ftruncate(fd, need)
            except OSError:
                out["error"] = str(e)
                return out
            out["fallback"] = "ftruncate"
        out["ok"] = True
        out["reason"] = "reserved"
        return out
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _usb_drain_pid() -> int:
    try:
        return int(USB_DRAIN_PID.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def _usb_drain_pid_alive(pid: int | None = None) -> bool:
    p = int(pid if pid is not None else _usb_drain_pid())
    if p <= 1:
        return False
    try:
        os.kill(p, 0)
        return True
    except OSError:
        return False


def reclaim_stale_usb_drain(*, force: bool = False) -> dict:
    """ISS-090: clear leftover usb-drain starting/draining when the worker is gone.

    Stop/delete previously only signaled STOP + SIGTERM. If the worker died
    before writing a terminal state, ``usb-drain.json`` stayed ``draining`` and
    Load refused with “wait until Saving to USB finishes.”
    """
    cur = {}
    try:
        raw = json.loads(USB_DRAIN.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cur = raw
    except Exception:
        cur = {}
    st = str(cur.get("state") or "")
    if st not in ("starting", "draining") and not force:
        # Drop orphan pid/stop markers even when state is already terminal.
        if not _usb_drain_pid_alive():
            try:
                USB_DRAIN_PID.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                USB_DRAIN_STOP.unlink(missing_ok=True)
            except OSError:
                pass
        return {"ok": True, "reclaimed": False, "reason": "not-active", "state": st or ""}
    if not force and _usb_drain_pid_alive():
        return {
            "ok": True,
            "reclaimed": False,
            "reason": "pid-alive",
            "pid": _usb_drain_pid(),
            "state": st,
        }
    _write_usb_drain(
        {
            "state": "cancelled",
            "note": "reclaimed: orphan usb-drain (pid gone after stop/delete)",
            "was_state": st,
            "src": cur.get("src") or "",
            "usb_dir": cur.get("usb_dir") or "",
            "final_name": cur.get("final_name") or "",
            "bytes_done": cur.get("bytes_done") or 0,
        }
    )
    try:
        USB_DRAIN_PID.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        USB_DRAIN_STOP.unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True, "reclaimed": True, "was_state": st}


def usb_drain_status(*, reclaim: bool = True) -> dict:
    """ISS-073 background USB mirror status."""
    if reclaim:
        try:
            reclaim_stale_usb_drain()
        except Exception:
            pass
    try:
        raw = json.loads(USB_DRAIN.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
    except Exception:
        pass
    return {}


def _write_usb_drain(doc: dict) -> None:
    RUN.mkdir(parents=True, exist_ok=True)
    payload = dict(doc)
    payload["updated"] = int(time.time())
    tmp = USB_DRAIN.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o666)
        except OSError:
            pass
        tmp.replace(USB_DRAIN)
        try:
            os.chmod(USB_DRAIN, 0o666)
        except OSError:
            pass
    except OSError:
        pass


def stop_async_usb_drain(*, cancel_state: bool = True) -> None:
    """Signal the drain worker to exit; clear stale draining state (ISS-090)."""
    try:
        RUN.mkdir(parents=True, exist_ok=True)
        USB_DRAIN_STOP.write_text(str(int(time.time())) + "\n", encoding="utf-8")
    except OSError:
        pass
    pid = _usb_drain_pid()
    if pid > 1:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    # If the worker is already gone (or never started), do not leave
    # state=draining forever — that blocks Load via usb-persist guard.
    if cancel_state and not _usb_drain_pid_alive(pid):
        try:
            reclaim_stale_usb_drain(force=True)
        except Exception:
            # force write cancelled even if read failed
            try:
                _write_usb_drain(
                    {
                        "state": "cancelled",
                        "note": "stopped: usb-drain cancelled (no live worker)",
                    }
                )
            except Exception:
                pass
            try:
                USB_DRAIN_PID.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                USB_DRAIN_STOP.unlink(missing_ok=True)
            except OSError:
                pass


def start_async_usb_drain(
    src: Path,
    usb_dir: Path,
    *,
    expect_bytes: int = 0,
    final_name: str | None = None,
) -> dict:
    """ISS-073: HF→RAM continues while a background worker drains bytes to USB.

    Watches ``src`` (file or directory). For a directory, drains the largest
    matching ``*.ninfer`` / ``*.partial`` / ``*.part`` artifact. Copies only
    newly grown bytes into ``usb_dir/<name>.partial``, then renames to final
    when the source is complete and ``join``/stop finalizes.
    """
    import subprocess
    import textwrap

    src = Path(src)
    usb_dir = Path(usb_dir)
    out: dict = {"ok": False, "src": str(src), "usb_dir": str(usb_dir)}
    try:
        usb_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        out["error"] = str(e)
        return out
    # Replace any prior drain.
    stop_async_usb_drain()
    try:
        USB_DRAIN_STOP.unlink(missing_ok=True)
    except OSError:
        pass
    name = final_name or (src.name if src.is_file() else "")
    _write_usb_drain(
        {
            "state": "starting",
            "src": str(src),
            "usb_dir": str(usb_dir),
            "final_name": name,
            "expect_bytes": int(expect_bytes or 0),
            "bytes_done": 0,
        }
    )
    worker = textwrap.dedent(
        r"""
        import json, os, time
        from pathlib import Path

        RUN = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
        SRC = Path(os.environ["STICKLLM_DRAIN_SRC"])
        USB = Path(os.environ["STICKLLM_DRAIN_USB"])
        EXPECT = int(os.environ.get("STICKLLM_DRAIN_EXPECT") or 0)
        FINAL_NAME = (os.environ.get("STICKLLM_DRAIN_NAME") or "").strip()
        STATE = RUN / "usb-drain.json"
        STOP = RUN / "usb-drain.stop"
        PIDF = RUN / "usb-drain.pid"
        CHUNK = 8 * 1024 * 1024

        def write(doc):
            doc = dict(doc)
            doc["updated"] = int(time.time())
            tmp = STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc) + "\n", encoding="utf-8")
            tmp.replace(STATE)

        def pick_src():
            if SRC.is_file():
                # Never drain metadata sidecars (ISS-089).
                nl = SRC.name.lower()
                if nl.endswith(".stickllm.json") or nl.endswith(".json"):
                    return None
                return SRC
            if not SRC.is_dir():
                return None
            # Prefer FINAL_NAME / growing partial; never *.stickllm.json (``.ninfer.``
            # appears inside sidecar names and used to win over fallocate stubs).
            want = (FINAL_NAME or "").lower()
            cands = []
            for p in SRC.iterdir():
                if not p.is_file():
                    continue
                n = p.name.lower()
                if n.endswith(".stickllm.json") or n.endswith(".json"):
                    continue
                if not (
                    n.endswith(".ninfer")
                    or n.endswith(".ninfer.partial")
                    or n.endswith(".partial")
                    or n.endswith(".part")
                    or n.endswith(".gguf")
                    or n.endswith(".gguf.partial")
                ):
                    continue
                try:
                    st = p.stat()
                    sz = int(st.st_size)
                    mt = float(st.st_mtime)
                except OSError:
                    continue
                finished = n.endswith(".ninfer") and not n.endswith(".ninfer.partial")
                finished = finished or (n.endswith(".gguf") and not n.endswith(".gguf.partial"))
                # demote pure ``.ninfer.partial`` stubs vs real ``.part`` / growing names
                stubby = n.endswith(".ninfer.partial") or n.endswith(".gguf.partial")
                name_match = 0
                if want:
                    if n == want or n == want + ".partial" or n.startswith(want + "."):
                        name_match = 1
                cands.append((name_match, finished, not stubby, sz, mt, p))
            if not cands:
                return None
            cands.sort(key=lambda t: (t[0], t[1], t[2], t[3], t[4]))
            return cands[-1][5]

        def final_for(src_path: Path) -> Path:
            name = FINAL_NAME
            if not name:
                name = src_path.name
                for suf in (".partial", ".part"):
                    if name.endswith(suf):
                        name = name[: -len(suf)]
                        break
            return USB / name

        try:
            PIDF.write_text(str(os.getpid()) + "\n", encoding="utf-8")
        except OSError:
            pass

        copied = 0
        dest_partial = None
        src_path = None
        finalize = False
        write({"state": "draining", "src": str(SRC), "usb_dir": str(USB),
               "expect_bytes": EXPECT, "bytes_done": 0, "final_name": FINAL_NAME})

        while True:
            if STOP.is_file():
                finalize = True
            src_path = pick_src()
            if src_path is None:
                if finalize:
                    break
                time.sleep(1.0)
                continue
            dest_final = final_for(src_path)
            dest_partial = Path(str(dest_final) + ".partial")
            try:
                src_sz = src_path.stat().st_size
            except OSError:
                time.sleep(0.5)
                continue
            # Already complete on USB?
            try:
                if dest_final.is_file() and dest_final.stat().st_size == src_sz and src_sz > 0:
                    # Prefer exact match when source looks finished (no .partial/.part).
                    if not src_path.name.endswith((".partial", ".part")):
                        write({"state": "done", "src": str(src_path), "usb_dir": str(USB),
                               "path": str(dest_final), "bytes_done": src_sz,
                               "expect_bytes": EXPECT, "final_name": dest_final.name})
                        break
            except OSError:
                pass
            try:
                if dest_partial.is_file():
                    copied = dest_partial.stat().st_size
                else:
                    copied = 0
            except OSError:
                copied = 0
            if src_sz > copied:
                try:
                    with src_path.open("rb") as inf, dest_partial.open("ab" if copied else "wb") as out:
                        inf.seek(copied)
                        while True:
                            if STOP.is_file():
                                finalize = True
                            buf = inf.read(CHUNK)
                            if not buf:
                                break
                            out.write(buf)
                            copied += len(buf)
                            if copied % (64 * 1024 * 1024) < CHUNK:
                                try:
                                    out.flush()
                                    os.fsync(out.fileno())
                                except OSError:
                                    pass
                            write({"state": "draining", "src": str(src_path), "usb_dir": str(USB),
                                   "partial": str(dest_partial), "bytes_done": copied,
                                   "src_bytes": src_sz, "expect_bytes": EXPECT,
                                   "final_name": dest_final.name})
                except OSError as e:
                    write({"state": "error", "error": str(e), "bytes_done": copied,
                           "src": str(src_path), "usb_dir": str(USB)})
                    time.sleep(1.0)
                    continue
            # Finalize only when source is complete (not a partial name) and sizes match.
            # ISS-090: stop/cancel must NOT promote an incomplete *.partial to the final name.
            src_done = not src_path.name.endswith((".partial", ".part"))
            if src_done and src_sz > 0 and copied >= src_sz:
                try:
                    with dest_partial.open("rb+") as out:
                        out.flush()
                        os.fsync(out.fileno())
                except OSError:
                    pass
                try:
                    dest_partial.replace(dest_final)
                    try:
                        os.chmod(dest_final, 0o644)
                    except OSError:
                        pass
                    write({"state": "done", "src": str(src_path), "usb_dir": str(USB),
                           "path": str(dest_final), "bytes_done": copied,
                           "expect_bytes": EXPECT, "final_name": dest_final.name})
                    break
                except OSError as e:
                    write({"state": "error", "error": str(e), "bytes_done": copied,
                           "src": str(src_path), "usb_dir": str(USB)})
                    if finalize:
                        break
            if finalize:
                write({"state": "cancelled", "src": str(src_path), "usb_dir": str(USB),
                       "partial": str(dest_partial) if dest_partial else "",
                       "bytes_done": copied, "src_bytes": src_sz,
                       "expect_bytes": EXPECT, "final_name": dest_final.name,
                       "note": "stopped before source complete"})
                break
            time.sleep(0.75)

        # ISS-090: never exit while state is still starting/draining (Load guard).
        try:
            cur = json.loads(STATE.read_text(encoding="utf-8"))
            if isinstance(cur, dict) and str(cur.get("state") or "") in ("starting", "draining"):
                write({"state": "cancelled", "note": "drain worker exit",
                       "src": cur.get("src") or str(SRC), "usb_dir": cur.get("usb_dir") or str(USB),
                       "bytes_done": cur.get("bytes_done") or 0,
                       "final_name": cur.get("final_name") or FINAL_NAME})
        except Exception:
            try:
                write({"state": "cancelled", "note": "drain worker exit"})
            except Exception:
                pass
        try:
            STOP.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            PIDF.unlink(missing_ok=True)
        except OSError:
            pass
        """
    )
    env = os.environ.copy()
    env["STICKLLM_DRAIN_SRC"] = str(src)
    env["STICKLLM_DRAIN_USB"] = str(usb_dir)
    env["STICKLLM_DRAIN_EXPECT"] = str(int(expect_bytes or 0))
    env["STICKLLM_DRAIN_NAME"] = name or ""
    env["STICKLLM_RUN"] = str(RUN)
    try:
        proc = subprocess.Popen(
            ["python3", "-c", worker],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )
        try:
            USB_DRAIN_PID.write_text(str(proc.pid) + "\n", encoding="utf-8")
        except OSError:
            pass
        out["ok"] = True
        out["pid"] = proc.pid
        out["state"] = "started"
        return out
    except OSError as e:
        out["error"] = str(e)
        _write_usb_drain({"state": "error", "error": str(e)})
        return out


def join_async_usb_drain(*, timeout: float = 3600.0) -> dict:
    """Stop growth watch and wait for USB drain to finish / catch up (ISS-073)."""
    stop_async_usb_drain()
    # Re-create stop flag (stop_async may have signaled already).
    try:
        RUN.mkdir(parents=True, exist_ok=True)
        USB_DRAIN_STOP.write_text(str(int(time.time())) + "\n", encoding="utf-8")
    except OSError:
        pass
    deadline = time.time() + max(5.0, float(timeout))
    last: dict = {}
    while time.time() < deadline:
        last = usb_drain_status()
        st = str(last.get("state") or "")
        if st in ("done", "error", ""):
            break
        # Worker gone?
        alive = False
        try:
            pid = int(USB_DRAIN_PID.read_text(encoding="utf-8").strip())
            if pid > 1:
                os.kill(pid, 0)
                alive = True
        except Exception:
            alive = False
        if not alive and st not in ("starting", "draining"):
            break
        if not alive:
            # Process exited without state flip — treat empty as idle.
            if st in ("", "starting"):
                break
            # Give one more second for final state write.
            time.sleep(1.0)
            last = usb_drain_status()
            break
        time.sleep(0.5)
    try:
        USB_DRAIN_STOP.unlink(missing_ok=True)
    except OSError:
        pass
    last = usb_drain_status() or last
    last["ok"] = str(last.get("state") or "") == "done"
    return last


def persist_staged_to_usb(staged: Path, usb_dir: Path) -> dict:
    """Copy a completed staged file (and GGUF siblings) onto the durable USB dir."""
    import shutil

    out: dict = {"ok": False, "copied": [], "usb_dir": str(usb_dir)}
    staged = Path(staged)
    usb_dir = Path(usb_dir)
    if not staged.is_file():
        out["error"] = "missing staged"
        return out
    try:
        usb_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        out["error"] = str(e)
        return out
    for p in sibling_parts(staged):
        dest = usb_dir / p.name
        try:
            if dest.is_file() and dest.stat().st_size == p.stat().st_size:
                out["copied"].append(str(dest))
                continue
            tmp = Path(str(dest) + ".partial")
            shutil.copyfile(p, tmp)
            try:
                with tmp.open("rb+") as fh:
                    fh.flush()
                    os.fsync(fh.fileno())
            except OSError:
                pass
            tmp.replace(dest)
            try:
                os.chmod(dest, 0o644)
            except OSError:
                pass
            out["copied"].append(str(dest))
        except OSError as e:
            out["error"] = str(e)
            return out
    out["ok"] = True
    out["path"] = str(usb_dir / staged.name)
    return out


def should_stage(path: Path) -> tuple[bool, str]:
    # ISS-094: USB→RAM Load stage is opt-in (default off for SSD).
    if not ram_cache_enabled_for(path):
        return False, "ram-cache-disabled"
    busy = ram_busy_status()
    if busy.get("held") and "load" not in str(busy.get("reason") or "").lower():
        # Allow Load that already owns the lock; refuse competing stage.
        if "download" in str(busy.get("reason") or "").lower() or "ram+usb" in str(
            busy.get("reason") or ""
        ):
            return False, f"ram-busy:{busy.get('reason')}"
    if not path.is_file():
        return False, "missing"
    try:
        size = path.stat().st_size
    except OSError:
        return False, "stat-failed"
    parts = sibling_parts(path)
    total = 0
    for p in parts:
        try:
            total += p.stat().st_size
        except OSError:
            return False, "stat-failed"
    if total < MIN_STAGE_BYTES:
        return False, "small"
    if not path_on_usb(path):
        return False, "not-usb"
    avail = _mem_available()
    need = total + HEADROOM_BYTES
    if avail < need:
        return False, f"low-ram need={need} avail={avail}"
    # Pick a mount that can hold this file (/run is often only ~6G).
    global STAGE_DIR
    STAGE_DIR = stage_dir_for(total)
    fs_free = _fs_free(STAGE_DIR)
    if fs_free < total:
        return False, f"low-tmpfs need={total} free={fs_free} dir={STAGE_DIR}"
    return True, f"ok size={total} avail={avail} fs_free={fs_free} dir={STAGE_DIR}"


def find_existing_staged(parts: list[Path]) -> Path | None:
    """Return main staged path if a complete same-size copy already exists in ANY stage dir.

    Avoids a second USB→RAM copy when /dev/shm already has the file but
    stage_dir_for would prefer /tmp (more free space). Prefers the first
    complete hit; caller should drop duplicates in other mounts.
    """
    if not parts:
        return None
    main = parts[0]
    for d in _all_stage_dirs():
        try:
            if not d.is_dir():
                continue
            dest_main = d / main.name
            if not dest_main.is_file():
                continue
            if all(
                (d / p.name).is_file() and (d / p.name).stat().st_size == p.stat().st_size
                for p in parts
            ):
                return dest_main
        except OSError:
            continue
    return None


def _dedupe_staged(parts: list[Path], keep_dir: Path) -> None:
    """Delete complete duplicates of these names outside keep_dir (one RAM copy only)."""
    names = {p.name for p in parts}
    keep_dir = keep_dir.resolve() if keep_dir.exists() else keep_dir
    for d in _all_stage_dirs():
        try:
            if not d.is_dir():
                continue
            try:
                if d.resolve() == keep_dir:
                    continue
            except OSError:
                if d == keep_dir:
                    continue
            for p in list(d.iterdir()):
                if p.is_file() and (p.name in names or p.name in {n + ".partial" for n in names}):
                    try:
                        p.unlink()
                    except OSError:
                        pass
        except OSError:
            pass


def _drop_partials(parts: list[Path]) -> None:
    """Remove leftover *.partial for these names across stage dirs."""
    want = {p.name + ".partial" for p in parts}
    for d in _all_stage_dirs():
        try:
            if not d.is_dir():
                continue
            for p in list(d.iterdir()):
                if p.is_file() and p.name in want:
                    try:
                        p.unlink()
                    except OSError:
                        pass
        except OSError:
            pass


def stage_model_to_ram(path: str | Path) -> dict:
    """Copy USB model (and GGUF siblings) into tmpfs. Returns paths for Load.

    Never mlock. Other staged files are freed first so RAM is not piled up.
    """
    global STAGE_DIR
    src = Path(path)
    result: dict = {
        "ok": True,
        "staged": False,
        "path": str(src),
        "reason": "",
    }
    if not src.is_file():
        result["reason"] = "missing"
        return result
    parts = sibling_parts(src)
    try:
        total = sum(p.stat().st_size for p in parts)
    except OSError:
        result["reason"] = "stat-failed"
        return result

    # Already in tmpfs (ISS-070 download landed here) — no USB re-read.
    if _path_is_staged(src):
        STAGE_DIR = src.parent
        free_stage(keep={p.name for p in parts}, reason="already-ram")
        _write_progress(
            {
                "state": "done",
                "phase": "staged",
                "percent": 100,
                "bytes_done": total,
                "bytes_total": total,
                "path": str(src),
                "note": "download already in RAM",
            }
        )
        result["staged"] = True
        result["path"] = str(src)
        result["reason"] = "already-ram"
        return result

    # Prefer an already-complete RAM copy in any tmpfs (download stage or prior Load).
    # ISS-094: skip reuse when RAM cache is disabled — Load from USB/SSD path instead.
    if ram_cache_enabled_for(src):
        existing = find_existing_staged(parts)
        if existing is not None:
            STAGE_DIR = existing.parent
            _dedupe_staged(parts, STAGE_DIR)
            _drop_partials(parts)
            free_stage(keep={p.name for p in parts}, reason="reuse-staged")
            _write_progress(
                {
                    "state": "done",
                    "phase": "staged",
                    "percent": 100,
                    "bytes_done": total,
                    "bytes_total": total,
                    "src": str(src),
                    "dest": str(existing),
                    "caption": "Already in RAM — loading…",
                }
            )
            result.update(
                {
                    "staged": True,
                    "path": str(existing),
                    "reused": True,
                    "reason": f"reused {existing}",
                }
            )
            return result

    ok, reason = should_stage(src)
    result["reason"] = reason
    if not ok:
        # Still reclaim leftovers if we're short on RAM.
        if "low-ram" in reason or "low-tmpfs" in reason:
            reclaim_if_low_ram(force=False)
        return result
    # ISS-071: soft-lock the stage/Load window so a ram+usb download cannot race.
    got, why = acquire_ram_busy("stage-load", owner=f"stage:{src.name}")
    if not got:
        result["reason"] = f"ram-busy:{why}"
        result["ok"] = False
        return result
    STAGE_DIR = stage_dir_for(total)
    # Make room: drop other staged models (keep only this set once copy starts).
    reclaim_if_low_ram(need_extra=total, force=False)
    free_stage(keep={p.name for p in parts}, reason="switch-model")
    _drop_partials(parts)
    # Re-check after reclaim — another path may have appeared, or RAM dropped.
    existing = find_existing_staged(parts)
    if existing is not None:
        STAGE_DIR = existing.parent
        _dedupe_staged(parts, STAGE_DIR)
        _write_progress(
            {
                "state": "done",
                "phase": "staged",
                "percent": 100,
                "bytes_done": total,
                "bytes_total": total,
                "src": str(src),
                "dest": str(existing),
                "caption": "Already in RAM — loading…",
            }
        )
        release_ram_busy(owner=f"stage:{src.name}")
        result.update(
            {
                "staged": True,
                "path": str(existing),
                "reused": True,
                "reason": f"reused {existing}",
            }
        )
        return result
    ok, reason = should_stage(src)
    if not ok:
        release_ram_busy(owner=f"stage:{src.name}", force=True)
        result["reason"] = reason
        return result
    STAGE_DIR = stage_dir_for(total)
    STAGE_DIR.mkdir(parents=True, exist_ok=True)

    dest_main = STAGE_DIR / src.name
    # Reuse if already staged same size in the chosen dir.
    try:
        if dest_main.is_file() and all(
            (STAGE_DIR / p.name).is_file() and (STAGE_DIR / p.name).stat().st_size == p.stat().st_size
            for p in parts
        ):
            _write_progress(
                {
                    "state": "done",
                    "phase": "staged",
                    "percent": 100,
                    "bytes_done": total,
                    "bytes_total": total,
                    "src": str(src),
                    "dest": str(dest_main),
                    "caption": "Already in RAM — loading…",
                }
            )
            release_ram_busy(owner=f"stage:{src.name}")
            result.update({"staged": True, "path": str(dest_main), "reused": True, "reason": "reused"})
            return result
    except OSError:
        pass

    done = 0
    _write_progress(
        {
            "state": "copying",
            "phase": "usb-to-ram",
            "percent": 0,
            "bytes_done": 0,
            "bytes_total": total,
            "src": str(src),
            "dest": str(dest_main),
            "caption": "Copying from USB to RAM…",
        }
    )
    chunk = 8 * 1024 * 1024
    try:
        for p in parts:
            dest = STAGE_DIR / p.name
            # Path.with_suffix(".ninfer.partial") replaces .ninfer — OK.
            # Prefer explicit name so multi-dot stems stay stable.
            tmp = dest.parent / (dest.name + ".partial")
            with p.open("rb") as inf, tmp.open("wb") as out:
                while True:
                    buf = inf.read(chunk)
                    if not buf:
                        break
                    out.write(buf)
                    done += len(buf)
                    pct = min(99.0, (done / total) * 100.0) if total else 0
                    _write_progress(
                        {
                            "state": "copying",
                            "phase": "usb-to-ram",
                            "percent": round(pct, 1),
                            "bytes_done": done,
                            "bytes_total": total,
                            "src": str(src),
                            "dest": str(dest_main),
                            "file": p.name,
                            "caption": "Copying from USB to RAM…",
                        }
                    )
            tmp.replace(dest)
    except OSError as e:
        clear_progress()
        release_ram_busy(owner=f"stage:{src.name}", force=True)
        result.update({"ok": False, "error": str(e), "path": str(src), "reason": f"copy-failed:{e}"})
        return result

    _write_progress(
        {
            "state": "done",
            "phase": "staged",
            "percent": 100,
            "bytes_done": total,
            "bytes_total": total,
            "src": str(src),
            "dest": str(dest_main),
            "caption": "Copied to RAM — loading into GPU…",
        }
    )
    # Load path keeps the soft-lock until activate finishes / Unload; release here
    # only when we are not handing off to an engine Load (caller may re-acquire).
    release_ram_busy(owner=f"stage:{src.name}")
    result.update({"staged": True, "path": str(dest_main), "bytes": total, "reason": "copied"})
    return result


def read_stage_progress() -> dict:
    try:
        raw = json.loads(PROGRESS.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}
