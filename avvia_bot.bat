@echo off
rem Avvia solo il bot in una finestra (in alternativa usa il pulsante "Avvia bot" nella dashboard)
cd /d "%~dp0"
".venv\Scripts\python.exe" -u bot.py
pause
