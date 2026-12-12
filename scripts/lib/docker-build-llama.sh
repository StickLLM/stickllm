#!/bin/bash
# Runs inside nvidia/cuda devel container. Repo mounted at /work.
set -euo pipefail

TAG="${STICKLLM_LLAMA_TAG:-}"
OUT_BIN="/work/overlay/opt/stickllm/bin/llama-server"
OUT_LIB="/work/overlay/opt/stickllm/lib"
mkdir -p "$(dirname "$OUT_BIN")" "$OUT_LIB"

# Clone llama.cpp at a branch/tag OR a full/short commit SHA (v0.8.28 pin).
# Unpinned `master` is refused when STICKLLM_LLAMA_REQUIRE_PIN=1 (bake default).
clone_llama_cpp() {
  local dest="$1"
  rm -rf "$dest"
  if [[ -z "$TAG" ]]; then
    if [[ "${STICKLLM_LLAMA_REQUIRE_PIN:-}" == "1" ]]; then
      echo "docker-build-llama: STICKLLM_LLAMA_TAG empty but STICKLLM_LLAMA_REQUIRE_PIN=1" >&2
      exit 1
    fi
    echo "[stickllm] WARNING: cloning llama.cpp master (unpinned)" >&2
    git clone --depth 1 https://github.com/ggerganov/llama.cpp.git "$dest"
    return 0
  fi
  # Hex commit (7–40 chars): fetch that object without relying on a branch name.
  if [[ "$TAG" =~ ^[0-9a-fA-F]{7,40}$ ]]; then
    echo "[stickllm] cloning llama.cpp @ commit $TAG"
    git init "$dest"
    git -C "$dest" remote add origin https://github.com/ggerganov/llama.cpp.git
    # Full SHA preferred; short SHA works when unique on the remote.
    if ! git -C "$dest" fetch --depth 1 origin "$TAG"; then
      git -C "$dest" fetch --depth 1 origin "+refs/heads/*:refs/remotes/origin/*"
      git -C "$dest" fetch origin "$TAG"
    fi
    git -C "$dest" checkout --detach FETCH_HEAD 2>/dev/null || git -C "$dest" checkout --detach "$TAG"
    local got
    got="$(git -C "$dest" rev-parse HEAD)"
    echo "[stickllm] llama.cpp HEAD=$got (wanted $TAG)"
    case "$got" in
      "$TAG"*|*"$TAG"*) ;;
      *)
        # Allow short-SHA prefix match either way.
        if [[ "$got" != "$TAG"* && "$TAG" != "$got"* ]]; then
          echo "docker-build-llama: checked out $got, does not match pin $TAG" >&2
          exit 1
        fi
        ;;
    esac
    return 0
  fi
  echo "[stickllm] cloning llama.cpp --branch $TAG"
  git clone --depth 1 --branch "$TAG" https://github.com/ggerganov/llama.cpp.git "$dest"
}

# DRV1 (item 37): toolkit must be the CUDA runtime pinned next to the driver.
WANT_CUDA="${STICKLLM_CUDA_RUNTIME:-}"
CUDA_STAMP="$OUT_LIB/cuda-runtime.env"
if [[ -z "$WANT_CUDA" ]]; then
  echo "docker-build-llama: STICKLLM_CUDA_RUNTIME unset (run via scripts/build-llama-server.sh)" >&2
  exit 1
fi
if [[ "${CUDA_VERSION:-}" != "$WANT_CUDA" ]]; then
  echo "docker-build-llama: container CUDA_VERSION=${CUDA_VERSION:-?}, pin wants $WANT_CUDA" >&2
  exit 1
fi
stamp_cuda() { sed -n 's/^cuda_runtime_version=//p' "$CUDA_STAMP" 2>/dev/null | head -n1; }

