#!/usr/bin/env bash
# A0BOOT1 / ISS-346 — bake-time proof that a staged A0 seed can start Agent Zero.
#
# Usage (bake host / assemble sandbox):
#   A0_BAKE_BOOT_GATE=1 bash scripts/lib/a0_bake_boot_gate.sh \
#     --seed /path/to/stickllm/a0-seed \
#     --entrypoint /path/to/stickllm-agent-entrypoint \
#     [--image stickllm/agent-zero:v2.15] \
#     [--timeout-sec 180]
#
# Requires: dockerd+docker, CAP to run a nested/temp data-root, curl.
# Success: HTTP 200 from http://127.0.0.1:${A0_PORT:-5099}/ within timeout.
# Does not flash, sign, publish, or tag. Safe to skip when A0_BAKE_BOOT_GATE!=1.
set -euo pipefail

SEED=""
ENTRY=""
IMAGE="${A0_BOOT_GATE_IMAGE:-stickllm/agent-zero:v2.15}"
TIMEOUT_SEC="${A0_BOOT_GATE_TIMEOUT_SEC:-180}"
A0_PORT="${A0_PORT:-5099}"
WORK="${A0_BOOT_GATE_WORK:-}"

usage() {
  sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --seed) SEED="${2:-}"; shift 2 ;;
    --entrypoint) ENTRY="${2:-}"; shift 2 ;;
    --image) IMAGE="${2:-}"; shift 2 ;;
    --timeout-sec) TIMEOUT_SEC="${2:-}"; shift 2 ;;
    --work) WORK="${2:-}"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "a0_bake_boot_gate: unknown arg: $1" >&2; usage ;;
  esac
done

if [[ -z "$SEED" || -z "$ENTRY" ]]; then
  echo "a0_bake_boot_gate: --seed and --entrypoint required" >&2
  usage
fi
if [[ ! -d "$SEED/overlay2" ]]; then
  echo "a0_bake_boot_gate: ERROR seed missing overlay2: $SEED" >&2
  exit 1
fi
if [[ ! -f "$ENTRY" ]]; then
  echo "a0_bake_boot_gate: ERROR entrypoint missing: $ENTRY" >&2
  exit 1
fi
if ! command -v docker >/dev/null || ! command -v curl >/dev/null; then
  echo "a0_bake_boot_gate: ERROR need docker + curl" >&2
  exit 1
fi

# Refuse known poison before spending start time.
LCOUNT=$(find "$SEED/overlay2/l" -maxdepth 1 -type l 2>/dev/null | wc -l | tr -d ' ')
if [[ "${LCOUNT:-0}" -lt 1 ]]; then
  echo "a0_bake_boot_gate: ERROR overlay2/l has no symlinks (A0SYM1) — refuse" >&2
  exit 1
fi
BIN_LINKS=$(find "$SEED/overlay2" -path '*/diff/bin' -type l 2>/dev/null | wc -l | tr -d ' ')
if [[ "${BIN_LINKS:-0}" -lt 1 ]]; then
  echo "a0_bake_boot_gate: ERROR no diff/bin usr-merge symlinks (A0BIN1) — refuse" >&2
  exit 1
fi

if [[ -z "$WORK" ]]; then
  WORK="$(mktemp -d /tmp/a0-boot-gate.XXXXXX)"
fi
ROOT="$WORK/docker-root"
SOCK="$WORK/docker.sock"
PIDFILE="$WORK/dockerd.pid"
mkdir -p "$ROOT"
# Prefer hardlink-preserving tree so we do not expand the seed.
GATE_LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHONPATH="$GATE_LIB:${PYTHONPATH:-}" python3 - <<PY
from pathlib import Path
import shutil
import sys
sys.path.insert(0, r"$GATE_LIB")
if Path("/stickllm/scripts/lib").is_dir():
    sys.path.insert(0, "/stickllm/scripts/lib")
from a0_data_seed import copy_tree_preserving_hardlinks, assert_seed_copy_not_expanded
src = Path(r"$SEED")
dst = Path(r"$ROOT")
if dst.exists():
    shutil.rmtree(dst)
copy_tree_preserving_hardlinks(src, dst)
assert_seed_copy_not_expanded(src, dst)
print("a0_bake_boot_gate: seed copied with hardlinks OK", flush=True)
PY

cleanup() {
  docker -H "unix://$SOCK" rm -f a0-boot-gate >/dev/null 2>&1 || true
  if [[ -f "$PIDFILE" ]]; then
    kill "$(cat "$PIDFILE")" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

dockerd \
  --data-root "$ROOT" \
  --host "unix://$SOCK" \
  --pidfile "$PIDFILE" \
  --iptables=false \
  --ip6tables=false \
  --storage-driver=overlay2 \
  >/tmp/a0-boot-gate-dockerd.log 2>&1 &
# Wait for API.
for _ in $(seq 1 60); do
  if docker -H "unix://$SOCK" info >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done
if ! docker -H "unix://$SOCK" info >/dev/null 2>&1; then
  echo "a0_bake_boot_gate: ERROR dockerd did not become ready" >&2
  tail -n 40 /tmp/a0-boot-gate-dockerd.log >&2 || true
  exit 1
fi

# Image should already be present in the seed graph; tag may vary — try pin tag then any.
if ! docker -H "unix://$SOCK" image inspect "$IMAGE" >/dev/null 2>&1; then
  ALT=$(docker -H "unix://$SOCK" images --format '{{.Repository}}:{{.Tag}}' | head -n 1 || true)
  if [[ -z "$ALT" || "$ALT" == "<none>:<none>" ]]; then
    echo "a0_bake_boot_gate: ERROR no image in seed graph (expected $IMAGE)" >&2
    docker -H "unix://$SOCK" images >&2 || true
    exit 1
  fi
  echo "a0_bake_boot_gate: WARN $IMAGE missing; using $ALT"
  IMAGE="$ALT"
fi

docker -H "unix://$SOCK" rm -f a0-boot-gate >/dev/null 2>&1 || true
docker -H "unix://$SOCK" run -d --name a0-boot-gate \
  -p "127.0.0.1:${A0_PORT}:5099" \
  -v "$ENTRY:/stickllm-entrypoint.sh:ro" \
  --entrypoint /bin/bash \
  "$IMAGE" \
  /stickllm-entrypoint.sh

echo "a0_bake_boot_gate: waiting up to ${TIMEOUT_SEC}s for :${A0_PORT} HTTP 200"
deadline=$((SECONDS + TIMEOUT_SEC))
code=000
while (( SECONDS < deadline )); do
  code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 3 "http://127.0.0.1:${A0_PORT}/" 2>/dev/null || echo 000)
  if [[ "$code" == "200" ]]; then
    echo "a0_bake_boot_gate: OK http=200 image=$IMAGE l=$LCOUNT bin_links=$BIN_LINKS"
    exit 0
  fi
  # Fail fast if container already exited.
  st=$(docker -H "unix://$SOCK" inspect -f '{{.State.Status}} {{.State.ExitCode}}' a0-boot-gate 2>/dev/null || echo "missing 0")
  if [[ "$st" == exited* ]] || [[ "$st" == dead* ]]; then
    echo "a0_bake_boot_gate: ERROR container stopped ($st) before HTTP 200 (last http=$code)" >&2
    docker -H "unix://$SOCK" logs --tail 80 a0-boot-gate >&2 || true
    exit 1
  fi
  sleep 2
done

echo "a0_bake_boot_gate: ERROR timeout ${TIMEOUT_SEC}s last_http=$code" >&2
docker -H "unix://$SOCK" logs --tail 120 a0-boot-gate >&2 || true
exit 1
