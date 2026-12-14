#Requires -Version 5.1
<#
.SYNOPSIS
  Lab: why qwengine works in Direct Chat but not Agent Zero (no secrets).

.DESCRIPTION
  One password. One SSH via Invoke-RemoteBashS (LF stdin). Captures active
  engine / loaded model, A0 container model settings (name/provider/api_base,
  redacted), recent A0 + gateway + qwengine log tails, and a loopback
  /v1/chat/completions shaped like A0 (model id from /v1/models, api_key
  dummy, no tools then with a tiny tools stub). Writes
    D:\stickllm-build\a0-qwen-diag-output.txt
  Never prints the SSH password.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\a0-qwen-diag.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Stick = 'stickllm-test@10.0.0.165'
$OutFile = 'D:\stickllm-build\a0-qwen-diag-output.txt'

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

Write-Host '=== A0 + qwengine diagnostic (Direct Chat OK / A0 not) ==='
Write-Host 'Output: D:\stickllm-build\a0-qwen-diag-output.txt'
Write-Host 'No secrets printed. You type the SSH password yourself.'

$secure = Read-Host -AsSecureString 'stickllm-test SSH password (once)'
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
$askPassFile = Join-Path $env:TEMP ('stick-a0-qwen-ask-{0}.cmd' -f [guid]::NewGuid().ToString('N'))
$passFile = Join-Path $env:TEMP ('stick-a0-qwen-pass-{0}.txt' -f [guid]::NewGuid().ToString('N'))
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

    $remote = @'
set -u
redact() {
  # Drop lines that look like secrets; keep keys/structure.
  sed -E \
    -e 's/(api[_-]?key["=: ]+)[^"[:space:]]+/\1<redacted>/Ig' \
    -e 's/(Authorization:[[:space:]]*Bearer[[:space:]]+)[^[:space:]]+/\1<redacted>/Ig' \
    -e 's/(password|passphrase|token|secret)([=: ]+)[^[:space:]]+/\1\2<redacted>/Ig' \
    -e 's/"API_KEY_[^"]+"[[:space:]]*:[[:space:]]*"[^"]*"/"API_KEY_…":"<redacted>"/g'
}

echo "=== HOST / TIME ==="
hostname
date -Is 2>/dev/null || date
whoami
echo "=== SERVICES ==="
systemctl is-active stickllm-agent.service stickllm-exp-engine.service stickllm-llama.service stickllm-gateway.service 2>&1 || true
systemctl is-active stickllm-dockerd.service 2>&1 || true

echo "=== ACTIVE ENGINE / MODEL.ENV (no secrets) ==="
AE=/var/lib/stickllm/experimental/active-engine.json
ME=/run/stickllm/model.env
if [ -f "$AE" ]; then
  echo "--- active-engine.json ---"
  python3 - <<'PY' "$AE" 2>/dev/null || cat "$AE"
import json,sys
p=sys.argv[1]
d=json.load(open(p,encoding="utf-8"))
keep=("engine","model_key","model_dir","max_context","tag","dest","root","card_bus","note")
print(json.dumps({k:d.get(k) for k in keep if k in d}, indent=2))
PY
else
  echo "active-engine.json=MISSING"
fi
if [ -f "$ME" ]; then
  echo "--- model.env (engine/model keys only) ---"
  grep -E '^(STICKLLM_ENGINE|STICKLLM_MODEL|STICKLLM_MODEL_ID|STICKLLM_MODEL_NAME|STICKLLM_CTX|STICKLLM_CTX_SIZE|STICKLLM_QWENGINE|STICKLLM_MMPROJ)=' "$ME" 2>/dev/null || true
else
  echo "model.env=MISSING"
fi

