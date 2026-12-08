#!/bin/bash
# Fail the bake unless FileBrowser Quantum is wired for /apps/files/:
#   - binary present
#   - systemd unit present + enabled (WantedBy multi-user)
#   - stickllm-gateway proxies /apps/files → 127.0.0.1:8088
#
# Usage: check-files-quantum.sh --root <chroot|squash>
set -euo pipefail

ROOT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --root) ROOT="${2:-}"; shift 2 ;;
    -h|--help)
      echo "Usage: $0 --root DIR" >&2
      exit 0
      ;;
    *)
      echo "STICKLLM ERROR: unknown arg: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -z "$ROOT" || ! -d "$ROOT" ]]; then
  echo "STICKLLM ERROR: --root DIR required" >&2
  exit 2
fi

BIN="${ROOT}/usr/local/lib/stickllm/filebrowser-quantum/filebrowser"
UNIT="${ROOT}/etc/systemd/system/stickllm-filebrowser-quantum.service"
WANTS="${ROOT}/etc/systemd/system/multi-user.target.wants/stickllm-filebrowser-quantum.service"
GW="${ROOT}/usr/local/bin/stickllm-gateway"

echo "STICKLLM files-quantum check: root=${ROOT}"

if [[ ! -x "$BIN" ]]; then
  echo "STICKLLM ERROR: missing Quantum binary ${BIN}" >&2
  exit 1
fi
if [[ ! -f "$UNIT" ]]; then
  echo "STICKLLM ERROR: missing ${UNIT}" >&2
  exit 1
fi
# Enabled: symlink under multi-user.target.wants.
# Use -L (not only -e): systemctl enable writes an absolute target
# (/etc/systemd/system/….service). Checking a chroot/squash from outside the
# chroot makes -e follow that absolute path on the host and falsely fail
# (cycle2 bake1: wants symlink present, -e → missing).
if [[ ! -L "$WANTS" && ! -e "$WANTS" ]]; then
  echo "STICKLLM ERROR: Quantum unit not enabled (missing ${WANTS})" >&2
  exit 1
fi
if [[ ! -f "$GW" ]]; then
  echo "STICKLLM ERROR: missing gateway ${GW}" >&2
  exit 1
fi
if ! grep -q '/apps/files' "$GW"; then
  echo "STICKLLM ERROR: gateway missing /apps/files Quantum route" >&2
  exit 1
fi
if ! grep -q '8088' "$GW"; then
  echo "STICKLLM ERROR: gateway missing 8088 Quantum listen/proxy port" >&2
  exit 1
fi

echo "STICKLLM files-quantum check: OK (binary + enabled unit + gateway /apps/files→8088)"
