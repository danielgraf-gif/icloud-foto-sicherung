@echo off
chcp 65001 >nul
cd /d "%~dp0"
title iCloud Foto-Sicherung bauen

set PY=py
where py >nul 2>nul
if errorlevel 1 set PY=python

%PY% --version >nul 2>nul
if errorlevel 1 (
  echo.
  echo Python wurde nicht gefunden.
  echo Bitte von https://www.python.org/downloads/ installieren
  echo und beim Setup "Add python.exe to PATH" anhaken.
  echo.
  pause
  exit /b 1
)

echo [1/2] Pakete installieren ...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto fehler

echo [2/2] EXE bauen ...
%PY% -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name "iCloud-Foto-Sicherung" --icon icon.ico ^
  --hidden-import keyring.backends.Windows ^
  app.py
if errorlevel 1 goto fehler

copy /y "dist\iCloud-Foto-Sicherung.exe" "iCloud-Foto-Sicherung.exe" >nul
echo.
echo Fertig: iCloud-Foto-Sicherung.exe liegt jetzt in diesem Ordner.
echo Du kannst sie an einen festen Ort verschieben (z. B. C:\Programme\iCloud-Foto-Sicherung).
echo.
pause
exit /b 0

:fehler
echo.
echo Es ist ein Fehler aufgetreten - siehe Meldungen oben.
pause
exit /b 1
