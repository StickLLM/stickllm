#!/usr/bin/env python3
"""CRED1 / ISS-225: refuse shipped artefacts with hardcoded/default credentials.

Scans (any combination):
  --overlay   product overlay tree (default: overlay/)
  --squashfs  extracted filesystem.squashfs (or path to squashfs + 7z/unsquashfs)
  --tar       StickLLM-os-*.tar update bundle
  --iso       StickLLM-v*.iso (extracts live/filesystem.squashfs via 7z when available)

Fails (exit 1) when:
  - /etc/shadow has a password hash ($…) for root/stickllm/user
  - PermitEmptyPasswords yes
  - stickllm-ssh-bootstrap hardcodes echo 'stickllm:…' | chpasswd (non-$PASS)
  - stickllm-ssh.service lacks ConditionKernelCommandLine=stickllm.ssh
  - GRUB shipping menu 1 linux line contains stickllm.ssh (boot/grub-ab.cfg in overlay/repo)

Per-boot Test/Terminal passwords are allowed only behind stickllm.ssh.
Never prints password material.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTERACTIVE = ("root", "stickllm", "user")


class CredFail(Exception):
    pass


def native_path(p: Path | str) -> Path:
    """Map Git Bash / MSYS paths (/e/foo) to Win32 paths for native Python/7z."""
    s = os.fspath(p)
    if os.name == "nt" and len(s) >= 3 and s[0] in "/\\" and s[2] in "/\\" and s[1].isalpha():
        return Path(f"{s[1].upper()}:{os.sep}{s[3:].replace('/', os.sep)}")
    return Path(s)


def fix_temp_env() -> None:
    """TMPDIR from Git Bash is often /e/...; Win32 tempfile/7z need E:\\..."""
    if os.name != "nt":
        return
    for key in ("TMPDIR", "TEMP", "TMP"):
        val = os.environ.get(key)
        if val:
            os.environ[key] = str(native_path(val))


def _read(path: Path) -> bytes:
    return path.read_bytes()


def check_shadow(data: bytes, label: str) -> list[str]:
    bad: list[str] = []
    for line in data.splitlines():
        if not line or line.startswith(b"#"):
            continue
        parts = line.split(b":")
        if len(parts) < 2:
            continue
        user = parts[0].decode("ascii", "replace")
        field = parts[1]
        if user in INTERACTIVE and field.startswith(b"$"):
            bad.append(f"{label}: {user} has a password hash in shadow (forbidden in ship)")
    return bad


def check_sshd_dropin(data: bytes, label: str) -> list[str]:
    bad: list[str] = []
    if re.search(rb"(?im)^\s*PermitEmptyPasswords\s+yes\b", data):
        bad.append(f"{label}: PermitEmptyPasswords yes")
    return bad


def check_bootstrap(data: bytes, label: str) -> list[str]:
    bad: list[str] = []
    text = data.decode("utf-8", "replace")
    if re.search(r"echo ['\"]stickllm:[^$'\"]+['\"]\s*\|\s*chpasswd", text):
        bad.append(f"{label}: hardcoded chpasswd literal (use $PASS only)")
    if "/run/stickllm" not in text and "ssh-password.txt" in text:
        bad.append(f"{label}: password file path unexpected")
    return bad


def check_ssh_unit(data: bytes, label: str) -> list[str]:
    bad: list[str] = []
    if b"ConditionKernelCommandLine=stickllm.ssh" not in data:
        bad.append(f"{label}: missing ConditionKernelCommandLine=stickllm.ssh")
    return bad


def check_grub_menu1(text: str, label: str) -> list[str]:
    bad: list[str] = []
    m = re.search(r'menuentry "1[^\"]*"\s*\{([\s\S]*?)\n\}', text)
    if not m:
        # isolinux / alternate — warn but look for default shipping entry
        if "stickllm.chat" in text and "menuentry \"1" not in text:
            return bad
        bad.append(f"{label}: could not find GRUB menuentry 1")
        return bad
    body = m.group(1)
    linux = re.search(r"linux\s+[^\n]+", body)
    line = linux.group(0) if linux else ""
    if "stickllm.ssh" in line:
        bad.append(f"{label}: shipping menu 1 enables stickllm.ssh")
    return bad


def scan_root(root: Path, label: str) -> list[str]:
    bad: list[str] = []
    shadow = root / "etc" / "shadow"
    if shadow.is_file():
        bad.extend(check_shadow(_read(shadow), f"{label}:etc/shadow"))
    conf = root / "etc" / "ssh" / "sshd_config.d" / "stickllm.conf"
    if conf.is_file():
        bad.extend(check_sshd_dropin(_read(conf), f"{label}:sshd stickllm.conf"))
    boot = root / "usr" / "local" / "bin" / "stickllm-ssh-bootstrap"
    if boot.is_file():
        bad.extend(check_bootstrap(_read(boot), f"{label}:stickllm-ssh-bootstrap"))
    unit = root / "etc" / "systemd" / "system" / "stickllm-ssh.service"
    if unit.is_file():
        bad.extend(check_ssh_unit(_read(unit), f"{label}:stickllm-ssh.service"))
    return bad


def extract_squash_files(squash: Path, dest: Path, rels: list[str]) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    seven = shutil.which("7z") or str(Path(r"C:\Program Files\7-Zip\7z.exe"))
    unsquash = shutil.which("unsquashfs")
    if Path(seven).is_file() or shutil.which("7z"):
        exe = seven if Path(seven).is_file() else "7z"
        for rel in rels:
            subprocess.run(
                [exe, "e", "-y", f"-o{dest}", str(squash), rel],
                capture_output=True,
                text=True,
            )
        # 7z dumps basenames into dest; rebuild tree
        root = dest / "root"
        root.mkdir(exist_ok=True)
        mapping = {
            "shadow": root / "etc" / "shadow",
            "stickllm.conf": root / "etc" / "ssh" / "sshd_config.d" / "stickllm.conf",
            "stickllm-ssh-bootstrap": root / "usr" / "local" / "bin" / "stickllm-ssh-bootstrap",
            "stickllm-ssh.service": root / "etc" / "systemd" / "system" / "stickllm-ssh.service",
        }
        for name, target in mapping.items():
            hits = list(dest.glob(name))
            if hits:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(hits[0].read_bytes())
        return root
    if unsquash:
        subprocess.run(
            [unsquash, "-d", str(dest / "root"), "-e", "-f", str(squash)] + rels,
            check=False,
        )
        return dest / "root"
    raise CredFail("need 7z or unsquashfs to scan squashfs")


RELS = [
    "etc/shadow",
    "etc/ssh/sshd_config.d/stickllm.conf",
    "usr/local/bin/stickllm-ssh-bootstrap",
    "etc/systemd/system/stickllm-ssh.service",
]


def scan_squashfs(path: Path, label: str) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="cred1-sq-") as tmp:
        root = extract_squash_files(path, Path(tmp), RELS)
        return scan_root(root, label)


def scan_tar(path: Path, label: str) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="cred1-tar-") as tmp:
        tdir = Path(tmp)
        with tarfile.open(path, "r:") as tar:
            members = {m.name: m for m in tar.getmembers()}
            sq_name = "live/filesystem.squashfs"
            if sq_name not in members:
                raise CredFail(f"{label}: missing {sq_name}")
            tar.extract(members[sq_name], path=tdir)
        return scan_squashfs(tdir / sq_name, label)


def scan_iso(path: Path, label: str) -> list[str]:
    seven = shutil.which("7z") or str(Path(r"C:\Program Files\7-Zip\7z.exe"))
    if not Path(seven).is_file() and not shutil.which("7z"):
        raise CredFail("7z required to scan ISO")
    exe = seven if Path(seven).is_file() else "7z"
    iso = native_path(path)
    if not iso.is_file():
        raise CredFail(f"{label}: ISO not found at {iso} (from {path})")
    with tempfile.TemporaryDirectory(prefix="cred1-iso-") as tmp:
        tdir = Path(tmp)
        # Windows 7-Zip often wants backslash member paths; try both.
        last_err = ""
        for member in ("live/filesystem.squashfs", r"live\filesystem.squashfs"):
            proc = subprocess.run(
                [exe, "e", "-y", f"-o{tdir}", str(iso), member],
                capture_output=True,
                text=True,
                check=False,
            )
            hits = list(tdir.glob("filesystem.squashfs"))
            if hits:
                return scan_squashfs(hits[0], label)
            last_err = (proc.stderr or proc.stdout or "").strip()
        detail = f" ({last_err[-200:]})" if last_err else ""
        raise CredFail(f"{label}: could not extract live/filesystem.squashfs{detail}")


def main() -> int:
    fix_temp_env()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--overlay", type=Path, default=ROOT / "overlay")
    ap.add_argument("--grub", type=Path, default=ROOT / "boot" / "grub-ab.cfg")
    ap.add_argument("--squashfs", type=Path, action="append", default=[])
    ap.add_argument("--tar", type=Path, action="append", default=[])
    ap.add_argument("--iso", type=Path, action="append", default=[])
    ap.add_argument("--img-skip", action="store_true", help="reserved")
    args = ap.parse_args()

    bad: list[str] = []
    # Overlay always (pre-bake)
    if args.overlay.is_dir():
        bad.extend(scan_root(args.overlay, "overlay"))
        # overlay may not have etc/shadow (lives in squash only) — OK
    if args.grub.is_file():
        bad.extend(check_grub_menu1(args.grub.read_text(encoding="utf-8", errors="replace"), "grub-ab.cfg"))

    try:
        for p in args.squashfs:
            bad.extend(scan_squashfs(native_path(p), f"squashfs:{Path(p).name}"))
        for p in args.tar:
            bad.extend(scan_tar(native_path(p), f"tar:{Path(p).name}"))
        for p in args.iso:
            bad.extend(scan_iso(native_path(p), f"iso:{Path(p).name}"))
    except CredFail as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1

    # Overlay bootstrap/unit required
    boot = args.overlay / "usr" / "local" / "bin" / "stickllm-ssh-bootstrap"
    unit = args.overlay / "etc" / "systemd" / "system" / "stickllm-ssh.service"
    if not boot.is_file():
        bad.append("overlay missing stickllm-ssh-bootstrap")
    if not unit.is_file():
        bad.append("overlay missing stickllm-ssh.service")

    if bad:
        print("REFUSED: credential / SSH gating check failed:", file=sys.stderr)
        for b in bad:
            print(f"  - {b}", file=sys.stderr)
        return 1
    print("CRED1: no hardcoded/default ship credentials; SSH generator gated by stickllm.ssh.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
