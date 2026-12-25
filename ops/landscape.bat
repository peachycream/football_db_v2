@echo off
rem Depth chart landscape refresh (fdb/landscape_refresh.py). Meant to run after the weekly job. NOT registered by the repo.
setlocal
set PY="C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe"
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
if not exist data\logs mkdir data\logs
echo ==================== %DATE% %TIME% ==================== >> data\logs\landscape.log
%PY% -m fdb.landscape_refresh --apply >> data\logs\landscape.log 2>&1
set RC=%ERRORLEVEL%
echo exit=%RC% >> data\logs\landscape.log
exit /b %RC%
