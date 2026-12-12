#!/usr/bin/env bash
# Build a ≤5 GiB bindable Agent Zero Data seed for A0PRE1 (ISS-330).
#
# Requires Docker (dockerd + docker) on the bake host. Prefer D: scratch:
#   set STICKLLM_BUILD_ROOT=D:\stickllm-build
#   set A0_SEED_WORK=%STICKLLM_BUILD_ROOT%\a0-seed-work
#   set A0_SEED_OUT=%STICKLLM_BUILD_ROOT%\a0-data-seed\v2.15
#
# Steps:
#   1. a0_seed.sh → overlay2 docker data-root (typically ~8.6 GB expanded)
#   2. If over 5 GiB, pack with mksquashfs -comp zstd (or tar|zstd) and measure
#   3. Refuse if the publishable artifact is still >5 GiB
#   4. Write MANIFEST.json (sha256, bytes, config_digest, tool versions) — pin inputs
#
# This cloud agent has no Docker: run on the Windows bake host (D: AI-Models).
# Does not upload to R2 and does not bake an ISO.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIN="${PIN:-$ROOT/overlay/usr/local/share/stickllm/agent-zero.pin}"
BUNDLE="${BUNDLE:-$ROOT/out/cache/agent-zero}"
BUILD_ROOT="${STICKLLM_BUILD_ROOT:-${ROOT}/out/a0-seed-build}"
WORK="${A0_SEED_WORK:-$BUILD_ROOT/work}"
OUT_DIR="${A0_SEED_OUT:-$BUILD_ROOT/out}"
BUDGET=$((5 * 1024 * 1024 * 1024))
FORM="${A0_SEED_FORM:-squashfs}"   # squashfs | tree

mkdir -p "$WORK" "$OUT_DIR"

if ! command -v docker >/dev/null || ! command -v dockerd >/dev/null; then
  echo "ERROR: docker + dockerd required to build the A0 Data seed (not available here)." >&2
  echo "Run this script on the bake host with Docker (D:\\stickllm-build scratch)." >&2
  exit 2
fi
if [[ ! -f "$PIN" ]]; then
  echo "ERROR: missing pin $PIN" >&2
  exit 2
fi
if [[ ! -f "$BUNDLE/bundle.json" ]]; then
  echo "ERROR: missing bundle at $BUNDLE (run a0_bundle.py pack first)" >&2
  exit 2
fi

SEED_TREE="$WORK/seed-tree"
rm -rf "$SEED_TREE"
export A0_SEED_WORK="$WORK/dockerd"
echo "[a0-data-seed] running a0_seed.sh → $SEED_TREE"
bash "$ROOT/scripts/lib/a0_seed.sh" "$PIN" "$BUNDLE" "$SEED_TREE"

TREE_BYTES=$(du -sb "$SEED_TREE" | awk '{print $1}')
echo "[a0-data-seed] expanded seed tree: $TREE_BYTES bytes"
CFG=$(grep -E '^config_digest=' "$PIN" | cut -d= -f2- | tr -d '\r')
VER=$(grep -E '^version=' "$PIN" | cut -d= -f2- | tr -d '\r')
SHORT=$(printf '%s' "${CFG#sha256:}" | cut -c1-16)

ARTIFACT=""
ARTIFACT_BYTES=0
if [[ "$FORM" == "tree" ]]; then
  ARTIFACT="$OUT_DIR/a0-data-seed-${SHORT}"
  rm -rf "$ARTIFACT"
  mkdir -p "$OUT_DIR"
  cp -a "$SEED_TREE" "$ARTIFACT"
  ARTIFACT_BYTES=$(du -sb "$ARTIFACT" | awk '{print $1}')
else
  ARTIFACT="$OUT_DIR/a0-data-seed-${SHORT}.squashfs"
  if ! command -v mksquashfs >/dev/null; then
    echo "ERROR: mksquashfs required for FORM=squashfs (or set A0_SEED_FORM=tree)" >&2
    exit 2
  fi
  rm -f "$ARTIFACT"
  # zstd compresses the ~8.6 GB overlay2; hope for ≤5 GiB publishable blob.
  mksquashfs "$SEED_TREE" "$ARTIFACT" -comp zstd -Xcompression-level 19 -noappend -quiet
  ARTIFACT_BYTES=$(stat -c%s "$ARTIFACT" 2>/dev/null || stat -f%z "$ARTIFACT")
fi

echo "[a0-data-seed] artifact: $ARTIFACT ($ARTIFACT_BYTES bytes); budget=$BUDGET"
if (( ARTIFACT_BYTES > BUDGET )); then
  echo "ERROR: A0 Data seed artifact $ARTIFACT_BYTES exceeds 5 GiB budget." >&2
  echo "Expanded tree was $TREE_BYTES. Shrink failed — do not bake; report to Nink." >&2
  exit 1
fi

SHA=$(sha256sum "$ARTIFACT" | awk '{print $1}')
MANIFEST="$OUT_DIR/MANIFEST.json"
python3 - "$MANIFEST" "$ARTIFACT" "$SHA" "$ARTIFACT_BYTES" "$CFG" "$VER" "$TREE_BYTES" "$PIN" <<'PY'
import json, sys, hashlib, platform, subprocess
from pathlib import Path
out, art, sha, nbytes, cfg, ver, tree_b, pin = sys.argv[1:9]
doc = {
  "kind": "a0-data-seed",
  "format": 1,
  "version": ver,
  "config_digest": cfg,
  "artifact": Path(art).name,
  "sha256": sha,
  "bytes": int(nbytes),
  "expanded_tree_bytes": int(tree_b),
  "pin": str(Path(pin).as_posix()),
  "platform": platform.platform(),
  "budget_bytes": 5 * 1024 * 1024 * 1024,
  "r2_key_suggestion": f"downloads/a0-data-seed/{ver}/" + Path(art).name,
  "public_url_suggestion": f"https://updates.stickllm.com/downloads/a0-data-seed/{ver}/" + Path(art).name,
}
try:
  doc["docker_version"] = subprocess.check_output(["docker", "version", "--format", "{{.Server.Version}}"], text=True).strip()
except Exception:
  doc["docker_version"] = ""
Path(out).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"ok": True, "sha256": sha, "bytes": int(nbytes), "manifest": out}))
PY

echo "[a0-data-seed] OK → $ARTIFACT"
echo "[a0-data-seed] Next: upload to R2 key in MANIFEST.json; fill agent-zero.pin data_seed_*; set A0_DATA_SEED to the extracted tree for bake."
