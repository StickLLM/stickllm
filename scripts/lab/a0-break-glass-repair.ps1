#Requires -Version 5.1
<#
.SYNOPSIS
  Lab break-glass: recover kiosk, then A0SYM1/A0DEV2/A0BIN1/A0ML1 repair.

.DESCRIPTION
  One password prompt. Signs a fresh root_shell_boxed grant, uploads repair +
  patched stickllm_agent.py / stickllm-agent + verified MiniLM bundle (from
  D:\stickllm-build\outs\v0.8.29\cache\minilm), redeems with exact NOPASSWD
  form, and runs stick-repair-overlay2-l.sh as root which:
    1) kiosk/ui/seatd status + restart
    2) usr-merge bin repair, install patches, install MiniLM to Data + seed
       HF cache, start stickllm-agent, wait for :5099
  Writes D:\stickllm-build\a0-repair-output.txt. Seed is never printed.
  Lab sticks only. No rebake / publish / tag.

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
$HostRepair = Join-Path $Repo 'scripts\lab\stick-repair-overlay2-l.sh'
$HostTgz = Join-Path $Repo 'out\a0-overlay2-l-fix.tgz'
$MinilmCache = 'D:\stickllm-build\outs\v0.8.29\cache\minilm'
$MinilmBundle = 'D:\stickllm-build\minilm-bundle'
$OutFile = 'D:\stickllm-build\a0-repair-output.txt'
$Stick = 'stickllm-test@10.0.0.165'
$StickId = '806d7a7cadc54b56884be6c784e4d24f'
$Version = '0.8.29'
# Pinned MiniLM weights (scripts/lib/minilm_bundle.py PINNED).
$MinilmSha = '53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db'
$MinilmSize = 90868376

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Assert-Path([string]$Path, [string]$What) {
    if (-not (Test-Path -LiteralPath $Path)) {
        Fail "$What not found: $Path"
    }
}

function ConvertTo-UnixLf([string]$Text) {
    # PowerShell here-strings are CRLF on Windows; bash -s / remote scripts need LF only.
    $lf = ($Text -replace "`r`n", "`n") -replace "`r", "`n"
    if (-not $lf.EndsWith("`n")) { $lf += "`n" }
    return $lf
}

function Write-UnixScriptFile([string]$Path, [string]$Text) {
    $lf = ConvertTo-UnixLf $Text
    $utf8 = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($Path, $lf, $utf8)
}

