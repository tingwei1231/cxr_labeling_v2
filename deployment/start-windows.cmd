@echo off
cd /d "%~dp0.."
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
if not defined CLINICAL_WORK set CLINICAL_WORK=work
set "CLINICAL_PYTHON=python"
if exist ..\.venv\Scripts\python.exe if exist work\ui-deps\streamlit (
    set "CLINICAL_PYTHON=..\.venv\Scripts\python.exe"
    set "PYTHONPATH=%CD%\work\ui-deps;%PYTHONPATH%"
)
if exist .venv\Scripts\python.exe set "CLINICAL_PYTHON=.venv\Scripts\python.exe"
start "Clinical Labeling Worker" /min "%CLINICAL_PYTHON%" main.py --root "%CLINICAL_WORK%" worker
"%CLINICAL_PYTHON%" -m streamlit run app.py --server.address 127.0.0.1 --server.headless false --browser.gatherUsageStats false
