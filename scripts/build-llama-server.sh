#!/usr/bin/env bash
# Build llama-server with CUDA (sm_86 / RTX 3090) inside Docker — no GPU required to compile.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OUT_BIN="overlay/opt/stickllm/bin/llama-server"
OUT_CPU="overlay/opt/stickllm/bin/llama-server-cpu"
OUT_VK="overlay/opt/stickllm/bin/llama-server-vulkan"
OUT_LIB="overlay/opt/stickllm/lib"
OUT_LIB_VK="overlay/opt/stickllm/lib-vulkan"
mkdir -p overlay/opt/stickllm/bin "$OUT_LIB" "$OUT_LIB_VK"

# CUDA toolkit comes from live-build/nvidia-driver.pin (DRV1 / item 37): the shipped
# libcudart/libcublas must be the runtime that matches the pinned driver branch.
PIN_FILE="live-build/nvidia-driver.pin"
pin_get() { sed -n "s/^$1=//p" "$PIN_FILE" | head -n1 | tr -d '\r'; }
CUDA_RUNTIME="$(pin_get CUDA_RUNTIME)"
CUDA_IMAGE="$(pin_get CUDA_DEVEL_IMAGE)"
CUDA_IMAGE_DIGEST="$(pin_get CUDA_DEVEL_IMAGE_DIGEST)"
if [[ -z "$CUDA_RUNTIME" || -z "$CUDA_IMAGE" ]]; then
  echo "build-llama-server: $PIN_FILE has no CUDA_RUNTIME / CUDA_DEVEL_IMAGE" >&2
  exit 1
fi
CUDA_IMAGE_REF="$CUDA_IMAGE"
[[ -n "$CUDA_IMAGE_DIGEST" ]] && CUDA_IMAGE_REF="${CUDA_IMAGE}@${CUDA_IMAGE_DIGEST}"

# llama.cpp pin (v0.8.28 / item 6b): live-build/llama.cpp.pin COMMIT=…
# Env STICKLLM_LLAMA_TAG overrides the file when set explicitly.
LLAMA_PIN_FILE="live-build/llama.cpp.pin"
llama_pin_get() { sed -n "s/^$1=//p" "$LLAMA_PIN_FILE" | head -n1 | tr -d '\r'; }
if [[ -z "${STICKLLM_LLAMA_TAG:-}" ]]; then
  if [[ -f "$LLAMA_PIN_FILE" ]]; then
    STICKLLM_LLAMA_TAG="$(llama_pin_get COMMIT)"
    [[ -z "$STICKLLM_LLAMA_TAG" ]] && STICKLLM_LLAMA_TAG="$(llama_pin_get TAG)"
  fi
fi
if [[ -z "${STICKLLM_LLAMA_TAG:-}" ]]; then
  echo "build-llama-server: no STICKLLM_LLAMA_TAG and $LLAMA_PIN_FILE missing COMMIT/TAG" >&2
  exit 1
fi
export STICKLLM_LLAMA_TAG
# Bake path sets this so docker-build-llama refuses an empty tag.
export STICKLLM_LLAMA_REQUIRE_PIN="${STICKLLM_LLAMA_REQUIRE_PIN:-1}"
echo "llama.cpp pin: $STICKLLM_LLAMA_TAG (from ${LLAMA_PIN_FILE})"

CUDA_STAMP="$OUT_LIB/cuda-runtime.env"
cuda_stamp_matches() {
  [[ -f "$CUDA_STAMP" ]] || return 1
  [[ "$(sed -n 's/^cuda_runtime_version=//p' "$CUDA_STAMP" | head -n1 | tr -d '\r')" == "$CUDA_RUNTIME" ]]
}
llama_stamp_matches() {
  [[ -f "$CUDA_STAMP" ]] || return 1
  local got
  got="$(sed -n 's/^llama_cpp_commit=//p' "$CUDA_STAMP" | head -n1 | tr -d '\r')"
  [[ -n "$got" ]] || return 1
  [[ "$got" == "$STICKLLM_LLAMA_TAG"* || "$STICKLLM_LLAMA_TAG" == "$got"* ]]
}
FORCE_BUILD="${STICKLLM_FORCE_LLAMA_BUILD:-}"
if [[ -s "$OUT_LIB/libllama-server-impl.so" || -s "overlay/opt/stickllm/bin/llama-server" ]] && ! cuda_stamp_matches; then
  echo "llama-server CUDA libs are not CUDA ${CUDA_RUNTIME} (stamp: $(tr '\n' ' ' <"$CUDA_STAMP" 2>/dev/null || echo missing)) → full rebuild"
  FORCE_BUILD=1
fi
if [[ -s "$OUT_BIN" ]] && ! llama_stamp_matches; then
  echo "llama-server stamp commit does not match pin $STICKLLM_LLAMA_TAG → full rebuild"
  FORCE_BUILD=1
fi

