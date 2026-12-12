@echo off
REM Abre o rotulador: marque os Pokémon nos prints do mapa para o bot aprender.
cd /d "%~dp0"
.venv\Scripts\python.exe -m src.gui.rotulador
