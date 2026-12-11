@echo off
cd /d "%~dp0"
docker compose up -d --build
if errorlevel 1 (
  echo Kiem tra Docker Desktop da chay chua.
) else (
  echo Mo http://localhost:8000
)
pause
