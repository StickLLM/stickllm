#!/bin/bash
# Lab break-glass repair (root): recover kiosk first, then A0SYM1/A0DEV2
# (rebuild overlay2/l, install patched agent+wrapper, wipe docker graph, start).
set -euo pipefail

echo "=== kiosk / ui / seatd BEFORE ==="
systemctl is-active stickllm-kiosk.service stickllm-ui.service seatd.service 2>&1 || true
systemctl status stickllm-kiosk.service stickllm-ui.service seatd.service --no-pager -l 2>&1 | head -n 60 || true
systemctl reset-failed stickllm-ui.service stickllm-kiosk.service seatd.service 2>/dev/null || true
systemctl restart seatd.service 2>/dev/null || true
systemctl restart stickllm-ui.service 2>/dev/null || true
systemctl restart stickllm-kiosk.service 2>/dev/null || true
sleep 2
echo "=== kiosk / ui / seatd AFTER restart ==="
systemctl is-active stickllm-kiosk.service stickllm-ui.service seatd.service 2>&1 || true
systemctl status stickllm-kiosk.service --no-pager -l 2>&1 | head -n 25 || true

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

echo "=== mount / disk ==="
findmnt -T /mnt/stickllm-data -o TARGET,SOURCE,FSTYPE,OPTIONS 2>/dev/null || mount | grep stickllm-data || true
OPTS="$(findmnt -T /mnt/stickllm-data -n -o OPTIONS 2>/dev/null || true)"
case ",${OPTS}," in
  *,nodev,*) echo "WARNING: stickllm-data is mounted nodev — mknod(backingFsBlockDev) will fail" ;;
esac
df -h /mnt/stickllm-data 2>/dev/null || true

systemctl stop stickllm-agent.service 2>/dev/null || true
systemctl stop stickllm-dockerd.service 2>/dev/null || true
# Best-effort lazy umount of any leftover overlay binds before wipe.
if [ -d /mnt/stickllm-data/stickllm-docker/overlay2 ]; then
  for d in /mnt/stickllm-data/stickllm-docker/overlay2/*/diff; do
    [ -d "$d" ] || continue
    umount -l "$d" 2>/dev/null || true
  done
fi

repair_one /mnt/stickllm-data/stickllm/a0-seed

# A0BIN1 / ISS-340: seed may have usr/bin/sh + bash but no diff/bin -> usr/bin
# (symlink-to-dir dropped at seed stage). Smoke uses --entrypoint /bin/sh.
# Restore common usr-merge tops before wiping the writable graph.
repair_usrmerge() {
  local root="$1"
  local created=0
  local d name
  for d in "$root"/overlay2/*/diff; do
    [ -d "$d" ] || continue
    if [ ! -e "$d/usr/bin/sh" ] && [ ! -L "$d/usr/bin/sh" ] \
      && [ ! -e "$d/usr/bin/bash" ] && [ ! -L "$d/usr/bin/bash" ] \
      && [ ! -e "$d/usr/bin/dash" ] && [ ! -L "$d/usr/bin/dash" ]; then
      continue
    fi
    for name in bin sbin lib lib64; do
      if [ ! -e "$d/usr/$name" ] && [ ! -L "$d/usr/$name" ] && [ ! -d "$d/usr/$name" ]; then
        continue
      fi
      if [ -e "$d/$name" ] || [ -L "$d/$name" ]; then
        continue
      fi
      ln -s "usr/$name" "$d/$name"
      echo "A0BIN1: created $d/$name -> usr/$name"
      created=$((created + 1))
    done
  done
  echo "A0BIN1: $root usrmerge_created=$created"
  echo -n "A0BIN1: diff_bin_symlink_to_dir="
  find "$root/overlay2" -mindepth 2 -maxdepth 3 -type l -name bin 2>/dev/null | wc -l
  echo -n "A0BIN1: paths_bin_sh="
  find "$root/overlay2" -path '*/diff/bin/sh' 2>/dev/null | wc -l
}
repair_usrmerge /mnt/stickllm-data/stickllm/a0-seed

# Install patched agent + wrapper BEFORE wiping/restarting (A0DEV2 + post-reseed logs).
if [ -f /tmp/stickllm-hotfix/usr/local/lib/stickllm_agent.py ]; then
  install -m 644 /tmp/stickllm-hotfix/usr/local/lib/stickllm_agent.py \
    /usr/local/lib/stickllm_agent.py
  echo "installed patched stickllm_agent.py"
else
  echo "WARNING: no staged /tmp/stickllm-hotfix/.../stickllm_agent.py"
fi
if [ -f /tmp/stickllm-hotfix/usr/local/bin/stickllm-agent ]; then
  install -m 755 /tmp/stickllm-hotfix/usr/local/bin/stickllm-agent \
    /usr/local/bin/stickllm-agent
  echo "installed patched stickllm-agent"
fi
if ! grep -q '_copy_special_file' /usr/local/lib/stickllm_agent.py 2>/dev/null; then
  echo "ERROR: /usr/local/lib/stickllm_agent.py missing A0DEV2 _copy_special_file — abort" >&2
  exit 1
fi
if ! grep -q 'a0_post_reseed_ready' /usr/local/bin/stickllm-agent 2>/dev/null; then
  echo "ERROR: /usr/local/bin/stickllm-agent missing a0_post_reseed_ready — abort" >&2
  exit 1
fi
echo -n "agent_has_mknod="; grep -c 'os.mknod' /usr/local/lib/stickllm_agent.py || true
echo -n "agent_has_post_reseed="; grep -c 'a0_post_reseed_ready' /usr/local/bin/stickllm-agent || true

# Always drop the writable docker graph so ensure_seeded/reseed starts clean.
# (Previously only removed when overlay2 was missing — a corrupt graph with
# empty overlay2/l or half-copied volumes/ was left in place.)
if [ -d /mnt/stickllm-data/stickllm-docker ]; then
  echo "removing stickllm-docker for clean ensure_seeded"
  rm -rf /mnt/stickllm-data/stickllm-docker
fi
sync
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "docker_exists="; test -d /mnt/stickllm-data/stickllm-docker && echo yes || echo no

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
echo "=== journal (stickllm-agent, last 40) ==="
journalctl -u stickllm-agent -n 40 --no-pager || true
echo "=== reseed json (if any) ==="
if [ -f /tmp/stickllm-a0-reseed.json ]; then
  cat /tmp/stickllm-a0-reseed.json
  echo
else
  echo "(no /tmp/stickllm-a0-reseed.json)"
fi
if [ -f /tmp/stickllm-a0-reseed.err ]; then
  echo "=== reseed err ==="
  cat /tmp/stickllm-a0-reseed.err
  echo
fi
echo -n "docker_l="; ls /mnt/stickllm-data/stickllm-docker/overlay2/l 2>/dev/null | wc -l
if [ "$ok" -ne 1 ]; then
  echo "a0_http=fail (not up after retries)"
  exit 2
fi
echo "a0_http=ok"
