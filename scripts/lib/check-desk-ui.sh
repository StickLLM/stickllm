#!/bin/bash
# Fail the bake if the kiosk desk UI was overwritten by the Files app page
# (lab hotfix flat-backup bug 2026-12-08: apps/files/index.html → ui/index.html).
#
# Usage: check-desk-ui.sh --root <chroot|squash|overlay-root>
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

UI="${ROOT}/opt/stickllm/ui"
DESK="${UI}/index.html"
FILES="${UI}/apps/files/index.html"
APPJS="${UI}/app.js"
DESKJS="${UI}/desktop.js"

for f in "$DESK" "$FILES" "$APPJS" "$DESKJS"; do
  if [[ ! -f "$f" ]]; then
    echo "STICKLLM ERROR: missing desk UI file: $f" >&2
    exit 1
  fi
done

echo "STICKLLM desk-ui check: root=${ROOT}"

# Desk home must be StickLLM desk, not the Files mini-app.
if grep -q 'id="roots"' "$DESK"; then
  echo "STICKLLM ERROR: ${DESK} looks like the Files app (id=\"roots\") — desk index overwritten?" >&2
  exit 1
fi
if grep -qiE '<title>\s*Files' "$DESK"; then
  echo "STICKLLM ERROR: ${DESK} title is Files — desk index overwritten by apps/files?" >&2
  exit 1
fi
if ! grep -q '<title>StickLLM</title>' "$DESK"; then
  echo "STICKLLM ERROR: ${DESK} missing <title>StickLLM</title>" >&2
  exit 1
fi
if ! grep -q 'app\.js' "$DESK"; then
  echo "STICKLLM ERROR: ${DESK} does not reference app.js" >&2
  exit 1
fi
if ! grep -q 'desktop\.js' "$DESK"; then
  echo "STICKLLM ERROR: ${DESK} does not reference desktop.js" >&2
  exit 1
fi

# Files page must remain the Files app (distinct from desk).
if ! grep -qiE '<title>.*Files' "$FILES"; then
  echo "STICKLLM ERROR: ${FILES} missing Files title" >&2
  exit 1
fi
if [[ "$(readlink -f "$DESK" 2>/dev/null || echo "$DESK")" -ef "$(readlink -f "$FILES" 2>/dev/null || echo "$FILES")" ]]; then
  echo "STICKLLM ERROR: desk index and Files index are the same inode" >&2
  exit 1
fi
if cmp -s "$DESK" "$FILES"; then
  echo "STICKLLM ERROR: desk index.html byte-identical to apps/files/index.html" >&2
  exit 1
fi

# app.js must open Quantum at /apps/files/ (partial hotfix without gateway left legacy).
if ! grep -q '/apps/files/' "$APPJS"; then
  echo "STICKLLM ERROR: ${APPJS} missing /apps/files/ Quantum open path" >&2
  exit 1
fi
# desktop.js must define Files WinBox (desk sanity).
if ! grep -qE 'files:\s*\{' "$DESKJS"; then
  echo "STICKLLM ERROR: ${DESKJS} missing files: WinBox config" >&2
  exit 1
fi
if ! grep -qi 'WinBox' "$DESKJS"; then
  echo "STICKLLM ERROR: ${DESKJS} missing WinBox" >&2
  exit 1
fi

echo "STICKLLM desk-ui check: OK (desk≠Files; app.js→/apps/files/; desktop.js WinBox)"
