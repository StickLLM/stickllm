"""UPLOADZ1: zstd compress helpers + dual SHA256SUMS + publish allow .img.zst."""
from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts" / "lib"
sys.path.insert(0, str(LIB))

import image_upload_compress as C  # noqa: E402


def _publish_mod():
    spec = importlib.util.spec_from_file_location(
        "publish_downloads", ROOT / "scripts" / "publish-downloads.py"
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PD = _publish_mod()


def test_round_trip_compress_decompress(tmp_path):
    raw = tmp_path / "StickLLM-v0.8.29.img"
    # Mix of zeros (sparse-like) and noise so ratio is not pathological.
    raw.write_bytes(b"\x00" * 200_000 + b"stickllm-uploadz1" * 1000 + b"\x00" * 50_000)
    info = C.compress_file(raw, overwrite=True)
    assert Path(info["zst_path"]).is_file()
    assert info["zst_bytes"] < info["raw_bytes"]
    assert info["raw_sha256"] == hashlib.sha256(raw.read_bytes()).hexdigest()

    out = tmp_path / "roundtrip.img"
    back = C.decompress_file(
        Path(info["zst_path"]),
        out,
        overwrite=True,
        expect_raw_sha256=info["raw_sha256"],
    )
    assert out.read_bytes() == raw.read_bytes()
    assert back["raw_sha256"] == info["raw_sha256"]


def test_dual_sha256sums_format_and_parse():
    text = C.format_sha256sums_dual(
        "StickLLM-v0.8.29.img",
        "a" * 64,
        "StickLLM-v0.8.29.img.zst",
        "b" * 64,
    )
    got = C.parse_sha256sums(text)
    assert got["StickLLM-v0.8.29.img"] == "a" * 64
    assert got["StickLLM-v0.8.29.img.zst"] == "b" * 64


def test_publish_allows_img_zst_with_digest_only_raw(tmp_path):
    raw_name = "StickLLM-v0.8.29.img"
    zst_name = raw_name + ".zst"
    payload = b"compressed-img-bytes"
    (tmp_path / zst_name).write_bytes(payload)
    iso = "StickLLM-v0.8.29-ab-source.iso"
    (tmp_path / iso).write_bytes(b"iso-bits")
    raw_sha = "c" * 64
    zst_sha = hashlib.sha256(payload).hexdigest()
    iso_sha = hashlib.sha256(b"iso-bits").hexdigest()
    (tmp_path / "SHA256SUMS").write_text(
        C.format_sha256sums_dual(raw_name, raw_sha, zst_name, zst_sha)
        + f"{iso_sha} *{iso}\n",
        encoding="utf-8",
    )
    plan = PD.plan("0.8.29", tmp_path, "0.8.18")
    names = {f["name"] for f in plan["files"]}
    assert zst_name in names
    assert iso in names
    assert raw_name not in names  # never uploaded
    assert plan["digest_only"] == [
        {"name": raw_name, "sha256": raw_sha, "role": "decompressed-flash"}
    ]
    latest = PD.build_latest(plan, None)
    assert latest["current"]["flash_digests"] == plan["digest_only"]


def test_publish_still_refuses_raw_img_file_in_folder(tmp_path):
    raw_name = "StickLLM-v0.8.29.img"
    zst_name = raw_name + ".zst"
    (tmp_path / raw_name).write_bytes(b"raw")
    (tmp_path / zst_name).write_bytes(b"zst")
    (tmp_path / "SHA256SUMS").write_text(
        C.format_sha256sums_dual(
            raw_name,
            hashlib.sha256(b"raw").hexdigest(),
            zst_name,
            hashlib.sha256(b"zst").hexdigest(),
        ),
        encoding="utf-8",
    )
    with pytest.raises(PD.PublishError, match="raw IMG"):
        PD.plan("0.8.29", tmp_path, "0.8.18")


def test_publish_refuses_raw_img_without_zst_companion(tmp_path):
    iso = "StickLLM-v0.8.29-ab-source.iso"
    (tmp_path / iso).write_bytes(b"iso")
    (tmp_path / "SHA256SUMS").write_text(
        f"{hashlib.sha256(b'iso').hexdigest()} *{iso}\n"
        f"{'d' * 64} *StickLLM-v0.8.29.img\n",
        encoding="utf-8",
    )
    with pytest.raises(PD.PublishError, match="without companion"):
        PD.plan("0.8.29", tmp_path, "0.8.18")


def test_publish_still_refuses_notes(tmp_path):
    iso = "StickLLM-v0.8.29-ab-source.iso"
    (tmp_path / iso).write_bytes(b"iso")
    extra = "notes.txt"
    (tmp_path / extra).write_bytes(b"x")
    (tmp_path / "SHA256SUMS").write_text(
        f"{hashlib.sha256(b'iso').hexdigest()} *{iso}\n"
        f"{hashlib.sha256(b'x').hexdigest()} *{extra}\n",
        encoding="utf-8",
    )
    with pytest.raises(PD.PublishError, match="REFUSED"):
        PD.plan("0.8.29", tmp_path, "0.8.18")


def test_publish_allows_img_xz_without_raw_file(tmp_path):
    """Preferred public object (.img.xz) is uploadable; raw .img must stay off disk."""
    iso = "StickLLM-v0.8.29-ab-source.iso"
    xz = "StickLLM-v0.8.29.img.xz"
    (tmp_path / iso).write_bytes(b"iso")
    (tmp_path / xz).write_bytes(b"x")
    (tmp_path / "SHA256SUMS").write_text(
        f"{hashlib.sha256(b'iso').hexdigest()} *{iso}\n"
        f"{hashlib.sha256(b'x').hexdigest()} *{xz}\n",
        encoding="utf-8",
    )
    plan = PD.plan("0.8.29", tmp_path, "0.8.18")
    assert any(f["name"] == xz for f in plan["files"])


def test_compress_cli_writes_publish_folder(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "compress_cli", ROOT / "scripts" / "compress-image-for-upload.py"
    )
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    img = tmp_path / "StickLLM-v0.8.29.img"
    img.write_bytes(b"\x00" * 80_000 + b"payload")
    iso = tmp_path / "StickLLM-v0.8.29-ab-source.iso"
    iso.write_bytes(b"iso")
    out = tmp_path / "publish"
    rc = cli.main(["--image", str(img), "--out-dir", str(out), "--iso", str(iso)])
    assert rc == 0
    assert (out / "StickLLM-v0.8.29.img.zst").is_file()
    assert not (out / "StickLLM-v0.8.29.img").exists()
    assert (out / iso.name).is_file()
    digests = C.parse_sha256sums((out / "SHA256SUMS").read_text(encoding="utf-8"))
    assert img.name in digests and (img.name + ".zst") in digests
    # Publish plan accepts the folder.
    plan = PD.plan("0.8.29", out, "0.8.18")
    assert any(f["name"].endswith(".img.zst") for f in plan["files"])
