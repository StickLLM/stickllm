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
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as updater  # noqa: E402
from ab_image_tool import write_slot_manifest  # noqa: E402


def build(slot_dir: Path, version: str, url: str, seed: bytes, out_dir: Path, min_from: str, notes: str = "") -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    write_slot_manifest(slot_dir, version)
    tar_path = out_dir / f"StickLLM-os-{version}.tar"
    with tarfile.open(tar_path, "w") as tar:
        tar.add(slot_dir / "SLOT-MANIFEST", arcname="SLOT-MANIFEST")
        for rel in updater.SLOT_FILES:
            tar.add(slot_dir / rel, arcname=rel)
    h = hashlib.sha256()
    with open(tar_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    payload = {
        "version": version,
        "os_image_url": url,
        "os_image_sha256": h.hexdigest(),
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
    ap.add_argument("--slot-dir", required=True)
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
    doc = build(Path(a.slot_dir), a.version, a.url, seed, Path(a.out_dir), a.min_from, a.notes)
    print(json.dumps(doc["payload"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