# Devel image already ships the CUDA toolkit. Drop NVIDIA's apt list so a mid-
# sync Packages.gz size mismatch cannot fail apt-get update (set -e).
rm -f /etc/apt/sources.list.d/cuda*.list

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  git cmake build-essential curl ca-certificates

# Skip CUDA rebuild when binaries already present (Vulkan-only resume).
# STICKLLM_SKIP_CUDA_BUILD=1 wins even with FORCE (resume after Vulkan fail).
SKIP_CUDA=0
if [[ "$(stamp_cuda)" != "$WANT_CUDA" ]]; then
  echo "[stickllm] CUDA libs are not CUDA $WANT_CUDA (stamp: $(stamp_cuda || true)) → CUDA rebuild"
elif [[ "${STICKLLM_SKIP_CUDA_BUILD:-}" == "1" ]] \
  && [[ -s "$OUT_BIN" ]] \
  && [[ -f "$OUT_LIB/stickllm-cuda-register.so" ]] \
  && { [[ -f "$OUT_LIB/libggml-cuda.so" ]] || [[ -f "$OUT_LIB/libggml-cuda.so.0" ]] || [[ -f "$OUT_LIB/libggml-cuda.so.0.26.0" ]]; }; then
  SKIP_CUDA=1
  echo "[stickllm] skipping CUDA rebuild (STICKLLM_SKIP_CUDA_BUILD=1; artifacts present)"
elif [[ -s "$OUT_BIN" && -f "$OUT_LIB/stickllm-cuda-register.so" \
  && ( -f "$OUT_LIB/libggml-cuda.so" || -f "$OUT_LIB/libggml-cuda.so.0" ) \
  && "${STICKLLM_FORCE_LLAMA_BUILD:-}" != "1" ]]; then
  SKIP_CUDA=1
  echo "[stickllm] skipping CUDA rebuild (existing $OUT_BIN + libggml-cuda)"
fi

if [[ "$SKIP_CUDA" -eq 0 ]]; then
clone_llama_cpp /tmp/llama.cpp

# Devel images ship libcuda stubs only (no GPU driver).
export LIBRARY_PATH=/usr/local/cuda/lib64/stubs:${LIBRARY_PATH:-}
export LD_LIBRARY_PATH=/usr/local/cuda/lib64/stubs:${LD_LIBRARY_PATH:-}
ln -sf /usr/local/cuda/lib64/stubs/libcuda.so /usr/lib/x86_64-linux-gnu/libcuda.so
ln -sf /usr/local/cuda/lib64/stubs/libcuda.so /usr/lib/x86_64-linux-gnu/libcuda.so.1

cmake -S /tmp/llama.cpp -B /tmp/llama.cpp/build \
  -DGGML_CUDA=ON \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CUDA_ARCHITECTURES=86 \
  -DCMAKE_EXE_LINKER_FLAGS='-L/usr/local/cuda/lib64/stubs -Wl,-rpath-link,/usr/local/cuda/lib64/stubs' \
  -DCMAKE_SHARED_LINKER_FLAGS='-L/usr/local/cuda/lib64/stubs -Wl,-rpath-link,/usr/local/cuda/lib64/stubs'

cmake --build /tmp/llama.cpp/build --target llama-server -j"$(nproc)"

BIN=""
for c in /tmp/llama.cpp/build/bin/llama-server /tmp/llama.cpp/build/llama-server; do
  if [[ -x "$c" ]]; then BIN="$c"; break; fi
done
test -n "$BIN"

install -m 755 "$BIN" "$OUT_BIN"

