#!/usr/bin/env python3
"""A0HL1 Linux proof: hardlink stage + mke2fs -d keeps nlink>=2. Run inside Debian."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# Prefer sibling imports when copied next to a0_data_seed.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
import a0_data_seed as S  # noqa: E402


def main() -> int:
    payload = b"A0HL1-shared-blob-" + (b"Z" * 64000)
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        src = base / "src"
        (src / "overlay2/layer-a/diff/usr/lib").mkdir(parents=True)
        (src / "overlay2/layer-b/diff/usr/lib").mkdir(parents=True)
        (src / "image").mkdir(parents=True)
        a = src / "overlay2/layer-a/diff/usr/lib/shared.so"
        a.write_bytes(payload)
        b = src / "overlay2/layer-b/diff/usr/lib/shared.so"
        os.link(a, b)
        (src / "overlay2/layer-a/diff/usr/lib/other.bin").write_bytes(
            b"solo-" + (b"Y" * 4000)
        )
        (src / "stickllm-docker.json").write_text(
            '{"format":1,"config_digest":"sha256:'
            + ("a" * 64)
            + '","amd64_digest":"sha256:'
            + ("b" * 64)
            + '","version":"v-test"}\n',
            encoding="utf-8",
        )
        dst = base / "dst"
        stats = S.copy_tree_preserving_hardlinks(src, dst)
        gate = S.assert_seed_copy_not_expanded(src, dst)
        assert stats["hardlinks_recreated"] >= 1, stats
        assert gate["ok"]
        assert S.seed_tree_bytes(dst) == S.seed_tree_bytes(src)
        da = dst / "overlay2/layer-a/diff/usr/lib/shared.so"
        db = dst / "overlay2/layer-b/diff/usr/lib/shared.so"
        assert da.stat().st_ino == db.stat().st_ino
        assert da.stat().st_nlink >= 2

        img = base / "tiny.img"
        img.write_bytes(b"\0" * (32 * 1024 * 1024))
        subprocess.run(
            ["mke2fs", "-t", "ext4", "-F", "-m", "1", "-d", str(dst), str(img)],
            check=True,
        )
        out = subprocess.check_output(
            ["debugfs", "-R", "stat overlay2/layer-a/diff/usr/lib/shared.so", str(img)],
            text=True,
            stderr=subprocess.STDOUT,
        )
        m = re.search(r"Links:\s*(\d+)", out)
        assert m and int(m.group(1)) >= 2, out
        print(
            "PROOF_OK",
            {
                "copy": stats,
                "src_unique": S.seed_tree_bytes(src),
                "dst_unique": S.seed_tree_bytes(dst),
                "src_path_sum": S.seed_tree_path_sum_bytes(src),
                "dst_path_sum": S.seed_tree_path_sum_bytes(dst),
                "debugfs_links": int(m.group(1)),
            },
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
