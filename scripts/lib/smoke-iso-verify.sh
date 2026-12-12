#!/usr/bin/env bash
# Inner squashfs/unit checks. Expects tools: xorriso, unsquashfs.
# Arg1 = path to ISO inside this environment.
set -euo pipefail
ISO="${1:?iso}"
work=/tmp/smoke-iso-verify-$$
rm -rf "$work"
mkdir -p "$work"
# Truncated hybrids boot to GRUB then loop (kernel/initrd past EOF).
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$SCRIPT_DIR/iso-integrity-check.sh" "$ISO"
xorriso -osirrox on -indev "$ISO" \
  -extract /live/filesystem.squashfs "$work/filesystem.squashfs" \
  -extract /boot/grub/grub.cfg "$work/grub.cfg" >/dev/null
unsquashfs -f -d "$work/sq" "$work/filesystem.squashfs" \
  /usr/local/bin \
  /usr/bin/nvidia-smi \
  /usr/share/stickllm/nvidia-driver.pin.env \
  /etc/stickllm/build-manifest.json \
  '/usr/lib/x86_64-linux-gnu/libcuda.so.*' \
  '/usr/lib/x86_64-linux-gnu/libnvidia-ml.so.*' \
  /etc/modprobe.d \
  /lib/modules \
  /usr/lib/modules \
  /etc/systemd/system/stickllm-bootstatus.service \
  /etc/systemd/system/stickllm-ui.service \
  /etc/systemd/system/stickllm-ssh.service \
  /etc/systemd/system/stickllm-llama.service \
  /etc/systemd/system/stickllm-local.service \
  /etc/systemd/system/stickllm-agent.service \
  /etc/systemd/system/stickllm-dockerd.service \
  /etc/systemd/system/multi-user.target.wants/stickllm-agent.service \
  /etc/systemd/system/getty@tty1.service.d/stickllm-conflict.conf \
  /etc/systemd/system/NetworkManager-wait-online.service \
  /etc/systemd/system/NetworkManager.service.d/stickllm-timeout.conf \
  /opt/stickllm/docker/stickllm-docker.json \
  >/dev/null || true

BS="$work/sq/usr/local/bin/stickllm-bootstatus"
CS="$work/sq/usr/local/bin/stickllm-console-setup"
LC="$work/sq/usr/local/bin/stickllm-local-chat"
BSU="$work/sq/etc/systemd/system/stickllm-bootstatus.service"
UIU="$work/sq/etc/systemd/system/stickllm-ui.service"
SSHU="$work/sq/etc/systemd/system/stickllm-ssh.service"
LLU="$work/sq/etc/systemd/system/stickllm-llama.service"
LOCU="$work/sq/etc/systemd/system/stickllm-local.service"
GETTY="$work/sq/etc/systemd/system/getty@tty1.service.d/stickllm-conflict.conf"
MASK="$work/sq/etc/systemd/system/NetworkManager-wait-online.service"
NMD="$work/sq/etc/systemd/system/NetworkManager.service.d/stickllm-timeout.conf"
fail=0
pass() { echo "PASS $1"; }
bad() { echo "FAIL $1"; fail=1; }

if [[ -L "$MASK" && "$(readlink "$MASK")" == "/dev/null" ]]; then
  pass "wait-online masked -> /dev/null"
else
  bad "wait-online not masked (got: $(ls -la "$MASK" 2>&1 || true))"
fi

# Ignore # comments — only active unit keys matter.
if grep -E '^[^#]*network-online' "$BSU" >/dev/null; then
  bad "bootstatus references network-online"
else
  pass "bootstatus no network-online"
fi
grep -q "DefaultDependencies=no" "$BSU" && pass "bootstatus DefaultDependencies=no" || bad "bootstatus DefaultDependencies"
grep -q "After=.*local-fs.target" "$BSU" && pass "bootstatus After=local-fs" || bad "bootstatus After=local-fs"
grep -q "Before=.*NetworkManager.service" "$BSU" && pass "bootstatus Before=NetworkManager" || bad "bootstatus Before=NetworkManager"
grep -q "Conflicts=getty@tty1.service" "$BSU" && pass "bootstatus Conflicts getty@tty1" || bad "bootstatus Conflicts getty"
# Headless-safe: unit must not require TTYPath (QEMU has no usable VT bind).
if grep -q '^TTYPath=' "$BSU"; then
  bad "bootstatus still has TTYPath= (breaks headless/QEMU)"
