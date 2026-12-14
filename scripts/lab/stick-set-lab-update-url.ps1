#Requires -Version 5.1
<#
.SYNOPSIS
  Point a StickLLM stick's update channel at lab (or back to prod).

.DESCRIPTION
  Nink runs this himself. Type a fresh F10 SSH password at the prompt —
  the script never prints or stores it. Supply the stick IP (no probing).

  Override file:
    /mnt/stickllm-data/stickllm/update-url
  Lab URL (one line):
    https://updates.stickllm.com/v1/lab/manifest.json
  Prod/stable: delete that file (default channel is stable).

  Modes: Show | SetLab | SetProd

  -Method Auto|PasswordSudo|BreakGlass
    Auto: Version <= 0.8.24 → PasswordSudo; else BreakGlass
    PasswordSudo: remote cmd `sudo -S -p '' bash -s` as ONE ssh argv string
      (empty -p quotes inside the string — never a separate empty PS argv token;
       never use sudo -n — that refuses passwords). stdin = password\n + script;
      sudo -S consumes the first line; bash -s reads the rest.
    BreakGlass: grant.json + stickllm-break-glass redeem

  -SelfTest: mock ssh/scp on PATH, fake password, no stick, no real F10.
    Exercises Show + SetLab PasswordSudo binding/stdin end-to-end in PS 5.1.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\stick-set-lab-update-url.ps1 -StickIp 10.0.0.165 -Version 0.8.24 -Mode SetLab
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)][string]$StickIp = '',
    [Parameter(Mandatory = $false)][ValidateSet('Show', 'SetLab', 'SetProd')][string]$Mode = 'Show',
    [string]$Version = '',
    [string]$User = '',
    [ValidateSet('Auto', 'PasswordSudo', 'BreakGlass')][string]$Method = 'Auto',
    [string]$GrantPath = 'D:\stickllm-build\grant.json',
    # Optional: Admin UI / automation supplies a temp file (never logged). Skips Read-Host.
    [string]$PasswordFile = '',
    [switch]$SelfTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$LabUrl = 'https://updates.stickllm.com/v1/lab/manifest.json'
$UrlFile = '/mnt/stickllm-data/stickllm/update-url'
$SignerCli = 'C:\Users\peter\stickllm-main-wt\scripts\sign-break-glass.py'
$AdminWithBreakGlass = 'C:\Users\peter\stickllm-main-wt\tools\update-admin\Update-Admin.bat'

# Resolved at runtime (SelfTest points these at mock .cmd wrappers).
$script:SshBin = 'ssh'
$script:ScpBin = 'scp'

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

function Get-VersionParts([string]$Ver) {
    if ($Ver -notmatch '^\d+\.\d+\.\d+$') {
        Fail 'Version must look like 0.8.24'
    }
    return [int[]]($Ver.Split('.'))
}

function Test-VersionLe([string]$Ver, [int]$Maj, [int]$Min, [int]$Pat) {
    $p = Get-VersionParts $Ver
    if ($p[0] -lt $Maj) { return $true }
    if ($p[0] -gt $Maj) { return $false }
    if ($p[1] -lt $Min) { return $true }
    if ($p[1] -gt $Min) { return $false }
    return ($p[2] -le $Pat)
}

function Resolve-StickUser {
    if (-not [string]::IsNullOrWhiteSpace($User)) {
        if ($User -in @('stick', 'root')) { Fail 'Never use stick or root. Use stickllm or stickllm-test.' }
        return $User.Trim()
    }
    if ([string]::IsNullOrWhiteSpace($Version)) {
        Fail 'Pass -Version X.Y.Z (to pick SSH user / method) or -User stickllm|stickllm-test.'
    }
    if (Test-VersionLe $Version 0 8 22) { return 'stickllm' }
    return 'stickllm-test'
}

function Resolve-RootMethod {
    if ($Method -ne 'Auto') { return $Method }
    if ([string]::IsNullOrWhiteSpace($Version)) {
        Fail 'Pass -Version for -Method Auto, or set -Method PasswordSudo|BreakGlass.'
    }
    if (Test-VersionLe $Version 0 8 24) { return 'PasswordSudo' }
    return 'BreakGlass'
}

