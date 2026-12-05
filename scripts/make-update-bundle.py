#!/usr/bin/env python3
"""Build a signed StickLLM OS update (what the on-stick updater downloads).

  make-update-bundle.py --slot-dir DIR --version 0.8.17 --url https://.../StickLLM-os-0.8.17.tar \
      --seed-file /path/outside/repo/seed.bin --out-dir out/update-0.8.17 [--min-from 0.8.16]

DIR holds live/vmlinuz, live/initrd.img, live/filesystem.squashfs (the OS slot contents).
Writes OUT/StickLLM-os-<version>.tar and OUT/manifest.json ({"payload":..., "sig":...}).
The signing seed never lives in the repo; this script only reads the file you point at.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as updater  # noqa: E402
from ab_image_tool import write_slot_manifest  # noqa: E402


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_slot_tar(slot_dir: Path, version: str, tar_path: Path) -> None:
    """Rewrite SLOT-MANIFEST for ``version`` (re-hash live/*) and pack the OS update tar."""
    write_slot_manifest(slot_dir, version)
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    if tar_path.exists():
        tar_path.unlink()
    with tarfile.open(tar_path, "w") as tar:
        tar.add(slot_dir / "SLOT-MANIFEST", arcname="SLOT-MANIFEST")
        for rel in updater.SLOT_FILES:
            tar.add(slot_dir / rel, arcname=rel)


def extract_slot_tar(src_tar: Path, dest_dir: Path) -> None:
    """Extract only SLOT-MANIFEST + live/{vmlinuz,initrd.img,filesystem.squashfs}."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(src_tar, "r") as tar:
        members = updater.safe_members(tar)
        tar.extractall(dest_dir, members=members)


def retarget_existing_tar(src_tar: Path, version: str, out_dir: Path) -> Path:
    """Copy OS bits from an existing update tar, rewrite SLOT-MANIFEST to ``version``, re-tar.

    Used when bumping the advertised version without changing squashfs/kernel content.
    Returns the path to ``StickLLM-os-<version>.tar`` under ``out_dir``.
    """
    src_tar = Path(src_tar)
    out_dir = Path(out_dir)
    if not src_tar.is_file():
        raise FileNotFoundError(f"existing tar not found: {src_tar}")
    updater.version_tuple(version)
    out_dir.mkdir(parents=True, exist_ok=True)
    tar_path = out_dir / f"StickLLM-os-{version}.tar"
    with tempfile.TemporaryDirectory(prefix="stickllm-retarget-") as tmp:
        slot = Path(tmp) / "slot"
        extract_slot_tar(src_tar, slot)
        for rel in updater.SLOT_FILES:
            if not (slot / rel).is_file():
                raise FileNotFoundError(f"existing tar missing {rel}")
        # If dest is the same path as src, write to a sibling then replace.
        tmp_tar = Path(tmp) / "out.tar"
        write_slot_tar(slot, version, tmp_tar)
        if tar_path.resolve() == src_tar.resolve():
            shutil.move(str(tmp_tar), str(tar_path))
        else:
            shutil.copy2(tmp_tar, tar_path)
    return tar_path


def build(slot_dir: Path, version: str, url: str, seed: bytes, out_dir: Path, min_from: str, notes: str = "") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tar_path = out_dir / f"StickLLM-os-{version}.tar"
    write_slot_tar(Path(slot_dir), version, tar_path)
    return _sign_tar(tar_path, version, url, seed, out_dir, min_from, notes)


def build_from_existing_tar(
    src_tar: Path,
    version: str,
    url: str,
    seed: bytes,
    out_dir: Path,
    min_from: str,
    notes: str = "",
) -> dict:
    """Resign/retarget an existing OS update tar so SLOT-MANIFEST matches ``version``."""
    out_dir = Path(out_dir)
    tar_path = retarget_existing_tar(src_tar, version, out_dir)
    return _sign_tar(tar_path, version, url, seed, out_dir, min_from, notes)


def _sign_tar(
    tar_path: Path,
    version: str,
    url: str,
    seed: bytes,
    out_dir: Path,
    min_from: str,
    notes: str,
) -> dict:
    digest = _sha256_file(tar_path)
    payload = {
        "version": version,
        "os_image_url": url,
        "os_image_sha256": digest,
        "os_image_bytes": tar_path.stat().st_size,
        "min_version_to_update_from": min_from,
        "data_format": 1,
    }
    if notes:
        payload["notes"] = notes
    doc = updater.sign_manifest(payload, seed)
    (out_dir / "manifest.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--slot-dir", default="", help="slot directory with live/*")
    src.add_argument(
        "--existing-tar",
        default="",
        help="existing StickLLM-os-*.tar to retarget (rewrites SLOT-MANIFEST + re-tars)",
    )
    ap.add_argument("--version", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--seed-file", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--min-from", default="0.8.16")
    ap.add_argument("--notes", default="")
    a = ap.parse_args()
    seed = Path(a.seed_file).read_bytes()
    if len(seed) != 32:
        print("seed file must hold exactly 32 bytes", file=sys.stderr)
        return 2
    if a.existing_tar:
        doc = build_from_existing_tar(
            Path(a.existing_tar), a.version, a.url, seed, Path(a.out_dir), a.min_from, a.notes
        )
    else:
        doc = build(Path(a.slot_dir), a.version, a.url, seed, Path(a.out_dir), a.min_from, a.notes)
    print(json.dumps(doc["payload"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
