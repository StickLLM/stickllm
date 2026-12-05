@echo off
setlocal
REM StickLLM Update Admin — localhost only (127.0.0.1)
set "REPO=C:\Users\peter\stickllm-v0812-int-wt"
set "PY=C:\Python314\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "%REPO%\tools\update-admin\server.py" (
  echo ERROR: repo not found at %REPO%
  echo Edit this bat to point at your stickllm worktree.
  pause
  exit /b 1
)
cd /d "%REPO%"
echo Starting StickLLM Update Admin on http://127.0.0.1:8765/
"%PY%" "%REPO%\tools\update-admin\server.py"
pause
