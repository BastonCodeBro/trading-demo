@echo off
rem Avvia la dashboard di Trading Demo (al primo avvio installa tutto da solo)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Prima installazione: creo l'ambiente Python e scarico le librerie...
    py -3 -m venv .venv || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
echo.
echo  Trading Demo in avvio su http://localhost:8501  (chiudi questa finestra per spegnere)
echo.
start "" http://localhost:8501
".venv\Scripts\python.exe" -m streamlit run dashboard.py
