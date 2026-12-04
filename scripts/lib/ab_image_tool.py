#!/usr/bin/env python3
"""Helpers for assembling the v0.8.16 A/B disk image (run inside the build container).

  sfdisk-script                 print the sfdisk input for the partition plan
  offsets                       print shell assignments (byte offsets/sizes per partition)
  grubenv OUT                   write the initial 1024-byte grubenv
  slot-manifest DIR VERSION     write DIR/SLOT-MANIFEST for live/{vmlinuz,initrd.img,filesystem.squashfs}
  validate JSON [DEVICE_BYTES]  compare `sfdisk -J` output with the plan; exit 1 on a mismatch
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))

import stickllm_layout as layout  # noqa: E402

SLOT_FILES = ("live/vmlinuz", "live/initrd.img", "live/filesystem.squashfs")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                return h.hexdigest()
            h.update(chunk)


def write_slot_manifest(root: Path, version: str) -> dict:
    files = {rel: sha256_file(root / rel) for rel in SLOT_FILES}
    doc = {"version": version, "files": files}
    (root / "SLOT-MANIFEST").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return doc


def offsets() -> list[str]:
    lines = [f"IMAGE_BYTES={layout.image_bytes()}"]
    for p in layout.plan():
        n = p["number"]
        lines.append(f"P{n}_OFFSET={p['start_mib'] * layout.MIB}")
        lines.append(f"P{n}_BYTES={p['size_mib'] * layout.MIB}")
        lines.append(f"P{n}_LABEL={p['label']}")
    return lines


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "sfdisk-script":
        sys.stdout.write(layout.sfdisk_script())
    elif cmd == "offsets":
        print("\n".join(offsets()))
    elif cmd == "grubenv" and len(argv) == 2:
        Path(argv[1]).write_bytes(layout.render_grubenv(layout.initial_env()))
    elif cmd == "slot-manifest" and len(argv) == 3:
        write_slot_manifest(Path(argv[1]), argv[2])
    elif cmd == "validate" and len(argv) in (2, 3):
        doc = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        size = int(argv[2]) if len(argv) == 3 else None
        problems = layout.validate_table(doc, size) + layout.label_problems()
        for line in problems:
            print("PROBLEM:", line)
        print("layout ok" if not problems else "layout MISMATCH")
        return 1 if problems else 0
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
