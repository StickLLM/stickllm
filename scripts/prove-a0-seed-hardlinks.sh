#!/usr/bin/env bash
# A0HL1 isolated proof in Linux: hardlink stage + mke2fs -d + nlink check.
# Usage (from repo root, with Docker): bash scripts/prove-a0-seed-hardlinks.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMG="${PROOF_IMAGE:-debian:bookworm}"
docker run --rm -v "${ROOT}:/stickllm:ro" "$IMG" bash -c '
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 e2fsprogs >/dev/null
python3 /stickllm/scripts/lib/prove_a0_seed_hardlinks.py
'
echo "prove-a0-seed-hardlinks: OK"
