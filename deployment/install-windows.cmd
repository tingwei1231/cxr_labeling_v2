@echo off
setlocal
if "%~1"=="" (
  echo Usage: install-windows.cmd BUNDLE
  exit /b 2
)
set "CLINICAL_BUNDLE=%~f1"
cd /d "%~dp0.."
python deployment/assets.py verify "%CLINICAL_BUNDLE%" windows-x86_64 || exit /b 1
python -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install --no-index --find-links "%CLINICAL_BUNDLE%\wheels" -r "%CLINICAL_BUNDLE%\requirements.lock"