# Always create SONAME symlinks even when reusing a prior llama tree.
# v0.8.3 bake skipped rebuild (binaries already present) and never ran
# docker-build-llama.sh link_soname → shipping ISO missing .so.1 / .so.0 → Vulkan on RTX.
ensure_overlay_cuda_sonames() {
  # Mirror docker-build-llama.sh: newest versioned .so → real .so / .so.1 files
  # (not symlinks — NTFS bind mounts break ln -s).
  local lib="$OUT_LIB"
  [[ -d "$lib" ]] || return 0
  _newest() {
    local prefix="$1" best="" f base
    while IFS= read -r f; do
      [[ -f "$f" && ! -L "$f" && -s "$f" ]] || continue
      base="$(basename "$f")"
      [[ "$base" =~ ^${prefix}\.so\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || continue
      best="$f"
    done < <(ls -1 "$lib/${prefix}".so.[0-9]*.[0-9]*.[0-9]* 2>/dev/null | sort -V)
    [[ -n "$best" ]] && basename "$best"
  }
  _link_prefix() {
    local prefix="$1" ver
    ver="$(_newest "$prefix" || true)"
    [[ -n "$ver" ]] || return 0
    rm -f "$lib/${prefix}.so" "$lib/${prefix}.so.1"
    cp -f "$lib/$ver" "$lib/${prefix}.so.1"
    cp -f "$lib/$ver" "$lib/${prefix}.so"
  }
  _link_prefix libllama
  _link_prefix libllama-common
  _link_prefix libggml
  _link_prefix libggml-base
  _link_prefix libmtmd
  if [[ -f "$lib/libggml-cuda.so" && ! -s "$lib/libggml-cuda.so.0" ]]; then
    rm -f "$lib/libggml-cuda.so.0"
    cp -f "$lib/libggml-cuda.so" "$lib/libggml-cuda.so.0"
  fi
  if [[ ! -s "$lib/libggml-cpu.so" ]]; then
    local cand
    for cand in libggml-cpu-x64.so libggml-cpu-haswell.so libggml-cpu-zen4.so libggml-cpu-sse42.so; do
      if [[ -f "$lib/$cand" ]]; then
        rm -f "$lib/libggml-cpu.so"
        cp -f "$lib/$cand" "$lib/libggml-cpu.so"
        break
      fi
    done
  fi
}

# On Windows/Git Bash, -x can be flaky for ELF binaries; size check is enough.
if [[ -f "$OUT_BIN" && -s "$OUT_BIN" && -f "$OUT_CPU" && -s "$OUT_CPU" \
  && -f "$OUT_VK" && -s "$OUT_VK" \
  && -f "$OUT_LIB/libllama-server-impl.so" \
  && ( -f "$OUT_LIB_VK/libggml-vulkan.so" || -f "$OUT_LIB_VK/libggml-vulkan.so.0" ) \
  && "$FORCE_BUILD" != "1" ]]; then
  echo "llama-server already built: $OUT_BIN (+ vulkan $OUT_VK + cpu $OUT_CPU)"
  ensure_overlay_cuda_sonames
  echo "ensured CUDA SONAME symlinks under $OUT_LIB"
  exit 0
fi

# Resume after Vulkan-only failure: keep intact CUDA, rebuild Vulkan+CPU.
SKIP_CUDA="${STICKLLM_SKIP_CUDA_BUILD:-0}"
if [[ "$SKIP_CUDA" == "1" ]] && ! cuda_stamp_matches; then
  echo "STICKLLM_SKIP_CUDA_BUILD=1 ignored: CUDA libs are not CUDA ${CUDA_RUNTIME}"
  SKIP_CUDA=0
fi
vk_missing=0
if [[ ! -s "$OUT_VK" ]] \
  || { [[ ! -e "$OUT_LIB_VK/libggml-vulkan.so" ]] && [[ ! -e "$OUT_LIB_VK/libggml-vulkan.so.0" ]]; }; then
  vk_missing=1
fi
if [[ "$SKIP_CUDA" != "1" ]] \
  && cuda_stamp_matches \
  && [[ -s "$OUT_BIN" ]] \
  && [[ -f "$OUT_LIB/stickllm-cuda-register.so" ]] \
  && { [[ -e "$OUT_LIB/libggml-cuda.so" ]] || [[ -e "$OUT_LIB/libggml-cuda.so.0" ]] || [[ -e "$OUT_LIB/libggml-cuda.so.0.26.0" ]]; } \
  && { [[ -e "$OUT_LIB/libllama-server-impl.so" ]] || [[ -e "$OUT_LIB/libllama.so.0" ]]; } \
  && [[ "$vk_missing" -eq 1 ]]; then
  SKIP_CUDA=1
  echo "Resuming llama build: CUDA intact → Vulkan+CPU only"
fi

echo "Building llama.cpp ${STICKLLM_LLAMA_TAG:-master} with CUDA ${CUDA_RUNTIME} (arch 86) + Vulkan + CPU…"
echo "CUDA devel image: ${CUDA_IMAGE_REF}"

# Git Bash on Windows rewrites Unix Docker paths; disable conversion.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

docker run --rm \
  -e "STICKLLM_LLAMA_TAG=${STICKLLM_LLAMA_TAG}" \
  -e "STICKLLM_LLAMA_REQUIRE_PIN=${STICKLLM_LLAMA_REQUIRE_PIN}" \
  -e "STICKLLM_SKIP_CUDA_BUILD=${SKIP_CUDA}" \
  -e "STICKLLM_FORCE_LLAMA_BUILD=${FORCE_BUILD}" \
  -e "STICKLLM_CUDA_RUNTIME=${CUDA_RUNTIME}" \
  -e "STICKLLM_CUDA_IMAGE=${CUDA_IMAGE_REF}" \
  -v "${ROOT}:/work" \
  -w //work \
  "${CUDA_IMAGE_REF}" \
  bash //work/scripts/lib/docker-build-llama.sh

if ! cuda_stamp_matches; then
  echo "build-llama-server: $CUDA_STAMP does not say CUDA ${CUDA_RUNTIME} after the build" >&2
  exit 1
fi
if ! llama_stamp_matches; then
  echo "build-llama-server: $CUDA_STAMP llama_cpp_commit does not match pin $STICKLLM_LLAMA_TAG" >&2
  exit 1
fi

echo "OK → $OUT_BIN"
ls -lh "$OUT_BIN"
ls -lh "$OUT_LIB" | head -n 40
