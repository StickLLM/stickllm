#Requires -Version 5.1
<#
.SYNOPSIS
  Lab-only A0SYM1 break-glass repair for stickllm-test@10.0.0.165 (v0.8.29).

.DESCRIPTION
  Signs a fresh root_shell_boxed grant, copies it (and repair scripts if missing)
  to the stick, redeems with the exact NOPASSWD form
  (sudo -n /usr/local/sbin/stickllm-break-glass redeem …) and feeds the repair
  commands on stdin to the root bash -i, then prints A0 checks.

  You type the stickllm-test SSH password once (Read-Host). The signing seed is
  read from the USB path and never printed.

  Do not run this against release sticks. No rebake / publish / tag.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\a0-break-glass-repair.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Python = 'C:\Python314\python.exe'
$Repo = 'C:\Users\peter\stickllm-v056-wt'
$Signer = Join-Path $Repo 'scripts\sign-break-glass.py'
$Seed = 'G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin'
$GrantOut = 'D:\stickllm-build\grant.json'
$HostRepair = Join-Path $Repo 'out\stick-repair-overlay2-l.sh'
$HostTgz = Join-Path $Repo 'out\a0-overlay2-l-fix.tgz'
$Stick = 'stickllm-test@10.0.0.165'
$StickId = '806d7a7cadc54b56884be6c784e4d24f'
$Version = '0.8.29'

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Assert-Path([string]$Path, [string]$What) {
    if (-not (Test-Path -LiteralPath $Path)) {
        Fail "$What not found: $Path"
    }
}

Write-Host '=== A0SYM1 break-glass repair (lab) ==='

