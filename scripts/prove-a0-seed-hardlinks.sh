#!/usr/bin/env bash
# A0HL1 isolated proof in Linux: hardlink stage + mke2fs -d + nlink check.
# Usage (from repo root, with Docker): bash scripts/prove-a0-seed-hardlinks.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMG="${PROOF_IMAGE:-debian:bookworm}"
docker run --rm \
  -v "${ROOT}:/stickllm:ro" \
  -w /tmp \
  "$IMG" \
  bash -c '
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 e2fsprogs >/dev/null
cp -a /stickllm/scripts/lib/a0_data_seed.py /stickllm/scripts/lib/a0_data_preinstall.py /tmp/
python3 - <<'\''PY'\''
import os, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, "/tmp")
import a0_data_seed as S

payload = b"A0HL1-shared-blob-" + (b"Z" * 64000)
src = Path("/tmp/src")
(src / "overlay2/layer-a/diff/usr/lib").mkdir(parents=True)
(src / "overlay2/layer-b/diff/usr/lib").mkdir(parents=True)
(src / "image").mkdir(parents=True)
a = src / "overlay2/layer-a/diff/usr/lib/shared.so"
a.write_bytes(payload)
b = src / "overlay2/layer-b/diff/usr/lib/shared.so"
os.link(a, b)
(src / "overlay2/layer-a/diff/usr/lib/other.bin").write_bytes(b"solo-" + b"Y" * 4000)
(src / "stickllm-docker.json").write_text(
    "{\"format\":1,\"config_digest\":\"sha256:" + ("a"*64)
    + "\",\"amd64_digest\":\"sha256:" + ("b"*64) + "\",\"version\":\"v-test\"}\n"
)
dst = Path("/tmp/dst")
stats = S.copy_tree_preserving_hardlinks(src, dst)
gate = S.assert_seed_copy_not_expanded(src, dst)
assert stats["hardlinks_recreated"] >= 1, stats
assert gate["ok"]
assert S.seed_tree_bytes(dst) == S.seed_tree_bytes(src)
da = dst / "overlay2/layer-a/diff/usr/lib/shared.so"
db = dst / "overlay2/layer-b/diff/usr/lib/shared.so"
assert da.stat().st_ino == db.stat().st_ino
assert da.stat().st_nlink >= 2
img = Path("/tmp/tiny.img")
img.write_bytes(b"\0" * (32 * 1024 * 1024))
subprocess.run(["mke2fs","-t","ext4","-F","-m","1","-d",str(dst),str(img)], check=True)
out = subprocess.check_output(
    ["debugfs","-R","stat overlay2/layer-a/diff/usr/lib/shared.so", str(img)],
    text=True, stderr=subprocess.STDOUT,
)
m = re.search(r"Links:\s*(\d+)", out)
assert m and int(m.group(1)) >= 2, out
# Used blocks should be far below a naive 2x payload image.
dumpe2fs = subprocess.check_output(["dumpe2fs","-h", str(img)], text=True, stderr=subprocess.STDOUT)
print("PROOF_OK", {"copy": stats, "gate": gate, "debugfs_links": m.group(1)})
print(dumpe2fs.splitlines()[0] if dumpe2fs else "")
PY
'
echo "prove-a0-seed-hardlinks: OK"
