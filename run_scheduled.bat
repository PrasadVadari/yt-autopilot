@echo off
rem ============================================================
rem  Used by the Windows scheduled tasks.
rem  1) Gets the newest code from GitHub (fixes Claude pushed), if Git is installed.
rem  2) Installs any new Python packages.
rem  3) Runs the requested job (nightly / daily).
rem  Your keys, YouTube login, videos and database are never touched by the update.
rem ============================================================
cd /d "%~dp0"
if not exist logs mkdir logs
echo. >> logs\update.log
echo ===== %date% %time% : %1 ===== >> logs\update.log
where git >nul 2>nul
if %errorlevel%==0 (
    git pull --ff-only >> logs\update.log 2>&1
    ".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt >> logs\update.log 2>&1
) else (
    echo git not installed - skipping update >> logs\update.log
)
".venv\Scripts\python.exe" run.py %1
