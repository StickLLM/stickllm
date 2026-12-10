#!/bin/bash
# Extracted from stickllm-agent before ISS-261. Documents the errexit killer.
# Under set -euo pipefail with an empty a0-init.log, this dies on iteration 1.
set -euo pipefail
PYBIN="${PYBIN:-python3}"
LIB="${LIB:-/usr/local/lib/stickllm_agent.py}"
A0_INIT_LOG="${A0_INIT_LOG:-/run/stickllm/a0-init.log}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:5099/api/health}"
ROOT_URL="${ROOT_URL:-http://127.0.0.1:5099/}"
ready=0
for _i in $(seq 1 "${POLL_ITERS:-180}"); do
  if curl -sf --max-time 2 "$HEALTH_URL" >/dev/null \
    || curl -sf --max-time 2 "$ROOT_URL" >/dev/null; then
    "$PYBIN" "$LIB" write-status --state running --image_present true --low_space false \
      --message "Agent" >/dev/null || true
    ready=1
    break
  fi
  detail=""
  if [[ -f "$A0_INIT_LOG" ]]; then
    detail="$(
      grep -E 'Permission denied|repairing scipy|Updating framework|Local TTS|Preparing web|Initializing Agent|Starting UI|Uvicorn running|Agent Zero is running|a0-entrypoint .* starting|stat /bin/bash|create shim' \
        "$A0_INIT_LOG" 2>/dev/null \
        | tail -n 1 \
        | sed 's/\x1b\[[0-9;]*m//g' \
        | tr -d '\r' \
        | cut -c1-140
    )"
  fi
  if [[ -z "$detail" ]]; then
    detail="waiting for Agent Zero to answer (first start can take a few minutes)"
  fi
  cur="$("$PYBIN" "$LIB" status-state 2>/dev/null || true)"
  if [[ "$cur" == "error" || "$cur" == "running" ]]; then
    break
  fi
  "$PYBIN" "$LIB" write-status --state starting --phase health \
    --progress 0 --step 6 --steps 6 \
    --image_present true --low_space false \
    --message "Starting Agent Zero… step 6 of 6: ${detail}" >/dev/null || true
  sleep "${POLL_SLEEP:-2}"
done
if [[ "$ready" -ne 1 ]]; then
  cur="$("$PYBIN" "$LIB" status-state 2>/dev/null || true)"
  if [[ "$cur" != "running" && "$cur" != "error" ]]; then
    "$PYBIN" "$LIB" write-status --state error --image_present true \
      --message "Agent Zero did not answer in time (still on step 6). Check DATA space or Retry." >/dev/null || true
  fi
fi
