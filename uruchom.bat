@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Pierwsze uruchomienie: instaluje biblioteki... / First run: installing libraries...
  python -m venv .venv || goto err
  .venv\Scripts\python -m pip install -r requirements.txt || goto err
)
start "" .venv\Scripts\pythonw main.py %*
exit /b
:err
if exist .venv rmdir /s /q .venv
echo Nie udalo sie przygotowac programu. Zainstaluj Python 3.11 lub nowszy.
echo Setup failed. Install Python 3.11 or newer.
pause