Assert-Path $Python 'Python'
Assert-Path $Signer 'sign-break-glass.py'
Assert-Path $HostRepair 'host repair script (out\stick-repair-overlay2-l.sh)'
Assert-Path $HostTgz 'host overlay2/l tarball (out\a0-overlay2-l-fix.tgz)'
if (-not (Test-Path -LiteralPath 'G:\')) {
    Fail 'USB drive G: is missing. Insert the update-signing USB (or fix the drive letter in this script).'
}
Assert-Path $Seed 'update-signing-seed.bin on USB (G:)'

# Password once — never Write-Host / log the value.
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
$askPassFile = Join-Path $env:TEMP ('stick-bg-askpass-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-bg-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
try {
    # askpass helper: echo password file contents (no echo of value in this script's output)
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

    Write-Host 'Signing fresh break-glass grant...'
    & $Python $Signer `
        --seed-file $Seed `
        --stick-id $StickId `
        --version $Version `
        --build-kind lab `
        --action root_shell_boxed `
        --arg ttl_seconds=300 `
        --ttl 900 `
        --out $GrantOut
    if ($LASTEXITCODE -ne 0) {
        Fail "sign-break-glass.py exited $LASTEXITCODE"
    }
    Assert-Path $GrantOut 'grant.json output'
    Write-Host "Wrote $GrantOut"

    Write-Host 'Checking stick /tmp staged scripts (and uploading if wiped)...'
    $check = & ssh @sshBase $Stick 'echo OK; test -f /tmp/stick-repair-overlay2-l.sh && echo REPAIR_OK || echo REPAIR_MISSING; test -f /tmp/a0-overlay2-l-fix.tgz && echo TGZ_OK || echo TGZ_MISSING'
    if ($LASTEXITCODE -ne 0) {
        Fail "ssh check failed (exit $LASTEXITCODE). Wrong password or stick unreachable?"
    }
    $checkText = ($check | Out-String)
    if ($checkText -notmatch 'OK') {
        Fail "unexpected ssh check output: $checkText"
    }

    Write-Host "scp grant -> ${Stick}:/tmp/grant.json"
    & scp @sshBase $GrantOut "${Stick}:/tmp/grant.json"
    if ($LASTEXITCODE -ne 0) { Fail "scp grant failed ($LASTEXITCODE)" }

    if ($checkText -match 'REPAIR_MISSING') {
        Write-Host 'Uploading /tmp/stick-repair-overlay2-l.sh'
        & scp @sshBase $HostRepair "${Stick}:/tmp/stick-repair-overlay2-l.sh"
        if ($LASTEXITCODE -ne 0) { Fail "scp repair script failed ($LASTEXITCODE)" }
    }
    if ($checkText -match 'TGZ_MISSING') {
        Write-Host 'Uploading /tmp/a0-overlay2-l-fix.tgz'
        & scp @sshBase $HostTgz "${Stick}:/tmp/a0-overlay2-l-fix.tgz"
        if ($LASTEXITCODE -ne 0) { Fail "scp tgz failed ($LASTEXITCODE)" }
    }

    Write-Host 'Redeeming grant (non-interactive: stdin -> root bash -i -> repair)...'
    # sudoers NOPASSWD is ONLY: /usr/local/sbin/stickllm-break-glass (any args).
    # `sudo env VAR=… stickllm-break-glass` does NOT match → "a password is required".
    # env_reset also strips STICKLLM_BREAK_GLASS_SHELL. So feed repair commands on
    # stdin to the interactive bash that root_shell_boxed starts (timeout … bash -i).
    $remote = @'
set -euo pipefail
chmod 755 /tmp/stick-repair-overlay2-l.sh
test -f /tmp/grant.json
test -x /usr/local/sbin/stickllm-break-glass

redeem_log=$(mktemp)
set +e
# Exact allow-listed invoke — do not insert env/wrapper before the binary.
printf '%s\n' \
  'set -e' \
  'bash /tmp/stick-repair-overlay2-l.sh' \
  'exit' \
| sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json \
  >"$redeem_log" 2>&1
rc=$?
set -e
cat "$redeem_log"
if grep -q 'a password is required' "$redeem_log"; then
  echo "ERROR: sudo asked for a password — invoke must be exactly:" >&2
  echo "  sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json" >&2
  echo "Do not wrap with 'sudo env …' or a different path (NOPASSWD will not match)." >&2
  rm -f "$redeem_log" /tmp/grant.json
  exit 1
fi
if grep -qiE 'expired|ttl|invalid|reject|BreakGlass|nonce' "$redeem_log" && [ "$rc" -ne 0 ]; then
  echo "ERROR: grant rejected (expired/invalid?). Re-run this script to mint a fresh grant." >&2
  rm -f "$redeem_log" /tmp/grant.json
  exit 1
fi
if [ "$rc" -ne 0 ]; then
  echo "ERROR: break-glass redeem/repair failed (exit $rc). See log above." >&2
  rm -f "$redeem_log" /tmp/grant.json
  exit 1
fi
rm -f "$redeem_log"

echo "=== verify ==="
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "docker_l="; ls /mnt/stickllm-data/stickllm-docker/overlay2/l 2>/dev/null | wc -l
systemctl is-active stickllm-agent.service stickllm-dockerd.service 2>/dev/null || true
curl -sS -o /dev/null -w "a0_http=%{http_code}\n" --max-time 10 http://127.0.0.1:5099/ || echo "a0_http=fail"
journalctl -u stickllm-agent -n 15 --no-pager 2>/dev/null | tail -20 || true
rm -f /tmp/grant.json
echo DONE
'@

    $remoteOut = $remote | & ssh @sshBase $Stick 'bash -s' 2>&1
    $remoteOut | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) {
        $joined = ($remoteOut | Out-String)
        if ($joined -match 'a password is required') {
            Fail @"
sudo asked for a password — the remote command did not match NOPASSWD.
Allowed form only: sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json
(Do not use 'sudo env …' or another path.) Re-run this script after the fix.
"@
        }
        if ($joined -match '(?i)expired|ttl|invalid|reject') {
            Fail 'grant rejected (often TTL). This script re-signs every run — just re-run it promptly after the password prompt.'
        }
        Fail "remote redeem/repair failed (exit $LASTEXITCODE)"
    }
    Write-Host '=== finished ===' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
}
