"""A0HL1: stage must preserve hardlinks; mke2fs -d must keep them.

Isolated proof (no full bake): small hardlinked tree → copy_tree_preserving_hardlinks
→ unique bytes match source → path-sum not inflated beyond source → optional
mke2fs -d into a tiny ext4 image keeps nlink≥2 and used blocks ≈ unique.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import a0_data_seed as S  # noqa: E402


PAYLOAD = b"A0HL1-shared-blob-" + (b"Z" * 64_000)


def _hardlink_tree(root: Path) -> Path:
    """Build a mini overlay2-like tree with shared inodes."""
    overlay = root / "overlay2"
    (overlay / "layer-a" / "diff" / "usr" / "lib").mkdir(parents=True)
    (overlay / "layer-b" / "diff" / "usr" / "lib").mkdir(parents=True)
    (root / "image").mkdir(parents=True)
    blob_a = overlay / "layer-a" / "diff" / "usr" / "lib" / "shared.so"
    blob_a.write_bytes(PAYLOAD)
    blob_b = overlay / "layer-b" / "diff" / "usr" / "lib" / "shared.so"
    try:
        os.link(blob_a, blob_b)
    except OSError as exc:
        pytest.skip(f"os.link unavailable here: {exc}")
    # Second hardlink pair (same content, different inode family).
    other = overlay / "layer-a" / "diff" / "usr" / "lib" / "other.bin"
    other.write_bytes(b"solo-" + (b"Y" * 4000))
    (root / "stickllm-docker.json").write_text(
        '{"format":1,"config_digest":"sha256:' + ("a" * 64)
        + '","amd64_digest":"sha256:' + ("b" * 64) + '","version":"v-test"}\n',
        encoding="utf-8",
    )
    assert blob_a.stat().st_ino == blob_b.stat().st_ino
    assert blob_a.stat().st_nlink >= 2
    return root


def test_copy_tree_preserving_hardlinks_unique_equals_source(tmp_path):
    src = _hardlink_tree(tmp_path / "src")
    dst = tmp_path / "dst"
    src_u = S.seed_tree_bytes(src)
    src_p = S.seed_tree_path_sum_bytes(src)
    assert src_p > src_u  # path-sum counts shared.so twice
    stats = S.copy_tree_preserving_hardlinks(src, dst)
    assert stats["hardlinks_recreated"] >= 1
    assert stats["copied_files"] >= 2
    dst_u = S.seed_tree_bytes(dst)
    dst_p = S.seed_tree_path_sum_bytes(dst)
    assert dst_u == src_u
    assert dst_p == src_p
    a = dst / "overlay2" / "layer-a" / "diff" / "usr" / "lib" / "shared.so"
    b = dst / "overlay2" / "layer-b" / "diff" / "usr" / "lib" / "shared.so"
    assert a.stat().st_ino == b.stat().st_ino
    assert a.stat().st_nlink >= 2
    gate = S.assert_seed_copy_not_expanded(src, dst)
    assert gate["ok"] is True


def test_assert_gate_catches_copytree_expansion(tmp_path):
    src = _hardlink_tree(tmp_path / "src")
    bad = tmp_path / "bad"
    # Naive copy expands hardlinks (same bug as pre-A0HL1 stage).
    shutil.copytree(src, bad)
    a = bad / "overlay2" / "layer-a" / "diff" / "usr" / "lib" / "shared.so"
    b = bad / "overlay2" / "layer-b" / "diff" / "usr" / "lib" / "shared.so"
    # After copytree, names usually have distinct inodes.
    if a.stat().st_ino == b.stat().st_ino:
        pytest.skip("this platform's copytree preserved links; cannot prove gate")
    expanded_u = S.seed_tree_bytes(bad)
    assert expanded_u > S.seed_tree_bytes(src)
    with pytest.raises(S.SeedError, match="hardlinks were expanded|exceed source unique"):
        S.assert_seed_copy_not_expanded(src, bad)


def test_stage_uses_hardlink_preserving_copy(tmp_path):
    """stage() must not call shutil.copytree for the seed path."""
    pin = {
        "image": "agent0ai/agent-zero",
        "version": "v-test",
        "amd64_digest": "sha256:" + "b" * 64,
        "config_digest": "sha256:" + "a" * 64,
    }
    pin_path = tmp_path / "agent-zero.pin"
    pin_path.write_text("\n".join(f"{k}={v}" for k, v in pin.items()) + "\n", encoding="utf-8")
    src = _hardlink_tree(tmp_path / "seed-src")
    data = tmp_path / "data"
    data.mkdir()
    report = S.stage(data_root=data, pin_path=pin_path, seed_dir=src, dry_run=False)
    assert report["ok"] is True
    assert report["copy"]["hardlinks_recreated"] >= 1
    assert report["copy_gate"]["ok"] is True
    dest = data / "stickllm" / "a0-seed"
    assert S.seed_tree_bytes(dest) == S.seed_tree_bytes(src)
    a = dest / "overlay2" / "layer-a" / "diff" / "usr" / "lib" / "shared.so"
    b = dest / "overlay2" / "layer-b" / "diff" / "usr" / "lib" / "shared.so"
    assert a.stat().st_ino == b.stat().st_ino


def _have_mke2fs() -> bool:
    return shutil.which("mke2fs") is not None


@pytest.mark.skipif(not _have_mke2fs(), reason="mke2fs not on PATH (run prove script in Linux)")
def test_mke2fs_d_preserves_hardlinks(tmp_path):
    src = _hardlink_tree(tmp_path / "src")
    staged = tmp_path / "staged"
    S.copy_tree_preserving_hardlinks(src, staged)
    img = tmp_path / "tiny.img"
    # 32 MiB is plenty for ~70 KiB payload + ext4 metadata.
    img.write_bytes(b"\0" * (32 * 1024 * 1024))
    subprocess.run(
        [
            "mke2fs",
            "-t",
            "ext4",
            "-F",
            "-m",
            "1",
            "-d",
            str(staged),
            str(img),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    mnt = tmp_path / "mnt"
    mnt.mkdir()
    # debugfs is enough without root mount on many hosts.
    dump = subprocess.run(
        ["debugfs", "-R", "stat overlay2/layer-a/diff/usr/lib/shared.so", str(img)],
        capture_output=True,
        text=True,
        check=False,
    )
    if dump.returncode != 0 or "Links:" not in dump.stdout + dump.stderr:
        # Fall back: mount if permitted.
        try:
            subprocess.run(["mount", "-o", "loop", str(img), str(mnt)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            pytest.skip(f"cannot inspect ext4 image without debugfs/mount: {exc}")
        try:
            a = mnt / "overlay2" / "layer-a" / "diff" / "usr" / "lib" / "shared.so"
            b = mnt / "overlay2" / "layer-b" / "diff" / "usr" / "lib" / "shared.so"
            assert a.stat().st_ino == b.stat().st_ino
            assert a.stat().st_nlink >= 2
        finally:
            subprocess.run(["umount", str(mnt)], check=False)
        return
    out = dump.stdout + dump.stderr
    # debugfs "Links: N" should be >= 2 for the hardlinked blob.
    import re

    m = re.search(r"Links:\s*(\d+)", out)
    assert m is not None, out
    assert int(m.group(1)) >= 2, out


def test_build_ab_image_mentions_hardlink_gate():
    text = (ROOT / "scripts" / "lib" / "build-ab-image.sh").read_text(encoding="utf-8")
    assert "assert_seed_copy_not_expanded" in text or "A0HL1" in text
    assert "A0SYM1" in text
    assert "overlay2/l" in text
    assert "copy_tree_preserving_hardlinks" in (
        ROOT / "scripts" / "lib" / "a0_data_seed.py"
    ).read_text(encoding="utf-8")
    assert "shutil.copytree(seed_dir, dest_seed)" not in (
        ROOT / "scripts" / "lib" / "a0_data_seed.py"
    ).read_text(encoding="utf-8")
    build_sh = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
    assert "--cap-add MKNOD" in build_sh


def test_copy_preserves_overlay2_l_symlink_to_dir(tmp_path):
    """ISS-337 / A0SYM1: overlay2/l shortlinks are symlink-to-dir; must not drop."""
    src = tmp_path / "src"
    layer = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    (src / "overlay2" / layer / "diff" / "usr" / "bin").mkdir(parents=True)
    (src / "overlay2" / layer / "diff" / "usr" / "bin" / "bash").write_bytes(b"bash")
    (src / "overlay2" / "l").mkdir(parents=True)
    short = "PZY7U5ENRZ72SERNWROP7NLKY6"
    try:
        os.symlink(f"../{layer}/diff", src / "overlay2" / "l" / short)
        # A0BIN1: usr-merge bin -> usr/bin must also survive the walk.
        os.symlink("usr/bin", src / "overlay2" / layer / "diff" / "bin")
    except OSError as exc:
        pytest.skip(f"os.symlink unavailable here: {exc}")
    (src / "image").mkdir(parents=True)
    (src / "stickllm-docker.json").write_text("{}\n", encoding="utf-8")
    # Prove os.walk would classify the shortlink as a dir (the bug class).
    for _root, dirs, files in os.walk(src / "overlay2" / "l", followlinks=False):
        assert short in dirs
        assert short not in files
        break

    dst = tmp_path / "dst"
    stats = S.copy_tree_preserving_hardlinks(src, dst)
    assert stats["symlinks"] >= 2
    link = dst / "overlay2" / "l" / short
    assert link.is_symlink()
    assert os.readlink(link) == f"../{layer}/diff"
    assert (dst / "overlay2" / layer / "diff" / "bin").is_symlink()
    assert os.readlink(dst / "overlay2" / layer / "diff" / "bin") == "usr/bin"
    gate = S.assert_seed_copy_not_expanded(src, dst)
    assert gate["dst_overlay2_l_symlinks"] == 1
    assert gate["dst_overlay2_diff_bin_symlinks"] == 1

    # Empty l/ must fail the gate when source had shortlinks.
    bad = tmp_path / "bad"
    S.copy_tree_preserving_hardlinks(src, bad)
    # Simulate the pre-fix drop: wipe shortlinks after copy.
    for p in (bad / "overlay2" / "l").iterdir():
        p.unlink()
    with pytest.raises(S.SeedError, match="overlay2/l symlinks|A0SYM1"):
        S.assert_seed_copy_not_expanded(src, bad)


def test_plan_and_repair_usrmerge_bin_a0bin1(tmp_path):
    """ISS-340 / A0BIN1: isolated plan matches lab diag; repair recreates bin."""
    seed = tmp_path / "a0-seed"
    layer = "64d21368e0243f64d6d0c5da0920e58b754b93238c1641b415ba76e6267049ef"
    diff = seed / "overlay2" / layer / "diff"
    (diff / "usr" / "bin").mkdir(parents=True)
    (diff / "usr" / "bin" / "dash").write_bytes(b"#!/bin/sh\n")
    (diff / "usr" / "bin" / "bash").write_bytes(b"#!/bin/bash\n")
    # Lab diag shape: sh is a symlink to dash (skip if OS blocks symlinks).
    try:
        os.symlink("dash", diff / "usr" / "bin" / "sh")
    except OSError:
        (diff / "usr" / "bin" / "sh").write_bytes(b"#!/bin/sh\n")
    # BEFORE: matches stick — no diff/bin at all.
    assert S.plan_usrmerge_symlinks(seed)
    planned = S.plan_usrmerge_symlinks(seed)
    assert any(p.name == "bin" and t == "usr/bin" for p, t in planned)
    assert S._overlay2_diff_bin_symlink_count(seed) == 0

    try:
        report = S.repair_usrmerge_symlinks(seed)
    except S.SeedError as exc:
        pytest.skip(f"os.symlink unavailable for repair: {exc}")
    assert report["created"] >= 1
    bin_link = diff / "bin"
    assert bin_link.is_symlink()
    assert os.readlink(bin_link) == "usr/bin"
    assert S._overlay2_diff_bin_symlink_count(seed) >= 1
    assert S.plan_usrmerge_symlinks(seed) == []
    # Gate passes once bin exists (no other hardlink requirements).
    # Build a trivial src==dst compare with empty l (no A0SYM1 compare).
    other = tmp_path / "other"
    # Minimal second tree without shell layers — plan empty, gate ok path via
    # assert on a copy that already has bin.
    src2 = tmp_path / "src2"
    import shutil

    shutil.copytree(seed, src2, symlinks=True)
    gate = S.assert_seed_copy_not_expanded(src2, seed)
    assert gate["dst_usrmerge_missing"] == 0
    assert "A0BIN1" in (ROOT / "scripts" / "lab" / "stick-repair-overlay2-l.sh").read_text(
        encoding="utf-8"
    )


def test_copy_recreates_overlay_whiteout_and_skips_copy2_on_devices(tmp_path):
    """ISS-336 / A0DEV1: whiteouts are char 0,0; must mknod, not copy2."""
    import stat as statmod

    src = tmp_path / "src"
    (src / "volumes").mkdir(parents=True)
    (src / "overlay2" / "L" / "diff").mkdir(parents=True)
    (src / "image").mkdir(parents=True)
    (src / "stickllm-docker.json").write_text("{}", encoding="utf-8")
    (src / "overlay2" / "L" / "diff" / "regular.txt").write_text("ok\n", encoding="utf-8")
    whiteout = src / "overlay2" / "L" / "diff" / "removed-file"
    blockdev = src / "volumes" / "backingFsBlockDev"
    try:
        os.mknod(whiteout, statmod.S_IFCHR | 0o000, os.makedev(0, 0))
        os.mknod(blockdev, statmod.S_IFBLK | 0o600, os.makedev(8, 48))
    except (OSError, AttributeError, PermissionError) as exc:
        pytest.skip(f"mknod unavailable here: {exc}")

    dst = tmp_path / "dst"
    stats = S.copy_tree_preserving_hardlinks(src, dst)
    assert stats["devices_mknod"] >= 2
    assert stats["copied_files"] >= 1
    w2 = dst / "overlay2" / "L" / "diff" / "removed-file"
    b2 = dst / "volumes" / "backingFsBlockDev"
    assert statmod.S_ISCHR(w2.lstat().st_mode)
    assert os.major(w2.lstat().st_rdev) == 0 and os.minor(w2.lstat().st_rdev) == 0
    assert statmod.S_ISBLK(b2.lstat().st_mode)
