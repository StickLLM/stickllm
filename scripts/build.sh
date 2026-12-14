#!/usr/bin/env bash
# Reproducible StickLLM live ISO build (Debian live-build in Docker).
# Host profile toml: amd-rtx3090 (hardware defaults; not part of ISO filename).
#
# ISO naming (v0.3.7+): StickLLM-vX.Y.Z.iso  (exact; no .hybrid / no profile)
# Through v0.3.6 ships used stickllm-amd-rtx3090-v*.hybrid.iso — leave those alone.
#
# Important on Windows: live-build/debootstrap must run on a Docker named
# volume (Linux fs). Building directly on a OneDrive/NTFS bind mount fails
# with "Tried to extract package, but file already exists".
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# ISS-302 / KIND1: the image kind is chosen on the command line, every bake, before any work.
# STICKLLM_BUILD_KIND / BUILD_KIND in the environment never count; the flag overwrites them.
refuse_kind() {
  echo "REFUSE: ${1}. Run ./scripts/build.sh --kind lab|release (no default; the environment is ignored)." >&2
  exit 2
}
KIND=""
PRINT_DOCKER_RUN=0
# Item 39 / DRVGATE1: the pinned NVIDIA driver must be NVIDIA's latest production branch,
# or the operator says why not; the reason goes into the image's build manifest.
ALLOW_OLD_DRIVER=""
CHECK_DRIVER_ONLY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --kind)
      [[ $# -ge 2 ]] || refuse_kind "--kind needs a value"
      KIND="$2"
      shift 2
      ;;
    --kind=*)
      KIND="${1#--kind=}"
      shift
      ;;
    --print-docker-run)
      PRINT_DOCKER_RUN=1
      shift
      ;;
    --allow-old-driver)
      if [[ $# -lt 2 || -z "${2// /}" || "$2" == --* ]]; then
        echo "REFUSE: --allow-old-driver needs a reason in quotes, e.g. --allow-old-driver \"620 breaks Pascal cards in the lab\"." >&2
        exit 2
      fi
      ALLOW_OLD_DRIVER="$2"
      shift 2
      ;;
    --allow-old-driver=*)
      ALLOW_OLD_DRIVER="${1#--allow-old-driver=}"
      if [[ -z "${ALLOW_OLD_DRIVER// /}" ]]; then
        echo "REFUSE: --allow-old-driver needs a reason in quotes." >&2
        exit 2
      fi
      shift
      ;;
    --check-driver-only)
      CHECK_DRIVER_ONLY=1
      shift
      ;;
    *)
      refuse_kind "unknown argument '$1'"
      ;;
  esac
done
case "$KIND" in
  lab|release) ;;
  "") refuse_kind "no --kind given" ;;
  *) refuse_kind "--kind must be lab or release, got '${KIND}'" ;;
esac
unset BUILD_KIND
export STICKLLM_BUILD_KIND="$KIND"

# ISS-307 / NET1: Docker network for the bake containers. Default host (unchanged); bridge is
# opt-in for hosts where Docker Desktop's host-network path drops bulk downloads.
DOCKER_NET="${STICKLLM_DOCKER_NETWORK:-host}"
case "$DOCKER_NET" in
  host|bridge) ;;
  *)
    echo "REFUSE: STICKLLM_DOCKER_NETWORK must be host or bridge, got '${DOCKER_NET}'." >&2
    exit 2
    ;;
esac

PROFILE="amd-rtx3090"
# Next unshipped bake. Override only for a *new* version name.
# Never point this at a published or lab ISO (see refuse list below).
# Do not rebuild under 0.7.0–0.8.14 / methodc-a / nvidia-kms — those names are cut.
VERSION="${STICKLLM_VERSION:-0.8.29}"
VERSION_DIR="v${VERSION}"
# 0.8.16: STICKLLM_LAYOUT=ab (default) builds an OS-only source ISO and then the partitioned A/B
# disk image StickLLM-vX.Y.Z.img (scripts/lib/build-ab-image.sh). STICKLLM_LAYOUT=iso keeps the
# old single-partition hybrid ISO named StickLLM-vX.Y.Z.iso.
LAYOUT="${STICKLLM_LAYOUT:-ab}"
if [[ "$LAYOUT" == "ab" ]]; then
  ISO_NAME="${STICKLLM_ISO_NAME:-StickLLM-v${VERSION}-ab-source.iso}"
  IMG_NAME="StickLLM-v${VERSION}.img"
