@echo off
rem Builds dist\UltimateMap\UltimateMap.exe. It asks for administrator itself when it starts (start_as_admin in
rem ultimap\app.py), for hotkeys while Genshin, which runs elevated, has focus.
pip install -r requirements.txt pyinstaller==6.22.3 || exit /b 1
pyinstaller --noconfirm --windowed --name UltimateMap --icon "ultimap\web\icon.ico" --version-file installer\version_info.txt ^
  --add-data "ultimap\web;ultimap\web" --collect-all windows_capture run.py || exit /b 1
python tools\trim_build.py || exit /b 1
echo.
echo First launch downloads the map into %%LOCALAPPDATA%%\UltimateMap.