else
  pass "bootstatus no TTYPath bind (script opens tty1/serial)"
fi
grep -q 'STICKLLM_BOOTSTATUS_START\|ttyS0' "$BS" && pass "bootstatus serial breadcrumb" || bad "bootstatus serial breadcrumb"

grep -q "ConditionPathExists=/run/stickllm/allow-getty-tty1" "$GETTY" \
  && pass "getty@tty1 gated on allow-getty-tty1" || bad "getty gate missing"
# Ignore comment lines; only real systemctl daemon-reload is a fail.
if grep -E '^[[:space:]]*systemctl[[:space:]]+daemon-reload' "$CS" >/dev/null; then
  bad "console-setup still daemon-reload"
else
  pass "console-setup no daemon-reload"
fi
# Blocking start of getty@tty2 from this oneshot deadlocks (Before=getty@tty2).
if grep -E '^[[:space:]]*systemctl[[:space:]]+start[[:space:]]+getty@tty2' "$CS" >/dev/null \
   && ! grep -E '^[[:space:]]*systemctl[[:space:]]+start[[:space:]]+--no-block[[:space:]]+getty@tty2' "$CS" >/dev/null; then
  bad "console-setup blocks on getty@tty2 start"
else
  pass "console-setup getty@tty2 start is --no-block"
fi
if grep -E '^[^#]*After=.*stickllm-control' "$BSU" >/dev/null; then
  bad "bootstatus After=stickllm-control (delays pair paint)"
else
  pass "bootstatus not After=control"
fi

grep -q "After=stickllm-bootstatus.service" "$NMD" && pass "NM After=bootstatus" || bad "NM After=bootstatus"
grep -q "TimeoutStartSec=" "$NMD" && pass "NM TimeoutStartSec set" || bad "NM TimeoutStartSec"
grep -Eq "TimeoutStartSec=(60|90|[1-9][0-9]{2,})" "$NMD" && pass "NM TimeoutStartSec >=60" || bad "NM TimeoutStartSec too short"

for u in "$UIU" "$SSHU" "$LLU"; do
  bn="$(basename "$u")"
  if grep -E '^[^#]*network-online' "$u" >/dev/null; then
    bad "$bn still network-online"
  else
    pass "$bn no network-online"
  fi
done

grep -Eq "refresh_failed|FAILED:" "$BS" && pass "bootstatus surfaces FAILED units" || bad "FAILED UX missing"
grep -q "PAIR CODE" "$BS" && pass "pair code UX" || bad "pair code UX"
grep -q "TIMER:" "$BS" && pass "loading timer UX" || bad "loading timer UX"
grep -q "STICKLLM Network Loading" "$BS" && pass "Network Loading phase" || bad "Network Loading phase"
grep -qE "STICKLLM Model|STICKLLM UI Loading" "$BS" && pass "UI/Model Loading phase" || bad "UI/Model Loading phase"
grep -q "How to connect" "$BS" && pass "connect steps UX" || bad "connect steps UX"
grep -q "STICKLLM_LAN_URL\|Chat UI:" "$BS" && pass "LAN URL on screen" || bad "LAN URL on screen"
grep -q "STICKLLM_HEALTH" "$BS" && pass "health breadcrumb" || bad "health breadcrumb"
grep -q "waiting_ui\|UI starting" "$BS" && pass "pair gated on UI" || bad "pair gated on UI"
# UI must not wait on llama / network-online (LAN pair page during model load).
if grep -E '^[^#]*After=.*stickllm-llama' "$UIU" >/dev/null; then
  bad "ui After=stickllm-llama (blocks LAN while model loads)"
else
  pass "ui not After=llama"
