"""Experimental tab: GPU classify, engine offers, download plans, unlock gates.

Safety: no NVIDIA firmware / .run / patched nvidia.ko in the public tree.
Downloads and unlocks run only after Cancel/Continue (confirmed=true).
No master unlock kill-switch — per-card intent only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# PCI device IDs (vendor:device). Subsystem checks are separate.
PCI_CMP_170HX_8GB = "10de:20c2"
PCI_CMP_170HX_10GB = "10de:2082"
PCI_RTX_3090 = "10de:2204"
PCI_RTX_3090_TI = "10de:2203"  # out of unlock scope

# Uncommon 32 GB CMP — skip unlock until a tested recipe exists.
SUBSYS_CMP_32GB = "10de:1586"

# Indicative unlocked VRAM (MiB) for "already unlocked?" heuristics.
UNLOCKED_CMP_8GB_MIB = 65536
UNLOCKED_CMP_10GB_MIB = 40960
LOCKED_CMP_8GB_MIB = 8192
LOCKED_CMP_10GB_MIB = 10240

# cmpunlocker driver allowlist (handoff §5). Refuse known-bad 615.78.08.
CMP_DRIVER_ALLOWLIST = (
    "610.43.02",
    "610.43.03",
    "610.57.04",
    "615.71.09",
    "615.71.10",
)
CMP_DRIVER_PREFERRED = "615.71.09"
CMP_DRIVER_REFUSE = ("615.78.08",)

STRATA_REPO = "Niko1221/Strata"
STRATA_API = f"https://api.github.com/repos/{STRATA_REPO}/releases/latest"
NINFER_REPO = "iamwavecut/ninfer-all"
NINFER_API = f"https://api.github.com/repos/{NINFER_REPO}/releases/latest"
CMPUNLOCKER_GIT = "https://github.com/amoghmunikote/cmpunlocker.git"
GPU_UNLOCK_GIT = "https://github.com/Zagitta/gpu-unlock.git"
QWENGINE_ID = "qwengine"
QWENGINE_REPO = "satellitedown/qwengine"
SELECTABLE_ENGINES = ("llama.cpp", "ninfer-all", "strata", QWENGINE_ID)


def qwengine_mod():
    """stickllm_qwengine.py next to this file (None when the lib is absent)."""
    import importlib.util

    path = Path(os.environ.get("STICKLLM_QWENGINE_LIB", str(Path(__file__).with_name("stickllm_qwengine.py"))))
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("stickllm_qwengine", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

# stickllm-experimental-engine writes here: <root>/<engine>/<tag>/stickllm-download.json
ENGINES_ROOT = Path(
    os.environ.get(
        "STICKLLM_EXPERIMENTAL_ENGINES",
        "/var/lib/stickllm/experimental/engines",
    )
)
# Path to active-engine.json only. Do NOT use STICKLLM_ACTIVE_ENGINE here —
# that name is the engine *id* written into active-engine.env for systemd
# (ninfer-all / strata / llama.cpp). Colliding the two made EnvironmentFile=
# set the path to "ninfer-all", so serve fell back to llama.cpp and exited.
ACTIVE_ENGINE_PATH = Path(
    os.environ.get(
        "STICKLLM_ACTIVE_ENGINE_FILE",
        "/var/lib/stickllm/experimental/active-engine.json",
    )
)
# Fallback only when StickLLM models dir is unavailable. Prefer the same
# vault/DATA models folder as GGUF (set at Set default / download time).
NINFER_MODELS_DIR = Path(
    os.environ.get(
        "STICKLLM_NINFER_MODELS",
        "/mnt/stickllm-data/models",
    )
)
# Legacy lab path — still scanned so already-downloaded .ninfer files show up.
NINFER_MODELS_DIR_LEGACY = Path("/mnt/stickllm-data/experimental/ninfer-models")
# Official NInfer-all download-model.sh / run.sh profile ids (not GGUF).
# Product tune presets go to 128K; NInfer --max-context/--kv-capacity follow
# Models → Context (floor 32K). Rows must expose ctx_max or the UI slider
# min=max=32768 and cannot move (ISS-072).
NINFER_CTX_MAX_DEFAULT = 131072
NINFER_MODEL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "qwen38-27b",
        "name": "Qwen3.8 27B (NInfer)",
        "approx_size_gb": 19.0,
        "ctx_max": NINFER_CTX_MAX_DEFAULT,
        "note": (
            "Official NInfer-all DFlash2 profile (~19 GiB .ninfer). "
            "OpenAI-compatible on :8080 after Experimental Set default → NInfer. "
            "Includes vision in the pack (no separate mmproj). "
            "Needs a large GPU (24 GB class comfortable). Context floor 32K; product presets up to 128K."
        ),
    },
    {
        "id": "qwen36-27b",
        "name": "Qwen3.6 27B (NInfer)",
        # Lab measured on-disk ``qwen3_6_27b.ninfer`` = 17495538688 (~16.3 GiB).
        "approx_size_gb": 16.3,
        "ctx_max": NINFER_CTX_MAX_DEFAULT,
        "note": (
            "Official NInfer profile (~16 GiB pack; size varies). "
            "Lab RTX 3090 (24 GB): Load at 96K ≈ 22.5 GB VRAM; 32K/64K should fit; 128K often VRAM-fails. "
            "Set default to NInfer, Download, then Load. Not a llama.cpp GGUF."
        ),
    },
    {
        "id": "qwen36-35b-a3b",
        "name": "Qwen3.6 35B-A3B (NInfer)",
        "approx_size_gb": 22.0,
        "ctx_max": NINFER_CTX_MAX_DEFAULT,
        "note": (
            "Official NInfer MoE profile (~22 GiB). Active params are a fraction of total; "
            "still needs ample VRAM (24 GB+). Same NInfer Set default → Download → Load path."
        ),
    },
]
STRATA_DATA_DIR = Path(
    os.environ.get(
        "STICKLLM_STRATA_DATA",
        "/mnt/stickllm-data/experimental/strata",
    )
)
# Where Strata Control looks for CUDA/HIP engine packs (ISS-092 / SG1).
STRATA_COMPONENTS_DIR = Path(
    os.environ.get(
        "STRATA_COMPONENTS_DIR",
        os.environ.get(
            "STICKLLM_STRATA_COMPONENTS",
            "/root/.local/share/strata/components",
        ),
    )
)
# Strata CUDA 13 engine needs NVIDIA driver ≥ 580.65; older sticks use cuda12.
STRATA_CUDA13_MIN_DRIVER = (580, 65)
# Feed min_driver for cuda12 q4-lite / strata-engine packs (plain-words warning).
STRATA_CUDA12_MIN_DRIVER = (575, 51)
_STRATA_ENGINE_LIB_RE = re.compile(
    r"^(libcuda|libcudart|libcublas|libcublasLt|libnvrtc|libnvidia|"
    r"libamdhip|libhip|librocm|libmigraphx|libsycl|libOpenCL|"
    r"libggml|libstrata).*\.(so|dylib)(\.\d+)*$",
    re.I,
)
_STRATA_ENGINE_HELPERS = frozenset(
    {
        "BUILD.json",
        "SYSTEM-LIBS.txt",
        "NOTICE",
        "NOTICE.txt",
        "LICENSE",
        "LICENSE.txt",
        "README",
        "README.txt",
    }
)
_STRATA_ENGINE_BIN_SKIP_SUFFIXES = (
    ".tar.gz",
    ".tgz",
    ".tar.xz",
    ".zip",
    ".7z",
    ".appimage",
    ".sig",
    ".json",
    ".txt",
    ".md",
    ".sha256",
    ".part",
    ".tmp",
)


def _is_strata_engine_companion_bin(name: str) -> bool:
    """True for companion executables like strata-vision or strata-split-2-sm86."""
    if not name.startswith("strata-"):
        return False
    low = name.lower()
    if low.endswith(_STRATA_ENGINE_BIN_SKIP_SUFFIXES) or low.endswith("setup.exe"):
        return False
    return bool(re.fullmatch(r"strata-[a-z0-9._-]+(\.exe)?", name))
_PAYLOAD_SUFFIXES = (
    ".AppImage",
    ".tar.gz",
    ".tar.xz",
    ".7z",
    ".exe",
    ".zip",
)


def github_archive_urls(git_url: str) -> list[str]:
    """HTTPS tarball URLs for a github.com *.git repo (main then master).

    StickLLM live images ship curl/tar but not always git. Unlock helpers
    fall back to these archives when `git` is missing or clone fails.
    """
    url = (git_url or "").strip().rstrip("/")
    if url.endswith(".git"):
        url = url[:-4]
    if "github.com/" not in url:
        return []
    # Accept https://github.com/owner/repo[/...]
    try:
        path = url.split("github.com/", 1)[1]
    except IndexError:
        return []
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return []
    owner, repo = parts[0], parts[1]
    base = f"https://github.com/{owner}/{repo}/archive/refs/heads"
    return [f"{base}/main.tar.gz", f"{base}/master.tar.gz"]

NOV3_CONTEXT = (
    "StickLLM detects cards and offers opt-in downloads/unlocks only. "
    "Nothing installs until you press Continue."
)

CMP_WARNING = (
    "CMP 170HX has no video outputs. Unlock only restores full compute and real "
    "HBM size via a patched NVIDIA open driver. NVIDIA does not support this. A "
    "driver or kernel update can break it. StickLLM will not flash VBIOS or burn "
    "fuses. Cancel leaves this card locked."
)

RTX3090_WARNING = (
    "RTX 3090 unlock (gpu-unlock 2.0) restores full FP16/BF16/TF32 tensor issue "
    "rate. It does not add VRAM. Effect is reapplied at boot via initramfs. "
    "Cancel leaves this card capped."
)


def _norm_pci(pid: str) -> str:
    return (pid or "").strip().lower().replace("0x", "")


def classify_nvidia_card(
    pci_id: str,
    *,
    subsystem_id: str = "",
    memory_total_mib: int | None = None,
    bus: str = "",
    name: str = "",
    index: int | None = None,
) -> dict[str, Any]:
    """Classify one NVIDIA function for Experimental offers / unlocks."""
    pid = _norm_pci(pci_id)
    sub = _norm_pci(subsystem_id)
    mem = int(memory_total_mib) if memory_total_mib is not None else None
    base: dict[str, Any] = {
        "bus": bus or "",
        "pci_id": pid,
        "subsystem_id": sub,
        "name": name or "",
        "index": index,
        "memory_total_mib": mem,
        "kind": "other_nvidia",
        "unlock_path": None,
        "unlock_in_scope": False,
        "likely_unlocked": False,
        "skip_reason": "",
        "label": name or pid or "NVIDIA GPU",
    }

    if pid == PCI_CMP_170HX_8GB:
        base.update(
            kind="cmp_170hx",
            sku="8gb",
            unlock_path="cmpunlocker",
            unlock_in_scope=True,
            label="CMP 170HX 8GB",
            expected_unlocked_mib=UNLOCKED_CMP_8GB_MIB,
        )
        if sub == SUBSYS_CMP_32GB:
            base["unlock_in_scope"] = False
            base["skip_reason"] = f"unsupported 32 GB subsystem {sub}"
            base["label"] = "CMP 170HX 32GB (unsupported)"
        elif mem is not None and mem >= UNLOCKED_CMP_8GB_MIB * 0.9:
            base["likely_unlocked"] = True
        return base

    if pid == PCI_CMP_170HX_10GB:
        base.update(
            kind="cmp_170hx",
            sku="10gb",
            unlock_path="cmpunlocker",
            unlock_in_scope=True,
            label="CMP 170HX 10GB",
            expected_unlocked_mib=UNLOCKED_CMP_10GB_MIB,
        )
        if mem is not None and mem >= UNLOCKED_CMP_10GB_MIB * 0.9:
            base["likely_unlocked"] = True
        return base

    if pid == PCI_RTX_3090:
        base.update(
            kind="rtx_3090",
            unlock_path="gpu_unlock",
            unlock_in_scope=True,
            label="RTX 3090",
        )
        return base

    if pid == PCI_RTX_3090_TI:
        base.update(
            kind="rtx_3090_ti",
            unlock_path="gpu_unlock",
            unlock_in_scope=False,
            skip_reason="RTX 3090 Ti (10de:2203) out of requested scope",
            label="RTX 3090 Ti",
        )
        return base

    return base


def classify_inventory(rows: list[dict] | None) -> list[dict[str, Any]]:
    """Classify nvidia_gpu_rows-style dicts (needs pci_id when possible)."""
    out: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        vendor = str(row.get("vendor") or "").lower()
        pid = _norm_pci(str(row.get("pci_id") or ""))
        name = str(row.get("name") or "")
        name_l = name.lower()
        if vendor and vendor not in ("nvidia", "10de") and not pid.startswith("10de:"):
            continue
        if not pid:
            # Name fallback when sysfs pci_id is missing (still NVIDIA-looking).
            if "3090 ti" in name_l:
                pid = PCI_RTX_3090_TI
            elif "rtx 3090" in name_l or "geforce rtx 3090" in name_l:
                pid = PCI_RTX_3090
            elif "cmp 170" in name_l or "cmp170" in name_l:
                mem = row.get("memory_total_mib") or row.get("total_mib")
                try:
                    mem_i = int(mem) if mem is not None else None
                except (TypeError, ValueError):
                    mem_i = None
                pid = PCI_CMP_170HX_10GB if mem_i and mem_i >= 9000 else PCI_CMP_170HX_8GB
            elif "nvidia" not in name_l and "geforce" not in name_l and "cmp" not in name_l:
                continue
        out.append(
            classify_nvidia_card(
                pid,
                subsystem_id=str(row.get("subsystem_id") or row.get("subsystem") or ""),
                memory_total_mib=row.get("memory_total_mib") or row.get("total_mib"),
                bus=str(row.get("bus") or ""),
                name=name,
                index=row.get("index"),
            )
        )
    return out


def unlock_report_line(card: dict[str, Any], status: str, reason: str = "") -> str:
    """One-line UI/log report per handoff §7."""
    label = card.get("label") or card.get("name") or "NVIDIA GPU"
    pid = card.get("pci_id") or ""
    bus = card.get("bus") or ""
    where = f" ({pid})" if pid else ""
    at = f" at {bus}" if bus else ""
    tail = f" ({reason})" if reason else ""
    return f"Found: {label}{where}{at} -> Unlock: {status}{tail}"


def debian_major(os_release: str = "") -> int | None:
    """Parse VERSION_ID major from /etc/os-release text, or None."""
    for line in (os_release or "").splitlines():
        if line.startswith("VERSION_ID="):
            raw = line.split("=", 1)[1].strip().strip('"').strip("'")
            try:
                return int(raw.split(".")[0])
            except ValueError:
                return None
    return None


def engine_offers(
    cards: list[dict[str, Any]],
    *,
    debian_major_version: int | None = None,
    platform: str = "linux",
) -> list[dict[str, Any]]:
    """Return download *offers* only — never auto-fetch.

    Rules (handoff §4): offer Strata / NInfer-all for RTX 3090; for CMP only
    when likely unlocked (or UI shows separate unlock-first warning).
    NInfer Linux is gated on debian_major_version == 13 (not shown as scare copy).
    Windows builds are catalogued for host use.
    """
    offers: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    plat = (platform or "linux").lower()

    def add(engine: str, card: dict[str, Any], note: str = "", blocked: str = "", **extra: Any) -> None:
        key = (engine, card.get("bus") or card.get("pci_id") or card.get("label") or "")
        if key in seen:
            return
        seen.add(key)
        row = {
            "engine": engine,
            "card_label": card.get("label") or "",
            "card_bus": card.get("bus") or "",
            "card_pci_id": card.get("pci_id") or "",
            "platform": plat,
            "note": note,
            "blocked": blocked,
            "auto_install": False,
        }
        row.update(extra)
        offers.append(row)

    for card in cards:
        kind = card.get("kind")
        unlocked = bool(card.get("likely_unlocked"))
        if kind == "rtx_3090":
            if plat == "windows":
                add(
                    "strata",
                    card,
                    note="Windows setup.exe + matching CUDA engine (Confirm before download)",
                    assets_hint="windows-x64-setup + windows cuda engine",
                )
                add(
                    "ninfer-all",
                    card,
                    note="Windows .7z community build (Confirm before download)",
                    assets_hint="windows-x64 cuda archive",
                )
            else:
                add(
                    "strata",
                    card,
                    note="Linux AppImage + matching CUDA engine (Confirm before download)",
                    assets_hint="linux AppImage + linux cuda engine",
                )
                if debian_major_version != 13:
                    add(
                        "ninfer-all",
                        card,
                        blocked="NInfer-all not available on this OS version",
                    )
                else:
                    add(
                        "ninfer-all",
                        card,
                        note="Linux x64 community build (Confirm before download)",
                        assets_hint="linux-x64 cuda archive + SHA256SUMS",
                    )
            continue

        if kind == "cmp_170hx":
            if not unlocked:
                add(
                    "strata",
                    card,
                    blocked="CMP still locked — unlock first (or community evidence is on unlocked 40/64 GB cards)",
                )
                add(
                    "ninfer-all",
                    card,
                    blocked="CMP still locked — do not offer as a 40/64 GB card",
                )
                continue
            if plat == "windows":
                add(
                    "strata",
                    card,
                    note="Community evidence on unlocked CMP (sm_80); Confirm before download",
                    assets_hint="windows-x64-setup + windows cuda engine",
                )
                add(
                    "ninfer-all",
                    card,
                    note="Windows build; prefer unlocked 40/64 GB CMP",
                    assets_hint="windows-x64 cuda archive",
                )
            else:
                add(
                    "strata",
                    card,
                    note="Community evidence on unlocked CMP (sm_80); Confirm before download",
                    assets_hint="linux AppImage + linux cuda engine",
                )
                if debian_major_version != 13:
                    add(
                        "ninfer-all",
                        card,
                        blocked="NInfer-all not available on this OS version",
                    )
                else:
                    add(
                        "ninfer-all",
                        card,
                        note="Prefer official NInfer-all sm_80; Confirm before download",
                        assets_hint="linux-x64 cuda archive + SHA256SUMS",
                    )

    return offers


def cmp_driver_ok(driver_version: str) -> tuple[bool, str]:
    ver = (driver_version or "").strip()
    if not ver:
        return False, "driver version unknown"
    if any(ver.startswith(bad) for bad in CMP_DRIVER_REFUSE):
        return False, f"refused driver {ver} (known-bad; do not use 615.78.08)"
    if any(ver.startswith(ok) for ok in CMP_DRIVER_ALLOWLIST):
        return True, ""
    return False, f"driver {ver} not on cmpunlocker allowlist (prefer {CMP_DRIVER_PREFERRED})"


def unlock_preflight(
    card: dict[str, Any],
    *,
    driver_version: str = "",
    secure_boot: bool | None = None,
    nvidia_open: bool | None = None,
    already_applied: bool = False,
) -> dict[str, Any]:
    """Gate unlock apply. Never patches — caller runs helper after Continue."""
    out: dict[str, Any] = {
        "ok": False,
        "path": card.get("unlock_path"),
        "card_bus": card.get("bus") or "",
        "card_label": card.get("label") or "",
        "reason": "",
        "already_applied": already_applied,
        "warning": "",
    }
    if not card.get("unlock_in_scope"):
        out["reason"] = card.get("skip_reason") or "not in unlock scope"
        return out
    if already_applied:
        out["ok"] = True
        out["reason"] = "already active"
        return out
    if secure_boot is True:
        out["reason"] = "Secure Boot enabled"
        return out
    path = card.get("unlock_path")
    if path == "cmpunlocker":
        out["warning"] = CMP_WARNING
        if nvidia_open is False:
            out["reason"] = "nvidia-open required (proprietary driver present)"
            return out
        ok, reason = cmp_driver_ok(driver_version)
        if not ok:
            out["reason"] = reason
            return out
        out["ok"] = True
        return out
    if path == "gpu_unlock":
        out["warning"] = RTX3090_WARNING
        out["ok"] = True
        return out
    out["reason"] = "no unlock path"
    return out


def _asset_map(release: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for a in release.get("assets") or []:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "")
        if not name:
            continue
        out[name] = {
            "name": name,
            "url": str(a.get("browser_download_url") or a.get("url") or ""),
            "size": int(a.get("size") or 0),
            "digest": str(a.get("digest") or ""),
        }
    return out


def _pick_named(assets: dict[str, dict[str, Any]], *needles: str) -> dict[str, Any] | None:
    """Pick first asset whose name contains all needles (case-insensitive)."""
    want = [n.lower() for n in needles if n]
    for name, meta in sorted(assets.items()):
        low = name.lower()
        if all(n in low for n in want):
            return dict(meta)
    return None


def _pick_sha_file(assets: dict[str, dict[str, Any]], prefix_hint: str = "") -> dict[str, Any] | None:
    """Pick a SHA256SUMS asset. Prefer the longest hint match (family stem over cuda token)."""
    hint = (prefix_hint or "").lower().strip()
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for name, meta in assets.items():
        low = name.lower()
        if "sha256" not in low:
            continue
        if hint and hint not in low:
            continue
        # Prefer exact family matches (longer hint overlap) over broad cuda12.9 hits
        # that also match the dual 12.9-13.4 checksum file.
        score = len(hint) if hint else 0
        if hint and "12.9-13.4" in low and "12.9-13.4" not in hint:
            score -= 100
        scored.append((score, name, meta))
    if scored:
        scored.sort(key=lambda t: (-t[0], t[1]))
        return dict(scored[0][2])
    # Fallback: any SHA256SUMS*
    for name, meta in sorted(assets.items()):
        if name.upper().startswith("SHA256") or "SHA256SUMS" in name.upper():
            return dict(meta)
    return None


def archive_family_stem(name: str) -> str:
    """Strip multipart suffix (.tar.gz.001 / .7z.002) for SHA family matching."""
    n = (name or "").strip()
    n = re.sub(r"\.(tar\.gz|7z)\.\d{3}$", "", n, flags=re.I)
    n = re.sub(r"\.(tar\.gz|7z)$", "", n, flags=re.I)
    return n


def _pick_strata_cuda_engine(
    assets: dict[str, dict[str, Any]],
    *,
    platform: str,
    cuda_key: str,
) -> dict[str, Any] | None:
    """Pick the CUDA engine pack (legacy strata-engine-* or newer strata-q4-lite-*).

    Niko1221/Strata v0.2.28+ ships ``strata-q4-lite-*-linux-x86_64-cuda-cuda12.tar.gz``
    (no ``strata-engine`` substring). Older releases used ``strata-engine-*``.
    """
    plat = (platform or "linux").lower()
    os_needles = (
        ("windows", "windows")
        if plat == "windows"
        else ("linux-x86_64", "linux")
    )
    # Prefer exact cuda-cuda12 / cuda-cuda13 token to avoid hip packs.
    cuda_token = f"cuda-{cuda_key}" if not cuda_key.startswith("cuda-") else cuda_key
    cuda_alt = cuda_key  # also match ...-cuda12.tar.gz without the extra "cuda-"
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for name, meta in assets.items():
        low = name.lower()
        if low.endswith(".sig") or "sha256" in low:
            continue
        if not low.endswith((".tar.gz", ".tgz", ".zip")):
            continue
        if "hip" in low or "metal" in low or "rdna" in low or "halo" in low:
            continue
        if not any(n in low for n in os_needles):
            continue
        if cuda_token not in low and not (
            cuda_alt in low and "cuda" in low and "hip" not in low
        ):
            continue
        score = 0
        if "strata-engine" in low:
            score += 30
        if "strata-q4-lite" in low or "q4-lite" in low:
            score += 40  # current release naming
        if "inkling" in low or "shape" in low:
            score -= 50  # shape engines are separate downloads
        if cuda_token in low:
            score += 20
        scored.append((score, name, meta))
    if not scored:
        # Fall back to older _pick_named patterns.
        if plat == "windows":
            return _pick_named(assets, "strata-engine", "windows", cuda_key) or _pick_named(
                assets, "q4-lite", "windows", cuda_key
            )
        return _pick_named(assets, "strata-engine", "linux-x86_64", cuda_key) or _pick_named(
            assets, "q4-lite", "linux-x86_64", cuda_key
        )
    scored.sort(key=lambda t: (-t[0], t[1]))
    return dict(scored[0][2])


def strata_driver_plain_words(
    driver_version: str = "",
    *,
    cuda: str = "cuda12",
    min_driver: str | tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Compare installed NVIDIA driver to the pack minimum; speak in plain words."""
    cuda_key = "cuda13" if "13" in (cuda or "") else "cuda12"
    if min_driver is None:
        want = STRATA_CUDA13_MIN_DRIVER if cuda_key == "cuda13" else STRATA_CUDA12_MIN_DRIVER
    elif isinstance(min_driver, str):
        parsed = parse_driver_tuple(min_driver)
        want = parsed or (
            STRATA_CUDA13_MIN_DRIVER if cuda_key == "cuda13" else STRATA_CUDA12_MIN_DRIVER
        )
    else:
        want = tuple(min_driver)
    have = parse_driver_tuple(driver_version)
    want_s = ".".join(str(x) for x in want)
    have_s = (driver_version or "").strip() or "unknown"
    if have is None:
        return {
            "ok": False,
            "cuda": cuda_key,
            "min_driver": want_s,
            "installed_driver": have_s,
            "message": (
                f"This Strata CUDA pack needs NVIDIA driver {want_s} or newer. "
                f"StickLLM could not read the installed driver."
            ),
        }
    if have >= want:
        return {
            "ok": True,
            "cuda": cuda_key,
            "min_driver": want_s,
            "installed_driver": have_s,
            "message": (
                f"NVIDIA driver {have_s} meets the Strata {cuda_key} pack minimum ({want_s})."
            ),
        }
    return {
        "ok": False,
        "cuda": cuda_key,
        "min_driver": want_s,
        "installed_driver": have_s,
        "message": (
            f"This Strata CUDA pack needs NVIDIA driver {want_s} or newer. "
            f"This machine has {have_s}, which is too old — "
            f"upgrade the host NVIDIA driver before Set default, or the engine will fail to load."
        ),
    }


