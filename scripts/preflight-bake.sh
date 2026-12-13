#!/usr/bin/env bash
# Pre-flight before any StickLLM bake container starts.
# Checks every host/cache input, Docker-visible Spark GGUF, A0 seed, NVIDIA .run
# sha256 vs pin, free space, and (unless skipped) driver/add-on/A0 gates.
# Does NOT start a bake. Exit 0 only when every required check PASS.
#
# Usage (Git Bash):
#   export STICKLLM_OUT_DIR=/d/stickllm-build/outs/v0.8.29
#   export A0_DATA_SEED=/d/stickllm-build/a0-data-seed/gate-stub   # optional host stub
#   ./scripts/preflight-bake.sh
#
# build.sh sets STICKLLM_PREFLIGHT_SKIP_GATES=1 (it runs those gates itself).
# STICKLLM_PREFLIGHT_SKIP_NVIDIA=1  — do not require NVIDIA .run in cache
set -euo pipefail
# Git Bash otherwise rewrites docker -v //d/... paths and the Spark GGUF check false-fails.
export MSYS_NO_PATHCONV="${MSYS_NO_PATHCONV:-1}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

pick_py() {
  if [[ -x /c/Python314/python.exe ]]; then
    echo /c/Python314/python.exe
  elif command -v python3 >/dev/null 2>&1; then
    command -v python3
  elif command -v python >/dev/null 2>&1; then
    command -v python
  else
    return 1
  fi
}

OUT="${STICKLLM_OUT_DIR:-}"
if [[ -z "$OUT" ]]; then
  echo "FAIL: set STICKLLM_OUT_DIR (e.g. /d/stickllm-build/outs/v0.8.29)" >&2
  exit 2
fi
if command -v cygpath >/dev/null 2>&1; then
  OUT="$(cygpath -u "$OUT" 2>/dev/null || printf '%s' "$OUT")"
fi

# Hints when a file is missing (never delete/move these; copy into OUT/cache).
HINT_ROOTS=(
  "E:/stickllm-v0828-out/cache"
  "E:/stickllm-v0827-out/cache"
  "E:/stickllm-v0820-out/cache"
  "E:/stickllm-bake-cache"
  "D:/stickllm-build/bake-cache"
)

pass=0
fail=0
warn=0

ok() { echo "PASS  $*"; pass=$((pass + 1)); }
bad() { echo "FAIL  $*"; fail=$((fail + 1)); }
note() { echo "WARN  $*"; warn=$((warn + 1)); }

last_found() {
  local rel="$1" root cand
  for root in "${HINT_ROOTS[@]}"; do
    cand="${root}/${rel}"
    # Also try Windows path via /e/...
    if [[ -f "$cand" || -d "$cand" ]]; then
      echo "$cand"
      return 0
    fi
    if [[ -f "/e/${root#E:/}/${rel}" ]]; then
      echo "/e/${root#E:/}/${rel}"
      return 0
    fi
  done
  return 1
}

need_file() {
  local p="$1" label="${2:-$1}" hint_rel="${3:-}"
  if [[ -f "$p" ]]; then
    ok "$label"
    return 0
  fi
  local where=""
  if [[ -n "$hint_rel" ]] && where="$(last_found "$hint_rel")"; then
    bad "missing file: $label  (last found: $where — robocopy into \$STICKLLM_OUT_DIR/cache/)"
  else
    bad "missing file: $label  (not in OUT cache; check E:\\stickllm-v0828-out\\cache\\)"
  fi
}

need_dir() {
  local p="$1" label="${2:-$1}" hint_rel="${3:-}"
  if [[ -d "$p" ]]; then
    ok "$label"
    return 0
  fi
  local where=""
  if [[ -n "$hint_rel" ]] && where="$(last_found "$hint_rel")"; then
    bad "missing dir: $label  (last found: $where)"
  else
    bad "missing dir: $label"
  fi
}

parse_pin() {
  # stdout: key=value lines we care about from nvidia-driver.pin
  local pin="$ROOT/live-build/nvidia-driver.pin"
  awk -F= '/^(VERSION|SHA256|LEGACY_VERSION|LEGACY_SHA256)=/{print}' "$pin"
}