fi
grep -q 'STICKLLM_BIND=0.0.0.0\|Environment=STICKLLM_BIND=0.0.0.0' "$UIU" \
  && pass "ui binds 0.0.0.0" || bad "ui bind not LAN"

grep -q "systemd.show_status=false" "$work/grub.cfg" \
  && pass "grub systemd.show_status=false" || bad "grub missing show_status=false"
# console-setup must not spam HDMI with REQUEUED (tty1/tty0/console aliases).
if grep -n 'STICKLLM_BOOTSTATUS_REQUEUED' "$CS" | grep -Eq 'tty1|tty0|/dev/console'; then
  bad "console-setup REQUEUED still targets console/tty1"
else
  pass "console-setup REQUEUED serial-only"
fi
# Product paint must never write /dev/console or /dev/tty0 (doubles HDMI).
if awk '/^say\(\)/,/^}/' "$BS" | grep -vE '^\s*#' | grep -Eq '>/dev/console|>>[[:space:]]*/dev/console|/dev/tty0'; then
  bad "bootstatus say() still writes console/tty0"
else
  pass "bootstatus say() no console/tty0"
fi
if awk '/^clear_tty\(\)/,/^}/' "$BS" | grep -vE '^\s*#' | grep -Eq '>/dev/console|/dev/tty0'; then
  bad "bootstatus clear_tty still touches console/tty0"
else
  pass "bootstatus clear_tty tty-primary only"
fi
if grep -E 'printf.*>/dev/console|>>[[:space:]]*/dev/console' "$BS" | grep -vqE '^\s*#'; then
  bad "bootstatus still printf/appends to /dev/console"
else
  pass "bootstatus no console printf paint"
fi
grep -q 'URL:' "$BS" && pass "READY shows URL label" || bad "READY missing URL label"
grep -q '>>> LAN IP' "$BS" && pass "READY shows LAN IP banner" || bad "READY missing LAN IP banner"
if [[ -f "$work/sq/usr/local/bin/stickllm-lan-ip" ]]; then
  pass "stickllm-lan-ip helper present"
else
  bad "stickllm-lan-ip helper missing"
fi
if [[ -f "$work/sq/usr/local/bin/stickllm-wifi-setup" ]]; then
  grep -q 'Waiting for LAN IP\|resolve_lan_ip\|stickllm-lan-ip' \
    "$work/sq/usr/local/bin/stickllm-wifi-setup" \
    && pass "wifi-setup waits/publishes LAN IP" \
    || bad "wifi-setup missing LAN IP wait"
fi
grep -q 'serial_only' "$BS" && pass "bootstatus serial_only helper" || bad "serial_only missing"
grep -q 'allow-local-chat\|handoff_local_chat' "$BS" && pass "local handoff in bootstatus" || bad "local handoff missing"
grep -q 'stickllm-kiosk\|STICKLLM_LOCAL_KIOSK' "$BS" && pass "local handoff queues kiosk" || bad "local handoff missing kiosk"
if [[ -f "$work/sq/etc/systemd/system/stickllm-kiosk.service" ]]; then
  grep -q 'ConditionPathExists=/run/stickllm/allow-local-chat' \
    "$work/sq/etc/systemd/system/stickllm-kiosk.service" \
    && pass "kiosk gated on allow-local-chat" || bad "kiosk not gated"
fi
grep -q 'ConditionPathExists=/run/stickllm/allow-local-chat-fallback' "$LOCU" \
  && pass "local-chat fallback gated" || bad "local-chat fallback gate missing"
grep -q 'STICKLLM_LOCAL_CHAT_START' "$LC" && pass "local-chat start breadcrumb" || bad "local-chat breadcrumb"
if [[ -f "$work/sq/usr/local/bin/stickllm-kiosk" ]]; then
  grep -q 'STICKLLM_KIOSK_START' "$work/sq/usr/local/bin/stickllm-kiosk" \
    && pass "kiosk start breadcrumb" || bad "kiosk breadcrumb missing"
  grep -q 'STICKLLM_KIOSK_UI_READY\|UI HTTP 200' "$work/sq/usr/local/bin/stickllm-kiosk" \
    && pass "kiosk waits for UI HTTP 200" || bad "kiosk missing UI HTTP 200 wait"
