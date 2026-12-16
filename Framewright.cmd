@echo off
rem Starts the app. On first run it creates the Python environment, which needs Python 3.12 and internet access.
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  py -3.12 -m venv .venv && .venv\Scripts\python.exe -m pip install -r requirements.txt || (pause & exit /b 1)
)
start "" .venv\Scripts\pythonw.exe -m framewright %*
