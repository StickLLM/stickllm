#!/bin/bash
# Image-build only. Seeds Kokoro-82M HF cache + spaCy wheel into the live-build
# tree from a host-side cache (checksum verified). Never fetches from the network
# inside the chroot.
set -euo pipefail

ROOT="${1:-/work}"
DEST_HF="$ROOT/config/includes.chroot/opt/stickllm/seed/hf-kokoro"
DEST_SP="$ROOT/config/includes.chroot/opt/stickllm/seed/spacy"
SHA=f3ff3571791e39611d31c381e3a41a3af07b4987
PTH_SHA=496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4

find_kokoro() {
  local cand
  for cand in \
    /stickllm-out/cache/kokoro/models--hexgrad--Kokoro-82M \
    /stickllm/models/voice-seed/kokoro/models--hexgrad--Kokoro-82M
  do
    if [[ -f "$cand/snapshots/$SHA/kokoro-v1_0.pth" ]]; then
      echo "$cand"
      return 0
    fi
  done
  return 1
}

find_spacy() {
  local cand
  for cand in \
    /stickllm-out/cache/spacy/en_core_web_sm-3.8.0-py3-none-any.whl \
    /stickllm/models/voice-seed/spacy/en_core_web_sm-3.8.0-py3-none-any.whl
  do
    if [[ -f "$cand" ]]; then
      echo "$cand"
      return 0
    fi
  done
  return 1
}

SRC="$(find_kokoro)" || {
  echo "ERROR: Kokoro host cache missing under /stickllm-out/cache/kokoro (download + checksum first)" >&2
  exit 1
}
SPACY="$(find_spacy)" || {
  echo "ERROR: spaCy wheel missing under /stickllm-out/cache/spacy" >&2
  exit 1
}

got="$(sha256sum "$SRC/snapshots/$SHA/kokoro-v1_0.pth" | awk '{print $1}')"
if [[ "$got" != "$PTH_SHA" ]]; then
  echo "ERROR: kokoro-v1_0.pth sha256 mismatch" >&2
  echo "  expected: $PTH_SHA" >&2
  echo "  got:      $got" >&2
  exit 1
fi
for v in am_adam af_heart af_bella am_michael bf_emma; do
  test -f "$SRC/snapshots/$SHA/voices/$v.pt" || {
    echo "ERROR: missing Kokoro voice $v.pt" >&2
    exit 1
  }
done
test -f "$SRC/snapshots/$SHA/config.json"
test -f "$SRC/refs/main"

rm -rf "$DEST_HF"
mkdir -p "$DEST_HF/refs" "$DEST_HF/snapshots/$SHA/voices"
cp -a "$SRC/snapshots/$SHA/." "$DEST_HF/snapshots/$SHA/"
printf %s "$SHA" > "$DEST_HF/refs/main"
chmod -R u=rwX,go=rX "$DEST_HF"

mkdir -p "$DEST_SP"
cp -f "$SPACY" "$DEST_SP/en_core_web_sm-3.8.0-py3-none-any.whl"
chmod 644 "$DEST_SP/en_core_web_sm-3.8.0-py3-none-any.whl"

test -f "$DEST_HF/snapshots/$SHA/kokoro-v1_0.pth"
test -f "$DEST_HF/snapshots/$SHA/voices/am_adam.pt"
test -f "$DEST_SP/en_core_web_sm-3.8.0-py3-none-any.whl"
echo "OK voice seed (Kokoro + spaCy) → includes.chroot/opt/stickllm/seed"
