@echo off
setlocal
REM StickLLM Update Admin — localhost only (127.0.0.1)
REM Launcher: always runs the local-disk worktree copy (not OneDrive).
set "REPO=C:\Users\peter\stickllm-v0812-int-wt"
set "PY=C:\Python314\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "%REPO%\tools\update-admin\server.py" (
  echo ERROR: repo not found at %REPO%
  echo Edit this bat to point at your stickllm worktree on local disk ^(not OneDrive^).
  pause
  exit /b 1
)
if not exist "%REPO%\tools\update-admin\static\index.html" (
  echo ERROR: missing %REPO%\tools\update-admin\static\index.html
  pause
  exit /b 1
)

REM Stop any stale Admin still bound to 8765 (old in-memory routes → plain 404).
echo Stopping any previous Update Admin on port 8765...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$pids = @(); Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $pids += $_.OwningProcess }; Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*tools\update-admin\server.py*' -or $_.CommandLine -like '*tools/update-admin/server.py*' } | ForEach-Object { $pids += $_.ProcessId }; $pids = $pids | Select-Object -Unique; foreach ($id in $pids) { if ($id -and $id -ne 0) { Write-Host ('  taskkill PID ' + $id); Stop-Process -Id $id -Force -ErrorAction SilentlyContinue } }"
timeout /t 1 /nobreak >nul

cd /d "%REPO%"
echo.
echo Starting StickLLM Update Admin on http://127.0.0.1:8765/
echo Close this window to stop the server.
echo.
"%PY%" "%REPO%\tools\update-admin\server.py"
echo.
pause