echo "=== :8080 HEALTH / MODELS ==="
curl -sS --max-time 3 -o /tmp/a0q-health.txt -w "health_http=%{http_code}\n" http://127.0.0.1:8080/health 2>&1 || echo "health_fail"
head -c 200 /tmp/a0q-health.txt 2>/dev/null; echo
curl -sS --max-time 5 -o /tmp/a0q-models.json -w "models_http=%{http_code}\n" http://127.0.0.1:8080/v1/models 2>&1 || echo "models_fail"
python3 - <<'PY' 2>/dev/null || head -c 400 /tmp/a0q-models.json
import json
try:
  d=json.load(open("/tmp/a0q-models.json",encoding="utf-8"))
except Exception as e:
  print("models_parse_error",e); raise SystemExit
rows=d.get("data") or []
print("models_count=",len(rows))
for m in rows[:5]:
  if isinstance(m,dict):
    print("model_id=",m.get("id"),"ctx=",m.get("context_length") or m.get("max_model_len") or (m.get("meta") or {}).get("n_ctx"))
PY

echo "=== A0 CONTAINER ==="
CID=$(docker ps -q --filter name=stickllm-agent-zero 2>/dev/null | head -1 || true)
echo "container_id=${CID:-NONE}"
if [ -n "${CID:-}" ]; then
  docker inspect "$CID" --format 'ExitCode={{.State.ExitCode}} Status={{.State.Status}} OOM={{.State.OOMKilled}}' 2>&1 || true
  echo "--- A0 settings model fields (redacted) ---"
  docker exec "$CID" python3 - <<'PY' 2>/dev/null | redact || echo "settings_read_fail"
import json, os
from pathlib import Path
cands = [
  Path("/a0/usr/settings.json"),
  Path("/git/agent-zero/usr/settings.json"),
]
for p in cands:
  if p.is_file():
    d=json.loads(p.read_text(encoding="utf-8", errors="replace"))
    keys=[k for k in d if "model" in k.lower() or k.endswith("_kwargs") or "api_base" in k.lower() or "provider" in k.lower()]
    out={k:d.get(k) for k in sorted(keys)}
    print("settings_path=",p)
    print(json.dumps(out, indent=2)[:4000])
    break
else:
  print("settings.json=MISSING")
cfg=Path("/a0/usr/model-config/config.json")
if not cfg.is_file():
  cfg=Path("/git/agent-zero/usr/model-config/config.json")
if cfg.is_file():
  d=json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
  print("plugin_config=",cfg)
  for sec in ("chat_model","utility_model","embedding_model","browser_model"):
    slot=d.get(sec) if isinstance(d,dict) else None
    if isinstance(slot,dict):
      print(sec, "provider=",slot.get("provider"),"name=",slot.get("name"),"api_base=",slot.get("api_base"),"ctx=",slot.get("ctx_length"))
      kw=slot.get("kwargs") if isinstance(slot.get("kwargs"),dict) else {}
      print(sec,"kwargs_keys=",sorted(kw.keys())[:20])
      for k in ("top_k","temperature","enable_thinking","max_tokens","timeout"):
        if k in kw: print(sec,k,"=",kw.get(k))
pres=Path("/a0/usr/model-config/presets.yaml")
if not pres.is_file():
  pres=Path("/git/agent-zero/usr/model-config/presets.yaml")
if pres.is_file():
  t=pres.read_text(encoding="utf-8", errors="replace")
  print("--- presets.yaml (first 80 lines) ---")
  print("\n".join(t.splitlines()[:80]))
PY
  echo "--- agent-model-sync.json ---"
  cat /run/stickllm/agent-model-sync.json 2>/dev/null || echo "(missing)"
fi

