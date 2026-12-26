@echo off
REM GameVietsub
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\pyinstaller --noconfirm --windowed --name GameVietsub --collect-all UnityPy --collect-all TypeTreeGeneratorAPI --collect-data fontTools --add-data "vietsub\data;vietsub\data" run_app.py
echo.
echo Done: dist\GameVietsub\GameVietsub.exe
pause
