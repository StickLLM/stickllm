"""qwengine: optional Experimental engine (fix-list item 40).

qwengine is a CUDA 13 engine for Qwen4-35B-A3B NVFP4 with an OpenAI-compatible
server. StickLLM offers it only on a supported NVIDIA card with enough VRAM,
installs it as an add-on folder (never in the base image), serves it on the
same loopback :8080 the gateway and Agent Zero use, and falls back to
llama.cpp on any failure. llama.cpp stays the shipped default.

Pins (engine commit, add-on tarballs, weights) live in stickllm-qwengine.pin.
Nothing here downloads or starts anything on import; callers inject runners
so the gate, fallback and self-test logic are unit-testable without a GPU.
"""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

ENGINE_ID = "qwengine"
LABEL = "qwengine"
PIN_PATH = Path(os.environ.get("STICKLLM_QWENGINE_PIN", str(Path(__file__).with_name("stickllm-qwengine.pin"))))
STATE_DIR = Path(os.environ.get("STICKLLM_EXPERIMENTAL_STATE", "/var/lib/stickllm/experimental"))
RUN_DIR = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
FALLBACK_FILE = "engine-fallback.json"
SELFTEST_FILE = "qwengine-selftest.json"
SERVE_LOG = "qwengine.log"

MIN_DRIVER_MAJOR = 580
# 24 GB cards report ~24564-24576 MiB total.
MIN_VRAM_MIB = 24000
# Upstream needs >= 32 GB RAM (19.1 GiB PLE table stays in host memory on
# 24-32 GB cards). A 32 GB box reports ~31 GiB MemTotal.
MIN_HOST_RAM_MIB = 30 * 1024
LARGE_VRAM_MIB = 32000

# compute capability -> upstream build arch
ARCH_BY_CC = {"8.6": "sm_86", "8.9": "sm_89", "12.0": "sm_120a"}
# Used only when nvidia-smi lacks compute_cap (older drivers never pass the
# driver gate anyway, but keep the reason precise).
ARCH_BY_NAME = (
    ("rtx 3090", "sm_86"),
    ("rtx a6000", "sm_86"),
    ("rtx 4090", "sm_89"),
    ("l40s", "sm_89"),
    ("rtx 5090", "sm_120a"),
    ("rtx pro 6000", "sm_120a"),
)

EX_FELL_BACK = 78  # EX_CONFIG: stickllm-exp-engine.service treats it as a clean stop

NVIDIA_SMI_QUERY = "index,pci.bus_id,name,memory.total,compute_cap,driver_version,uuid"


# ---------------------------------------------------------------- pins

def load_pin(path: str | Path | None = None, text: str | None = None) -> dict[str, Any]:
    cp = configparser.ConfigParser(interpolation=None, comment_prefixes=("#",), inline_comment_prefixes=None)
    if text is None:
        text = Path(path or PIN_PATH).read_text(encoding="utf-8")
    cp.read_string(text)
    out: dict[str, Any] = {"engine": {}, "artifacts": {}, "models": {}, "drafter": {}, "serve": {}}
    for section in cp.sections():
        body = {k: v.strip() for k, v in cp.items(section)}
        if section == "engine":
            out["engine"] = body
        elif section.startswith("artifact."):
            arch = section.split(".", 1)[1]
            body["arch"] = arch
            out["artifacts"][arch] = body
        elif section.startswith("model."):
            variant = section.split(".", 1)[1]
            body["variant"] = variant
            body["files"] = parse_file_list(body.get("files", ""))
            # Item 53: data-driven engine compatibility (comma/space list).
            # Missing ``engines`` defaults to qwengine so older pins keep working.
            body["engines"] = parse_engines_list(body.get("engines", ""), default=ENGINE_ID)
            out["models"][variant] = body
        elif section == "drafter":
            body["files"] = parse_file_list(body.get("files", ""))
            out["drafter"] = body
        elif section == "serve":
            out["serve"] = body
    return out


def parse_engines_list(raw: str, *, default: str = ENGINE_ID) -> list[str]:
    """``engines = qwengine`` or ``engines = qwengine, other`` on a pin model row."""
    parts = [p.strip().lower() for p in re.split(r"[,;\s]+", str(raw or "").strip()) if p.strip()]
    if not parts:
        return [str(default).strip().lower()] if default else []
    # Preserve order, drop dupes.
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def model_declares_engine(meta: dict[str, Any] | None, engine_id: str = ENGINE_ID) -> bool:
    """True when a pin/catalog model row lists ``engine_id`` in its ``engines`` field."""
    want = str(engine_id or ENGINE_ID).strip().lower()
    engines = (meta or {}).get("engines")
    if isinstance(engines, str):
        engines = parse_engines_list(engines, default="")
    if not isinstance(engines, (list, tuple)):
        engines = [ENGINE_ID]
    return want in {str(e).strip().lower() for e in engines if str(e).strip()}


