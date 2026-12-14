@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Первый запуск: создаю окружение и устанавливаю зависимости...
  python -m venv .venv || goto :err
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :err
)
start "" http://127.0.0.1:8080
".venv\Scripts\python.exe" run.py --port 8080
goto :eof
:err
echo Не удалось подготовить окружение. Установите Python 3.10+ с python.org и повторите.
pause
