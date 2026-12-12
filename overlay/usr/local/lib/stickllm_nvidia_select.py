#!/usr/bin/env python3
"""PCI device-id → NVIDIA driver branch select (ISS-316 / LEG580).

R620 (main pin VERSION, currently 620.85.02) drops Maxwell / Pascal / Volta.
Those GPUs stay on NVIDIA's Unix legacy 580.* branch. StickLLM bakes both
module sets and picks one at boot *before* modprobe — nvidia-smi is too late
(it needs the module).

Mapping source (documented; do not invent IDs from memory alone):
  1. NVIDIA "CUDA Toolkit, Driver, and Architecture Matrix"
     (docs.nvidia.com/datacenter/tesla/drivers/…/cuda-toolkit-driver-and-architecture-matrix)
     — last driver for Maxwell (cc 5.x), Pascal (6.x), Volta (7.0) is R580;
       Turing (7.5) and newer stay on the production branch.
  2. NVIDIA Unix legacy support note (custhelp a_id/3142): 580.* is the last
     series for GMxxx / GPxxx / GVxxx.
  3. Public PCI device-id → chip/arch tables used by the Linux community
     (pci-ids.ucw.cz NVIDIA vendor 10de; Nouveau/NVIDIA naming of GM/GP/GV/TU/GA/AD)
     and NVIDIA's per-driver supportedchips.html inside the .run.
  4. StickLLM's own known-id table (common GeForce / Tesla SKUs we ship against
     or document), including lab RTX 3090 (0x2204) → main.

Policy:
  * preferred_branch(pci) → "legacy" | "main"
  * unknown NVIDIA display/3D ids default to "main" (new cards are not on 580)
  * Kepler and older are unsupported by either baked set → "legacy" try then fail
  * non-NVIDIA → no driver ("none")

This module is pure logic + optional sysfs reads; activation lives in
stickllm-nvidia-select.
"""
from __future__ import annotations

import errno
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

SCHEMA = 1
STATUS_PATH_DEFAULT = "/run/stickllm/nvidia-driver.json"
PIN_ENV_DEFAULT = "/usr/share/stickllm/nvidia-driver.pin.env"
PCI_SYSFS_DEFAULT = "/sys/bus/pci/devices"

# Display / 3D controller classes (PCI base class 0x03).
_PCI_CLASS_DISPLAY = frozenset({"0x030000", "0x030200"})