def select_strata_assets(
    release: dict[str, Any],
    *,
    platform: str = "linux",
    cuda: str = "cuda13",
    driver_version: str = "",
) -> dict[str, Any]:
    """Choose Strata AppImage/setup + CUDA engine (+ SHA256SUMS) from a release JSON."""
    assets = _asset_map(release)
    non_sig = {k: v for k, v in assets.items() if not k.lower().endswith(".sig")}
    plat = (platform or "linux").lower()
    cuda_key = "cuda13" if "13" in (cuda or "cuda13") else "cuda12"
    picked: list[dict[str, Any]] = []
    blocked = ""
    if plat == "windows":
        setup = _pick_named(non_sig, "windows", "setup.exe")
        engine = _pick_strata_cuda_engine(non_sig, platform="windows", cuda_key=cuda_key)
        if setup:
            picked.append(setup)
        if engine:
            picked.append({**engine, "role": "engine"})
        if not setup:
            blocked = "Strata Windows setup.exe not found in release"
        elif not engine:
            blocked = "Strata CUDA engine pack not found in release (expected strata-q4-lite or strata-engine)"
    else:
        app = _pick_named(non_sig, "appimage")
        if not app:
            app = _pick_named(non_sig, "linux-x86_64.AppImage".lower())
        # Prefer exact AppImage name pattern
        for name, meta in non_sig.items():
            if name.endswith(".AppImage") and "linux" in name.lower() and "aarch64" not in name.lower():
                app = meta
                break
        engine = _pick_strata_cuda_engine(non_sig, platform="linux", cuda_key=cuda_key)
        if app:
            picked.append(app)
        if engine:
            picked.append({**engine, "role": "engine"})
        if not app:
            blocked = "Strata Linux AppImage not found in release"
        elif not engine:
            blocked = (
                "Strata CUDA engine pack not found in release "
                "(expected strata-q4-lite-*-cuda-cuda12/13 or strata-engine-*)"
            )
    sha = _pick_sha_file(assets)
    if sha:
        picked.append({**sha, "role": "checksums"})
    for p in picked:
        p.setdefault("role", "payload")
    driver_check = strata_driver_plain_words(driver_version, cuda=cuda_key)
    return {
        "engine": "strata",
        "tag": release.get("tag_name") or release.get("name") or "",
        "platform": plat,
        "cuda": cuda_key,
        "assets": picked,
        "blocked": blocked,
        "repo": STRATA_REPO,
        "release_url": release.get("html_url") or "",
        "driver_check": driver_check,
        "driver_warning": "" if driver_check.get("ok") else str(driver_check.get("message") or ""),
        "min_driver": driver_check.get("min_driver") or "",
    }


