#Requires -Version 5.1
<#
.SYNOPSIS
  Lab: start Agent Zero after free space recovered (no model deletes).

.DESCRIPTION
  One password. Signs a short root_shell_boxed grant, starts dockerd +
  stickllm-agent, prints Data free space and polls :5099.
  Does NOT delete models, vault, chats, or qwengine downloads.
  Earlier A0 repair (MiniLM / overlays) must already be applied.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\a0-start-only.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Python = 'C:\Python314\python.exe'
$Repo = 'C:\Users\peter\stickllm-v056-wt'
$Signer = Join-Path $Repo 'scripts\sign-break-glass.py'
$Seed = 'G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin'
$GrantOut = 'D:\stickllm-build\grant-a0-start.json'
$OutFile = 'D:\stickllm-build\a0-start-output.txt'
$Stick = 'stickllm-test@10.0.0.165'
$StickId = '806d7a7cadc54b56884be6c784e4d24f'
$Version = '0.8.29'

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function ConvertTo-UnixLf([string]$Text) {
    $lf = ($Text -replace "`r`n", "`n") -replace "`r", "`n"
    if (-not $lf.EndsWith("`n")) { $lf += "`n" }
    return $lf
}

function Write-UnixScriptFile([string]$Path, [string]$Text) {
    $utf8 = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($Path, (ConvertTo-UnixLf $Text), $utf8)
}

function Invoke-RemoteBashS {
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
        $argList = New-Object System.Collections.Generic.List[string]
        foreach ($a in $SshArgs) { [void]$argList.Add([string]$a) }
        [void]$argList.Add($StickHost)
        [void]$argList.Add('bash')
        [void]$argList.Add('-s')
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
            if (-not [string]::IsNullOrEmpty($val)) { $psi.EnvironmentVariables[$key] = $val }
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

Write-Host '=== A0 start-only (lab) ==='
if (-not (Test-Path -LiteralPath $Python)) { Fail "Python missing: $Python" }
if (-not (Test-Path -LiteralPath $Signer)) { Fail "signer missing: $Signer" }
if (-not (Test-Path -LiteralPath 'G:\')) { Fail 'USB G: missing (update-signing seed)' }
if (-not (Test-Path -LiteralPath $Seed)) { Fail "seed missing: $Seed" }

$secure = Read-Host -AsSecureString 'stickllm-test SSH password (once)'
if ($null -eq $secure -or $secure.Length -eq 0) { Fail 'empty password' }
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
$askPassFile = Join-Path $env:TEMP ('stick-a0-start-ask-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-a0-start-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
try {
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

    Write-Host 'Signing start grant...'
    & $Python $Signer `
        --seed-file $Seed `
        --stick-id $StickId `
        --version $Version `
        --build-kind lab `
        --action root_shell_boxed `
        --arg ttl_seconds=180 `
        --ttl 400 `
        --out $GrantOut
    if ($LASTEXITCODE -ne 0) { Fail "sign-break-glass.py exited $LASTEXITCODE" }

    Write-Host "scp grant -> ${Stick}:/tmp/grant.json"
    & scp @sshBase $GrantOut "${Stick}:/tmp/grant.json"
    if ($LASTEXITCODE -ne 0) { Fail "scp grant failed ($LASTEXITCODE)" }

    # Root start script (scp + redeem) — no model deletes.
    $startSh = @'
#!/bin/bash
set -euo pipefail
echo "=== BEFORE ==="
df -h /mnt/stickllm-data
avail_b=`df -B1 --output=avail /mnt/stickllm-data | tail -1 | tr -d ' '`
echo "data_avail_bytes=$avail_b"
need=$((8 * 1024 * 1024 * 1024))
if [ -n "$avail_b" ] && [ "$avail_b" -lt "$need" ]; then
  echo "ERROR: Data free below 8 GiB (have $avail_b bytes). Pause large model downloads on DATA, or Models > Change to host SSD, then re-run." >&2
  exit 2
fi
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "docker_l="; ls /mnt/stickllm-data/stickllm-docker/overlay2/l 2>/dev/null | wc -l
# Disposable stubs only (not models/vault/chats/qwengine).
for d in /mnt/stickllm-data/stickllm-docker.broken.*; do
  if [ -e "$d" ]; then
    echo "removing disposable $d"
    du -xsh "$d" || true
    rm -rf "$d"
  fi
done
rm -rf /tmp/stickllm-hotfix /tmp/grant.json.old 2>/dev/null || true
systemctl reset-failed stickllm-dockerd.service stickllm-agent.service 2>/dev/null || true
systemctl start stickllm-dockerd.service
systemctl start stickllm-agent.service
echo "=== AFTER start ==="
systemctl is-active stickllm-dockerd.service stickllm-agent.service || true
df -h /mnt/stickllm-data
ok=0
i=1
while [ "$i" -le 24 ]; do
  code=`curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000`
  echo "a0_http_try${i}=$code"
  case "$code" in 200|302|401) ok=1; break ;; esac
  sleep 5
  i=$((i + 1))
done
if [ "$ok" -eq 1 ]; then
  echo "a0_http=ok"
  echo START_OK
  exit 0
fi
echo "a0_http=fail"
journalctl -u stickllm-agent -n 40 --no-pager 2>/dev/null | tail -40 || true
exit 3
'@
    $startPath = 'D:\stickllm-build\a0-start-only-remote.sh'
    Write-UnixScriptFile $startPath $startSh
    & 'C:\Program Files\Git\bin\bash.exe' -n $startPath
    if ($LASTEXITCODE -ne 0) { Fail "bash -n failed on remote start script" }
    & scp @sshBase $startPath "${Stick}:/tmp/a0-start-only-remote.sh"
    if ($LASTEXITCODE -ne 0) { Fail "scp start script failed ($LASTEXITCODE)" }

    $remoteRedeem = @'
set -euo pipefail
chmod 755 /tmp/a0-start-only-remote.sh
test -f /tmp/grant.json
redeem_log=`mktemp`
set +e
printf '%s\n' \
  'set -e' \
  'bash /tmp/a0-start-only-remote.sh' \
  'exit' \
| sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json \
  >"$redeem_log" 2>&1
rc=$?
set -e
cat "$redeem_log"
rm -f /tmp/grant.json
if grep -q 'a password is required' "$redeem_log"; then
  echo "ERROR: sudo asked for a password" >&2
  rm -f "$redeem_log"; exit 1
fi
rm -f "$redeem_log"
exit $rc
'@

    Write-Host 'Redeeming + starting A0...'
    $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteRedeem
    Write-Host $res.Output.TrimEnd()
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $res.Output -Encoding utf8
    Write-Host "Wrote $OutFile"
    if ($res.ExitCode -ne 0 -or $res.Output -notmatch 'START_OK') {
        Fail "A0 start failed (exit $($res.ExitCode)). See $OutFile"
    }
    Write-Host '=== finished — A0 :5099 up ===' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
    Remove-Item Env:DISPLAY -ErrorAction SilentlyContinue
}
