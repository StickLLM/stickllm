#Requires -Version 5.1
<#
.SYNOPSIS
  Lab hotfix: make Agent Zero work with loaded qwengine (one password).

.DESCRIPTION
  Signs a short root_shell_boxed grant, installs tip stickllm-control (A0QW1
  sync-model), stickllm_agent.py (qwengine thinking-off), stickllm-agent,
  and A0SUP1 entrypoint. Starts A0, runs sync-model for the active qwengine
  model id, proves :5099 + container + sync JSON. Writes
    D:\stickllm-build\a0-qwen-hotfix-output.txt
  Never prints the SSH password. No bake/sign/publish/tag.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\a0-qwen-hotfix.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Python = 'C:\Python314\python.exe'
$Repo = 'C:\Users\peter\stickllm-v056-wt'
$Signer = Join-Path $Repo 'scripts\sign-break-glass.py'
$Seed = 'G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin'
$GrantOut = 'D:\stickllm-build\grant-a0-qwen-hotfix.json'
$OutFile = 'D:\stickllm-build\a0-qwen-hotfix-output.txt'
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
        Write-Host "Wrote $OutFile"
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

Write-Host '=== A0 + qwengine lab hotfix (A0QW1 + A0SUP1 + thinking-off) ==='
Write-Host 'Output: D:\stickllm-build\a0-qwen-hotfix-output.txt'
if (-not (Test-Path -LiteralPath $Python)) { Fail -Step 'preflight_python' -Message "Python missing: $Python" }
if (-not (Test-Path -LiteralPath $Signer)) { Fail -Step 'preflight_signer' -Message "signer missing: $Signer" }
if (-not (Test-Path -LiteralPath 'G:\')) {
    Fail -Step 'preflight_seed_usb' -Message 'USB G: missing (update-signing seed drive)' `
        -Hint 'Insert the update-signing USB as G:, then re-run.'
}
if (-not (Test-Path -LiteralPath $Seed)) {
    Fail -Step 'preflight_seed_file' -Message "seed missing: $Seed"
}

$secure = Read-Host -AsSecureString 'stickllm-test SSH password (once)'
if ($null -eq $secure -or $secure.Length -eq 0) {
    Fail -Step 'preflight_password' -Message 'empty password'
}
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
$askPassFile = Join-Path $env:TEMP ('stick-a0-qwen-hf-ask-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-a0-qwen-hf-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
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

    Write-Host 'Signing hotfix grant...'
    $sign = Invoke-Native -FileName $Python -StepName 'sign_grant' -Arguments @(
        $Signer, '--seed-file', $Seed, '--stick-id', $StickId,
        '--version', $Version, '--build-kind', 'lab',
        '--action', 'root_shell_boxed', '--arg', 'ttl_seconds=420',
        '--ttl', '600', '--out', $GrantOut
    )
    if ($sign.ExitCode -ne 0) {
        Fail -Step 'sign_grant' -Message "sign-break-glass.py exited $($sign.ExitCode)" `
            -ExitCode $sign.ExitCode -Detail $sign.Output
    }
    Write-Host $sign.Output.TrimEnd()

    $scpGrant = Invoke-Native -FileName 'scp' -StepName 'scp_grant' -Arguments ($sshBase + @($GrantOut, "${Stick}:/tmp/grant.json"))
    if ($scpGrant.ExitCode -ne 0) {
        Fail -Step 'scp_grant' -Message "scp grant failed (rc=$($scpGrant.ExitCode))" -ExitCode $scpGrant.ExitCode -Detail $scpGrant.Output
    }

    $files = @(
        @{ Local = (Join-Path $Repo 'overlay\usr\local\lib\stickllm_agent.py'); Remote = '/tmp/stickllm_agent.py' },
        @{ Local = (Join-Path $Repo 'overlay\usr\local\bin\stickllm-agent'); Remote = '/tmp/stickllm-agent' },
        @{ Local = (Join-Path $Repo 'overlay\usr\local\bin\stickllm-agent-entrypoint'); Remote = '/tmp/stickllm-agent-entrypoint' },
        @{ Local = (Join-Path $Repo 'overlay\usr\local\bin\stickllm-control'); Remote = '/tmp/stickllm-control' }
    )
    foreach ($f in $files) {
        if (-not (Test-Path -LiteralPath $f.Local)) {
            Fail -Step 'preflight_overlay' -Message "missing $($f.Local)"
        }
        Write-Host "scp $($f.Local) -> $($f.Remote)"
        $scp = Invoke-Native -FileName 'scp' -StepName 'scp_overlay' -Arguments ($sshBase + @($f.Local, "${Stick}:$($f.Remote)"))
        if ($scp.ExitCode -ne 0) {
            Fail -Step 'scp_overlay' -Message "scp $($f.Local) failed" -ExitCode $scp.ExitCode -Detail $scp.Output
        }
    }

    $remoteSh = @'
#!/bin/bash
set -euo pipefail
echo "=== HOTFIX BEGIN ==="
date -R
install -m 0644 /tmp/stickllm_agent.py /usr/local/lib/stickllm_agent.py
install -m 0755 /tmp/stickllm-agent /usr/local/bin/stickllm-agent
install -m 0755 /tmp/stickllm-agent-entrypoint /usr/local/bin/stickllm-agent-entrypoint
install -m 0755 /tmp/stickllm-control /usr/local/bin/stickllm-control
echo -n "control_has_a0qw1="; grep -c 'A0QW1\|ISS-348' /usr/local/bin/stickllm-control || true
echo -n "agent_has_thinking_off="; grep -c '_thinking_off_kwargs\|reasoning_effort' /usr/local/lib/stickllm_agent.py || true
echo -n "entrypoint_has_a0sup1="; grep -c 'A0SUP1\|ISS-345' /usr/local/bin/stickllm-agent-entrypoint || true
python3 - <<'PY'
from pathlib import Path
t=Path("/usr/local/bin/stickllm-control").read_text(encoding="utf-8", errors="replace")
i=t.find("def experimental_qwengine_model_activate")
j=t.find("\ndef experimental_qwengine_model_download", i+1) if i>=0 else -1
print("activate_has_sync_model=", "sync-model" in (t[i:j] if i>=0 and j>i else ""))
i2=t.find("def _experimental_set_default_qwengine")
j2=t.find("\ndef experimental_status", i2+1) if i2>=0 else -1
print("set_default_qw_has_sync_model=", "sync-model" in (t[i2:j2] if i2>=0 and j2>i2 else ""))
PY
echo "=== engine / model ==="
grep -E '^(STICKLLM_ENGINE|STICKLLM_MODEL_ID|STICKLLM_MODEL_NAME)=' /run/stickllm/model.env 2>/dev/null || echo "model.env missing keys"
MID=$(grep -E '^STICKLLM_MODEL_ID=' /run/stickllm/model.env 2>/dev/null | head -1 | cut -d= -f2- || true)
MID=${MID:-qwen4-35b-a3b}
echo "sync_target_model_id=$MID"
echo "=== start A0 ==="
systemctl reset-failed stickllm-dockerd.service stickllm-agent.service 2>/dev/null || true
systemctl start stickllm-dockerd.service
sleep 2
systemctl restart stickllm-agent.service
DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
export DOCKER_HOST
ok=0
i=1
while [ "$i" -le 30 ]; do
  code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000)
  echo "a0_http_try${i}=$code"
  CID=$(docker ps -q --filter name=stickllm-agent-zero 2>/dev/null | head -1 || true)
  echo "container_id=${CID:-NONE}"
  case "$code" in 200|302|401) ok=1; break ;; esac
  if ! systemctl is-active --quiet stickllm-agent.service 2>/dev/null; then
    echo "agent_inactive_early"
    docker ps -a --filter name=stickllm-agent-zero 2>&1 || true
    docker logs --tail 80 stickllm-agent-zero 2>&1 || true
    break
  fi
  sleep 4
  i=$((i + 1))