echo "=== DIRECT GATEWAY-SHAPED CALL (like A0, no tools) ==="
MID=$(python3 - <<'PY' 2>/dev/null || true
import json
try:
  d=json.load(open("/tmp/a0q-models.json",encoding="utf-8"))
  for m in d.get("data") or []:
    if isinstance(m,dict) and m.get("id"):
      print(m["id"]); break
except Exception:
  pass
PY
)
echo "served_model_id=${MID:-EMPTY}"
# A0 uses 172.30.0.1:8080/v1 from the container; host loopback is the same engine.
BODY1='{"model":"'"${MID:-qwen4-35b-a3b}"'","messages":[{"role":"user","content":"Reply with exactly: pong"}],"max_tokens":16,"temperature":0.2,"stream":false}'
echo "POST /v1/chat/completions (no tools, top_k omitted)"
curl -sS --max-time 60 -o /tmp/a0q-chat1.json -w "chat1_http=%{http_code}\n" \
  -H 'Content-Type: application/json' -H 'Authorization: Bearer dummy' \
  -d "$BODY1" http://127.0.0.1:8080/v1/chat/completions 2>&1 || echo "chat1_fail"
python3 - <<'PY' 2>/dev/null || head -c 500 /tmp/a0q-chat1.json
import json
d=json.load(open("/tmp/a0q-chat1.json",encoding="utf-8"))
if "error" in d:
  print("chat1_error=",json.dumps(d.get("error"))[:500])
else:
  ch=(d.get("choices") or [{}])[0]
  msg=(ch.get("message") or {})
  print("chat1_content_len=",len(str(msg.get("content") or "")))
  print("chat1_content_preview=",repr(str(msg.get("content") or "")[:120]))
  if msg.get("reasoning_content") or msg.get("reasoning"):
    print("chat1_has_reasoning=1")
PY

echo "=== A0-SHAPED CALL WITH top_k=40 (QWTOPK1 class; A0 bypasses gateway clamp) ==="
BODY2='{"model":"'"${MID:-qwen4-35b-a3b}"'","messages":[{"role":"user","content":"hi"}],"max_tokens":8,"top_k":40,"stream":false}'
curl -sS --max-time 30 -o /tmp/a0q-chat2.json -w "chat2_topk40_http=%{http_code}\n" \
  -H 'Content-Type: application/json' -H 'Authorization: Bearer dummy' \
  -d "$BODY2" http://127.0.0.1:8080/v1/chat/completions 2>&1 || echo "chat2_fail"
python3 - <<'PY' 2>/dev/null || head -c 400 /tmp/a0q-chat2.json
import json
d=json.load(open("/tmp/a0q-chat2.json",encoding="utf-8"))
err=d.get("error")
print("chat2_error=", json.dumps(err)[:400] if err else "none")
PY

echo "=== A0-SHAPED CALL WITH tools stub ==="
BODY3='{"model":"'"${MID:-qwen4-35b-a3b}"'","messages":[{"role":"user","content":"Say hi"}],"max_tokens":32,"stream":false,"tools":[{"type":"function","function":{"name":"ping","description":"noop","parameters":{"type":"object","properties":{}}}}]}'
curl -sS --max-time 60 -o /tmp/a0q-chat3.json -w "chat3_tools_http=%{http_code}\n" \
  -H 'Content-Type: application/json' -H 'Authorization: Bearer dummy' \
  -d "$BODY3" http://127.0.0.1:8080/v1/chat/completions 2>&1 || echo "chat3_fail"
python3 - <<'PY' 2>/dev/null || head -c 500 /tmp/a0q-chat3.json
import json
d=json.load(open("/tmp/a0q-chat3.json",encoding="utf-8"))
if d.get("error"):
  print("chat3_error=",json.dumps(d.get("error"))[:500])
else:
  ch=(d.get("choices") or [{}])[0]
  msg=(ch.get("message") or {})
  print("chat3_content_preview=",repr(str(msg.get("content") or "")[:120]))
  print("chat3_tool_calls=",bool(msg.get("tool_calls")))
PY

echo "=== WRONG MODEL NAME (stale A0 GGUF path style) ==="
BODY4='{"model":"/mnt/stickllm-data/models/stale.gguf","messages":[{"role":"user","content":"hi"}],"max_tokens":8,"stream":false}'
curl -sS --max-time 20 -o /tmp/a0q-chat4.json -w "chat4_stale_http=%{http_code}\n" \
  -H 'Content-Type: application/json' -H 'Authorization: Bearer dummy' \
  -d "$BODY4" http://127.0.0.1:8080/v1/chat/completions 2>&1 || echo "chat4_fail"