# Explicit device-id → branch overrides / fixtures (hex int without vendor).
# Keep this short; ranges below cover the rest.
KNOWN_DEVICE_BRANCH: dict[int, str] = {
    # --- Maxwell (cc 5.x) → legacy ---
    0x1340: "legacy",  # GM108 GeForce 830M / etc
    0x1341: "legacy",
    0x1391: "legacy",  # GM107 GTX 750 / 860M family
    0x1392: "legacy",
    0x13C2: "legacy",  # GM204 GTX 970
    0x13D8: "legacy",  # GM204 GTX 980M
    0x1401: "legacy",  # GM206 GTX 960
    0x17C8: "legacy",  # GM200 GTX TITAN X (Maxwell)
    0x17C2: "legacy",  # GM200 GTX 980 Ti
    # --- Pascal (cc 6.x) → legacy ---
    0x15F7: "legacy",  # GP100 Tesla P100
    0x1B06: "legacy",  # GP102 GTX 1080 Ti
    0x1B80: "legacy",  # GP104 GTX 1080
    0x1B81: "legacy",  # GP104 GTX 1070
    0x1B82: "legacy",  # GP104 GTX 1070 Ti
    0x1B83: "legacy",  # GP104 GTX 1060 6GB
    0x1C02: "legacy",  # GP106 GTX 1060 3GB
    0x1C03: "legacy",  # GP106 GTX 1060 6GB (alt)
    0x1C20: "legacy",  # GP106MX
    0x1C82: "legacy",  # GP107 GTX 1050
    0x1C8D: "legacy",  # GP107 GTX 1050 Ti mobile
    0x1D01: "legacy",  # GP108 GT 1030
    # --- Volta (cc 7.0) → legacy ---
    0x1D81: "legacy",  # GV100 TITAN V
    0x1DB1: "legacy",  # GV100 Tesla V100
    0x1DB4: "legacy",  # GV100 Tesla V100
    0x1DB5: "legacy",  # GV100 Tesla V100 SXM2
    0x1DB6: "legacy",  # GV100 Tesla V100
    # --- Turing (cc 7.5) → main ---
    0x1E04: "main",  # TU102 RTX 2080 Ti
    0x1E07: "main",  # TU102 RTX 2080 Ti
    0x1E82: "main",  # TU104 RTX 2080
    0x1E87: "main",  # TU104 RTX 2080 Super
    0x1F02: "main",  # TU106 RTX 2070
    0x1F07: "main",  # TU106 RTX 2070
    0x1F82: "main",  # TU117 GTX 1650
    0x2184: "main",  # TU116 GTX 1660
    0x2187: "main",  # TU116 GTX 1650 Super
    # --- Ampere (cc 8.x) → main ---
    0x2204: "main",  # GA102 RTX 3090 (lab)
    0x2203: "main",  # GA102 RTX 3090 Ti
    0x2206: "main",  # GA102 RTX 3080
    0x2208: "main",  # GA102 RTX 3080 Ti
    0x2484: "main",  # GA104 RTX 3070
    0x2482: "main",  # GA104 RTX 3070 Ti
    0x2503: "main",  # GA106 RTX 3060
    0x2544: "main",  # GA107 RTX 3050
    0x20B0: "main",  # GA100 A100
    0x20C2: "main",  # GA100 CMP 170HX
    # --- Ada (cc 8.9) → main ---
    0x2684: "main",  # AD102 RTX 4090
    0x2704: "main",  # AD103 RTX 4080
    0x2782: "main",  # AD104 RTX 4070 Ti
    # --- Hopper / Blackwell-class ids → main ---
    0x2330: "main",  # GH100 H100
    0x2B85: "main",  # GB202 RTX 5090 (public id; may evolve)
}

# Inclusive hex ranges (device id) → branch when not in KNOWN_DEVICE_BRANCH.
# Ordered first-match. Derived from public 10de device-id clusters for
# GM/GP/GV (legacy) vs TU/GA/AD/GH/GB (main). Overlaps resolved by order.
DEVICE_ID_RANGES: list[tuple[int, int, str, str]] = [
    # Kepler (unsupported by 580/620 for StickLLM purposes) — try legacy then fall through.
    (0x0FC0, 0x12FF, "legacy", "kepler-ish"),
    # Maxwell GM10x / GM20x
    (0x1340, 0x143F, "legacy", "maxwell"),
    (0x1600, 0x17FF, "legacy", "maxwell"),
    # Pascal GP10x
    (0x15F0, 0x15FF, "legacy", "pascal"),
    (0x1B00, 0x1CFF, "legacy", "pascal"),
    (0x1D00, 0x1D3F, "legacy", "pascal"),
    # Volta GV100
    (0x1D80, 0x1DFF, "legacy", "volta"),
    # Turing TU10x / TU11x
    (0x1E00, 0x1FFF, "main", "turing"),
    (0x2180, 0x21FF, "main", "turing"),
    # Ampere GA10x / CMP
    (0x2000, 0x20FF, "main", "ampere"),
    (0x2200, 0x25FF, "main", "ampere"),
    # Ada AD10x
    (0x2600, 0x28FF, "main", "ada"),
    # Hopper / Blackwell and later blocks
    (0x2300, 0x24FF, "main", "hopper"),
    (0x2B00, 0x2FFF, "main", "blackwell"),
]


@dataclass
class PciGpu:
    bdf: str
    vendor: str  # "10de"
    device: str  # "2204"
    pci_class: str = ""
    branch: str = "main"  # legacy | main
    arch_hint: str = ""


@dataclass
class SelectPlan:
    preferred: str  # legacy | main | none
    reason: str
    pci_ids: list[str] = field(default_factory=list)
    gpus: list[PciGpu] = field(default_factory=list)
    main_version: str = ""
    legacy_version: str = ""


@dataclass
class SelectResult:
    schema: int
    version: str
    branch: str  # legacy | main | none
    preferred: str
    reason: str
    pci_ids: list[str]
    fallback_from: str = ""
    fallback_reason: str = ""
    modules_path: str = ""
    userspace: str = ""
    load_ok: bool = False

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2) + "\n"