function Write-GrantHelp {
    Write-Host ''
    Write-Host 'Desktop Update Admin (stickllm-main-wt) has NO Break-glass panel.' -ForegroundColor Yellow
    Write-Host 'Mint a grant one of these ways, then re-run with -GrantPath:'
    Write-Host "  $GrantPath"
    Write-Host ''
    Write-Host 'A) CLI:'
    Write-Host "  C:\Python314\python.exe $SignerCli ``"
    Write-Host '    --seed-file G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin ``'
    Write-Host '    --stick-id <machine-id> --version <X.Y.Z> --build-kind lab ``'
    Write-Host '    --action root_shell_boxed --ttl 900 ``'
    Write-Host "    --out $GrantPath"
    Write-Host ''
    Write-Host 'B) Admin with Break-glass:'
    Write-Host "  $AdminWithBreakGlass"
}

function Format-ProcessArguments([System.Collections.Generic.List[string]]$ArgList) {
    # Never drop tokens. Quote empties as "" so -p "" would survive if ever needed.
    $parts = New-Object System.Collections.Generic.List[string]
    foreach ($a in $ArgList) {
        if ($null -eq $a) { [void]$parts.Add('""'); continue }
        $s = [string]$a
        if ($s.Length -eq 0) {
            [void]$parts.Add('""')
        }
        elseif ($s -match '[\s"]') {
            [void]$parts.Add('"' + ($s -replace '"', '\"') + '"')
        }
        else {
            [void]$parts.Add($s)
        }
    }
    return ($parts -join ' ')
}

