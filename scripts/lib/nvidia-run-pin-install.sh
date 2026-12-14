#!/bin/bash
# Install pinned NVIDIA .run userspace + kernel modules for the *shipped* image kernel.
# Used by live-build hook 0120 and by the isolated chroot proof — same file, no rewrite.
#
# Required env:
#   STICKLLM_NVIDIA_RUN       path to NVIDIA-Linux-x86_64-<ver>.run
#   STICKLLM_NVIDIA_VERSION   e.g. 575.57.08
#   STICKLLM_NVIDIA_SHA256    sha256 of the .run
#   STICKLLM_NVIDIA_MODULE_TYPE  proprietary|open (default proprietary)
#
# Optional:
#   STICKLLM_SHIPPED_KVER     default 6.12.121+deb13-amd64 (exact; no newest-kernel fallback)
#   STICKLLM_NVIDIA_WORKDIR   default /tmp/stickllm-nvidia-pin
#   STICKLLM_NVIDIA_INSTALL_MODE  full (default) | modules-stash
#       full: userspace to system paths + modules to updates/dkms (main R620 path)
#       modules-stash: build modules into a versioned tree; optional userspace prefix
#                     (legacy 580 second install — does not own updates/dkms)
#   STICKLLM_NVIDIA_MODULE_STASH  default /lib/modules/$KVER/stickllm-nvidia/$VERSION
#   STICKLLM_NVIDIA_USERSPACE_PREFIX  if set (modules-stash), install userspace under this prefix
#   STICKLLM_NVIDIA_SKIP_USERSPACE=1  modules only (no nvidia-installer userspace)
#   STICKLLM_NVIDIA_SKIP_MODULES=1    userspace only (isolated cmdline / prefix proof)
#   STICKLLM_NVIDIA_SKIP_ACTIVE=1     do not install into updates/dkms (stash only)
set -euo pipefail

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=nvidia_userspace_installer_args.sh
source "${_HERE}/nvidia_userspace_installer_args.sh"

VERSION="${STICKLLM_NVIDIA_VERSION:?STICKLLM_NVIDIA_VERSION required}"
SHA256="${STICKLLM_NVIDIA_SHA256:?STICKLLM_NVIDIA_SHA256 required}"
RUN_FILE="${STICKLLM_NVIDIA_RUN:?STICKLLM_NVIDIA_RUN required}"
MODULE_TYPE="${STICKLLM_NVIDIA_MODULE_TYPE:-proprietary}"
INSTALL_MODE="${STICKLLM_NVIDIA_INSTALL_MODE:-full}"
# Exact shipped kernel — never uname -r, never "newest installed".
KVER="${STICKLLM_SHIPPED_KVER:-6.12.121+deb13-amd64}"
WORKDIR="${STICKLLM_NVIDIA_WORKDIR:-/tmp/stickllm-nvidia-pin}"
MODULE_STASH="${STICKLLM_NVIDIA_MODULE_STASH:-/lib/modules/${KVER}/stickllm-nvidia/${VERSION}}"
USERSPACE_PREFIX="${STICKLLM_NVIDIA_USERSPACE_PREFIX:-}"
SKIP_USERSPACE="${STICKLLM_NVIDIA_SKIP_USERSPACE:-0}"
SKIP_MODULES="${STICKLLM_NVIDIA_SKIP_MODULES:-0}"
SKIP_ACTIVE="${STICKLLM_NVIDIA_SKIP_ACTIVE:-0}"
if [[ "${INSTALL_MODE}" == "modules-stash" ]]; then
  SKIP_ACTIVE=1
fi

IMAGE_PKG="linux-image-${KVER}"
HEADERS_PKG="linux-headers-${KVER}"
# Debian split-headers: exact paths (no globs).
HEADERS_COMMON="/usr/src/linux-headers-6.12.121+deb13-common"
HEADERS_ARCH="/usr/src/linux-headers-${KVER}"
KERNEL_BUILD="/lib/modules/${KVER}/build"

echo "STICKLLM NVIDIA install: version=${VERSION} module_type=${MODULE_TYPE}"
echo "STICKLLM NVIDIA install: shipped_kernel=${KVER}"
echo "STICKLLM NVIDIA install: host_uname=$(uname -r) (ignored)"

export DEBIAN_FRONTEND=noninteractive