def parse_device_id(text: str | int | None) -> int | None:
    if text is None:
        return None
    if isinstance(text, int):
        return text & 0xFFFF
    s = str(text).strip().lower().replace("0x", "")
    if ":" in s:
        s = s.split(":")[-1]
    if not re.fullmatch(r"[0-9a-f]{1,4}", s):
        return None
    return int(s, 16)


def branch_for_device_id(device_id: int | str | None) -> tuple[str, str]:
    """Return (branch, arch_hint). branch is 'legacy' or 'main'."""
    did = parse_device_id(device_id)
    if did is None:
        return "main", "unknown"
    if did in KNOWN_DEVICE_BRANCH:
        br = KNOWN_DEVICE_BRANCH[did]
        # Hint from ranges if possible.
        hint = next((h for a, b, br2, h in DEVICE_ID_RANGES if a <= did <= b and br2 == br), br)
        return br, hint
    for lo, hi, br, hint in DEVICE_ID_RANGES:
        if lo <= did <= hi:
            return br, hint
    # Unknown NVIDIA id: prefer production branch (new silicon is not on 580).
    return "main", "unknown-prefer-main"


def read_pin_env(path: str | Path = PIN_ENV_DEFAULT) -> dict[str, str]:
    out: dict[str, str] = {}
    p = Path(path)
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip()
    return out


def list_nvidia_gpus_from_sysfs(sysfs: str | Path = PCI_SYSFS_DEFAULT) -> list[PciGpu]:
    root = Path(sysfs)
    if not root.is_dir():
        return []
    gpus: list[PciGpu] = []
    for child in sorted(root.iterdir()):
        try:
            vendor = (child / "vendor").read_text(encoding="utf-8").strip().lower()
            device = (child / "device").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if vendor != "0x10de":
            continue
        pci_class = ""
        try:
            pci_class = (child / "class").read_text(encoding="utf-8").strip().lower()
        except OSError:
            pass
        # Skip non-display NVIDIA devices (USB, audio, etc.) when class is known.
        if pci_class and pci_class not in _PCI_CLASS_DISPLAY and not pci_class.startswith("0x03"):
            continue
        did = parse_device_id(device) or 0
        br, hint = branch_for_device_id(did)
        gpus.append(
            PciGpu(
                bdf=child.name,
                vendor="10de",
                device=f"{did:04x}",
                pci_class=pci_class,
                branch=br,
                arch_hint=hint,
            )
        )
    return gpus


def plan_from_gpus(
    gpus: Iterable[PciGpu],
    *,
    main_version: str = "",
    legacy_version: str = "",
) -> SelectPlan:
    gpus = list(gpus)
    pci_ids = [f"{g.vendor}:{g.device}" for g in gpus]
    if not gpus:
        return SelectPlan(
            preferred="none",
            reason="no_nvidia_pci",
            pci_ids=[],
            gpus=[],
            main_version=main_version,
            legacy_version=legacy_version,
        )
    # If any GPU needs legacy, prefer legacy (mixed Maxwell+Turing hosts are rare;
    # loading 580 keeps the old card alive; 620 would leave it dark).
    if any(g.branch == "legacy" for g in gpus):
        hints = sorted({g.arch_hint for g in gpus if g.branch == "legacy" and g.arch_hint})
        return SelectPlan(
            preferred="legacy",
            reason="pci_legacy_arch:" + (",".join(hints) or "pre-turing"),
            pci_ids=pci_ids,
            gpus=gpus,
            main_version=main_version,
            legacy_version=legacy_version,
        )
    hints = sorted({g.arch_hint for g in gpus if g.arch_hint})
    return SelectPlan(
        preferred="main",
        reason="pci_main_arch:" + (",".join(hints) or "turing-or-newer"),
        pci_ids=pci_ids,
        gpus=gpus,
        main_version=main_version,
        legacy_version=legacy_version,
    )


