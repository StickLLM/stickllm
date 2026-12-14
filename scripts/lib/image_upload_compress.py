"""UPLOADZ1 / R2-COMPRESS-DECISIONS: compress StickLLM flash images for R2 upload.

Bake still produces a raw ``StickLLM-vX.Y.Z.img``. Before GO-4 publish, compress
it (preferred: ``.img.xz`` for Rufus + balenaEtcher; legacy ``.img.zst``) and
write a publish-folder SHA256SUMS that lists **both**:

  <sha256> *StickLLM-vX.Y.Z.img        # decompressed / flash bytes
  <sha256> *StickLLM-vX.Y.Z.img.xz     # object stored on R2 (preferred)

``publish-downloads.py`` accepts ``*.img.xz`` / ``*.img.zst`` (and ISO) but
refuses a raw ``*.img``. Consumers flash ``.img.xz`` directly (Rufus DD /
Etcher / ``xzcat | dd``); no mandatory unpack step for xz.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

try:
    import zstandard as zstd
except ImportError:  # pragma: no cover - exercised only when deps missing
    zstd = None  # type: ignore

CHUNK = 1 << 20
DEFAULT_LEVEL = 3
SHA_LINE = re.compile(
    r"^([0-9a-fA-F]{64})\s+\*?(.+)$"
)


class CompressError(RuntimeError):
    pass


def require_zstd():
    if zstd is None:
        raise CompressError(
            "python module 'zstandard' is required "
            "(pip install zstandard, or use a host that has it)"
        )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compressed_name(raw: Path) -> Path:
    name = raw.name
    if name.endswith(".zst"):
        raise CompressError(f"{raw} is already .zst")
    return raw.with_name(name + ".zst")


def raw_name_from_compressed(compressed: Path) -> Path:
    name = compressed.name
    if not name.endswith(".zst"):
        raise CompressError(f"{compressed} does not end with .zst")
    return compressed.with_name(name[:-4])


def compress_file(
    src: Path,
    dest: Path | None = None,
    *,
    level: int = DEFAULT_LEVEL,
    overwrite: bool = False,
) -> dict:
    """Compress ``src`` to zstd. Returns sizes and both digests."""
    require_zstd()
    src = Path(src)
    if not src.is_file():
        raise CompressError(f"missing {src}")
    out = Path(dest) if dest is not None else compressed_name(src)
    if out.exists() and not overwrite:
        raise CompressError(f"refusing to overwrite {out}")
    raw_sha = sha256_file(src)
    cctx = zstd.ZstdCompressor(level=level)
    written = 0
    h_out = hashlib.sha256()
    with open(src, "rb") as inf, open(out, "wb") as outf, cctx.stream_writer(outf) as compressor:
        while True:
            chunk = inf.read(CHUNK)
            if not chunk:
                break
            compressor.write(chunk)
            written += len(chunk)
    # Re-hash compressed file (stream_writer may buffer; file is complete after close).
    zst_sha = sha256_file(out)
    return {
        "raw_path": str(src),
        "zst_path": str(out),
        "raw_bytes": src.stat().st_size,
        "zst_bytes": out.stat().st_size,
        "raw_sha256": raw_sha,
        "zst_sha256": zst_sha,
        "level": level,
        "bytes_read": written,
    }


def decompress_file(
    src: Path,
    dest: Path | None = None,
    *,
    overwrite: bool = False,
    expect_raw_sha256: str | None = None,
) -> dict:
    """Decompress ``src`` (.zst) to raw. Optionally verify decompressed sha256."""
    require_zstd()
    src = Path(src)
    if not src.is_file():
        raise CompressError(f"missing {src}")
    out = Path(dest) if dest is not None else raw_name_from_compressed(src)
    if out.exists() and not overwrite:
        raise CompressError(f"refusing to overwrite {out}")
    zst_sha = sha256_file(src)
    dctx = zstd.ZstdDecompressor()
    with open(src, "rb") as inf, open(out, "wb") as outf, dctx.stream_reader(inf) as reader:
        while True:
            chunk = reader.read(CHUNK)
            if not chunk:
                break
            outf.write(chunk)
    raw_sha = sha256_file(out)
    if expect_raw_sha256 and raw_sha.lower() != expect_raw_sha256.lower():
        out.unlink(missing_ok=True)
        raise CompressError(
            f"decompressed sha256 {raw_sha} != expected {expect_raw_sha256}"
        )
    return {
        "zst_path": str(src),
        "raw_path": str(out),
        "zst_bytes": src.stat().st_size,
        "raw_bytes": out.stat().st_size,
        "zst_sha256": zst_sha,
        "raw_sha256": raw_sha,
    }


def format_sha256sums_dual(raw_name: str, raw_sha: str, compressed_name: str, compressed_sha: str) -> str:
    """GNU coreutils-style binary mode lines for both artefacts."""
    return (
        f"{raw_sha.lower()} *{raw_name}\n"
        f"{compressed_sha.lower()} *{compressed_name}\n"
    )


def parse_sha256sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = SHA_LINE.match(line)
        if not m:
            continue
        out[m.group(2).lstrip("*")] = m.group(1).lower()
    return out


def write_publish_sha256sums(
    folder: Path,
    *,
    raw_name: str,
    raw_sha: str,
    compressed_name: str,
    compressed_sha: str,
    extra: dict[str, str] | None = None,
    # Back-compat kw aliases used by older call sites / tests:
    zst_name: str | None = None,
    zst_sha: str | None = None,
) -> Path:
    """Write folder/SHA256SUMS with dual img digests plus any extra ISO lines."""
    folder = Path(folder)
    c_name = compressed_name if zst_name is None else zst_name
    c_sha = compressed_sha if zst_sha is None else zst_sha
    lines = [format_sha256sums_dual(raw_name, raw_sha, c_name, c_sha).rstrip("\n")]
    for name, digest in sorted((extra or {}).items()):
        lines.append(f"{digest.lower()} *{name}")
    path = folder / "SHA256SUMS"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def is_upload_compressed_name(name: str) -> bool:
    lower = name.lower()
    return (
        lower.endswith(".img.xz")
        or lower.endswith(".img.zst")
        or lower.endswith(".iso.zst")
        or lower.endswith(".iso.xz")
    )