done
echo "=== sync-model ==="
set +e
/usr/local/bin/stickllm-agent sync-model 120 "$MID"
sync_rc=$?
set -e
echo "sync_model_rc=$sync_rc"
cat /run/stickllm/agent-model-sync.json 2>/dev/null || echo "agent-model-sync.json=MISSING"
echo "=== prove content with thinking off (A0-shaped) ==="
BODY='{"model":"'"$MID"'","messages":[{"role":"user","content":"Reply with exactly: pong"}],"max_tokens":16,"temperature":0.2,"stream":false,"chat_template_kwargs":{"enable_thinking":false},"enable_thinking":false,"reasoning_effort":"off"}'
curl -sS --max-time 60 -o /tmp/a0q-hf-chat.json -w "prove_chat_http=%{http_code}\n" \
  -H 'Content-Type: application/json' -H 'Authorization: Bearer dummy' \
  -d "$BODY" http://127.0.0.1:8080/v1/chat/completions 2>&1 || echo "prove_chat_fail"
python3 - <<'PY' 2>/dev/null || head -c 400 /tmp/a0q-hf-chat.json
import json
d=json.load(open("/tmp/a0q-hf-chat.json",encoding="utf-8"))
if d.get("error"):
  print("prove_chat_error=",json.dumps(d.get("error"))[:400])
else:
  msg=((d.get("choices") or [{}])[0] or {}).get("message") or {}
  c=str(msg.get("content") or "")
  print("prove_content_len=",len(c))
  print("prove_content_preview=",repr(c[:80]))
  print("prove_has_reasoning=",bool(msg.get("reasoning_content") or msg.get("reasoning")))
PY
echo "=== final ==="
systemctl is-active stickllm-agent.service stickllm-dockerd.service stickllm-exp-engine.service || true
CID=$(docker ps -q --filter name=stickllm-agent-zero 2>/dev/null | head -1 || true)
echo "final_container_id=${CID:-NONE}"
code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000)
echo "final_a0_http=$code"
SYNC_OK=0
if [ -f /run/stickllm/agent-model-sync.json ]; then
  python3 - <<PY