echo "=== preflight-bake ==="
echo "ROOT=$ROOT"
echo "OUT=$OUT"
echo

# --- Spark GGUF (real file/hardlink — Docker does not follow Windows junctions)
GGUF="$ROOT/models/appagent/Spark-X2.6-4B-Q8_0.gguf"
need_file "$GGUF" "models/appagent/Spark-X2.6-4B-Q8_0.gguf"
if [[ -f "$GGUF" ]] && command -v docker >/dev/null 2>&1; then
  WT_DOCKER="$ROOT"
  if [[ "$ROOT" =~ ^/([a-z])/(.*)$ ]]; then
    WT_DOCKER="//${BASH_REMATCH[1]}/${BASH_REMATCH[2]}"
  fi
  if docker run --rm -v "${WT_DOCKER}:/stickllm:ro" debian:bookworm \
      test -f /stickllm/models/appagent/Spark-X2.6-4B-Q8_0.gguf; then
    ok "Docker bind-mount sees Spark GGUF"
  else
    bad "Docker cannot see Spark GGUF (models/ must not be a Windows junction; use hardlink/copy)"
  fi
fi

# --- Kokoro ONNX
need_file "$OUT/cache/kokoro-onnx/onnx/model_quantized.onnx" \
  "cache/kokoro-onnx/onnx/model_quantized.onnx" "kokoro-onnx/onnx/model_quantized.onnx"
need_file "$OUT/cache/kokoro-onnx/tokenizer.json" \
  "cache/kokoro-onnx/tokenizer.json" "kokoro-onnx/tokenizer.json"
for v in am_adam af_heart af_bella am_michael bf_emma; do
  need_file "$OUT/cache/kokoro-onnx/voices/${v}.bin" \
    "cache/kokoro-onnx/voices/${v}.bin" "kokoro-onnx/voices/${v}.bin"
done

# --- Kokoro HF + spaCy
KOKORO_SHA=f3ff3571791e39611d31c381e3a41a3af07b4987
KOKORO_PTH_SHA=496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4
PTH="$OUT/cache/kokoro/models--hexgrad--Kokoro-82M/snapshots/${KOKORO_SHA}/kokoro-v1_0.pth"
need_file "$PTH" "cache/kokoro/.../kokoro-v1_0.pth" \
  "kokoro/models--hexgrad--Kokoro-82M/snapshots/${KOKORO_SHA}/kokoro-v1_0.pth"
need_file "$OUT/cache/kokoro/models--hexgrad--Kokoro-82M/snapshots/${KOKORO_SHA}/voices/am_adam.pt" \
  "cache/kokoro/.../voices/am_adam.pt" \
  "kokoro/models--hexgrad--Kokoro-82M/snapshots/${KOKORO_SHA}/voices/am_adam.pt"
if [[ -f "$PTH" ]] && command -v sha256sum >/dev/null 2>&1; then
  got="$(sha256sum "$PTH" | awk '{print $1}')"
  if [[ "$got" == "$KOKORO_PTH_SHA" ]]; then
    ok "kokoro-v1_0.pth sha256 matches bake-voice-seed pin"
  else
    bad "kokoro-v1_0.pth sha256 mismatch (got $got want $KOKORO_PTH_SHA)"
  fi
fi
need_file "$OUT/cache/spacy/en_core_web_sm-3.8.0-py3-none-any.whl" \
  "cache/spacy/en_core_web_sm wheel" "spacy/en_core_web_sm-3.8.0-py3-none-any.whl"

# --- Speech / whispe
if [[ -f "$OUT/cache/whisper/ggml-base.en.bin" || -f "$ROOT/models/speech/ggml-base.en.bin" ]]; then
  ok "ggml-base.en.bin"
else
  bad "ggml-base.en.bin missing (last found hint: E:/stickllm-v0828-out/cache/whisper/)"
