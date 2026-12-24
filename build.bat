@echo off
REM Compile WorklistPin en un unique WorklistPin.exe (dossier dist\)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    python -m venv .venv || goto :error
)
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :error
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name WorklistPin ^
    --hidden-import pydicom.charset ^
    --hidden-import win32timezone ^
    --hidden-import servicemanager ^
    --exclude-module pynetdicom.tests ^
    --exclude-module pynetdicom.apps ^
    --exclude-module pynetdicom.benchmarks ^
    --exclude-module tkinter ^
    --exclude-module numpy ^
    main.py || goto :error
echo.
echo OK : dist\WorklistPin.exe
exit /b 0
:error
echo ECHEC de la compilation.
exit /b 1
