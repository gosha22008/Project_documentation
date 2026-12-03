@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/2] Checking PostgreSQL container pd-pg-test...
docker ps --filter "name=pd-pg-test" --filter "status=running" | findstr /i "pd-pg-test" >nul
if errorlevel 1 (
  echo     Starting pd-pg-test...
  docker start pd-pg-test >nul
  timeout /t 3 /nobreak >nul
)

echo [2/2] Starting dashboard on http://127.0.0.1:8765 ...
".venv\Scripts\python.exe" -X utf8 -m ui.dashboard_server %*
echo.
echo Dashboard stopped. Press any key to close.
pause >nul