def plan_from_sysfs(
    *,
    sysfs: str | Path = PCI_SYSFS_DEFAULT,
    pin_env: str | Path = PIN_ENV_DEFAULT,
) -> SelectPlan:
    env = read_pin_env(pin_env)
    return plan_from_gpus(
        list_nvidia_gpus_from_sysfs(sysfs),
        main_version=env.get("nvidia_driver_version", ""),
        legacy_version=env.get("nvidia_legacy_driver_version", ""),
    )


def module_stash_path(kver: str, version: str, modules_root: str | Path = "/lib/modules") -> Path:
    return Path(modules_root) / kver / "stickllm-nvidia" / version


def userspace_prefix(version: str, root: str | Path = "/usr/lib/stickllm/nvidia") -> Path:
    return Path(root) / version


def files_identical(src: Path, dst: Path) -> bool:
    """True when dst exists and matches src size + bytes (ISS-328 / NVSEL1)."""
    try:
        if not src.is_file() or not dst.is_file():
            return False
        if src.stat().st_size != dst.stat().st_size:
            return False
    except OSError:
        return False
    # Compare in chunks so large .ko files do not need a full read into memory.
    with src.open("rb") as a, dst.open("rb") as b:
        while True:
            ca = a.read(1024 * 1024)
            cb = b.read(1024 * 1024)
            if ca != cb:
                return False
            if not ca:
                return True


def install_ko_atomic(src: Path, dst: Path) -> str:
    """Install one .ko without writing into a busy destination inode (NVSEL1).

    ``shutil.copy2(src, dst)`` opens *dst* for write and hits ETXTBSY when the
    module is already mapped. Skip when bytes match; otherwise write a sibling
    temp file and ``os.replace`` into place (rename does not rewrite the busy
    inode). If replace still raises ETXTBSY, unlink the directory entry then
    rename (mapped inode stays until unload).

    Returns ``skipped_identical`` or ``installed``.
    """
    if not src.is_file():
        raise FileNotFoundError(f"missing {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if files_identical(src, dst):
        return "skipped_identical"

    tmp = dst.with_name(dst.name + ".stickllm-new")
    try:
        if tmp.exists():
            tmp.unlink()
        shutil.copy2(src, tmp)
        try:
            os.replace(tmp, dst)
        except OSError as exc:
            if getattr(exc, "errno", None) != errno.ETXTBSY:
                raise
            try:
                dst.unlink()
            except FileNotFoundError:
                pass
            os.replace(tmp, dst)
        return "installed"
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def install_modules_from_stash(
    version: str,
    *,
    kver: str,
    modules_root: str | Path = "/lib/modules",
    required: Iterable[str] = ("nvidia.ko", "nvidia-modeset.ko", "nvidia-drm.ko", "nvidia-uvm.ko"),
) -> tuple[str, list[str]]:
    """Copy stash → updates/dkms via atomic install. Returns (active_dir, actions)."""
    stash = module_stash_path(kver, version, modules_root)
    active = Path(modules_root) / kver / "updates" / "dkms"
    active.mkdir(parents=True, exist_ok=True)
    actions: list[str] = []
    for name in required:
        src = stash / name
        act = install_ko_atomic(src, active / name)
        actions.append(f"{name}:{act}")
    peer_src = stash / "nvidia-peermem.ko"
    if peer_src.is_file():
        act = install_ko_atomic(peer_src, active / "nvidia-peermem.ko")
        actions.append(f"nvidia-peermem.ko:{act}")
    return str(stash), actions



def version_for_branch(plan: SelectPlan, branch: str) -> str:
    if branch == "legacy":
        return plan.legacy_version
    if branch == "main":
        return plan.main_version
    return ""


def order_attempts(preferred: str) -> list[str]:
    """Preferred first, then the other baked set, then none."""
    if preferred == "legacy":
        return ["legacy", "main"]
    if preferred == "main":
        return ["main", "legacy"]
    return []


def write_status(result: SelectResult, path: str | Path = STATUS_PATH_DEFAULT) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(result.to_json(), encoding="utf-8", newline="\n")
    os.replace(tmp, p)


def result_none(plan: SelectPlan, reason: str) -> SelectResult:
    return SelectResult(
        schema=SCHEMA,
        version="",
        branch="none",
        preferred=plan.preferred,
        reason=reason,
        pci_ids=list(plan.pci_ids),
        load_ok=False,
    )
