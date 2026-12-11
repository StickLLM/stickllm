@echo off
setlocal
REM StickLLM Update Admin — localhost only (127.0.0.1). Process: docs/UPDATE-SHIP.md.
REM Runs the checkout this bat lives in (never a hard-coded path). The Desktop shortcut must point
REM at this file inside the canonical main worktree, so the Desktop can never hold a second copy.
set "REPO=%~dp0..\.."
for %%I in ("%REPO%") do set "REPO=%%~fI"
set "PY=C:\Python314\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "%REPO%\tools\update-admin\static\index.html" (
  echo ERROR: missing %REPO%\tools\update-admin\static\index.html
  pause
  exit /b 1
)
echo %REPO% | findstr /i "OneDrive" >nul && (
  echo ERROR: %REPO% is under OneDrive. Use the local-disk main worktree.
  pause
  exit /b 1
)

cd /d "%REPO%"
REM Signing must use main: the guards and min-from rule live in this checkout's scripts.
set "BR="
for /f "delims=" %%B in ('git branch --show-current 2^>nul') do set "BR=%%B"
if /i not "%BR%"=="main" if not "%STICKLLM_ADMIN_ANY_BRANCH%"=="1" (
  echo ERROR: %REPO% is on branch "%BR%", not main.
  echo Update Admin signs only from the main worktree. See docs/UPDATE-SHIP.md.
  pause
  exit /b 1
)
git status --porcelain --untracked-files=no -- scripts tools overlay checksums | findstr /r "." >nul && (
  echo ERROR: %REPO% has local changes in scripts/tools/overlay/checksums. Commit or discard them first.
  pause
  exit /b 1
)
git fetch -q origin main 2>nul || echo WARNING: could not reach GitHub to check for a newer main.
set "BEHIND=0"
for /f %%C in ('git rev-list --count HEAD..origin/main 2^>nul') do set "BEHIND=%%C"
if not "%BEHIND%"=="0" if /i "%BR%"=="main" (
  echo ERROR: this main is %BEHIND% commit^(s^) behind GitHub. Run:  git -C "%REPO%" pull --ff-only
  pause
  exit /b 1
)
for /f "delims=" %%H in ('git log -1 --format^="%%h %%cs %%s"') do echo Repo: %REPO%  [%BR% %%H]

REM Stop any stale Admin still bound to 8765 (old in-memory routes → plain 404).
echo Stopping any previous Update Admin on port 8765...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$pids = @(); Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $pids += $_.OwningProcess }; Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*tools\update-admin\server.py*' -or $_.CommandLine -like '*tools/update-admin/server.py*' } | ForEach-Object { $pids += $_.ProcessId }; $pids = $pids | Select-Object -Unique; foreach ($id in $pids) { if ($id -and $id -ne 0) { Write-Host ('  taskkill PID ' + $id); Stop-Process -Id $id -Force -ErrorAction SilentlyContinue } }"
timeout /t 1 /nobreak >nul

echo.
echo Starting StickLLM Update Admin on http://127.0.0.1:8765/
echo Close this window to stop the server.
echo.
"%PY%" "%REPO%\tools\update-admin\server.py"
echo.
pause
