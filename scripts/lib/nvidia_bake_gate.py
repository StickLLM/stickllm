#!/usr/bin/env python3
"""NVIDIA bake gate for StickLLM live images (ISS-245 / NVPIN1).

Fails the bake / smoke when:
  * no nvidia.ko (or .ko.xz) under a shipped kernel's /lib/modules/<kver>/
  * installed / pinned driver version is below Strata cuda12 minimum 575.51

Prints detected kernel + driver versions for the build log.

Callable from the live-build chroot hook, docker-build-live post-lb check,
smoke-iso-verify, and unit tests. No GPU required (chroot-safe).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Strata cuda12 engine pack minimum (plain-words + bake floor).
STRATA_CUDA12_MIN_DRIVER = (575, 51)
STRATA_CUDA12_MIN_DRIVER_STR = "575.51"

_KO_NAMES = ("nvidia.ko", "nvidia.ko.xz", "nvidia.ko.zst")


def parse_driver_tuple(driver_version: str | None) -> tuple[int, ...] | None:
    """Parse '575.57.08' → (575, 57, 8)."""
    ver = (driver_version or "").strip().split()[0] if driver_version else ""
    if not ver:
        return None
    parts: list[int] = []
    for p in ver.split("."):
        if not p.isdigit():
            break
        parts.append(int(p))
    return tuple(parts) if parts else None


def format_driver_tuple(tup: tuple[int, ...] | None) -> str:
    if not tup:
        return ""
    return ".".join(str(x) for x in tup)


def driver_meets_min(
    driver_version: str | None,
    *,
    minimum: tuple[int, ...] = STRATA_CUDA12_MIN_DRIVER,
) -> bool:
    """True when driver_version parses and is >= minimum (default 575.51)."""
    have = parse_driver_tuple(driver_version)
    if have is None:
        return False
    # Compare as equal-length by padding the shorter with zeros.
    n = max(len(have), len(minimum))
    a = have + (0,) * (n - len(have))
    b = minimum + (0,) * (n - len(minimum))
    return a >= b


def _modules_roots(root: Path) -> list[Path]:
    out: list[Path] = []
    for rel in ("lib/modules", "usr/lib/modules"):
        p = root / rel
        if p.is_dir():
            out.append(p)
    return out


def shipped_kernel_versions(root: Path) -> list[str]:
    """Kernel versions present under root's /lib/modules (live image kernels)."""
    found: set[str] = set()
    for base in _modules_roots(root):
        for child in base.iterdir():
            if not child.is_dir():
                continue
            name = child.name
            # Skip empty placeholder dirs; require modules.dep or a kernel/ tree.
            if (child / "modules.dep").is_file() or (child / "modules.dep.bin").is_file():
                found.add(name)
                continue
            if (child / "kernel").is_dir() or (child / "updates").is_dir():
                found.add(name)
    return sorted(found)


def find_nvidia_ko(root: Path, kver: str) -> Path | None:
    """Return path to nvidia.ko for kver under root, or None."""
    for base in _modules_roots(root):
        kdir = base / kver
        if not kdir.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(kdir):
            for name in _KO_NAMES:
                if name in filenames:
                    return Path(dirpath) / name
    return None


def read_pin_env_version(root: Path) -> str:
    env = root / "usr/share/stickllm/nvidia-driver.pin.env"
    if not env.is_file():
        return ""
    text = env.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("nvidia_driver_version="):
            return line.split("=", 1)[1].strip()
    return ""


