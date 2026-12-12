#!/bin/bash
# Isolated LEG580 proof (no full bake): reproduce bake-1 cmdline failure, then
# prove fixed prefixed 580 userspace + 620 main layout leftovers + autoselect.
#
# Expected mounts (docker):
#   /stickllm  — repo (scripts/lib + overlay select)
#   /work      — stickllm-lb-work volume with cached .run under chroot/tmp/...
#   /proof     — writable output dir for logs
set -euo pipefail

ROOT="${STICKLLM_ROOT:-/stickllm}"
WORK="${STICKLLM_LB_WORK:-/work}"
PROOF="${STICKLLM_PROOF_DIR:-/proof}"
ARGS_SH="${ROOT}/scripts/lib/nvidia_userspace_installer_args.sh"
INSTALL_SH="${ROOT}/scripts/lib/nvidia-run-pin-install.sh"
SELECT_PY="${ROOT}/overlay/usr/local/lib/stickllm_nvidia_select.py"
PIN="${ROOT}/live-build/nvidia-driver.pin"
KVER="${STICKLLM_SHIPPED_KVER:-6.12.121+deb13-amd64}"

mkdir -p "${PROOF}"
exec > >(tee -a "${PROOF}/leg580-isolated-proof.log") 2>&1

echo "=== LEG580 isolated proof start ==="
test -f "${ARGS_SH}"
test -f "${INSTALL_SH}"
test -f "${SELECT_PY}"
test -f "${PIN}"
# shellcheck source=nvidia_userspace_installer_args.sh
source "${ARGS_SH}"

MAIN_RUN="$(find "${WORK}" -name 'NVIDIA-Linux-x86_64-620.85.02.run' 2>/dev/null | head -1)"
LEGACY_RUN="$(find "${WORK}" -name 'NVIDIA-Linux-x86_64-580.119.02.run' 2>/dev/null | head -1)"
echo "MAIN_RUN=${MAIN_RUN}"
echo "LEGACY_RUN=${LEGACY_RUN}"
test -n "${MAIN_RUN}" && test -f "${MAIN_RUN}"
test -n "${LEGACY_RUN}" && test -f "${LEGACY_RUN}"

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq kmod curl ca-certificates python3 binutils >/dev/null

# --- Phase 0: unit-shape argv (must never include --library-path-prefix) ---
mapfile -t PREFIXED < <(stickllm_nvidia_userspace_installer_args /tmp/nv-args /usr/lib/stickllm/nvidia/580.119.02)
mapfile -t SYSTEM < <(stickllm_nvidia_userspace_installer_args /tmp/nv-args "")
printf '%s\n' "${PREFIXED[@]}" | tee "${PROOF}/prefixed-argv.txt"
if printf '%s\n' "${PREFIXED[@]}" "${SYSTEM[@]}" | grep -q -- '--library-path-prefix'; then
  echo "FAIL: argv still contains --library-path-prefix"
  exit 1
fi
printf '%s\n' "${PREFIXED[@]}" | grep -qx -- '--opengl-prefix=/usr/lib/stickllm/nvidia/580.119.02'
printf '%s\n' "${PREFIXED[@]}" | grep -qx -- '--opengl-libdir=lib'
printf '%s\n' "${PREFIXED[@]}" | grep -qx -- '--utility-prefix=/usr/lib/stickllm/nvidia/580.119.02'
printf '%s\n' "${SYSTEM[@]}" | grep -qx -- '--install-libglvnd'
echo "PHASE0_OK argv builder"

# --- Phase 1: reproduce bake-1 failure with the bogus flag on real 580 installer ---
REPRO=/tmp/leg580-repro
rm -rf "${REPRO}"
mkdir -p "${REPRO}"
cp -f "${LEGACY_RUN}" "${REPRO}/run.run"
chmod +x "${REPRO}/run.run"
"${REPRO}/run.run" --extract-only --target "${REPRO}/extract" >/dev/null
set +e
"${REPRO}/extract/nvidia-installer" --silent --accept-license --no-questions --ui=none \
  --no-x-check --no-nouveau-check --no-kernel-module --no-cc-version-check \
  --library-path-prefix=/usr/lib/stickllm/nvidia/580.119.02/lib \
  >"${PROOF}/repro-bogus-flag.txt" 2>&1
repro_ec=$?
set -e
cat "${PROOF}/repro-bogus-flag.txt"
grep -q 'unrecognized option: "--library-path-prefix"' "${PROOF}/repro-bogus-flag.txt"
test "${repro_ec}" -ne 0
echo "PHASE1_OK reproduced bake-1 Invalid commandline on --library-path-prefix"

