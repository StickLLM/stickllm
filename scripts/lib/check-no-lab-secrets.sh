#!/usr/bin/env bash
# Fail the build if a shared lab credential could ship in the image (ISS-135 / EN1).
#
# Usage: check-no-lab-secrets.sh <root-dir> [label]
#   <root-dir>  live-build tree to scan: config/includes.chroot before `lb build`,
#               chroot/ after it (the squashfs itself cannot be grepped).
#
# Checks (paths are printed, never contents):
#   1. etc/stickllm/sticklink-factory.env must not exist.
#   2. No file may mention the retired shared-token names (PROVISION_TOKEN, sticklink-factory).
#   3. Optional: if STICKLINK_LAB_TOKEN_CHECK_FILE points at a file holding the retired token
#      value, no file may contain that value. Opt-in only: the build never reads the
#      operator's secrets directory on its own.
set -euo pipefail

ROOT="${1:?usage: check-no-lab-secrets.sh <root-dir> [label]}"
LABEL="${2:-$ROOT}"
[[ -d "$ROOT" ]] || { echo "check-no-lab-secrets: not a directory: $ROOT" >&2; exit 2; }

fail=0
EXCLUDES=(--exclude-dir=proc --exclude-dir=sys --exclude-dir=dev --exclude-dir=models --exclude-dir=.git)

if [[ -e "$ROOT/etc/stickllm/sticklink-factory.env" ]]; then
  echo "[stickllm] LAB SECRET CHECK FAILED (${LABEL}): etc/stickllm/sticklink-factory.env is present" >&2
  fail=1
fi

hits="$(grep -rlaF "${EXCLUDES[@]}" -e PROVISION_TOKEN -e sticklink-factory "$ROOT" 2>/dev/null || true)"
if [[ -n "$hits" ]]; then
  echo "[stickllm] LAB SECRET CHECK FAILED (${LABEL}): retired shared-token name found in:" >&2
  printf '%s\n' "$hits" | sed 's/^/  /' >&2
  fail=1
fi

if [[ -n "${STICKLINK_LAB_TOKEN_CHECK_FILE:-}" ]]; then
  if [[ ! -r "$STICKLINK_LAB_TOKEN_CHECK_FILE" ]]; then
    echo "[stickllm] LAB SECRET CHECK FAILED (${LABEL}): STICKLINK_LAB_TOKEN_CHECK_FILE is not readable" >&2
    fail=1
  else
    pat="$(mktemp)"
    trap 'rm -f "$pat"' EXIT
    tr -d '\r\n' <"$STICKLINK_LAB_TOKEN_CHECK_FILE" >"$pat"
    if [[ "$(wc -c <"$pat")" -lt 16 ]]; then
      echo "[stickllm] LAB SECRET CHECK FAILED (${LABEL}): token check file is too short to be a token" >&2
      fail=1
    else
      echo >>"$pat"
      vhits="$(grep -rlaF "${EXCLUDES[@]}" -f "$pat" "$ROOT" 2>/dev/null || true)"
      if [[ -n "$vhits" ]]; then
        echo "[stickllm] LAB SECRET CHECK FAILED (${LABEL}): the retired token value is present in:" >&2
        printf '%s\n' "$vhits" | sed 's/^/  /' >&2
        fail=1
      fi
    fi
  fi
fi

if [[ "$fail" != "0" ]]; then
  exit 1
fi
echo "[stickllm] lab secret check OK (${LABEL})"