def read_modinfo_version(ko: Path) -> str:
    """Best-effort modinfo -F version without loading the module."""
    try:
        p = subprocess.run(
            ["modinfo", "-F", "version", str(ko)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        ver = (p.stdout or "").strip().splitlines()
        if ver:
            return ver[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def detect_driver_version(root: Path, ko_paths: list[Path]) -> str:
    """Prefer pin.env, then modinfo on a found .ko."""
    pin = read_pin_env_version(root)
    if pin:
        return pin
    for ko in ko_paths:
        ver = read_modinfo_version(ko)
        if ver:
            return ver
    return ""


@dataclass
class NvidiaBakeGateResult:
    ok: bool
    driver_version: str = ""
    kernel_versions: list[str] = field(default_factory=list)
    modules: dict[str, str] = field(default_factory=dict)  # kver → ko path
    errors: list[str] = field(default_factory=list)
    minimum: str = STRATA_CUDA12_MIN_DRIVER_STR

    def log_lines(self) -> list[str]:
        kvers = ",".join(self.kernel_versions) if self.kernel_versions else "(none)"
        drv = self.driver_version or "(missing)"
        lines = [
            f"STICKLLM NVIDIA bake gate: kernel={kvers} driver={drv} "
            f"(min {self.minimum})"
        ]
        for kver, ko in sorted(self.modules.items()):
            lines.append(f"STICKLLM NVIDIA bake gate: nvidia.ko for {kver}: {ko}")
        for err in self.errors:
            lines.append(f"STICKLLM ERROR: {err}")
        if self.ok:
            lines.append(
                f"STICKLLM NVIDIA bake gate: OK (driver {drv} >= {self.minimum}, "
                f"nvidia.ko present for shipped kernel)"
            )
        else:
            lines.append("STICKLLM NVIDIA bake gate: FAILED")
        return lines


_USERSPACE_LIB_DIRS = ("usr/lib/x86_64-linux-gnu", "usr/lib64", "usr/lib", "lib/x86_64-linux-gnu")


def userspace_driver_versions(root: Path) -> set[str]:
    """Versions of libcuda.so.<v> / libnvidia-ml.so.<v> the .run installed."""
    found: set[str] = set()
    for rel in _USERSPACE_LIB_DIRS:
        d = root / rel
        if not d.is_dir():
            continue
        for child in d.iterdir():
            for stem in ("libcuda.so.", "libnvidia-ml.so."):
                if child.name.startswith(stem):
                    ver = child.name[len(stem):]
                    if ver.count(".") >= 1 and parse_driver_tuple(ver):
                        found.add(ver)
    return found


def verify_nvidia_bake_root(
    root: Path | str,
    *,
    minimum: tuple[int, ...] = STRATA_CUDA12_MIN_DRIVER,
    expect: str = "",
) -> NvidiaBakeGateResult:
    """Verify root filesystem tree (chroot or mounted squash)."""
    root_p = Path(root)
    result = NvidiaBakeGateResult(
        ok=True,
        minimum=format_driver_tuple(minimum) or STRATA_CUDA12_MIN_DRIVER_STR,
    )
    if not root_p.is_dir():
        result.ok = False
        result.errors.append(f"root is not a directory: {root_p}")
        return result

    kvers = shipped_kernel_versions(root_p)
    result.kernel_versions = kvers
    if not kvers:
        result.ok = False
        result.errors.append(
            "no shipped kernel under lib/modules (cannot verify nvidia.ko)"
        )

    ko_paths: list[Path] = []
    for kver in kvers:
        ko = find_nvidia_ko(root_p, kver)
        if ko is None:
            result.ok = False
            result.errors.append(
                f"no nvidia.ko for shipped kernel {kver} under {root_p}/lib/modules"
            )
        else:
            # Store path relative to root when possible for readable logs.
            try:
                rel = ko.relative_to(root_p)
                result.modules[kver] = str(rel).replace("\\", "/")
            except ValueError:
                result.modules[kver] = str(ko).replace("\\", "/")
            ko_paths.append(ko)

    # Also fail if there are zero kernels but a stray nvidia.ko elsewhere was
    # the old loose check — we already errored on empty kvers.

    driver = detect_driver_version(root_p, ko_paths)
    result.driver_version = driver
    if not driver:
        result.ok = False
        result.errors.append(
            "NVIDIA driver version missing "
            "(expected usr/share/stickllm/nvidia-driver.pin.env "
            "or modinfo version on nvidia.ko)"
        )
    elif not driver_meets_min(driver, minimum=minimum):
        result.ok = False
        result.errors.append(
            f"NVIDIA driver {driver} is below Strata cuda12 minimum "
            f"{format_driver_tuple(minimum)} "
            f"(pin/install must be {format_driver_tuple(minimum)}+)"
        )

    smi = root_p / "usr/bin/nvidia-smi"
    if not smi.exists():
        result.ok = False
        result.errors.append("usr/bin/nvidia-smi missing from image")

    if expect:
        # Item 39 / DRVGATE1: the image must carry exactly the pinned driver.
        if driver and driver != expect:
            result.ok = False
            result.errors.append(f"NVIDIA driver {driver} is not the pinned {expect}")
        libs = userspace_driver_versions(root_p)
        if expect not in libs:
            result.ok = False
            seen = ", ".join(sorted(libs)) or "none"
            result.errors.append(
                f"no libcuda.so.{expect} / libnvidia-ml.so.{expect} in the image (found: {seen})"
            )
        for kver, rel in sorted(result.modules.items()):
            mod_ver = read_modinfo_version(root_p / rel)
            if mod_ver and mod_ver != expect:
                result.ok = False
                result.errors.append(f"nvidia.ko for {kver} is version {mod_ver}, pin is {expect}")

    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="StickLLM NVIDIA bake gate (NVPIN1)")
    p.add_argument(
        "--root",
        default="/",
        help="Filesystem root to inspect (chroot, squash mount, or /)",
    )
    p.add_argument(
        "--min",
        default=STRATA_CUDA12_MIN_DRIVER_STR,
        help=f"Minimum driver version (default {STRATA_CUDA12_MIN_DRIVER_STR})",
    )
    p.add_argument(
        "--expect",
        default="",
        help="Exact pinned driver version the image must carry (nvidia-driver.pin VERSION)",
    )
    args = p.parse_args(argv)
    minimum = parse_driver_tuple(args.min) or STRATA_CUDA12_MIN_DRIVER
    result = verify_nvidia_bake_root(args.root, minimum=minimum, expect=args.expect.strip())
    for line in result.log_lines():
        print(line)
        if line.startswith("STICKLLM ERROR") or line.endswith("FAILED"):
            print(line, file=sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
