#Requires -Version 5.1
<#
.SYNOPSIS
  Read-only A0 / reseed diagnostic for stickllm-test@10.0.0.165 (no sudo, no grant).

.DESCRIPTION
  One password prompt, one SSH call (same SSH_ASKPASS pattern as
  a0-break-glass-repair.ps1). Pipes the whole remote dump on stdin via
  `bash -s` — no mux / no second ssh. Prints the dump and writes
  D:\stickllm-build\a0-diag-output.txt.

  Does not redeem break-glass, does not write the stick, does not start services.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\a0-diag-readonly.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Stick = 'stickllm-test@10.0.0.165'
$OutFile = 'D:\stickllm-build\a0-diag-output.txt'

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

Write-Host '=== A0 read-only diagnostic (stickllm-test, no sudo) ==='

$secure = Read-Host -AsSecureString 'stickllm-test SSH password (once)'
if ($null -eq $secure -or $secure.Length -eq 0) {
    Fail 'empty password'
}
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
$askPassFile = Join-Path $env:TEMP ('stick-a0-diag-askpass-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-a0-diag-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
try {
    # askpass helper: echo password file contents (never Write-Host the value)
    Set-Content -LiteralPath $passFile -Value $plain -NoNewline -Encoding Ascii
    $plain = $null
    Set-Content -LiteralPath $askPassFile -Value ('@type "' + $passFile + '"') -Encoding Ascii

    $env:SSH_ASKPASS = $askPassFile
    $env:SSH_ASKPASS_REQUIRE = 'force'
    $env:DISPLAY = '1'
    $sshBase = @(
        '-o', 'PreferredAuthentications=password',
        '-o', 'PubkeyAuthentication=no',
        '-o', 'NumberOfPasswordPrompts=1',
        '-o', 'StrictHostKeyChecking=accept-new',
        '-o', 'ConnectTimeout=20'
    )

    # Single remote script — one password, one ssh.
    $remote = @'
set -u
echo "=== HOST / TIME ==="
hostname
date
whoami
echo "=== SERVICE ==="
systemctl is-active stickllm-agent.service stickllm-dockerd.service 2>&1 || true
systemctl show stickllm-agent.service -p Result -p ExecMainStatus -p ExecMainCode -p NRestarts --no-pager 2>&1 || true
echo "=== DF ==="
df -h /mnt/stickllm-data / /usr 2>&1 || true
echo "=== MOUNT (nodev?) ==="
findmnt -T /mnt/stickllm-data -o TARGET,SOURCE,FSTYPE,OPTIONS 2>&1 || mount | grep stickllm-data || true
OPTS="$(findmnt -T /mnt/stickllm-data -n -o OPTIONS 2>/dev/null || true)"
echo "OPTIONS_RAW=$OPTS"
echo "$OPTS" | tr ',' '\n' | grep -E '^(nodev|nosuid|noexec)$' || echo "(no nodev/nosuid/noexec flag)"
echo "=== AGENT PATCH MARKERS (/usr/local/lib/stickllm_agent.py) ==="
AGENT=/usr/local/lib/stickllm_agent.py
ls -la "$AGENT" 2>&1 || true
echo -n "has_copy_special_file="; grep -c '_copy_special_file' "$AGENT" 2>/dev/null || echo 0
echo -n "has_os_mknod="; grep -c 'os.mknod' "$AGENT" 2>/dev/null || echo 0
echo -n "has_backingFsBlockDev_comment="; grep -c 'backingFsBlockDev' "$AGENT" 2>/dev/null || echo 0
echo -n "has_repair_overlay2_link_farm="; grep -c 'def repair_overlay2_link_farm' "$AGENT" 2>/dev/null || echo 0
echo -n "has_overlay_link_farm_broken="; grep -c 'def overlay_link_farm_broken' "$AGENT" 2>/dev/null || echo 0
echo "=== STAGED HOTFIX? ==="
ls -la /tmp/stickllm-hotfix/usr/local/lib/stickllm_agent.py 2>&1 || echo "(no staged hotfix agent)"
echo "=== SEED / DOCKER GRAPH ==="
echo -n "seed_dir="; test -d /mnt/stickllm-data/stickllm/a0-seed && echo yes || echo no
echo -n "seed_overlay2="; test -d /mnt/stickllm-data/stickllm/a0-seed/overlay2 && echo yes || echo no
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "seed_layer_dirs="; ls -d /mnt/stickllm-data/stickllm/a0-seed/overlay2/*/ 2>/dev/null | grep -v '/l/$' | wc -l
echo -n "seed_link_files="; find /mnt/stickllm-data/stickllm/a0-seed/overlay2 -mindepth 2 -maxdepth 2 -type f -name link 2>/dev/null | wc -l
echo -n "docker_dir="; test -d /mnt/stickllm-data/stickllm-docker && echo yes || echo no
echo -n "docker_overlay2="; test -d /mnt/stickllm-data/stickllm-docker/overlay2 && echo yes || echo no
echo -n "docker_l="; ls /mnt/stickllm-data/stickllm-docker/overlay2/l 2>/dev/null | wc -l
echo -n "docker_layer_dirs="; ls -d /mnt/stickllm-data/stickllm-docker/overlay2/*/ 2>/dev/null | grep -v '/l/$' | wc -l
echo -n "docker_volumes="; test -d /mnt/stickllm-data/stickllm-docker/volumes && echo yes || echo no
echo -n "docker_backingFsBlockDev=";
if [ -e /mnt/stickllm-data/stickllm-docker/volumes/backingFsBlockDev ]; then
  ls -l /mnt/stickllm-data/stickllm-docker/volumes/backingFsBlockDev 2>&1
else
  echo MISSING
fi
echo -n "seed_backingFsBlockDev=";
if [ -e /mnt/stickllm-data/stickllm/a0-seed/volumes/backingFsBlockDev ]; then
  ls -l /mnt/stickllm-data/stickllm/a0-seed/volumes/backingFsBlockDev 2>&1
else
  echo MISSING
fi
echo "broken_graphs:"
ls -d /mnt/stickllm-data/stickllm-docker.broken.* 2>/dev/null | tail -5 || echo "(none)"
echo "=== BIN/SH / usr-merge probe (seed + live graph) ==="
# Lab 17:09: reseed ok mounts=23 docker_l=23 but smoke: exec /bin/sh missing.
# Same class as A0SYM1: symlink-to-dir (e.g. bin -> usr/bin) dropped in layer diffs.
probe_bin_sh() {
  local label="$1" root="$2"
  echo "--- $label root=$root ---"
  if [ ! -d "$root/overlay2" ]; then
    echo "no overlay2 (missing or unreadable)"
    return 0
  fi
  echo -n "diff_bin_symlink_to_dir="; find "$root/overlay2" -mindepth 2 -maxdepth 3 -type l -name bin 2>/dev/null | wc -l
  echo -n "diff_bin_real_dir="; find "$root/overlay2" -mindepth 2 -maxdepth 3 -type d -name bin 2>/dev/null | wc -l
  echo -n "paths_bin_sh="; find "$root/overlay2" -path '*/diff/bin/sh' 2>/dev/null | wc -l
  echo -n "paths_usr_bin_sh="; find "$root/overlay2" -path '*/diff/usr/bin/sh' 2>/dev/null | wc -l
  echo -n "paths_usr_bin_bash="; find "$root/overlay2" -path '*/diff/usr/bin/bash' 2>/dev/null | wc -l
  echo "per-layer (only layers that have bin/ or usr/bin/sh|bash):"
  for d in "$root/overlay2"/*/diff; do
    [ -d "$d" ] || continue
    layer="$(basename "$(dirname "$d")")"
    [ "$layer" = "l" ] && continue
    has=0
    line="  $layer:"
    if [ -L "$d/bin" ]; then
      line="$line bin->$(readlink "$d/bin" 2>/dev/null)"
      has=1
    elif [ -d "$d/bin" ]; then
      line="$line bin=DIR"
      has=1
    elif [ -e "$d/bin" ]; then
      line="$line bin=OTHER:$(ls -ld "$d/bin" 2>/dev/null | awk '{print $1,$3,$4,$5,$9}')"
      has=1
    fi
    if [ -e "$d/bin/sh" ] || [ -L "$d/bin/sh" ]; then
      line="$line bin/sh=$(ls -ld "$d/bin/sh" 2>/dev/null | awk '{print $1,$NF}')"
      [ -L "$d/bin/sh" ] && line="$line sh->$(readlink "$d/bin/sh" 2>/dev/null)"
      has=1
    fi
    if [ -e "$d/usr/bin/sh" ] || [ -L "$d/usr/bin/sh" ]; then
      line="$line usr/bin/sh=$(ls -ld "$d/usr/bin/sh" 2>/dev/null | awk '{print $1,$NF}')"
      [ -L "$d/usr/bin/sh" ] && line="$line usr_sh->$(readlink "$d/usr/bin/sh" 2>/dev/null)"
      has=1
    fi
    if [ -e "$d/usr/bin/bash" ] || [ -L "$d/usr/bin/bash" ]; then
      line="$line usr/bin/bash=yes"
      has=1
    fi
    [ "$has" -eq 1 ] && echo "$line"
  done
}
probe_bin_sh seed /mnt/stickllm-data/stickllm/a0-seed
probe_bin_sh docker /mnt/stickllm-data/stickllm-docker
if [ -d /opt/stickllm/docker/overlay2 ]; then
  probe_bin_sh iso_opt /opt/stickllm/docker
fi
echo "=== docker image inspect (best-effort; needs dockerd) ==="
if command -v docker >/dev/null 2>&1; then
  DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
  export DOCKER_HOST
  docker images 2>&1 | head -n 20 || true
  docker image inspect stickllm/agent-zero:v2.15 --format 'Id={{.Id}} GraphDriver={{.GraphDriver.Name}} Layers={{len .RootFS.Layers}}' 2>&1 || true
  docker image inspect stickllm/agent-zero:v2.15 --format '{{range .RootFS.Layers}}{{.}}{{"\n"}}{{end}}' 2>&1 | head -n 40 || true
  echo "=== docker logs stickllm-agent-zero (tail 120; needs dockerd) ==="
  docker logs --tail 120 stickllm-agent-zero 2>&1 || echo "(no stickllm-agent-zero or dockerd down)"
  echo "=== docker ps -a (agent) ==="
  docker ps -a --filter name=stickllm-agent-zero 2>&1 || true
else
  echo "docker CLI missing"
fi
echo "=== MiniLM / HF cache (A0ML1; read-only) ==="
echo -n "squashfs_minilm="; if [ -d /usr/local/share/stickllm/agent-zero-minilm ]; then
  echo yes
  ls -la /usr/local/share/stickllm/agent-zero-minilm 2>&1 | head -n 12
  test -f /usr/local/share/stickllm/agent-zero-minilm/files/model.safetensors && ls -l /usr/local/share/stickllm/agent-zero-minilm/files/model.safetensors
else
  echo NO
fi
echo -n "iso_bundle_minilm="; ls -d /run/live/medium/stickllm/agent-zero/minilm /lib/live/mount/medium/stickllm/agent-zero/minilm /mnt/stickllm-data/stickllm/agent-zero/minilm 2>/dev/null || echo "(none)"
echo -n "agent_has_a0ml1="; grep -c 'agent-zero-minilm' /usr/local/lib/stickllm_agent.py 2>/dev/null || echo 0
python3 /usr/local/lib/stickllm_agent.py embedding-cached >/dev/null 2>&1
echo "embedding_cached_rc=$?"
# Best-effort list of addon HF/ST caches (vault or ephemeral).
for base in /var/lib/stickllm/vault/addons/agent-zero /run/stickllm/a0-ephemeral; do
  echo "--- cache under $base ---"
  if [ ! -d "$base" ]; then echo "(missing)"; continue; fi
  for sub in cache/hf cache/st state/.cache/huggingface state/.cache/sentence-transformers; do
    p="$base/$sub"
    echo -n "$sub="; if [ -d "$p" ]; then
      echo "yes files=$(find "$p" -type f 2>/dev/null | wc -l) safetensors=$(find "$p" -name 'model.safetensors' 2>/dev/null | wc -l)"
      find "$p" -name 'model.safetensors' -o -name 'minilm.json' -o -path '*/refs/main' 2>/dev/null | head -n 10
    else
      echo missing
    fi
  done
done
echo "=== PYTHON graph-corrupt-reason (read-only) ==="
python3 /usr/local/lib/stickllm_agent.py graph-corrupt-reason 2>&1
echo "graph_corrupt_exit=$?"
echo "=== RESEED JSON / ERR ==="
if [ -f /tmp/stickllm-a0-reseed.json ]; then
  echo "--- /tmp/stickllm-a0-reseed.json ---"
  cat /tmp/stickllm-a0-reseed.json
  echo
else
  echo "(no /tmp/stickllm-a0-reseed.json)"
fi
if [ -f /tmp/stickllm-a0-reseed.err ]; then
  echo "--- /tmp/stickllm-a0-reseed.err ---"
  cat /tmp/stickllm-a0-reseed.err
  echo
else
  echo "(no /tmp/stickllm-a0-reseed.err)"
fi
if [ -f /tmp/stickllm-a0-ensure.json ]; then
  echo "--- /tmp/stickllm-a0-ensure.json ---"
  cat /tmp/stickllm-a0-ensure.json
  echo
fi
echo "=== JOURNAL around reseed (today) ==="
journalctl -u stickllm-agent --since "2026-12-13 16:45:00" --no-pager 2>/dev/null | grep -nE 'reseed|smoke|corrupt|Errno|Error|Traceback|backingFs|mknod|nodev|Deactivated|failed|ensure.seed|overlay2|OSError|A0DEV|installed patched' | head -120
echo "=== JOURNAL full tail (80) ==="
journalctl -u stickllm-agent -n 80 --no-pager 2>/dev/null || true
echo "=== :5099 ==="
curl -sS -o /dev/null -w "http_code=%{http_code}\n" --max-time 3 http://127.0.0.1:5099/ 2>&1 || echo "http_code=000"
echo "=== KIOSK / UI / SEATD (read-only) ==="
systemctl is-active stickllm-kiosk.service stickllm-ui.service seatd.service 2>&1 || true
systemctl show stickllm-kiosk.service -p ActiveState -p SubState -p Result -p NRestarts --no-pager 2>&1 || true
systemctl show stickllm-ui.service -p ActiveState -p SubState -p Result -p NRestarts --no-pager 2>&1 || true
systemctl show seatd.service -p ActiveState -p SubState -p Result --no-pager 2>&1 || true
journalctl -u stickllm-kiosk -u stickllm-ui -u seatd -n 30 --no-pager 2>/dev/null || true
echo DIAG_DONE
'@

    Write-Host "ssh $Stick (one call, bash -s)..."
    # Capture as string lines; 2>&1 merges ssh stderr (auth noise) with dump.
    $out = $remote | & ssh @sshBase $Stick 'bash -s' 2>&1
    $code = $LASTEXITCODE
    $text = ($out | ForEach-Object { "$_" }) -join "`n"
    if (-not $text.EndsWith("`n")) { $text += "`n" }

    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $text -Encoding utf8
    Write-Host $text
    Write-Host ""
    Write-Host "Wrote $OutFile"

    if ($code -ne 0) {
        Fail "ssh failed (exit $code). Wrong password or stick unreachable? See $OutFile"
    }
    if ($text -notmatch 'DIAG_DONE') {
        Fail "remote script did not finish (no DIAG_DONE). See $OutFile"
    }
    Write-Host '=== finished ===' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
    Remove-Item Env:DISPLAY -ErrorAction SilentlyContinue
}
