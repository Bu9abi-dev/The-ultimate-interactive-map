@echo off
rem Builds dist\UltimateMap\UltimateMap.exe. Runs as admin because Genshin does:
rem without it, Windows blocks our global hotkeys while the game has focus.
pip install -r requirements.txt pyinstaller || exit /b 1
pyinstaller --noconfirm --windowed --uac-admin --name UltimateMap ^
  --add-data "ultimap\web;ultimap\web" run.py || exit /b 1
echo.
echo Copy your data folder next to dist\UltimateMap\UltimateMap.exe