import json
d=json.load(open("/run/stickllm/agent-model-sync.json",encoding="utf-8"))
print("sync_ok=", d.get("ok"))
print("sync_model=", d.get("model"))
raise SystemExit(0 if d.get("ok") and str(d.get("model") or "") else 1)
PY
  SYNC_OK=$?
fi
echo "sync_json_ok=$SYNC_OK"
CONTENT_OK=0
python3 - <<'PY'
import json
try:
  d=json.load(open("/tmp/a0q-hf-chat.json",encoding="utf-8"))
  msg=((d.get("choices") or [{}])[0] or {}).get("message") or {}
  c=str(msg.get("content") or "").strip()
  raise SystemExit(0 if c else 1)
except Exception:
  raise SystemExit(1)
PY
CONTENT_OK=$?
echo "prove_content_ok=$CONTENT_OK"
if [ "$ok" -eq 1 ] && [ "${CID:-}" != "" ] && [ "$SYNC_OK" -eq 0 ] && [ "$CONTENT_OK" -eq 0 ]; then
  echo "HOTFIX_OK"
  exit 0
fi
echo "HOTFIX_FAIL"
echo "--- dump ---"
docker ps -a --filter name=stickllm-agent-zero 2>&1 || true
docker logs --tail 100 stickllm-agent-zero 2>&1 || true
journalctl -u stickllm-agent.service -n 40 --no-pager 2>/dev/null | tail -40 || true
exit 3
'@

    $remotePath = 'D:\stickllm-build\a0-qwen-hotfix-remote.sh'
    Write-UnixScriptFile $remotePath $remoteSh
    $bashN = Invoke-Native -FileName 'C:\Program Files\Git\bin\bash.exe' -StepName 'bash_n' -Arguments @('-n', $remotePath)
    if ($bashN.ExitCode -ne 0) {
        Fail -Step 'bash_n' -Message 'bash -n failed' -ExitCode $bashN.ExitCode -Detail $bashN.Output
    }
    $scpRemote = Invoke-Native -FileName 'scp' -StepName 'scp_remote_sh' -Arguments ($sshBase + @($remotePath, "${Stick}:/tmp/a0-qwen-hotfix-remote.sh"))
    if ($scpRemote.ExitCode -ne 0) {
        Fail -Step 'scp_remote_sh' -Message 'scp remote sh failed' -ExitCode $scpRemote.ExitCode -Detail $scpRemote.Output
    }

    $remoteRedeem = @'
set -euo pipefail
echo "STEP=redeem_precheck"
chmod 755 /tmp/a0-qwen-hotfix-remote.sh
if [ ! -f /tmp/grant.json ]; then
  echo "STEP_FAILED=redeem_missing_grant"
  exit 1
fi
redeem_log=`mktemp`
set +e
printf '%s\n' \
  'set -e' \
  'bash /tmp/a0-qwen-hotfix-remote.sh' \
  'exit' \
| sudo -n /usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json \
  >"$redeem_log" 2>&1
rc=$?
set -e
echo "STEP=redeem_done rc=$rc"
cat "$redeem_log"
rm -f /tmp/grant.json
if grep -q 'a password is required' "$redeem_log"; then
  echo "STEP_FAILED=redeem_sudo"; rm -f "$redeem_log"; exit 1
fi
if grep -qiE 'expired|ttl|invalid|reject|BreakGlass|nonce already|clock|not yet valid' "$redeem_log" && [ "$rc" -ne 0 ]; then
  echo "STEP_FAILED=redeem_grant"; rm -f "$redeem_log"; exit 1
fi
rm -f "$redeem_log"
exit $rc
'@

    Write-Host 'Redeeming + applying hotfix...'
    $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteRedeem
    $safe = New-Object System.Collections.Generic.List[string]
    foreach ($ln in ($res.Output -split "`r?`n")) {
        if ($ln -match '(?i)password|askpass|SSH_ASKPASS') { continue }
        [void]$safe.Add($ln)
    }
    $outText = ($safe -join "`n") + "`n"
    Write-Host $outText.TrimEnd()
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $outText -Encoding utf8
    Write-Host "Wrote $OutFile"
    if ($outText -match 'HOTFIX_OK') {
        Write-Host '=== HOTFIX_OK — A0 up, sync-model ok, content non-empty ===' -ForegroundColor Green
        exit 0
    }
    if ($outText -match 'STEP_FAILED=redeem_grant') {
        Fail -Step 'redeem_grant' -Message 'break-glass rejected grant' -Detail $outText -Hint 'Re-run for a fresh grant.'
    }
    if ($outText -match 'STEP_FAILED=redeem_sudo') {
        Fail -Step 'redeem_sudo' -Message 'sudo asked for password' -Detail $outText -Hint 'BG2 NOPASSWD for break-glass.'
    }
    Write-Host 'Hotfix did not prove OK — see a0-qwen-hotfix-output.txt' -ForegroundColor Yellow
    exit 3
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
    Remove-Item Env:DISPLAY -ErrorAction SilentlyContinue
}