def select_ninfer_assets(
    release: dict[str, Any],
    *,
    platform: str = "linux",
    cuda: str = "cuda12.9",
    debian_major_version: int | None = 13,
) -> dict[str, Any]:
    """Choose NInfer-all multi-part archive + SHA256SUMS for platform/CUDA."""
    assets = _asset_map(release)
    plat = (platform or "linux").lower()
    blocked = ""
    if plat == "linux" and debian_major_version is not None and debian_major_version != 13:
        return {
            "engine": "ninfer-all",
            "tag": release.get("tag_name") or "",
            "platform": plat,
            "cuda": cuda,
            "assets": [],
            "blocked": "NInfer-all not available on this OS version",
            "repo": NINFER_REPO,
            "release_url": release.get("html_url") or "",
        }

    # Prefer single-CUDA package (smaller) over dual 12.9-13.4 when possible.
    cuda_token = "cuda12.9" if "12" in (cuda or "cuda12.9") and "13.4" not in (cuda or "") else "cuda13.4"
    if cuda in ("cuda12.9", "12", "12.9"):
        cuda_token = "cuda12.9"
    elif cuda in ("cuda13.4", "13", "13.4", "cuda13"):
        cuda_token = "cuda13.4"
    else:
        cuda_token = "cuda12.9"

    os_token = "windows-x64" if plat == "windows" else "linux-x64"
    ext = ".7z." if plat == "windows" else ".tar.gz."
    parts: list[dict[str, Any]] = []
    # Prefer sm-inclusive single-cuda archives (not the dual 12.9-13.4 mega pack).
    candidates = []
    for name, meta in assets.items():
        low = name.lower()
        if os_token not in low:
            continue
        if cuda_token not in low:
            continue
        if "12.9-13.4" in low:
            continue
        if ext.strip(".") not in low and not any(low.endswith(f".{i:03d}") for i in range(1, 20)):
            # multipart: name.tar.gz.001
            if ext not in low:
                continue
        candidates.append(meta)
    if not candidates:
        # Fall back to dual pack
        for name, meta in assets.items():
            low = name.lower()
            if os_token in low and "12.9-13.4" in low:
                candidates.append(meta)
        if candidates:
            cuda_token = "cuda12.9-13.4"
    # Only multipart payload pieces (not SHA files)
    for meta in sorted(candidates, key=lambda m: m["name"]):
        n = meta["name"]
        if "SHA256" in n.upper():
            continue
        if re.search(r"\.(tar\.gz|7z)\.\d{3}$", n, re.I) or n.lower().endswith((".tar.gz", ".7z")):
            parts.append({**meta, "role": "payload"})
    if not parts:
        blocked = f"NInfer-all {os_token} {cuda_token} assets not found in release"
    # Match SHA256SUMS to the same archive family as the payload (sm70… vs dual 12.9-13.4).
    sha = None
    if parts:
        family = archive_family_stem(parts[0]["name"])
        if family:
            sha = _pick_sha_file(assets, prefix_hint=family)
    if not sha:
        sha = _pick_sha_file(assets, prefix_hint=f"ninfer-{os_token}-{cuda_token}")
    if not sha:
        sha = _pick_sha_file(assets, prefix_hint=f"ninfer-{os_token}")
    if sha:
        parts.append({**sha, "role": "checksums"})
    return {
        "engine": "ninfer-all",
        "tag": release.get("tag_name") or "",
        "platform": plat,
        "cuda": cuda_token,
        "assets": parts,
        "blocked": blocked,
        "repo": NINFER_REPO,
        "release_url": release.get("html_url") or "",
    }


def parse_driver_tuple(driver_version: str) -> tuple[int, ...] | None:
    """Parse '550.163.01' → (550, 163, 1)."""
    ver = (driver_version or "").strip().split()[0] if driver_version else ""
    if not ver:
        return None
    parts: list[int] = []
    for p in ver.split("."):
        if not p.isdigit():
            break
        parts.append(int(p))
    return tuple(parts) if parts else None


def strata_cuda_for_driver(driver_version: str = "") -> str:
    """Pick Strata CUDA engine pack for the installed NVIDIA driver."""
    tup = parse_driver_tuple(driver_version)
    if tup is None:
        return "cuda12"
    if tup >= STRATA_CUDA13_MIN_DRIVER:
        return "cuda13"
    return "cuda12"