def parse_file_list(raw: str) -> list[dict[str, Any]]:
    """``name:bytes:sha256`` per line."""
    files: list[dict[str, Any]] = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        name, size, sha = line.rsplit(":", 2)
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError(f"bad sha256 for {name}")
        if name.startswith("/") or ".." in Path(name).parts:
            raise ValueError(f"unsafe file name {name}")
        files.append({"name": name, "bytes": int(size), "sha256": sha})
    return files


def artifact_published(art: dict[str, Any] | None) -> bool:
    return bool(art) and bool(re.fullmatch(r"[0-9a-f]{64}", str(art.get("sha256") or "")))


def model_bytes(pin: dict[str, Any], variant: str) -> int:
    m = (pin.get("models") or {}).get(variant) or {}
    d = pin.get("drafter") or {}
    return sum(int(f["bytes"]) for f in m.get("files", [])) + sum(int(f["bytes"]) for f in d.get("files", []))


def models_tree(models_root: str | Path | None) -> Path | None:
    """Directory that holds qwengine weight dirs (never the DFlash2 label alone)."""
    if not models_root:
        return None
    return Path(models_root) / ENGINE_ID


def next_file_need_bytes(pin: dict[str, Any], variant: str, dest: str | Path) -> int:
    """Bytes still needed for the next incomplete pin file (QWDL1 per-file preflight).

    Includes companion drafter shards under the variant dir, but those are never
    separate Models-page rows (ISS / item 51).
    """
    for f in model_download_plan(pin, variant, dest):
        p = Path(f["path"])
        want = int(f["bytes"])
        if p.is_file() and p.stat().st_size == want:
            continue
        part = Path(str(p) + ".part")
        have = 0
        if part.is_file():
            try:
                have = int(part.stat().st_size)
            except OSError:
                have = 0
            if have > want:
                have = 0
        return max(0, want - have)
    return 0


def _tree_bytes(root: Path) -> tuple[int, int]:
    """Return (total_bytes, part_bytes) under root, following files only."""
    total = 0
    parts = 0
    if not root.is_dir():
        return 0, 0
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                fp = Path(dirpath) / name
                try:
                    sz = int(fp.stat().st_size)
                except OSError:
                    continue
                total += sz
                if name.endswith(".part") or name.endswith(".partial"):
                    parts += sz
    except OSError:
        return total, parts
    return total, parts


def reclaim_plan(
    models_root: str | Path | None,
    engine_dest: str | Path | None = None,
) -> dict[str, Any]:
    """Sizes freed when deleting the qwengine install + its model tree (item 55).

    Weights live under ``models_root/qwengine/`` (base, abliterated, DFlash2
    sidecar, and any ``*.part`` leftovers). The DFlash2 drafter is not a
    separate Models catalog row, but it is removed with the tree.
    """
    eng_bytes = 0
    eng_path = ""
    if engine_dest:
        ep = Path(engine_dest)
        if ep.is_dir():
            eng_path = str(ep)
            eng_bytes, _ = _tree_bytes(ep)
    models_bytes = 0
    part_bytes = 0
    model_paths: list[str] = []
    tree = models_tree(models_root)
    if tree is not None and tree.is_dir():
        models_bytes, part_bytes = _tree_bytes(tree)
        model_paths.append(str(tree))
    return {
        "engine": ENGINE_ID,
        "engine_bytes": eng_bytes,
        "engine_path": eng_path,
        "models_bytes": models_bytes,
        "part_bytes": part_bytes,
        "models_paths": model_paths,
        "total_bytes": eng_bytes + models_bytes,
    }


def delete_models_tree(models_root: str | Path | None) -> dict[str, Any]:
    """Remove qwengine weight dirs and any .part files under models/qwengine/."""
    tree = models_tree(models_root)
    removed: list[str] = []
    freed = 0
    if tree is None:
        return {"ok": True, "removed": removed, "freed_bytes": 0}
    if tree.is_dir():
        freed, _ = _tree_bytes(tree)
        try:
            shutil.rmtree(tree)
            removed.append(str(tree))
        except OSError as exc:
            return {"ok": False, "error": str(exc), "removed": removed, "freed_bytes": 0}
    return {"ok": True, "removed": removed, "freed_bytes": freed}


# ---------------------------------------------------------------- detection

def parse_driver_major(driver_version: str) -> int | None:
    m = re.match(r"\s*(\d+)", driver_version or "")
    return int(m.group(1)) if m else None


