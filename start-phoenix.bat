@echo off
rem Starts Arize Phoenix locally (traces + evals UI) at http://127.0.0.1:6006 - data stays on this PC.
rem Phoenix runs in its own venv (.venv-phoenix) so its packages never clash with the app's.
rem First time:  python -m venv .venv-phoenix  and  .venv-phoenix\Scripts\python -m pip install arize-phoenix
cd /d "%~dp0"
set PHOENIX_WORKING_DIR=%~dp0data\phoenix
set PHOENIX_HOST=127.0.0.1
start "" cmd /c "timeout /t 6 >nul & start http://127.0.0.1:6006"
.venv-phoenix\Scripts\phoenix serve
pause