# --- Phase 2: fixed argv accepted by 580 installer (may fail later on missing deps; must NOT say unrecognized) ---
set +e
"${REPRO}/extract/nvidia-installer" \
  $(stickllm_nvidia_userspace_installer_args "${REPRO}/tmp" /tmp/leg580-prefix-dry) \
  >"${PROOF}/repro-fixed-argv.txt" 2>&1
fix_ec=$?
set -e
cat "${PROOF}/repro-fixed-argv.txt"
if grep -qi 'unrecognized option' "${PROOF}/repro-fixed-argv.txt"; then
  echo "FAIL: fixed argv still unrecognized"
  exit 1
fi
echo "PHASE2_OK fixed argv accepted by 580 nvidia-installer (exit=${fix_ec}, no unrecognized option)"

# --- Phase 3+4: same order as hook 0120 — main 620 full, then legacy 580 prefix ---
LEGACY_SHA="$(grep '^LEGACY_SHA256=' "${PIN}" | head -1 | cut -d= -f2 | tr -d '\r')"
MAIN_SHA="$(grep '^SHA256=' "${PIN}" | head -1 | cut -d= -f2 | tr -d '\r')"
PREFIX=/usr/lib/stickllm/nvidia/580.119.02

rm -rf /tmp/stickllm-nvidia-pin
mkdir -p /tmp/stickllm-nvidia-pin
cp -f "${MAIN_RUN}" /tmp/stickllm-nvidia-pin/NVIDIA-Linux-x86_64-620.85.02.run
export STICKLLM_NVIDIA_VERSION=620.85.02
export STICKLLM_NVIDIA_SHA256="${MAIN_SHA}"
export STICKLLM_NVIDIA_MODULE_TYPE=proprietary
export STICKLLM_NVIDIA_RUN=/tmp/stickllm-nvidia-pin/NVIDIA-Linux-x86_64-620.85.02.run
export STICKLLM_NVIDIA_WORKDIR=/tmp/stickllm-nvidia-pin
export STICKLLM_NVIDIA_INSTALL_MODE=full
unset STICKLLM_NVIDIA_USERSPACE_PREFIX || true
export STICKLLM_NVIDIA_SKIP_MODULES=1
unset STICKLLM_NVIDIA_SKIP_ACTIVE || true
unset STICKLLM_NVIDIA_SKIP_USERSPACE || true
bash "${INSTALL_SH}"
if [[ ! -x /usr/bin/nvidia-smi ]]; then
  echo "FAIL: main 620 userspace missing /usr/bin/nvidia-smi after install.sh"
  ls -la /usr/bin/nvidia* 2>/dev/null || true
  tail -n 40 /var/log/nvidia-installer.log || true
  exit 1
fi
test -f /usr/lib/stickllm/nvidia/620.85.02/VERSION
grep -qx '620.85.02' /usr/lib/stickllm/nvidia/620.85.02/VERSION
echo "PHASE3_OK main 620.85.02 userspace (hook order: primary first)"

rm -rf "${PREFIX}" /tmp/stickllm-nvidia-legacy-pin
mkdir -p /tmp/stickllm-nvidia-legacy-pin
cp -f "${LEGACY_RUN}" /tmp/stickllm-nvidia-legacy-pin/NVIDIA-Linux-x86_64-580.119.02.run
export STICKLLM_NVIDIA_VERSION=580.119.02
export STICKLLM_NVIDIA_SHA256="${LEGACY_SHA}"
export STICKLLM_NVIDIA_MODULE_TYPE=proprietary
export STICKLLM_NVIDIA_RUN=/tmp/stickllm-nvidia-legacy-pin/NVIDIA-Linux-x86_64-580.119.02.run
export STICKLLM_NVIDIA_WORKDIR=/tmp/stickllm-nvidia-legacy-pin
export STICKLLM_NVIDIA_INSTALL_MODE=modules-stash
export STICKLLM_NVIDIA_MODULE_STASH="/lib/modules/${KVER}/stickllm-nvidia/580.119.02"
export STICKLLM_NVIDIA_USERSPACE_PREFIX="${PREFIX}"
export STICKLLM_NVIDIA_SKIP_MODULES=1
export STICKLLM_NVIDIA_SKIP_ACTIVE=1
bash "${INSTALL_SH}"
if [[ ! -x "${PREFIX}/bin/nvidia-smi" ]]; then
  echo "FAIL: legacy prefixed userspace missing ${PREFIX}/bin/nvidia-smi"
  ls -laR "${PREFIX}" 2>/dev/null || true
  tail -n 40 /var/log/nvidia-installer.log || true
  exit 1
