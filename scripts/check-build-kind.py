#!/usr/bin/env python3
"""ISS-302 / KIND1: the built image must carry the build kind asked for with build.sh --kind.

Reads etc/stickllm/build-kind and etc/stickllm/release-no-maintenance-ssh from the
live/filesystem.squashfs inside the ISO (or from a squashfs directly) and fails unless:
  release: build-kind is "release" and the release-no-maintenance-ssh marker exists
  lab:     build-kind is "lab" and the marker is absent

  check-build-kind.py --iso out/v0.8.26/StickLLM-v0.8.26-ab-source.iso --expect release
  check-build-kind.py --squashfs filesystem.squashfs --expect lab
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIND_REL = "etc/stickllm/build-kind"
MARKER_REL = "etc/stickllm/release-no-maintenance-ssh"
KINDS = ("lab", "release")


class KindError(RuntimeError):
    pass


def verdict(kind_text: str | None, marker_present: bool, expect: str) -> list[str]:
    """Problems found (empty = pass)."""
    if expect not in KINDS:
        return [f"expected kind must be lab or release, got {expect!r}"]
    bad = []
    got = (kind_text or "").strip()
    if kind_text is None:
        bad.append(f"{KIND_REL} is missing from the squashfs")
    elif got != expect:
        bad.append(f"{KIND_REL} is {got!r}, expected {expect!r}")
    if expect == "release" and not marker_present:
        bad.append(f"{MARKER_REL} is missing (release images must disable maintenance SSH)")
    if expect == "lab" and marker_present:
        bad.append(f"{MARKER_REL} is present in a lab image")
    return bad


def _seven() -> str:
    for cand in (shutil.which("7z"), r"C:\Program Files\7-Zip\7z.exe"):
        if cand and Path(cand).is_file():
            return cand
    raise KindError("7-Zip (7z) is required to read the ISO and squashfs")


def _extract(archive: Path, member: str, dest: Path) -> Path | None:
    """Extract one member by basename into dest; None when it is not in the archive."""
    exe = _seven()
    name = Path(member).name
    for m in (member, member.replace("/", "\\")):
        subprocess.run([exe, "e", "-y", f"-o{dest}", str(archive), m],
                       capture_output=True, text=True, check=False)
        hit = dest / name
        if hit.is_file():
            return hit
    return None


def read_squashfs(squash: Path) -> tuple[str | None, bool]:
    if not squash.is_file():
        raise KindError(f"squashfs not found: {squash}")
    with tempfile.TemporaryDirectory(prefix="kind-sq-") as tmp:
        d = Path(tmp)
        kind = _extract(squash, KIND_REL, d / "k")
        marker = _extract(squash, MARKER_REL, d / "m")
        text = kind.read_text(encoding="utf-8", errors="replace") if kind else None
        return text, marker is not None


def read_iso(iso: Path, tmp_dir: Path | None = None) -> tuple[str | None, bool]:
    if not iso.is_file():
        raise KindError(f"ISO not found: {iso}")
    with tempfile.TemporaryDirectory(prefix="kind-iso-", dir=str(tmp_dir) if tmp_dir else None) as tmp:
        squash = _extract(iso, "live/filesystem.squashfs", Path(tmp))
        if squash is None:
            raise KindError(f"{iso.name}: could not extract live/filesystem.squashfs")
        return read_squashfs(squash)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--iso", type=Path)
    src.add_argument("--squashfs", type=Path)
    ap.add_argument("--expect", required=True, choices=KINDS)
    a = ap.parse_args(argv)
    try:
        kind, marker = read_iso(a.iso) if a.iso else read_squashfs(a.squashfs)
    except KindError as exc:
        print(f"BUILD_KIND_CHECK FAIL: {exc}", file=sys.stderr)
        return 1
    bad = verdict(kind, marker, a.expect)
    label = (a.iso or a.squashfs).name
    if bad:
        for line in bad:
            print(f"BUILD_KIND_CHECK FAIL {label}: {line}", file=sys.stderr)
        return 1
    print(f"BUILD_KIND_CHECK PASS {label}: build-kind={kind.strip()} "
          f"release-no-maintenance-ssh={'present' if marker else 'absent'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
