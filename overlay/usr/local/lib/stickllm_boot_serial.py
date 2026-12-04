"""USB serial of the stick StickLLM booted from (free-trial eligibility key).

Pure stdlib. Used by the gateway (refuse before any request when there is no usable serial)
and by stickllm-sticklink-ensure-identity (the value that is signed and sent).

`read_boot_serial()` returns `(serial, error)`: exactly one is None. Errors:
  no_boot_medium  - cannot tell which disk holds /run/live/medium
  not_usb         - the boot disk is not on the USB bus
  no_serial       - the device reports no serial
  unusable_serial - placeholder / too short / odd characters
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

SYS = Path(os.environ.get("STICKLLM_SYS_ROOT", "/sys"))
MEDIUM_TARGETS = ("/run/live/medium", "/lib/live/mount/medium")
_SERIAL_OK = re.compile(r"^[A-Z0-9][A-Z0-9._:-]{3,63}$")
_PLACEHOLDERS = {"UNKNOWN", "NOSERIAL", "NONE", "NULL", "DEFAULT", "123456789ABC", "0123456789ABCDEF", "1234567890123456"}


def normalize_serial(raw: object) -> str | None:
    """Trim + upper-case; None when the value cannot be a real, usable USB serial."""
    s = re.sub(r"[\x00-\x1f\x7f]", "", str(raw or "")).strip().upper().replace(" ", "")
    if not _SERIAL_OK.match(s):
        return None
    if len(set(s)) < 2 or s in _PLACEHOLDERS:
        return None
    return s


def _run(cmd: list[str]) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
        return (p.stdout or "").strip()
    except Exception:
        return ""


def boot_disk_name() -> str:
    """Kernel name of the whole disk behind the live medium (sdb, not sdb1), or ''."""
    for tgt in MEDIUM_TARGETS:
        src = (_run(["findmnt", "-n", "-o", "SOURCE", "--target", tgt]).splitlines() or [""])[0].strip()
        if not src.startswith("/dev/"):
            continue
        pk = (_run(["lsblk", "-no", "PKNAME", src]).splitlines() or [""])[0].strip()
        return pk or os.path.basename(src)
    return ""


def _udev_props(disk: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for line in _run(["udevadm", "info", "--query=property", f"--name=/dev/{disk}"]).splitlines():
        k, _, v = line.partition("=")
        if k:
            props[k] = v
    return props


def _sysfs_usb_serial(disk: str) -> str:
    try:
        d = (SYS / "block" / disk).resolve()
    except OSError:
        return ""
    for _ in range(12):
        f = d / "serial"
        if f.is_file() and (d / "idVendor").is_file():
            try:
                return f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return ""
        if d.parent == d:
            break
        d = d.parent
    return ""


def read_boot_serial(disk: str | None = None) -> tuple[str | None, str | None]:
    disk = disk or boot_disk_name()
    if not disk or not re.match(r"^[A-Za-z0-9_-]+$", disk):
        return None, "no_boot_medium"
    props = _udev_props(disk)
    if props and props.get("ID_BUS") not in (None, "", "usb"):
        return None, "not_usb"
    raw = props.get("ID_SERIAL_SHORT") or props.get("ID_USB_SERIAL_SHORT") or _sysfs_usb_serial(disk)
    if not str(raw or "").strip():
        return None, "no_serial"
    serial = normalize_serial(raw)
    if serial is None:
        return None, "unusable_serial"
    return serial, None
