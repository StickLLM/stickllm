#Requires -Version 5.1
<#
.SYNOPSIS
  Lab: start Agent Zero and capture the real container exit reason (no model deletes).

.DESCRIPTION
  One password. Signs a short root_shell_boxed grant, installs current
  stickllm_agent.py / stickllm-agent (A0SPACE1 + A0EXIT1 journal dump),
  re-seeds MiniLM, starts dockerd + stickllm-agent, and while the docker
  sock is still up captures: free/RAM, engine processes, docker ps -a,
  inspect ExitCode/OOMKilled/Error, logs --tail 200, journalctl dockerd,
  dmesg OOM. Writes D:\stickllm-build\a0-start-output.txt.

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

Write-Host '=== A0 start + exit capture (lab) ==='
Write-Host 'Grant path: sign (USB seed G:) -> scp /tmp/grant.json -> redeem (single-use nonce, TTL).'
if (-not (Test-Path -LiteralPath $Python)) {
    Fail -Step 'preflight_python' -Message "Python missing: $Python" -Hint 'Install/fix C:\Python314\python.exe'
}
if (-not (Test-Path -LiteralPath $Signer)) {
    Fail -Step 'preflight_signer' -Message "signer missing: $Signer" -Hint 'Use repo C:\Users\peter\stickllm-v056-wt on this PC'
}
if (-not (Test-Path -LiteralPath 'G:\')) {
    Fail -Step 'preflight_seed_usb' -Message 'USB G: missing (update-signing seed drive)' `
        -Hint 'Insert the update-signing USB so it mounts as G:, then re-run (fresh grant each run).'
}
if (-not (Test-Path -LiteralPath $Seed)) {
    Fail -Step 'preflight_seed_file' -Message "seed missing: $Seed" `
        -Hint 'Confirm G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin exists on the signing USB.'
}

$secure = Read-Host -AsSecureString 'stickllm-test SSH password (once)'
if ($null -eq $secure -or $secure.Length -eq 0) {
    Fail -Step 'preflight_password' -Message 'empty password' -Hint 'Use stickllm-test SSH password (5 real words).'
}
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
        Fail -Step 'sign_grant' -Message "sign-break-glass.py exited $($sign.ExitCode)" `
            -ExitCode $sign.ExitCode -Detail $sign.Output `
            -Hint 'Check update-signing USB on G:; wrong/missing seed shows key mismatch. Stick id must be 806d7a7cadc54b56884be6c784e4d24f.'
    }
    if (-not (Test-Path -LiteralPath $GrantOut)) {
        Fail -Step 'sign_grant' -Message "grant file not written: $GrantOut" -Detail $sign.Output
    }
    Write-Host $sign.Output.TrimEnd()

    Write-Host "scp grant -> ${Stick}:/tmp/grant.json"
    $scpGrant = Invoke-Native -FileName 'scp' -StepName 'scp_grant' -Arguments ($sshBase + @($GrantOut, "${Stick}:/tmp/grant.json"))
    if ($scpGrant.ExitCode -ne 0) {
        Fail -Step 'scp_grant' -Message "scp grant.json to stick failed (rc=$($scpGrant.ExitCode))" `
            -ExitCode $scpGrant.ExitCode -Detail $scpGrant.Output `
            -Hint 'Wrong stickllm-test password, stick unreachable at 10.0.0.165, or SSH blocked. Re-check password; ping/ssh stickllm-test@10.0.0.165.'
    }

    $agentPy = Join-Path $Repo 'overlay\usr\local\lib\stickllm_agent.py'
    $agentBin = Join-Path $Repo 'overlay\usr\local\bin\stickllm-agent'
    $agentEntry = Join-Path $Repo 'overlay\usr\local\bin\stickllm-agent-entrypoint'
    if (-not (Test-Path -LiteralPath $agentPy)) {
        Fail -Step 'preflight_overlay' -Message "missing $agentPy"
    }
    if (-not (Test-Path -LiteralPath $agentBin)) {
        Fail -Step 'preflight_overlay' -Message "missing $agentBin"
    }
    if (-not (Test-Path -LiteralPath $agentEntry)) {
        Fail -Step 'preflight_overlay' -Message "missing $agentEntry"
    }
    Write-Host 'scp patched stickllm_agent.py + stickllm-agent + entrypoint...'
    $scpPy = Invoke-Native -FileName 'scp' -StepName 'scp_agent_py' -Arguments ($sshBase + @($agentPy, "${Stick}:/tmp/stickllm_agent.py"))
    if ($scpPy.ExitCode -ne 0) {
        Fail -Step 'scp_agent_py' -Message "scp stickllm_agent.py failed (rc=$($scpPy.ExitCode))" `
            -ExitCode $scpPy.ExitCode -Detail $scpPy.Output -Hint 'SSH/password same as scp_grant.'
    }
    $scpBin = Invoke-Native -FileName 'scp' -StepName 'scp_agent_bin' -Arguments ($sshBase + @($agentBin, "${Stick}:/tmp/stickllm-agent"))
    if ($scpBin.ExitCode -ne 0) {
        Fail -Step 'scp_agent_bin' -Message "scp stickllm-agent failed (rc=$($scpBin.ExitCode))" `
            -ExitCode $scpBin.ExitCode -Detail $scpBin.Output -Hint 'SSH/password same as scp_grant.'
    }
    $scpEntry = Invoke-Native -FileName 'scp' -StepName 'scp_entrypoint' -Arguments ($sshBase + @($agentEntry, "${Stick}:/tmp/stickllm-agent-entrypoint"))
    if ($scpEntry.ExitCode -ne 0) {
        Fail -Step 'scp_entrypoint' -Message "scp stickllm-agent-entrypoint failed (rc=$($scpEntry.ExitCode))" `
            -ExitCode $scpEntry.ExitCode -Detail $scpEntry.Output -Hint 'SSH/password same as scp_grant.'
    }

    $startSh = @'
#!/bin/bash
set -euo pipefail
echo "=== BEFORE ==="
date -R
df -h /mnt/stickllm-data /
free -h
echo "=== meminfo ==="
grep -E '^(MemTotal|MemFree|MemAvailable|SwapTotal|SwapFree|Cached):' /proc/meminfo || true
echo "=== engine / vLLM / llama processes (guess RAM pressure) ==="
ps -eo pid,rss,pmem,comm,args --sort=-rss 2>/dev/null | head -n 25 || true
pgrep -af 'qwengine|vllm|llama-server|llama.cpp|stickllm-model' 2>/dev/null || echo "(no engine pgrep hits)"
systemctl is-active stickllm-llama.service stickllm-qwengine.service 2>/dev/null || true
avail_b=$(df -B1 --output=avail /mnt/stickllm-data | tail -1 | tr -d ' ')
echo "data_avail_bytes=$avail_b"
need=$((1 * 1024 * 1024 * 1024))
if [ -n "$avail_b" ] && [ "$avail_b" -lt "$need" ]; then
  echo "ERROR: Data free below 1 GiB (have $avail_b bytes)." >&2
  exit 2
fi
install -m 0644 /tmp/stickllm_agent.py /usr/local/lib/stickllm_agent.py
install -m 0755 /tmp/stickllm-agent /usr/local/bin/stickllm-agent
install -m 0755 /tmp/stickllm-agent-entrypoint /usr/local/bin/stickllm-agent-entrypoint
echo -n "agent_has_a0exit1="; grep -c 'a0_dump_container_exit\|A0EXIT1\|ISS-344' /usr/local/bin/stickllm-agent || true
echo -n "agent_has_a0space1="; grep -c 'docker_root_need_bytes\|ISS-343' /usr/local/lib/stickllm_agent.py || true
echo -n "entrypoint_has_a0sup1="; grep -c 'A0SUP1\|ISS-345\|/var/run/supervisord.pid' /usr/local/bin/stickllm-agent-entrypoint || true
echo -n "seed_l="; ls /mnt/stickllm-data/stickllm/a0-seed/overlay2/l 2>/dev/null | wc -l
echo -n "docker_l="; ls /mnt/stickllm-data/stickllm-docker/overlay2/l 2>/dev/null | wc -l
echo -n "data_minilm="; test -f /mnt/stickllm-data/stickllm/agent-zero/minilm/files/model.safetensors && echo yes || echo NO
set +e
python3 /usr/local/lib/stickllm_agent.py seed-embedding
echo "seed_embedding_rc=$?"
python3 /usr/local/lib/stickllm_agent.py embedding-cached
echo "embedding_cached_rc=$?"
set -e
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
sleep 2
systemctl start stickllm-agent.service
echo "=== AFTER start ==="
systemctl is-active stickllm-dockerd.service stickllm-agent.service || true
DOCKER_HOST="${DOCKER_HOST:-unix:///run/stickllm/agent-docker.sock}"
export DOCKER_HOST
ok=0
i=1
while [ "$i" -le 24 ]; do
  code=$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:5099/ 2>/dev/null || echo 000)
  echo "a0_http_try${i}=$code"
  echo "=== mid-wait snap try${i} ==="
  systemctl is-active stickllm-agent.service stickllm-dockerd.service 2>/dev/null || true
  free -h | head -n 2 || true
  docker ps -a --no-trunc 2>&1 || echo "(docker ps failed)"
  docker inspect -f 'status={{.State.Status}} exit={{.State.ExitCode}} err={{.State.Error}} oom={{.State.OOMKilled}} finished={{.State.FinishedAt}}' \
    stickllm-agent-zero 2>&1 || echo "(no container yet)"
  echo "--- a0-init.log (tail 80) ---"
  tail -n 80 /run/stickllm/a0-init.log 2>&1 || echo "(no a0-init.log)"
  echo "--- docker logs --tail 200 ---"
  docker logs --tail 200 stickllm-agent-zero 2>&1 || echo "(no container logs yet)"
  case "$code" in 200|302|401) ok=1; break ;; esac
  # If agent already gave up, keep dockerd up and do one more full dump then stop polling.
  if ! systemctl is-active --quiet stickllm-agent.service 2>/dev/null; then
    echo "=== agent inactive — keep dockerd, final capture ==="
    systemctl start stickllm-dockerd.service 2>/dev/null || true
    sleep 1
    docker ps -a --no-trunc 2>&1 || true
    docker inspect -f 'status={{.State.Status}} exit={{.State.ExitCode}} err={{.State.Error}} oom={{.State.OOMKilled}} finished={{.State.FinishedAt}}' \
      stickllm-agent-zero 2>&1 || true
    echo "--- a0-init.log final (tail 120) ---"
    tail -n 120 /run/stickllm/a0-init.log 2>&1 || echo "(no a0-init.log)"
    docker logs --tail 200 stickllm-agent-zero 2>&1 || true
    journalctl -u stickllm-agent.service -n 40 --no-pager 2>/dev/null | grep -E 'dump:|a0-entrypoint|Error|Traceback|exit=' || true
    break
  fi
  sleep 5
  i=$((i + 1))
done
echo "=== journal stickllm-dockerd (last 40) ==="
journalctl -u stickllm-dockerd.service -n 40 --no-pager 2>/dev/null || journalctl -u stickllm-docker -n 40 --no-pager 2>/dev/null || true
echo "=== journal stickllm-agent (last 80) ==="
journalctl -u stickllm-agent.service -n 80 --no-pager 2>/dev/null || true
echo "=== dmesg OOM / kill (last matching) ==="
dmesg -T 2>/dev/null | grep -iE 'out of memory|oom-kill|Killed process|Memory cgroup' | tail -n 30 || echo "(no OOM lines in dmesg)"
echo "=== free after ==="
free -h
if [ "$ok" -eq 1 ]; then
  echo "a0_http=ok"
  echo START_OK
  exit 0
fi
echo "a0_http=fail"
echo CAPTURE_DONE
exit 3
'@
    $startPath = 'D:\stickllm-build\a0-start-only-remote.sh'
    Write-UnixScriptFile $startPath $startSh
    $bashN = Invoke-Native -FileName 'C:\Program Files\Git\bin\bash.exe' -StepName 'bash_n' -Arguments @('-n', $startPath)
    if ($bashN.ExitCode -ne 0) {
        Fail -Step 'bash_n' -Message 'bash -n failed on remote start script' `
            -ExitCode $bashN.ExitCode -Detail $bashN.Output
    }
    $scpRemote = Invoke-Native -FileName 'scp' -StepName 'scp_remote_sh' -Arguments ($sshBase + @($startPath, "${Stick}:/tmp/a0-start-only-remote.sh"))
    if ($scpRemote.ExitCode -ne 0) {
        Fail -Step 'scp_remote_sh' -Message "scp a0-start-only-remote.sh failed (rc=$($scpRemote.ExitCode))" `
            -ExitCode $scpRemote.ExitCode -Detail $scpRemote.Output -Hint 'SSH/password same as scp_grant.'
    }

    $remoteRedeem = @'
set -euo pipefail
echo "STEP=redeem_precheck"
chmod 755 /tmp/a0-start-only-remote.sh
if [ ! -f /tmp/grant.json ]; then
  echo "STEP_FAILED=redeem_missing_grant"
  echo "ERROR: /tmp/grant.json missing on stick (scp grant did not land)"
  exit 1
fi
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
echo "STEP=redeem_done rc=$rc"
cat "$redeem_log"
rm -f /tmp/grant.json
if grep -q 'a password is required' "$redeem_log"; then
  echo "STEP_FAILED=redeem_sudo"
  echo "ERROR: sudo asked for a password (lab NOPASSWD for break-glass missing)"
  rm -f "$redeem_log"; exit 1
fi
if grep -qiE 'expired|ttl|invalid|reject|BreakGlass|nonce already|clock|not yet valid' "$redeem_log" && [ "$rc" -ne 0 ]; then
  echo "STEP_FAILED=redeem_grant"
  echo "ERROR: break-glass rejected the grant (TTL/nonce/clock/stick_id)"
  echo "HINT: Re-run this script for a fresh single-use grant. Check PC vs stick clock skew; do not reuse an old grant.json."
  rm -f "$redeem_log"; exit 1
fi
rm -f "$redeem_log"
exit $rc
'@

    Write-Host 'Redeeming + starting A0 (mid-loop capture)...'
    $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remoteRedeem
    Write-Host $res.Output.TrimEnd()
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $res.Output -Encoding utf8
    Write-Host "Wrote $OutFile"
    if ($res.Output -match 'START_OK') {
        Write-Host '=== finished — A0 :5099 up ===' -ForegroundColor Green
        exit 0
    }
    if ($res.Output -match 'STEP_FAILED=redeem_grant' -or $res.Output -match '(?i)expired|nonce already|not yet valid') {
        Fail -Step 'redeem_grant' -Message 'break-glass rejected the grant' -ExitCode $res.ExitCode -Detail $res.Output `
            -Hint 'Re-run for a fresh grant. Check PC/stick clocks; grants are single-use (nonce). stick_id must match this stick.'
    }
    if ($res.Output -match 'STEP_FAILED=redeem_sudo' -or $res.Output -match 'a password is required') {
        Fail -Step 'redeem_sudo' -Message 'sudo asked for a password on redeem' -ExitCode $res.ExitCode -Detail $res.Output `
            -Hint 'Lab stick needs NOPASSWD for stickllm-break-glass (BG2).'
    }
    if ($res.Output -match 'STEP_FAILED=redeem_missing_grant') {
        Fail -Step 'redeem_missing_grant' -Message '/tmp/grant.json missing on stick' -ExitCode $res.ExitCode -Detail $res.Output `
            -Hint 'scp grant step failed or file was deleted; re-run.'
    }
    Write-Host 'A0 not up — capture written. Paste a0-start-output.txt lines: STEP_FAILED= / mid-wait snap / exit= / oom= / docker logs / dmesg.' -ForegroundColor Yellow
    exit 3
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
    Remove-Item Env:DISPLAY -ErrorAction SilentlyContinue
}