echo "STICKLLM NVIDIA install: apt ${IMAGE_PKG} ${HEADERS_PKG} (+ build deps)"
apt-get install -y \
  build-essential dkms curl ca-certificates kmod pkg-config \
  "${IMAGE_PKG}" "${HEADERS_PKG}" \
  || {
    echo "STICKLLM ERROR: failed to install exact ${IMAGE_PKG} / ${HEADERS_PKG}" >&2
    apt-cache search "^linux-image-6.12" | head -20 || true
    exit 1
  }

# Fail loud if the exact shipped kernel tree is missing — no fallback.
if [[ ! -d "/lib/modules/${KVER}" ]]; then
  echo "STICKLLM ERROR: /lib/modules/${KVER} missing after installing ${IMAGE_PKG}" >&2
  echo "STICKLLM ERROR: installed kernels:" >&2
  ls -1 /lib/modules >&2 || true
  exit 1
fi

# Exact header path checks (no globs).
if [[ ! -d "${HEADERS_COMMON}" ]]; then
  echo "STICKLLM ERROR: missing exact headers common path ${HEADERS_COMMON}" >&2
  ls -la /usr/src >&2 || true
  exit 1
fi
if [[ ! -f "${HEADERS_COMMON}/include/linux/kernel.h" ]]; then
  echo "STICKLLM ERROR: missing ${HEADERS_COMMON}/include/linux/kernel.h" >&2
  exit 1
fi
if [[ ! -d "${HEADERS_ARCH}" ]]; then
  echo "STICKLLM ERROR: missing exact headers arch path ${HEADERS_ARCH}" >&2
  ls -la /usr/src >&2 || true
  exit 1
fi
if [[ ! -e "${KERNEL_BUILD}" ]]; then
  echo "STICKLLM ERROR: missing ${KERNEL_BUILD}" >&2
  exit 1
fi
BUILD_REAL="$(readlink -f "${KERNEL_BUILD}")"
if [[ "${BUILD_REAL}" != "${HEADERS_ARCH}" ]]; then
  echo "STICKLLM ERROR: ${KERNEL_BUILD} resolves to ${BUILD_REAL}, expected ${HEADERS_ARCH}" >&2
  exit 1
fi
echo "STICKLLM NVIDIA install: SYSSRC=${HEADERS_COMMON}"
echo "STICKLLM NVIDIA install: SYSOUT=${KERNEL_BUILD} -> ${BUILD_REAL}"
echo "STICKLLM NVIDIA install: MAKE_KERNELVERSION=$(make -C "${KERNEL_BUILD}" -s kernelversion)"

test -f "${RUN_FILE}"
echo "${SHA256}  ${RUN_FILE}" | sha256sum -c -

mkdir -p "${WORKDIR}/tmp"
rm -rf "${WORKDIR}/extract"
cd "${WORKDIR}"
# Bake hook 0120 already copies the staged .run into WORKDIR and sets
# STICKLLM_NVIDIA_RUN to that path. A blind cp then hits:
#   cp: '.../NVIDIA-….run' and '.../NVIDIA-….run' are the same file
# (bake1 2026-12-08). Skip when source and dest are already the same inode/path.
DEST_RUN="${WORKDIR}/NVIDIA-Linux-x86_64-${VERSION}.run"
if [[ -e "${RUN_FILE}" && -e "${DEST_RUN}" && "${RUN_FILE}" -ef "${DEST_RUN}" ]]; then
  echo "STICKLLM NVIDIA install: .run already in workdir (skip self-copy)"
elif [[ "$(readlink -f "${RUN_FILE}")" == "$(readlink -f "${DEST_RUN}" 2>/dev/null || true)" ]]; then
  echo "STICKLLM NVIDIA install: .run already in workdir (skip self-copy)"
else
  cp -f "${RUN_FILE}" "${DEST_RUN}"
fi
chmod +x "${DEST_RUN}"

echo "STICKLLM NVIDIA install: extract-only"
./"NVIDIA-Linux-x86_64-${VERSION}.run" --extract-only --target "${WORKDIR}/extract"
NVROOT="${WORKDIR}/extract"
test -x "${NVROOT}/nvidia-installer"

# Proprietary → kernel/; open → kernel-open/
KERNEL_SRC_DIR="${NVROOT}/kernel"
if [[ "${MODULE_TYPE}" == "open" ]]; then
  KERNEL_SRC_DIR="${NVROOT}/kernel-open"
fi
if [[ ! -d "${KERNEL_SRC_DIR}" ]]; then
  echo "STICKLLM ERROR: missing ${KERNEL_SRC_DIR} for MODULE_TYPE=${MODULE_TYPE}" >&2
  ls -la "${NVROOT}" >&2 || true
  exit 1