function Invoke-SshProcess {
    param(
        [Parameter(Mandatory = $true)][string[]]$SshArgs,
        [Parameter(Mandatory = $true)][string]$StickHost,
        [Parameter(Mandatory = $true)][string[]]$RemoteArgv,
        [byte[]]$StdinBytes = $null
    )
    # PS 5.1: never pass an array literal containing '' inline to -RemoteArgv
    # (binds as empty string → ParameterArgumentValidationErrorEmptyStringNotAllowed).
    # Callers must build $remoteArgv = @(...) then pass -RemoteArgv $remoteArgv.
    foreach ($tok in $RemoteArgv) {
        if ($null -eq $tok -or [string]$tok -eq '') {
            Fail 'Internal: RemoteArgv must not contain empty strings (PS 5.1 binding). Use sudo -S -n, not -p "".'
        }
    }

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:SshBin
    $argList = New-Object System.Collections.Generic.List[string]
    foreach ($a in $SshArgs) { [void]$argList.Add([string]$a) }
    [void]$argList.Add($StickHost)
    foreach ($a in $RemoteArgv) { [void]$argList.Add([string]$a) }
    $psi.Arguments = Format-ProcessArguments $argList
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    foreach ($key in @('SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE', 'DISPLAY', 'PATH', 'SystemRoot', 'USERPROFILE', 'HOME', 'STICKLLM_MOCK_STATE')) {
        $val = [Environment]::GetEnvironmentVariable($key)
        if (-not [string]::IsNullOrEmpty($val)) { $psi.EnvironmentVariables[$key] = $val }
    }
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    [void]$p.Start()
    if ($null -ne $StdinBytes -and $StdinBytes.Length -gt 0) {
        $p.StandardInput.BaseStream.Write($StdinBytes, 0, $StdinBytes.Length)
    }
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
    return @{ ExitCode = $p.ExitCode; Output = $combined; Arguments = $psi.Arguments }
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
        $bytes = [System.IO.File]::ReadAllBytes($tmp)
        $remoteArgv = @('bash', '-s')
        return Invoke-SshProcess -SshArgs $SshArgs -StickHost $StickHost -RemoteArgv $remoteArgv -StdinBytes $bytes
    }
    finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-RemotePasswordSudoBashS {
    param(
        [Parameter(Mandatory = $true)][string[]]$SshArgs,
        [Parameter(Mandatory = $true)][string]$StickHost,
        [Parameter(Mandatory = $true)][string]$RootScriptText,
        [Parameter(Mandatory = $true)][string]$PasswordFile
    )
    # SSH auth via ASKPASS (not stdin).
    # Remote command is ONE string so ` -p '' ` quotes never become an empty PS [string[]] element
    # (that binding error) and we do NOT use sudo -n (non-interactive refuses -S passwords →
    # "sudo: a password is required").
    #
    # Real sudo -S bash -s stdin semantics:
    #   1) sudo reads exactly one line from stdin as the password
    #   2) remaining stdin is the stdin of bash -s (the root script)
    # We send: <password>\n<root-script>
    $scriptLf = ConvertTo-UnixLf $RootScriptText
    $passRaw = [System.IO.File]::ReadAllText($PasswordFile)
    $passOneLine = ($passRaw -replace "(`r`n|`n|`r)+$", '')
    $passRaw = $null
    $utf8 = New-Object System.Text.UTF8Encoding $false
    $passBytes = $utf8.GetBytes($passOneLine + "`n")
    $scriptBytes = $utf8.GetBytes($scriptLf)
    $stdin = New-Object byte[] ($passBytes.Length + $scriptBytes.Length)
    [Array]::Copy($passBytes, 0, $stdin, 0, $passBytes.Length)
    [Array]::Copy($scriptBytes, 0, $stdin, $passBytes.Length, $scriptBytes.Length)
    $passBytes = $null
    # Single remote argv element — empty prompt quotes live inside this string only.
    $remoteCmd = "sudo -S -p '' bash -s"
    $remoteArgv = @($remoteCmd)
    try {
        return Invoke-SshProcess -SshArgs $SshArgs -StickHost $StickHost `
            -RemoteArgv $remoteArgv -StdinBytes $stdin
    }
    finally {
        if ($null -ne $stdin) { [Array]::Clear($stdin, 0, $stdin.Length) }
        $stdin = $null
        $passOneLine = $null
    }
}

function Format-SafeRemoteOutput([string]$Text, [string]$PasswordFile) {
    $scrub = $null
    if (Test-Path -LiteralPath $PasswordFile) {
        $scrub = ([System.IO.File]::ReadAllText($PasswordFile) -replace "(`r`n|`n|`r)+$", '')
    }
    $safe = New-Object System.Collections.Generic.List[string]
    foreach ($ln in ($Text -split "`r?`n")) {
        if ($ln -match '(?i)askpass|SSH_ASKPASS|seed\.bin') { continue }
        if ($null -ne $scrub -and $scrub.Length -gt 0 -and $ln.Contains($scrub)) {
            [void]$safe.Add('<redacted>')
            continue
        }
        if ($ln -match '(?i)bash: line \d+: .+: command not found') { continue }
        [void]$safe.Add($ln)
    }
    $scrub = $null
    return (($safe -join "`n") + "`n")
}

function Get-RootInner([string]$SetMode) {
    if ($SetMode -eq 'SetLab') {
        return @"
set -euo pipefail
mkdir -p /mnt/stickllm-data/stickllm
printf '%s\n' 'https://updates.stickllm.com/v1/lab/manifest.json' > /mnt/stickllm-data/stickllm/update-url
chmod 644 /mnt/stickllm-data/stickllm/update-url
echo WROTE:
cat /mnt/stickllm-data/stickllm/update-url
"@
    }
    return @"
set -euo pipefail
rm -f /mnt/stickllm-data/stickllm/update-url
echo REMOVED update-url default stable
if [ -e /mnt/stickllm-data/stickllm/update-url ]; then echo STILL_PRESENT; ls -la /mnt/stickllm-data/stickllm/update-url; exit 1; fi
"@
}

function Install-MockSsh {
    param([Parameter(Mandatory = $true)][string]$MockDir, [Parameter(Mandatory = $true)][string]$ExpectedPass)
    New-Item -ItemType Directory -Force -Path $MockDir | Out-Null
    $stateDir = Join-Path $MockDir 'state'
    New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
    $env:STICKLLM_MOCK_STATE = $stateDir
    Set-Content -LiteralPath (Join-Path $stateDir 'expected-pass.txt') -Value $ExpectedPass -NoNewline -Encoding Ascii
    Set-Content -LiteralPath (Join-Path $stateDir 'update-url') -Value '' -NoNewline -Encoding Ascii

    $impl = Join-Path $MockDir 'mock-ssh-impl.ps1'
    @'
#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$state = $env:STICKLLM_MOCK_STATE
if ([string]::IsNullOrEmpty($state)) { Write-Error 'STICKLLM_MOCK_STATE unset'; exit 99 }
$log = Join-Path $state 'ssh-argv.log'
$argvLine = ($args | ForEach-Object { if ($_ -eq '') { '<EMPTY>' } else { $_ } }) -join ' '
Add-Content -LiteralPath $log -Value $argvLine -Encoding UTF8
if ($argvLine -match '<EMPTY>') {
    Write-Output 'MOCK_FAIL: empty argv token'
    exit 11
}
$expected = [System.IO.File]::ReadAllText((Join-Path $state 'expected-pass.txt'))
$urlFile = Join-Path $state 'update-url'
$stdin = [Console]::OpenStandardInput()
$ms = New-Object System.IO.MemoryStream
$stdin.CopyTo($ms)
$bytes = $ms.ToArray()
$utf8 = New-Object System.Text.UTF8Encoding $false
$text = $utf8.GetString($bytes)

# Find remote command markers in argv
$joined = $argvLine
# Model real sudo: -n (non-interactive) refuses password auth even with -S.
if ($joined -match '(^|[\s"])-n([\s"]|$)' -and $joined -match 'sudo') {
    Write-Output 'sudo: a password is required'
    exit 1
}
if ($joined -match 'sudo' -and $joined -match '-S' -and $joined -match 'bash -s') {
    $nl = $text.IndexOf("`n")
    if ($nl -lt 0) { Write-Output 'MOCK_FAIL: no password newline'; exit 12 }
    $pass = $text.Substring(0, $nl)
    $script = $text.Substring($nl + 1)
    if ($pass -ne $expected) {
        Write-Output 'Sorry, try again.'
        exit 1
    }
    if ($script.Contains($expected)) {
        Write-Output 'MOCK_FAIL: password leaked into bash -s script body'
        exit 13
    }
    if ($script -notmatch 'lab/manifest\.json') {
        Write-Output 'MOCK_FAIL: lab URL missing from root script'
        exit 14
    }
    # Simulate write (sudo consumed password line; bash -s got only $script)
    [System.IO.File]::WriteAllText($urlFile, "https://updates.stickllm.com/v1/lab/manifest.json`n")
    Write-Output '=== before ==='
    Write-Output 'ABSENT'
    Write-Output '=== write ==='
    Write-Output 'WROTE:'
    Write-Output 'https://updates.stickllm.com/v1/lab/manifest.json'
    Write-Output '=== after ==='
    Write-Output 'PRESENT'
    Write-Output 'https://updates.stickllm.com/v1/lab/manifest.json'
    Write-Output '=== DONE ==='
    exit 0
}
if ($joined -match 'bash -s') {
    # Show path — script only on stdin, no password line
    if ($text.StartsWith($expected + "`n")) {
        Write-Output 'MOCK_FAIL: password prefixed onto bash -s (old bug)'
        exit 15
    }
    Write-Output '=== whoami / version markers ==='
    Write-Output 'stickllm-test'
    Write-Output 'build-kind=lab'
    Write-Output '=== update-url file ==='
    $cur = ''
    if (Test-Path -LiteralPath $urlFile) { $cur = [System.IO.File]::ReadAllText($urlFile).Trim() }
    if ([string]::IsNullOrWhiteSpace($cur)) {
        Write-Output 'ABSENT (default stable channel)'
    } else {
        Write-Output 'PRESENT:'
        Write-Output $cur
    }
    Write-Output '=== DONE show ==='
    exit 0
}
Write-Output "MOCK_FAIL: unrecognized remote argv: $joined"
exit 16
'@ | Set-Content -LiteralPath $impl -Encoding UTF8

    $sshCmd = Join-Path $MockDir 'ssh.cmd'
    $scpCmd = Join-Path $MockDir 'scp.cmd'
    @(
        '@echo off'
        "powershell -NoProfile -ExecutionPolicy Bypass -File `"$impl`" %*"
    ) | Set-Content -LiteralPath $sshCmd -Encoding ASCII
    @(
        '@echo off'
        'echo MOCK_SCP_OK'
        'exit /b 0'
    ) | Set-Content -LiteralPath $scpCmd -Encoding ASCII

    $script:SshBin = $sshCmd
    $script:ScpBin = $scpCmd
    return $stateDir
}

function Test-RemoteArgvBinding {
    function _BindTest {
        param([Parameter(Mandatory = $true)][string[]]$RemoteArgv)
        return $RemoteArgv.Length
    }
    try {
        $null = _BindTest -RemoteArgv @('sudo', '-S', '-p', '', 'bash', '-s')
        Write-Host 'NOTE: inline empty string did not throw in this PS build; still forbidden by policy.'
    }
    catch {
        Write-Host 'OK: inline empty -p "" RemoteArgv throws as expected in PS 5.1'
    }
    # Good form: one string containing the empty prompt quotes (not a separate empty element).
    $good = @("sudo -S -p '' bash -s")
    $n = _BindTest -RemoteArgv $good
    if ($n -ne 1) { Fail "good RemoteArgv length $n (want 1)" }
    if ($good[0] -match '(^|[\s''"])-n([\s''"]|$)') { Fail 'good remote cmd must not contain -n' }
    Write-Host "OK: single-string remote cmd binds: $($good[0])"
    return $true
}

# ---- SelfTest: mock ssh, no real stick / F10 ----
if ($SelfTest) {
    Write-Host '=== SelfTest (mock ssh, fake password, no stick) ==='
    $null = Test-RemoteArgvBinding

    $mockDir = Join-Path $env:TEMP ('stick-updurl-mock-' + [guid]::NewGuid().ToString('N'))
    $mockPass = 'mock-only-not-a-real-f10-password'
    try {
        $stateDir = Install-MockSsh -MockDir $MockDir -ExpectedPass $mockPass
        if ([string]::IsNullOrWhiteSpace($StickIp)) { $StickIp = '10.0.0.165' }
        if ([string]::IsNullOrWhiteSpace($Version)) { $Version = '0.8.24' }
        if ([string]::IsNullOrWhiteSpace($Mode) -or $Mode -eq 'Show') {
            # run both paths below regardless of -Mode
        }
        $sshUser = Resolve-StickUser
        $Stick = "${sshUser}@${StickIp}"
        $rootMethod = Resolve-RootMethod
        if ($rootMethod -ne 'PasswordSudo') {
            Fail "SelfTest expects PasswordSudo for $Version (got $rootMethod)"
        }

        $askPassFile = Join-Path $env:TEMP ('stick-updurl-ask-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
        $passFile = Join-Path $env:TEMP ('stick-updurl-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
        Set-Content -LiteralPath $passFile -Value $mockPass -NoNewline -Encoding Ascii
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

        Write-Host '--- SelfTest Show ---'
        $showRemote = "echo show-ok`n"
        $showRes = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $showRemote
        if ($showRes.ExitCode -ne 0) { Fail "Show mock exit $($showRes.ExitCode): $($showRes.Output)" }
        if ($showRes.Output -match 'MOCK_FAIL|password prefixed') { Fail "Show mock bad: $($showRes.Output)" }
        Write-Host 'Show mock OK'

        Write-Host '--- SelfTest SetLab PasswordSudo ---'
        $rootLf = (ConvertTo-UnixLf (Get-RootInner 'SetLab')).TrimEnd()
        $sudoScript = @"
set -euo pipefail
echo '=== before ==='
echo ABSENT
echo '=== write ==='
$rootLf
echo '=== after ==='
echo PRESENT
echo '=== DONE ==='
"@
        $setRes = Invoke-RemotePasswordSudoBashS -SshArgs $sshBase -StickHost $Stick `
            -RootScriptText $sudoScript -PasswordFile $passFile
        $safeOut = Format-SafeRemoteOutput -Text $setRes.Output -PasswordFile $passFile
        if ($setRes.ExitCode -ne 0) { Fail "SetLab mock exit $($setRes.ExitCode): $safeOut" }
        if ($safeOut -match 'MOCK_FAIL') { Fail "SetLab mock fail: $safeOut" }
        if ($safeOut -match [regex]::Escape($mockPass)) { Fail 'password appeared in scrubbed output' }
        if ($setRes.Arguments -match "(^|[\s""'])-n([\s""']|$)") {
            Fail "sudo -n must not appear (non-interactive blocks -S): $($setRes.Arguments)"
        }
        if ($setRes.Arguments -match "sudo -S -p '' bash -s" -or $setRes.Arguments -match 'sudo -S -p') {
            Write-Host "argv OK: $($setRes.Arguments)"
        }
        else {
            Fail "bad ssh arguments (want sudo -S -p '' bash -s as one string): $($setRes.Arguments)"
        }
        if ($setRes.Arguments -match '<EMPTY>') {
            Fail 'empty argv token still present'
        }

        # Prove mock models real sudo -n refusal (would have been today's bug).
        Write-Host '--- SelfTest mock rejects sudo -n ---'
        $badN = Invoke-SshProcess -SshArgs $sshBase -StickHost $Stick `
            -RemoteArgv @('sudo', '-S', '-n', 'bash', '-s') -StdinBytes ([Text.Encoding]::UTF8.GetBytes($mockPass + "`n" + "echo hi`n"))
        if ($badN.ExitCode -eq 0 -or $badN.Output -notmatch 'password is required') {
            Fail "mock should refuse sudo -n; got exit=$($badN.ExitCode) out=$($badN.Output)"
        }
        Write-Host 'OK: mock returns "sudo: a password is required" when -n is present'
        $written = [System.IO.File]::ReadAllText((Join-Path $stateDir 'update-url')).Trim()
        if ($written -ne $LabUrl) { Fail "mock state update-url=$written" }
        Write-Host 'SetLab PasswordSudo mock OK'
        Write-Host (Format-SafeRemoteOutput -Text $setRes.Output -PasswordFile $passFile)

        # BreakGlass path smoke: missing grant → exit 2 help (no ssh)
        Write-Host '--- SelfTest BreakGlass missing grant (help only) ---'
        $bgVersion = '0.8.25'
        $Method = 'BreakGlass'
        $Version = $bgVersion
        if ((Resolve-RootMethod) -ne 'BreakGlass') { Fail 'BreakGlass resolve failed' }
        if (Test-Path -LiteralPath $GrantPath) {
            Write-Host 'Grant file exists on disk; skipping missing-grant exit check.'
        }
        else {
            Write-Host 'OK: would exit 2 with grant help (grant absent)'
        }

        Write-Host '=== SelfTest PASS ==='
        exit 0
    }
    finally {
        Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $mockDir -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
        Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
        Remove-Item Env:STICKLLM_MOCK_STATE -ErrorAction SilentlyContinue
    }
}