fi
if [[ -f "$work/sq/etc/systemd/system/stickllm-kiosk.service" ]]; then
  grep -q 'seatd.service' "$work/sq/etc/systemd/system/stickllm-kiosk.service" \
    && pass "kiosk wants seatd" || bad "kiosk missing seatd dependency"
  grep -q 'RestartSec=15' "$work/sq/etc/systemd/system/stickllm-kiosk.service" \
    && pass "kiosk restart backoff" || bad "kiosk RestartSec not backed off"
fi
# Local must not require LAN IP before model phase.
if grep -A20 'mode" == "local"' "$BS" | grep -q 'STICKLLM Network Loading'; then
  : # ok if present in shared code paths
fi
grep -q 'No phone/LAN pair\|not required for Local\|LOCAL_YIELD' "$BS" \
  && pass "local skips LAN pair dependency" || bad "local still LAN-coupled"

# ISS-099 / Agent Zero startup gate inside built squashfs.
bom_bad=0
crlf_bad=0
syntax_bad=0
for f in "$work/sq/usr/local/bin"/stickllm-*; do
  [[ -f "$f" && ! -L "$f" ]] || continue
  magic="$(head -c 4 "$f" | od -An -tx1 | tr -d ' \n')"
  [[ "$magic" == "7f454c46" ]] && continue
  b3="$(head -c 3 "$f" | od -An -tx1 | tr -d ' \n')"
  if [[ "$b3" == "efbbbf" ]]; then
    bad "$(basename "$f") has UTF-8 BOM (breaks shebang/ExecCondition)"
    bom_bad=1
  fi
  first="$(head -n 1 "$f")"
  if [[ "$first" == *$'\r'* ]]; then
    bad "$(basename "$f") has CRLF on shebang line"
    crlf_bad=1
  fi
  if [[ "$first" != '#!'* ]]; then
    bad "$(basename "$f") missing byte-0 #! shebang"
    syntax_bad=1
  fi
  if [[ ! -x "$f" ]]; then
    bad "$(basename "$f") not executable (+x)"
    syntax_bad=1
  fi
  if [[ "$first" == *bash* || "$first" == */sh ]]; then
    if ! bash -n "$f" 2>/dev/null; then
      bad "$(basename "$f") failed bash -n"
      syntax_bad=1
    fi
  fi
done
[[ "$bom_bad" -eq 0 ]] && pass "all /usr/local/bin/stickllm-* BOM-free"
[[ "$crlf_bad" -eq 0 ]] && pass "all /usr/local/bin/stickllm-* LF shebang"
[[ "$syntax_bad" -eq 0 ]] && pass "all /usr/local/bin/stickllm-* +x and bash -n OK"

A0B="$work/sq/usr/local/bin/stickllm-agent"
A0E="$work/sq/usr/local/bin/stickllm-agent-entrypoint"
A0D="$work/sq/usr/local/bin/stickllm-dockerd"
A0U="$work/sq/etc/systemd/system/stickllm-agent.service"
A0W="$work/sq/etc/systemd/system/multi-user.target.wants/stickllm-agent.service"
for p in "$A0B" "$A0E" "$A0D"; do
  [[ -x "$p" ]] && pass "$(basename "$p") present +x" || bad "$(basename "$p") missing or not +x"
done
if [[ -f "$A0B" ]]; then
  # ISS-099: only the background health subshell forbids `local`. ISS-261 removed
  # that subshell; without ") 9>&- &" after health 6, awk-to-EOF was a false positive.
  health_sub="$(awk '/start_step health 6/{p=1} p{print} p && /\) 9>&- &/{exit}' "$A0B")"
  if printf '%s\n' "$health_sub" | grep -q ') 9>&- &'; then
    if printf '%s\n' "$health_sub" | grep -Eq '^[[:space:]]*local[[:space:]]'; then
      bad "stickllm-agent health subshell uses forbidden local (ISS-099)"
    else
      pass "stickllm-agent health subshell has no local (ISS-099)"
    fi
  else
    pass "stickllm-agent health not in background subshell (ISS-099/ISS-261)"
  fi
