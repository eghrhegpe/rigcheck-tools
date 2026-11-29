@echo off
rem serve.cmd - launcher for the asset console (Windows). ASCII-only on purpose:
rem cmd parses this file in the OEM codepage (936 here) before chcp has a chance to run,
rem so non-ASCII comments/echoes can break line parsing. Rationale + encoding notes: docs/146.
rem Usage: _rigcheck\serve.cmd [--port 8123]
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
where python >nul 2>nul || (echo [serve] python not found in PATH. Try: py _rigcheck\run.py serve & pause & exit /b 1)
python _rigcheck\run.py serve %*
if errorlevel 1 pause
endlocal
