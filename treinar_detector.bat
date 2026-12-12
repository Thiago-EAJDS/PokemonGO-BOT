@echo off
REM Treina as duas redes (mapa + detector de objetos) com todos os exemplos e todos os nucleos.
REM Rode com o BOT PARADO: o treino usa bastante o processador (30-60 min).
cd /d "%~dp0"
.venv\Scripts\python.exe -m src.visao.detector_yolo treinar
pause