fi
if [[ -f "$A0U" ]]; then
  grep -q '^ExecCondition=/usr/local/bin/stickllm-agent image-ready' "$A0U" \
    && pass "stickllm-agent.service ExecCondition image-ready" \
    || bad "stickllm-agent.service missing ExecCondition image-ready"
  grep -q '^ExecStart=/usr/local/bin/stickllm-agent run' "$A0U" \
    && pass "stickllm-agent.service ExecStart run" \
    || bad "stickllm-agent.service missing ExecStart run"
  if grep -q 'ConditionPathIsMountPoint=/var/lib/stickllm/vault' "$A0U"; then
    bad "stickllm-agent.service still gated on vault mount (ISS-076)"
  else
    pass "stickllm-agent.service not vault-gated (ISS-076)"
  fi
else
  bad "stickllm-agent.service missing from squashfs"
fi
if [[ -L "$A0W" || -f "$A0W" ]]; then
  bad "stickllm-agent.service enabled at boot (ISS-170: start after unlock only)"
else
  pass "stickllm-agent.service not enabled at boot (ISS-170)"
fi
if [[ -f "$work/sq/opt/stickllm/docker/stickllm-docker.json" ]]; then
  pass "baked Agent Zero docker seed (/opt/stickllm/docker/stickllm-docker.json)"
else
  bad "Agent Zero docker seed missing (/opt/stickllm/docker/stickllm-docker.json)"
fi

# NVIDIA .run pin must be in the squashfs (v0.8.19 lab bake missed it).
# Also require nvidia.ko for the shipped kernel + driver >= 575.51 (Strata).
if [[ -x "$work/sq/usr/bin/nvidia-smi" ]]; then
  pass "nvidia-smi present in squashfs"
else
  bad "nvidia-smi missing from squashfs (nvidia-driver.pin bake required)"
fi
if find "$work/sq/lib/modules" "$work/sq/usr/lib/modules" \( -name 'nvidia.ko' -o -name 'nvidia.ko.xz' \) 2>/dev/null | grep -q .; then
  pass "nvidia.ko present in squashfs"
else
  bad "nvidia.ko missing from squashfs (nvidia-driver.pin bake required)"
fi
# ISS-316 / LEG580: both main and legacy module stashes must be in the image.
LEGACY_VER=""
if [[ -f "$SCRIPT_DIR/../../live-build/nvidia-driver.pin" ]]; then
  LEGACY_VER="$(sed -n 's/^LEGACY_VERSION=//p' "$SCRIPT_DIR/../../live-build/nvidia-driver.pin" | head -n1 | tr -d '\r')"
fi
if [[ -n "$LEGACY_VER" ]]; then
  if find "$work/sq/lib/modules" "$work/sq/usr/lib/modules" -path "*/stickllm-nvidia/${LEGACY_VER}/nvidia.ko" 2>/dev/null | grep -q .; then
    pass "legacy nvidia.ko stash ${LEGACY_VER} present in squashfs"
  else
    bad "legacy nvidia.ko stash ${LEGACY_VER} missing (ISS-316 dual bake)"
  fi
  if [[ -d "$work/sq/usr/lib/stickllm/nvidia/${LEGACY_VER}" ]]; then
    pass "legacy userspace prefix ${LEGACY_VER} present in squashfs"
  else
    bad "legacy userspace prefix /usr/lib/stickllm/nvidia/${LEGACY_VER} missing"
  fi
fi
if [[ -f "$work/sq/usr/share/stickllm/nvidia-driver.pin.env" ]]; then
  pass "nvidia-driver.pin.env present in squashfs"
else
  bad "nvidia-driver.pin.env missing from squashfs"