# Bundle all llama.cpp shared objects (thin llama-server links to these).
find /tmp/llama.cpp/build -type f \( -name '*.so' -o -name '*.so.*' \) -exec cp -a {} "$OUT_LIB/" \;
# Also from bin/ for versioned names produced there
cp -a /tmp/llama.cpp/build/bin/*.so* "$OUT_LIB/" 2>/dev/null || true

# Old-toolkit runtimes (e.g. libcudart.so.12 from the 12.4 image) must not ride along.
rm -f "$OUT_LIB"/libcudart.so* "$OUT_LIB"/libcublas.so* "$OUT_LIB"/libcublasLt.so* "$OUT_LIB"/libnccl.so* "$CUDA_STAMP"
cp -a /usr/local/cuda/lib64/libcudart.so* "$OUT_LIB/" 2>/dev/null || true
cp -a /usr/local/cuda/lib64/libcublas.so* "$OUT_LIB/" 2>/dev/null || true
cp -a /usr/local/cuda/lib64/libcublasLt.so* "$OUT_LIB/" 2>/dev/null || true
# NCCL is pulled in by recent ggml-cuda builds
cp -aL /usr/lib/x86_64-linux-gnu/libnccl.so* "$OUT_LIB/" 2>/dev/null || true
cp -aL /usr/local/cuda/lib64/libnccl.so* "$OUT_LIB/" 2>/dev/null || true

# Drop broken absolute symlinks that point outside the stick
find "$OUT_LIB" -type l ! -exec test -e {} \; -delete 2>/dev/null || true

# Ship real SONAME files (not symlinks): Docker→NTFS bind mounts turn ln -s into
# empty 0-byte files. Also pick the newest versioned .so (b13026 ships .1.1.1 /
# .1.2.0; hardcoding .1.0.0 left stale Nov libs that need GLIBC_2.38).
newest_so() {
  local prefix="$1"
  local best=""
  local f base
  # Only three-part versions (e.g. .1.1.1 / .1.2.0), never .so.1 soname stubs.
  while IFS= read -r f; do
    [[ -f "$f" && ! -L "$f" && -s "$f" ]] || continue
    base="$(basename "$f")"
    [[ "$base" =~ ^${prefix}\.so\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || continue
    best="$f"
  done < <(ls -1 "$OUT_LIB/${prefix}".so.[0-9]*.[0-9]*.[0-9]* 2>/dev/null | sort -V)
  [[ -n "$best" ]] && basename "$best"
}
# Drop stale older versioned libs so the loader cannot pick a mismatched ABI.
for prefix in libllama libllama-common libggml libggml-base libmtmd; do
  newest="$(newest_so "$prefix" || true)"
  [[ -n "$newest" ]] || continue
  for f in "$OUT_LIB/${prefix}".so.[0-9]*.[0-9]*.[0-9]*; do
    [[ -f "$f" && ! -L "$f" ]] || continue
    [[ "$(basename "$f")" == "$newest" ]] && continue
    rm -f "$f"
  done
done
link_soname_prefix() {
  local prefix="$1"
  local ver
  ver="$(newest_so "$prefix" || true)"
  [[ -n "$ver" ]] || return 0
  rm -f "$OUT_LIB/${prefix}.so" "$OUT_LIB/${prefix}.so.1"
  cp -f "$OUT_LIB/$ver" "$OUT_LIB/${prefix}.so.1"
  cp -f "$OUT_LIB/$ver" "$OUT_LIB/${prefix}.so"
}
link_soname_prefix libllama
link_soname_prefix libllama-common
link_soname_prefix libggml
link_soname_prefix libggml-base
link_soname_prefix libmtmd
# register.so / dynamic loader often want libggml-cuda.so.0; tree may ship only .so
if [[ -f "$OUT_LIB/libggml-cuda.so" && ! -e "$OUT_LIB/libggml-cuda.so.0" ]]; then
  rm -f "$OUT_LIB/libggml-cuda.so.0"
  cp -f "$OUT_LIB/libggml-cuda.so" "$OUT_LIB/libggml-cuda.so.0"
elif [[ -f "$OUT_LIB/libggml-cuda.so.1.2.0" && ! -s "$OUT_LIB/libggml-cuda.so.0" ]]; then
  rm -f "$OUT_LIB/libggml-cuda.so.0" "$OUT_LIB/libggml-cuda.so"
  cp -f "$OUT_LIB/libggml-cuda.so.1.2.0" "$OUT_LIB/libggml-cuda.so.0"
  cp -f "$OUT_LIB/libggml-cuda.so.1.2.0" "$OUT_LIB/libggml-cuda.so"
fi
if [[ ! -e "$OUT_LIB/libggml-cpu.so" ]] || [[ ! -s "$OUT_LIB/libggml-cpu.so" ]]; then
  for cand in libggml-cpu-x64.so libggml-cpu-haswell.so libggml-cpu-zen4.so libggml-cpu-sse42.so; do
    if [[ -f "$OUT_LIB/$cand" ]]; then
      rm -f "$OUT_LIB/libggml-cpu.so"
      cp -f "$OUT_LIB/$cand" "$OUT_LIB/libggml-cpu.so"
      break
    fi
  done
fi

# Preload shim: register ggml_backend_cuda_reg when libggml does not NEEDED cuda
# (shared-backend builds export ggml_backend_cuda_reg, not ggml_backend_init).
REGISTER_SRC="/work/overlay/opt/stickllm/lib/stickllm-cuda-register.c"
if [[ -f "$REGISTER_SRC" ]]; then
  gcc -shared -fPIC -o "$OUT_LIB/stickllm-cuda-register.so" "$REGISTER_SRC" -ldl
  chmod 755 "$OUT_LIB/stickllm-cuda-register.so"
fi

LD_LIBRARY_PATH="$OUT_LIB" "$OUT_BIN" --version
ls -lh "$OUT_BIN" "$OUT_LIB" | head -n 50

CUDA_MAJOR="${WANT_CUDA%%.*}"
CUDART="$(cd "$OUT_LIB" && ls -1 libcudart.so."${CUDA_MAJOR}".* 2>/dev/null | sort -V | tail -n1)"
if [[ -z "$CUDART" ]]; then
  echo "docker-build-llama: no libcudart.so.${CUDA_MAJOR}.* copied into $OUT_LIB" >&2
  exit 1
fi
GGML_CUDA_SO=""
for c in "$OUT_LIB/libggml-cuda.so" "$OUT_LIB/libggml-cuda.so.0"; do
  [[ -s "$c" ]] && { GGML_CUDA_SO="$c"; break; }
done
if [[ -n "$GGML_CUDA_SO" ]] && ! readelf -d "$GGML_CUDA_SO" | grep -q "libcudart.so.${CUDA_MAJOR}\b"; then
  echo "docker-build-llama: $GGML_CUDA_SO does not link libcudart.so.${CUDA_MAJOR}" >&2
  readelf -d "$GGML_CUDA_SO" | grep NEEDED >&2 || true
  exit 1
fi
LLAMA_HEAD=""
if [[ -d /tmp/llama.cpp/.git ]]; then
  LLAMA_HEAD="$(git -C /tmp/llama.cpp rev-parse HEAD 2>/dev/null || true)"
fi
{
  echo "cuda_runtime_version=${WANT_CUDA}"
  echo "cuda_devel_image=${STICKLLM_CUDA_IMAGE:-unknown}"
  echo "libcudart=${CUDART}"
  echo "llama_cpp_tag=${TAG:-master}"
  echo "llama_cpp_commit=${LLAMA_HEAD:-${TAG:-unknown}}"
} >"$CUDA_STAMP"
echo "[stickllm] CUDA stamp: $(tr '\n' ' ' <"$CUDA_STAMP")"
fi

# Vulkan binary for AMD/Intel (and NVIDIA fallback). Separate tree + lib-vulkan/
# so CUDA libggml* is never overwritten. CUDA remains default on NVIDIA hosts.
echo "[stickllm] building Vulkan llama-server…"
# CUDA devel image is Ubuntu jammy (main only by default). Enable universe for
# glslang/vulkan/SPIRV. ggml-vulkan needs glslc at build time — jammy has no
# glslc package; pull LunarG shaderc (~6MB) for /usr/bin/glslc.
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  software-properties-common curl gnupg ca-certificates >/dev/null
add-apt-repository -y universe >/dev/null 2>&1 || true
install -d -m 0755 /usr/share/keyrings
curl -fsSL https://packages.lunarg.com/lunarg-signing-key-pub.asc \
  | gpg --dearmor -o /usr/share/keyrings/lunarg.gpg
echo "deb [signed-by=/usr/share/keyrings/lunarg.gpg] https://packages.lunarg.com/vulkan jammy main" \
  >/etc/apt/sources.list.d/lunarg-vulkan.list
rm -f /etc/apt/sources.list.d/cuda*.list
apt-get update
# vulkan-headers is required: LunarG libvulkan-dev is loader-only (no vulkan.h).
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  libvulkan-dev vulkan-headers glslang-tools glslang-dev spirv-tools spirv-headers \
  vulkan-tools pkg-config shaderc
command -v glslc >/dev/null || {
  echo "docker-build-llama: glslc missing after LunarG shaderc install" >&2
  exit 1
}
glslc --version | head -1
test -f /usr/include/vulkan/vulkan.h || {
  echo "docker-build-llama: missing /usr/include/vulkan/vulkan.h (install vulkan-headers)" >&2
  exit 1
}
# Prefer apt SPIRV-HeadersConfig.cmake; else install Khronos headers to /usr/local.
SPIRV_HEADERS_DIR=""
if [[ -f /usr/share/cmake/SPIRV-Headers/SPIRV-HeadersConfig.cmake ]]; then
  SPIRV_HEADERS_DIR=/usr/share/cmake/SPIRV-Headers
else
  echo "[stickllm] installing Khronos SPIRV-Headers (CMake config)"
  rm -rf /tmp/SPIRV-Headers
  git clone --depth 1 https://github.com/KhronosGroup/SPIRV-Headers.git /tmp/SPIRV-Headers
  cmake -S /tmp/SPIRV-Headers -B /tmp/SPIRV-Headers/build -DCMAKE_INSTALL_PREFIX=/usr/local
  cmake --install /tmp/SPIRV-Headers/build
  SPIRV_HEADERS_DIR=/usr/local/share/cmake/SPIRV-Headers
fi
test -f "$SPIRV_HEADERS_DIR/SPIRV-HeadersConfig.cmake"
GLSLC_BIN="$(command -v glslc)"
VULKAN_LIB="$(readlink -f /usr/lib/x86_64-linux-gnu/libvulkan.so 2>/dev/null || true)"
[[ -n "$VULKAN_LIB" && -f "$VULKAN_LIB" ]] || VULKAN_LIB=/usr/lib/x86_64-linux-gnu/libvulkan.so
OUT_LIB_VK="/work/overlay/opt/stickllm/lib-vulkan"
mkdir -p "$OUT_LIB_VK"
clone_llama_cpp /tmp/llama.cpp-vulkan
cmake -S /tmp/llama.cpp-vulkan -B /tmp/llama.cpp-vulkan/build \
  -DGGML_VULKAN=ON \
  -DGGML_CUDA=OFF \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH=/usr/local \
  -DSPIRV-Headers_DIR="$SPIRV_HEADERS_DIR" \
  -DVulkan_INCLUDE_DIR=/usr/include \
  -DVulkan_LIBRARY="$VULKAN_LIB" \
  -DVulkan_GLSLC_EXECUTABLE="$GLSLC_BIN"
cmake --build /tmp/llama.cpp-vulkan/build --target llama-server -j"$(nproc)"
VK_BIN=""
for c in /tmp/llama.cpp-vulkan/build/bin/llama-server /tmp/llama.cpp-vulkan/build/llama-server; do
  if [[ -x "$c" ]]; then VK_BIN="$c"; break; fi
done
test -n "$VK_BIN"
OUT_VK="/work/overlay/opt/stickllm/bin/llama-server-vulkan"
install -m 755 "$VK_BIN" "$OUT_VK"
find /tmp/llama.cpp-vulkan/build -type f \( -name 'libggml*.so*' -o -name 'libllama*.so*' \) \
  -exec cp -a {} "$OUT_LIB_VK/" \; 2>/dev/null || true
cp -a /tmp/llama.cpp-vulkan/build/bin/*.so* "$OUT_LIB_VK/" 2>/dev/null || true
find "$OUT_LIB_VK" -type l ! -exec test -e {} \; -delete 2>/dev/null || true
LD_LIBRARY_PATH="$OUT_LIB_VK" "$OUT_VK" --version || true
ls -lh "$OUT_VK" "$OUT_LIB_VK" | head -n 30
test -f "$OUT_LIB_VK/libggml-vulkan.so" || test -f "$OUT_LIB_VK/libggml-vulkan.so.0" || {
  echo "docker-build-llama: missing libggml-vulkan after Vulkan build" >&2
  exit 1
}

# CPU-only binary for no-GPU hosts (ISS-018). Separate tree + lib-cpu/ —
# never overwrite CUDA/Vulkan libggml*.so (that dropped backend NEEDED and left
# --list-devices with CPU only while STICKLLM_BACKEND=cuda/vulkan).
echo "[stickllm] building CPU llama-server…"
OUT_LIB_CPU="/work/overlay/opt/stickllm/lib-cpu"
mkdir -p "$OUT_LIB_CPU"
clone_llama_cpp /tmp/llama.cpp-cpu
cmake -S /tmp/llama.cpp-cpu -B /tmp/llama.cpp-cpu/build \
  -DGGML_CUDA=OFF \
  -DGGML_VULKAN=OFF \
  -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/llama.cpp-cpu/build --target llama-server -j"$(nproc)"
CPU_BIN=""
for c in /tmp/llama.cpp-cpu/build/bin/llama-server /tmp/llama.cpp-cpu/build/llama-server; do
  if [[ -x "$c" ]]; then CPU_BIN="$c"; break; fi
done
test -n "$CPU_BIN"
OUT_CPU="/work/overlay/opt/stickllm/bin/llama-server-cpu"
install -m 755 "$CPU_BIN" "$OUT_CPU"
find /tmp/llama.cpp-cpu/build -type f \( -name 'libggml*.so*' -o -name 'libllama*.so*' \) \
  -exec cp -a {} "$OUT_LIB_CPU/" \; 2>/dev/null || true
cp -a /tmp/llama.cpp-cpu/build/bin/*.so* "$OUT_LIB_CPU/" 2>/dev/null || true
find "$OUT_LIB_CPU" -type l ! -exec test -e {} \; -delete 2>/dev/null || true
# CPU binary must use lib-cpu at runtime (stickllm-llama-start sets this on CPU path
# only when needed; default rpath/LD path still OK if libs are self-contained).
LD_LIBRARY_PATH="$OUT_LIB_CPU" "$OUT_CPU" --version || true
ls -lh "$OUT_CPU" "$OUT_LIB_CPU" | head -n 30
# Sanity: CUDA + Vulkan libs must still be present and not replaced by CPU.
test -f "$OUT_LIB/libggml-cuda.so" || test -f "$OUT_LIB/libggml-cuda.so.0" || {
  echo "docker-build-llama: missing libggml-cuda after CPU build" >&2
  exit 1
}
test -f "$OUT_LIB_VK/libggml-vulkan.so" || test -f "$OUT_LIB_VK/libggml-vulkan.so.0" || {
  echo "docker-build-llama: missing libggml-vulkan after CPU build" >&2
  exit 1
}
echo "docker-build-llama: OK (cuda lib/ + vulkan lib-vulkan/ + cpu lib-cpu/ + register shim)"
