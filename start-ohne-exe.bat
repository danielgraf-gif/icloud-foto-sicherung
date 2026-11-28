@echo off
rem Startet die App direkt mit Python (ohne EXE zu bauen).
cd /d "%~dp0"
set PY=py
where py >nul 2>nul
if errorlevel 1 set PY=python
%PY% -m pip install -q -r requirements.txt
start "" %PY%w app.py 2>nul || start "" %PY% app.py
