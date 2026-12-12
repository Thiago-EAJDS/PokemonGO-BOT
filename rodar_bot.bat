@echo off
REM Liga o bot (sem a janela) com supervisor: blocos de 1 h, reinicia se cair, para na meta do dia.
REM Opcional: rodar_bot.bat --ate 06:40
cd /d "%~dp0"
.venv\Scripts\python.exe -m src.rodar %*
pause
