#Requires -Version 5.1
<#
.SYNOPSIS
  LAB-ONLY workaround: pin Models download root to a host mount (not product UI).

.DESCRIPTION
  *** LAB ONLY — not the product path. *** Product downloads Qwen weights from
  the Models page after Change… (items 51/53 / ISS-347). This script is a
  break-glass pin for Nink's lab stick when the flashed UI still lacks that
  flow: one password, signs root_shell_boxed, pins
  /run/stickllm/models-dir.json to the /mnt/stickllm-host/* mount with the most
  free space. Does not delete Qwen files. No rebake. Do not document as the
  preferred end-user path.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\qw-models-root-ssd.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Python = 'C:\Python314\python.exe'
$Repo = 'C:\Users\peter\stickllm-v056-wt'
$Signer = Join-Path $Repo 'scripts\sign-break-glass.py'
$Seed = 'G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin'
$GrantOut = 'D:\stickllm-build\grant-qw-models-root.json'
$OutFile = 'D:\stickllm-build\qw-models-root-output.txt'
$RemoteSh = 'D:\stickllm-build\qw-models-root-remote.sh'
$Stick = 'stickllm-test@10.0.0.165'
$StickId = '806d7a7cadc54b56884be6c784e4d24f'
$Version = '0.8.29'

function Fail {
    param(
        [Parameter(Mandatory = $true)][string]$Step,
        [Parameter(Mandatory = $true)][string]$Message,
        [int]$ExitCode = 1,
        [string]$Detail = '',
        [string]$Hint = ''
    )
    $lines = New-Object System.Collections.Generic.List[string]
    [void]$lines.Add("STEP_FAILED=$Step")
    [void]$lines.Add("rc=$ExitCode")
    [void]$lines.Add("ERROR: $Message")
    if (-not [string]::IsNullOrWhiteSpace($Detail)) {
        [void]$lines.Add('--- detail (no secrets) ---')
        foreach ($ln in ($Detail -split "`r?`n")) {
            if ($ln -match '(?i)password|passphrase|askpass') { continue }
            [void]$lines.Add($ln)
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($Hint)) {
        [void]$lines.Add("HINT: $Hint")
    }
    $text = ($lines -join "`n") + "`n"
    Write-Host $text.TrimEnd() -ForegroundColor Red
    try {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
        Set-Content -LiteralPath $OutFile -Value $text -Encoding utf8
    } catch { }
    exit 1
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FileName,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [string]$StepName = 'native'
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FileName
    $psi.Arguments = ($Arguments | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }) -join ' '
    $psi.UseShellExecute = $false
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
    $stdout = $p.StandardOutput.ReadToEnd()
    $stderr = $p.StandardError.ReadToEnd()
    $p.WaitForExit()
    $combined = $stdout
    if (-not [string]::IsNullOrEmpty($stderr)) {
        if ([string]::IsNullOrEmpty($combined)) { $combined = $stderr }
        else { $combined = $combined.TrimEnd() + "`n" + $stderr }
    }
    return @{ ExitCode = $p.ExitCode; Output = $combined; Step = $StepName }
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

Write-Host '=== LAB-ONLY QWDEST1 workaround: pin Models root (not product UI) ==='
if (-not (Test-Path -LiteralPath $Python)) {
    Fail -Step 'preflight_python' -Message "Python missing: $Python"
}
if (-not (Test-Path -LiteralPath $Signer)) {
    Fail -Step 'preflight_signer' -Message "signer missing: $Signer"
}
if (-not (Test-Path -LiteralPath $Seed)) {
    Fail -Step 'preflight_seed_file' -Message "seed missing: $Seed" `
        -Hint 'Insert update-signing USB as G:.'
}

$secure = Read-Host -AsSecureString 'stickllm-test SSH password (once)'
if ($null -eq $secure -or $secure.Length -eq 0) {
    Fail -Step 'preflight_password' -Message 'empty password'
}
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
$askPassFile = Join-Path $env:TEMP ('stick-qwdest-ask-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-qwdest-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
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

    Write-Host 'Signing grant...'
    $sign = Invoke-Native -FileName $Python -StepName 'sign_grant' -Arguments @(
        $Signer,
        '--seed-file', $Seed,
        '--stick-id', $StickId,
        '--version', $Version,
        '--build-kind', 'lab',
        '--action', 'root_shell_boxed',
        '--arg', 'ttl_seconds=300',
        '--ttl', '500',
        '--out', $GrantOut
    )
    if ($sign.ExitCode -ne 0) {
        Fail -Step 'sign_grant' -Message "signer exited $($sign.ExitCode)" -ExitCode $sign.ExitCode -Detail $sign.Output
    }

    Write-Host "scp grant -> ${Stick}:/tmp/grant.json"
    $scpGrant = Invoke-Native -FileName 'scp' -StepName 'scp_grant' -Arguments ($sshBase + @($GrantOut, "${Stick}:/tmp/grant.json"))
    if ($scpGrant.ExitCode -ne 0) {
        Fail -Step 'scp_grant' -Message "scp grant failed (rc=$($scpGrant.ExitCode))" -ExitCode $scpGrant.ExitCode -Detail $scpGrant.Output
    }

    $remoteBody = @'
#!/bin/bash
set -euo pipefail
echo "=== BEFORE ==="
date -R
echo -n "preferred_before="
if [ -f /run/stickllm/models-dir.json ]; then
  python3 -c 'import json; print(json.load(open("/run/stickllm/models-dir.json")).get("path","?"))'
else
  echo "(none)"
fi
echo "=== df ==="
df -h /mnt/stickllm-data 2>/dev/null || true
df -h /mnt/stickllm-host/* 2>/dev/null | head -n 40 || true
echo "=== pick host SSD ==="
python3 - <<'PY'
import json, os, time
from pathlib import Path

host = Path("/mnt/stickllm-host")
mnt_data = Path("/mnt/stickllm-data")
best = None
best_free = -1
if host.is_dir():
    for ent in sorted(host.iterdir()):
        if not ent.is_dir():
            continue
        try:
            st = os.statvfs(str(ent))
            free = int(st.f_bavail) * int(st.f_frsize)
        except OSError:
            continue
        if free > best_free:
            best_free = free
            best = ent
if best is None:
    print("ERROR: no /mnt/stickllm-host/* mount with free space")
    raise SystemExit(2)
models = best / "models"
models.mkdir(parents=True, exist_ok=True)
run = Path("/run/stickllm")
run.mkdir(parents=True, exist_ok=True)
doc = {
    "ok": True,
    "path": str(models),
    "role": "data_location",
    "updated": int(time.time()),
    "free_bytes": best_free,
    "free_gb": round(best_free / (1024**3), 2),
    "note": "QWDEST1 lab pin: host SSD models root",
}
(run / "models-dir.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
print(f"models_root={models}")
print(f"host_free_gb={round(best_free / (1024**3), 2)}")
try:
    st = os.statvfs(str(mnt_data))
    data_free = int(st.f_bavail) * int(st.f_frsize)
    print(f"data_free_gb={round(data_free / (1024**3), 2)}")
except OSError:
    print("data_free_gb=?")
print("PIN_OK")
PY
echo "=== AFTER ==="
cat /run/stickllm/models-dir.json
echo DONE
'@
    Write-UnixScriptFile $RemoteSh $remoteBody
    $bashN = Invoke-Native -FileName 'C:\Program Files\Git\bin\bash.exe' -StepName 'bash_n' -Arguments @('-n', $RemoteSh)
    if ($bashN.ExitCode -ne 0) {
        Fail -Step 'bash_n' -Message 'bash -n failed on remote script' -ExitCode $bashN.ExitCode -Detail $bashN.Output
    }
    $scpRemote = Invoke-Native -FileName 'scp' -StepName 'scp_remote_sh' -Arguments ($sshBase + @($RemoteSh, "${Stick}:/tmp/qw-models-root-remote.sh"))
    if ($scpRemote.ExitCode -ne 0) {
        Fail -Step 'scp_remote_sh' -Message "scp remote script failed (rc=$($scpRemote.ExitCode))" -ExitCode $scpRemote.ExitCode -Detail $scpRemote.Output
    }

    $remoteRedeem = @'
set -euo pipefail
echo "STEP=redeem_precheck"
chmod 755 /tmp/qw-models-root-remote.sh
if [ ! -f /tmp/grant.json ]; then
  echo "STEP_FAILED=redeem_missing_grant"
  exit 1
fi
redeem_log=`mktemp`
set +e
printf '%s\n' \
  'set -e' \
  'bash /tmp/qw-models-root-remote.sh' \
  'exit' \
| sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json \
  >"$redeem_log" 2>&1
rc=$?
set -e
echo "STEP=redeem_done rc=$rc"
cat "$redeem_log"
rm -f /tmp/grant.json
if grep -q 'a password is required' "$redeem_log"; then
  echo "STEP_FAILED=redeem_sudo"
  rm -f "$redeem_log"; exit 1
fi
if grep -qiE 'expired|ttl|invalid|reject|BreakGlass|nonce already|clock|not yet valid' "$redeem_log" && [ "$rc" -ne 0 ]; then
  echo "STEP_FAILED=redeem_grant"
  rm -f "$redeem_log"; exit 1
fi
rm -f "$redeem_log"
exit $rc
'@

    Write-Host 'Redeeming + pinning models root...'
    $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteRedeem
    Write-Host $res.Output.TrimEnd()
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $res.Output -Encoding utf8
    Write-Host "Wrote $OutFile"
    if ($res.Output -match 'PIN_OK') {
        Write-Host '=== finished — Models root pinned to host SSD; click Experimental qwengine Download again ===' -ForegroundColor Green
        exit 0
    }
    Fail -Step 'remote_pin' -Message 'PIN_OK not seen' -ExitCode $res.ExitCode -Detail $res.Output `
        -Hint 'Confirm /mnt/stickllm-host has a mounted SSD. Re-run for a fresh grant.'
}
finally {
    Remove-Item -LiteralPath $askPassFile, $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath Env:SSH_ASKPASS, Env:SSH_ASKPASS_REQUIRE, Env:DISPLAY -ErrorAction SilentlyContinue
}