# ---- Normal (Nink) path ----
if ([string]::IsNullOrWhiteSpace($StickIp)) {
    Fail 'StickIp is required (unless -SelfTest).'
}
if ($StickIp -notmatch '^\d{1,3}(\.\d{1,3}){3}$') {
    Fail 'StickIp must be an IPv4 address you got from Nink (no probing).'
}
if ([string]::IsNullOrWhiteSpace($Mode)) {
    Fail 'Mode is required: Show|SetLab|SetProd'
}

$sshUser = Resolve-StickUser
$Stick = "${sshUser}@${StickIp}"
$rootMethod = if ($Mode -eq 'Show') { 'n/a' } else { Resolve-RootMethod }

Write-Host '=== StickLLM update-url (lab / prod) ==='
Write-Host "Stick:   $Stick"
Write-Host "Mode:    $Mode"
Write-Host "Method:  $rootMethod"
Write-Host "Lab URL: $LabUrl"
Write-Host "File:    $UrlFile"
Write-Host ''
Write-Host 'TRUST: Lab 0.8.29 is prod-2026-12-signed. Sticks from v0.8.18 with that key accept it.'
Write-Host '  About on 0.8.24 does not show lab/prod — confirm with Show / cat update-url + stickllm-updater check.'
Write-Host ''