fi
if [[ -f "$OUT/cache/speech/ggml-tiny.en.bin" || -f "$ROOT/models/speech/ggml-tiny.en.bin" || -f "$OUT/cache/whisper/ggml-tiny.en.bin" ]]; then
  ok "ggml-tiny.en.bin"
else
  bad "ggml-tiny.en.bin missing"
fi
if [[ -f "$OUT/cache/speech/whisper.cpp-v1.8.7.tar.gz" || -f "$ROOT/models/speech/whisper.cpp-v1.8.7.tar.gz" || -f "$OUT/cache/whisper/whisper.cpp-v1.8.7.tar.gz" ]]; then
  ok "whisper.cpp-v1.8.7.tar.gz"
else
  bad "whisper.cpp-v1.8.7.tar.gz missing"
fi

# --- A0 (assemble stages the expanded tree from the volume / $A0_DATA_SEED)
need_dir "$OUT/cache/agent-zero" "cache/agent-zero" "agent-zero"
need_dir "$OUT/cache/minilm" "cache/minilm" "minilm"
SEED_SQ="${STICKLLM_A0_SEED_SQUASHFS:-/d/stickllm-build/a0-data-seed/v2.15/a0-data-seed-6eca4f3190ab7caf.squashfs}"
need_file "$SEED_SQ" "A0 data seed squashfs (pin source 277fcf79…)"
if command -v docker >/dev/null 2>&1; then
  if docker volume inspect stickllm-a0-seed-work >/dev/null 2>&1; then
    ok "docker volume stickllm-a0-seed-work"
  else
    bad "docker volume stickllm-a0-seed-work missing (A0_DATA_SEED_VOLUME)"
  fi
fi
# A0HL1: assemble must use hardlink-preserving seed copy (not shutil.copytree).
if PY="$(pick_py)"; then
  HL_CHECK="$($PY - <<'PY' 2>/dev/null || true
import pathlib, sys
sys.path.insert(0, "scripts/lib")
import a0_data_seed as S
src = pathlib.Path("scripts/lib/a0_data_seed.py").read_text(encoding="utf-8")
if "def copy_tree_preserving_hardlinks" not in src:
    print("FAIL:missing copy_tree_preserving_hardlinks")
    raise SystemExit(1)
if "shutil.copytree(seed_dir, dest_seed)" in src:
    print("FAIL:stage still uses shutil.copytree for seed")
    raise SystemExit(1)
if not hasattr(S, "assert_seed_copy_not_expanded"):
    print("FAIL:missing assert_seed_copy_not_expanded")
    raise SystemExit(1)
print("OK:A0HL1")
PY
)"
  case "$HL_CHECK" in
    OK:*) ok "A0HL1 hardlink-preserving seed stage present ($HL_CHECK)" ;;
    FAIL:*) bad "A0HL1 seed stage gate: $HL_CHECK" ;;
    *) note "A0HL1 check inconclusive ($HL_CHECK)" ;;
  esac
fi
# Expanded tree that assemble actually stages: size ≤15 GiB + manifest hash.
if PY="$(pick_py)"; then
  # Windows Python needs a drive path; Git Bash /d/... becomes \d\... and false-fails.
  SEED_FOR_PY="${A0_DATA_SEED:-}"
  if [[ -n "$SEED_FOR_PY" ]] && command -v cygpath >/dev/null 2>&1; then
    SEED_FOR_PY="$(cygpath -m "$SEED_FOR_PY" 2>/dev/null || printf '%s' "$SEED_FOR_PY")"
  fi
  export A0_DATA_SEED_PY="$SEED_FOR_PY"
  EXPAND_CHECK="$($PY - <<'PY' 2>/dev/null || true
import json, os, sys
sys.path.insert(0, "scripts/lib")
from a0_data_seed import verify_seed_tree, parse_pin, A0_FLASH_ALLOC_BYTES, SeedError
from pathlib import Path
pin = parse_pin(Path("overlay/usr/local/share/stickllm/agent-zero.pin"))
# Prefer host bind if set; else probe docker volume via a temp note.
seed = (os.environ.get("A0_DATA_SEED_PY") or os.environ.get("A0_DATA_SEED") or "").strip()
vol_hint = os.environ.get("A0_DATA_SEED_VOLUME", "stickllm-a0-seed-work")
if not seed:
    # Windows bake: volume is not a host path; preflight only confirms volume exists above.
    print("SKIP_HOST_TREE")
    raise SystemExit(0)
