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
USRMERGE_CREATED=0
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
  USRMERGE_CREATED=$created
  echo "A0BIN1: $root usrmerge_created=$created"
  echo -n "A0BIN1: diff_bin_symlink_to_dir="
  find "$root/overlay2" -mindepth 2 -maxdepth 3 -type l -name bin 2>/dev/null | wc -l
  echo -n "A0BIN1: paths_bin_sh="
  find "$root/overlay2" -path '*/diff/bin/sh' 2>/dev/null | wc -l
}
repair_usrmerge /mnt/stickllm-data/stickllm/a0-seed

# Dump prior agent container logs (root; no extra sudo) before we restart.
echo "=== docker logs stickllm-agent-zero (tail 120) ==="
if command -v docker >/dev/null 2>&1; then
  DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
  export DOCKER_HOST
  docker logs --tail 120 stickllm-agent-zero 2>&1 || echo "(no stickllm-agent-zero logs)"
else
  echo "docker CLI missing"
fi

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
if ! grep -q 'agent-zero-minilm' /usr/local/lib/stickllm_agent.py 2>/dev/null; then
  echo "ERROR: stickllm_agent.py missing A0ML1 agent-zero-minilm path — abort" >&2
  exit 1
fi
echo -n "agent_has_mknod="; grep -c 'os.mknod' /usr/local/lib/stickllm_agent.py || true
echo -n "agent_has_post_reseed="; grep -c 'a0_post_reseed_ready' /usr/local/bin/stickllm-agent || true
echo -n "agent_has_a0ml1="; grep -c 'agent-zero-minilm' /usr/local/lib/stickllm_agent.py || true

# A0ML1 / ISS-341: supply MiniLM if squashfs/Data lack it (PC-staged under hotfix).
echo "=== A0ML1 MiniLM seed ==="
echo -n "squashfs_minilm="; if [ -d /usr/local/share/stickllm/agent-zero-minilm ]; then
  echo yes
  ls -la /usr/local/share/stickllm/agent-zero-minilm 2>&1 | head -n 12
else
  echo NO
fi
echo -n "data_minilm="; if [ -f /mnt/stickllm-data/stickllm/agent-zero/minilm/files/model.safetensors ]; then
  echo yes
else
  echo NO
fi
echo -n "staged_hotfix_minilm="; if [ -f /tmp/stickllm-hotfix/minilm/files/model.safetensors ]; then
  echo yes
  # Persist on Data (survives reboot) + this-boot squashfs overlay path.
  mkdir -p /mnt/stickllm-data/stickllm/agent-zero
  rm -rf /mnt/stickllm-data/stickllm/agent-zero/minilm
  cp -a /tmp/stickllm-hotfix/minilm /mnt/stickllm-data/stickllm/agent-zero/minilm
  mkdir -p /usr/local/share/stickllm
  rm -rf /usr/local/share/stickllm/agent-zero-minilm
  cp -a /tmp/stickllm-hotfix/minilm /usr/local/share/stickllm/agent-zero-minilm
  echo "A0ML1: installed staged MiniLM -> Data + /usr/local/share/stickllm/agent-zero-minilm"
  ls -l /mnt/stickllm-data/stickllm/agent-zero/minilm/files/model.safetensors
else
  echo NO
fi
# Ensure cache dirs + seed via installed lib (A0ML1 path finder).
python3 - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "/usr/local/lib")
import stickllm_agent as a  # noqa: E402
root = a.addon_root()
for sub in ("cache/hf", "cache/st", "state/.cache"):
    (root / sub).mkdir(parents=True, exist_ok=True)
print(f"addon_root={root}")
print(f"minilm_bundle={a.minilm_bundle_dir()}")
PY
set +e
python3 /usr/local/lib/stickllm_agent.py seed-embedding
minilm_rc=$?
set -e
echo "seed_embedding_rc=$minilm_rc"
set +e
python3 /usr/local/lib/stickllm_agent.py embedding-cached
echo "embedding_cached_rc=$?"
set -e
# List HF / ST cache trees (best-effort).
python3 - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "/usr/local/lib")
import stickllm_agent as a  # noqa: E402
root = a.addon_root()
for label, p in (("hf", root / "cache" / "hf"), ("st", root / "cache" / "st")):
    print(f"=== cache/{label} ===")
    if not p.exists():
        print("(missing)")
        continue
    n = 0
    for path in sorted(p.rglob("*")):
        if n >= 40:
            print("…")
            break
        try:
            rel = path.relative_to(p)
        except ValueError:
            continue
        kind = "D" if path.is_dir() else "F"
        size = path.stat().st_size if path.is_file() else ""
        print(f"{kind} {rel} {size}".rstrip())
        n += 1
PY
if [ "$minilm_rc" -ne 0 ]; then
  echo "ERROR: MiniLM seed failed — refuse start under HF_HUB_OFFLINE=1" >&2
  exit 1
fi

# Wipe writable graph only when usr-merge was just fixed or docker graph missing.
# (A0ML1-only restarts keep the graph that already has /bin/sh.)
if [ "${USRMERGE_CREATED:-0}" -gt 0 ] || [ ! -d /mnt/stickllm-data/stickllm-docker/overlay2 ]; then
  if [ -d /mnt/stickllm-data/stickllm-docker ]; then
    echo "removing stickllm-docker for clean ensure_seeded (usrmerge_created=${USRMERGE_CREATED})"
    rm -rf /mnt/stickllm-data/stickllm-docker
  fi
else
  echo "keeping stickllm-docker (usr-merge already present; MiniLM-only repair)"
  # Drop a dead container so restart is clean.
  DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
  export DOCKER_HOST
  docker rm -f stickllm-agent-zero 2>/dev/null || true
fi
sync
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "docker_exists="; test -d /mnt/stickllm-data/stickllm-docker && echo yes || echo no

systemctl reset-failed stickllm-agent.service stickllm-dockerd.service 2>/dev/null || true
systemctl start stickllm-agent.service
# :5099 often needs >10s after docker graph attach; retry, do not touch the grant.
# Capture docker logs *during* the wait — after agent deactivates the sock is gone
# (lab 17:51: only "container exited"; post-wait docker logs = daemon missing).
DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
export DOCKER_HOST
ok=0
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16; do
  sleep 5
  code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000)
  echo "a0_http_try${i}=${code}"
  echo "=== mid-wait snap try${i} ==="
  systemctl is-active stickllm-agent.service stickllm-dockerd.service 2>/dev/null || true
  docker inspect -f 'status={{.State.Status}} exit={{.State.ExitCode}} err={{.State.Error}} oom={{.State.OOMKilled}}' \
    stickllm-agent-zero 2>&1 || echo "(no container yet)"
  docker logs --tail 40 stickllm-agent-zero 2>&1 || echo "(no container logs yet)"
  if [ "$code" = "200" ] || [ "$code" = "302" ] || [ "$code" = "401" ]; then
    ok=1
    break
  fi
done
systemctl is-active stickllm-agent.service || true
echo "=== journal (stickllm-agent, last 40) ==="
journalctl -u stickllm-agent -n 40 --no-pager || true
echo "=== docker logs after start (tail 80) ==="
docker logs --tail 80 stickllm-agent-zero 2>&1 || echo "(no container logs yet)"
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
