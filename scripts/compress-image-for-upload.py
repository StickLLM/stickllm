#!/usr/bin/env python3
"""UPLOADZ1: compress a baked StickLLM .img (or .iso) for R2 upload.

  python scripts/compress-image-for-upload.py \\
      --image out/v0.8.29/StickLLM-v0.8.29.img \\
      --out-dir out/v0.8.29/publish \\
      [--iso out/v0.8.29/StickLLM-v0.8.29-ab-source.iso]

Writes ``<name>.zst`` and a publish-folder ``SHA256SUMS`` listing **both** the
decompressed flash digest and the ``.zst`` digest. Does not upload, sign, or
touch shipping tags. See scripts/lib/image_upload_compress.py.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import image_upload_compress as C  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, type=Path, help="raw StickLLM-vX.Y.Z.img")
    ap.add_argument(
        "--out-dir",
        required=True,
        type=Path,
        help="publish folder (receives .img.zst + SHA256SUMS; raw .img is NOT copied)",
    )
    ap.add_argument("--iso", type=Path, default=None, help="optional ab-source.iso to include uncompressed")
    ap.add_argument("--level", type=int, default=C.DEFAULT_LEVEL, help="zstd level (default 3)")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)

    image = args.image.resolve()
    if not image.is_file():
        print(f"ERROR: missing {image}", file=sys.stderr)
        return 1
    if not image.name.lower().endswith(".img"):
        print(f"ERROR: --image must be a .img, got {image.name}", file=sys.stderr)
        return 1

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    zst_path = out_dir / (image.name + ".zst")

    try:
        info = C.compress_file(image, zst_path, level=args.level, overwrite=args.overwrite)
    except C.CompressError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    extra: dict[str, str] = {}
    if args.iso is not None:
        iso = args.iso.resolve()
        if not iso.is_file():
            print(f"ERROR: missing {iso}", file=sys.stderr)
            return 1
        dest_iso = out_dir / iso.name
        if dest_iso.resolve() != iso:
            if dest_iso.exists() and not args.overwrite:
                print(f"ERROR: refusing to overwrite {dest_iso}", file=sys.stderr)
                return 1
            shutil.copy2(iso, dest_iso)
        extra[iso.name] = C.sha256_file(dest_iso)

    # Legacy helper still emits .img.zst; preferred GO-4 public object is .img.xz
    # (see D:\\stickllm-build\\drafts\\R2-COMPRESS-DECISIONS.md) via host xz -T0.
    C.write_publish_sha256sums(
        out_dir,
        raw_name=image.name,
        raw_sha=info["raw_sha256"],
        compressed_name=zst_path.name,
        compressed_sha=info["zst_sha256"],
        extra=extra,
    )

    ratio = info["zst_bytes"] / info["raw_bytes"] if info["raw_bytes"] else 0.0
    print(f"raw  {image.name}  {info['raw_bytes']:,}  sha256={info['raw_sha256']}")
    print(f"zst  {zst_path.name}  {info['zst_bytes']:,}  sha256={info['zst_sha256']}  ratio={ratio:.3f}")
    print(f"wrote {out_dir / 'SHA256SUMS'} (dual digests; raw .img not copied into publish folder)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