def plan_engine_download(
    engine: str,
    release: dict[str, Any],
    *,
    platform: str = "linux",
    cuda: str = "",
    debian_major_version: int | None = 13,
    driver_version: str = "",
    backends: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    eng = (engine or "").strip().lower()
    if eng in ("strata",):
        return select_strata_assets(
            release,
            platform=platform,
            cuda=cuda or strata_cuda_for_driver(driver_version),
            driver_version=driver_version,
        )
    if eng in ("ninfer-all", "ninfer", "ninfer_all"):
        return select_ninfer_assets(
            release,
            platform=platform,
            cuda=cuda or "cuda12.9",
            debian_major_version=debian_major_version,
        )
    if eng in ("llama.cpp", "llama", "llamacpp", "llama-cpp"):
        return select_llama_cpp_assets(
            release,
            platform=platform,
            backends=backends or ("cuda",),
            driver_version=driver_version,
        )
    return {
        "engine": eng,
        "assets": [],
        "blocked": f"unknown engine {eng}",
        "tag": "",
        "platform": platform,
    }


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse `hash  filename` lines (GNU coreutils / GitHub release style)."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if not m:
            continue
        out[m.group(2).strip().lstrip("*").split("/")[-1]] = m.group(1).lower()
    return out


def file_sha256(path: str, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def fetch_github_latest(api_url: str, *, timeout: float = 45.0) -> dict[str, Any]:
    """Fetch GitHub releases/latest JSON. No assets downloaded."""
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "StickLLM-Experimental/0.8.2",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("unexpected GitHub release payload")
    return data


def engine_api_for(engine: str) -> str:
    eng = (engine or "").strip().lower()
    if eng == "strata":
        return STRATA_API
    if eng in ("ninfer-all", "ninfer", "ninfer_all"):
        return NINFER_API
    if eng in ("llama.cpp", "llama", "llamacpp", "llama-cpp"):
        return LLAMA_CPP_API
    raise ValueError(f"unknown engine {engine}")


def _looks_like_payload(name: str) -> bool:
    n = (name or "").lower()
    if n.endswith(".part") or n.endswith(".tmp"):
        return False
    if "sha256" in n or n.startswith("sha256sums"):
        return False
    if n == "stickllm-download.json":
        return False
    if any(n.endswith(suf.lower()) for suf in _PAYLOAD_SUFFIXES):
        return True
    # Multi-part archives: foo.tar.gz.001 / foo.7z.002
    if re.search(r"\.(tar\.gz|tar\.xz|7z|zip)\.\d{3}$", n):
        return True
    return False


def scan_installed_engines(root: str | Path | None = None) -> dict[str, Any]:
    """Detect engines already on disk under ENGINES_ROOT.

    A tag dir counts as installed when stickllm-download.json says done/ok, or
    when verified payload parts are present (so reboot without /run progress
    still shows Installed).
    """
    base = Path(root) if root else ENGINES_ROOT
    out: dict[str, Any] = {}
    if not base.is_dir():
        return out
    try:
        eng_dirs = sorted(p for p in base.iterdir() if p.is_dir())
    except OSError:
        return out
    for eng_dir in eng_dirs:
        engine = eng_dir.name
        if engine == "llama.cpp":
            continue
        candidates: list[dict[str, Any]] = []
        try:
            tag_dirs = [p for p in eng_dir.iterdir() if p.is_dir()]
        except OSError:
            continue
        for tag_dir in tag_dirs:
            marker = tag_dir / "stickllm-download.json"
            meta: dict[str, Any] = {}
            if marker.is_file():
                try:
                    raw = json.loads(marker.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        meta = raw
                except (OSError, ValueError):
                    meta = {}
            payloads: list[dict[str, Any]] = []
            bytes_total = 0
            try:
                for f in tag_dir.iterdir():
                    if not f.is_file() or not _looks_like_payload(f.name):
                        continue
                    try:
                        sz = int(f.stat().st_size)
                    except OSError:
                        sz = 0
                    bytes_total += sz
                    payloads.append({"name": f.name, "path": str(f), "size": sz})
            except OSError:
                payloads = []
            marker_ok = bool(meta.get("ok")) or str(meta.get("state") or "") == "done"
            has_payload = bytes_total >= 1024 * 1024 and bool(payloads)
            if not (marker_ok or has_payload):
                continue
            try:
                mtime = int(tag_dir.stat().st_mtime)
            except OSError:
                mtime = 0
            candidates.append(
                {
                    "engine": engine,
                    "installed": True,
                    "tag": str(meta.get("tag") or tag_dir.name),
                    "dest": str(meta.get("dest") or tag_dir),
                    "bytes": int(meta.get("bytes_done") or meta.get("bytes_total") or bytes_total),
                    "files": payloads,
                    "marker": str(marker) if marker.is_file() else "",
                    "mtime": mtime,
                    "default": False,
                    "active": False,
                    "usable": False,
                    "note": (
                        "Downloaded and verified on disk — not StickLLM default "
                        "(chat still uses llama.cpp)."
                    ),
                }
            )
        if not candidates:
            continue
        candidates.sort(key=lambda r: (int(r.get("mtime") or 0), str(r.get("tag") or "")), reverse=True)
        out[engine] = candidates[0]
    return out


def normalize_engine_id(engine: str) -> str:
    eng = (engine or "").strip().lower()
    if eng in ("ninfer", "ninfer_all"):
        return "ninfer-all"
    if eng in ("llama", "llamacpp", "llama-cpp"):
        return "llama.cpp"
    return eng


def read_active_engine(path: str | Path | None = None) -> dict[str, Any]:
    """Persisted StickLLM default engine (llama.cpp | ninfer-all | strata)."""
    p = Path(path) if path else ACTIVE_ENGINE_PATH
    default = {
        "engine": "llama.cpp",
        "tag": "",
        "dest": "",
        "root": "",
        "updated": 0,
    }
    if not p.is_file():
        return dict(default)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(default)
    if not isinstance(raw, dict):
        return dict(default)
    eng = normalize_engine_id(str(raw.get("engine") or "llama.cpp"))
    if eng not in SELECTABLE_ENGINES:
        eng = "llama.cpp"
    return {
        "engine": eng,
        "tag": str(raw.get("tag") or ""),
        "dest": str(raw.get("dest") or ""),
        "root": str(raw.get("root") or ""),
        "card_bus": str(raw.get("card_bus") or ""),
        "model_dir": str(raw.get("model_dir") or ""),
        "model_key": str(raw.get("model_key") or ""),
        "model_path": str(raw.get("model_path") or ""),
        "max_context": int(raw.get("max_context") or 0),
        "note": str(raw.get("note") or ""),
        "updated": int(raw.get("updated") or 0),
    }


def ninfer_model_dirs(primary: str | Path | None = None) -> list[Path]:
    """Search order for .ninfer artifacts (shared models dir first)."""
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path | None) -> None:
        if p is None:
            return
        key = str(p)
        if key in seen:
            return
        seen.add(key)
        out.append(p)

    if primary:
        add(Path(primary))
    add(NINFER_MODELS_DIR)
    add(NINFER_MODELS_DIR_LEGACY)
    # ISS-070: download may finish in tmpfs before USB persist completes.
    add(Path("/dev/shm/stickllm-model-stage"))
    add(Path("/tmp/stickllm/model-stage"))
    return out


def find_ninfer_artifact(model_id: str, model_dir: str | Path | None = None) -> Path | None:
    """Locate a downloaded .ninfer for a profile id or HF file id."""
    raw = (model_id or "").strip()
    if not raw:
        return None
    mid = raw.lower()
    # hf:org__repo:file.ninfer → match by basename / stem
    base_name = ""
    if mid.startswith("hf:") and ":" in mid[3:]:
        base_name = mid.rsplit(":", 1)[-1]
    elif mid.endswith(".ninfer"):
        base_name = Path(mid).name.lower()
    stem_hint = Path(base_name).stem.lower() if base_name else mid
    if stem_hint.endswith(".ninfer"):
        stem_hint = stem_hint[: -len(".ninfer")]
    compact = stem_hint.replace("-", "").replace("_", "").replace(".", "")
    alts = {
        mid,
        stem_hint,
        stem_hint.replace("-", "_"),
        stem_hint.replace("_", "-"),
        # qwen38-27b ↔ qwen3_8_27b
        re.sub(r"qwen(\d)(\d+)", r"qwen\1_\2", stem_hint.replace("-", "_")),
    }
    if base_name:
        alts.add(base_name)
        alts.add(Path(base_name).name.lower())
    for root in ninfer_model_dirs(model_dir):
        if not root.is_dir():
            continue
        try:
            files = list(root.glob("*.ninfer"))
        except OSError:
            continue
        for f in files:
            stem = f.stem.lower()
            stem_c = stem.replace("-", "").replace("_", "").replace(".", "")
            fname = f.name.lower()
            if (
                fname in alts
                or stem in alts
                or stem_c == compact
                or (stem_hint and (stem_hint in stem or stem in stem_hint))
                or (compact and compact in stem_c)
            ):
                return f
    return None


def ninfer_catalog_rows(
    model_dir: str | Path | None = None,
    active_key: str = "",
    serving: bool = False,
) -> list[dict[str, Any]]:
    """Models-page rows when active engine is NInfer (not GGUF).

    ``active_key`` = selected profile. ``serving`` = :8080 /health ok — only
    then show Running (same as GGUF Load finishing).
    """
    rows: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for entry in NINFER_MODEL_CATALOG:
        mid = str(entry.get("id") or "")
        art = find_ninfer_artifact(mid, model_dir)
        installed = art is not None
        size_gb = float(entry.get("approx_size_gb") or 0)
        if art is not None:
            try:
                size_gb = round(art.stat().st_size / (1024**3), 2) or size_gb
            except OSError:
                pass
            seen_paths.add(str(art.resolve()) if art.exists() else str(art))
        selected = bool(active_key and active_key == mid)
        try:
            ctx_max = int(entry.get("ctx_max") or entry.get("max_context") or NINFER_CTX_MAX_DEFAULT)
        except (TypeError, ValueError):
            ctx_max = NINFER_CTX_MAX_DEFAULT
        if ctx_max < 32768:
            ctx_max = NINFER_CTX_MAX_DEFAULT
        rows.append(
            {
                "id": mid,
                "name": entry.get("name") or mid,
                "approx_size_gb": size_gb,
                "size_gb": size_gb,
                "installed": installed,
                "path": str(art) if art else "",
                "engine": "ninfer-all",
                "format": "ninfer",
                "quant": "ninfer",
                "ctx_max": ctx_max,
                "max_context": ctx_max,
                "recommended": mid == "qwen38-27b",
                "deletable": installed,
                "runnable": installed,
                "running": bool(selected and serving),
                "active": selected,
                "fits": True,
                "trust": "verified",
                "note": entry.get("note") or "",
                "source": "ninfer",
                "vision": True,  # Qwen3.8 NInfer artifact includes vision (no mmproj)
            }
        )
    # Also list any other .ninfer already on disk (HF downloads, manual copies).
    for root in ninfer_model_dirs(model_dir):
        if not root.is_dir():
            continue
        try:
            files = sorted(root.glob("*.ninfer"), key=lambda p: p.name.lower())
        except OSError:
            continue
        for art in files:
            try:
                key = str(art.resolve())
            except OSError:
                key = str(art)
            if key in seen_paths:
                continue
            seen_paths.add(key)
            try:
                size_gb = round(art.stat().st_size / (1024**3), 2)
            except OSError:
                size_gb = 0.0
            mid = art.stem
            selected = bool(
                active_key
                and (
                    active_key == mid
                    or active_key.lower().endswith(":" + art.name.lower())
                    or active_key.lower() == art.name.lower()
                )
            )
            rows.append(
                {
                    "id": mid,
                    "name": mid,
                    "approx_size_gb": size_gb,
                    "size_gb": size_gb,
                    "installed": True,
                    "path": str(art),
                    "engine": "ninfer-all",
                    "format": "ninfer",
                    "quant": "ninfer",
                    "ctx_max": NINFER_CTX_MAX_DEFAULT,
                    "max_context": NINFER_CTX_MAX_DEFAULT,
                    "recommended": False,
                    "deletable": True,
                    "runnable": True,
                    "running": bool(selected and serving),
                    "active": selected,
                    "fits": True,
                    "trust": "community",
                    "note": "Downloaded .ninfer on this stick",
                    "source": "disk",
                    "vision": "vl" in mid.lower() or "vision" in mid.lower() or "qwen3" in mid.lower(),
                    "file": art.name,
                }
            )
    return rows


def _stamp_experimental_host(root: Path | None = None) -> None:
    """Tag Experimental DATA with this computer so reboot keeps settings here only."""
    try:
        import importlib.util

        lib = Path("/usr/local/lib/stickllm_usb_settings.py")
        if not lib.is_file():
            return
        spec = importlib.util.spec_from_file_location("stickllm_usb_settings", lib)
        if spec is None or spec.loader is None:
            return
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mid = mod.machine_id()
        base = root or ACTIVE_ENGINE_PATH.parent
        base.mkdir(parents=True, exist_ok=True)
        host = {
            "machine_id": mid.get("id") or "",
            "machine_label": mid.get("label") or "this computer",
            "match": "same",
            "updated": int(time.time()),
        }
        hp = base / "host.json"
        tmp = hp.with_suffix(".tmp")
        tmp.write_text(json.dumps(host, indent=2) + "\n", encoding="utf-8")
        tmp.replace(hp)
    except Exception:
        return


def write_active_engine(doc: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else ACTIVE_ENGINE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    out = dict(doc or {})
    out["engine"] = normalize_engine_id(str(out.get("engine") or "llama.cpp"))
    out["updated"] = int(time.time())
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    _stamp_experimental_host(p.parent)
    # Env file for systemd EnvironmentFile=
    env_path = p.with_suffix(".env")
    model_key = str(out.get("model_key") or "").strip()
    try:
        max_ctx = int(out.get("max_context") or 0)
    except (TypeError, ValueError):
        max_ctx = 0
    if max_ctx < 32768:
        max_ctx = 32768
    lines = [
        f"STICKLLM_ACTIVE_ENGINE={out.get('engine') or 'llama.cpp'}",
        f"STICKLLM_ENGINE_ROOT={out.get('root') or ''}",
        f"STICKLLM_ENGINE_DEST={out.get('dest') or ''}",
        f"STICKLLM_ENGINE_TAG={out.get('tag') or ''}",
        f"STICKLLM_NINFER_MODEL={model_key}",
        f"NINFER_MODEL_DIR={out.get('model_dir') or NINFER_MODELS_DIR}",
        f"NINFER_HOST=127.0.0.1",
        f"NINFER_PORT=8080",
        f"NINFER_MAX_CONTEXT={max_ctx}",
        f"STICKLLM_NINFER_MAX_CONTEXT={max_ctx}",
        f"STICKLLM_CTX={max_ctx}",
        f"STICKLLM_LLAMA_HOST=127.0.0.1",
        f"STICKLLM_LLAMA_PORT=8080",
    ]
    env_tmp = env_path.with_suffix(".env.tmp")
    env_tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env_tmp.replace(env_path)
    # Gate stickllm-exp-engine.service (ConditionPathExists).
    enabled = p.parent / "exp-engine.enabled"
    # Gate stickllm-strata-openai.service — only when Strata is default.
    # Desktop Strata binds a private port (often 18500+) with an API key;
    # the OpenAI bridge publishes that on StickLLM :8080 for Agent Zero.
    strata_bridge = p.parent / "strata-openai.enabled"
    if out["engine"] in ("ninfer-all", "strata", QWENGINE_ID):
        enabled.write_text(out["engine"] + "\n", encoding="utf-8")
    elif enabled.exists():
        try:
            enabled.unlink()
        except OSError:
            pass
    if out["engine"] == "strata":
        strata_bridge.write_text("strata\n", encoding="utf-8")
    elif strata_bridge.exists():
        try:
            strata_bridge.unlink()
        except OSError:
            pass
    return out


# Strata desktop (AppImage host) defaults model OpenAI to 18500+ and requires
# an API key. StickLLM Agent Zero + direct chat always dial 127.0.0.1:8080
# (then 172.30.0.1:8080 from the container). Discover the live instance here.
STRATA_NATIVE_INSTANCES_DIR = Path(
    os.environ.get(
        "STICKLLM_STRATA_NATIVE_INSTANCES",
        "/root/.strata/data/native-instances",
    )
)
STRATA_RUNTIME_DIR = Path(
    os.environ.get(
        "STICKLLM_STRATA_RUNTIME",
        "/root/.local/state/strata/runtime",
    )
)


def discover_strata_openai_candidates(
    *,
    instances_dir: str | Path | None = None,
    runtime_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return newest-first list of candidate Strata OpenAI endpoints.

    Prefers ``*.ready.json`` under the runtime dir, merged with API keys from
    native-instances JSON. Never logs API keys.
    """
    ready_dir = Path(runtime_dir) if runtime_dir else STRATA_RUNTIME_DIR
    inst_dir = Path(instances_dir) if instances_dir else STRATA_NATIVE_INSTANCES_DIR
    candidates: list[tuple[float, dict[str, Any]]] = []
    if ready_dir.is_dir():
        try:
            ready_files = list(ready_dir.glob("*.ready.json"))
        except OSError:
            ready_files = []
        for rf in ready_files:
            try:
                doc = json.loads(rf.read_text(encoding="utf-8"))
                mtime = rf.stat().st_mtime
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(doc, dict):
                continue
            state = str(doc.get("model_state") or doc.get("api_state") or "").strip().lower()
            if state and state not in ("ready", "loaded"):
                continue
            if not state and not (doc.get("bound_port") or doc.get("api_url")):
                continue
            port = 0
            try:
                port = int(doc.get("bound_port") or 0)
            except (TypeError, ValueError):
                port = 0
            host = str(doc.get("bound_host") or "127.0.0.1").strip() or "127.0.0.1"
            if not port:
                url = str(doc.get("api_url") or "").strip()
                if url.startswith("http://") or url.startswith("https://"):
                    try:
                        from urllib.parse import urlparse

                        u = urlparse(url)
                        host = u.hostname or host
                        port = int(u.port or 0)
                    except (TypeError, ValueError):
                        port = 0
            if not (1 <= port <= 65535):
                continue
            model = str(doc.get("model_id") or doc.get("model") or "").strip()
            candidates.append(
                (
                    mtime,
                    {
                        "host": host,
                        "port": port,
                        "model": model,
                        "api_key": "",
                        "source": str(rf),
                        "_mtime": mtime,
                    },
                )
            )
    by_port: dict[int, dict[str, Any]] = {}
    for _mt, row in sorted(candidates, key=lambda x: x[0], reverse=True):
        by_port.setdefault(int(row["port"]), row)
    if inst_dir.is_dir():
        try:
            inst_files = list(inst_dir.glob("*.json"))
        except OSError:
            inst_files = []
        for ip in inst_files:
            try:
                doc = json.loads(ip.read_text(encoding="utf-8"))
                mtime = ip.stat().st_mtime
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(doc, dict):
                continue
            try:
                port = int(doc.get("port") or 0)
            except (TypeError, ValueError):
                port = 0
            if not (1 <= port <= 65535):
                continue
            host = str(doc.get("host") or "127.0.0.1").strip() or "127.0.0.1"
            key = str(doc.get("api_key") or "").strip()
            model = str(doc.get("model_name") or doc.get("model_id") or "").strip()
            aliases = doc.get("aliases")
            if not model and isinstance(aliases, list) and aliases:
                model = str(aliases[0] or "").strip()
            row = by_port.get(port)
            if row is None:
                by_port[port] = {
                    "host": host,
                    "port": port,
                    "model": model,
                    "api_key": key,
                    "source": str(ip),
                    "_mtime": mtime,
                }
            else:
                if key and not row.get("api_key"):
                    row["api_key"] = key
                if model and not row.get("model"):
                    row["model"] = model
                row["_mtime"] = max(float(row.get("_mtime") or 0), mtime)
    if not by_port:
        return []
    ranked = sorted(
        by_port.values(),
        key=lambda r: float(r.get("_mtime") or 0),
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    for item in ranked:
        clean = dict(item)
        clean.pop("_mtime", None)
        out.append(clean)
    return out


def discover_strata_openai(
    *,
    instances_dir: str | Path | None = None,
    runtime_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """Return host/port/api_key/model for a loaded Strata native instance.

    Prefers ``*.ready.json`` under the runtime dir, then native-instances JSON.
    Never logs the API key. Returns None when nothing is loaded.
    """
    cands = discover_strata_openai_candidates(
        instances_dir=instances_dir,
        runtime_dir=runtime_dir,
    )
    return cands[0] if cands else None


STRATA_HOST_URL = os.environ.get("STICKLLM_STRATA_HOST_URL", "http://127.0.0.1:47831").rstrip("/")

# Fallback catalog shown briefly while Strata host (:47831) is still booting.
STRATA_MODEL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "inkling-2-mini-sq-10",
        "name": "Inkling-2-Mini SQ-10",
        "strata_family": "inkling-2-mini",
        "strata_model": "SQ-10",
        "approx_size_gb": 11.7,
        "ctx_max": 131072,
        "vision": True,
        "note": "Compact native Strata build (100% GPU on 12+ GiB cards, DFlash 2 drafter).",
    },
    {
        "id": "inkling-2-mini-sq-15",
        "name": "Inkling-2-Mini SQ-15",
        "strata_family": "inkling-2-mini",
        "strata_model": "SQ-15",
        "approx_size_gb": 15.5,
        "ctx_max": 131072,
        "vision": True,
        "recommended": True,
        "note": "Flagship native Strata build (100% GPU on 20–24 GiB cards, DFlash 2 drafter).",
    },
    {
        "id": "inkling-2-mini-sq-20",
        "name": "Inkling-2-Mini SQ-20",
        "strata_family": "inkling-2-mini",
        "strata_model": "SQ-20",
        "approx_size_gb": 20.6,
        "ctx_max": 131072,
        "vision": True,
        "note": "Bit-exact lossless native Strata build (100% GPU on 24 GiB cards).",
    },
    {
        "id": "ornith-1.5-35b-a3b-q4_k_m",
        "name": "Ornith-1.5-35B-A3B Q4_K_M",
        "strata_family": "ornith",
        "strata_model": "Q4_K_M",
        "approx_size_gb": 21.7,
        "ctx_max": 131072,
        "vision": True,
        "note": "35B MoE (3B active) with MTP drafter — fits 24 GiB GPU + RAM.",
    },
    {
        "id": "qwen36-ud-q4_k_xl",
        "name": "Qwen3.6-35B-A3B UD-Q4_K_XL",
        "strata_family": "qwen36",
        "strata_model": "UD-Q4_K_XL",
        "approx_size_gb": 22.9,
        "ctx_max": 262144,
        "vision": True,
        "note": "Qwen3.6 35B MoE (3B active, Unsloth Dynamic 4-bit).",
    },
]

_STRATA_FAMILY_ORDER = {
    "ornith": 0,
    "qwen36": 1,
    "qwen": 2,
    "swift": 3,
    "coder": 4,
    "gyro": 5,
    "unsloth": 6,
    "hy4-flash": 7,
    "nvfp4": 8,
    "inkling-2-mini": 9,
}


def strata_shape_for_family(family: str) -> str:
    """Model families that need their own engine pack, beside the Strata CUDA engine.

    Inkling-2-Mini is shape ``inkling2`` (component ``strata-inkling``). The
    signed update feed currently has no build of that pack for this PC.
    """
    fam = (family or "").strip().lower()
    if fam.startswith("inkling"):
        return "inkling2"
    if fam.startswith("hy4"):
        return "hy4"
    return ""


def strata_failed_download_hidden(progress: dict[str, Any] | None, dismissed_job_ids) -> bool:
    """A finished failed install stays in Strata's job list. Hide it after Delete."""
    if not isinstance(progress, dict) or str(progress.get("state") or "") != "failed":
        return False
    job = str(progress.get("job_id") or "")
    if not job:
        return False
    return job in {str(x) for x in (dismissed_job_ids or []) if x}


def strata_shape_engine_installed(shape: str, components: str | Path | None = None) -> bool:
    """True when ``components/shapes/<shape>/`` already holds an engine package."""
    shape = (shape or "").strip()
    if not shape or shape in (".", "..") or "/" in shape or "\\" in shape:
        return False
    root = Path(components) if components else STRATA_COMPONENTS_DIR
    base = root / "shapes" / shape
    try:
        if not base.is_dir():
            return False
        return any(p.is_dir() for p in base.iterdir())
    except OSError:
        return False


def strata_host_request(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    base_url: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Call Strata's loopback control host (127.0.0.1:47831)."""
    base = (base_url or os.environ.get("STICKLLM_STRATA_HOST_URL") or STRATA_HOST_URL).rstrip("/")
    url = f"{base}{path if path.startswith('/') else '/' + path}"
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                body = json.loads(raw) if raw.strip() else {}
            except ValueError:
                body = {"raw": raw}
            return {"ok": True, "status": resp.status, "data": body}
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", "replace")
        except Exception:
            raw = ""
        msg = f"HTTP {exc.code}"
        body: Any = None
        if raw.strip():
            try:
                body = json.loads(raw)
                if isinstance(body, dict):
                    msg = str(body.get("error") or body.get("message") or msg)
            except ValueError:
                msg = raw.strip()[:240]
        return {"ok": False, "status": exc.code, "error": msg, "data": body}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)}


def strata_host_native(
    *,
    refresh: bool = False,
    base_url: str | None = None,
    timeout: float = 8.0,
) -> dict[str, Any] | None:
    """Return GET /api/native JSON from the local Strata host, or None if unreachable."""
    qs = "?refresh=1" if refresh else ""
    res = strata_host_request("GET", f"/api/native{qs}", base_url=base_url, timeout=timeout)
    if res.get("ok") and isinstance(res.get("data"), dict):
        return res["data"]
    return None


def strata_set_download_dir(
    directory: str | Path,
    *,
    base_url: str | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Point Strata's native download directory at StickLLM's models drive."""
    target = Path(directory)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": f"cannot create strata models dir {target}: {exc}"}
    return strata_host_request(
        "POST",
        "/api/native/directory",
        {"directory": str(target)},
        base_url=base_url,
        timeout=timeout,
    )


def strata_download_progress(native_doc: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extract live/recent Strata model install (download) job progress."""
    if not isinstance(native_doc, dict):
        return {"state": "idle"}
    jobs = [j for j in (native_doc.get("jobs") or []) if isinstance(j, dict)]
    install_jobs = [j for j in jobs if str(j.get("kind") or "") == "install"]
    if not install_jobs:
        # Also check top-level install snapshot if host resumed a running install.
        top = native_doc.get("install")
        if isinstance(top, dict) and top.get("running"):
            parts = [p for p in (top.get("parts") or []) if isinstance(p, dict)]
            done_gb = sum(float(p.get("done_gb") or 0) for p in parts)
            tot_gb = sum(float(p.get("total_gb") or 0) for p in parts)
            pct = round(100.0 * done_gb / tot_gb, 1) if tot_gb > 0 else 0.0
            fam = str(top.get("family") or "")
            mod = str(top.get("model") or "")
            mid = mod.lower() if fam == "qwen" else (f"{fam}-{mod}".lower() if fam and mod else mod.lower())
            return {
                "state": "downloading",
                "id": mid,
                "name": f"{fam} {mod}".strip() or mid or "Strata model",
                "percent": min(99.0, max(0.0, pct)),
                "bytes_done": int(done_gb * (1024**3)),
                "bytes_total": int(tot_gb * (1024**3)),
                "note": str(top.get("step") or "Downloading Strata model…"),
                "engine": "strata",
                "format": "strata",
            }
        return {"state": "idle"}

    # Prefer a running install job; otherwise inspect the newest finished/failed job.
    running = [j for j in install_jobs if str(j.get("state") or "") == "running"]
    job = running[-1] if running else install_jobs[-1]
    jstate = str(job.get("state") or "").lower()
    fam = str(job.get("family") or "")
    qmodel = str(job.get("model") or "")
    mid = ""
    if fam and qmodel:
        mid = qmodel.lower() if fam == "qwen" else f"{fam}-{qmodel}".lower()
        # Match catalog id for ornith etc. (ornith-1.5-35b-a3b-q4_k_m)
        for f in (native_doc.get("catalog") or {}).get("families") or []:
            if not isinstance(f, dict):
                continue
            if str(f.get("family") or "") == fam:
                for s in f.get("sizes") or []:
                    if isinstance(s, dict) and str(s.get("model") or "").lower() == qmodel.lower():
                        mid = str(s.get("id") or mid)
                        break
    elif qmodel:
        mid = qmodel.lower()

    name = f"{fam} {qmodel}".strip() or mid or "Strata model"
    for f in (native_doc.get("catalog") or {}).get("families") or []:
        if isinstance(f, dict) and str(f.get("family") or "") == fam:
            title = str(f.get("title") or fam)
            name = f"{title} {qmodel}".strip()
            break

    done_bytes = 0
    total_bytes = 0
    pct: float | None = None
    prog = job.get("progress")
    if isinstance(prog, dict):
        done_bytes = int(prog.get("done") or prog.get("bytesDone") or prog.get("bytes_done") or 0)
        total_bytes = int(prog.get("total") or prog.get("bytesTotal") or prog.get("bytes_total") or 0)
        if prog.get("percent") is not None:
            try:
                pct = float(prog.get("percent"))
            except (TypeError, ValueError):
                pct = None
    res = job.get("result")
    if isinstance(res, dict):
        inst = res.get("install")
        if isinstance(inst, dict):
            parts = [p for p in (inst.get("parts") or []) if isinstance(p, dict)]
            if parts and total_bytes <= 0:
                d_gb = sum(float(p.get("done_gb") or 0) for p in parts)
                t_gb = sum(float(p.get("total_gb") or 0) for p in parts)
                if t_gb > 0:
                    done_bytes = int(d_gb * (1024**3))
                    total_bytes = int(t_gb * (1024**3))
            if pct is None and inst.get("percent") is not None:
                try:
                    pct = float(inst["percent"])
                except (TypeError, ValueError):
                    pct = None
    if pct is None and total_bytes > 0:
        pct = round(100.0 * done_bytes / total_bytes, 1)

    mapped_state = {
        "running": "downloading",
        "done": "done",
        "error": "failed",
        "failed": "failed",
        "cancelled": "paused",
    }.get(jstate, "idle")
    note = str(job.get("error") or job.get("summary") or "").strip()
    if mapped_state == "downloading" and pct is not None:
        pct = min(99.0, max(0.0, pct))
    elif mapped_state == "done":
        pct = 100.0
    return {
        "state": mapped_state,
        "id": mid,
        "name": name,
        "job_id": str(job.get("id") or ""),
        "percent": pct,
        "bytes_done": done_bytes,
        "bytes_total": total_bytes,
        "note": note,
        "engine": "strata",
        "format": "strata",
    }


def strata_runtime_status(native_doc: dict[str, Any] | None = None) -> dict[str, Any]:
    """Summarize Strata host model state: ready | loading | error | no_model | host_starting."""
    if not isinstance(native_doc, dict):
        return {
            "host_up": False,
            "state": "host_starting",
            "model": "",
            "instance_id": "",
            "caption": "Starting Strata host…",
            "error": "",
        }
    instances = [i for i in (native_doc.get("instances") or []) if isinstance(i, dict)]
    jobs = [j for j in (native_doc.get("jobs") or []) if isinstance(j, dict)]
    # 1. Check live ready instance first.
    for inst in instances:
        st = str(inst.get("status") or "").lower()
        if st == "ready":
            return {
                "host_up": True,
                "state": "ready",
                "model": str(inst.get("model") or ""),
                "label": str(inst.get("label") or inst.get("model") or ""),
                "instance_id": str(inst.get("id") or ""),
                "port": int(inst.get("port") or 0),
                "caption": "",
                "error": "",
            }
    # 2. Check actively loading instance or running load job.
    for inst in instances:
        st = str(inst.get("status") or "").lower()
        if st in ("loading", "starting"):
            return {
                "host_up": True,
                "state": "loading",
                "model": str(inst.get("model") or ""),
                "label": str(inst.get("label") or inst.get("model") or ""),
                "instance_id": str(inst.get("id") or ""),
                "port": int(inst.get("port") or 0),
                "caption": str(inst.get("phase") or "Loading Strata model…"),
                "error": "",
            }
    running_load = [
        j for j in jobs
        if str(j.get("kind") or "") == "load" and str(j.get("state") or "") == "running"
    ]
    if running_load:
        j = running_load[-1]
        return {
            "host_up": True,
            "state": "loading",
            "model": str(j.get("model") or ""),
            "label": str(j.get("model") or ""),
            "instance_id": "",
            "caption": str(j.get("summary") or "Loading Strata model…"),
            "error": "",
        }
    # 3. Check errored instance or recently failed load job.
    for inst in instances:
        st = str(inst.get("status") or "").lower()
        if st == "error":
            return {
                "host_up": True,
                "state": "error",
                "model": str(inst.get("model") or ""),
                "label": str(inst.get("label") or inst.get("model") or ""),
                "instance_id": str(inst.get("id") or ""),
                "caption": "",
                "error": str(inst.get("error") or "Strata model load failed"),
            }
    load_jobs = [j for j in jobs if str(j.get("kind") or "") == "load"]
    if load_jobs and str(load_jobs[-1].get("state") or "") in ("error", "failed"):
        j = load_jobs[-1]
        return {
            "host_up": True,
            "state": "error",
            "model": str(j.get("model") or ""),
            "label": str(j.get("model") or ""),
            "instance_id": "",
            "caption": "",
            "error": str(j.get("error") or j.get("summary") or "Strata model load failed"),
        }
    return {
        "host_up": True,
        "state": "no_model",
        "model": "",
        "label": "",
        "instance_id": "",
        "caption": "",
        "error": "",
    }


def strata_catalog_rows(
    native_doc: dict[str, Any] | None = None,
    *,
    active_key: str = "",
    serving: bool = False,
) -> list[dict[str, Any]]:
    """Models-page rows when active engine is Strata (live host catalog + fallback)."""
    rows: list[dict[str, Any]] = []
    if not isinstance(native_doc, dict) or not (native_doc.get("catalog") or {}).get("families"):
        for entry in STRATA_MODEL_CATALOG:
            mid = str(entry["id"])
            selected = bool(active_key and active_key == mid)
            rows.append(
                {
                    "id": mid,
                    "name": entry["name"],
                    "strata_family": entry["strata_family"],
                    "strata_model": entry["strata_model"],
                    "approx_size_gb": float(entry["approx_size_gb"]),
                    "size_gb": float(entry["approx_size_gb"]),
                    "installed": False,
                    "path": "",
                    "engine": "strata",
                    "format": "strata",
                    "quant": entry["strata_model"],
                    "ctx_max": int(entry.get("ctx_max") or 131072),
                    "max_context": int(entry.get("ctx_max") or 131072),
                    "recommended": bool(entry.get("recommended")),
                    "deletable": False,
                    "runnable": False,
                    "running": bool(selected and serving),
                    "active": selected,
                    "fits": True,
                    "trust": "verified",
                    "note": entry.get("note") or "",
                    "source": "strata",
                    "vision": bool(entry.get("vision")),
                }
            )
        return rows

    installed_map: dict[str, dict[str, Any]] = {}
    for im in (native_doc.get("installed") or {}).get("models") or []:
        if isinstance(im, dict) and im.get("model"):
            installed_map[str(im["model"])] = im

    inst_by_model: dict[str, dict[str, Any]] = {}
    for inst in native_doc.get("instances") or []:
        if isinstance(inst, dict) and inst.get("model"):
            inst_by_model[str(inst["model"])] = inst

    dl_prog = strata_download_progress(native_doc)
    dl_id = str(dl_prog.get("id") or "") if dl_prog.get("state") == "downloading" else ""

    rec = (native_doc.get("catalog") or {}).get("recommendation") or {}
    rec_fam = str(rec.get("family") or "")
    rec_mod = str(rec.get("model") or "")

    families = [f for f in ((native_doc.get("catalog") or {}).get("families") or []) if isinstance(f, dict)]
    families.sort(key=lambda f: _STRATA_FAMILY_ORDER.get(str(f.get("family") or ""), 50))

    seen_ids: set[str] = set()
    for fam in families:
        fam_id = str(fam.get("family") or "").strip()
        fam_title = str(fam.get("title") or fam_id).strip()
        if not fam_id:
            continue
        for s in fam.get("sizes") or []:
            if not isinstance(s, dict):
                continue
            mid = str(s.get("id") or "").strip()
            qmodel = str(s.get("model") or "").strip()
            if not mid or not qmodel or mid in seen_ids:
                continue
            seen_ids.add(mid)
            inst_info = installed_map.get(mid)
            installed = bool(s.get("installed") or (inst_info and inst_info.get("ready")))
            live = inst_by_model.get(mid)
            live_st = str((live or {}).get("status") or "").lower()
            selected = bool(live is not None or (active_key and active_key == mid))
            running = bool((live_st == "ready") or (selected and serving and installed))
            loading = bool(live_st in ("loading", "starting"))
            size_gb = float(
                (inst_info or {}).get("diskGb")
                or s.get("download_gb")
                or s.get("memory_gb")
                or 0
            )
            fit_label = str(s.get("on_this_pc") or "").strip().lower()
            fits = fit_label in ("fits", "recommended", "") or installed
            is_rec = bool(
                (isinstance(s.get("inkling"), dict) and s["inkling"].get("recommended"))
                or (rec_fam and rec_fam == fam_id and rec_mod.lower() == qmodel.lower())
            )
            ctx_max = 262144 if fam_id in ("qwen", "swift", "coder", "unsloth", "gyro", "nvfp4", "qwen36") else 131072
            note = str(s.get("about") or "").strip()
            if fit_label and fit_label != "fits" and not installed:
                note = f"[{fit_label}] {note}".strip()
            rows.append(
                {
                    "id": mid,
                    "name": f"{fam_title} {qmodel}".strip(),
                    "family": fam_id,
                    "model": qmodel,
                    "strata_family": fam_id,
                    "strata_model": qmodel,
                    "on_this_pc": str(s.get("on_this_pc") or "").strip(),
                    "approx_size_gb": round(size_gb, 1),
                    "size_gb": round(size_gb, 1),
                    "installed": installed,
                    "path": str((inst_info or {}).get("configPath") or ""),
                    "engine": "strata",
                    "format": str(s.get("format") or "strata"),
                    "quant": qmodel,
                    "ctx_max": ctx_max,
                    "max_context": ctx_max,
                    "recommended": is_rec,
                    "deletable": installed,
                    "runnable": installed,
                    "running": running,
                    "loading": loading,
                    "downloading": bool(dl_id and dl_id == mid),
                    "active": selected,
                    "instance_id": str((live or {}).get("id") or ""),
                    "fits": fits,
                    "trust": "verified",
                    "note": note,
                    "source": "strata",
                    "vision": bool(s.get("imagesCapable") or s.get("images")),
                }
            )

    # Also include any custom imported models already registered in Strata.
    for mid, im in installed_map.items():
        if mid in seen_ids:
            continue
        live = inst_by_model.get(mid)
        live_st = str((live or {}).get("status") or "").lower()
        size_gb = float(im.get("diskGb") or 0)
        rows.append(
            {
                "id": mid,
                "name": str(im.get("display_name") or im.get("model_name") or mid),
                "strata_family": "custom",
                "strata_model": mid,
                "approx_size_gb": round(size_gb, 1),
                "size_gb": round(size_gb, 1),
                "installed": bool(im.get("ready")),
                "path": str(im.get("configPath") or ""),
                "engine": "strata",
                "format": "strata",
                "quant": "custom",
                "ctx_max": int(im.get("context") or 131072),
                "max_context": int(im.get("context") or 131072),
                "recommended": False,
                "deletable": True,
                "runnable": bool(im.get("ready")),
                "running": bool(live_st == "ready" or (active_key == mid and serving)),
                "loading": bool(live_st in ("loading", "starting")),
                "downloading": False,
                "active": bool(live is not None or active_key == mid),
                "instance_id": str((live or {}).get("id") or ""),
                "fits": True,
                "trust": "local",
                "note": "Custom model registered in Strata.",
                "source": "strata",
                "vision": False,
            }
        )

    # Installed & fitting models first so the Models tab immediately surfaces usable picks.
    rows.sort(
        key=lambda r: (
            0 if r.get("running") else (1 if r.get("installed") else (2 if r.get("fits") else 3)),
            0 if r.get("recommended") else 1,
            _STRATA_FAMILY_ORDER.get(str(r.get("strata_family") or ""), 50),
            float(r.get("approx_size_gb") or 999),
        )
    )
    return rows


def inject_strata_auth_headers(request: bytes, api_key: str) -> bytes:
    """Rewrite an HTTP request to send Strata's Bearer key (A0 uses ``dummy``)."""
    key = (api_key or "").strip()
    if not key or not request:
        return request
    head, sep, body = request.partition(b"\r\n\r\n")
    if not sep:
        return request
    lines = head.split(b"\r\n")
    if not lines:
        return request
    out_lines = [lines[0]]
    for raw in lines[1:]:
        name, _, _rest = raw.partition(b":")
        if name.strip().lower() == b"authorization":
            continue
        out_lines.append(raw)
    out_lines.append(f"Authorization: Bearer {key}".encode("ascii", "replace"))
    return b"\r\n".join(out_lines) + b"\r\n\r\n" + body


def _multipart_stems(dest: Path) -> list[str]:
    stems: set[str] = set()
    try:
        for f in dest.iterdir():
            if not f.is_file():
                continue
            m = re.match(r"^(.+\.(?:tar\.gz|7z))\.\d{3}$", f.name, flags=re.I)
            if m:
                stems.add(m.group(1))
    except OSError:
        return []
    return sorted(stems)


def _flatten_single_child_dir(root: Path) -> None:
    try:
        kids = [p for p in root.iterdir() if p.name not in (".", "..")]
    except OSError:
        return
    dirs = [p for p in kids if p.is_dir()]
    files = [p for p in kids if p.is_file() and p.name != ".ok"]
    if len(dirs) == 1 and not files:
        only = dirs[0]
        for child in list(only.iterdir()):
            target = root / child.name
            if target.exists():
                continue
            try:
                child.rename(target)
            except OSError:
                shutil.move(str(child), str(target))
        try:
            only.rmdir()
        except OSError:
            pass


def _extract_tar_gz_stream(fileobj, out_dir: Path) -> None:
    """Extract a .tar.gz stream into out_dir (stdlib; works without GNU tar/cat)."""
    import tarfile

    out_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=fileobj, mode="r:gz") as tf:
        # filter='data' is Python 3.12+; older sticks may be 3.13 — still pass when available.
        try:
            tf.extractall(out_dir, filter="data")  # type: ignore[call-arg]
        except TypeError:
            tf.extractall(out_dir)


def ensure_ninfer_extracted(dest: str | Path) -> dict[str, Any]:
    """Concat multipart .tar.gz.00N and extract beside payloads → <dest>/extracted."""
    dest_p = Path(dest)
    out_dir = dest_p / "extracted"
    marker = out_dir / ".ok"
    serve = out_dir / "ninfer-serve"
    if marker.is_file() and serve.is_file():
        return {"ok": True, "root": str(out_dir), "engine": "ninfer-all", "already": True}
    stems = _multipart_stems(dest_p)
    sources: list[Path] = []
    if stems:
        stem = stems[0]
        parts = sorted(p for p in dest_p.glob(stem + ".*") if re.search(r"\.\d{3}$", p.name))
        if not parts:
            return {"ok": False, "error": f"missing multipart volumes for {stem}"}
        sources = parts
    else:
        tars = sorted(dest_p.glob("*.tar.gz"))
        if not tars:
            return {"ok": False, "error": "no NInfer archive parts found", "dest": str(dest_p)}
        sources = [tars[0]]

    out_dir.mkdir(parents=True, exist_ok=True)
    # Prefer GNU cat|tar on the stick (no 3 GiB temp). Stdlib fallback for Windows tests.
    try:
        if shutil.which("tar") and shutil.which("cat") and len(sources) >= 1:
            if len(sources) == 1:
                proc = subprocess.run(
                    ["tar", "-xzf", str(sources[0]), "-C", str(out_dir)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            else:
                cat = subprocess.Popen(
                    ["cat", *[str(p) for p in sources]],
                    stdout=subprocess.PIPE,
                )
                assert cat.stdout is not None
                proc = subprocess.run(
                    ["tar", "-xz", "-C", str(out_dir)],
                    stdin=cat.stdout,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                cat.stdout.close()
                cat.wait()
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "error": (proc.stderr or proc.stdout or "tar extract failed")[:400],
                }
        else:
            import tempfile

            if len(sources) == 1:
                with open(sources[0], "rb") as f:
                    _extract_tar_gz_stream(f, out_dir)
            else:
                with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
                    tmp_path = Path(tmp.name)
                    for part in sources:
                        with open(part, "rb") as src:
                            shutil.copyfileobj(src, tmp, length=1024 * 1024)
                try:
                    with open(tmp_path, "rb") as f:
                        _extract_tar_gz_stream(f, out_dir)
                finally:
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
    except Exception as exc:
        return {"ok": False, "error": f"extract failed: {exc}"[:400]}

    _flatten_single_child_dir(out_dir)
    serve = out_dir / "ninfer-serve"
    if not serve.is_file():
        return {"ok": False, "error": "ninfer-serve missing after extract", "root": str(out_dir)}
    try:
        serve.chmod(serve.stat().st_mode | 0o111)
    except OSError:
        pass
    for name in ("ninfer", "run.sh", "download-model.sh"):
        p = out_dir / name
        if p.is_file():
            try:
                p.chmod(p.stat().st_mode | 0o111)
            except OSError:
                pass
    marker.write_text("ok\n", encoding="utf-8")
    return {"ok": True, "root": str(out_dir), "engine": "ninfer-all", "already": False}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _strata_pack_exe(folder: Path) -> Path | None:
    for name in ("strata", "strata.exe"):
        exe = folder / name
        try:
            if exe.is_file():
                return exe
        except OSError:
            continue
    return None


def _extract_strata_engine_tar(eng_tar: Path, out_dir: Path) -> str:
    """Extract a Strata engine .tar.gz into out_dir. Returns error string or ''."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if shutil.which("tar"):
        proc = subprocess.run(
            ["tar", "-xzf", str(eng_tar), "-C", str(out_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return ""
        tar_err = (proc.stderr or proc.stdout or f"tar exit {proc.returncode}").strip()[:300]
        try:
            with open(eng_tar, "rb") as fh:
                _extract_tar_gz_stream(fh, out_dir)
            return ""
        except Exception as exc:
            return f"{tar_err}; py-tar: {exc}"[:300]
    try:
        with open(eng_tar, "rb") as fh:
            _extract_tar_gz_stream(fh, out_dir)
        return ""
    except Exception as exc:
        return str(exc)[:300]


def find_strata_engine_pack(extracted_or_dest: str | Path) -> Path | None:
    """Locate an extracted Strata CUDA engine pack (nested folder or flat root).

    Older experimental packs (e.g. v0.2.23 noavx2) unpacked into a top-level
    ``strata-engine-*`` folder, while standard upstream releases (v0.2.22,
    v0.2.24+) unpack flat directly into ``extracted/`` beside ``squashfs-root/``.
    """
    root = Path(extracted_or_dest)
    search: list[Path] = []
    if (root / "extracted").is_dir():
        search.append(root / "extracted")
    search.append(root)

    candidates: list[tuple[int, float, Path]] = []
    seen: set[Path] = set()

    def _add(folder: Path, priority: int) -> None:
        if "squashfs-root" in folder.parts:
            return
        try:
            key = folder.resolve()
        except OSError:
            key = folder
        if key in seen:
            return
        exe = _strata_pack_exe(folder)
        if exe is None:
            return
        seen.add(key)
        try:
            mtime = exe.stat().st_mtime
        except OSError:
            mtime = 0.0
        candidates.append((priority, mtime, folder))

    for base in search:
        if not base.is_dir():
            continue
        try:
            children = list(base.iterdir())
        except OSError:
            children = []
        for p in children:
            if not p.is_dir() or p.name == "squashfs-root" or p.name.startswith("."):
                continue
            if base == root and p.name == "extracted":
                continue
            if p.name.startswith("strata-engine"):
                _add(p, 3)
            else:
                _add(p, 2)
            try:
                for sub in p.iterdir():
                    if sub.is_dir() and sub.name != "squashfs-root" and not sub.name.startswith("."):
                        _add(sub, 1)
            except OSError:
                pass
        _add(base, 3 if base.name == "extracted" else 2)

    if not candidates:
        return None
    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return candidates[0][2]


def install_strata_engine_into_components(
    dest: str | Path,
    *,
    components_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Install/link the downloaded CUDA engine pack where Strata Control looks.

    StickLLM used to tar-extract under ``…/extracted/strata-engine-…`` only.
    Strata runtime resolves engines from ``$STRATA_COMPONENTS_DIR/engine/<pkg>/``
    (normally ``/root/.local/share/strata/components``). Without that step the
    host reports “No Strata engine for this PC” and never binds OpenAI on :8080.

    Mirrors Strata ``local_engine.add_build`` (unsigned local package + pin).
    """
    dest_p = Path(dest)
    if (dest_p / "extracted").is_dir():
        extracted = dest_p / "extracted"
    elif dest_p.name == "extracted":
        extracted = dest_p
    elif any(dest_p.glob("strata-engine*.tar.gz")):
        extracted = dest_p / "extracted"
        extracted.mkdir(parents=True, exist_ok=True)
    else:
        extracted = dest_p

    pack = find_strata_engine_pack(extracted)
    extract_err = ""
    if pack is None:
        # Try extracting any pending tarball once more.
        for eng_tar in sorted(dest_p.glob("strata-engine*.tar.gz")):
            err = _extract_strata_engine_tar(eng_tar, extracted)
            if err and not extract_err:
                extract_err = err
        pack = find_strata_engine_pack(extracted)
    if pack is None:
        msg = "Strata CUDA engine pack not found under extracted/"
        if extract_err:
            msg = f"{msg} ({extract_err})"
        return {
            "ok": False,
            "error": msg,
            "dest": str(dest_p),
        }

    exe = _strata_pack_exe(pack)
    if exe is None:
        return {"ok": False, "error": f"engine binary missing in {pack}"}

    build: dict[str, Any] = {}
    build_path = pack / "BUILD.json"
    if build_path.is_file():
        try:
            loaded = json.loads(build_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                build = loaded
        except (OSError, json.JSONDecodeError):
            build = {}

    upstream: dict[str, Any] = {}
    upstream_path = pack / "engine-component.json"
    if upstream_path.is_file():
        try:
            loaded = json.loads(upstream_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                upstream = loaded
        except (OSError, json.JSONDecodeError):
            upstream = {}

    version = str(build.get("version") or upstream.get("version") or "0.0.0").strip() or "0.0.0"
    backend = str(build.get("backend") or upstream.get("backend") or "cuda").strip().lower() or "cuda"
    archs: list[str] = []
    up_archs = upstream.get("archs")
    if isinstance(up_archs, list) and up_archs:
        archs = [str(a).strip() for a in up_archs if str(a).strip()]
    else:
        raw_archs = build.get("archs") or []
        if isinstance(raw_archs, str):
            raw_archs = [a for a in re.split(r"[;,\s]+", raw_archs) if a]
        if isinstance(raw_archs, list):
            for item in raw_archs:
                tok = str(item).strip()
                if not tok:
                    continue
                if tok.isdigit():
                    tok = f"sm_{tok}"
                archs.append(tok)
    platform = "linux-x86_64"
    folder_name = f"{version}-{platform}-{backend}-local"

    if components_dir is not None:
        comp = Path(components_dir)
    else:
        comp = Path(
            os.environ.get("STRATA_COMPONENTS_DIR")
            or os.environ.get("STICKLLM_STRATA_COMPONENTS")
            or str(STRATA_COMPONENTS_DIR)
        )
    engine_root = comp / "engine"
    final = engine_root / folder_name
    engine_root.mkdir(parents=True, exist_ok=True)

    # Refresh local package in place (idempotent re-Set-default).
    if final.exists():
        shutil.rmtree(final, ignore_errors=True)

    staging = engine_root / f".stickllm-staging-{os.getpid()}"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        files_meta: list[dict[str, Any]] = []
        pack_root = pack.resolve()
        picked: list[tuple[str, Path]] = []
        seen_rel: set[str] = set()

        def _add_file(src: Path, rel_str: str | None = None) -> None:
            try:
                resolved = src.resolve()
                rel = Path(rel_str) if rel_str else resolved.relative_to(pack_root)
                resolved.relative_to(pack_root)
            except (OSError, ValueError):
                return
            rel_posix = rel.as_posix().lstrip("/")
            if not rel_posix or rel_posix == "engine-component.json" or ".." in rel.parts:
                return
            if rel_posix in seen_rel or not src.is_file():
                return
            seen_rel.add(rel_posix)
            picked.append((rel_posix, src))

        _add_file(exe, exe.name)
        for item in upstream.get("files") or []:
            if not isinstance(item, dict):
                continue
            rel_raw = str(item.get("path") or "").strip().replace("\\", "/")
            if not rel_raw or rel_raw.startswith("/") or ".." in Path(rel_raw).parts:
                continue
            _add_file(pack / rel_raw, rel_raw)
        try:
            for path in sorted(pack.iterdir()):
                if path == exe or not path.is_file():
                    continue
                if (
                    _STRATA_ENGINE_LIB_RE.match(path.name)
                    or path.name in _STRATA_ENGINE_HELPERS
                    or _is_strata_engine_companion_bin(path.name)
                ):
                    _add_file(path, path.name)
        except OSError as exc:
            return {"ok": False, "error": f"cannot read engine pack: {exc}"}
        for rel_posix, src in picked:
            dst = staging / rel_posix
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            try:
                if src == exe or _is_strata_engine_companion_bin(src.name):
                    dst.chmod(dst.stat().st_mode | 0o111)
            except OSError:
                pass
            files_meta.append(
                {
                    "path": rel_posix,
                    "sha256": _sha256_file(dst),
                    "bytes": dst.stat().st_size,
                }
            )
        manifest: dict[str, Any] = {
            "schema_version": 2,
            "id": "strata-engine",
            "name": "strata-engine",
            "version": version,
            "platform": platform,
            "backend": backend,
            "archs": list(archs),
            "min_driver": {},
            "build_id": "stickllm:"
            + str(build.get("commit") or upstream.get("build_id") or build.get("source") or "pack"),
            "min_runtime": None,
            "entrypoint": exe.name,
            "files": files_meta,
            "signature": None,
            "local": True,
            "notes": "Installed by StickLLM from Experimental download (ISS-092)",
        }
        variant = str(upstream.get("variant") or "").strip()
        if variant:
            manifest["variant"] = variant
        (staging / "engine-component.json").write_text(
            json.dumps(manifest, indent=1) + "\n", encoding="utf-8"
        )
        os.replace(staging, final)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    # Pin so Strata start picks this local package (locals are never auto-chosen).
    state_path = comp / ".updates" / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state: dict[str, Any] = {}
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            state = {}
    engine_sec = state.setdefault("engine", {})
    if not isinstance(engine_sec, dict):
        engine_sec = {}
        state["engine"] = engine_sec
    engine_sec["pinned"] = folder_name
    engine_sec["active"] = folder_name
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(state_path)

    return {
        "ok": True,
        "components_dir": str(comp),
        "folder": folder_name,
        "path": str(final),
        "version": version,
        "backend": backend,
        "files": len(files_meta),
    }


def _strata_engine_tarballs(dest: Path) -> list[Path]:
    """CUDA engine archives beside a Strata download (legacy + q4-lite names)."""
    out: list[Path] = []
    seen: set[str] = set()
    for pat in (
        "strata-engine*.tar.gz",
        "strata-q4-lite*cuda*.tar.gz",
        "*q4-lite*cuda-cuda*.tar.gz",
    ):
        try:
            for p in sorted(dest.glob(pat)):
                key = str(p)
                if key in seen or not p.is_file():
                    continue
                low = p.name.lower()
                if "hip" in low or "metal" in low or "inkling" in low:
                    continue
                seen.add(key)
                out.append(p)
        except OSError:
            continue
    return out


def rebuild_strata_components_from_data(
    data_root: str | Path | None = None,
) -> dict[str, Any]:
    """Re-register Strata CUDA packs from the data location into /root/.local/share/strata.

    Live-boot stores components on the RAM overlay; rebuild them at boot from
    packs under ``STICKLLM-DATA/experimental/...`` (or ENGINES_ROOT).
    """
    roots: list[Path] = []
    if data_root:
        roots.append(Path(data_root))
    roots.append(STRATA_DATA_DIR)
    roots.append(ENGINES_ROOT / "strata")
    # Also scan versioned download folders under experimental engines.
    try:
        eng_root = ENGINES_ROOT / "strata"
        if eng_root.is_dir():
            for child in sorted(eng_root.iterdir()):
                if child.is_dir():
                    roots.append(child)
    except OSError:
        pass
    tried: list[str] = []
    last: dict[str, Any] = {"ok": False, "error": "no Strata pack under data location"}
    for root in roots:
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue
        # A ready download has AppImage and/or extracted/ and/or engine tarball.
        has = False
        try:
            has = (
                any(root.glob("*.AppImage"))
                or (root / "extracted").is_dir()
                or bool(_strata_engine_tarballs(root))
            )
        except OSError:
            has = False
        if not has:
            continue
        tried.append(str(root))
        last = ensure_strata_extracted(root)
        if last.get("ok"):
            last["rebuilt_from"] = str(root)
            last["tried"] = tried
            return last
    last["tried"] = tried
    return last


def ensure_strata_extracted(dest: str | Path) -> dict[str, Any]:
    """Prepare Strata AppImage (+ CUDA engine) and register it in components."""
    dest_p = Path(dest)
    out_dir = dest_p / "extracted"
    marker = out_dir / ".ok"
    already = marker.is_file() and (out_dir / "squashfs-root").is_dir()
    if not already:
        apps = sorted(dest_p.glob("*.AppImage"))
        if not apps:
            return {"ok": False, "error": "Strata AppImage not found", "dest": str(dest_p)}
        app = apps[0]
        try:
            app.chmod(app.stat().st_mode | 0o111)
        except OSError:
            pass
        out_dir.mkdir(parents=True, exist_ok=True)
        # Extract without FUSE.
        proc = subprocess.run(
            [str(app), "--appimage-extract"],
            cwd=str(out_dir),
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "APPIMAGE_EXTRACT_AND_RUN": "1"},
        )
        if proc.returncode != 0 or not (out_dir / "squashfs-root").is_dir():
            return {
                "ok": False,
                "error": (proc.stderr or proc.stdout or "AppImage extract failed")[:400],
                "rc": proc.returncode,
            }
        for eng_tar in _strata_engine_tarballs(dest_p):
            _extract_strata_engine_tar(eng_tar, out_dir)
        marker.write_text("ok\n", encoding="utf-8")
    else:
        # Re-extract CUDA pack if missing (partial prior extract).
        if find_strata_engine_pack(out_dir) is None:
            for eng_tar in _strata_engine_tarballs(dest_p):
                _extract_strata_engine_tar(eng_tar, out_dir)

    installed = install_strata_engine_into_components(dest_p)
    if not installed.get("ok"):
        return {
            "ok": False,
            "error": installed.get("error") or "Strata engine components install failed",
            "root": str(out_dir),
            "engine": "strata",
            "detail": installed,
        }
    return {
        "ok": True,
        "root": str(out_dir),
        "engine": "strata",
        "already": already,
        "components": installed,
    }


def ensure_engine_ready(engine: str, dest: str | Path) -> dict[str, Any]:
    eng = normalize_engine_id(engine)
    if eng == "ninfer-all":
        return ensure_ninfer_extracted(dest)
    if eng == "strata":
        return ensure_strata_extracted(dest)
    if eng == QWENGINE_ID:
        qw = qwengine_mod()
        if qw is None:
            return {"ok": False, "error": "qwengine helper missing"}
        return qw.install_addon(dest, _safe_extract_archive)
    return {"ok": False, "error": f"cannot prepare engine {eng!r}"}


def find_gguf_for_strata(models_dirs: list[str | Path] | None = None) -> str:
    """Best-effort path to a GGUF Strata can try (--model-path)."""
    dirs: list[Path] = []
    for d in models_dirs or [
        "/mnt/stickllm-data/models",
        "/opt/stickllm/models",
        "/opt/stickllm/models/appagent",
    ]:
        dirs.append(Path(d))
    candidates: list[Path] = []
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            for f in d.rglob("*.gguf"):
                if "mmproj" in f.name.lower():
                    continue
                try:
                    if f.stat().st_size < 50 * 1024 * 1024:
                        continue
                except OSError:
                    continue
                candidates.append(f)
        except OSError:
            continue
    if not candidates:
        return ""
    candidates.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    return str(candidates[0])


# --- llama.cpp engine (Experimental Update / Set default) -------------------
# The ISO bakes llama.cpp (LLAMA_CPP_BAKED_TAG) under /opt/stickllm. Update pulls
# the newest upstream Linux release into the experimental engines tree and points
# stickllm-llama.service at it through llama-engine.env (EnvironmentFile=-). The
# baked build is never modified, so removing the env file is a full rollback.
LLAMA_CPP_REPO = "ggml-org/llama.cpp"
LLAMA_CPP_API = f"https://api.github.com/repos/{LLAMA_CPP_REPO}/releases/latest"
LLAMA_CPP_BAKED_TAG = "b13026"
LLAMA_CPP_BAKED_COMMIT = "4f96610ea"
LLAMA_CPP_BAKED_DATE = "2026-11-21"
LLAMA_CPP_BACKENDS = ("cuda", "vulkan", "cpu")
LLAMA_ENGINE_ENV_PATH = Path(
    os.environ.get(
        "STICKLLM_LLAMA_ENGINE_ENV",
        "/var/lib/stickllm/experimental/llama-engine.env",
    )
)
LLAMA_VERSION_MARKER = Path(
    os.environ.get(
        "STICKLLM_LLAMA_VERSION_MARKER",
        "/var/lib/stickllm/experimental/llama-cpp-version.json",
    )
)
LLAMA_LATEST_CACHE = Path(
    os.environ.get("STICKLLM_RUN", "/run/stickllm")
) / "llama-cpp-latest.json"
LLAMA_LATEST_TTL = 6 * 3600
LLAMA_BAKED_LIB = os.environ.get("STICKLLM_LIB", "/opt/stickllm/lib")
_LLAMA_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar.xz", ".zip")
_LLAMA_ASSET_REJECT = (
    "arm64", "aarch64", "s390x", "ppc64", "riscv", "rocm", "hip", "sycl",
    "openvino", "musa", "cann", "kompute", "opencl", "win", "macos", "android",
    "xcframework", "cudart", "ios", "metal",
)


def normalize_llama_tag(tag: str) -> str:
    """'b12617' / 'B12617' / '12617' -> 'b12617' (empty if unparseable)."""
    t = str(tag or "").strip().lower()
    m = re.search(r"b?(\d{3,})", t)
    return f"b{m.group(1)}" if m else ""


def llama_tag_number(tag: str) -> int:
    m = re.search(r"(\d+)", normalize_llama_tag(tag))
    return int(m.group(1)) if m else 0


def parse_llama_version_output(text: str) -> str:
    """Tag from `llama-server --version` ('version: 12617 (abc1234)')."""
    m = re.search(r"version:\s*(\d+)", text or "", re.I)
    return f"b{m.group(1)}" if m else ""


def parse_llama_commit_output(text: str) -> str:
    m = re.search(r"version:\s*\d+\s*\(([0-9a-f]{6,40})\)", text or "", re.I)
    return m.group(1).lower() if m else ""


def _llama_asset_backend(name: str) -> str:
    low = name.lower()
    if "cuda" in low:
        return "cuda"
    if "vulkan" in low:
        return "vulkan"
    return "cpu"


def _llama_cuda_major(name: str) -> int:
    m = re.search(r"cuda[-_]?(\d+)", name.lower())
    return int(m.group(1)) if m else 0


def select_llama_cpp_assets(
    release: dict[str, Any],
    *,
    platform: str = "linux",
    backends: tuple[str, ...] | list[str] = ("cuda",),
    driver_version: str = "",
) -> dict[str, Any]:
    """Pick Linux x64 llama.cpp archives (one per wanted backend) from a release JSON.

    Each asset carries ``backend`` and the release ``digest`` (sha256) when GitHub
    provides it. The first backend is required (blocked when it has no Linux x64
    asset); later ones (e.g. the CPU fallback) are refreshed only when available.
    """
    assets = _asset_map(release)
    wanted = [b for b in backends if b in LLAMA_CPP_BACKENDS] or ["cuda"]
    prefer_cuda = 13 if strata_cuda_for_driver(driver_version) == "cuda13" else 12
    picked: list[dict[str, Any]] = []
    missing: list[str] = []
    skipped: list[str] = []
    for backend in wanted:
        cands: list[dict[str, Any]] = []
        for name, meta in assets.items():
            low = name.lower()
            if not low.endswith(_LLAMA_ARCHIVE_SUFFIXES):
                continue
            if not ("ubuntu" in low or "linux" in low):
                continue
            if not ("x64" in low or "x86_64" in low or "amd64" in low):
                continue
            if any(tok in low for tok in _LLAMA_ASSET_REJECT):
                continue
            if _llama_asset_backend(name) != backend:
                continue
            cands.append(meta)
        if not cands:
            (missing if backend == wanted[0] else skipped).append(backend)
            continue
        if backend == "cuda":
            cands.sort(
                key=lambda m: (
                    abs(_llama_cuda_major(m["name"]) - prefer_cuda),
                    -_llama_cuda_major(m["name"]),
                    m["name"],
                )
            )
        else:
            cands.sort(key=lambda m: m["name"])
        picked.append({**cands[0], "role": "payload", "backend": backend})
    blocked = ""
    if platform.lower() != "linux":
        blocked = "llama.cpp Update supports the Linux StickLLM image only"
    elif missing:
        blocked = (
            "release has no Linux x64 build for: " + ", ".join(missing)
            + " — this backend stays on the baked llama.cpp"
        )
    return {
        "engine": "llama.cpp",
        "tag": release.get("tag_name") or release.get("name") or "",
        "platform": platform,
        "backends": [a["backend"] for a in picked],
        "assets": picked,
        "blocked": blocked,
        "skipped_backends": skipped,
        "repo": LLAMA_CPP_REPO,
        "release_url": release.get("html_url") or "",
        "published": str(release.get("published_at") or "")[:10],
    }


def _safe_extract_archive(archive: str | Path, out_dir: str | Path) -> None:
    """Extract tar.gz/tar.xz/zip with path-traversal and link-escape guards."""
    import tarfile
    import zipfile

    arc = Path(archive)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    root = out.resolve()

    def _inside(target: Path) -> bool:
        try:
            target.resolve().relative_to(root)
            return True
        except ValueError:
            return False

    low = arc.name.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(arc) as zf:
            for info in zf.infolist():
                if not _inside(out / info.filename):
                    raise ValueError(f"unsafe path in archive: {info.filename}")
            zf.extractall(out)
            for info in zf.infolist():
                mode = (info.external_attr >> 16) & 0o777
                if mode and not info.is_dir():
                    try:
                        os.chmod(out / info.filename, mode | 0o444)
                    except OSError:
                        pass
        return
    with tarfile.open(arc) as tf:
        members = tf.getmembers()
        for mem in members:
            if not _inside(out / mem.name):
                raise ValueError(f"unsafe path in archive: {mem.name}")
            if mem.issym() or mem.islnk():
                link = mem.linkname
                base = out / Path(mem.name).parent
                target = (base / link) if not link.startswith("/") else Path(link)
                if link.startswith("/") or not _inside(target):
                    raise ValueError(f"unsafe link in archive: {mem.name} -> {link}")
            if mem.isdev():
                raise ValueError(f"device node in archive: {mem.name}")
        tf.extractall(out, members=members)


def find_llama_server_dir(root: str | Path) -> Path | None:
    """Directory holding the llama-server binary inside an extracted release."""
    base = Path(root)
    best: Path | None = None
    best_depth = 99
    try:
        for p in base.rglob("llama-server"):
            if not p.is_file():
                continue
            depth = len(p.relative_to(base).parts)
            if depth < best_depth:
                best, best_depth = p.parent, depth
    except OSError:
        return None
    return best


def probe_llama_server(bin_dir: str | Path, *, extra_lib: str = "") -> tuple[bool, str, str]:
    """Run `llama-server --version`; returns (ok, tag, output-tail)."""
    d = Path(bin_dir)
    exe = d / "llama-server"
    try:
        os.chmod(exe, 0o755)
    except OSError:
        pass
    libs = [str(d)]
    if extra_lib:
        libs.append(extra_lib)
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join(libs + ([env["LD_LIBRARY_PATH"]] if env.get("LD_LIBRARY_PATH") else []))
    env["GGML_BACKEND_DIR"] = str(d)
    env.pop("LD_PRELOAD", None)
    try:
        proc = subprocess.run(
            [str(exe), "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, "", str(exc)
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    tag = parse_llama_version_output(text)
    return proc.returncode == 0 and bool(tag), tag, text[-600:]


def read_llama_cpp_state(path: str | Path | None = None) -> dict[str, Any]:
    """Version marker written by Update (empty dict when never updated)."""
    p = Path(path) if path else LLAMA_VERSION_MARKER
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def llama_cpp_current_tag(marker: str | Path | None = None) -> str:
    st = read_llama_cpp_state(marker)
    tag = normalize_llama_tag(str(st.get("tag") or ""))
    return tag or LLAMA_CPP_BAKED_TAG


def llama_cpp_version_label(marker: str | Path | None = None) -> str:
    """ISS-176/203: About llama.cpp build — tag + commit (baked or update marker)."""
    st = read_llama_cpp_state(marker)
    tag = llama_cpp_current_tag(marker)
    commit = str(st.get("commit") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{6,40}", commit):
        # No update marker commit: show the baked commit when still on the baked tag.
        if tag == LLAMA_CPP_BAKED_TAG and re.fullmatch(r"[0-9a-f]{6,40}", LLAMA_CPP_BAKED_COMMIT):
            commit = LLAMA_CPP_BAKED_COMMIT.lower()
        else:
            commit = ""
    if commit:
        return f"{tag} ({commit[:7]})"
    return tag


def write_llama_engine_env(
    backends: dict[str, str],
    path: str | Path | None = None,
) -> dict[str, Any]:
    """Point stickllm-llama.service at the experimental builds ({backend: dir}).

    The env file only names directories that passed a --version probe. Backends
    absent from the map keep the baked paths.
    """
    p = Path(path) if path else LLAMA_ENGINE_ENV_PATH
    lines = ["# Written by Experimental llama.cpp Update — delete to return to the baked build"]
    if backends.get("cuda"):
        d = backends["cuda"]
        lines += [f"STICKLLM_LLAMA_CUDA={d}/llama-server", f"STICKLLM_LIB={d}"]
    if backends.get("vulkan"):
        d = backends["vulkan"]
        lines += [f"STICKLLM_LLAMA_VULKAN={d}/llama-server", f"STICKLLM_LIB_VULKAN={d}"]
    if backends.get("cpu"):
        d = backends["cpu"]
        lines += [f"STICKLLM_LLAMA_CPU={d}/llama-server", f"STICKLLM_LIB_CPU={d}"]
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(p)
    return {"path": str(p), "backends": dict(backends)}


def clear_llama_engine_env(path: str | Path | None = None) -> bool:
    p = Path(path) if path else LLAMA_ENGINE_ENV_PATH
    try:
        p.unlink()
        return True
    except OSError:
        return False


def install_llama_cpp_release(
    dest: str | Path,
    saved: list[dict[str, Any]],
    plan: dict[str, Any],
    *,
    env_path: str | Path | None = None,
    marker_path: str | Path | None = None,
    prune_archives: bool = True,
) -> dict[str, Any]:
    """Extract downloaded archives, probe each build, then switch the env + marker.

    Nothing is switched unless every extracted build runs ``--version``. The
    previous tag is kept in the marker so the UI can show what was replaced.
    """
    dest_p = Path(dest)
    tag = normalize_llama_tag(str(plan.get("tag") or "")) or str(plan.get("tag") or "")
    by_name = {str(s.get("name")): s for s in saved}
    installed: dict[str, str] = {}
    versions: dict[str, str] = {}
    commit = ""
    for asset in plan.get("assets") or []:
        if asset.get("role") == "checksums":
            continue
        backend = str(asset.get("backend") or _llama_asset_backend(str(asset.get("name") or "")))
        info = by_name.get(str(asset.get("name")))
        if not info:
            return {"ok": False, "error": f"missing downloaded archive {asset.get('name')}"}
        out_dir = dest_p / backend
        if out_dir.exists():
            shutil.rmtree(out_dir, ignore_errors=True)
        try:
            _safe_extract_archive(info["path"], out_dir)
        except Exception as exc:
            return {"ok": False, "error": f"extract failed ({backend}): {exc}", "backend": backend}
        bin_dir = find_llama_server_dir(out_dir)
        if bin_dir is None:
            return {"ok": False, "error": f"llama-server not found in {asset.get('name')}", "backend": backend}
        extra = LLAMA_BAKED_LIB if backend == "cuda" else ""
        ok, got, tail = probe_llama_server(bin_dir, extra_lib=extra)
        if not ok:
            return {
                "ok": False,
                "error": f"{backend} llama-server failed --version: {tail[-160:]}",
                "backend": backend,
            }
        installed[backend] = str(bin_dir)
        versions[backend] = got
        commit = commit or parse_llama_commit_output(tail)
    if not installed:
        return {"ok": False, "error": "no llama-server builds installed"}
    prev = read_llama_cpp_state(marker_path)
    previous = normalize_llama_tag(str(prev.get("tag") or "")) or LLAMA_CPP_BAKED_TAG
    write_llama_engine_env(installed, env_path)
    marker = {
        "engine": "llama.cpp",
        "tag": tag,
        "commit": commit,
        "published": str(plan.get("published") or ""),
        "previous": previous,
        "backends": installed,
        "versions": versions,
        "dest": str(dest_p),
        "repo": LLAMA_CPP_REPO,
        "installed_at": int(time.time()),
        "baked": LLAMA_CPP_BAKED_TAG,
    }
    mp = Path(marker_path) if marker_path else LLAMA_VERSION_MARKER
    mp.parent.mkdir(parents=True, exist_ok=True)
    tmp = mp.with_suffix(".tmp")
    tmp.write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    tmp.replace(mp)
    if prune_archives:
        for s in saved:
            try:
                Path(str(s.get("path"))).unlink()
            except OSError:
                pass
    return {
        "ok": True,
        "tag": tag,
        "commit": commit,
        "previous": previous,
        "backends": installed,
        "versions": versions,
        "skipped_backends": list(plan.get("skipped_backends") or []),
    }


def read_llama_latest_cache(path: str | Path | None = None, *, now: float | None = None) -> dict[str, Any]:
    p = Path(path) if path else LLAMA_LATEST_CACHE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(doc, dict):
        return {}
    age = (now if now is not None else time.time()) - float(doc.get("checked") or 0)
    doc["stale"] = age > LLAMA_LATEST_TTL
    return doc


def write_llama_latest_cache(
    tag: str, url: str = "", path: str | Path | None = None, published: str = ""
) -> None:
    p = Path(path) if path else LLAMA_LATEST_CACHE
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "tag": normalize_llama_tag(tag) or tag,
                    "url": url,
                    "published": published,
                    "checked": int(time.time()),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        tmp.replace(p)
    except OSError:
        return


def llama_cpp_snapshot(active_engine: str = "llama.cpp") -> dict[str, Any]:
    """Experimental tab row data for llama.cpp (no network)."""
    state = read_llama_cpp_state()
    current = llama_cpp_current_tag()
    cache = read_llama_latest_cache()
    latest = normalize_llama_tag(str(cache.get("tag") or ""))
    updated = bool(state.get("tag")) and current != LLAMA_CPP_BAKED_TAG
    is_default = normalize_engine_id(active_engine) == "llama.cpp"
    return {
        "engine": "llama.cpp",
        "installed": True,
        "tag": current,
        "commit": str(state.get("commit") or "") if updated else LLAMA_CPP_BAKED_COMMIT,
        "published": str(state.get("published") or "") if updated else LLAMA_CPP_BAKED_DATE,
        "baked": LLAMA_CPP_BAKED_TAG,
        "baked_commit": LLAMA_CPP_BAKED_COMMIT,
        "baked_published": LLAMA_CPP_BAKED_DATE,
        "backends": sorted((state.get("backends") or {}).keys()) if updated else [],
        "source": "experimental" if updated else "baked",
        "previous": str(state.get("previous") or ""),
        "latest": latest,
        "latest_published": str(cache.get("published") or ""),
        "latest_checked": int(cache.get("checked") or 0),
        "update_available": bool(latest and llama_tag_number(latest) > llama_tag_number(current)),
        "default": is_default,
        "active": is_default,
        "deletable": False,
        "repo": LLAMA_CPP_REPO,
    }


def experimental_snapshot(
    rows: list[dict] | None,
    *,
    os_release: str = "",
    card_unlock_intent: dict | None = None,
    platform: str = "linux",
    driver_version: str = "",
    secure_boot: bool | None = None,
    nvidia_open: bool | None = None,
    applied_unlocks: dict | None = None,
    engines_root: str | Path | None = None,
    active_engine: str | dict | None = None,
    qwengine_gate: dict | None = None,
) -> dict[str, Any]:
    """Full Experimental tab payload (detect + offers + unlock gates).

    Per-card Cancel/Continue only — no master kill-switch.
    ``qwengine_gate`` is stickllm_qwengine.gate() output; when given, qwengine
    is listed (greyed out with the reason unless the gate offered it).
    """
    cards = classify_inventory(rows)
    maj = debian_major(os_release)
    offers = engine_offers(cards, debian_major_version=maj, platform=platform)
    if isinstance(qwengine_gate, dict):
        qw = qwengine_mod()
        if qw is not None:
            offers.append(qw.offer_row(qwengine_gate))
    installed = scan_installed_engines(engines_root)
    if isinstance(active_engine, dict):
        active_doc = active_engine
    elif isinstance(active_engine, str) and active_engine.strip():
        active_doc = {"engine": normalize_engine_id(active_engine)}
    else:
        active_doc = read_active_engine()
    active_id = normalize_engine_id(str(active_doc.get("engine") or "llama.cpp"))
    for o in offers:
        eng = str(o.get("engine") or "")
        info = installed.get(eng)
        is_default = active_id == eng
        if info:
            o["installed"] = True
            o["tag"] = info.get("tag") or ""
            o["dest"] = info.get("dest") or ""
            o["bytes"] = info.get("bytes") or 0
            o["usable"] = True
            o["default"] = is_default
            o["active"] = is_default
            if is_default:
                o["note"] = (
                    f"Installed · tag {info.get('tag') or '?'} — StickLLM default "
                    f"(chat / health / Agent Zero use this engine on :8080)"
                )
            else:
                o["note"] = (
                    f"Installed · tag {info.get('tag') or '?'} — Use Set default to "
                    f"switch chat off llama.cpp onto this engine"
                )
            info["default"] = is_default
            info["active"] = is_default
            info["usable"] = True
            info["note"] = o["note"]
        else:
            o.setdefault("installed", False)
            o.setdefault("usable", False)
            o.setdefault("default", False)
            o.setdefault("active", False)
    intent = card_unlock_intent if isinstance(card_unlock_intent, dict) else {}
    applied = applied_unlocks if isinstance(applied_unlocks, dict) else {}
    reports = []
    unlock_gates = []
    for c in cards:
        key = str(c.get("bus") or c.get("pci_id") or "")
        already = bool(applied.get(key))
        if not c.get("unlock_in_scope"):
            reason = c.get("skip_reason") or "not in unlock scope"
            reports.append(unlock_report_line(c, "skipped", reason))
            continue
        gate = unlock_preflight(
            c,
            driver_version=driver_version,
            secure_boot=secure_boot,
            nvidia_open=nvidia_open,
            already_applied=already,
        )
        unlock_gates.append(gate)
        if already:
            reports.append(unlock_report_line(c, "applied", "already active"))
        elif intent.get(key):
            if gate.get("ok"):
                reports.append(
                    unlock_report_line(
                        c,
                        "intent on",
                        f"Continue recorded; ready for {c.get('unlock_path')} apply",
                    )
                )
            else:
                reports.append(
                    unlock_report_line(
                        c,
                        "intent on",
                        f"blocked: {gate.get('reason') or 'preflight failed'}",
                    )
                )
        else:
            reports.append(unlock_report_line(c, "skipped", "off by default; not confirmed"))
    if active_id != "llama.cpp":
        reports.append(f"active engine: {active_id} (Set default; switch back via llama.cpp)")
    else:
        reports.append("active engine: llama.cpp")
    return {
        "ok": True,
        "nov3_context": NOV3_CONTEXT,
        "cmp_warning": CMP_WARNING,
        "rtx3090_warning": RTX3090_WARNING,
        "debian_major": maj,
        "ninfer_linux_ok": maj == 13,
        "driver_version": driver_version or "",
        "strata_cuda": strata_cuda_for_driver(driver_version),
        "secure_boot": secure_boot,
        "nvidia_open": nvidia_open,
        "cards": cards,
        "offers": offers,
        "reports": reports,
        "unlock_gates": unlock_gates,
        "actions_require_confirm": True,
        "auto_install": False,
        "engines": installed,
        "llama_cpp": llama_cpp_snapshot(active_id),
        "engines_root": str(Path(engines_root) if engines_root else ENGINES_ROOT),
        "active_engine": active_id,
        "active_engine_detail": active_doc,
        "wired": {
            "download": True,
            "unlock_apply": True,
            "unlock_disable": True,
            "set_default": True,
            "use": True,
            "blobs_in_git": False,
        },
        "repos": {
            "strata": STRATA_REPO,
            "ninfer-all": NINFER_REPO,
            "llama.cpp": LLAMA_CPP_REPO,
            QWENGINE_ID: QWENGINE_REPO,
            "cmpunlocker": CMPUNLOCKER_GIT,
            "gpu_unlock": GPU_UNLOCK_GIT,
        },
    }
