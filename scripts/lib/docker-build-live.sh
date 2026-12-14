#!/bin/bash
# Outer image: debian:bookworm (host tooling). Target live suite: Debian 13 trixie.
# /stickllm = repo (ro), /work = Linux filesystem volume (rw) for live-build.
set -euo pipefail

# STICKLLM_LAYOUT=ab: OS-only squashfs. Agent Zero's image ships as the bundle on the medium and is
# loaded into the grown Data partition on first boot (no baked docker graph, no baked model copy).
if [[ "${STICKLLM_LAYOUT:-iso}" == "ab" ]]; then
  export STICKLLM_A0_SEED=0
fi

# 0.8.16: ISO bakes one model, Spark X2.6 4B Q8_0. Qwen2.5-7B and the rest are catalog downloads.
# 0.8.0: fresh Debian 13 (trixie) image for NInfer-all / Experimental engines.

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  live-build live-boot live-config live-config-systemd \
  ca-certificates curl rsync xz-utils \
  squashfs-tools xorriso isolinux syslinux-common \
  grub-pc-bin grub-efi-amd64-bin mtools dosfstools \
  build-essential cmake pkg-config python3 git

cd /work
rm -rf /work/*
lb clean --purge || true

MIRROR="${STICKLLM_DEBIAN_MIRROR:-http://deb.debian.org/debian/}"
SEC_MIRROR="${STICKLLM_DEBIAN_SECURITY_MIRROR:-http://security.debian.org/debian-security/}"

lb config \
  --architectures amd64 \
  --distribution trixie \
  --archive-areas "main contrib non-free non-free-firmware" \
  --parent-archive-areas "main contrib non-free non-free-firmware" \
  --mirror-bootstrap "$MIRROR" \
  --mirror-chroot "$MIRROR" \
  --mirror-binary "$MIRROR" \
  --parent-mirror-bootstrap "$MIRROR" \
  --parent-mirror-chroot "$MIRROR" \
  --parent-mirror-binary "$MIRROR" \
  --mirror-chroot-security "$SEC_MIRROR" \
  --mirror-binary-security "$SEC_MIRROR" \
  --parent-mirror-chroot-security "$SEC_MIRROR" \
  --parent-mirror-binary-security "$SEC_MIRROR" \
  --binary-images iso-hybrid \
  --bootloaders "grub-efi,syslinux" \
  --debian-installer none \
  --apt-recommends false \
  --apt-indices true \
  --firmware-binary true \
  --firmware-chroot true \
  --memtest none \
  --iso-application "StickLLM" \
  --iso-volume "STICKLLM" \
  --iso-publisher "Nink Inc." \
  --linux-flavours amd64 \
  --linux-packages "linux-image-6.12.121+deb13 linux-headers-6.12.121+deb13" \
  --chroot-squashfs-compression-type xz

echo "[stickllm] mirrors: $MIRROR / $SEC_MIRROR"
# Prefer tracked archive lists (Debian 13 / trixie) over lb defaults.
mkdir -p config/archives
if [[ -f /stickllm/live-build/archives/debian.list.chroot ]]; then
  tr -d '\r' < /stickllm/live-build/archives/debian.list.chroot > config/archives/debian.list.chroot
fi
if [[ -f /stickllm/live-build/archives/debian.list.binary ]]; then
  tr -d '\r' < /stickllm/live-build/archives/debian.list.binary > config/archives/debian.list.binary
fi
cat config/archives/*.list.chroot 2>/dev/null || true
grep -q trixie config/archives/debian.list.chroot

mkdir -p config/package-lists
# Honor tracked package list (ISS-010) — strip CRLF from Windows checkouts.
if [[ -f /stickllm/live-build/package-lists/stickllm.list.chroot ]]; then
  tr -d '\r' < /stickllm/live-build/package-lists/stickllm.list.chroot \
    > config/package-lists/stickllm.list.chroot
else
  echo "ERROR: missing /stickllm/live-build/package-lists/stickllm.list.chroot" >&2
  exit 1
fi
grep -q '^docker.io$' config/package-lists/stickllm.list.chroot
grep -q '^chromium$' config/package-lists/stickllm.list.chroot
grep -q '^xfwm4$' config/package-lists/stickllm.list.chroot
grep -q '^seatd$' config/package-lists/stickllm.list.chroot
# v0.8.19+: NVIDIA comes from live-build/nvidia-driver.pin + 0120 hook (not apt 550.x).
grep -q '^dkms$' config/package-lists/stickllm.list.chroot
grep -q '^linux-image-6.12.121+deb13-amd64$' config/package-lists/stickllm.list.chroot
grep -q '^linux-headers-6.12.121+deb13-amd64$' config/package-lists/stickllm.list.chroot
# Refuse floating meta packages that would pull a second / newer kernel.
if grep -E '^(linux-image-amd64|linux-headers-amd64)$' config/package-lists/stickllm.list.chroot; then
  echo "[stickllm] ERROR: stickllm.list.chroot must not list linux-*-amd64 meta packages" >&2
  exit 1
fi
test -f /stickllm/live-build/nvidia-driver.pin
test -f /stickllm/live-build/hooks/normal/0120-nvidia-run-pin.hook.chroot
test -f /stickllm/scripts/lib/nvidia-run-pin-install.sh
test -f /stickllm/scripts/lib/nvidia_userspace_installer_args.sh
test -f /stickllm/scripts/lib/check-shipped-kernel.sh

mkdir -p config/hooks/normal
for h in /stickllm/live-build/hooks/normal/*.hook.chroot; do
  base="$(basename "$h")"
  tr -d '\r' < "$h" > "config/hooks/normal/$base"
  chmod +x "config/hooks/normal/$base"
done

# Overlay into includes.chroot (after lb config created the tree)
mkdir -p config/includes.chroot
rsync -a /stickllm/overlay/ config/includes.chroot/
# systemd rejects unit files marked executable (common on Windows mounts)
# Drop-ins (*.conf), timers and sockets too: systemd warns "marked executable".
find config/includes.chroot/etc/systemd -type f \( -name '*.service' -o -name '*.conf' -o -name '*.timer' -o -name '*.socket' -o -name '*.target' \) -exec chmod 644 {} +
find config/includes.chroot/usr/local/bin -type f -exec chmod 755 {} +
find config/includes.chroot/usr/local/sbin -type f -exec chmod 755 {} +
chmod 755 config/includes.chroot/etc/initramfs-tools/hooks/* 2>/dev/null || true
find config/includes.chroot/etc/sudoers.d -type f -exec chmod 440 {} +
# v0.8.24 item 15: the self-test (runner, YAML reader, suite, 106-check YAML) baked in
# for the hidden GRUB self-test boot (stickllm-selftest-boot.service).
mkdir -p config/includes.chroot/usr/local/share/stickllm/selftest
install -m 755 /stickllm/tools/selftest/run-selftest.py config/includes.chroot/usr/local/share/stickllm/selftest/run-selftest.py
install -m 644 /stickllm/tools/selftest/yamlite.py config/includes.chroot/usr/local/share/stickllm/selftest/yamlite.py
install -m 644 /stickllm/tools/selftest/patch_suite.sh config/includes.chroot/usr/local/share/stickllm/selftest/patch_suite.sh
tr -d '\r' < /stickllm/docs/NEW-STICK-SELFTEST.yaml > config/includes.chroot/usr/local/share/stickllm/selftest/NEW-STICK-SELFTEST.yaml

# Chroot hooks (0120/0130) run *inside* the lb chroot — /stickllm is not mounted
# there. Stage pin files + NVIDIA bake-gate script into includes.chroot so the
# hooks can read them (ISS-245 class: pin in git but invisible to the hook).
mkdir -p config/includes.chroot/usr/share/stickllm
install -m 644 /stickllm/live-build/nvidia-driver.pin \
  config/includes.chroot/usr/share/stickllm/nvidia-driver.pin
install -m 644 /stickllm/live-build/filebrowser-quantum.pin \
  config/includes.chroot/usr/share/stickllm/filebrowser-quantum.pin
mkdir -p config/includes.chroot/usr/local/lib/stickllm
install -m 644 /stickllm/scripts/lib/nvidia_bake_gate.py \
  config/includes.chroot/usr/local/lib/stickllm/nvidia_bake_gate.py
# Same install script as the isolated proof (0120 calls this exact file).
install -m 755 /stickllm/scripts/lib/nvidia-run-pin-install.sh \
  config/includes.chroot/usr/local/lib/stickllm/nvidia-run-pin-install.sh
install -m 644 /stickllm/scripts/lib/nvidia_userspace_installer_args.sh \
  config/includes.chroot/usr/local/lib/stickllm/nvidia_userspace_installer_args.sh
# Prefer previously downloaded .run files under OUT_DIR/cache (main + legacy LEG580).
mkdir -p config/includes.chroot/tmp/stickllm-nvidia-pin-staged
NV_VER="$(grep '^VERSION=' /stickllm/live-build/nvidia-driver.pin | head -n1 | cut -d= -f2 | tr -d '\r')"
NV_RUN="NVIDIA-Linux-x86_64-${NV_VER}.run"
if [[ -n "$NV_VER" && -f "/stickllm-out/cache/${NV_RUN}" ]]; then
  cp -f "/stickllm-out/cache/${NV_RUN}" \
    "config/includes.chroot/tmp/stickllm-nvidia-pin-staged/${NV_RUN}"
  echo "[stickllm] staged cached ${NV_RUN} into chroot for 0120 hook"
fi
NV_LEGACY_VER="$(grep '^LEGACY_VERSION=' /stickllm/live-build/nvidia-driver.pin | head -n1 | cut -d= -f2 | tr -d '\r')"
NV_LEGACY_RUN="NVIDIA-Linux-x86_64-${NV_LEGACY_VER}.run"
if [[ -n "$NV_LEGACY_VER" && -f "/stickllm-out/cache/${NV_LEGACY_RUN}" ]]; then
  cp -f "/stickllm-out/cache/${NV_LEGACY_RUN}" \
    "config/includes.chroot/tmp/stickllm-nvidia-pin-staged/${NV_LEGACY_RUN}"
  echo "[stickllm] staged cached legacy ${NV_LEGACY_RUN} into chroot for 0120 hook (ISS-316)"
fi
echo "[stickllm] staged nvidia-driver.pin + filebrowser-quantum.pin + nvidia_bake_gate.py + nvidia-run-pin-install.sh for chroot hooks"

# App-patch / manual-refs gate (FIX 5): manuals and Dec 8 artifacts must match adapters.
if [[ ! -f /stickllm/scripts/lib/check_manual_refs.py ]]; then
  echo "[stickllm] ERROR: scripts/lib/check_manual_refs.py missing from bake mount" >&2
  exit 1
fi
if [[ ! -f /stickllm/docs/APP-PATCH-MANIFEST.json ]]; then
  echo "[stickllm] ERROR: docs/APP-PATCH-MANIFEST.json missing from bake mount" >&2
  exit 1
fi
if ! python3 /stickllm/scripts/lib/check_manual_refs.py \
    --root /stickllm \
    --appagent /stickllm/overlay/usr/local/lib/stickllm_appagent \
    --apps /stickllm/ui/apps \
    --manifest /stickllm/docs/APP-PATCH-MANIFEST.json; then
  echo "[stickllm] ERROR: manual refs / APP-PATCH-MANIFEST gate failed" >&2
  exit 1
fi
echo "[stickllm] manual refs + APP-PATCH-MANIFEST gate: OK"

# ISS-099 build gate: strip UTF-8 BOM and CRLF from all overlay scripts/units/libs
# and fail the build loudly on any broken shebang, bash syntax error, Python syntax
# error, or Agent Zero startup regression before lb build starts.
python3 - <<'PY'
import os, py_compile, subprocess, sys
from pathlib import Path

root = Path("config/includes.chroot")
BOM = b"\xef\xbb\xbf"
ELF = b"\x7fELF"

def clean_text_file(p: Path) -> bytes:
    raw = p.read_bytes()
    if raw.startswith(ELF):
        return raw
    fixed = raw
    if fixed.startswith(BOM):
        fixed = fixed[3:]
    if b"\r" in fixed:
        fixed = fixed.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if fixed != raw:
        p.write_bytes(fixed)
    return fixed

# Sanitize scripts, systemd units, sudoers, modprobe/modules-load, and python/shell libs.
for rel in ("usr/local/bin", "etc/systemd", "etc/sudoers.d", "etc/modprobe.d", "etc/modules-load.d"):
    d = root / rel
    if not d.is_dir():
        continue
    for p in sorted(d.rglob("*")):
        if "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        if p.is_file() and not p.is_symlink():
            clean_text_file(p)

lib_dir = root / "usr/local/lib"
if lib_dir.is_dir():
    for p in sorted(lib_dir.rglob("*")):
        if "__pycache__" in p.parts:
            continue
        if p.is_file() and not p.is_symlink() and p.suffix in (".py", ".sh"):
            clean_text_file(p)

errors = []
bin_dir = root / "usr/local/bin"
for p in sorted(bin_dir.iterdir()):
    if not p.is_file() or p.is_symlink():
        continue
    raw = p.read_bytes()
    if raw.startswith(ELF):
        continue
    if raw.startswith(BOM):
        errors.append(f"{p}: starts with UTF-8 BOM")
    first = raw.splitlines()[0] if raw else b""
    if not first.startswith(b"#!"):
        errors.append(f"{p}: missing byte-0 shebang (#!)")
    if b"\r" in first:
        errors.append(f"{p}: CRLF on shebang line")
    if not os.access(p, os.X_OK):
        errors.append(f"{p}: not executable (+x)")
    shebang = first.decode("utf-8", "replace")
    if "bash" in shebang or shebang.endswith("/sh"):
        r = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
        if r.returncode != 0:
            errors.append(f"{p}: bash -n failed: {r.stderr.strip()}")
    elif "python" in shebang:
        try:
            py_compile.compile(str(p), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"{p}: py_compile failed: {exc}")

if lib_dir.is_dir():
    for p in sorted(lib_dir.rglob("*.py")):
        if p.is_file() and not p.is_symlink():
            try:
                py_compile.compile(str(p), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"{p}: py_compile failed: {exc}")

# Agent Zero startup contract checks (ISS-076 / ISS-088 / ISS-099).
a0_bin = bin_dir / "stickllm-agent"
a0_text = a0_bin.read_text(encoding="utf-8")
if not a0_bin.read_bytes().startswith(b"#!/bin/bash\n"):
    errors.append("stickllm-agent: must start with exact LF #!/bin/bash at byte 0")
marker = "start_step health 6"
close = ") 9>&- &"
if marker in a0_text:
    # ISS-099: `local` is illegal only inside the background health subshell
    # that used to end at ") 9>&- &". ISS-261 replaced that subshell with the
    # stickllm-agent-ready unit; when the close marker is absent after health 6,
    # do not scan to EOF (false positives on later function `local`s).
    after = a0_text.split(marker, 1)[1]
    if close in after:
        sub = after.split(close, 1)[0]
        for line in sub.splitlines():
            if line.lstrip().startswith("local "):
                errors.append(f"stickllm-agent: forbidden `local` in health subshell: {line.strip()}")

a0_unit = (root / "etc/systemd/system/stickllm-agent.service").read_text(encoding="utf-8")
if "ExecCondition=/usr/local/bin/stickllm-agent image-ready" not in a0_unit:
    errors.append("stickllm-agent.service: missing ExecCondition image-ready")
if "ExecStart=/usr/local/bin/stickllm-agent run" not in a0_unit:
    errors.append("stickllm-agent.service: missing ExecStart run")
if "ConditionPathIsMountPoint=/var/lib/stickllm/vault" in a0_unit:
    errors.append("stickllm-agent.service: forbidden vault mount gate (ISS-076)")

if errors:
    print("ERROR: overlay pre-bake gate failed:", file=sys.stderr)
    for e in errors:
        print("  -", e, file=sys.stderr)
    sys.exit(1)
print("[stickllm] overlay BOM/CRLF/syntax + Agent Zero gate: OK")
PY

# 0.8.0: sudoers aliases for StickLink helpers must have matching binaries.
for _slbin in stickllm-sticklink-enable stickllm-sticklink-stop stickllm-pair-force stickllm-methodc-peer; do
  test -x "config/includes.chroot/usr/local/bin/${_slbin}" \
    || { echo "ERROR: missing ${_slbin} in overlay (sudoers would be broken)" >&2; exit 1; }
done
grep -q 'stickllm-sticklink-enable' config/includes.chroot/etc/sudoers.d/stickllm
# Peer must not Requires= oneshot identity (enabled-but-never-started bake gap).
! grep -q '^Requires=.*stickllm-sticklink-ensure-identity' \
  config/includes.chroot/etc/systemd/system/stickllm-methodc-peer.service

mkdir -p config/includes.chroot/opt/stickllm/ui
rsync -a /stickllm/ui/ config/includes.chroot/opt/stickllm/ui/
# Third-party licence index (WinBox.js, bundled apps); each licence file ships in ui/.
install -m 644 /stickllm/THIRD_PARTY_NOTICES.md config/includes.chroot/opt/stickllm/ui/THIRD_PARTY_NOTICES.md
# ui/ has no stickllm.json — restore version stamp from overlay after the rsync,
# and stamp build version/commit/build_time when provided by scripts/build.sh.
if [[ -f /stickllm/overlay/opt/stickllm/ui/stickllm.json ]]; then
  install -m 644 /stickllm/overlay/opt/stickllm/ui/stickllm.json \
    config/includes.chroot/opt/stickllm/ui/stickllm.json
  python3 - <<'PY'
import json
import os
from pathlib import Path

p = Path("config/includes.chroot/opt/stickllm/ui/stickllm.json")
doc = json.loads(p.read_text(encoding="utf-8"))
ver = (os.environ.get("STICKLLM_VERSION") or "").strip()
commit = (os.environ.get("STICKLLM_BUILD_COMMIT") or "").strip()
built = (os.environ.get("STICKLLM_BUILD_TIME") or "").strip()
if ver:
    doc["version"] = ver
if commit:
    doc["commit"] = commit
if built:
    doc["build_time"] = built
p.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
# v0.8.25 item 31: BOOT-03/04 compare the running stick against the version this build
# stamped (not against the stick's own file).
sel = Path("config/includes.chroot/usr/local/share/stickllm/selftest")
if sel.is_dir():
    (sel / "EXPECTED_VERSION").write_text(str(doc.get("version", "")).lstrip("v") + "\n", encoding="utf-8")
PY
fi

mkdir -p config/includes.chroot/opt/stickllm/models
# 0.8.16: Spark X2.6 4B Q8_0 is the baked base model.

mkdir -p config/includes.chroot/etc/stickllm config/includes.chroot/etc/stickllm/models
cp /stickllm/config/profiles/amd-rtx3090.toml config/includes.chroot/etc/stickllm/profile.toml
cp /stickllm/config/models/catalog.toml config/includes.chroot/etc/stickllm/models/catalog.toml
# SSH-ACCESS-PLAN v5.2: release images ignore stickllm.ssh / have no maintenance sshd path.
# ISS-302 / KIND1: no default. build.sh --kind passes it in; a missing or odd value stops the bake.
KIND="${STICKLLM_BUILD_KIND:-}"
case "$KIND" in
  lab|release) ;;
  *) echo "ERROR: STICKLLM_BUILD_KIND='${KIND}' reached the build container; run scripts/build.sh --kind lab|release" >&2; exit 1 ;;
esac
echo "[stickllm] build kind: ${KIND}"
printf '%s\n' "$KIND" > config/includes.chroot/etc/stickllm/build-kind

# Item 39 / DRVGATE1: build.sh ran the NVIDIA driver gate before any work and left its record
# (driver, CUDA, latest production branch, any --allow-old-driver reason) in the out dir.
# It ships as etc/stickllm/build-manifest.json; Update Admin and the self-test read it.
NV_GATE="${STICKLLM_NVIDIA_GATE:-}"
if [[ -z "$NV_GATE" || ! -f "$NV_GATE" ]]; then
  echo "ERROR: NVIDIA driver gate record missing (${NV_GATE:-STICKLLM_NVIDIA_GATE unset}); run scripts/build.sh" >&2
  exit 1
fi
# llama.cpp CUDA libs must be the runtime pinned next to the driver (DRV1).
NV_CUDA_RT="$(sed -n 's/^CUDA_RUNTIME=//p' /stickllm/live-build/nvidia-driver.pin | head -n1 | tr -d '\r')"
LLAMA_CUDA_RT="$(sed -n 's/^cuda_runtime_version=//p' config/includes.chroot/opt/stickllm/lib/cuda-runtime.env 2>/dev/null | head -n1 | tr -d '\r')"
if [[ -z "$NV_CUDA_RT" || "$LLAMA_CUDA_RT" != "$NV_CUDA_RT" ]]; then
  echo "ERROR: opt/stickllm/lib CUDA runtime '${LLAMA_CUDA_RT:-unstamped}' != pin CUDA_RUNTIME '${NV_CUDA_RT}'; run scripts/build-llama-server.sh" >&2
  exit 1
fi
NV_GATE="$NV_GATE" python3 - <<'PY'
import json
import os
from pathlib import Path

gate = json.loads(Path(os.environ["NV_GATE"]).read_text(encoding="utf-8"))
pin = {}
for line in Path("/stickllm/live-build/nvidia-driver.pin").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        pin[k.strip()] = v.strip()
if gate.get("gate") not in ("pass", "pass-with-reason"):
    raise SystemExit(f"ERROR: NVIDIA driver gate record says gate={gate.get('gate')!r}")
if gate.get("driver_version") != pin.get("VERSION") or gate.get("cuda_runtime") != pin.get("CUDA_RUNTIME"):
    raise SystemExit("ERROR: NVIDIA driver gate record is for a different pin; rerun scripts/build.sh")
nvidia = {k: gate.get(k, "") for k in (
    "driver_version", "driver_branch", "module_type", "driver_sha256", "cuda_runtime", "cuda_driver_api",
    "cuda_devel_image", "latest_production_branch", "latest_released", "latest_source", "checked_at",
    "status", "allow_old_driver_reason", "lookup_error", "gate")}
# v0.8.28: llama.cpp pin (live-build/llama.cpp.pin) + stamp from the CUDA build.
llama_pin = {}
llama_pin_path = Path("/stickllm/live-build/llama.cpp.pin")
if llama_pin_path.is_file():
    for line in llama_pin_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            llama_pin[k.strip()] = v.strip()
stamp = {}
stamp_path = Path("config/includes.chroot/opt/stickllm/lib/cuda-runtime.env")
if stamp_path.is_file():
    for line in stamp_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            stamp[k.strip()] = v.strip()
want_commit = (llama_pin.get("COMMIT") or llama_pin.get("TAG") or "").strip()
got_commit = (stamp.get("llama_cpp_commit") or stamp.get("llama_cpp_tag") or "").strip()
if not want_commit:
    raise SystemExit("ERROR: live-build/llama.cpp.pin missing COMMIT= (v0.8.28 requires a pinned llama.cpp)")
if not got_commit:
    raise SystemExit("ERROR: opt/stickllm/lib/cuda-runtime.env missing llama_cpp_commit; rebuild llama")
if not (got_commit.startswith(want_commit) or want_commit.startswith(got_commit)):
    raise SystemExit(
        f"ERROR: llama.cpp stamp {got_commit!r} does not match pin {want_commit!r}; "
        "run scripts/build-llama-server.sh"
    )
llama = {
    "commit": got_commit,
    "pin": want_commit,
    "cuda_runtime": stamp.get("cuda_runtime_version") or pin.get("CUDA_RUNTIME") or "",
}
doc = {
    "schema": 1,
    "version": (os.environ.get("STICKLLM_VERSION") or "").strip(),
    "kind": (os.environ.get("STICKLLM_BUILD_KIND") or "").strip(),
    "commit": (os.environ.get("STICKLLM_BUILD_COMMIT") or "").strip(),
    "build_time": (os.environ.get("STICKLLM_BUILD_TIME") or "").strip(),
    "nvidia": nvidia,
    "llama_cpp": llama,
}
out = Path("config/includes.chroot/etc/stickllm/build-manifest.json")
out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
print(f"[stickllm] build manifest: NVIDIA {nvidia['driver_version']} CUDA {nvidia['cuda_runtime']} "
      f"llama.cpp={llama['commit'][:12]} status={nvidia['status']} gate={nvidia['gate']}"
      + (f" reason={nvidia['allow_old_driver_reason']!r}" if nvidia["allow_old_driver_reason"] else ""))
PY
if [[ "$KIND" == "release" ]]; then
  : > config/includes.chroot/etc/stickllm/release-no-maintenance-ssh
  # Break-glass (ISS-318 / BG1): release default OFF — no enablement flag.
  # Opt-in: bake-time empty etc/stickllm/break-glass-enabled, or boot cmdline stickllm.breakglass=1.
  rm -f config/includes.chroot/etc/stickllm/break-glass-enabled
else
  rm -f config/includes.chroot/etc/stickllm/release-no-maintenance-ssh
  # Lab twin: empty enablement flag (inverse of release-no-maintenance-ssh). Twin vs release
  # squashfs diff will show this file as the known addition beyond SSH/sudoers/build-kind.
  : > config/includes.chroot/etc/stickllm/break-glass-enabled
fi

# ISS-135 / EN1: no StickLink credential is baked into the image. First boot enrolls with an
# owner-supplied one-time code (stickllm-sticklink-ensure-identity). Fail now if one slipped in.
bash /stickllm/scripts/lib/check-no-lab-secrets.sh config/includes.chroot "includes.chroot (pre-build)"
# Strip UTF-8 BOM / CRLF from baked *.env so systemd EnvironmentFile works.
for envf in config/includes.chroot/etc/stickllm/*.env; do
  [[ -f "$envf" ]] || continue
  tr -d '\r' <"$envf" | sed '1s/^\xEF\xBB\xBF//' >"${envf}.nobom"
  mv "${envf}.nobom" "$envf"
  chmod 644 "$envf"
done

test -x config/includes.chroot/opt/stickllm/bin/llama-server
test -x config/includes.chroot/opt/stickllm/bin/llama-server-cpu
test -f config/includes.chroot/opt/stickllm/lib/libllama-server-impl.so

# Base model (0.8.16): Spark X2.6 4B Q8_0 (~4.4 GB, single GGUF), chat + app agent.
# Required: never downloaded here (scripts/build.sh fetches it before the build).
AA_GGUF_1="Spark-X2.6-4B-Q8_0.gguf"
AA_SHA_1="145c2aa606820663f26ad530b8fc141ed885e2e9ca29f9be7c3bfe8931d58b81"
# mkdir before the copy: lb clean / Windows bind mounts can drop the dest dir.
# Use a literal path (not a temp var) — set -u once tripped AA_DEST_DIR unbound
# after both parts hashed OK on a Windows→Docker bind mount bake.
mkdir -p config/includes.chroot/opt/stickllm/models/appagent
for pair in "${AA_GGUF_1}|${AA_SHA_1}"; do
  f="${pair%%|*}"
  sha="${pair##*|}"
  if [[ ! -f "/stickllm/models/appagent/${f}" ]]; then
    echo "ERROR: models/appagent/${f} missing (the 0.8.16 base model)" >&2
    exit 1
  fi
  if [[ "${STICKLLM_LAYOUT:-iso}" == "ab" ]]; then
    # A/B image: the OS slot carries no weights. The assembler copies this exact file into
    # Data (stickllm/models/appagent) and the slot only holds a symlink to it.
    echo "[stickllm] A/B layout: verify base model ${f} (kept out of the OS slot)..."
    echo "${sha}  /stickllm/models/appagent/${f}" | sha256sum -c -
    ln -sfn "/mnt/stickllm-data/stickllm/models/appagent/${f}" \
      "config/includes.chroot/opt/stickllm/models/appagent/${f}"
    continue
  fi
  echo "[stickllm] bake base model ${f}..."
  mkdir -p config/includes.chroot/opt/stickllm/models/appagent
  # -D creates leading dest dirs; -m 644 so stickllm-llama can read (not root).
  install -D -m 644 "/stickllm/models/appagent/${f}" \
    "config/includes.chroot/opt/stickllm/models/appagent/${f}"
  echo "${sha}  config/includes.chroot/opt/stickllm/models/appagent/${f}" | sha256sum -c -
done
chmod 755 config/includes.chroot/opt/stickllm \
  config/includes.chroot/opt/stickllm/models \
  config/includes.chroot/opt/stickllm/models/appagent
# Apache-2.0 for the baked model: licence text travels with the weights and with the UI notices
# (licenses/README.md, THIRD_PARTY_NOTICES.md). Unmodified upstream LICENSE; no NOTICE file upstream.
SPARK_LIC="Spark-X2.6-4B-GGUF-LICENSE.txt"
test -f "/stickllm/licenses/${SPARK_LIC}"
echo "525c465ab952779d2d360a9ff36f7f49ae018a23d80302ff839a850a77784c36  /stickllm/licenses/${SPARK_LIC}" | sha256sum -c -
install -m 644 "/stickllm/licenses/${SPARK_LIC}" "config/includes.chroot/opt/stickllm/models/appagent/LICENSE-Spark-X2.6-4B-GGUF.txt"
install -D -m 644 "/stickllm/licenses/${SPARK_LIC}" "config/includes.chroot/opt/stickllm/ui/licenses/${SPARK_LIC}"
install -m 644 /stickllm/licenses/Spark-X2.6-4B-GGUF-SOURCE.txt "config/includes.chroot/opt/stickllm/models/appagent/SOURCE-Spark-X2.6-4B-GGUF.txt"
install -D -m 644 /stickllm/licenses/Spark-X2.6-4B-GGUF-SOURCE.txt "config/includes.chroot/opt/stickllm/ui/licenses/Spark-X2.6-4B-GGUF-SOURCE.txt"
# Do not also bake the old 4B / 3B / Qwen2.5-7B next to the default.
rm -f config/includes.chroot/opt/stickllm/models/appagent/Qwen3.5-4B-Q4_K_M.gguf
if compgen -G "config/includes.chroot/opt/stickllm/models/*3b*" >/dev/null; then
  echo "ERROR: one baked model only (Spark X2.6 4B Q8_0); no 3B at models root" >&2
  exit 1
fi
if compgen -G "config/includes.chroot/opt/stickllm/models/qwen2.5-7b-instruct-*" >/dev/null \
   || compgen -G "config/includes.chroot/opt/stickllm/models/appagent/qwen2.5-7b-instruct-*" >/dev/null; then
  echo "ERROR: Qwen2.5-7B must not be baked; Spark X2.6 4B Q8_0 is the default" >&2
  exit 1
fi
# The default must be verified in the manifest (docs/CHANGE-DEFAULT-MODEL.md).
python3 - config/includes.chroot/etc/stickllm/models/catalog.toml <<'PYV'
import re, sys
t = open(sys.argv[1], encoding="utf-8").read()
base = re.search(r'^base_model_id\s*=\s*"([^"]+)"', t, re.M).group(1)
blk = [b for b in re.split(r"\n\[\[model\]\]\n", t)[1:] if re.search(r'^id\s*=\s*"%s"' % re.escape(base), b, re.M)]
assert blk, "base_model_id %s has no [[model]] row" % base
b = blk[0]
for key in ("verified_date", "verified_tester", "verified_hardware", "verified_checks", "verified_evidence"):
    assert re.search(r"^%s\s*=" % key, b, re.M), "default model %s lacks %s" % (base, key)
assert re.search(r"^verified\s*=\s*true", b, re.M), "default model %s is not verified = true" % base
print("default model verified:", base)
PYV

# Voice weights live in /opt/stickllm/speech (a normal folder). Not the SSD vault.
echo "[stickllm] bake speech (whisper.cpp CPU + KittenTTS mini 0.8 + base.en)…"
bash /stickllm/scripts/lib/bake-speech.sh /work
echo "[stickllm] bake voice seed (Kokoro HF cache + spaCy wheel from host cache)…"
bash /stickllm/scripts/lib/bake-voice-seed.sh /work
test -x config/includes.chroot/usr/local/bin/whisper-cli
test -x config/includes.chroot/usr/local/bin/whisper-server
test -f config/includes.chroot/opt/stickllm/speech/ggml-base.en.bin
test -f config/includes.chroot/opt/stickllm/speech/ggml-tiny.en.bin
test -f config/includes.chroot/opt/stickllm/speech/kitten_tts_mini_v0_8.onnx
test -f config/includes.chroot/opt/stickllm/speech/voices.npz
test -f config/includes.chroot/opt/stickllm/speech/py/onnxruntime/__init__.py
test -f config/includes.chroot/opt/stickllm/seed/hf-kokoro/snapshots/f3ff3571791e39611d31c381e3a41a3af07b4987/kokoro-v1_0.pth
test -f config/includes.chroot/opt/stickllm/seed/hf-kokoro/snapshots/f3ff3571791e39611d31c381e3a41a3af07b4987/voices/am_adam.pt
test -f config/includes.chroot/opt/stickllm/seed/spacy/en_core_web_sm-3.8.0-py3-none-any.whl
test -f config/includes.chroot/etc/wireplumber/wireplumber.conf.d/51-stick-audio.conf
test -f config/includes.chroot/etc/systemd/system/stickllm-pipewire.service
test -x config/includes.chroot/usr/local/bin/stickllm-start-pipewire
test -f config/includes.chroot/etc/pulse/client.conf.d/01-stickllm.conf
grep -q '^pipewire$' /stickllm/live-build/package-lists/stickllm.list.chroot
grep -q '^wireplumber$' /stickllm/live-build/package-lists/stickllm.list.chroot
# Loopback-only speech / A0 / docs binds (no 0.0.0.0 listeners in unit files).
if grep -R --include='*.service' -E '0\.0\.0\.0:(8178|5099|8083|8091)' config/includes.chroot/etc/systemd/system; then
  echo "ERROR: speech/control service must not bind 0.0.0.0" >&2
  exit 1
fi
test -x config/includes.chroot/usr/local/bin/stickllm-usb-claim
test -x config/includes.chroot/usr/local/bin/stickllm-usb-settings
test -f config/includes.chroot/usr/local/lib/stickllm_usb_settings.py
if find config/includes.chroot -path '*vault*' \( -name 'ggml-tiny.en.bin' -o -name 'ggml-base.en.bin' -o -name 'kitten_tts_mini_v0_8.onnx' -o -name 'voices.npz' -o -name 'kokoro-v1_0.pth' \) | grep -q .; then
  echo "ERROR: voice weights must not be inside the vault image path" >&2
  exit 1
fi
test -x config/includes.chroot/usr/local/bin/stickllm-kiosk
test -f config/includes.chroot/etc/systemd/system/stickllm-kiosk.service
grep -q 'base_model_id = "spark-x26-4b-q8"' config/includes.chroot/etc/stickllm/models/catalog.toml
grep -q 'stickllm-llama-start' config/includes.chroot/etc/systemd/system/stickllm-llama.service
grep -q 'STICKLLM_LLAMA_HOST=127.0.0.1' config/includes.chroot/etc/systemd/system/stickllm-llama.service
test -f config/includes.chroot/usr/local/share/stickllm/agent-zero.pin
grep -q 'amd64_digest=sha256:fb62c7f081fd6c16d19807c0dc7eb7f9b710ba5de541d0547f8031433916cde2' \
  config/includes.chroot/usr/local/share/stickllm/agent-zero.pin
test -f config/includes.chroot/usr/local/bin/stickllm-agent
test -f config/includes.chroot/etc/systemd/system/stickllm-agent.service
test -f config/includes.chroot/etc/systemd/system/stickllm-agent-install.service
test -f config/includes.chroot/usr/local/bin/stickllm-dockerd
test -f config/includes.chroot/etc/systemd/system/stickllm-dockerd.service
test -f config/includes.chroot/usr/local/bin/stickllm-docs
test -f config/includes.chroot/usr/local/bin/stickllm-docs-entrypoint
test -f config/includes.chroot/usr/local/lib/stickllm_docs.py
test -f config/includes.chroot/etc/systemd/system/stickllm-docs.service
test -f config/includes.chroot/etc/systemd/system/stickllm-docs-install.service
test -f config/includes.chroot/usr/local/share/stickllm/onlyoffice.pin
# App agent (chat -> ONLYOFFICE slides / Node-RED actions).
test -f config/includes.chroot/usr/local/bin/stickllm-appagent
test -f config/includes.chroot/usr/local/lib/stickllm_appagent/service.py
test -f config/includes.chroot/usr/local/lib/stickllm_appagent/plugin/plugin.js
test -f config/includes.chroot/etc/systemd/system/stickllm-appagent.service
# App Agent manuals (knowledge packs) and the Agent Zero stickllm-apps skill seed.
for man in browser calculator media minesweeper nodered notepad slides solitaire tetris; do
  test -f "config/includes.chroot/usr/local/lib/stickllm_appagent/manuals/MANUAL_${man}.md"
done
test -f config/includes.chroot/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md
grep -q '^name: stickllm-apps' config/includes.chroot/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md
grep -q 'tetris' config/includes.chroot/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md
# Starter games are baked into the UI tree (not catalog-installed at runtime).
for app in tetris solitaire notepad minesweeper calculator; do
  test -f "config/includes.chroot/opt/stickllm/ui/apps/${app}/index.html"
done
# Agent Zero must mount the skill where files.get_abs_path("usr/skills") looks.
grep -q '/git/agent-zero/usr/skills' config/includes.chroot/usr/local/bin/stickllm-agent
grep -q 'amd64_digest=sha256:bff1a9fd46f2b79ada776fd0447c3fccf66cbf44c1996ec9316efa8ac4ee3fd5' \
  config/includes.chroot/usr/local/share/stickllm/onlyoffice.pin
# Starter add-ons (Tasks.md, Paisa, Trilium, Node-RED, ComfyUI).
test -f config/includes.chroot/usr/local/bin/stickllm-addon
test -f config/includes.chroot/usr/local/lib/stickllm_addons.py
test -f config/includes.chroot/etc/systemd/system/stickllm-addon@.service
test -f config/includes.chroot/etc/systemd/system/stickllm-addon-install@.service
test -f config/includes.chroot/usr/local/share/stickllm/addons/node-red-settings.js
test -f config/includes.chroot/usr/local/share/stickllm/addons/node-red-autoreload.js
# 0.5.6 Xfce desktop: our settings and scripts only (Xfce itself is stock).
test -x config/includes.chroot/usr/local/bin/stickllm-xfce-session
test -x config/includes.chroot/usr/local/bin/stickllm-xfce-open
test -f config/includes.chroot/etc/stickllm/xfce/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml
test -f config/includes.chroot/etc/stickllm/xfce/xdg/autostart/stickllm-home.desktop
test -f config/includes.chroot/etc/xdg/xfce4/kiosk/kioskrc
test -f config/includes.chroot/usr/local/share/stickllm/xfce/wallpaper.png
for pin in tasks-md paisa trilium node-red comfyui; do
  grep -q '^amd64_digest=sha256:' "config/includes.chroot/usr/local/share/stickllm/addons/${pin}.pin"
done
# Verified list (apps, plugins, models): the shipped verified.json must match
# the pins, the plugin allowlist and the model catalog, or the build stops.
test -f config/includes.chroot/usr/local/share/stickllm/verified.json
test -f config/includes.chroot/usr/local/lib/stickllm_verify.py
python3 -B /stickllm/scripts/pins.py verify

# Agent Zero plugins: v0.5.9 lifts the v0.5.4 ban. Allowlisted plugins are
# baked at their pinned commit; users may install more inside Agent Zero.
A0_PLUGINS_OUT=config/includes.chroot/usr/local/share/stickllm/agent-zero-plugins
test -f config/includes.chroot/usr/local/share/stickllm/agent-zero-plugins.allow
python3 /stickllm/scripts/lib/a0_plugins.py bake \
  config/includes.chroot/usr/local/share/stickllm/agent-zero-plugins.allow \
  "$A0_PLUGINS_OUT"
chown -R root:root "$A0_PLUGINS_OUT"
test -f "$A0_PLUGINS_OUT/MANIFEST"

# 0.6.0 (A1): the pinned Agent Zero amd64 image goes on the ISO, outside the
# squashfs (includes.binary -> /run/live/medium/stickllm/agent-zero), as a
# docker-archive tar of the registry blobs split into 1 GiB parts (ISO 9660
# cannot hold a 4 GiB file). Every blob is sha256-checked against the pin.
# Blobs are cached in <out>/cache/agent-zero, so only the first build
# downloads them (~3.2 GB). STICKLLM_A0_BUNDLE=0 builds without it (the stick
# then pulls on install, as in 0.5.x).
if [[ "${STICKLLM_A0_BUNDLE:-1}" != "0" ]]; then
  echo "[stickllm] Agent Zero image bundle…"
  A0_BUNDLE_OUT=config/includes.binary/stickllm/agent-zero
  mkdir -p /stickllm-out/cache/agent-zero
  python3 -u /stickllm/scripts/lib/a0_bundle.py pack \
    config/includes.chroot/usr/local/share/stickllm/agent-zero.pin \
    /stickllm-out/cache/agent-zero "$A0_BUNDLE_OUT"
  test -f "$A0_BUNDLE_OUT/bundle.json"
  # 0.6.2 (A1): A0's memory model (MiniLM, ~90 MB) next to the image, so A0
  # starts offline (HF_HUB_OFFLINE=1) instead of waiting on Hugging Face.
  mkdir -p /stickllm-out/cache/minilm
  python3 -u /stickllm/scripts/lib/minilm_bundle.py pack /stickllm-out/cache/minilm "$A0_BUNDLE_OUT/minilm"
  test -f "$A0_BUNDLE_OUT/minilm/files/model.safetensors"
  # 0.6.3: bake a docker data-root seed into squashfs so A0 runs preinstalled
  # from the USB with no Install step. Tar parts stay in cache for rebuilds.
  if [[ "${STICKLLM_A0_SEED:-1}" != "0" ]]; then
    echo "[stickllm] installing Agent Zero docker graph into OS image (/opt/stickllm/docker)"
    apt-get update -qq
    # Build host is debian:bookworm (CLI still inside docker.io). Trixie live
    # image lists docker-cli separately in package-lists; do not require it here.
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io rsync >/dev/null
    A0_SEED_OUT=config/includes.chroot/opt/stickllm/docker
    rm -rf "$A0_SEED_OUT"
    A0_SEED_WORK=/work/stickllm-a0-seed-work \
  bash /stickllm/scripts/lib/a0_seed.sh \
      config/includes.chroot/usr/local/share/stickllm/agent-zero.pin \
      "$A0_BUNDLE_OUT" "$A0_SEED_OUT"
    test -f "$A0_SEED_OUT/stickllm-docker.json"
    test -d "$A0_SEED_OUT/image"
    # A0ML1: copy MiniLM into squashfs BEFORE deleting the ISO9660 bundle tree.
    if [[ -d "$A0_BUNDLE_OUT/minilm" ]]; then
      rm -rf config/includes.chroot/usr/local/share/stickllm/agent-zero-minilm
      cp -a "$A0_BUNDLE_OUT/minilm" \
        config/includes.chroot/usr/local/share/stickllm/agent-zero-minilm
    fi
    # Layers live only under /opt/stickllm/docker inside filesystem.squashfs.
    # Do not ship a standalone A0 tar/bundle installer on ISO9660.
    find "$A0_BUNDLE_OUT" -name 'agent-zero.tar.part-*' -delete
    rm -rf "$A0_BUNDLE_OUT"
    du -sh "$A0_SEED_OUT"
  elif [[ -d "$A0_BUNDLE_OUT" ]]; then
    # AB / A0PRE1 (STICKLLM_A0_SEED=0): keep ISO9660 bundle, AND put MiniLM in
    # squashfs — partitioned IMG boots have no /run/live/medium/stickllm tree.
    if [[ -d "$A0_BUNDLE_OUT/minilm" ]]; then
      rm -rf config/includes.chroot/usr/local/share/stickllm/agent-zero-minilm
      cp -a "$A0_BUNDLE_OUT/minilm" \
        config/includes.chroot/usr/local/share/stickllm/agent-zero-minilm
    fi
    du -sh "$A0_BUNDLE_OUT"
  fi
  # A0ML1 / ISS-341 bake gate: refuse an image with no MiniLM in squashfs.
  test -f config/includes.chroot/usr/local/share/stickllm/agent-zero-minilm/files/model.safetensors \
    || { echo "[stickllm] ERROR: A0ML1 MiniLM missing from squashfs staging" >&2; exit 1; }
  echo "[stickllm] A0ML1 MiniLM in squashfs: $(du -sh config/includes.chroot/usr/local/share/stickllm/agent-zero-minilm | awk '{print $1}')"
else
  echo "[stickllm] STICKLLM_A0_BUNDLE=0: Agent Zero image NOT bundled"
fi

mkdir -p config/bootloaders/grub-pc config/bootloaders/grub-efi
# Prefer tracked boot/grub.cfg (LF). Fall back to inline copy if missing.
if [[ -f /stickllm/boot/grub.cfg ]]; then
  tr -d '\r' < /stickllm/boot/grub.cfg > config/bootloaders/grub-efi/grub.cfg
else
  cp /dev/null config/bootloaders/grub-efi/grub.cfg
fi
cp config/bootloaders/grub-efi/grub.cfg config/bootloaders/grub-pc/grub.cfg

# BIOS/legacy hosts (like .70 / ROMED8) use isolinux — not our GRUB file.
# live-build generates isolinux; overwrite after lb config via includes.binary.
mkdir -p config/includes.binary/isolinux config/includes.binary/boot/grub
for f in live.cfg isolinux.cfg menu.cfg stdmenu.cfg; do
  if [[ -f "/stickllm/boot/isolinux/${f}" ]]; then
    tr -d '\r' < "/stickllm/boot/isolinux/${f}" > "config/includes.binary/isolinux/${f}"
  fi
done
if [[ -f /stickllm/boot/isolinux/splash.png ]]; then
  cp -f /stickllm/boot/isolinux/splash.png config/includes.binary/isolinux/splash.png
  cp -f /stickllm/boot/isolinux/splash.png config/includes.binary/boot/grub/splash.png
fi
if [[ -f /stickllm/boot/grub.cfg ]]; then
  tr -d '\r' < /stickllm/boot/grub.cfg > config/includes.binary/boot/grub/grub.cfg
fi
# GRUB theme (ISS-019): visible selected_item_color; no empty pixmap_style.
if [[ -f /stickllm/boot/grub/theme.txt ]]; then
  tr -d '\r' < /stickllm/boot/grub/theme.txt > config/includes.binary/boot/grub/theme.txt
fi
if [[ -f /stickllm/boot/grub/splash.png ]]; then
  cp -f /stickllm/boot/grub/splash.png config/includes.binary/boot/grub/splash.png
fi

# Docker Desktop: sync(2) walks every VM superblock and can block forever in
# fuse_sync_fs on the Windows file share. debootstrap calls sync after the
# base system is unpacked. Flush only the live-build volume.
if [[ -x /bin/sync && ! -e /bin/sync.real ]]; then
  mv /bin/sync /bin/sync.real
fi
cat > /bin/sync << 'EOF'
#!/bin/sh
# Sync the live-build volume only. A global sync(2) hangs on Docker Desktop.
if [ -x /bin/sync.real ]; then
  /bin/sync.real -f /work >/dev/null 2>&1 || true
fi
exit 0
EOF
chmod 755 /bin/sync

echo "[stickllm] lb build (long)…"
lb build

# The squashfs cannot be grepped; the chroot it was built from can (hooks run inside it).
if [[ -d chroot ]]; then
  bash /stickllm/scripts/lib/check-no-lab-secrets.sh chroot "chroot (post-build)"
  # NVIDIA .run pin gate (v0.8.19 lab bake shipped without the driver).
  # Also enforce nvidia.ko for the shipped kernel + driver >= 575.51 (Strata).
  if [[ ! -f /stickllm/live-build/nvidia-driver.pin ]]; then
    echo "[stickllm] ERROR: live-build/nvidia-driver.pin missing from bake mount" >&2
    exit 1
  fi
  if [[ ! -f /stickllm/scripts/lib/nvidia_bake_gate.py ]]; then
    echo "[stickllm] ERROR: scripts/lib/nvidia_bake_gate.py missing from bake mount" >&2
    exit 1
  fi
  if [[ ! -x chroot/usr/bin/nvidia-smi ]]; then
    echo "[stickllm] ERROR: chroot missing /usr/bin/nvidia-smi after lb build" >&2
    exit 1
  fi
  if ! find chroot/lib/modules chroot/usr/lib/modules \( -name 'nvidia.ko' -o -name 'nvidia.ko.xz' \) 2>/dev/null | grep -q .; then
    echo "[stickllm] ERROR: chroot missing nvidia.ko after lb build" >&2
    exit 1
  fi
  if ! python3 /stickllm/scripts/lib/nvidia_bake_gate.py --root chroot --min 575.51 --expect "$NV_VER"; then
    echo "[stickllm] ERROR: NVIDIA bake gate failed in chroot (need nvidia.ko for shipped kernel + driver ${NV_VER} >= 575.51)" >&2
    exit 1
  fi
  echo "[stickllm] NVIDIA pin present in chroot (bake gate OK: nvidia-smi + nvidia.ko + driver >= 575.51)"
  # Exactly one shipped kernel; live/ vmlinuz must match (floating meta packages forbidden).
  LIVE_DIR=""
  for cand in binary/live /work/binary/live; do
    if [[ -f "${cand}/vmlinuz" ]]; then LIVE_DIR="$cand"; break; fi
  done
  if [[ -z "$LIVE_DIR" ]]; then
    echo "[stickllm] ERROR: binary/live/vmlinuz missing after lb build" >&2
    exit 1
  fi
  export STICKLLM_SHIPPED_KVER="${STICKLLM_SHIPPED_KVER:-6.12.121+deb13-amd64}"
  if ! bash /stickllm/scripts/lib/check-shipped-kernel.sh --root chroot --live-dir "$LIVE_DIR"; then
    echo "[stickllm] ERROR: shipped-kernel check failed (need exactly ${STICKLLM_SHIPPED_KVER} in lib/modules + matching live/vmlinuz)" >&2
    exit 1
  fi
  # FileBrowser Quantum pin gate (v0.8.19 lab squash missed the binary → Files 503).
  if [[ ! -f /stickllm/live-build/filebrowser-quantum.pin ]]; then
    echo "[stickllm] ERROR: live-build/filebrowser-quantum.pin missing from bake mount" >&2
    exit 1
  fi
  if [[ ! -x chroot/usr/local/lib/stickllm/filebrowser-quantum/filebrowser ]]; then
    echo "[stickllm] ERROR: chroot missing FileBrowser Quantum binary after lb build" >&2
    exit 1
  fi
  # Desk UI must not be the Files page; Quantum unit enabled + gateway /apps/files→8088.
  if ! bash /stickllm/scripts/lib/check-desk-ui.sh --root chroot; then
    echo "[stickllm] ERROR: desk-ui check failed (index.html must be StickLLM desk, not Files)" >&2
    exit 1
  fi
  if ! bash /stickllm/scripts/lib/check-files-quantum.sh --root chroot; then
    echo "[stickllm] ERROR: files-quantum check failed (binary + enabled unit + gateway proxy)" >&2
    exit 1
  fi
  echo "[stickllm] FileBrowser Quantum binary present in chroot (unit+gateway+desk-ui OK)"
else
  echo "[stickllm] ERROR: chroot/ missing after lb build; cannot run lab secret check" >&2
  exit 1
fi

mkdir -p /stickllm-out
shopt -s nullglob
for f in /work/*.hybrid.iso /work/*.iso; do
  # Verify on the Docker volume first (source of truth).
  bash /stickllm/scripts/lib/iso-integrity-check.sh "$f"
  # Final: ISO live/ kernel must match the single shipped chroot kernel.
  export STICKLLM_SHIPPED_KVER="${STICKLLM_SHIPPED_KVER:-6.12.121+deb13-amd64}"
  if [[ -d chroot ]]; then
    if ! bash /stickllm/scripts/lib/check-shipped-kernel.sh --root chroot --iso "$f"; then
      echo "[stickllm] ERROR: ISO live/ kernel does not match shipped ${STICKLLM_SHIPPED_KVER}" >&2
      exit 1
    fi
  fi
  if [[ "${STICKLLM_A0_SEED:-1}" != "0" ]]; then
    echo "[stickllm] A0 docker graph expected in filesystem.squashfs at /opt/stickllm/docker"
  fi
  cp -f "$f" "/stickllm-out/$(basename "$f")"
  # OneDrive/NTFS bind mounts have truncated hybrids before — fail loud.
  bash /stickllm/scripts/lib/iso-integrity-check.sh "/stickllm-out/$(basename "$f")"
  ls -lh "$f" "/stickllm-out/$(basename "$f")"
done
echo "docker-build-live: OK"