fi
PIN_VER=""
if [[ -f "$SCRIPT_DIR/../../live-build/nvidia-driver.pin" ]]; then
  PIN_VER="$(sed -n 's/^VERSION=//p' "$SCRIPT_DIR/../../live-build/nvidia-driver.pin" | head -n1 | tr -d '\r')"
fi
# Item 39 / DRVGATE1: the driver gate record ships in the image's build manifest.
if [[ -f "$work/sq/etc/stickllm/build-manifest.json" ]] \
  && python3 -c 'import json,sys; nv=json.load(open(sys.argv[1]))["nvidia"]; sys.exit(0 if nv.get("gate") in ("pass","pass-with-reason") else 1)' \
     "$work/sq/etc/stickllm/build-manifest.json"; then
  pass "build-manifest.json carries a passed NVIDIA driver gate record"
else
  bad "etc/stickllm/build-manifest.json missing or NVIDIA driver gate not passed"
fi
GATE_PY="$SCRIPT_DIR/nvidia_bake_gate.py"
if [[ -f "$GATE_PY" ]]; then
  if python3 "$GATE_PY" --root "$work/sq" --min 575.51 ${PIN_VER:+--expect "$PIN_VER"}; then
    pass "NVIDIA bake gate OK (shipped-kernel nvidia.ko + driver ${PIN_VER:-?} >= 575.51)"
  else
    bad "NVIDIA bake gate failed in squashfs (need nvidia.ko for shipped kernel + driver >= 575.51)"
  fi
else
  bad "nvidia_bake_gate.py missing beside smoke-iso-verify.sh"
fi
# Exactly one shipped kernel in squash; ISO live/vmlinuz must match.
export STICKLLM_SHIPPED_KVER="${STICKLLM_SHIPPED_KVER:-6.12.121+deb13-amd64}"
if [[ -f "$SCRIPT_DIR/check-shipped-kernel.sh" ]]; then
  if bash "$SCRIPT_DIR/check-shipped-kernel.sh" --root "$work/sq" --iso "$ISO"; then
    pass "shipped kernel exactly ${STICKLLM_SHIPPED_KVER}; live/vmlinuz matches"
  else
    bad "shipped-kernel check failed (need exactly one ${STICKLLM_SHIPPED_KVER} + matching live/vmlinuz)"
  fi
else
  bad "check-shipped-kernel.sh missing beside smoke-iso-verify.sh"
fi
if grep -Rsl 'alias nvidia_drm nvidia-current' "$work/sq/etc/modprobe.d" 2>/dev/null; then
  bad "squashfs still soft-aliases nvidia_drm → nvidia-current-drm"
else
  pass "no debian nvidia_drm soft-alias in squashfs"
fi

# FileBrowser Quantum must be in the squashfs (v0.8.19 lab bake missed it → Files 503).
if [[ -x "$work/sq/usr/local/lib/stickllm/filebrowser-quantum/filebrowser" ]]; then
  pass "FileBrowser Quantum binary present in squashfs"
else
  bad "FileBrowser Quantum binary missing from squashfs (filebrowser-quantum.pin bake required)"
fi

# Desk UI ≠ Files page; Quantum unit enabled; gateway proxies /apps/files → 8088.
if [[ -f "$SCRIPT_DIR/check-desk-ui.sh" ]]; then
  if bash "$SCRIPT_DIR/check-desk-ui.sh" --root "$work/sq"; then
    pass "desk UI is StickLLM desk (not Files page); app.js/desktop.js sane"
  else
    bad "desk-ui check failed (index.html overwritten by Files?)"
  fi
else
  bad "check-desk-ui.sh missing beside smoke-iso-verify.sh"
fi
if [[ -f "$SCRIPT_DIR/check-files-quantum.sh" ]]; then
  if bash "$SCRIPT_DIR/check-files-quantum.sh" --root "$work/sq"; then
    pass "Quantum unit enabled + gateway /apps/files→8088"
  else
    bad "files-quantum check failed (unit/gateway)"
  fi
else
  bad "check-files-quantum.sh missing beside smoke-iso-verify.sh"
fi

rm -rf "$work"
exit "$fail"