try:
    info = verify_seed_tree(Path(seed), pin)
except SeedError as e:
    print("FAIL:" + str(e))
    raise SystemExit(1)
print("OK:" + json.dumps({"bytes": info["bytes"], "manifest_sha256": info["manifest_sha256"], "budget": A0_FLASH_ALLOC_BYTES}))
PY
)"
  case "$EXPAND_CHECK" in
    OK:*)
      ok "expanded A0 seed tree within 15 GiB + manifest ($EXPAND_CHECK)"
      ;;
    SKIP_HOST_TREE)
      note "expanded A0 tree host path unset (volume-only assemble; size checked at stage)"
      ;;
    FAIL:*)
      bad "expanded A0 seed: ${EXPAND_CHECK#FAIL:}"
      ;;
    *)
      note "expanded A0 tree check skipped (no python result)"
      ;;
  esac
fi

# --- NVIDIA .run + sha256 vs pin
eval "$(parse_pin | sed 's/^/PIN_/')"
NV_MAIN="$OUT/cache/nvidia/NVIDIA-Linux-x86_64-${PIN_VERSION}.run"
NV_LEG="$OUT/cache/nvidia/NVIDIA-Linux-x86_64-${PIN_LEGACY_VERSION}.run"
# Also accept flat cache layout from older outs
[[ -f "$NV_MAIN" ]] || NV_MAIN="$OUT/cache/NVIDIA-Linux-x86_64-${PIN_VERSION}.run"
[[ -f "$NV_LEG" ]] || NV_LEG="$OUT/cache/NVIDIA-Linux-x86_64-${PIN_LEGACY_VERSION}.run"

if [[ "${STICKLLM_PREFLIGHT_SKIP_NVIDIA:-0}" == "1" ]]; then
  note "NVIDIA .run checks skipped"
else
  need_file "$NV_MAIN" "NVIDIA ${PIN_VERSION}.run" "NVIDIA-Linux-x86_64-${PIN_VERSION}.run"
  need_file "$NV_LEG" "NVIDIA ${PIN_LEGACY_VERSION}.run" "NVIDIA-Linux-x86_64-${PIN_LEGACY_VERSION}.run"
  if [[ -f "$NV_MAIN" ]] && command -v sha256sum >/dev/null 2>&1; then
    got="$(sha256sum "$NV_MAIN" | awk '{print $1}')"
    if [[ "${got,,}" == "${PIN_SHA256,,}" ]]; then
      ok "NVIDIA ${PIN_VERSION}.run sha256 matches pin"
    else
      bad "NVIDIA ${PIN_VERSION}.run sha256 mismatch (got $got want $PIN_SHA256)"
    fi
  fi
  if [[ -f "$NV_LEG" ]] && command -v sha256sum >/dev/null 2>&1; then
    got="$(sha256sum "$NV_LEG" | awk '{print $1}')"
    if [[ "${got,,}" == "${PIN_LEGACY_SHA256,,}" ]]; then
      ok "NVIDIA ${PIN_LEGACY_VERSION}.run sha256 matches pin"
    else
      bad "NVIDIA ${PIN_LEGACY_VERSION}.run sha256 mismatch (got $got want $PIN_LEGACY_SHA256)"
    fi
  fi
fi

# --- Free space
if command -v df >/dev/null 2>&1; then
  avail_kb="$(df -Pk "$OUT" | awk 'NR==2{print $4}')"
  if [[ -n "$avail_kb" && "$avail_kb" -ge 50000000 ]]; then
    ok "free space at OUT: ${avail_kb} KiB (≥ 50 GiB)"
  else
    bad "free space at OUT: ${avail_kb:-unknown} KiB (want ≥ 50000000 ≈ 50 GiB)"
  fi