fi
# Do NOT dkms add the raw template dkms.conf (__VERSION_STRING / __DKMS_MODULES).
if [[ -f "${KERNEL_SRC_DIR}/dkms.conf" ]] && grep -q '__VERSION_STRING\|__DKMS_MODULES' "${KERNEL_SRC_DIR}/dkms.conf"; then
  echo "STICKLLM NVIDIA install: raw dkms.conf is an unfilled template — building with make SYSSRC/SYSOUT instead"
fi

if [[ "${SKIP_USERSPACE}" != "1" ]]; then
  echo "STICKLLM NVIDIA install: userspace (--no-kernel-module) mode=${INSTALL_MODE}"
  mkdir -p "${WORKDIR}/tmp"
  if [[ -n "${USERSPACE_PREFIX}" ]]; then
    mkdir -p "${USERSPACE_PREFIX}/lib" "${USERSPACE_PREFIX}/bin" "${USERSPACE_PREFIX}/share"
  fi
  mapfile -t US_ARGS < <(stickllm_nvidia_userspace_installer_args "${WORKDIR}/tmp" "${USERSPACE_PREFIX}")
  echo "STICKLLM NVIDIA install: userspace argv:"
  printf '  %s\n' "${US_ARGS[@]}"
  if printf '%s\n' "${US_ARGS[@]}" | grep -q -- '--library-path-prefix'; then
    echo "STICKLLM ERROR: refusing --library-path-prefix (unsupported by R580/R620 nvidia-installer)" >&2
    exit 1
  fi
  "${NVROOT}/nvidia-installer" "${US_ARGS[@]}" \
    || {
      ec=$?
      echo "STICKLLM NVIDIA install: userspace exit=${ec}"
      if [[ -n "${USERSPACE_PREFIX}" ]]; then
        if [[ -x "${USERSPACE_PREFIX}/bin/nvidia-smi" ]] || [[ -e "${USERSPACE_PREFIX}/lib/libcuda.so.${VERSION}" ]] \
          || ls "${USERSPACE_PREFIX}/lib"/libcuda.so.* >/dev/null 2>&1; then
          echo "STICKLLM NVIDIA install: prefixed userspace present (chroot load warnings OK)"
        else
          echo "STICKLLM ERROR: NVIDIA prefixed userspace install failed under ${USERSPACE_PREFIX}" >&2
          tail -n 80 /var/log/nvidia-installer.log || true
          exit 1
        fi
      elif [[ -x /usr/bin/nvidia-smi ]] || [[ -e /usr/lib/x86_64-linux-gnu/libcuda.so.1 ]]; then
        echo "STICKLLM NVIDIA install: userspace present (chroot load warnings OK)"
      else
        echo "STICKLLM ERROR: NVIDIA userspace install failed" >&2
        tail -n 80 /var/log/nvidia-installer.log || true
        exit 1
      fi
    }
  # Stash a copy of the system main userspace helpers for boot restore (LEG580).
  if [[ -z "${USERSPACE_PREFIX}" && "${INSTALL_MODE}" == "full" ]]; then
    MAIN_STASH="/usr/lib/stickllm/nvidia/${VERSION}"
    mkdir -p "${MAIN_STASH}/bin" "${MAIN_STASH}/lib"
    if [[ -x /usr/bin/nvidia-smi ]]; then
      cp -a /usr/bin/nvidia-smi "${MAIN_STASH}/bin/nvidia-smi"
    fi
    # Record that system paths own this version (active by default).
    printf '%s\n' "${VERSION}" >"${MAIN_STASH}/VERSION"
  fi
else
  echo "STICKLLM NVIDIA install: skipping userspace (STICKLLM_NVIDIA_SKIP_USERSPACE=1)"
fi

if [[ "${SKIP_MODULES}" == "1" ]]; then
  echo "STICKLLM NVIDIA install: skipping modules (STICKLLM_NVIDIA_SKIP_MODULES=1)"
  echo "STICKLLM NVIDIA install: OK (userspace-only)"
  exit 0
fi

echo "STICKLLM NVIDIA install: make modules SYSSRC=${HEADERS_COMMON} SYSOUT=${KERNEL_BUILD}"
JOBS="$(nproc 2>/dev/null || echo 4)"
make -C "${KERNEL_SRC_DIR}" -j"${JOBS}" \
  SYSSRC="${HEADERS_COMMON}" \
  SYSOUT="${KERNEL_BUILD}" \
  modules