python3 - <<'PY' 2>/dev/null || head -c 300 /tmp/a0q-chat4.json
import json
d=json.load(open("/tmp/a0q-chat4.json",encoding="utf-8"))
print("chat4_error=", json.dumps(d.get("error"))[:400] if d.get("error") else "none")
PY

echo "=== LOG TAILS (redacted) ==="
echo "--- journal stickllm-agent (80) ---"
journalctl -u stickllm-agent.service -n 80 --no-pager 2>&1 | redact | tail -80 || true
echo "--- journal stickllm-exp-engine (60) ---"
journalctl -u stickllm-exp-engine.service -n 60 --no-pager 2>&1 | redact | tail -60 || true
echo "--- qwengine.log tail ---"
for f in /var/log/stickllm/qwengine.log /run/stickllm/qwengine.log /var/lib/stickllm/experimental/qwengine.log; do
  if [ -f "$f" ]; then echo "file=$f"; tail -n 80 "$f" | redact; break; fi
done
echo "--- docker logs agent-zero (120) ---"
if [ -n "${CID:-}" ]; then
  docker logs --tail 120 "$CID" 2>&1 | redact || true
fi
echo "--- a0-init.log tail ---"
if [ -n "${CID:-}" ]; then
  docker exec "$CID" sh -c 'tail -n 80 /tmp/a0-init.log 2>/dev/null || true' 2>&1 | redact || true
fi
echo "=== CODE MARKERS (sync-model after qwengine?) ==="
CTRL=/usr/local/bin/stickllm-control
echo -n "control_has_a0qw1_comment="; grep -c 'A0QW1' "$CTRL" 2>/dev/null || echo 0
python3 - <<'PY'
from pathlib import Path
p=Path("/usr/local/bin/stickllm-control")
t=p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
# Rough: does experimental_qwengine_model_activate spawn sync-model?
i=t.find("def experimental_qwengine_model_activate")
j=t.find("\ndef experimental_qwengine_model_download", i+1) if i>=0 else -1
chunk=t[i:j] if i>=0 and j>i else ""
print("activate_has_sync_model=", "sync-model" in chunk)
i2=t.find("def _experimental_set_default_qwengine")
j2=t.find("\ndef experimental_status", i2+1) if i2>=0 else -1
chunk2=t[i2:j2] if i2>=0 and j2>i2 else ""
print("set_default_qw_has_sync_model=", "sync-model" in chunk2)
print("ninfer_load_has_sync_model=", t.count('sync-model')>=1)
PY
echo "=== DONE ==="
'@

    Write-Host 'Running remote dump (one SSH)…'
    $res = Invoke-RemoteBashS -SshArgs $sshBase -StickHost $Stick -ScriptText $remote
    $text = $res.Output
    if ([string]::IsNullOrWhiteSpace($text)) {
        $text = "(empty remote output; exit=$($res.ExitCode))"
    }
    # Never persist askpass residue into the report
    $safe = New-Object System.Collections.Generic.List[string]
    foreach ($ln in ($text -split "`r?`n")) {
        if ($ln -match '(?i)password|askpass|SSH_ASKPASS') { continue }
        [void]$safe.Add($ln)
    }
    $outText = ($safe -join "`n") + "`n"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutFile) | Out-Null
    Set-Content -LiteralPath $OutFile -Value $outText -Encoding utf8
    Write-Host $outText
    Write-Host "Wrote $OutFile (exit=$($res.ExitCode))"
    if ($res.ExitCode -ne 0) {
        Write-Host "Remote exit non-zero — dump still written for RCA." -ForegroundColor Yellow
    }
}
finally {
    Remove-Item -LiteralPath $passFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS -ErrorAction SilentlyContinue
    Remove-Item Env:SSH_ASKPASS_REQUIRE -ErrorAction SilentlyContinue
}
