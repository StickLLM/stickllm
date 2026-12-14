#!/usr/bin/env python3
"""Read-only system snapshot for the desktop monitor.

NVIDIA numbers come from nvidia-smi, AMD numbers from amdgpu sysfs, names
from lspci (0.5.9). Missing sources say unavailable, never a made-up value. This module never starts or stops
the model, and it does not read secrets.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUN_DIR = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
ACTIVE_ENGINE_FILE = Path(
    os.environ.get(
        "STICKLLM_ACTIVE_ENGINE_FILE",
        "/var/lib/stickllm/experimental/active-engine.json",
    )
)
# The unit that actually serves :8080. llama.cpp stays inactive while Strata
# or NInfer is the default, so the monitor must not report that unit.
_ENGINE_UNITS = {
    "llama.cpp": ("stickllm-llama.service",),
    "ninfer-all": ("stickllm-exp-engine.service",),
    "strata": ("stickllm-strata-openai.service", "stickllm-exp-engine.service"),
    "qwengine": ("stickllm-exp-engine.service",),
}
_LAST_CPU: tuple[int, int] | None = None
_STATE_LOCK = threading.Lock()

# Bounded-timeout + TTL-cached statvfs so a busy USB/SSD mount during a large
# model download never stalls /api/system in uninterruptible D-state wait.
_DISK_USAGE_TTL = 10.0
_DISK_USAGE_TIMEOUT = 1.5
_DISK_USAGE_LOCK = threading.Lock()
_DISK_USAGE_CACHE: dict[str, tuple[float, object]] = {}
_DISK_USAGE_INFLIGHT: dict[str, threading.Event] = {}


def _disk_usage_cached(
    path: str | Path,
    *,
    timeout: float = _DISK_USAGE_TIMEOUT,
    ttl: float = _DISK_USAGE_TTL,
):
    key = str(path)
    now = time.monotonic()
    with _DISK_USAGE_LOCK:
        hit = _DISK_USAGE_CACHE.get(key)
        if hit is not None and (now - hit[0]) < ttl:
            return hit[1]
        ev = _DISK_USAGE_INFLIGHT.get(key)
        if ev is not None:
            if hit is not None:
                return hit[1]
            wait_ev = ev
            started = False
        else:
            wait_ev = threading.Event()
            _DISK_USAGE_INFLIGHT[key] = wait_ev
            started = True

    if started:
        def _probe() -> None:
            try:
                res = shutil.disk_usage(path)
            except OSError:
                res = None
            with _DISK_USAGE_LOCK:
                if res is not None:
                    _DISK_USAGE_CACHE[key] = (time.monotonic(), res)
                _DISK_USAGE_INFLIGHT.pop(key, None)
                wait_ev.set()

        threading.Thread(target=_probe, name="stickllm-statvfs", daemon=True).start()

    finished = wait_ev.wait(timeout=max(0.05, float(timeout)))
    with _DISK_USAGE_LOCK:
        hit = _DISK_USAGE_CACHE.get(key)
    if hit is not None:
        return hit[1]
    if not finished:
        raise TimeoutError(f"disk_usage timed out for {key}")
    raise OSError(f"disk_usage failed for {key}")


def _kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def cpu_block(stat_text: str | None = None, load_text: str | None = None) -> dict:
    """CPU load, and a percent once two samples exist. Missing files stay unavailable."""
    global _LAST_CPU
    if stat_text is None:
        stat_text = _read(Path("/proc/stat"))
    if load_text is None:
        load_text = _read(Path("/proc/loadavg"))
    if not stat_text.strip() and not load_text.strip():
        return {"available": False, "message": "CPU stats are unavailable"}
    load = None
    bits = load_text.split()
    if len(bits) >= 3:
        try:
            load = [float(bits[0]), float(bits[1]), float(bits[2])]
        except ValueError:
            load = None
    percent = None
    line = ""
    for row in stat_text.splitlines():
        if row.startswith("cpu "):
            line = row
            break
    if line:
        nums = []
        for part in line.split()[1:]:
            try:
                nums.append(int(part))
            except ValueError:
                nums = []
                break
        if len(nums) >= 4:
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            total = sum(nums)
            with _STATE_LOCK:
                prev = _LAST_CPU
                _LAST_CPU = (total, idle)
            if prev is not None:
                dt = total - prev[0]
                di = idle - prev[1]
                if dt > 0:
                    percent = round(100.0 * (dt - di) / dt, 1)
    if percent is None and load is None:
        return {"available": False, "message": "CPU stats are unavailable"}
    return {"available": True, "percent": percent, "load": load}


def memory_block(meminfo: str | None = None) -> dict:
    if meminfo is None:
        meminfo = _read(Path("/proc/meminfo"))
    if not meminfo.strip():
        return {"available": False, "message": "Memory stats are unavailable"}
    vals: dict[str, int] = {}
    for line in meminfo.splitlines():
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        parts = rest.strip().split()
        if not parts:
            continue
        try:
            vals[key] = int(parts[0]) * 1024
        except ValueError:
            continue
    total = vals.get("MemTotal")
    avail = vals.get("MemAvailable")
    if total is None or avail is None:
        return {"available": False, "message": "Memory stats are unavailable"}
    used = max(0, total - avail)
    # tmpfs model stage (/dev/shm, /tmp) shows up here — not in a small
    # "anon-only" reading. Surface it so System Monitor isn't confusing during
    # USB→RAM copy (USB pegged, Shared climbing, "used" still looks modest).
    shmem = int(vals.get("Shmem") or 0)
    cached = int(vals.get("Cached") or 0)
    return {
        "available": True,
        "total": total,
        "used": used,
        "free": avail,
        "shared": shmem,
        "cached": cached,
    }


def gpu_block(runner=None) -> dict:
    """Query nvidia-smi. A missing command is unavailable, never a made-up reading."""
    if runner is None:
        if shutil.which("nvidia-smi") is None:
            return {"available": False, "message": "GPU stats are unavailable"}

        def runner(argv: list[str]) -> subprocess.CompletedProcess:
            return subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )

    try:
        proc = runner(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ]
        )
    except (OSError, subprocess.SubprocessError):
        return {"available": False, "message": "GPU stats are unavailable"}
    stdout = getattr(proc, "stdout", "") or ""
    code = getattr(proc, "returncode", 1)
    if code != 0 or not stdout.strip():
        return {"available": False, "message": "GPU stats are unavailable"}
    gpus = []
    for line in stdout.splitlines():
        cells = [cell.strip() for cell in line.split(",")]
        if len(cells) < 4:
            continue
        try:
            used = int(float(cells[1]))
            total = int(float(cells[2]))
            temp = int(float(cells[3]))
        except ValueError:
            continue
        gpus.append(
            {
                "name": cells[0],
                "memory_used_mib": used,
                "memory_total_mib": total,
                "temperature_c": temp,
            }
        )
    if not gpus:
        return {"available": False, "message": "GPU stats are unavailable"}
    return {"available": True, "gpus": gpus}


def disk_block(paths: list[tuple[str, str]] | None = None) -> dict:
    use_cache = paths is None
    if paths is None:
        paths = [("System", "/"), ("Home", "/home/stickllm")]
        vault = os.environ.get("STICKLLM_VAULT_MNT", "/var/lib/stickllm/vault")
        if os.path.ismount(vault):
            paths.append(("Vault", vault))
    rows = []
    for label, raw in paths:
        path = Path(raw)
        if not path.exists():
            continue
        try:
            usage = _disk_usage_cached(path) if use_cache else shutil.disk_usage(path)
        except OSError:
            rows.append({"label": label, "available": False, "message": "Disk stats are unavailable"})
            continue
        rows.append(
            {
                "label": label,
                "available": True,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
            }
        )
    if not rows:
        return {"available": False, "message": "Disk stats are unavailable", "volumes": []}
    return {"available": True, "volumes": rows}


# --- monitor cleanup: every physical drive with live MB/s ------------------
_LAST_IO: dict[str, tuple] = {}
_SKIP_BLOCK = ("loop", "ram", "dm-", "zram", "sr", "fd", "nbd", "md", "mmcblk0boot", "mtd")
LIVE_MEDIUM = os.environ.get("STICKLLM_LIVE_MEDIUM", "/run/live/medium")


def _unescape_mount(raw: str) -> str:
    return raw.replace("\\040", " ").replace("\\011", "\t").replace("\\134", "\\")


def _parent_disks(name: str, sys_block: Path) -> list[str]:
    """Physical disk(s) behind a kernel block name (partition, dm-N, md)."""
    if (sys_block / name).is_dir() and not name.startswith(("dm-", "md")):
        return [name]
    cls = sys_block.parent / "class" / "block" / name
    part = cls if cls.exists() else None
    if part is not None and (part / "partition").exists():
        try:
            return [os.path.basename(os.path.dirname(os.path.realpath(part)))]
        except OSError:
            return []
    slaves = (sys_block / name / "slaves")
    out: list[str] = []
    if slaves.is_dir():
        for s in sorted(slaves.iterdir()):
            for d in _parent_disks(s.name, sys_block):
                if d not in out:
                    out.append(d)
    return out


def _dev_name(dev: str) -> str:
    """'/dev/mapper/x' or '/dev/sda1' -> kernel name ('dm-0', 'sda1')."""
    try:
        return os.path.basename(os.path.realpath(dev))
    except OSError:
        return os.path.basename(dev)


def parse_diskstats(text: str) -> dict[str, tuple]:
    """name -> (sectors read, sectors written, io_ticks ms or None)."""
    out: dict[str, tuple] = {}
    for line in (text or "").splitlines():
        f = line.split()
        if len(f) >= 10:
            try:
                ticks = int(f[12]) if len(f) >= 13 else None
                out[f[2]] = (int(f[5]), int(f[9]), ticks)
            except ValueError:
                continue
    return out


def _models_path() -> str:
    env = os.environ.get("STICKLLM_MODELS_DIR", "").strip()
    if env:
        return env
    try:
        doc = json.loads(_read(Path(os.environ.get("STICKLLM_MODELS_DIR_FILE", str(RUN_DIR / "models-dir.json")))) or "{}")
        if isinstance(doc, dict) and doc.get("path"):
            return str(doc["path"])
    except ValueError:
        pass
    model = _kv(_read(RUN_DIR / "model.env")).get("STICKLLM_MODEL") or ""
    return os.path.dirname(model) if model else ""


def _mount_for(path: str, mounts: list[tuple[str, str]]) -> str:
    """Device of the longest mount point that contains path."""
    best, dev = "", ""
    if not path:
        return ""
    for d, mnt in mounts:
        if (path == mnt or path.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best):
            best, dev = mnt, d
    return dev


def drives_block(sys_block: Path | None = None, mounts_text: str | None = None,
                 diskstats_text: str | None = None, now: float | None = None,
                 usage=None, vault_mnt: str | None = None, models_path: str | None = None) -> list[dict]:
    """Every physical drive (USB stick, NVMe, SATA SSD/HDD): model, size,
    used/free of its mounted filesystems, live read/write MB/s, and which one is
    the boot stick and which holds the models or the vault."""
    import time
    sb = sys_block or Path("/sys/block")
    if mounts_text is None:
        mounts_text = _read(Path("/proc/mounts"))
    if diskstats_text is None:
        diskstats_text = _read(Path("/proc/diskstats"))
    now = time.monotonic() if now is None else now
    usage = usage or _disk_usage_cached
    vault_mnt = vault_mnt if vault_mnt is not None else os.environ.get("STICKLLM_VAULT_MNT", "/var/lib/stickllm/vault")
    models_path = _models_path() if models_path is None else models_path
    mounts: list[tuple[str, str]] = []
    for line in mounts_text.splitlines():
        f = line.split()
        if len(f) >= 2 and f[0].startswith("/dev/"):
            mounts.append((f[0], _unescape_mount(f[1])))
    stats = parse_diskstats(diskstats_text)
    try:
        names = sorted(p.name for p in sb.iterdir())
    except OSError:
        names = []
    disks: dict[str, dict] = {}
    for name in names:
        if name.startswith(_SKIP_BLOCK):
            continue
        base = sb / name
        sectors = _int(_read(base / "size").strip())
        if not sectors:
            continue
        model = " ".join((_read(base / "device" / "model") or "").split())
        vendor = " ".join((_read(base / "device" / "vendor") or "").split())
        if vendor and model and not model.lower().startswith(vendor.lower()) and vendor.upper() not in ("ATA", "NVME"):
            model = vendor + " " + model
        try:
            real = os.path.realpath(base)
        except OSError:
            real = ""
        rot = _read(base / "queue" / "rotational").strip() == "1"
        removable = _read(base / "removable").strip() == "1"
        if "/usb" in real:
            kind = "USB"
        elif name.startswith("nvme"):
            kind = "NVMe"
        elif name.startswith("mmcblk"):
            kind = "SD"
        else:
            kind = "HDD" if rot else "SSD"
        disks[name] = {"name": name, "model": model or name, "kind": kind, "removable": removable,
                       "size": sectors * 512, "mounts": [], "roles": [],
                       "read_mb_s": None, "write_mb_s": None, "busy_percent": None}
    seen_dev: set[str] = set()
    for dev, mnt in mounts:
        kname = _dev_name(dev)
        parents = [d for d in _parent_disks(kname, sb) if d in disks]
        for d in parents:
            if mnt == LIVE_MEDIUM and "boot" not in disks[d]["roles"]:
                disks[d]["roles"].append("boot")
        if not parents or kname in seen_dev:
            continue  # bind mounts of the same filesystem count once
        seen_dev.add(kname)
        try:
            u = usage(mnt)
            entry = {"mount": mnt, "total": u.total, "used": u.used, "free": u.free}
        except OSError:
            entry = {"mount": mnt}
        for d in parents:
            disks[d]["mounts"].append(entry)
    vault_dev = next((d for d, m in mounts if m == vault_mnt.rstrip("/")), "")
    for role, dev in (("models", _mount_for(models_path, mounts)), ("vault", vault_dev)):
        if not dev:
            continue
        for d in _parent_disks(_dev_name(dev), sb):
            if d in disks and role not in disks[d]["roles"]:
                disks[d]["roles"].append(role)
    for name, row in disks.items():
        if name in stats:
            rd, wr, ticks = stats[name]
            with _STATE_LOCK:
                prev = _LAST_IO.get(name)
                _LAST_IO[name] = (now, rd, wr, ticks)
            if prev and now > prev[0]:
                dt = now - prev[0]
                row["read_mb_s"] = round(max(0, rd - prev[1]) * 512 / dt / 1e6, 1)
                row["write_mb_s"] = round(max(0, wr - prev[2]) * 512 / dt / 1e6, 1)
                # Utilisation: share of wall time the device had I/O in flight
                # (io_ticks ms delta over the sample interval), like iostat %util.
                if ticks is not None and len(prev) > 3 and prev[3] is not None:
                    row["busy_percent"] = round(min(100.0, max(0, ticks - prev[3]) / (dt * 1000.0) * 100.0), 1)
        # ISS-198: do not sum boot medium + settings + DATA into one "USB free"
        # figure (that made a 37G Data partition look like "~27 GB free" by
        # adding OSA free). Prefer STICKLLM-DATA; else sum non-boot mounts.
        tot = [m for m in row["mounts"] if "total" in m]
        if tot:
            data_mnts = [
                m for m in tot
                if str(m.get("mount") or "").rstrip("/") in (
                    "/mnt/stickllm-data",
                    os.environ.get("STICKLLM_DATA", "/mnt/stickllm-data").rstrip("/"),
                )
            ]
            usable = data_mnts or [
                m for m in tot
                if str(m.get("mount") or "").rstrip("/") != LIVE_MEDIUM.rstrip("/")
            ] or tot
            row["fs_total"] = sum(m["total"] for m in usable)
            row["fs_used"] = sum(m["used"] for m in usable)
            row["fs_free"] = sum(m["free"] for m in usable)
    order = {"boot": 0, "models": 1, "vault": 2}
    return sorted(disks.values(), key=lambda r: (min([order[x] for x in r["roles"]] or [9]), r["name"]))


def _normalize_engine(raw: str) -> str:
    eng = (raw or "").strip().lower()
    if eng in ("llama", "llamacpp", "llama-cpp", "llama.cpp"):
        return "llama.cpp"
    if eng in ("ninfer", "ninfer_all", "ninfer-all"):
        return "ninfer-all"
    if eng == "strata":
        return "strata"
    if eng == "qwengine":
        return "qwengine"
    return ""


def _active_engine_doc() -> dict:
    try:
        raw = json.loads(ACTIVE_ENGINE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def active_engine_id(run: Path | None = None) -> str:
    """llama.cpp, ninfer-all, strata, or qwengine. model.env wins, then active-engine.json."""
    base = RUN_DIR if run is None else Path(run)
    eng = _normalize_engine(_kv(_read(base / "model.env")).get("STICKLLM_ENGINE") or "")
    if eng:
        return eng
    eng = _normalize_engine(str(_active_engine_doc().get("engine") or ""))
    if eng:
        return eng
    return "llama.cpp"


def _unit_info(unit: str) -> tuple[str, str, int | None]:
    try:
        proc = subprocess.run(
            ["systemctl", "show", unit, "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", "--no-pager"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "", "", None
    active = ""
    sub = ""
    pid: int | None = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ActiveState="):
            active = line.split("=", 1)[1].strip()
        elif line.startswith("SubState="):
            sub = line.split("=", 1)[1].strip()
        elif line.startswith("MainPID="):
            val = _int(line.split("=", 1)[1])
            pid = val if val else None
    return active, sub, pid


def _unit_state(unit: str) -> tuple[str, str]:
    active, sub, _pid = _unit_info(unit)
    return active, sub


def serving_unit_state(engine: str) -> tuple[str, str]:
    """ActiveState of the unit that serves this engine, not a parked llama.cpp unit."""
    active, sub, _pid = _serving_unit_info(engine)
    return active, sub


def _serving_unit_info(engine: str) -> tuple[str, str, int | None]:
    units = _ENGINE_UNITS.get(engine) or _ENGINE_UNITS["llama.cpp"]
    rank = {"active": 3, "activating": 2, "deactivating": 1}
    best: tuple[str, str, int | None] = ("", "", None)
    best_rank = -1
    for unit in units:
        active, sub, pid = _unit_info(unit)
        score = rank.get(active, 0)
        if score > best_rank:
            best_rank = score
            best = (active, sub, pid)
    return best


def model_block(run_dir: Path | None = None, *, _out_pid: list[int | None] | None = None) -> dict:
    run = RUN_DIR if run_dir is None else Path(run_dir)
    env = _kv(_read(run / "model.env"))
    runtime = _kv(_read(run / "llama-runtime.env"))
    name = env.get("STICKLLM_MODEL_NAME") or ""
    path = env.get("STICKLLM_MODEL") or ""
    engine = active_engine_id(run)
    # Experimental engines: never invent a GGUF name from leftover llama-runtime.env
    # (qwengine Set-default used to park model.env and leave that stale path).
    if not path and engine == "llama.cpp":
        path = runtime.get("model") or runtime.get("STICKLLM_MODEL") or ""
    if engine != "llama.cpp" and (not name or not path):
        doc = _active_engine_doc()
        if _normalize_engine(str(doc.get("engine") or "")) == engine:
            if not path:
                path = str(doc.get("model_dir") or doc.get("model_path") or "").strip()
            if not name:
                key = str(doc.get("model_key") or "").strip()
                # Prefer the on-disk folder name over opaque keys like "abliterated".
                if path:
                    name = Path(path).name
                elif key:
                    name = key
    if not name and path:
        name = Path(path).name
    active, sub, main_pid = _serving_unit_info(engine)
    if _out_pid is not None:
        _out_pid[:] = [main_pid if engine == "llama.cpp" else None]
    llama_up = False
    try:
        import urllib.request

        with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=0.8) as resp:
            doc = json.loads(resp.read().decode() or "{}")
        status = str(doc.get("status") or "").lower()
        loaded = doc.get("loaded")
        llama_up = status in {"ok", "healthy", "ready"} or loaded is True
    except Exception:
        llama_up = False
    if not name and not path and not active:
        return {"available": False, "message": "No model is loaded"}
    return {
        "available": True,
        "name": name,
        "path": path,
        "engine": engine,
        "service": active or "unknown",
        "sub_state": sub,
        "llama_up": llama_up,
    }


# Hardware warnings (v0.5.4): warn, never refuse. The production llama-server
# is built for AVX2 CPUs; without AVX it dies with SIGILL, so say so up front.
LOW_VRAM_GB = 6.0


def cpu_flags(cpuinfo: str | None = None) -> set[str]:
    if cpuinfo is None:
        cpuinfo = _read(Path("/proc/cpuinfo"))
    for line in cpuinfo.splitlines():
        if line.startswith("flags") and ":" in line:
            return set(line.split(":", 1)[1].split())
    return set()


def _amd_present(drm: Path | None = None) -> bool:
    """An AMD (0x1002) display device in sysfs."""
    root = drm or Path("/sys/class/drm")
    try:
        for v in root.glob("card[0-9]*/device/vendor"):
            if _read(v).strip().lower() == "0x1002":
                return True
    except OSError:
        pass
    return False


def hardware_warnings(cpuinfo: str | None = None, vram_gb: float | None = None,
                      gpu_count: int | None = None, backend: str = "") -> list[str]:
    """Plain-language warnings about this machine. Empty when all is well.

    cpuinfo None reads /proc/cpuinfo; an unreadable file gives no CPU warning.
    vram_gb None means unknown (no VRAM warning).
    """
    out: list[str] = []
    flags = cpu_flags(cpuinfo)
    if flags:
        if "avx" not in flags:
            out.append("This CPU has no AVX, so the local AI model cannot run here (chat will not answer). "
                       "Apps, files and the vault still work.")
        elif "avx2" not in flags:
            out.append("This CPU has AVX but not AVX2, so the local AI model may fail to start or run slowly.")
    if backend == "vulkan":
        # 0.5.6: an AMD/Intel card is a GPU, not "no NVIDIA GPU".
        if vram_gb is not None and 0 < vram_gb < LOW_VRAM_GB:
            out.append(f"AMD GPU found, using Vulkan. It has {vram_gb:.1f} GB of VRAM: pick a small model.")
        else:
            out.append("AMD GPU found, using Vulkan.")
    elif gpu_count is not None and gpu_count <= 0:
        if _amd_present():
            out.append("AMD GPU found, using Vulkan.")
        else:
            out.append("No GPU found: models run on the CPU and will be slow. Pick a small model.")
    elif vram_gb is not None and 0 < vram_gb < LOW_VRAM_GB:
        out.append(f"Only {vram_gb:.1f} GB of GPU memory: pick a small model; larger ones run partly on the CPU "
                   "and are slow.")
    return out


# --- 0.5.9 monitor: every GPU (NVIDIA, AMD, onboard), real PCI names, which
# card holds the model, CPU/uptime, and llama-server live numbers. Read-only.
_PCI_NAMES: dict[str, str] | None = None
_NV_FIELDS = ("index,pci.bus_id,name,memory.used,memory.total,temperature.gpu,utilization.gpu,"
              "power.draw,power.limit,fan.speed,clocks.sm,clocks.mem,"
              "pcie.link.gen.current,pcie.link.width.current")


def _run(argv: list[str], timeout: float = 4) -> str:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout or "" if p.returncode == 0 else ""


def _bdf(raw: str) -> str:
    """'00000000:81:00.0' or '0000:81:00.0' -> '0000:81:00.0' (lower case)."""
    raw = (raw or "").strip().lower()
    parts = raw.split(":")
    if len(parts) == 3:
        return parts[0][-4:].rjust(4, "0") + ":" + parts[1] + ":" + parts[2]
    if len(parts) == 2:
        return "0000:" + raw
    return raw


def pci_names() -> dict[str, str]:
    """BDF -> 'Vendor Device' from lspci -mm (display controllers only)."""
    global _PCI_NAMES
    if _PCI_NAMES is not None:
        return _PCI_NAMES
    import shlex
    out: dict[str, str] = {}
    for line in _run(["lspci", "-D", "-mm"], timeout=4).splitlines():
        try:
            cells = shlex.split(line)
        except ValueError:
            continue
        if len(cells) < 4:
            continue
        cls = cells[1].lower()
        if not ("vga" in cls or "3d" in cls or "display" in cls):
            continue
        vendor = cells[2]
        for long, short in (("NVIDIA Corporation", "NVIDIA"), ("Advanced Micro Devices, Inc. [AMD/ATI]", "AMD"),
                            ("ASPEED Technology, Inc.", "ASPEED"), ("Intel Corporation", "Intel"),
                            ("Matrox Electronics Systems Ltd.", "Matrox")):
            if vendor.startswith(long):
                vendor = short
        dev_name = cells[3]
        out[_bdf(cells[0])] = (dev_name if dev_name.split(" ")[0] == vendor else f"{vendor} {dev_name}").strip()
    _PCI_NAMES = out
    return out


# Small built-in table by PCI vendor:device for cards whose driver or pci.ids
# gives no useful name (nvidia-smi says "NVIDIA Graphics Device" for the CMP 170HX).
PCI_ID_NAMES = {
    "10de:20c2": "NVIDIA CMP 170HX",
    "10de:2082": "NVIDIA CMP 170HX",  # 10 GB SKU
    "10de:2204": "NVIDIA GeForce RTX 3090",
    "10de:2203": "NVIDIA GeForce RTX 3090 Ti",
    "10de:2208": "NVIDIA GeForce RTX 3080 Ti",
    "10de:2206": "NVIDIA GeForce RTX 3080",
    "10de:2684": "NVIDIA GeForce RTX 4090",
    "10de:20b0": "NVIDIA A100",
    "10de:1db4": "NVIDIA Tesla V100",
    "1002:67df": "AMD Radeon RX 470/480/570/580",
    "1002:73bf": "AMD Radeon RX 6800/6900",
    "1002:744c": "AMD Radeon RX 7900",
    "1a03:2000": "ASPEED Graphics",
}
_GENERIC_NAMES = {"", "graphics device", "nvidia graphics device", "nvidia gpu", "amd gpu",
                  "display adapter", "nvidia device", "amd device", "[n/a]", "n/a"}
PCI_SYSFS = Path(os.environ.get("STICKLLM_PCI_SYSFS", "/sys/bus/pci/devices"))


def _generic(name: str) -> bool:
    low = " ".join((name or "").lower().split())
    if low in _GENERIC_NAMES:
        return True
    # lspci without pci.ids: "NVIDIA Device 20c2"
    bits = low.split()
    return len(bits) >= 2 and bits[-2] == "device" and len(bits[-1]) == 4 and all(c in "0123456789abcdef" for c in bits[-1])


def pci_id(bdf: str, root: Path | None = None) -> str:
    """'10de:20c2' from sysfs, or ''."""
    base = (root or PCI_SYSFS) / bdf
    ven = _read(base / "vendor").strip().lower().replace("0x", "")
    dev = _read(base / "device").strip().lower().replace("0x", "")
    return f"{ven}:{dev}" if ven and dev else ""


def card_name(smi_name: str = "", pci_name: str = "", pid: str = "") -> str:
    """Best human name: a real nvidia-smi / amdgpu name, then the bracketed
    lspci text ('GA100 [CMP 170HX]' -> 'NVIDIA CMP 170HX'), then the lspci
    text, then the built-in table by PCI id."""
    if smi_name and not _generic(smi_name):
        return smi_name
    vendor_word = {"10de": "NVIDIA", "1002": "AMD", "1a03": "ASPEED", "8086": "Intel"}.get((pid or "").split(":")[0], "")
    if pci_name and not _generic(pci_name):
        if "[" in pci_name and "]" in pci_name:
            inner = pci_name[pci_name.rfind("[") + 1:pci_name.rfind("]")].strip()
            if inner and "/" not in inner.split()[0] and inner.upper() not in ("AMD/ATI",):
                head = pci_name.split()[0]
                head = head if head in ("NVIDIA", "AMD", "ASPEED", "Intel", "Matrox") else vendor_word
                return (head + " " + inner).strip() if not inner.startswith(head) else inner
            if inner:
                head = pci_name.split()[0]
                return (head + " " + inner).strip()
        return pci_name
    if pid and pid in PCI_ID_NAMES:
        return PCI_ID_NAMES[pid]
    return smi_name or pci_name or (vendor_word + " GPU" if vendor_word else "Display adapter")


def _num(raw: str):
    raw = (raw or "").strip()
    try:
        return float(raw)
    except ValueError:
        return None


def _int(raw):
    n = _num(str(raw)) if raw is not None else None
    return int(n) if n is not None else None


def parse_compute_apps(text: str, main_pid: int | None = None) -> dict[str, int]:
    """Bus id -> MiB used by llama-server, from
    nvidia-smi --query-compute-apps=pid,process_name,gpu_bus_id,used_memory."""
    out: dict[str, int] = {}
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.split(",")]
        if len(cells) < 3:
            continue
        pid = _int(cells[0])
        if not ((main_pid and pid == main_pid) or "llama" in cells[1].lower()):
            continue
        bus = _bdf(cells[2])
        mib = _int(cells[3].split()[0]) if len(cells) > 3 and cells[3] else None
        out[bus] = out.get(bus, 0) + (mib or 0)
    return out


def _llama_main_pid() -> int | None:
    for line in _run(["systemctl", "show", "stickllm-llama.service", "-p", "MainPID", "--no-pager"], timeout=3).splitlines():
        if line.startswith("MainPID="):
            pid = _int(line.split("=", 1)[1])
            return pid if pid else None
    return None


def _llama_bus_ids(main_pid: int | None = None, *, pid_known: bool = False) -> dict[str, int]:
    """PCI ids of NVIDIA cards where llama-server holds memory right now (-> MiB)."""
    text = _run(["nvidia-smi", "--query-compute-apps=pid,process_name,gpu_bus_id,used_memory",
                 "--format=csv,noheader,nounits"], timeout=3)
    pid = main_pid if pid_known else _llama_main_pid()
    return parse_compute_apps(text, pid)


def _nvidia_rows(running: bool = True, *, main_pid: int | None = None, pid_known: bool = False) -> list[dict]:
    if shutil.which("nvidia-smi") is None:
        return []
    names = pci_names()
    # 0.5.9 monitor cleanup: a stopped service never "holds the model".
    gpu_cmd = ["nvidia-smi", "--query-gpu=" + _NV_FIELDS, "--format=csv,noheader,nounits"]
    if running:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_hold = pool.submit(_llama_bus_ids, main_pid, pid_known=pid_known)
            f_gpu = pool.submit(_run, gpu_cmd, 3)
            holders = f_hold.result()
            gpu_text = f_gpu.result()
    else:
        holders = {}
        gpu_text = _run(gpu_cmd, timeout=3)
    # No process list (permissions): fall back to the cards the plan used, only while running.
    plan_idx: set[int] = set()
    runtime = _kv(_read(RUN_DIR / "llama-runtime.env"))
    if running and not holders and runtime.get("backend") == "cuda":
        plan = _kv(_read(RUN_DIR / "llama-plan.env"))
        dev = plan.get("STICKLLM_PLAN_DEVICES") or ""
        if int(plan.get("STICKLLM_PLAN_GPU_COUNT") or 0) > 1:
            dev = _kv(_read(RUN_DIR / "cuda.env")).get("CUDA_VISIBLE_DEVICES") or dev
        plan_idx = {int(x) for x in dev.split(",") if x.strip().isdigit()}
    rows = []
    for line in gpu_text.splitlines():
        c = [x.strip() for x in line.split(",")]
        if len(c) < 14:
            continue
        bdf = _bdf(c[1])
        used, total = _int(c[3]), _int(c[4])
        pid = pci_id(bdf)
        rows.append({
            "vendor": "nvidia", "index": _int(c[0]), "bus": bdf, "pci_id": pid,
            "name": card_name(c[2], names.get(bdf, ""), pid),
            "pci_name": names.get(bdf, ""),
            "model_mib": holders.get(bdf) or None,
            "memory_used_mib": used, "memory_total_mib": total,
            "temperature_c": _int(c[5]), "util_percent": _int(c[6]),
            "power_w": _num(c[7]), "power_limit_w": _num(c[8]), "fan_percent": _int(c[9]),
            "sm_mhz": _int(c[10]), "mem_mhz": _int(c[11]),
            "pcie_gen": _int(c[12]), "pcie_width": _int(c[13]),
            "holds_model": bdf in holders or (_int(c[0]) in plan_idx),
        })
    return rows


def _dpm_current(path: Path):
    for line in _read(path).splitlines():
        if line.strip().endswith("*"):
            bits = line.split()
            if len(bits) >= 2 and bits[1].lower().endswith("mhz"):
                return _int(bits[1][:-3])
    return None


def _sysfs_rows(drm: Path | None = None, skip_nvidia: bool = True) -> list[dict]:
    """AMD (amdgpu sysfs) and onboard cards (name only) from /sys/class/drm."""
    root = drm or Path("/sys/class/drm")
    names = pci_names() if drm is None else {}
    rows = []
    seen: set[str] = set()
    for card in sorted(root.glob("card[0-9]*")):
        if "-" in card.name:
            continue
        dev = card / "device"
        vendor = _read(dev / "vendor").strip().lower()
        if not vendor or (skip_nvidia and vendor == "0x10de"):
            continue
        try:
            bdf = _bdf(os.path.basename(os.path.realpath(dev)))
        except OSError:
            bdf = ""
        if bdf in seen:
            continue
        seen.add(bdf)
        pid = vendor.replace("0x", "") + ":" + _read(dev / "device").strip().lower().replace("0x", "")
        row: dict = {"vendor": {"0x1002": "amd", "0x8086": "intel", "0x1a03": "aspeed"}.get(vendor, vendor),
                     "index": None, "bus": bdf, "pci_id": pid,
                     "name": card_name(_read(dev / "product_name").strip(), names.get(bdf, ""), pid),
                     "pci_name": names.get(bdf, ""), "holds_model": False,
                     "onboard": _read(dev / "boot_vga").strip() == "1" and vendor not in ("0x1002",)}
        if vendor == "0x1002":
            used, total = _int(_read(dev / "mem_info_vram_used")), _int(_read(dev / "mem_info_vram_total"))
            row["memory_used_mib"] = used // 1048576 if used is not None else None
            row["memory_total_mib"] = total // 1048576 if total is not None else None
            row["util_percent"] = _int(_read(dev / "gpu_busy_percent"))
            hw = next(iter(sorted((dev / "hwmon").glob("hwmon*"))), None) if (dev / "hwmon").is_dir() else None
            if hw is not None:
                t = _int(_read(hw / "temp1_input"))
                row["temperature_c"] = t // 1000 if t is not None else None
                pw = _int(_read(hw / "power1_average")) or _int(_read(hw / "power1_input"))
                cap = _int(_read(hw / "power1_cap"))
                row["power_w"] = round(pw / 1e6, 1) if pw is not None else None
                row["power_limit_w"] = round(cap / 1e6, 1) if cap else None
                pwm, pmax = _int(_read(hw / "pwm1")), _int(_read(hw / "pwm1_max"))
                row["fan_percent"] = round(100 * pwm / pmax) if pwm is not None and pmax else None
            row["sm_mhz"] = _dpm_current(dev / "pp_dpm_sclk")
            row["mem_mhz"] = _dpm_current(dev / "pp_dpm_mclk")
            speed = _read(dev / "current_link_speed").strip()
            gen = {"2.5": 1, "5.0": 2, "8.0": 3, "16.0": 4, "32.0": 5}.get(speed.split(" ")[0] if speed else "", None)
            row["pcie_gen"] = gen
            row["pcie_width"] = _int(_read(dev / "current_link_width"))
        rows.append(row)
    return rows


def model_running(model: dict) -> bool:
    """The llama service is up (or loading) right now."""
    return bool(model.get("available")) and (bool(model.get("llama_up")) or model.get("service") in ("active", "activating"))


def gpus_block(running: bool = True, *, main_pid: int | None = None, pid_known: bool = False) -> dict:
    rows = _nvidia_rows(running, main_pid=main_pid, pid_known=pid_known)
    rows += _sysfs_rows(skip_nvidia=bool(rows))
    # A Vulkan model has no per-process GPU list: mark the AMD card when it is
    # the only one and llama runs on Vulkan (only while the service runs).
    runtime = _kv(_read(RUN_DIR / "llama-runtime.env"))
    amd = [r for r in rows if r.get("vendor") == "amd"]
    if running and runtime.get("backend") == "vulkan" and len(amd) == 1:
        amd[0]["holds_model"] = True
    if not rows:
        return {"available": False, "message": "GPU stats are unavailable"}
    return {"available": True, "gpus": rows}


def cpu_info() -> dict:
    model = ""
    for line in _read(Path("/proc/cpuinfo")).splitlines():
        if line.startswith("model name") and ":" in line:
            model = " ".join(line.split(":", 1)[1].split())
            break
    up = _num(_read(Path("/proc/uptime")).split(" ")[0] if _read(Path("/proc/uptime")) else "")
    return {"model": model, "threads": os.cpu_count() or 0, "uptime_s": int(up) if up is not None else None}


def server_n_ctx(props, slots) -> int | None:
    """The running server's context size (--ctx-size), not the model's trained
    context: /props default_generation_settings.n_ctx, then the largest /slots
    n_ctx (with a unified KV cache every slot reports the full size, so a sum
    over parallel slots overstates it 4x), then a top-level /props n_ctx."""
    if isinstance(props, dict):
        dgs = props.get("default_generation_settings")
        if isinstance(dgs, dict):
            n = _int(dgs.get("n_ctx"))
            if n:
                return n
    if isinstance(slots, list):
        vals = [_int(s.get("n_ctx")) for s in slots if isinstance(s, dict)]
        vals = [v for v in vals if v]
        if vals:
            return max(vals)
    if isinstance(props, dict):
        n = _int(props.get("n_ctx"))
        if n:
            return n
    return None


LAST_ENGINE_TIMINGS = Path(
    os.environ.get("STICKLLM_LAST_ENGINE_TIMINGS", "/run/stickllm/last-engine-timings.json")
)


def engine_ctx_from_files(run_dir: Path | None = None) -> int | None:
    """Context the active non-llama engine was started with (model.env / active-engine).

    qwengine has no llama /props; Monitor otherwise shows no ctx (ISS-350 / MONQWCTX1).
    """
    run = RUN_DIR if run_dir is None else Path(run_dir)
    env = _kv(_read(run / "model.env"))
    for key in ("STICKLLM_CTX_SIZE", "STICKLLM_CTX"):
        try:
            n = int(str(env.get(key) or "").strip() or 0)
        except (TypeError, ValueError):
            n = 0
        if n > 0:
            return n
    doc = _active_engine_doc()
    try:
        n = int(doc.get("max_context") or 0)
    except (TypeError, ValueError):
        n = 0
    return n if n > 0 else None


def read_last_engine_timings(path: Path | None = None) -> dict:
    """Gateway-written last chat speeds (qwengine has no /metrics; ISS-350 / MONQWTOK1)."""
    p = path or LAST_ENGINE_TIMINGS
    try:
        doc = json.loads(_read(p) or "")
    except (OSError, ValueError, TypeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def apply_engine_live_fallback(out: dict, *, run_dir: Path | None = None) -> dict:
    """Fill Monitor ctx / tok/s when :8080 has no llama.cpp /metrics or /props.

    Source of truth: model.env / active-engine for n_ctx; gateway
    ``last-engine-timings.json`` for tok/s (derived from OpenAI timings or usage).
    """
    eng = active_engine_id(run_dir)
    if eng == "llama.cpp":
        return out
    if not out.get("n_ctx"):
        n = engine_ctx_from_files(run_dir)
        if n:
            out["n_ctx"] = n
            out["available"] = True
            out.setdefault("phase", "idle")
    timings = read_last_engine_timings()
    if timings:
        try:
            gen = float(timings.get("gen_tok_s") or 0)
        except (TypeError, ValueError):
            gen = 0.0
        try:
            prompt = float(timings.get("prompt_tok_s") or 0)
        except (TypeError, ValueError):
            prompt = 0.0
        if gen > 0 and out.get("gen_tok_s") is None:
            out["last_gen_tok_s"] = round(gen, 1)
            # Idle monitor shows last rate (same as llama idle last_gen_tok_s).
            if not out.get("busy"):
                out["available"] = True
        if prompt > 0 and out.get("prompt_tok_s") is None and out.get("busy"):
            out["prompt_tok_s"] = round(prompt, 1)
        if timings.get("n_ctx") and not out.get("n_ctx"):
            try:
                out["n_ctx"] = int(timings["n_ctx"])
            except (TypeError, ValueError):
                pass
    return out


def strata_metrics_live(doc: dict) -> dict:
    """Map Strata's JSON /metrics onto the monitor's tok/s and context fields.

    llama.cpp publishes Prometheus gauges. Strata publishes one JSON document
    with live.tok_s (about 28 while Ornith is answering). Ignoring that made
    the 60 s spark sit at 0.
    """
    live = doc.get("live") if isinstance(doc.get("live"), dict) else {}
    engine = doc.get("engine") if isinstance(doc.get("engine"), dict) else {}
    hardware = doc.get("hardware") if isinstance(doc.get("hardware"), dict) else {}

    def metric(raw):
        if isinstance(raw, bool) or raw is None:
            return None
        if isinstance(raw, (int, float)):
            return float(raw)
        return _num(str(raw))

    out: dict = {"available": True}
    tok = metric(live.get("tok_s"))
    if tok is None:
        tok = metric(hardware.get("tok_s"))
    if tok is not None and tok > 0:
        out["gen_tok_s"] = round(float(tok), 1)
    prefill = metric(live.get("prefill_tok_s_mean"))
    if prefill is not None and prefill > 0:
        out["prompt_tok_s"] = round(float(prefill), 1)
    state = str(live.get("state") or live.get("phase") or "").lower()
    running = metric(live.get("running")) or 0
    out["busy"] = state in {"generating", "answering", "prefill", "decoding"} or running > 0
    if state == "prefill":
        out["phase"] = "prefill"
    elif out["busy"]:
        out["phase"] = "generating"
    else:
        out["phase"] = "idle"
    n_ctx = _int(engine.get("max_context"))
    used = _int(live.get("prompt_tokens"))
    if n_ctx:
        out["n_ctx"] = n_ctx
    if used is not None:
        out["ctx_used"] = used
    return out


_LAST_LLAMA: dict[int, dict] = {}


def _slot_next_token(slot: dict) -> dict:
    nt = slot.get("next_token")
    if isinstance(nt, list):
        nt = nt[0] if nt else None
    return nt if isinstance(nt, dict) else {}


def _clear_llama_live_state(port: int = 8080) -> None:
    with _STATE_LOCK:
        _LAST_LLAMA.pop(port, None)


def llama_live(port: int = 8080, *, now: float | None = None) -> dict:
    """Prompt / gen tok/s and context use from llama-server --metrics and /slots.

    Strata's /metrics is JSON (live.tok_s), not Prometheus. Read that first.

    llama.cpp b12617+ resets its /metrics rate buckets on every scrape and only
    flushes predicted_tokens_seconds when a slot resets after generation ends,
    so polling /metrics during active generation otherwise reads 0. Derive live
    tok/s from active /slots n_decoded deltas while generating, fall back to
    /metrics gauges and cumulative counter deltas on completion, and omit 0
    rates when idle (keeping last_gen_tok_s for display).
    """
    import urllib.request
    out: dict = {"available": False}
    proc_start = ""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=1) as resp:
            hdrs = getattr(resp, "headers", None)
            if hdrs is not None and hasattr(hdrs, "get"):
                proc_start = str(hdrs.get("Process-Start-Time-Unix") or "").strip()
            text = resp.read().decode("utf-8", "replace")
    except Exception:
        text = ""
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            doc = json.loads(stripped)
        except ValueError:
            doc = None
        if isinstance(doc, dict) and (isinstance(doc.get("live"), dict) or isinstance(doc.get("engine"), dict)):
            return strata_metrics_live(doc)

    metric_prompt_tok_s: float | None = None
    metric_gen_tok_s: float | None = None
    pred_total: float | None = None
    pred_secs: float | None = None
    prompt_total: float | None = None
    prompt_secs: float | None = None
    decode_total: float | None = None
    req_proc: int | None = None
    req_deferred: int | None = None

    for line in text.splitlines():
        if line.startswith("#") or " " not in line:
            continue
        key, _, val = line.rpartition(" ")
        key = key.split("{", 1)[0]
        n = _num(val)
        if n is None:
            continue
        if key == "llamacpp:prompt_tokens_seconds":
            metric_prompt_tok_s = n
        elif key == "llamacpp:predicted_tokens_seconds":
            metric_gen_tok_s = n
        elif key == "llamacpp:requests_processing":
            req_proc = int(n)
            out["busy"] = n > 0
        elif key == "llamacpp:requests_deferred":
            req_deferred = int(n)
        elif key == "llamacpp:kv_cache_usage_ratio":
            out["ctx_used_ratio"] = round(n, 3)
        elif key == "llamacpp:tokens_predicted_total":
            pred_total = n
        elif key == "llamacpp:tokens_predicted_seconds_total":
            pred_secs = n
        elif key == "llamacpp:prompt_tokens_total":
            prompt_total = n
        elif key == "llamacpp:prompt_seconds_total":
            prompt_secs = n
        elif key == "llamacpp:n_decode_total":
            decode_total = n
        out["available"] = True
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/slots", timeout=1) as resp:
            slots = json.loads(resp.read().decode() or "[]")
    except Exception:
        slots = None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/props", timeout=1) as resp:
            props = json.loads(resp.read().decode() or "{}")
    except Exception:
        props = None
    n_ctx = server_n_ctx(props, slots)
    if n_ctx:
        out["available"] = True
        out["n_ctx"] = n_ctx

    active_slots: dict[int, tuple] = {}
    active_gen_tokens = 0
    active_prompt_processed = 0
    active_prompt_cached = 0
    if isinstance(slots, list) and slots:
        out["available"] = True
        out["slots_total"] = len(slots)
        used = 0
        known = False
        for idx, s in enumerate(slots):
            if not isinstance(s, dict):
                continue
            nt = _slot_next_token(s)
            if s.get("is_processing"):
                out["busy"] = True
                sid = _int(s.get("id"))
                if sid is None:
                    sid = idx
                n_dec = _int(nt.get("n_decoded"))
                n_pp = _int(s.get("n_prompt_tokens_processed"))
                n_pc = _int(s.get("n_prompt_tokens_cache"))
                if n_dec and n_dec > 0:
                    active_gen_tokens += n_dec
                if n_pp and n_pp > 0:
                    active_prompt_processed += n_pp
                if n_pc and n_pc > 0:
                    active_prompt_cached += n_pc
                active_slots[sid] = (s.get("id_task"), n_dec, n_pp)
            n_past = s.get("n_past")
            if n_past is None and nt.get("n_past") is not None:
                n_past = nt.get("n_past")
            if n_past is None and s.get("n_prompt_tokens") is not None:
                n_past = s.get("n_prompt_tokens")
            if isinstance(n_past, (int, float)):
                used += int(n_past)
                known = True
        if known:
            out["ctx_used"] = used
        out["slots_busy"] = len(active_slots)
    elif req_proc is not None:
        out["slots_busy"] = req_proc
    if req_deferred is not None and req_deferred > 0:
        out["requests_deferred"] = req_deferred
    if active_gen_tokens > 0:
        out["gen_tokens"] = active_gen_tokens
    if active_prompt_processed > 0:
        out["prompt_processed"] = active_prompt_processed
    if active_prompt_cached > 0:
        out["prompt_cached"] = active_prompt_cached
    if pred_total is not None and pred_total > 0:
        out["session_tokens"] = int(pred_total)

    ts = time.monotonic() if now is None else float(now)
    with _STATE_LOCK:
        prev = _LAST_LLAMA.get(port)
        restarted = False
        if prev is not None:
            if proc_start and prev.get("proc_start") and proc_start != prev["proc_start"]:
                restarted = True
            elif pred_total is not None and prev.get("pred_total") is not None and pred_total < prev["pred_total"]:
                restarted = True
            elif decode_total is not None and prev.get("decode_total") is not None and decode_total < prev["decode_total"]:
                restarted = True
        if restarted:
            prev = None

        prev_slots = (prev or {}).get("slots") or {}
        next_slots: dict[int, dict] = {}
        slot_gen_rate = 0.0
        slot_prompt_rate = 0.0
        for sid, (id_task, n_dec, n_pp) in active_slots.items():
            ps = prev_slots.get(sid)
            same_task = ps is not None and ps.get("task") == id_task
            prev_pp = ps.get("pp") if same_task else None
            pp_moved = same_task and n_pp is not None and prev_pp is not None and n_pp > prev_pp

            if same_task and n_dec is not None and ps.get("dec") is not None:
                if n_dec > ps["dec"]:
                    # If prefill just ended during this interval (dec jumped from 0 while
                    # prompt tokens were still processing), anchor the decode baseline here
                    # so prefill time does not dilute the decode rate.
                    if ps["dec"] == 0 and pp_moved:
                        dec_val, dec_ts = n_dec, ts
                    else:
                        dt_dec = ts - ps["dec_ts"]
                        if 0.15 <= dt_dec <= 60.0:
                            slot_gen_rate += (n_dec - ps["dec"]) / dt_dec
                        dec_val, dec_ts = n_dec, ts
                elif n_dec == 0:
                    dec_val, dec_ts = 0, ts
                else:
                    dec_val, dec_ts = ps["dec"], ps["dec_ts"]
            else:
                dec_val, dec_ts = n_dec, ts

            if same_task and n_pp is not None and prev_pp is not None:
                if n_pp > prev_pp:
                    dt_pp = ts - ps["pp_ts"]
                    if 0.15 <= dt_pp <= 60.0:
                        slot_prompt_rate += (n_pp - prev_pp) / dt_pp
                    pp_val, pp_ts = n_pp, ts
                else:
                    pp_val, pp_ts = prev_pp, ps["pp_ts"]
            else:
                pp_val, pp_ts = n_pp, ts

            next_slots[sid] = {
                "task": id_task,
                "dec": dec_val,
                "dec_ts": dec_ts,
                "pp": pp_val,
                "pp_ts": pp_ts,
            }

        delta_pred_tok_s: float | None = None
        delta_prompt_tok_s: float | None = None
        decode_gen_tok_s: float | None = None
        if prev is not None:
            dt = ts - prev["ts"]
            if (
                pred_total is not None
                and pred_secs is not None
                and prev.get("pred_total") is not None
                and prev.get("pred_secs") is not None
            ):
                dn = pred_total - prev["pred_total"]
                ds = pred_secs - prev["pred_secs"]
                if dn > 0 and ds > 0:
                    delta_pred_tok_s = round(dn / ds, 1)
            if (
                prompt_total is not None
                and prompt_secs is not None
                and prev.get("prompt_total") is not None
                and prev.get("prompt_secs") is not None
            ):
                dn = prompt_total - prev["prompt_total"]
                ds = prompt_secs - prev["prompt_secs"]
                if dn > 0 and ds > 0:
                    delta_prompt_tok_s = round(dn / ds, 1)
            if (
                out.get("busy")
                and slot_gen_rate <= 0
                and decode_total is not None
                and prev.get("decode_total") is not None
                and 0.15 <= dt <= 30.0
            ):
                dd = decode_total - prev["decode_total"]
                dp = (
                    prompt_total - prev["prompt_total"]
                    if (prompt_total is not None and prev.get("prompt_total") is not None)
                    else 0
                )
                if dd > 0 and dp <= 0:
                    decode_gen_tok_s = round(dd / dt, 1)

        gen_tok_s: float | None = None
        if slot_gen_rate > 0:
            gen_tok_s = round(slot_gen_rate, 1)
        elif metric_gen_tok_s is not None and metric_gen_tok_s > 0:
            gen_tok_s = round(metric_gen_tok_s, 1)
        elif delta_pred_tok_s is not None and delta_pred_tok_s > 0:
            gen_tok_s = delta_pred_tok_s
        elif decode_gen_tok_s is not None and decode_gen_tok_s > 0:
            gen_tok_s = decode_gen_tok_s

        prompt_tok_s: float | None = None
        if metric_prompt_tok_s is not None and metric_prompt_tok_s > 0:
            prompt_tok_s = round(metric_prompt_tok_s, 1)
        elif delta_prompt_tok_s is not None and delta_prompt_tok_s > 0:
            prompt_tok_s = delta_prompt_tok_s
        elif slot_prompt_rate > 0:
            prompt_tok_s = round(slot_prompt_rate, 1)

        last_gen = (prev or {}).get("last_gen_tok_s")
        if gen_tok_s is not None and gen_tok_s > 0:
            last_gen = gen_tok_s
        elif last_gen is None and pred_total is not None and pred_secs is not None and pred_total > 1 and pred_secs > 0:
            last_gen = round(pred_total / pred_secs, 1)

        if gen_tok_s is not None:
            out["gen_tok_s"] = gen_tok_s
        if prompt_tok_s is not None:
            out["prompt_tok_s"] = prompt_tok_s
        if last_gen is not None and last_gen > 0:
            out["last_gen_tok_s"] = last_gen

        if out.get("busy"):
            if active_gen_tokens > 0 or (gen_tok_s is not None and gen_tok_s > 0):
                out["phase"] = "generating"
            elif active_slots or active_prompt_processed > 0 or (prompt_tok_s is not None and prompt_tok_s > 0):
                out["phase"] = "prefill"
            else:
                out["phase"] = "busy"
        elif out.get("available"):
            out["phase"] = "idle"

        if out.get("available"):
            _LAST_LLAMA[port] = {
                "ts": ts,
                "proc_start": proc_start or (prev or {}).get("proc_start") or "",
                "slots": next_slots,
                "pred_total": pred_total,
                "pred_secs": pred_secs,
                "prompt_total": prompt_total,
                "prompt_secs": prompt_secs,
                "decode_total": decode_total,
                "last_gen_tok_s": last_gen,
            }

    # ISS-350: qwengine (and similar) expose /health but not /metrics or /props.
    return apply_engine_live_fallback(out)


def status_line(model: dict, gpu: dict, live: dict) -> str:
    if not model.get("available"):
        state, name = "no model", ""
    elif not model.get("llama_up"):
        state, name = ("loading" if model.get("service") in ("active", "activating") else "stopped"), model.get("name") or ""
    else:
        phase = live.get("phase") or ("generating" if live.get("busy") else "idle")
        if phase == "prefill":
            state = "reading prompt"
        elif phase in ("generating", "busy"):
            tok = live.get("gen_tok_s")
            state = f"generating · {tok} tok/s" if isinstance(tok, (int, float)) and tok > 0 else "generating"
        else:
            state = "idle"
        name = model.get("name") or ""
    bits = [state]
    if name:
        bits.append(name[:-5] if name.lower().endswith(".gguf") else name)
    hot = [g for g in (gpu.get("gpus") or []) if g.get("holds_model") and g.get("temperature_c") is not None]
    for g in hot[:2]:
        label = f"GPU{g['index']}" if g.get("index") is not None else "GPU"
        bits.append(f"{label} {g['temperature_c']}°")
    return " · ".join(bits)


_NET_SKIP = ("lo", "docker", "veth", "br-", "virbr", "tun", "tap", "dummy", "sit", "ifb", "bond", "vmnet", "wg", "zt",
             "podman", "cni", "lxc", "tailscale", "stickllm-")
_LAST_NET: dict[str, tuple] = {}
_SSID_CACHE: dict[str, tuple] = {}


def parse_proc_wireless(text: str) -> dict[str, dict]:
    """/proc/net/wireless -> name -> {link, level, noise} (floats; dBm level when negative)."""
    out: dict[str, dict] = {}
    for line in (text or "").splitlines():
        if ":" not in line:
            continue
        name, _, rest = line.partition(":")
        f = rest.split()
        if len(f) < 4:
            continue
        try:
            link = float(f[1].rstrip("."))
            level = float(f[2].rstrip("."))
            noise = float(f[3].rstrip("."))
        except ValueError:
            continue
        out[name.strip()] = {"link": link, "level": level, "noise": noise}
    return out


def default_iface(route_text: str) -> str:
    """Interface carrying the lowest-metric default route, or ''."""
    best, name = None, ""
    for line in (route_text or "").splitlines()[1:]:
        f = line.split()
        if len(f) < 7 or f[1] != "00000000":
            continue
        try:
            if not int(f[3], 16) & 1:
                continue
            metric = int(f[6])
        except ValueError:
            continue
        if best is None or metric < best:
            best, name = metric, f[0]
    return name


def _net_ipv4(name: str) -> str:
    try:
        import fcntl
        import socket
        import struct
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            raw = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
        return socket.inet_ntoa(raw[20:24])
    except (OSError, ImportError):
        return ""


def _wifi_ssid(name: str, now: float) -> str:
    with _STATE_LOCK:
        hit = _SSID_CACHE.get(name)
    if hit and now - hit[0] < 30:
        return hit[1]
    ssid = ""
    if shutil.which("iwgetid"):
        ssid = _run(["iwgetid", name, "-r"], timeout=1.5).strip()
    with _STATE_LOCK:
        _SSID_CACHE[name] = (now, ssid)
    return ssid


def _net_rate(name: str, now: float, rx: int | None, tx: int | None) -> tuple:
    """Bytes/s since the previous sample; a sample under 0.5 s old repeats the last rates."""
    with _STATE_LOCK:
        prev = _LAST_NET.get(name)
        rx_bps = tx_bps = None
        if prev and rx is not None and tx is not None:
            dt = now - prev[0]
            if dt < 0.5:
                return prev[3], prev[4]
            if dt > 0 and rx >= prev[1] and tx >= prev[2]:
                rx_bps = (rx - prev[1]) / dt
                tx_bps = (tx - prev[2]) / dt
        if not prev or now - prev[0] >= 0.5:
            _LAST_NET[name] = (now, rx, tx, rx_bps, tx_bps)
        return rx_bps, tx_bps


def network_block(sys_net: Path | None = None, wireless_text: str | None = None,
                  route_text: str | None = None, now: float | None = None,
                  ipv4=None, ssid=None) -> dict:
    """Every real network interface: Wi-Fi or Ethernet, link state, IPv4, Wi-Fi
    signal, live rx/tx throughput, and error/drop counters. Read-only; Wi-Fi
    power save and ASPM are fixed at boot by stickllm-pcie-pm, not here."""
    import time
    root = sys_net or Path("/sys/class/net")
    if wireless_text is None:
        wireless_text = _read(Path("/proc/net/wireless"))
    if route_text is None:
        route_text = _read(Path("/proc/net/route"))
    now = time.monotonic() if now is None else now
    ipv4 = ipv4 or _net_ipv4
    ssid = ssid or (lambda n: _wifi_ssid(n, now))
    wifi = parse_proc_wireless(wireless_text)
    primary = default_iface(route_text)
    try:
        names = sorted(p.name for p in root.iterdir())
    except OSError:
        names = []
    rows: list[dict] = []
    for name in names:
        if name.startswith(_NET_SKIP):
            continue
        base = root / name
        try:
            if "/virtual/" in str(base.resolve()).replace("\\", "/"):
                continue
        except OSError:
            continue
        is_wifi = (base / "wireless").exists() or (base / "phy80211").exists() or name in wifi
        state = (_read(base / "operstate").strip() or "unknown")
        carrier = {"1": True, "0": False}.get(_read(base / "carrier").strip())
        stat = base / "statistics"
        rx = _int(_read(stat / "rx_bytes").strip())
        tx = _int(_read(stat / "tx_bytes").strip())
        rx_bps, tx_bps = _net_rate(name, now, rx, tx)
        row = {
            "name": name,
            "kind": "wifi" if is_wifi else "ethernet",
            "state": state,
            "carrier": carrier,
            "default": name == primary,
            "ipv4": ipv4(name) or "",
            "rx_bytes": rx,
            "tx_bytes": tx,
            "rx_bps": round(rx_bps) if rx_bps is not None else None,
            "tx_bps": round(tx_bps) if tx_bps is not None else None,
            "rx_errors": _int(_read(stat / "rx_errors").strip()),
            "tx_errors": _int(_read(stat / "tx_errors").strip()),
            "rx_dropped": _int(_read(stat / "rx_dropped").strip()),
            "tx_dropped": _int(_read(stat / "tx_dropped").strip()),
        }
        if is_wifi:
            w = wifi.get(name)
            if w:
                row["link_quality"] = max(0, min(100, round(100 * w["link"] / 70)))
                if w["level"] < 0:
                    row["signal_dbm"] = round(w["level"])
                if w["noise"] < 0 and w["noise"] > -256:
                    row["noise_dbm"] = round(w["noise"])
            name_ssid = ssid(name) if state == "up" else ""
            if name_ssid:
                row["ssid"] = name_ssid
        else:
            speed = _int(_read(base / "speed").strip())
            if speed and speed > 0 and carrier:
                row["speed_mbps"] = speed
        rows.append(row)
    rows.sort(key=lambda r: (not r["default"], r["state"] != "up", r["kind"] != "wifi", r["name"]))
    if not rows:
        return {"available": False, "message": "No network interfaces found", "interfaces": []}
    return {"available": True, "primary": primary, "interfaces": rows[:4]}


def _disk_with_drives(disks) -> dict:
    out = disk_block(disks)
    if disks is None:
        try:
            out["drives"] = drives_block()
        except Exception:
            out["drives"] = []
        if out["drives"]:
            out["available"] = True
    return out


def _safe_network() -> dict:
    try:
        return network_block()
    except Exception:
        return {"available": False, "message": "Network stats are unavailable", "interfaces": []}


def snapshot(
    *,
    stat_text: str | None = None,
    load_text: str | None = None,
    meminfo: str | None = None,
    gpu_runner=None,
    disks: list[tuple[str, str]] | None = None,
    run_dir: Path | None = None,
    include_gpu: bool = True,
    include_model: bool = True,
    cpuinfo: str | None = None,
) -> dict:
    live_default = (
        stat_text is None
        and load_text is None
        and meminfo is None
        and gpu_runner is None
        and disks is None
        and run_dir is None
        and include_gpu
        and include_model
        and cpuinfo is None
    )
    if live_default:
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_disk = pool.submit(_disk_with_drives, None)
            f_net = pool.submit(_safe_network)
            pid_box: list[int | None] = []
            model = model_block(None, _out_pid=pid_box)
            main_pid = pid_box[0] if pid_box else None
            if model.get("llama_up"):
                f_live = pool.submit(llama_live)
            else:
                f_live = None
                _clear_llama_live_state()
            gpu = gpus_block(
                running=model_running(model),
                main_pid=main_pid,
                pid_known=bool(pid_box),
            )
            live = f_live.result() if f_live is not None else {"available": False}
            disk = f_disk.result()
            net = f_net.result()
    else:
        pid_box = []
        model = model_block(run_dir, _out_pid=pid_box) if include_model else {"available": False, "message": "No model is loaded"}
        if not include_gpu:
            gpu = {"available": False, "message": "GPU stats are unavailable"}
        elif gpu_runner is not None:
            gpu = gpu_block(gpu_runner)
        else:
            gpu = gpus_block(
                running=model_running(model),
                main_pid=pid_box[0] if pid_box else None,
                pid_known=bool(pid_box),
            )
        if include_model and model.get("llama_up"):
            live = llama_live()
        else:
            if include_model:
                _clear_llama_live_state()
            live = {"available": False}
        disk = _disk_with_drives(disks)
        net = _safe_network()

    gpu_count = None
    vram_gb = None
    if include_gpu:
        gpus = gpu.get("gpus") or [] if gpu.get("available") else []
        gpus = [g for g in gpus if g.get("vendor", "nvidia") == "nvidia"]
        gpu_count = len(gpus)
        if gpus:
            vram_gb = sum(int(g.get("memory_total_mib") or 0) for g in gpus) / 1024
    return {
        "ok": True,
        "status_line": status_line(model, gpu, live),
        "host": cpu_info() if stat_text is None else {},
        "llama": live,
        "warnings": hardware_warnings(cpuinfo, vram_gb, gpu_count),
        "cpu": cpu_block(stat_text, load_text),
        "memory": memory_block(meminfo),
        "gpu": gpu,
        "disk": disk,
        "network": net,
        "model": model,
    }


# --- Non-blocking cached snapshot for /api/system ----------------------------
# Heavy model downloads saturate USB/SSD I/O and page-cache writeback, which
# can stall statvfs() or fork+exec of nvidia-smi/systemctl for several seconds.
# /api/system must NEVER block on those slow probes; serve the latest snapshot
# immediately while a single background thread refreshes it.
_SNAP_LOCK = threading.Lock()
_SNAP_DATA: dict | None = None
_SNAP_TS: float = 0.0
_SNAP_REFRESHING: bool = False
_SNAP_DONE = threading.Event()
_SNAP_REFRESH_INTERVAL = 1.5
_SNAP_COLD_WAIT = 1.5


def _fast_fallback_snapshot() -> dict:
    """In-memory /proc + /sys snapshot with zero subprocesses and zero statvfs."""
    env = _kv(_read(RUN_DIR / "model.env"))
    name = env.get("STICKLLM_MODEL_NAME") or ""
    path = env.get("STICKLLM_MODEL") or ""
    engine = active_engine_id()
    if engine != "llama.cpp" and (not name or not path):
        doc = _active_engine_doc()
        if _normalize_engine(str(doc.get("engine") or "")) == engine:
            if not path:
                path = str(doc.get("model_dir") or doc.get("model_path") or "").strip()
            if not name:
                if path:
                    name = Path(path).name
                else:
                    name = str(doc.get("model_key") or "").strip()
    if not name and path:
        name = Path(path).name
    model = (
        {
            "available": True,
            "name": name,
            "path": path,
            "engine": engine,
            "service": "unknown",
            "sub_state": "",
            "llama_up": False,
        }
        if (name or path)
        else {"available": False, "message": "No model is loaded"}
    )
    gpu = {"available": False, "message": "Collecting GPU stats…"}
    live = {"available": False}

    def _no_statvfs(_p):
        raise OSError("busy")

    try:
        drives = drives_block(usage=_no_statvfs)
    except Exception:
        drives = []
    disk = (
        {"available": True, "volumes": [], "drives": drives}
        if drives
        else {"available": False, "message": "Disk stats are updating…", "volumes": [], "drives": []}
    )
    try:
        net = network_block(ssid=lambda _n: "")
    except Exception:
        net = {"available": False, "message": "Network stats are unavailable", "interfaces": []}
    return {
        "ok": True,
        "status_line": status_line(model, gpu, live),
        "host": cpu_info(),
        "llama": live,
        "warnings": [],
        "cpu": cpu_block(),
        "memory": memory_block(),
        "gpu": gpu,
        "disk": disk,
        "network": net,
        "model": model,
        "stale": True,
    }


def cached_snapshot(
    *,
    max_wait: float = _SNAP_COLD_WAIT,
    refresh_interval: float = _SNAP_REFRESH_INTERVAL,
    refresh_wait: float = 0.25,
) -> dict:
    """Return the latest system snapshot without blocking on slow I/O or subprocesses."""
    global _SNAP_DATA, _SNAP_TS, _SNAP_REFRESHING
    now = time.monotonic()
    start_bg = False
    with _SNAP_LOCK:
        have = _SNAP_DATA is not None
        age = (now - _SNAP_TS) if have else float("inf")
        if (not have or age >= refresh_interval) and not _SNAP_REFRESHING:
            _SNAP_REFRESHING = True
            _SNAP_DONE.clear()
            start_bg = True
        if have:
            snap = dict(_SNAP_DATA)
            if age > 6.0:
                snap["stale"] = True
            wait_ev = None
        else:
            snap = None
            wait_ev = _SNAP_DONE

    if start_bg:
        def _worker() -> None:
            global _SNAP_DATA, _SNAP_TS, _SNAP_REFRESHING
            try:
                fresh = snapshot()
            except Exception:
                fresh = None
            with _SNAP_LOCK:
                if isinstance(fresh, dict):
                    _SNAP_DATA = fresh
                    _SNAP_TS = time.monotonic()
                _SNAP_REFRESHING = False
                _SNAP_DONE.set()

        threading.Thread(target=_worker, name="stickllm-sysmon", daemon=True).start()

    if snap is not None:
        if start_bg:
            grace = max(0.0, min(float(refresh_wait), float(max_wait)))
            if grace > 0 and _SNAP_DONE.wait(timeout=grace):
                with _SNAP_LOCK:
                    if _SNAP_DATA is not None:
                        return dict(_SNAP_DATA)
        return snap

    if wait_ev is not None:
        wait_ev.wait(timeout=max(0.05, float(max_wait)))
    with _SNAP_LOCK:
        if _SNAP_DATA is not None:
            return dict(_SNAP_DATA)
    return _fast_fallback_snapshot()
