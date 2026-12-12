@echo off
cd /d "%~dp0"
set QT_QPA_PLATFORM=offscreen
rem prioridade baixa: os testes não podem disputar CPU/GPU com o MuMu
start "" /b /wait /belownormal ".venv\Scripts\python.exe" -m unittest discover -s tests -t . -v
pause