fi
# Same dual-restore as hook 0120: snapshot legacy prefix, restore main, put prefix back.
LEGACY_US_BAK=/tmp/stickllm-nvidia-legacy-userspace-bak
rm -rf "${LEGACY_US_BAK}"
cp -a "${PREFIX}" "${LEGACY_US_BAK}"
if [[ ! -x /usr/bin/nvidia-smi ]] || [[ ! -e /usr/lib/x86_64-linux-gnu/libcuda.so.1 ]]; then
  echo "STICKLLM proof: restoring main 620 userspace after legacy install (hook parity)…"
  export STICKLLM_NVIDIA_VERSION=620.85.02
  export STICKLLM_NVIDIA_SHA256="${MAIN_SHA}"
  export STICKLLM_NVIDIA_MODULE_TYPE=proprietary
  export STICKLLM_NVIDIA_RUN=/tmp/stickllm-nvidia-pin/NVIDIA-Linux-x86_64-620.85.02.run
  export STICKLLM_NVIDIA_WORKDIR=/tmp/stickllm-nvidia-pin
  export STICKLLM_NVIDIA_INSTALL_MODE=full
  unset STICKLLM_NVIDIA_USERSPACE_PREFIX || true
  export STICKLLM_NVIDIA_SKIP_MODULES=1
  unset STICKLLM_NVIDIA_SKIP_ACTIVE || true
  bash "${INSTALL_SH}"
fi
echo "STICKLLM proof: restoring legacy prefix from snapshot…"
rm -rf "${PREFIX}"
cp -a "${LEGACY_US_BAK}" "${PREFIX}"
rm -rf "${LEGACY_US_BAK}"
if [[ ! -x /usr/bin/nvidia-smi ]]; then
  echo "FAIL: main /usr/bin/nvidia-smi missing after legacy + restore"
  exit 1
fi
if [[ ! -x "${PREFIX}/bin/nvidia-smi" ]]; then
  echo "FAIL: legacy prefix missing after dual restore"
  exit 1
fi
test -f /usr/lib/stickllm/nvidia/620.85.02/VERSION
echo "PHASE4_OK dual userspace: main /usr/bin/nvidia-smi + legacy ${PREFIX}/bin/nvidia-smi"

# --- Phase 5: module stashes from failed bake leftover (if present) + autoselect ---
MAIN_KO="${WORK}/chroot/lib/modules/${KVER}/stickllm-nvidia/620.85.02/nvidia.ko"
MAIN_ACTIVE="${WORK}/chroot/lib/modules/${KVER}/updates/dkms/nvidia.ko"
if [[ -f "${MAIN_KO}" || -f "${MAIN_ACTIVE}" ]]; then
  echo "PHASE5: leftover bake chroot has 620 modules (main install proven in bake-1 before LEG580 fail)"
  ls -la "${MAIN_KO}" "${MAIN_ACTIVE}" 2>/dev/null || true
else
  echo "PHASE5_WARN: no leftover 620 .ko in lb-work chroot (userspace path still proven)"
fi

python3 - <<'PY'
import importlib.util, sys
from pathlib import Path
p = Path("/stickllm/overlay/usr/local/lib/stickllm_nvidia_select.py")
spec = importlib.util.spec_from_file_location("stickllm_nvidia_select", p)
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
# RTX 3090 → main
br, hint = mod.branch_for_device_id("2204")
assert br == "main" and "ampere" in hint, (br, hint)
# GTX 1080 → legacy
br2, hint2 = mod.branch_for_device_id("1b80")
assert br2 == "legacy" and "pascal" in hint2, (br2, hint2)
gpus = [mod.PciGpu("0000:01:00.0", "10de", "2204", branch="main", arch_hint="ampere")]
plan = mod.plan_from_gpus(gpus, main_version="620.85.02", legacy_version="580.119.02")
assert plan.preferred == "main"
assert mod.order_attempts("main") == ["main", "legacy"]
assert mod.userspace_prefix("580.119.02") == Path("/usr/lib/stickllm/nvidia/580.119.02")
print("PHASE5_OK autoselect PCI→branch + userspace_prefix layout")
PY

# --- Phase 6: hook text still wires dual install + gated legacy userspace dir ---
HOOK="${ROOT}/live-build/hooks/normal/0120-nvidia-run-pin.hook.chroot"
grep -q 'modules-stash' "${HOOK}"
grep -q 'STICKLLM_NVIDIA_USERSPACE_PREFIX=' "${HOOK}"
grep -q 'missing legacy userspace prefix' "${HOOK}"
grep -q 'dual-module stash' "${HOOK}"
grep -q 'stickllm-nvidia-select' "${HOOK}" || grep -q 'nvidia-driver-layout' "${HOOK}"
echo "PHASE6_OK hook LEG580 paths present"

echo "=== LEG580 isolated proof PASS ==="