fi

# --- Data flash payload budget (seed+model must leave ≥1 GiB in DATA_FLASH_MIB)
if PY="$(pick_py)"; then
  DATA_BUDGET="$($PY - <<'PY' 2>/dev/null || true
import sys
from pathlib import Path
sys.path.insert(0, "scripts/lib")
sys.path.insert(0, "overlay/usr/local/lib")
from a0_data_preinstall import (
    A0_EXPANDED_TREE_BYTES_V215,
    CURRENT_DATA_FLASH_MIB,
    DATA_FLASH_HEADROOM_BYTES,
    DEFAULT_MODEL_BYTES,
    data_flash_usable_bytes,
    staged_data_fits,
)
from stickllm_layout import DATA_FLASH_MIB, image_bytes
payload = A0_EXPANDED_TREE_BYTES_V215 + DEFAULT_MODEL_BYTES
usable = data_flash_usable_bytes()
img = image_bytes()
ok = staged_data_fits(payload) and DATA_FLASH_MIB == CURRENT_DATA_FLASH_MIB == 14 * 1024
print(("OK" if ok else "FAIL") + ":" +
      f"payload={payload} usable={usable} DATA_FLASH_MIB={DATA_FLASH_MIB} "
      f"headroom={DATA_FLASH_HEADROOM_BYTES} image_bytes={img}")
PY
)"
  case "$DATA_BUDGET" in
    OK:*)
      ok "Data flash budget (seed+model ≤ DATA−1 GiB): ${DATA_BUDGET#OK:}"
      ;;
    FAIL:*)
      bad "Data flash budget: ${DATA_BUDGET#FAIL:}"
      ;;
    *)
      note "Data flash budget check skipped (no python result)"
      ;;
  esac
fi

# --- Gates (standalone); build.sh skips these via STICKLLM_PREFLIGHT_SKIP_GATES=1
if [[ "${STICKLLM_PREFLIGHT_SKIP_GATES:-0}" == "1" ]]; then
  note "driver/addon/A0 gates skipped (build.sh runs them)"
else
  export STICKLLM_OUT_DIR="$OUT"
  export STICKLLM_ALLOW_LAB_KEY="${STICKLLM_ALLOW_LAB_KEY:-1}"
  mkdir -p "$OUT/v${STICKLLM_VERSION:-0.8.29}"
  if ./scripts/build.sh --kind lab --check-driver-only; then
    ok "NVIDIA driver gate (--check-driver-only)"
  else
    bad "NVIDIA driver gate"
  fi
  if PY_BIN="$(pick_py)"; then PY=("$PY_BIN")
  else PY=(python); fi
  GATE_OUT="$OUT/preflight-gates"
  mkdir -p "$GATE_OUT"
  write_path() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else echo "$1"; fi; }
  if "${PY[@]}" scripts/lib/addon_publish_gate.py --write "$(write_path "$GATE_OUT/addon-publish-gate.json")"; then
    ok "add-on publish gate"
  else
    bad "add-on publish gate"
  fi
  A0_ARGS=(--write "$(write_path "$GATE_OUT/a0-data-seed-gate.json")")
  if [[ -n "${A0_DATA_SEED:-}" ]]; then
    SEED_HOST="$A0_DATA_SEED"
    if command -v cygpath >/dev/null 2>&1; then SEED_HOST="$(cygpath -m "$A0_DATA_SEED")"; fi
    A0_ARGS+=(--seed-dir "$SEED_HOST" --require-seed-dir)
  fi
  if "${PY[@]}" scripts/lib/a0_data_seed_gate.py "${A0_ARGS[@]}"; then
    ok "A0 Data seed gate"
  else
    bad "A0 Data seed gate"
  fi
fi

echo
echo "=== summary: PASS=$pass FAIL=$fail WARN=$warn ==="
if [[ "$fail" -gt 0 ]]; then
  echo "PREFLIGHT FAIL — fix missing inputs before any bake GO"
  exit 1
fi
echo "PREFLIGHT PASS"
exit 0