def normalize_bus_id(bus: str) -> str:
    """nvidia-smi '00000000:01:00.0' -> '0000:01:00.0' (lowercase)."""
    b = (bus or "").strip().lower()
    m = re.fullmatch(r"(?:([0-9a-f]+):)?([0-9a-f]{1,2}):([0-9a-f]{1,2})\.([0-7])", b)
    if not m:
        return b
    dom = int(m.group(1) or "0", 16)
    return f"{dom:04x}:{int(m.group(2), 16):02x}:{int(m.group(3), 16):02x}.{m.group(4)}"


def _bus_key(bus: str) -> tuple[int, int, int, int]:
    m = re.fullmatch(r"([0-9a-f]{4}):([0-9a-f]{2}):([0-9a-f]{2})\.([0-7])", normalize_bus_id(bus))
    if not m:
        return (0xFFFF, 0xFF, 0xFF, 7)
    return tuple(int(x, 16) for x in m.groups())  # type: ignore[return-value]


def parse_nvidia_smi(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            continue
        try:
            mem = int(float(parts[3]))
        except ValueError:
            mem = 0
        cc = parts[4] if re.fullmatch(r"\d+\.\d+", parts[4]) else ""
        rows.append(
            {
                "smi_index": int(parts[0]) if parts[0].isdigit() else None,
                "bus": normalize_bus_id(parts[1]),
                "name": parts[2],
                "memory_total_mib": mem,
                "compute_cap": cc,
                "driver_version": parts[5],
                "uuid": parts[6] if len(parts) > 6 else "",
            }
        )
    return rows


def query_gpus(runner: Callable[..., Any] = subprocess.run) -> list[dict[str, Any]]:
    try:
        p = runner(
            ["nvidia-smi", f"--query-gpu={NVIDIA_SMI_QUERY}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if getattr(p, "returncode", 1) != 0:
        return []
    return parse_nvidia_smi(getattr(p, "stdout", "") or "")


def host_ram_mib(meminfo: str | None = None) -> int:
    if meminfo is None:
        try:
            meminfo = Path(os.environ.get("STICKLLM_MEMINFO", "/proc/meminfo")).read_text(encoding="utf-8")
        except OSError:
            return 0
    m = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.M)
    return int(m.group(1)) // 1024 if m else 0


def pci_bus_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order cards the way CUDA does under CUDA_DEVICE_ORDER=PCI_BUS_ID.

    CUDA's default order is fastest-first, so a plain index can land on the
    wrong card (seen with a CMP 170HX next to a 3090). Every visible NVIDIA
    CUDA device counts, eligible or not.
    """
    ordered = sorted((dict(r) for r in rows), key=lambda r: _bus_key(r.get("bus") or ""))
    for i, r in enumerate(ordered):
        r["cuda_index"] = i
    return ordered


def card_arch(row: dict[str, Any]) -> str:
    cc = str(row.get("compute_cap") or "")
    if cc:
        return ARCH_BY_CC.get(cc, "")
    name = str(row.get("name") or "").lower()
    for needle, arch in ARCH_BY_NAME:
        if needle in name:
            return arch
    return ""


def evaluate_card(row: dict[str, Any], pin: dict[str, Any]) -> dict[str, Any]:
    out = {
        "bus": row.get("bus") or "",
        "name": row.get("name") or "",
        "cuda_index": row.get("cuda_index"),
        "memory_total_mib": int(row.get("memory_total_mib") or 0),
        "compute_cap": row.get("compute_cap") or "",
        "arch": card_arch(row),
        "eligible": False,
        "reason": "",
    }
    if not out["arch"]:
        cc = out["compute_cap"] or "unknown"
        out["reason"] = f"{out['name'] or 'GPU'} (compute {cc}) is not a qwengine target (needs RTX 3090/4090/5090 class)"
        return out
    if out["memory_total_mib"] < MIN_VRAM_MIB:
        gb = out["memory_total_mib"] / 1024
        out["reason"] = f"{out['name']} has {gb:.0f} GB VRAM; qwengine needs 24 GB or more"
        return out
    if not artifact_published((pin.get("artifacts") or {}).get(out["arch"])):
        out["reason"] = f"no published StickLLM qwengine build for {out['arch']} yet"
        return out
    out["eligible"] = True
    return out


def gate(
    rows: list[dict[str, Any]],
    *,
    pin: dict[str, Any],
    host_ram: int,
    machine: str = "x86_64",
    preferred_bus: str = "",
) -> dict[str, Any]:
    """Decide whether qwengine is offered, and on which card."""
    ordered = pci_bus_order(rows)
    cards = [evaluate_card(r, pin) for r in ordered]
    res: dict[str, Any] = {"engine": ENGINE_ID, "offered": False, "reason": "", "card": None, "cards": cards, "env": {}}
    if (machine or "").lower() not in ("x86_64", "amd64"):
        res["reason"] = f"qwengine needs Linux x86_64 (this is {machine})"
        return res
    if not ordered:
        res["reason"] = "no NVIDIA GPU detected (nvidia-smi found none)"
        return res
    drv = str(ordered[0].get("driver_version") or "")
    major = parse_driver_major(drv)
    res["driver_version"] = drv
    if major is None or major < MIN_DRIVER_MAJOR:
        res["reason"] = (
            f"NVIDIA driver {drv or 'unknown'} is too old; qwengine needs {MIN_DRIVER_MAJOR}+ (CUDA 13)"
        )
        return res
    if host_ram < MIN_HOST_RAM_MIB:
        res["reason"] = f"qwengine needs 32 GB system RAM (this PC has {host_ram / 1024:.0f} GB)"
        return res
    eligible = [c for c in cards if c["eligible"]]
    if not eligible:
        res["reason"] = "; ".join(c["reason"] for c in cards) or "no supported card"
        return res
    pick = eligible[0]
    if preferred_bus:
        want = normalize_bus_id(preferred_bus)
        pick = next((c for c in eligible if c["bus"] == want), pick)
    res.update(offered=True, card=pick, env=device_env(pick))
    return res


def device_env(card: dict[str, Any]) -> dict[str, str]:
    return {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": str(int(card["cuda_index"]))}


def offer_row(g: dict[str, Any]) -> dict[str, Any]:
    """One Experimental engine-picker row (blocked rows render greyed out)."""
    card = g.get("card") or {}
    row = {
        "engine": ENGINE_ID,
        "card_label": card.get("name") or "",
        "card_bus": card.get("bus") or "",
        "card_pci_id": "",
        "platform": "linux",
        "experimental": True,
        "auto_install": False,
        "blocked": "" if g.get("offered") else (g.get("reason") or "not supported on this PC"),
        "note": (
            f"Optional add-on (CUDA 13, pinned build); runs on {card.get('name')} at {card.get('bus')}. "
            "Falls back to llama.cpp if it fails."
            if g.get("offered")
            else ""
        ),
    }
    return row


# ---------------------------------------------------------------- add-on download / install

def plan_download(g: dict[str, Any], pin: dict[str, Any]) -> dict[str, Any]:
    """plan_engine_download-shaped plan for the pinned add-on tarball."""
    commit = str((pin.get("engine") or {}).get("commit") or "")
    plan: dict[str, Any] = {"engine": ENGINE_ID, "assets": [], "blocked": "", "platform": "linux", "commit": commit}
    if not g.get("offered"):
        plan["blocked"] = g.get("reason") or "qwengine not supported on this PC"
        return plan
    arch = g["card"]["arch"]
    art = (pin.get("artifacts") or {}).get(arch)
    if not artifact_published(art):
        plan["blocked"] = f"no published StickLLM qwengine build for {arch} yet"
        return plan
    plan["tag"] = f"{commit[:7]}-{arch.replace('_', '')}"
    plan["arch"] = arch
    plan["cuda"] = (pin.get("engine") or {}).get("cuda") or ""
    plan["assets"] = [
        {
            "name": art["name"],
            "url": art["url"],
            "size": int(art.get("bytes") or 0),
            "digest": "sha256:" + art["sha256"],
            "role": "engine",
        }
    ]
    return plan


def pinned_release(pin: dict[str, Any]) -> dict[str, Any]:
    commit = str((pin.get("engine") or {}).get("commit") or "")
    return {"tag_name": commit[:7], "pinned": True, "commit": commit}


def find_server(root: str | Path) -> Path | None:
    base = Path(root)
    for rel in ("bin/qwengine-serve", "apps/qwengine-serve", "qwengine-serve"):
        p = base / rel
        if p.is_file():
            return p
    try:
        for p in base.rglob("qwengine-serve"):
            if p.is_file():
                return p
    except OSError:
        return None
    return None


def install_addon(dest: str | Path, extract: Callable[[Path, Path], None]) -> dict[str, Any]:
    """Extract the verified tarball under <dest>/root and locate the server."""
    d = Path(dest)
    tars = sorted(p for p in d.iterdir() if p.is_file() and p.name.endswith((".tar.gz", ".tar.xz")))
    if not tars:
        return {"ok": False, "error": "qwengine add-on tarball missing", "dest": str(d)}
    root = d / "root"
    if not find_server(root):
        try:
            extract(tars[-1], root)
        except Exception as exc:
            return {"ok": False, "error": f"qwengine extract failed: {exc}", "dest": str(d)}
    server = find_server(root)
    if server is None:
        return {"ok": False, "error": "qwengine-serve not found in add-on", "root": str(root)}
    try:
        server.chmod(server.stat().st_mode | 0o111)
    except OSError:
        pass
    return {"ok": True, "root": str(root), "server": str(server)}


# ---------------------------------------------------------------- weights

def model_dir(models_root: str | Path, pin: dict[str, Any], variant: str) -> Path:
    m = (pin.get("models") or {}).get(variant)
    if not m:
        raise ValueError(f"unknown qwengine model variant {variant!r}")
    return Path(models_root) / ENGINE_ID / m["directory"]


def model_download_plan(pin: dict[str, Any], variant: str, dest: str | Path) -> list[dict[str, Any]]:
    m = (pin.get("models") or {}).get(variant)
    if not m:
        raise ValueError(f"unknown qwengine model variant {variant!r}")
    out = []
    for f in m["files"]:
        out.append(
            {
                **f,
                "url": f"https://huggingface.co/{m['repo_id']}/resolve/{m['revision']}/{f['name']}",
                "path": str(Path(dest) / f["name"]),
            }
        )
    d = pin.get("drafter") or {}
    for f in d.get("files", []):
        out.append(
            {
                **f,
                "url": f"https://huggingface.co/{d['repo_id']}/resolve/{d['revision']}/{f['name']}",
                "path": str(Path(dest) / d.get("subdirectory", "dflash2") / f["name"]),
            }
        )
    return out


def verify_model_dir(
    pin: dict[str, Any],
    variant: str,
    dest: str | Path,
    *,
    full_hash: bool = False,
    hasher: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Sizes always; sha256 too when full_hash (slow: ~47 GB read)."""
    missing: list[str] = []
    wrong: list[str] = []
    bad: list[str] = []
    hasher = hasher or _sha256_file
    for f in model_download_plan(pin, variant, dest):
        p = Path(f["path"])
        if not p.is_file():
            missing.append(f["name"])
            continue
        if p.stat().st_size != f["bytes"]:
            wrong.append(f["name"])
            continue
        if full_hash and hasher(str(p)) != f["sha256"]:
            bad.append(f["name"])
    ok = not (missing or wrong or bad)
    return {"ok": ok, "variant": variant, "dir": str(dest), "missing": missing, "wrong_size": wrong, "bad_sha256": bad}


def find_installed_model(pin: dict[str, Any], models_root: str | Path, prefer: str = "") -> dict[str, Any] | None:
    order = [prefer] if prefer in (pin.get("models") or {}) else []
    order += [v for v in ("base", "abliterated") if v not in order and v in (pin.get("models") or {})]
    for v in order:
        d = model_dir(models_root, pin, v)
        if verify_model_dir(pin, v, d)["ok"]:
            return {"variant": v, "dir": str(d)}
    return None


def catalog_rows(
    pin: dict[str, Any],
    models_root: str | Path | None,
    *,
    active_key: str = "",
    serving: bool = False,
    active_ctx: int = 0,
    card: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Models-page rows when qwengine is the active engine (ISS-327 / QWLIST1 / item 53).

    Only pin ``[model.*]`` rows whose ``engines`` list includes qwengine appear —
    installed or not — so Browse can Download missing ones. Adding a later
    qwengine-compatible weight is a new pin section with ``engines = qwengine``
    (no code change). The DFlash2 drafter is a sidecar under the variant dir and
    is never its own catalog row. Context max follows the serve profile for the
    gated card (64K on 24 GB, 256K on ≥32 GB). ``active_ctx`` is what the last
    Load / Set-default chose.
    """
    rows: list[dict[str, Any]] = []
    prof = serve_profile(pin, card or {})
    try:
        ctx_max = int(prof.get("ctx") or 65536)
    except (TypeError, ValueError):
        ctx_max = 65536
    if ctx_max < 32768:
        ctx_max = 65536
    try:
        cur_ctx = int(active_ctx or 0)
    except (TypeError, ValueError):
        cur_ctx = 0
    if cur_ctx < 32768:
        cur_ctx = ctx_max
    if cur_ctx > ctx_max:
        cur_ctx = ctx_max
    mid = str((pin.get("engine") or {}).get("model_id") or "qwen4-35b-a3b")
    for variant, m in (pin.get("models") or {}).items():
        # Item 53: hide rows that do not declare this engine (data-driven).
        if not model_declares_engine(m, ENGINE_ID):
            continue
        # Never emit the drafter as a Models row (pin key is only under [drafter]).
        path = ""
        installed = False
        if models_root:
            d = model_dir(models_root, pin, variant)
            path = str(d)
            installed = bool(verify_model_dir(pin, variant, d)["ok"])
        selected = bool(active_key and active_key == variant)
        label = str(m.get("label") or m.get("directory") or variant)
        size_gb = round(model_bytes(pin, variant) / (1024**3), 1)
        eng_list = list(m.get("engines") or [ENGINE_ID])
        rows.append(
            {
                "id": variant,
                "name": label,
                "approx_size_gb": size_gb,
                "size_gb": size_gb,
                "installed": installed,
                "path": path if installed else "",
                "engine": ENGINE_ID,
                "engines": eng_list,
                "format": "qwengine",
                "quant": "nvfp4",
                "ctx_max": ctx_max,
                "max_context": ctx_max,
                "ctx_size": cur_ctx if selected else ctx_max,
                "model_id": mid,
                "recommended": variant == "abliterated",
                "deletable": False,
                "runnable": installed,
                "running": bool(selected and serving and installed),
                "active": selected,
                "fits": True,
                "trust": "verified",
                "note": (
                    "qwengine NVFP4 weights. Context and sampling apply on Load / Reload."
                    if installed
                    else "qwengine NVFP4 weights (includes DFlash2 drafter). Download uses Models › Change… data location; per-file free-space check."
                ),
                "source": "qwengine",
                "vision": False,
            }
        )
    return rows


def _sha256_file(path: str, chunk: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def download_file(
    url: str,
    path: str | Path,
    *,
    size: int,
    sha256: str,
    progress: Callable[[int], None] | None = None,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> None:
    """Resumable (HTTP Range on .part) download; sha256 must match or the part is kept for retry."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == size and _sha256_file(str(dest)) == sha256:
        if progress:
            progress(size)
        return
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.is_file() else 0
    # Stale/corrupt .part (e.g. dual-writer oversize): drop and restart (ISS-324).
    if have > size:
        try:
            part.unlink()
        except OSError:
            pass
        have = 0
    headers = {"User-Agent": "StickLLM-Experimental/qwengine"}
    if have:
        headers["Range"] = f"bytes={have}-"
    with opener(urllib.request.Request(url, headers=headers), timeout=120) as resp:
        status = getattr(resp, "status", 200)
        mode = "ab" if (have and status == 206) else "wb"
        if mode == "wb":
            have = 0
        with open(part, mode) as out:
            while True:
                b = resp.read(4 * 1024 * 1024)
                if not b:
                    break
                out.write(b)
                have += len(b)
                if progress:
                    progress(have)
    if part.stat().st_size != size:
        raise ValueError(f"size mismatch for {dest.name}: {part.stat().st_size} != {size}")
    got = _sha256_file(str(part))
    if got != sha256:
        bad = part.with_name(dest.name + ".bad")
        part.replace(bad)
        raise ValueError(f"sha256 mismatch for {dest.name}")
    part.replace(dest)


# ---------------------------------------------------------------- serving

def serve_profile(pin: dict[str, Any], card: dict[str, Any]) -> dict[str, str]:
    s = pin.get("serve") or {}
    big = int(card.get("memory_total_mib") or 0) >= LARGE_VRAM_MIB
    sfx = "32gb" if big else "24gb"
    return {
        "host": s.get("host", "127.0.0.1"),
        "port": s.get("port", "8080"),
        "ctx": s.get(f"ctx_{sfx}", "65536"),
        "kv": s.get(f"kv_{sfx}", "k8v8"),
        "prefill_chunk": s.get(f"prefill_chunk_{sfx}", "2048"),
        "spec": s.get("spec", "auto"),
        "default_max_tokens": s.get("default_max_tokens", "32768"),
        "model_id": (pin.get("engine") or {}).get("model_id", "qwen4-35b-a3b"),
    }


def serve_plan(
    *,
    pin: dict[str, Any],
    g: dict[str, Any],
    server: str | Path | None,
    model: dict[str, Any] | None,
    base_env: dict[str, str] | None = None,
    ctx_override: int | None = None,
) -> dict[str, Any]:
    if not g.get("offered"):
        return {"ok": False, "error": g.get("reason") or "qwengine not supported on this PC"}
    if not server or not Path(server).is_file():
        return {"ok": False, "error": "qwengine add-on is not installed (Experimental → Download)"}
    if not model:
        return {"ok": False, "error": "qwengine model is not downloaded (Experimental → qwengine → Model)"}
    prof = serve_profile(pin, g["card"])
    try:
        ctx_default = int(prof["ctx"])
    except (TypeError, ValueError):
        ctx_default = 65536
    ctx = ctx_default
    if ctx_override is not None:
        try:
            want = int(ctx_override)
        except (TypeError, ValueError):
            want = 0
        if want >= 32768:
            ctx = min(want, ctx_default) if ctx_default > 0 else want
    mdir = Path(model["dir"])
    argv = [
        str(server),
        "--model-dir", str(mdir),
        "--host", prof["host"],
        "--port", str(prof["port"]),
        "--ctx", str(ctx),
        "--kv", prof["kv"],
        "--prefill-chunk", str(prof["prefill_chunk"]),
        "--spec", prof["spec"],
        "--default-max-tokens", str(prof["default_max_tokens"]),
        "--model-id", prof["model_id"],
    ]
    if (mdir / "dflash2" / "model.safetensors").is_file():
        argv += ["--dflash-dir", str(mdir / "dflash2")]
    env = dict(base_env if base_env is not None else os.environ)
    # cuda.env from pick-gpus is a llama.cpp list in default CUDA order; never inherit it.
    env.update(g["env"])
    lib = Path(server).parent.parent / "lib"
    if lib.is_dir():
        env["LD_LIBRARY_PATH"] = str(lib) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    timeout = int((pin.get("serve") or {}).get("start_timeout_s", "900"))
    return {
        "ok": True,
        "engine": ENGINE_ID,
        "argv": argv,
        "env": env,
        "cwd": str(Path(server).parent),
        "host": prof["host"],
        "port": str(prof["port"]),
        "model_id": prof["model_id"],
        "model_variant": model.get("variant") or "",
        "card": g["card"],
        "start_timeout_s": timeout,
    }


def http_json(method: str, url: str, body: dict | None = None, timeout: float = 10.0) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            code = getattr(r, "status", 200)
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, OSError, ValueError):
        return 0, None
    try:
        return code, json.loads(raw)
    except ValueError:
        return code, raw


def models_lists(doc: Any, model_id: str) -> bool:
    if not isinstance(doc, dict):
        return False
    return any(isinstance(m, dict) and m.get("id") == model_id for m in doc.get("data") or [])


def health_ok(doc: Any) -> bool:
    if isinstance(doc, dict):
        return str(doc.get("status") or "").lower() in ("ok", "ready")
    return isinstance(doc, str) and '"ok"' in doc


def supervise(
    plan: dict[str, Any],
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    http: Callable[..., tuple[int, Any]] = http_json,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    log_path: str | Path | None = None,
    poll_s: float = 2.0,
    popen_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Start qwengine-serve, wait for health + model listing, then wait on it.

    Returns {"ok": False, "reason": ...} on any start failure or later exit,
    so the caller can fall back. Never raises for engine failures.
    """
    base = f"http://{plan['host']}:{plan['port']}"
    logf = open(log_path, "ab") if log_path else subprocess.DEVNULL
    try:
        try:
            proc = popen(
                plan["argv"],
                env=plan["env"],
                cwd=plan.get("cwd"),
                stdout=logf,
                stderr=subprocess.STDOUT,
                **(popen_kwargs or {}),
            )
        except OSError as exc:
            return {"ok": False, "phase": "start", "reason": f"qwengine-serve could not start: {exc}"}
        deadline = clock() + float(plan.get("start_timeout_s") or 900)
        healthy = False
        while clock() < deadline:
            rc = proc.poll()
            if rc is not None:
                return {"ok": False, "phase": "start", "reason": f"qwengine-serve exited during startup (rc {rc})"}
            code, doc = http("GET", base + "/health", timeout=5.0)
            if code == 200 and health_ok(doc):
                healthy = True
                break
            sleep(poll_s)
        if not healthy:
            _stop(proc)
            return {"ok": False, "phase": "health", "reason": f"qwengine /health not ready after {plan.get('start_timeout_s')} s"}
        code, doc = http("GET", base + "/v1/models", timeout=10.0)
        if code != 200 or not models_lists(doc, plan["model_id"]):
            _stop(proc)
            return {"ok": False, "phase": "models", "reason": f"/v1/models does not list {plan['model_id']}"}
        rc = proc.wait()
        return {"ok": False, "phase": "running", "reason": f"qwengine-serve exited (rc {rc})", "was_healthy": True}
    finally:
        if log_path:
            logf.close()


def _stop(proc: Any, grace: float = 20.0) -> None:
    try:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=grace)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


# ---------------------------------------------------------------- fallback

def read_fallback(state_dir: str | Path | None = None) -> dict[str, Any]:
    p = Path(state_dir or STATE_DIR) / FALLBACK_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def clear_fallback(state_dir: str | Path | None = None) -> None:
    p = Path(state_dir or STATE_DIR) / FALLBACK_FILE
    if p.is_file():
        p.unlink()


def fall_back_to_llama(
    reason: str,
    *,
    phase: str = "",
    write_active: Callable[[dict], Any],
    systemctl: Callable[[list[str]], Any],
    state_dir: str | Path | None = None,
    run_dir: str | Path | None = None,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Make llama.cpp the active engine again and record why.

    The user's qwengine choice is not retried on every boot: a failed 47 GB
    load would cost minutes each time. The record drives the UI banner; Set
    default → qwengine retries.
    """
    sd = Path(state_dir or STATE_DIR)
    rd = Path(run_dir or RUN_DIR)
    record = {"from": ENGINE_ID, "to": "llama.cpp", "reason": reason, "phase": phase, "ts": int(clock())}
    sd.mkdir(parents=True, exist_ok=True)
    tmp = sd / (FALLBACK_FILE + ".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    tmp.replace(sd / FALLBACK_FILE)
    write_active({"engine": "llama.cpp", "tag": "", "dest": "", "root": "", "note": f"fell back from qwengine: {reason}"})
    env = rd / "model.env"
    parked = rd / "model.env.gguf-prev"
    if not env.is_file() and parked.is_file():
        try:
            parked.replace(env)
        except OSError:
            pass
    if env.is_file():
        systemctl(["reset-failed", "stickllm-llama.service"])
        # --no-block: llama Conflicts= the exp-engine unit this may run inside.
        systemctl(["--no-block", "start", "stickllm-llama.service"])
        record["llama_started"] = True
    else:
        record["llama_started"] = False
    return record


# ---------------------------------------------------------------- self-test

def selftest(
    *,
    set_default: Callable[[str], dict],
    http: Callable[..., tuple[int, Any]] = http_json,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    model_id: str = "qwen4-35b-a3b",
    base: str = "http://127.0.0.1:8080",
    start_timeout_s: float = 900,
    llama_timeout_s: float = 300,
    expect_llama_model: bool = True,
) -> dict[str, Any]:
    """Item 40 self-test: qwengine up, /v1/models, chat, then llama.cpp back.

    ``set_default(engine)`` is the same switch the picker uses. llama.cpp is
    always restored, even when an earlier step fails.
    """
    steps: list[dict[str, Any]] = []

    def step(name: str, ok: bool, detail: str = "") -> bool:
        steps.append({"step": name, "ok": bool(ok), "detail": detail})
        return ok

    def wait_health(timeout: float) -> bool:
        end = clock() + timeout
        while clock() < end:
            code, doc = http("GET", base + "/health", timeout=5.0)
            if code == 200 and health_ok(doc):
                return True
            sleep(2.0)
        return False

    try:
        r = set_default(ENGINE_ID) or {}
        if step("set_default_qwengine", r.get("ok") is not False, str(r.get("error") or r.get("note") or "")):
            if step("health", wait_health(start_timeout_s), f"{base}/health"):
                code, doc = http("GET", base + "/v1/models", timeout=10.0)
                if step("v1_models_lists_model", code == 200 and models_lists(doc, model_id), model_id):
                    code, doc = http(
                        "POST",
                        base + "/v1/chat/completions",
                        {
                            "model": model_id,
                            "messages": [{"role": "user", "content": "Reply with the single word: ready"}],
                            "max_tokens": 16,
                            "reasoning_effort": "off",
                        },
                        timeout=120.0,
                    )
                    text = ""
                    if isinstance(doc, dict):
                        choice = (doc.get("choices") or [{}])[0] or {}
                        text = str((choice.get("message") or {}).get("content") or "")
                    step("chat_completion", code == 200 and bool(text.strip()), text[:80])
    finally:
        r = set_default("llama.cpp") or {}
        step("restore_llama_default", r.get("ok") is not False, str(r.get("error") or ""))
        if expect_llama_model:
            step("llama_health", wait_health(llama_timeout_s), "llama.cpp back on :8080")
    return {"ok": all(s["ok"] for s in steps), "engine": ENGINE_ID, "steps": steps}


# ---------------------------------------------------------------- misc

def run_as_kwargs(user: str = "stickllm-llama") -> dict[str, Any]:
    """Drop qwengine-serve to the llama service account when it exists.

    The supervisor stays root so it can switch engines on failure.
    """
    if os.name != "posix" or os.geteuid() != 0:
        return {}
    try:
        import pwd

        pwd.getpwnam(user)
    except (ImportError, KeyError):
        return {}
    kw: dict[str, Any] = {"user": user, "group": user}
    groups = []
    try:
        import grp

        for g in ("video", "render"):
            try:
                grp.getgrnam(g)
                groups.append(g)
            except KeyError:
                pass
    except ImportError:
        pass
    if groups:
        kw["extra_groups"] = groups
    return kw


def disk_free_bytes(path: str | Path) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 0