else
  ISO_NAME="${STICKLLM_ISO_NAME:-StickLLM-v${VERSION}.iso}"
  IMG_NAME=""
fi
OUT_DIR="${STICKLLM_OUT_DIR:-out}"
# STICKLLM_OUT_DIR may be absolute (e.g. /e/stickllm-build/out on another local
# drive when C: is short on space); otherwise it is relative to the repo root.
case "$OUT_DIR" in
  /*) OUT_HOST="$OUT_DIR" ;;
  *) OUT_HOST="${ROOT}/${OUT_DIR}" ;;
esac
CHECKSUM_FILE="checksums/v${VERSION}.sha256"
# 0.8.16+: baked default is Spark X2.6 4B Q8_0 (single GGUF). Change it with docs/CHANGE-DEFAULT-MODEL.md.
BASE_GGUF_1="Spark-X2.6-4B-Q8_0.gguf"
BASE_SHA_1="145c2aa606820663f26ad530b8fc141ed885e2e9ca29f9be7c3bfe8931d58b81"
BASE_HF_REPO="XHToken/Spark-X2.6-4B-GGUF"
VOL_WORK="stickllm-lb-work"

case "$VERSION_DIR" in
  v0.2.0|v0.2.1-local-nvidia-kbd|v0.3.0|v0.3.1|v0.3.2|v0.3.3|v0.3.4|v0.3.5|v0.3.6|v0.3.7|v0.3.8|v0.3.9|v0.4.0|v0.4.1|v0.4.2|v0.5.0|v0.5.1|v0.5.2|v0.6.4|v0.6.6|v0.6.7|v0.6.8|v0.6.9|v0.6.10|v0.6.11|v0.6.12|v0.7.0|v0.7.1|v0.7.2|v0.7.3-methodc-a|v0.7.4-nvidia-kms|v0.7.5|v0.7.6|v0.7.7|v0.7.8|v0.8.0|v0.8.1|v0.8.2|v0.8.3|v0.8.4|v0.8.5|v0.8.6|v0.8.7|v0.8.8|v0.8.9|v0.8.10|v0.8.11|v0.8.12|v0.8.13|v0.8.14|v0.8.15|v0.8.16|v0.8.17|v0.8.18|v0.8.19|v0.8.20|v0.8.21|v0.8.22|v0.8.23|v0.8.24|v0.8.25|v0.8.26|v0.8.27|v0.8.28)
    echo "REFUSE: VERSION=${VERSION} would overwrite a shipping artifact" >&2
    exit 1
    ;;
esac

# ISS-135 / EN1: no shared StickLink credential is baked. Sticks enroll with an owner code at
# first boot. Opt-in leak guard: STICKLINK_LAB_TOKEN_CHECK_FILE=<file holding the retired token>
# is mounted read-only so scripts/lib/check-no-lab-secrets.sh can prove the value is absent.
# The build never reads the operator's secrets directory on its own.
TOKEN_CHECK_ARGS=()
if [[ -n "${STICKLINK_LAB_TOKEN_CHECK_FILE:-}" ]]; then
  [[ -r "${STICKLINK_LAB_TOKEN_CHECK_FILE}" ]] || { echo "STICKLINK_LAB_TOKEN_CHECK_FILE is not readable" >&2; exit 2; }
  TOKEN_CHECK_ARGS=(-v "${STICKLINK_LAB_TOKEN_CHECK_FILE}:/run/lab-token-check:ro" -e "STICKLINK_LAB_TOKEN_CHECK_FILE=/run/lab-token-check")
fi

BUILD_COMMIT="${STICKLLM_BUILD_COMMIT:-$(git rev-parse --short HEAD 2>/dev/null || true)}"
BUILD_TIME="${STICKLLM_BUILD_TIME:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"
NVIDIA_GATE_REL="${VERSION_DIR}/nvidia-driver-gate.json"

LB_DOCKER_ARGS=(
  run --rm --privileged --network "$DOCKER_NET"
  -e "STICKLLM_VERSION=${VERSION}"
  -e "STICKLLM_BUILD_KIND=${KIND}"
  -e "STICKLLM_NVIDIA_GATE=/stickllm-out/${NVIDIA_GATE_REL}"
  -e "STICKLLM_BUILD_COMMIT=${BUILD_COMMIT}"
  -e "STICKLLM_BUILD_TIME=${BUILD_TIME}"
  -e "STICKLLM_DEBIAN_MIRROR=${STICKLLM_DEBIAN_MIRROR:-}"
  -e "STICKLLM_DEBIAN_SECURITY_MIRROR=${STICKLLM_DEBIAN_SECURITY_MIRROR:-}"
  -e "STICKLLM_A0_BUNDLE=${STICKLLM_A0_BUNDLE:-1}"
  -e "STICKLLM_LAYOUT=${LAYOUT}"
  -e "STICKLLM_A0_SEED=${STICKLLM_A0_SEED:-1}"
  "${TOKEN_CHECK_ARGS[@]}"
  -v "${ROOT}:/stickllm:ro"
  -v "${OUT_HOST}:/stickllm-out"
  -v "${VOL_WORK}:/work"
  -w //work
  debian:bookworm
  bash //stickllm/scripts/lib/docker-build-live.sh
)
if (( PRINT_DOCKER_RUN )); then
  printf '%s\n' docker "${LB_DOCKER_ARGS[@]}"
  exit 0
fi
echo "=== BUILD_KIND=${KIND} VERSION=${VERSION} PROFILE=${PROFILE} commit=${BUILD_COMMIT} docker_network=${DOCKER_NET} (start) ==="

run_py() {
  if [[ -x /c/Python314/python.exe ]]; then
    /c/Python314/python.exe "$@"
  elif command -v python3 >/dev/null 2>&1; then
    python3 "$@"
  else
    python "$@"
  fi
}
host_path() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}

# Cache/host preflight before any container work (Kokoro, Spark GGUF Docker visibility,
# NVIDIA .run sha, A0 volume, free space). Gates below still run; skip them here.
echo "=== Preflight: host/cache inputs (scripts/preflight-bake.sh) ==="
export STICKLLM_OUT_DIR="${OUT_HOST}"
if ! STICKLLM_PREFLIGHT_SKIP_GATES=1 ./scripts/preflight-bake.sh; then
  echo "REFUSE: preflight-bake.sh failed (missing cache/host inputs). Nothing was built." >&2
  exit 1
fi

# Item 39 / DRVGATE1: before any work. Offline/tests: STICKLLM_NVIDIA_PB_FIXTURE=<saved lookup JSON>.
echo "=== NVIDIA driver gate: live-build/nvidia-driver.pin vs NVIDIA's latest Linux production branch ==="
mkdir -p "${OUT_HOST}/${VERSION_DIR}"
NVIDIA_GATE_FILE="${OUT_HOST}/${NVIDIA_GATE_REL}"
if ! run_py scripts/lib/nvidia_driver_freshness.py \
  --pin live-build/nvidia-driver.pin \
  --allow-old-driver "$ALLOW_OLD_DRIVER" \
  --write "$(host_path "$NVIDIA_GATE_FILE")"; then
  echo "REFUSE: NVIDIA driver gate failed (see NVIDIA_DRIVER_GATE ERROR above). Nothing was built." >&2
  exit 1
fi
if (( CHECK_DRIVER_ONLY )); then
  echo "=== --check-driver-only: gate record ${NVIDIA_GATE_FILE}; stopping before any build work ==="
  exit 0
fi

# Item 40 / ADDON1: every engine/add-on pin artifact must be published; downloaded
# sha256 must match the pin. Empty sha256 = FAIL. Fixture override:
# STICKLLM_ADDON_GATE_BASE_URL=http://127.0.0.1:<port>
echo "=== Add-on publish gate: pin sha256 must match downloaded published blobs ==="
ADDON_GATE_REL="${VERSION_DIR}/addon-publish-gate.json"
ADDON_GATE_FILE="${OUT_HOST}/${ADDON_GATE_REL}"
if ! run_py scripts/lib/addon_publish_gate.py \
  --write "$(host_path "$ADDON_GATE_FILE")"; then
  echo "REFUSE: add-on publish gate failed (see ADDON_PUBLISH_GATE FAIL above). Nothing was built." >&2
  exit 1
fi

# A0PRE1 / ISS-330: Data seed must be R2-published and sha256-pinned; when
# A0_DATA_SEED is set, its config_digest (image id) must match the pin.
echo "=== A0 Data seed gate: pin digest + published ≤5 GiB seed must match ==="
A0_SEED_GATE_REL="${VERSION_DIR}/a0-data-seed-gate.json"
A0_SEED_GATE_FILE="${OUT_HOST}/${A0_SEED_GATE_REL}"
A0_SEED_GATE_ARGS=(--write "$(host_path "$A0_SEED_GATE_FILE")")
if [[ -n "${A0_DATA_SEED:-}" ]]; then
  A0_SEED_GATE_ARGS+=(--seed-dir "$(host_path "$A0_DATA_SEED")" --require-seed-dir)
fi
if ! run_py scripts/lib/a0_data_seed_gate.py "${A0_SEED_GATE_ARGS[@]}"; then
  echo "REFUSE: A0 Data seed gate failed (see A0_DATA_SEED_GATE FAIL above). Nothing was built." >&2
  echo "Build/upload the ≤5 GiB seed (scripts/build-a0-data-seed.sh on D:), pin data_seed_* in agent-zero.pin, set A0_DATA_SEED." >&2
  exit 1
fi

# Method C peer wheels must be vendored before bake (no first-boot pip).
if [[ ! -d overlay/opt/stickllm/methodc-wheelhouse ]] || \
   [[ "$(find overlay/opt/stickllm/methodc-wheelhouse -name '*.whl' 2>/dev/null | wc -l | tr -d ' ')" -lt 5 ]]; then
  echo "Method C wheelhouse missing — running scripts/vendor-methodc-wheels.sh…"
  ./scripts/vendor-methodc-wheels.sh
fi


echo "=== StickLLM build (${ISO_NAME}) ==="
# Which update public key goes into this image (ISS-188): release = production key only; lab needs an opt-in.
if [[ -x /c/Python314/python.exe ]]; then
  /c/Python314/python.exe scripts/check-release-key.py
  /c/Python314/python.exe scripts/check-release-creds.py
elif command -v python3 >/dev/null 2>&1; then
  python3 scripts/check-release-key.py
  python3 scripts/check-release-creds.py
else
  python scripts/check-release-key.py
  python scripts/check-release-creds.py
fi
./scripts/verify-host.sh

# 0.8.16: one baked model, Spark X2.6 4B Q8_0 (chat + app agent).
mkdir -p models/appagent
for pair in "${BASE_GGUF_1}|${BASE_SHA_1}"; do
  f="${pair%%|*}"
  sha="${pair##*|}"
  if [[ ! -f "models/appagent/${f}" ]]; then
    echo "Base model missing — fetching ${f}…"
    curl -fL --retry 3 -o "models/appagent/${f}.part" \
      "https://huggingface.co/${BASE_HF_REPO}/resolve/main/${f}"
    mv "models/appagent/${f}.part" "models/appagent/${f}"
  fi
  echo "${sha}  models/appagent/${f}" | sha256sum -c -
done

echo "Speech assets (image build only; the stick does not download these)…"
if [[ -x /c/Python314/python.exe ]]; then
  /c/Python314/python.exe scripts/download-speech.py
elif command -v python3 >/dev/null 2>&1; then
  python3 scripts/download-speech.py
else
  python scripts/download-speech.py
fi

./scripts/build-llama-server.sh

mkdir -p "$OUT_DIR"

# Git Bash on Windows rewrites Unix-style Docker paths; disable conversion.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

docker volume create "$VOL_WORK" >/dev/null

echo "Assembling live-build tree on Docker volume ${VOL_WORK}…"
docker "${LB_DOCKER_ARGS[@]}"

mkdir -p "${OUT_DIR}/${VERSION_DIR}"
# Prefer hybrid iso freshly written by docker-build-live into the out dir.
SRC_ISO=""
# docker-build-live writes live-image-amd64.hybrid.iso. A previous
# ISO of the same name must not shadow that fresh hybrid.
if [[ -f "${OUT_DIR}/live-image-amd64.hybrid.iso" ]]; then
  SRC_ISO="${OUT_DIR}/live-image-amd64.hybrid.iso"
elif [[ -f "${OUT_DIR}/${ISO_NAME}" ]]; then
  SRC_ISO="${OUT_DIR}/${ISO_NAME}"
elif compgen -G "${OUT_DIR}/*.hybrid.iso" >/dev/null; then
  shopt -s nullglob
  for f in "${OUT_DIR}"/*.hybrid.iso; do
    # Never treat a published shipping ISO name as the new build artifact.
    case "$(basename "$f")" in
      stickllm-amd-rtx3090.hybrid.iso|stickllm-amd-rtx3090-v0.2.hybrid.iso|stickllm-amd-rtx3090-v0.3.6.hybrid.iso)
        continue
        ;;
    esac
    SRC_ISO="$f"
    break
  done
fi
if [[ -z "$SRC_ISO" || ! -f "$SRC_ISO" ]]; then
  echo "ERROR: no new ISO in ${OUT_DIR}/"
  ls -la "$OUT_DIR" || true
  exit 1
fi
if [[ -n "${STICKLLM_ISO_PATH:-}" ]]; then
  mkdir -p "$(dirname "$STICKLLM_ISO_PATH")"
  cp -f "$SRC_ISO" "$STICKLLM_ISO_PATH"
  if [[ "$SRC_ISO" != "$STICKLLM_ISO_PATH" ]]; then
    rm -f "$SRC_ISO"
  fi
  (
    cd "$(dirname "$STICKLLM_ISO_PATH")"
    sha256sum -b "$(basename "$STICKLLM_ISO_PATH")" > "$(basename "$STICKLLM_ISO_PATH").sha256"
  )
  ls -lh "$STICKLLM_ISO_PATH"
  echo "=== Build complete: ${STICKLLM_ISO_PATH} ==="
  echo "Checksum: ${STICKLLM_ISO_PATH}.sha256"
else
  cp -f "$SRC_ISO" "${OUT_DIR}/${VERSION_DIR}/${ISO_NAME}"
  # Also leave a copy at ${OUT_DIR}/${ISO_NAME} for scripts that look there (not a shipping name).
  if [[ "$SRC_ISO" != "${OUT_DIR}/${ISO_NAME}" ]]; then
    cp -f "$SRC_ISO" "${OUT_DIR}/${ISO_NAME}"
  fi
  (
    cd "${OUT_DIR}/${VERSION_DIR}"
    sha256sum -b "${ISO_NAME}" > "SHA256SUMS"
  )
  if [[ "$OUT_DIR" == "out" ]]; then
    cp -f "${OUT_DIR}/${VERSION_DIR}/SHA256SUMS" "$CHECKSUM_FILE"
  fi
  ls -lh "${OUT_DIR}/${VERSION_DIR}/${ISO_NAME}"
  echo "=== Build complete: ${OUT_DIR}/${VERSION_DIR}/${ISO_NAME} ==="
  echo "Checksum: ${CHECKSUM_FILE}"
fi
if [[ "$LAYOUT" == "ab" ]]; then
  echo "=== Assembling A/B disk image ${IMG_NAME} ==="
  # A0PRE1: stage bindable Data seed into the IMG when a seed tree is available.
  # Host A0_DATA_SEED is for the bake-host gate (may be a Windows stub with
  # stickllm-docker.json). Overlay2 trees need ext4: set A0_DATA_SEED_VOLUME to a
  # Docker volume that already holds the seed (default path inside stickllm-a0-seed-work).
  # CAP_MKNOD: A0 seed trees include overlay2 whiteouts (char 0,0) and
  # volumes/backingFsBlockDev; copy_tree_preserving_hardlinks recreates them
  # with mknod (ISS-336 / A0DEV1). Without the cap, assemble EPERMs on copy2.
  AB_DOCKER_ARGS=(
    run --rm --network "$DOCKER_NET"
    --cap-add MKNOD
    -e "MODEL_GGUF=${BASE_GGUF_1}"
    -v "${ROOT}:/stickllm:ro"
    -v "${OUT_HOST}:/stickllm-out"
    -v "${VOL_WORK}:/work"
    -w //work
  )
  if [[ -n "${A0_DATA_SEED_VOLUME:-}" ]]; then
    SEED_IN_VOL="${A0_DATA_SEED_DOCKER_PATH:-/a0-seed-vol/build/work/seed-tree}"
    AB_DOCKER_ARGS+=(-e "A0_DATA_SEED=${SEED_IN_VOL}" -v "${A0_DATA_SEED_VOLUME}:/a0-seed-vol:ro")
    echo "[ab-image] A0_DATA_SEED_VOLUME=${A0_DATA_SEED_VOLUME} -> ${SEED_IN_VOL}"
  elif [[ -n "${A0_DATA_SEED:-}" ]]; then
    AB_DOCKER_ARGS+=(-e "A0_DATA_SEED=/a0-data-seed" -v "$(host_path "$A0_DATA_SEED"):/a0-data-seed:ro")
    echo "[ab-image] A0_DATA_SEED host bind -> /a0-data-seed"
  fi
  AB_DOCKER_ARGS+=(
    debian:bookworm
    bash //stickllm/scripts/lib/build-ab-image.sh
    "/stickllm-out/${VERSION_DIR}/${ISO_NAME}" "/stickllm-out/${VERSION_DIR}/${IMG_NAME}" "${VERSION}"
  )
  docker "${AB_DOCKER_ARGS[@]}"
  (
    cd "${OUT_HOST}/${VERSION_DIR}"
    sha256sum -b "${IMG_NAME}" "${ISO_NAME}" > SHA256SUMS
    cat SHA256SUMS
  )
  # Always refresh checksums/vX.Y.Z.sha256 for this VERSION (never overwrites other ships).
  cp -f "${OUT_HOST}/${VERSION_DIR}/SHA256SUMS" "$CHECKSUM_FILE"
fi
# CRED1: scan built ISO (and update-shaped source ISO) for hardcoded/default creds.
echo "=== CRED1 credential gate on build outputs ==="
CRED_ARGS=(--overlay overlay --grub boot/grub-ab.cfg)
if [[ -f "${OUT_HOST}/${VERSION_DIR}/${ISO_NAME}" ]]; then
  # Windows python.exe + 7z cannot open MSYS paths (/e/...) when MSYS_NO_PATHCONV=1; hand them a mixed path.
  CRED_ISO="${OUT_HOST}/${VERSION_DIR}/${ISO_NAME}"
  if command -v cygpath >/dev/null 2>&1; then CRED_ISO="$(cygpath -m "$CRED_ISO")"; fi
  CRED_ARGS+=(--iso "$CRED_ISO")
fi
# Extracting ~2 GB squashfs needs free temp space; prefer OUT_HOST when C: is tight.
CRED_TMP="${OUT_HOST}/_cred1-tmp"
mkdir -p "$CRED_TMP"
export TMPDIR="$CRED_TMP" TEMP="$CRED_TMP" TMP="$CRED_TMP"
if [[ -x /c/Python314/python.exe ]]; then
  /c/Python314/python.exe scripts/check-release-creds.py "${CRED_ARGS[@]}"
elif command -v python3 >/dev/null 2>&1; then
  python3 scripts/check-release-creds.py "${CRED_ARGS[@]}"
else
  python scripts/check-release-creds.py "${CRED_ARGS[@]}"
fi
# ISS-302 / KIND1: the squashfs inside the built ISO must carry the kind asked for on the command line.
echo "=== Build kind gate: squashfs etc/stickllm/build-kind must be '${KIND}' ==="
KIND_ISO="${STICKLLM_ISO_PATH:-${OUT_HOST}/${VERSION_DIR}/${ISO_NAME}}"
if command -v cygpath >/dev/null 2>&1; then KIND_ISO="$(cygpath -m "$KIND_ISO")"; fi
if [[ -x /c/Python314/python.exe ]]; then
  /c/Python314/python.exe scripts/check-build-kind.py --iso "$KIND_ISO" --expect "$KIND"
elif command -v python3 >/dev/null 2>&1; then
  python3 scripts/check-build-kind.py --iso "$KIND_ISO" --expect "$KIND"
else
  python scripts/check-build-kind.py --iso "$KIND_ISO" --expect "$KIND"
fi
# Item 39 / DRVGATE1: the squashfs must carry the pinned driver + CUDA runtime; the result
# (driver, CUDA, gate verdict/reason) lands in bake-report.json next to the IMG/ISO hashes.
echo "=== NVIDIA stamp check: squashfs driver/CUDA must match live-build/nvidia-driver.pin ==="
STAMP_ARGS=(--iso "$KIND_ISO" --pin live-build/nvidia-driver.pin)
if [[ -z "${STICKLLM_ISO_PATH:-}" ]]; then
  STAMP_ARGS+=(--sums "$(host_path "${OUT_HOST}/${VERSION_DIR}/SHA256SUMS")"
    --report "$(host_path "${OUT_HOST}/${VERSION_DIR}/bake-report.json")")
else
  STAMP_ARGS+=(--report "$(host_path "${STICKLLM_ISO_PATH}.bake-report.json")")
fi
run_py scripts/check-nvidia-stamp.py "${STAMP_ARGS[@]}"
echo "=== BUILD_KIND=${KIND} VERSION=${VERSION} commit=${BUILD_COMMIT} (end; marker verified in the squashfs) ==="
echo "Flash: docs/FLASH.md (Rufus DD on Windows, or dd on Linux)"
echo "Note: does not overwrite checksums/v0.3.6.sha256 or Drive golden; Naming: StickLLM-vX.Y.Z.iso"
