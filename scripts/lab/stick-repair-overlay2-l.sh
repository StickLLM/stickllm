#!/bin/bash
# A0SYM1 on-stick repair: rebuild overlay2/l from each layer's ``link`` file.
# Run as root. No host tarball required — link files survived the bake.
set -euo pipefail
repair_one() {
  local root="$1"
  local overlay="$root/overlay2"
  local ldir="$overlay/l"
  local created=0
  test -d "$overlay"
  mkdir -p "$ldir"
  for d in "$overlay"/*/; do
    base="$(basename "$d")"
    [ "$base" = "l" ] && continue
    [ -f "${d}link" ] || continue
    [ -d "${d}diff" ] || continue
    short="$(tr -d '\r\n' < "${d}link")"
    [ -n "$short" ] || continue
    case "$short" in
      */*|.|..) continue ;;
    esac
    target="../${base}/diff"
    dest="$ldir/$short"
    if [ -L "$dest" ]; then
      cur="$(readlink "$dest" || true)"
      [ "$cur" = "$target" ] && continue
      rm -f "$dest"
    elif [ -e "$dest" ]; then
      continue
    fi
    ln -s "$target" "$dest"
    created=$((created + 1))
  done
  echo "$root l_count=$(ls "$ldir" | wc -l) created=$created"
}
systemctl stop stickllm-agent.service 2>/dev/null || true
systemctl stop stickllm-dockerd.service 2>/dev/null || true
repair_one /mnt/stickllm-data/stickllm/a0-seed
if [ -d /mnt/stickllm-data/stickllm-docker/overlay2 ]; then
  repair_one /mnt/stickllm-data/stickllm-docker
fi
sync
# If a patched agent was staged for stickllm-hotfix / break-glass, install it
# before restart so ensure_seeded can mknod volumes/backingFsBlockDev (ISS-338).
if [ -f /tmp/stickllm-hotfix/usr/local/lib/stickllm_agent.py ]; then
  install -m 644 /tmp/stickllm-hotfix/usr/local/lib/stickllm_agent.py \
    /usr/local/lib/stickllm_agent.py
  echo "installed patched stickllm_agent.py"
fi
# Empty/half-written docker root after a failed reseed — drop it so ensure_seeded
# rebuilds from a0-seed (seed overlay2/l must already be repaired above).
if [ -d /mnt/stickllm-data/stickllm-docker ] && \
   [ ! -d /mnt/stickllm-data/stickllm-docker/overlay2 ]; then
  echo "removing empty stickllm-docker for clean ensure_seeded"
  rm -rf /mnt/stickllm-data/stickllm-docker
fi
systemctl reset-failed stickllm-agent.service stickllm-dockerd.service 2>/dev/null || true
systemctl start stickllm-agent.service
# :5099 often needs >10s after docker graph attach; retry, do not touch the grant.
ok=0
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  sleep 5
  code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000)
  echo "a0_http_try${i}=${code}"
  if [ "$code" = "200" ] || [ "$code" = "302" ] || [ "$code" = "401" ]; then
    ok=1
    break
  fi
done
systemctl is-active stickllm-agent.service || true
journalctl -u stickllm-agent -n 25 --no-pager || true
if [ "$ok" -ne 1 ]; then
  echo "a0_http=fail (not up after retries)"
fi