function Invoke-RemoteBashS {
    <#
      Feed a remote script on stdin via `ssh … bash -s`.
      Writes LF-only bytes to ssh stdin (BaseStream) — never pass multi-line
      as an ssh -c argument (PS quoting/CRLF breaks $(…) and parentheses).
    #>
    param(
        [Parameter(Mandatory = $true)][string[]]$SshArgs,
        [Parameter(Mandatory = $true)][string]$StickHost,
        [Parameter(Mandatory = $true)][string]$ScriptText
    )
    $tmp = Join-Path $env:TEMP ('stick-bash-s-{0}.sh' -f [guid]::NewGuid().ToString('N'))
    try {
        Write-UnixScriptFile $tmp $ScriptText
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = 'ssh'
        # Build argv: ssh [opts…] host bash -s
        $argList = New-Object System.Collections.Generic.List[string]
        foreach ($a in $SshArgs) { [void]$argList.Add([string]$a) }
        [void]$argList.Add($StickHost)
        [void]$argList.Add('bash')
        [void]$argList.Add('-s')
        # ProcessStartInfo.Arguments: quote each token that has spaces
        $psi.Arguments = ($argList | ForEach-Object {
            if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
        }) -join ' '
        $psi.UseShellExecute = $false
        $psi.RedirectStandardInput = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.CreateNoWindow = $true
        $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
        $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
        foreach ($key in @('SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE', 'DISPLAY', 'PATH', 'SystemRoot', 'USERPROFILE', 'HOME')) {
            $val = [Environment]::GetEnvironmentVariable($key)
            if (-not [string]::IsNullOrEmpty($val)) {
                $psi.EnvironmentVariables[$key] = $val
            }
        }
        $p = New-Object System.Diagnostics.Process
        $p.StartInfo = $psi
        [void]$p.Start()
        $bytes = [System.IO.File]::ReadAllBytes($tmp)
        $p.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
        $p.StandardInput.BaseStream.Flush()
        $p.StandardInput.Close()
        $stdout = $p.StandardOutput.ReadToEnd()
        $stderr = $p.StandardError.ReadToEnd()
        $p.WaitForExit()
        $combined = $stdout
        if (-not [string]::IsNullOrEmpty($stderr)) {
            if ([string]::IsNullOrEmpty($combined)) { $combined = $stderr }
            else { $combined = $combined.TrimEnd() + "`n" + $stderr }
        }
        return @{ ExitCode = $p.ExitCode; Output = $combined }
    }
    finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

Write-Host '=== A0SYM1 break-glass repair (lab) ==='

Assert-Path $Python 'Python'
Assert-Path $Signer 'sign-break-glass.py'
Assert-Path $HostRepair 'host repair script (scripts\lab\stick-repair-overlay2-l.sh)'
# Optional fallback tarball (link-file rebuild does not need it).
if (-not (Test-Path -LiteralPath $HostTgz)) {
    Write-Host "note: optional $HostTgz missing — repair uses layer link files only"
}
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

    # Always refresh the repair script (and optional tgz) so stick has the latest.
    Write-Host 'Uploading /tmp/stick-repair-overlay2-l.sh'
    & scp @sshBase $HostRepair "${Stick}:/tmp/stick-repair-overlay2-l.sh"
    if ($LASTEXITCODE -ne 0) { Fail "scp repair script failed ($LASTEXITCODE)" }
    if (Test-Path -LiteralPath $HostTgz) {
        Write-Host 'Uploading /tmp/a0-overlay2-l-fix.tgz'
        & scp @sshBase $HostTgz "${Stick}:/tmp/a0-overlay2-l-fix.tgz"
        if ($LASTEXITCODE -ne 0) { Fail "scp tgz failed ($LASTEXITCODE)" }
    }

    # Stage patched agent + wrapper so the repair script can install under root.
    $hostAgent = Join-Path $Repo 'overlay\usr\local\lib\stickllm_agent.py'
    $hostAgentSh = Join-Path $Repo 'overlay\usr\local\bin\stickllm-agent'
    Assert-Path $hostAgent 'stickllm_agent.py'
    Assert-Path $hostAgentSh 'stickllm-agent'
    Write-Host 'Uploading patched stickllm_agent.py + stickllm-agent for root install...'
    & ssh @sshBase $Stick 'mkdir -p /tmp/stickllm-hotfix/usr/local/lib /tmp/stickllm-hotfix/usr/local/bin'
    & scp @sshBase $hostAgent "${Stick}:/tmp/stickllm-hotfix/usr/local/lib/stickllm_agent.py"
    if ($LASTEXITCODE -ne 0) { Fail "scp stickllm_agent.py failed ($LASTEXITCODE)" }
    & scp @sshBase $hostAgentSh "${Stick}:/tmp/stickllm-hotfix/usr/local/bin/stickllm-agent"
    if ($LASTEXITCODE -ne 0) { Fail "scp stickllm-agent failed ($LASTEXITCODE)" }

    # A0ML1: pack+verify MiniLM from bake cache (no HF download if cache good), scp to stick.
    Write-Host 'Packing/verifying MiniLM bundle from bake cache (sha256 pin)...'
    Assert-Path $MinilmCache 'v0.8.29 MiniLM bake cache'
    $packScript = Join-Path $Repo 'scripts\lib\minilm_bundle.py'
    Assert-Path $packScript 'minilm_bundle.py'
    if (Test-Path -LiteralPath $MinilmBundle) {
        Remove-Item -LiteralPath $MinilmBundle -Recurse -Force
    }
    & $Python $packScript pack $MinilmCache $MinilmBundle
    if ($LASTEXITCODE -ne 0) { Fail "minilm_bundle.py pack failed ($LASTEXITCODE)" }
    $weights = Join-Path $MinilmBundle 'files\model.safetensors'
    Assert-Path $weights 'packed model.safetensors'
    $fi = Get-Item -LiteralPath $weights
    if ($fi.Length -ne $MinilmSize) {
        Fail "MiniLM size $($fi.Length) != pinned $MinilmSize"
    }
    $hash = (Get-FileHash -LiteralPath $weights -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $MinilmSha) {
        Fail "MiniLM sha256 $hash != pinned $MinilmSha"
    }
    Write-Host "MiniLM OK size=$MinilmSize sha256=$MinilmSha"
    # Never pipe binary through PowerShell — PS re-encodes native stdout as text
    # and corrupts tar ("Skipping to next header"). Same pattern as grant scp:
    # write a local .tar, scp the file, extract on the stick, then sha256-verify.
    $minilmTar = 'D:\stickllm-build\minilm-bundle.tar'
    if (Test-Path -LiteralPath $minilmTar) {
        Remove-Item -LiteralPath $minilmTar -Force
    }
    Write-Host "Creating $minilmTar (local tar; no PS pipe)..."
    & tar -cf $minilmTar -C $MinilmBundle .
    if ($LASTEXITCODE -ne 0) { Fail "local MiniLM tar create failed ($LASTEXITCODE)" }
    Assert-Path $minilmTar 'minilm-bundle.tar'
    Write-Host 'Uploading MiniLM via scp (binary-safe) -> /tmp/stickllm-hotfix/minilm-bundle.tar'
    & ssh @sshBase $Stick 'rm -rf /tmp/stickllm-hotfix/minilm /tmp/stickllm-hotfix/minilm-bundle.tar; mkdir -p /tmp/stickllm-hotfix'
    if ($LASTEXITCODE -ne 0) { Fail "mkdir remote hotfix failed ($LASTEXITCODE)" }
    & scp @sshBase $minilmTar "${Stick}:/tmp/stickllm-hotfix/minilm-bundle.tar"
    if ($LASTEXITCODE -ne 0) { Fail "scp MiniLM tar failed ($LASTEXITCODE)" }
    Write-Host 'Extracting + sha256-verifying MiniLM on stick...'
    # Never pass multi-line as ssh -c (PS quoting/CRLF breaks parentheses).
    # LF-only stdin via bash -s. Backticks instead of $(…) for dash-safe parsing.
    $remoteMinilm = @'
set -euo pipefail
mkdir -p /tmp/stickllm-hotfix/minilm
tar xf /tmp/stickllm-hotfix/minilm-bundle.tar -C /tmp/stickllm-hotfix/minilm
test -f /tmp/stickllm-hotfix/minilm/files/model.safetensors
test -f /tmp/stickllm-hotfix/minilm/minilm.json
want='__MINILM_SHA__'
want_sz='__MINILM_SIZE__'
got=`sha256sum /tmp/stickllm-hotfix/minilm/files/model.safetensors | cut -d' ' -f1`
sz=`stat -c%s /tmp/stickllm-hotfix/minilm/files/model.safetensors`
echo "remote_minilm_sha=$got size=$sz"
if [ "$got" != "$want" ]; then
  echo "ERROR: MiniLM sha256 mismatch on stick (got=$got want=$want) — upload corrupted; abort" >&2
  exit 2
fi
if [ "$sz" != "$want_sz" ]; then
  echo "ERROR: MiniLM size mismatch on stick (got=$sz want=$want_sz)" >&2
  exit 2
fi
ls -l /tmp/stickllm-hotfix/minilm/files/model.safetensors
rm -f /tmp/stickllm-hotfix/minilm-bundle.tar
echo MINILM_STAGED_OK
'@
    $remoteMinilm = $remoteMinilm.Replace('__MINILM_SHA__', $MinilmSha).Replace('__MINILM_SIZE__', [string]$MinilmSize)
    $minilmRes = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteMinilm
    Write-Host $minilmRes.Output.Trim()
    if ($minilmRes.ExitCode -ne 0) {
        Fail "staged MiniLM extract/sha256 failed ($($minilmRes.ExitCode)): $($minilmRes.Output)"
    }
    if ($minilmRes.Output -notmatch 'MINILM_STAGED_OK') {
        Fail "staged MiniLM missing OK marker: $($minilmRes.Output)"
    }

    Write-Host 'Redeeming grant (repair only; verify is separate — grant is single-use)...'
    # sudoers NOPASSWD is ONLY: /usr/local/sbin/stickllm-break-glass (any args).
    # Feed repair on stdin to root bash -i. Do NOT redeem again during verify.
    $remoteRedeem = @'
set -euo pipefail
chmod 755 /tmp/stick-repair-overlay2-l.sh
test -f /tmp/grant.json
test -x /usr/local/sbin/stickllm-break-glass
redeem_log=`mktemp`
set +e
printf '%s\n' \
  'set -e' \
  'bash /tmp/stick-repair-overlay2-l.sh' \
  'exit' \
| sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json \
  >"$redeem_log" 2>&1
rc=$?
set -e
cat "$redeem_log"
rm -f /tmp/grant.json
if grep -q 'a password is required' "$redeem_log"; then
  echo "ERROR: sudo asked for a password — use exact:" >&2
  echo "  sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json" >&2
  rm -f "$redeem_log"; exit 1
fi
if grep -qiE 'expired|ttl|invalid|reject|BreakGlass|nonce already' "$redeem_log" && [ "$rc" -ne 0 ]; then
  echo "ERROR: grant rejected. Re-run this script for a fresh grant." >&2
  rm -f "$redeem_log"; exit 1
fi
if [ "$rc" -ne 0 ]; then
  echo "ERROR: redeem/repair failed (exit $rc)." >&2
  rm -f "$redeem_log"; exit 1
fi
rm -f "$redeem_log"
echo REDEEM_OK
'@

    $redeemRes = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteRedeem
    Write-Host $redeemRes.Output.TrimEnd()
    if ($redeemRes.ExitCode -ne 0) {
        $joined = $redeemRes.Output
        if ($joined -match 'a password is required') {
            Fail 'sudo NOPASSWD mismatch — must be exactly sudo -n /usr/local/sbin/stickllm-break-glass redeem …'
        }
        if ($joined -match '(?i)expired|ttl|invalid|reject|nonce') {
            Fail 'grant rejected (TTL/nonce). Re-run this script to mint a fresh grant.'
        }
        Fail "remote redeem/repair failed (exit $($redeemRes.ExitCode))"
    }
    $redeemOut = $redeemRes.Output -split "`n"

    Write-Host 'Verify (no grant / no redeem — stickllm-test only)...'
    $remoteVerify = @'
set -u
echo "=== verify (no redeem) ==="
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "docker_l="; ls /mnt/stickllm-data/stickllm-docker/overlay2/l 2>/dev/null | wc -l
echo "=== BIN/SH / usr-merge probe (A0BIN1) ==="
probe_bin_sh() {
  local label="$1" root="$2"
  echo "--- $label root=$root ---"
  if [ ! -d "$root/overlay2" ]; then echo "no overlay2"; return 0; fi
  echo -n "diff_bin_symlink_to_dir="; find "$root/overlay2" -mindepth 2 -maxdepth 3 -type l -name bin 2>/dev/null | wc -l
  echo -n "diff_bin_real_dir="; find "$root/overlay2" -mindepth 2 -maxdepth 3 -type d -name bin 2>/dev/null | wc -l
  echo -n "paths_bin_sh="; find "$root/overlay2" -path '*/diff/bin/sh' 2>/dev/null | wc -l
  echo -n "paths_usr_bin_sh="; find "$root/overlay2" -path '*/diff/usr/bin/sh' 2>/dev/null | wc -l
  echo -n "paths_usr_bin_bash="; find "$root/overlay2" -path '*/diff/usr/bin/bash' 2>/dev/null | wc -l
  for d in "$root/overlay2"/*/diff; do
    [ -d "$d" ] || continue
    layer="$(basename "$(dirname "$d")")"
    [ "$layer" = "l" ] && continue
    line=""
    [ -L "$d/bin" ] && line="$line bin->$(readlink "$d/bin" 2>/dev/null)"
    [ -d "$d/bin" ] && [ ! -L "$d/bin" ] && line="$line bin=DIR"
    if [ -e "$d/bin/sh" ] || [ -L "$d/bin/sh" ]; then
      line="$line bin/sh=$(ls -ld "$d/bin/sh" 2>/dev/null | awk '{print $1,$NF}')"
      [ -L "$d/bin/sh" ] && line="$line sh->$(readlink "$d/bin/sh" 2>/dev/null)"
    fi
    if [ -e "$d/usr/bin/sh" ] || [ -L "$d/usr/bin/sh" ]; then
      line="$line usr/bin/sh=$(ls -ld "$d/usr/bin/sh" 2>/dev/null | awk '{print $1,$NF}')"
    fi
    if [ -e "$d/usr/bin/bash" ] || [ -L "$d/usr/bin/bash" ]; then
      line="$line usr/bin/bash=yes"
    fi
    [ -n "$line" ] && echo "  $layer:$line"
  done
}
probe_bin_sh seed /mnt/stickllm-data/stickllm/a0-seed
probe_bin_sh docker /mnt/stickllm-data/stickllm-docker
systemctl is-active stickllm-agent.service stickllm-dockerd.service 2>/dev/null || true
ok=0
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000)
  echo "a0_http_try${i}=${code}"
  case "$code" in 200|302|401) ok=1; break ;; esac
  sleep 5
done
if [ "$ok" -eq 1 ]; then echo "a0_http=ok"; else echo "a0_http=fail"; fi
echo "=== embedding-cached ==="
python3 /usr/local/lib/stickllm_agent.py embedding-cached >/dev/null 2>&1
echo "embedding_cached_rc=$?"
echo -n "data_minilm="; test -f /mnt/stickllm-data/stickllm/agent-zero/minilm/files/model.safetensors && echo yes || echo NO
echo "=== docker logs stickllm-agent-zero (tail 80) ==="
DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
export DOCKER_HOST
docker logs --tail 80 stickllm-agent-zero 2>&1 || echo "(no container logs)"
journalctl -u stickllm-agent -n 30 --no-pager 2>/dev/null | tail -35 || true
echo VERIFY_DONE
'@
    $verifyRes = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteVerify
    Write-Host $verifyRes.Output.TrimEnd()
    $verifyOut = $verifyRes.Output -split "`n"
    $logText = "=== REDEEM ===`n" + (($redeemOut | ForEach-Object { "$_" }) -join "`n") + "`n=== VERIFY ===`n" + $verifyRes.Output + "`n"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $logText -Encoding utf8
    Write-Host "Wrote $OutFile"
    if ($verifyRes.ExitCode -ne 0) {
        Write-Host "WARNING: verify remote exit $($verifyRes.ExitCode)" -ForegroundColor Yellow
    }
    if ($verifyRes.Output -notmatch 'a0_http=ok') {
        Write-Host 'WARNING: :5099 not up after retries — see journal / docker logs above.' -ForegroundColor Yellow
        exit 2
    }
    Write-Host '=== finished ===' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
}
