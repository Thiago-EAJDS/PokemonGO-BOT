@echo off
rem Liga o bot sem a janela, com supervisor: blocos de 1 h, reinicia se cair, para na meta do dia.
rem Opcional: Supervisor.bat --ate 06:40
"%~dp0PokemonGO-BOT.exe" --supervisor %*
