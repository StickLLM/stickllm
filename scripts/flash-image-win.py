#!/usr/bin/env python3
"""Flash a raw StickLLM disk image (StickLLM-vX.Y.Z.img) to ONE explicitly identified USB disk on Windows.

Maintainer tool (run elevated). It refuses to write unless every identity check matches:

  python scripts/flash-image-win.py --image E:\\...\\StickLLM-v0.8.16.img --disk 3 \\
      --size-bytes 61865984000 --serial-suffix 6940 --refuse-disk 0 --refuse-disk 2 --i-have-explicit-go

Checks (all must pass): bus is USB; disk number, exact size in bytes and serial suffix match the
arguments; disk is not system/boot; disk is not in --refuse-disk; the disk is blank (no partitions)
unless --allow-nonblank; image fits. Writes the whole image (zeros included), flushes, then reads the
disk back and compares SHA-256 with the image. Logs to --log (default next to the image).
Does not use Set-Disk -IsOffline and does not use a plain FileStream (both fail on these sticks).
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as w
import hashlib
import json
import os
import subprocess
import sys
import time

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
FILE_FLAG_WRITE_THROUGH = 0x80000000
FSCTL_LOCK_VOLUME = 0x00090018
FSCTL_DISMOUNT_VOLUME = 0x00090020
BS = 4 * 1024 * 1024
INVALID = ctypes.c_void_p(-1).value
# v0.8.29+: expanded A0 on Data; refuse sticks smaller than 32 GB (decimal).
MIN_STICK_BYTES = 32 * (1000**3)


class Refuse(Exception):
    pass


def ps_json(script: str):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise Refuse(f"powershell failed: {(r.stderr or r.stdout).strip()[:300]}")
    text = (r.stdout or "").strip()
    if not text:
        return []
    data = json.loads(text)
    return data if isinstance(data, list) else [data]


def disk_info(num: int) -> dict:
    script = (
        "$ErrorActionPreference='Stop'; $d=Get-Disk -Number %d; "
        "$parts=@(Get-Partition -DiskNumber %d -ErrorAction SilentlyContinue).Count; "
        "[pscustomobject]@{Number=$d.Number;FriendlyName=$d.FriendlyName;SerialNumber=$d.SerialNumber;"
        "UniqueId=$d.UniqueId;BusType=$d.BusType.ToString();Size=[int64]$d.Size;"
        "PartitionStyle=$d.PartitionStyle.ToString();IsSystem=$d.IsSystem;IsBoot=$d.IsBoot;"
        "Partitions=$parts} | ConvertTo-Json -Compress" % (num, num)
    )
    rows = ps_json(script)
    if not rows:
        raise Refuse(f"disk {num} not found")
    return rows[0]


def check_identity(d: dict, a: argparse.Namespace, image_size: int) -> None:
    ident = f"{d.get('SerialNumber') or ''} {d.get('UniqueId') or ''}".strip()
    if int(d["Number"]) != a.disk:
        raise Refuse("disk number differs")
    if int(d["Number"]) in a.refuse_disk or int(d["Number"]) == 0:
        raise Refuse(f"disk {d['Number']} is on the refuse list")
    if str(d.get("BusType", "")).lower() != "usb":
        raise Refuse(f"bus is {d.get('BusType')}, expected USB")
    if int(d["Size"]) != a.size_bytes:
        raise Refuse(f"size is {d['Size']}, expected {a.size_bytes}")
    if not ident.replace(" ", "").upper().find(a.serial_suffix.upper()) >= 0:
        raise Refuse("serial/unique id does not contain the expected suffix")
    if d.get("IsSystem") or d.get("IsBoot"):
        raise Refuse("disk is a system or boot disk")
    if not a.allow_nonblank and int(d.get("Partitions") or 0) != 0:
        raise Refuse(f"disk has {d.get('Partitions')} partition(s); expected blank")
    if image_size > int(d["Size"]):
        raise Refuse("image is larger than the disk")
    if int(d["Size"]) < MIN_STICK_BYTES:
        raise Refuse(
            f"This USB stick is too small ({int(d['Size'])} bytes). "
            "StickLLM needs a 32 GB or larger USB stick."
        )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--disk", type=int, required=True)
    ap.add_argument("--size-bytes", type=int, required=True)
    ap.add_argument("--serial-suffix", required=True)
    ap.add_argument("--refuse-disk", type=int, action="append", default=[])
    ap.add_argument("--allow-nonblank", action="store_true")
    ap.add_argument(
        "--no-verify",
        action="store_true",
        help="REFUSED: full SHA-256 read-back is required (ISS-193). Kept only so old flags error clearly.",
    )
    ap.add_argument("--check-only", action="store_true", help="identity checks only; write nothing")
    ap.add_argument("--i-have-explicit-go", action="store_true")
    ap.add_argument("--log")
    a = ap.parse_args()
    if a.no_verify:
        print("REFUSE: --no-verify is not allowed; full SHA-256 read-back is required (ISS-193)", flush=True)
        return 3

    log_path = a.log or os.path.join(os.path.dirname(os.path.abspath(a.image)), "flash-image.log")

    def log(msg: str) -> None:
        print(msg, flush=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")

    try:
        if not os.path.isfile(a.image):
            raise Refuse("image missing")
        total = os.path.getsize(a.image)
        d = disk_info(a.disk)
        log(
            f"Disk{d['Number']} {d.get('FriendlyName')} bus={d.get('BusType')} size={d['Size']} "
            f"style={d.get('PartitionStyle')} partitions={d.get('Partitions')} serial=...{str(d.get('SerialNumber') or '')[-4:]}"
        )
        check_identity(d, a, total)
        log("identity checks passed")
        if a.check_only:
            return 0
        if not a.i_have_explicit_go:
            raise Refuse("--i-have-explicit-go not given")
        if not ctypes.windll.shell32.IsUserAnAdmin():
            raise Refuse("must run elevated")
    except Refuse as exc:
        log(f"REFUSE: {exc}")
        return 3

    num = a.disk
    dev = rf"\\.\PhysicalDrive{num}"
    sha_img = hashlib.sha256()
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]
    k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.FlushFileBuffers.argtypes = [ctypes.c_void_p]

    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"$ErrorActionPreference='SilentlyContinue'; Set-Disk -Number {num} -IsReadOnly $false; "
         f"Clear-Disk -Number {num} -RemoveData -RemoveOEM -Confirm:$false; Start-Sleep -Seconds 3"],
        check=False,
    )
    d2 = disk_info(num)
    try:
        check_identity(d2, a, total)  # still the same disk after the clear
    except Refuse as exc:
        if "partition" not in str(exc):
            log(f"REFUSE after clear: {exc}")
            return 3

    def opener(share: int, access: int):
        h = k32.CreateFileW(dev, access, share, None, OPEN_EXISTING, FILE_FLAG_WRITE_THROUGH, None)
        if h in (None, INVALID, -1):
            return None
        return h

    handle = opener(0, GENERIC_READ | GENERIC_WRITE) or opener(FILE_SHARE_READ | FILE_SHARE_WRITE, GENERIC_READ | GENERIC_WRITE)
    if handle is None:
        log(f"REFUSE: cannot open {dev} err={ctypes.get_last_error()}")
        return 3
    ret = w.DWORD(0)
    for part in range(1, 16):
        vh = k32.CreateFileW(rf"\\.\Harddisk{num}Partition{part}", GENERIC_READ | GENERIC_WRITE,
                             FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None)
        if vh in (None, INVALID, -1):
            continue
        k32.DeviceIoControl(vh, FSCTL_LOCK_VOLUME, None, 0, None, 0, ctypes.byref(ret), None)
        k32.DeviceIoControl(vh, FSCTL_DISMOUNT_VOLUME, None, 0, None, 0, ctypes.byref(ret), None)
        k32.CloseHandle(vh)

    log(f"writing {a.image} ({total / 1e9:.2f} GB) to {dev}")
    written = 0
    t0 = time.time()
    last_log = t0
    min_rate_mbs = None
    try:
        with open(a.image, "rb") as src:
            while True:
                chunk = src.read(BS)
                if not chunk:
                    break
                sha_img.update(chunk)
                payload = len(chunk)
                if payload % 512:
                    chunk += b"\x00" * (512 - payload % 512)
                buf = ctypes.create_string_buffer(chunk, len(chunk))
                done = w.DWORD(0)
                t_chunk = time.time()
                if not k32.WriteFile(handle, buf, len(chunk), ctypes.byref(done), None):
                    log(f"FAIL WriteFile at {written}: err={ctypes.get_last_error()}")
                    return 4
                if done.value != len(chunk):
                    log(f"FAIL short WriteFile at {written}: wrote {done.value} of {len(chunk)}")
                    return 4
                written += payload
                now = time.time()
                chunk_s = max(now - t_chunk, 0.001)
                chunk_rate = (payload / 1e6) / chunk_s
                if min_rate_mbs is None or chunk_rate < min_rate_mbs:
                    min_rate_mbs = chunk_rate
                if chunk_rate < 1.0:
                    log(f"WARN slow write {chunk_rate:.2f} MB/s at offset {written} (possible USB stall)")
                if now - last_log >= 5.0 or written % (256 * 1024 * 1024) < BS:
                    rate = written / 1e6 / max(now - t0, 0.001)
                    log(f"{100.0 * min(written, total) / total:5.1f}%  {rate:.1f} MB/s (chunk {chunk_rate:.1f})")
                    last_log = now
        if written != total:
            log(f"FAIL write size {written} != image {total}")
            return 4
        if not k32.FlushFileBuffers(handle):
            log(f"FAIL FlushFileBuffers err={ctypes.get_last_error()}")
            return 4
    finally:
        k32.CloseHandle(handle)
    write_s = max(time.time() - t0, 0.001)
    log(
        f"write finished in {write_s:.0f}s; avg {total / 1e6 / write_s:.1f} MB/s; "
        f"min chunk {min_rate_mbs or 0:.2f} MB/s; image sha256 {sha_img.hexdigest()}"
    )

    # ISS-193: full SHA-256 read-back of the written range is required. Layout-only checks hide corruption.
    rh = opener(FILE_SHARE_READ | FILE_SHARE_WRITE, GENERIC_READ)
    if rh is None:
        log(f"FAIL: cannot reopen for verify err={ctypes.get_last_error()}")
        return 5
    sha_dev = hashlib.sha256()
    left = total
    read = 0
    t1 = time.time()
    last_log = t1
    buf = ctypes.create_string_buffer(BS)
    try:
        while left > 0:
            n = min(BS, left)
            want = n + (-n % 512)
            done = w.DWORD(0)
            if not k32.ReadFile(rh, buf, want, ctypes.byref(done), None):
                log(f"FAIL ReadFile verify err={ctypes.get_last_error()} at {read} left={left}")
                return 5
            if done.value < n:
                log(f"FAIL short ReadFile verify at {read}: got {done.value} want {n}")
                return 5
            sha_dev.update(buf.raw[:n])
            left -= n
            read += n
            now = time.time()
            if now - last_log >= 5.0:
                rate = read / 1e6 / max(now - t1, 0.001)
                log(f"verify {100.0 * read / total:5.1f}%  {rate:.1f} MB/s")
                last_log = now
    finally:
        k32.CloseHandle(rh)
    ok = sha_dev.hexdigest().lower() == sha_img.hexdigest().lower()
    log(f"readback sha256 {sha_dev.hexdigest()} ({time.time() - t1:.0f}s) match={ok}")
    if not ok:
        log("FAIL readback mismatch — stick contents differ from image; do not boot/ship")
        return 5
    log("OK flash verified (full SHA-256 read-back of written range)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