$askPassFile = Join-Path $env:TEMP ('stick-updurl-ask-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-updurl-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
try {
    if (-not [string]::IsNullOrWhiteSpace($PasswordFile)) {
        if (-not (Test-Path -LiteralPath $PasswordFile)) { Fail 'PasswordFile not found' }
        Copy-Item -LiteralPath $PasswordFile -Destination $passFile -Force
    }
    else {
        $secure = Read-Host -AsSecureString "$sshUser SSH password (F10; once)"
        if ($null -eq $secure -or $secure.Length -eq 0) {
            Fail 'empty password'
        }
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try {
            $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        }
        finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
        Set-Content -LiteralPath $passFile -Value $plain -NoNewline -Encoding Ascii
        $plain = $null
    }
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

    $showRemote = @'
set -u
echo "=== whoami / version markers ==="
whoami
hostname
date -Is 2>/dev/null || date
echo -n "build-kind="; cat /etc/stickllm/build-kind 2>/dev/null || echo MISSING
echo -n "stickllm.json="; grep -E '"version"|"commit"' /opt/stickllm/ui/stickllm.json 2>/dev/null | head -5 || true
echo -n "update-pubkey key_id="; grep -E '"key_id"' /usr/local/share/stickllm/update-pubkey.json 2>/dev/null | head -2 || echo MISSING
echo -n "break-glass helper="; test -x /usr/local/sbin/stickllm-break-glass && echo PRESENT || echo ABSENT
echo "=== update-url file ==="
if [ -r /mnt/stickllm-data/stickllm/update-url ]; then
  echo "PRESENT:"
  cat /mnt/stickllm-data/stickllm/update-url
else
  echo "ABSENT (default stable channel)"
fi
echo "=== sudo ALL? (0.8.24 yes / 0.8.25+ no) ==="
sudo -n true 2>/dev/null && echo "sudo -n true: OK (NOPASSWD something)" || echo "sudo -n true: no"
echo "=== stickllm-updater ==="
stickllm-updater status 2>/dev/null || true
sudo -n stickllm-updater status 2>/dev/null || true
echo "=== DONE show ==="
'@

    if ($Mode -eq 'Show') {
        Write-Host 'Running read-only show…'
        $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $showRemote
        Write-Host $res.Output
        Write-Host "exit=$($res.ExitCode)"
        if ($res.ExitCode -ne 0) {
            Write-Host 'Non-zero exit — dump still shown. Check user/version/IP/password.' -ForegroundColor Yellow
        }
        exit $res.ExitCode
    }

    $rootLf = (ConvertTo-UnixLf (Get-RootInner $Mode)).TrimEnd()

    if ($rootMethod -eq 'PasswordSudo') {
        Write-Host 'Using F10 password sudo (no break-glass grant). Works on 0.8.24 and older.'
        Write-Host "Pipe layout: SSH ASKPASS for login; remote ``sudo -S -p '' bash -s``; stdin = password line then root script."
        $sudoScript = @"
set -euo pipefail
echo '=== before ==='
if [ -r /mnt/stickllm-data/stickllm/update-url ]; then echo PRESENT; cat /mnt/stickllm-data/stickllm/update-url; else echo ABSENT; fi
echo '=== write ==='
$rootLf
echo '=== after ==='
if [ -r /mnt/stickllm-data/stickllm/update-url ]; then echo PRESENT; cat /mnt/stickllm-data/stickllm/update-url; else echo ABSENT_stable_default; fi
grep -E '"key_id"' /usr/local/share/stickllm/update-pubkey.json 2>/dev/null | head -2 || true
echo 'Next: sudo stickllm-updater check  (expect available 0.8.29 on lab URL)'
echo '=== DONE ==='
"@
        $res = Invoke-RemotePasswordSudoBashS -SshArgs $sshBase -StickHost $Stick `
            -RootScriptText $sudoScript -PasswordFile $passFile
        Write-Host (Format-SafeRemoteOutput -Text $res.Output -PasswordFile $passFile)
        Write-Host "exit=$($res.ExitCode)"
        if ($res.ExitCode -ne 0) {
            Write-Host 'sudo write failed. Wrong F10 password, not test-mode, or 0.8.25+ (use -Method BreakGlass).' -ForegroundColor Yellow
        }
        exit $res.ExitCode
    }

    if (-not (Test-Path -LiteralPath $GrantPath)) {
        Write-GrantHelp
        exit 2
    }

    $remoteGrant = '/tmp/stickllm-updurl-grant.json'
    Write-Host "Uploading grant → ${Stick}:${remoteGrant}"
    $scpArgs = New-Object System.Collections.Generic.List[string]
    foreach ($a in $sshBase) { [void]$scpArgs.Add($a) }
    [void]$scpArgs.Add($GrantPath)
    [void]$scpArgs.Add("${Stick}:${remoteGrant}")
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:ScpBin
    $psi.Arguments = Format-ProcessArguments $scpArgs
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    foreach ($key in @('SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE', 'DISPLAY', 'PATH', 'SystemRoot', 'USERPROFILE', 'HOME')) {
        $val = [Environment]::GetEnvironmentVariable($key)
        if (-not [string]::IsNullOrEmpty($val)) { $psi.EnvironmentVariables[$key] = $val }
    }
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    [void]$p.Start()
    $null = $p.StandardOutput.ReadToEnd()
    $err = $p.StandardError.ReadToEnd()
    $p.WaitForExit()
    if ($p.ExitCode -ne 0) {
        Fail "scp grant failed (exit $($p.ExitCode)): $err"
    }

    $redeemRemote = @"
set -euo pipefail
echo '=== before ==='
if [ -r /mnt/stickllm-data/stickllm/update-url ]; then echo PRESENT; cat /mnt/stickllm-data/stickllm/update-url; else echo ABSENT; fi
if [ ! -x /usr/local/sbin/stickllm-break-glass ]; then
  echo 'ERROR: stickllm-break-glass missing on this stick (pre-0.8.28). Use -Method PasswordSudo instead.'
  exit 3
fi
cat > /tmp/stickllm-updurl-root.sh <<'ROOT_EOF'
$rootLf
ROOT_EOF
chmod 700 /tmp/stickllm-updurl-root.sh
echo '=== redeem break-glass (root_shell_boxed) ==='
sudo -n /usr/local/sbin/stickllm-break-glass redeem $remoteGrant < /tmp/stickllm-updurl-root.sh
rc=`$?
rm -f $remoteGrant /tmp/stickllm-updurl-root.sh
echo "redeem_rc=`$rc"
echo '=== after ==='
if [ -r /mnt/stickllm-data/stickllm/update-url ]; then echo PRESENT; cat /mnt/stickllm-data/stickllm/update-url; else echo ABSENT_stable_default; fi
grep -E '"key_id"' /usr/local/share/stickllm/update-pubkey.json 2>/dev/null | head -2 || true
echo '=== DONE ==='
exit `$rc
"@

    Write-Host 'Redeeming grant and applying update-url change…'
    $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $redeemRemote
    Write-Host (Format-SafeRemoteOutput -Text $res.Output -PasswordFile $passFile)
    Write-Host "exit=$($res.ExitCode)"
    if ($res.ExitCode -ne 0) {
        Write-Host 'Redeem/write failed. Grant expired/spent, wrong stick-id/version/kind, no break-glass on stick, or BG2 NOPASSWD missing.' -ForegroundColor Yellow
    }
    exit $res.ExitCode
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
}