# Collect built .ko (layout varies slightly by driver version).
mapfile -t BUILT_KOS < <(find "${KERNEL_SRC_DIR}" -maxdepth 3 -type f \( -name 'nvidia.ko' -o -name 'nvidia-uvm.ko' -o -name 'nvidia-modeset.ko' -o -name 'nvidia-drm.ko' -o -name 'nvidia-peermem.ko' \) | sort -u)
if [[ ${#BUILT_KOS[@]} -eq 0 ]]; then
  echo "STICKLLM ERROR: make modules produced no nvidia*.ko under ${KERNEL_SRC_DIR}" >&2
  find "${KERNEL_SRC_DIR}" -name '*.ko' | head -40 >&2 || true
  exit 1
fi

# Always keep a versioned stash so boot can autoselect 580 vs 620 (ISS-316).
mkdir -p "${MODULE_STASH}"
for ko in "${BUILT_KOS[@]}"; do
  base="$(basename "${ko}")"
  install -m 644 "${ko}" "${MODULE_STASH}/${base}"
  echo "STICKLLM NVIDIA install: stashed ${MODULE_STASH}/${base}"
done
printf '%s\n' "${VERSION}" >"${MODULE_STASH}/VERSION"

MODDIR="/lib/modules/${KVER}/updates/dkms"
if [[ "${SKIP_ACTIVE}" != "1" ]]; then
  mkdir -p "${MODDIR}"
  for ko in "${BUILT_KOS[@]}"; do
    base="$(basename "${ko}")"
    install -m 644 "${ko}" "${MODDIR}/${base}"
    echo "STICKLLM NVIDIA install: installed ${MODDIR}/${base}"
  done
  echo "STICKLLM NVIDIA install: depmod ${KVER}"
  depmod -a "${KVER}"
else
  echo "STICKLLM NVIDIA install: SKIP_ACTIVE=1 — modules only under ${MODULE_STASH}"
fi

# Required modules: active path (full) or stash (modules-stash).
REQUIRED_MODS=(nvidia nvidia-uvm nvidia-modeset nvidia-drm)
for mod in "${REQUIRED_MODS[@]}"; do
  found=""
  if [[ "${SKIP_ACTIVE}" == "1" ]]; then
    for cand in \
      "${MODULE_STASH}/${mod}.ko" \
      "${MODULE_STASH}/${mod}.ko.xz" \
      "${MODULE_STASH}/${mod}.ko.zst"; do
      if [[ -f "${cand}" ]]; then found="${cand}"; break; fi
    done
  else
    for cand in \
      "/lib/modules/${KVER}/updates/dkms/${mod}.ko" \
      "/lib/modules/${KVER}/updates/dkms/${mod}.ko.xz" \
      "/lib/modules/${KVER}/updates/dkms/${mod}.ko.zst" \
      "/lib/modules/${KVER}/kernel/drivers/video/${mod}.ko" \
      "/lib/modules/${KVER}/kernel/drivers/video/${mod}.ko.xz"; do
      if [[ -f "${cand}" ]]; then found="${cand}"; break; fi
    done
    if [[ -z "${found}" ]]; then
      found="$(find "/lib/modules/${KVER}" -type f \( -name "${mod}.ko" -o -name "${mod}.ko.xz" -o -name "${mod}.ko.zst" \) 2>/dev/null | head -1 || true)"
    fi
  fi
  if [[ -z "${found}" ]]; then
    echo "STICKLLM ERROR: ${mod}.ko not found (mode=${INSTALL_MODE} stash=${MODULE_STASH})" >&2
    find "/lib/modules/${KVER}" -iname '*nvidia*' 2>/dev/null | head -40 >&2 || true
    exit 1
  fi
  vermagic="$(modinfo -F vermagic "${found}" 2>/dev/null | awk '{print $1}')"
  echo "STICKLLM NVIDIA install: ${mod} path=${found}"
  echo "STICKLLM NVIDIA install: ${mod} vermagic=${vermagic}"
  if [[ "${vermagic}" != "${KVER}" ]]; then
    echo "STICKLLM ERROR: ${mod} vermagic='${vermagic}' != shipped kernel '${KVER}'" >&2
    exit 1
  fi
done

echo "STICKLLM NVIDIA install: nvidia.ko stash=${MODULE_STASH}/nvidia.ko"
echo "STICKLLM NVIDIA install: driver_version=${VERSION}"
echo "STICKLLM NVIDIA install: shipped_kernel=${KVER}"
echo "STICKLLM NVIDIA install: install_mode=${INSTALL_MODE}"
echo "STICKLLM NVIDIA install: OK"
