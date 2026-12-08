#!/bin/bash
# Fail the bake unless the image ships exactly one kernel, and it is the pinned
# StickLLM shipped version. Also require the ISO/binary live/ vmlinuz to match.
#
# Usage:
#   check-shipped-kernel.sh --root <chroot|squash> [--live-dir <dir-with-vmlinuz>]
#   check-shipped-kernel.sh --root <chroot|squash> [--iso <path.iso>]
set -euo pipefail

SHIPPED_KVER="${STICKLLM_SHIPPED_KVER:-6.12.121+deb13-amd64}"
ROOT=""
LIVE_DIR=""
ISO=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --root) ROOT="${2:-}"; shift 2 ;;
    --live-dir) LIVE_DIR="${2:-}"; shift 2 ;;
    --iso) ISO="${2:-}"; shift 2 ;;
    -h|--help)
      echo "Usage: $0 --root DIR [--live-dir DIR | --iso FILE]" >&2
      exit 0
      ;;
    *)
      echo "STICKLLM ERROR: unknown arg: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -z "$ROOT" || ! -d "$ROOT" ]]; then
  echo "STICKLLM ERROR: --root DIR required (chroot or unpacked squash)" >&2
  exit 2
fi

modules_dir=""
for cand in "${ROOT}/lib/modules" "${ROOT}/usr/lib/modules"; do
  if [[ -d "$cand" ]]; then
    modules_dir="$cand"
    break
  fi
done
if [[ -z "$modules_dir" ]]; then
  echo "STICKLLM ERROR: no lib/modules under ${ROOT}" >&2
  exit 1
fi

mapfile -t KVERS < <(
  find "$modules_dir" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null | sort
)
# Keep only dirs that look like real installed kernels (modules.dep or kernel/updates).
REAL_KVERS=()
for k in "${KVERS[@]:-}"; do
  [[ -z "$k" ]] && continue
  if [[ -f "${modules_dir}/${k}/modules.dep" || -f "${modules_dir}/${k}/modules.dep.bin" \
     || -d "${modules_dir}/${k}/kernel" || -d "${modules_dir}/${k}/updates" ]]; then
    REAL_KVERS+=("$k")
  fi
done

echo "STICKLLM shipped-kernel check: root=${ROOT}"
echo "STICKLLM shipped-kernel check: expected=${SHIPPED_KVER}"
echo "STICKLLM shipped-kernel check: found_in_modules=${REAL_KVERS[*]:-<none>}"

if [[ ${#REAL_KVERS[@]} -ne 1 ]]; then
  echo "STICKLLM ERROR: expected exactly one kernel under ${modules_dir}, found ${#REAL_KVERS[@]}" >&2
  printf '  %s\n' "${REAL_KVERS[@]:-}" >&2
  exit 1
fi
if [[ "${REAL_KVERS[0]}" != "${SHIPPED_KVER}" ]]; then
  echo "STICKLLM ERROR: shipped kernel is '${REAL_KVERS[0]}', expected '${SHIPPED_KVER}'" >&2
  exit 1
fi

# Byte-compare chroot boot kernel ↔ live/vmlinuz (no `file`/`strings` parsing —
# bake2 failed when `file` was missing and version stayed <unparsed>).
CHROOT_VZ="${ROOT}/boot/vmlinuz-${SHIPPED_KVER}"
LIVE_VZ=""
TMP_ISO_EXTRACT=""
cleanup() {
  if [[ -n "$TMP_ISO_EXTRACT" && -d "$TMP_ISO_EXTRACT" ]]; then
    rm -rf "$TMP_ISO_EXTRACT"
  fi
}
trap cleanup EXIT

if [[ -n "$ISO" ]]; then
  if [[ ! -f "$ISO" ]]; then
    echo "STICKLLM ERROR: --iso not a file: ${ISO}" >&2
    exit 1
  fi
  TMP_ISO_EXTRACT="$(mktemp -d)"
  if ! xorriso -osirrox on -indev "$ISO" -extract /live/vmlinuz "${TMP_ISO_EXTRACT}/vmlinuz" >/dev/null 2>&1; then
    echo "STICKLLM ERROR: cannot extract /live/vmlinuz from ${ISO}" >&2
    exit 1
  fi
  LIVE_VZ="${TMP_ISO_EXTRACT}/vmlinuz"
elif [[ -n "$LIVE_DIR" ]]; then
  if [[ -f "${LIVE_DIR}/vmlinuz" ]]; then
    LIVE_VZ="${LIVE_DIR}/vmlinuz"
  else
    echo "STICKLLM ERROR: missing ${LIVE_DIR}/vmlinuz" >&2
    ls -la "$LIVE_DIR" >&2 || true
    exit 1
  fi
else
  echo "STICKLLM ERROR: pass --live-dir or --iso to verify the live/ kernel" >&2
  exit 2
fi

echo "STICKLLM shipped-kernel check: chroot_vmlinuz=${CHROOT_VZ}"
echo "STICKLLM shipped-kernel check: live_vmlinuz=${LIVE_VZ}"

if [[ ! -f "${CHROOT_VZ}" ]]; then
  echo "STICKLLM ERROR: missing chroot kernel image ${CHROOT_VZ}" >&2
  ls -la "${ROOT}/boot" >&2 || true
  exit 1
fi
if [[ ! -f "${LIVE_VZ}" ]]; then
  echo "STICKLLM ERROR: missing live vmlinuz ${LIVE_VZ}" >&2
  exit 1
fi
if ! cmp -s "${CHROOT_VZ}" "${LIVE_VZ}"; then
  echo "STICKLLM ERROR: live/vmlinuz differs from ${CHROOT_VZ}" >&2
  ls -la "${CHROOT_VZ}" "${LIVE_VZ}" >&2 || true
  exit 1
fi

echo "STICKLLM shipped-kernel check: OK (exactly one kernel ${SHIPPED_KVER}; live/vmlinuz cmp-equal to boot/vmlinuz-${SHIPPED_KVER})"
