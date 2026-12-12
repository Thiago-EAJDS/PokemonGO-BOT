"""Ponto de entrada do PokemonGO-BOT.exe (PyInstaller). Pelo código, use os .bat da raiz.
As opções abaixo são usadas pelos botões da janela Avançado (e podem ser chamadas à mão).

    PokemonGO-BOT.exe                     janela principal
    PokemonGO-BOT.exe --calibrar          calibração
    PokemonGO-BOT.exe --rotular           rotulador do detector
    PokemonGO-BOT.exe --verificar         verificação do ambiente
    PokemonGO-BOT.exe --supervisor [--ate 06:40]   bot sem janela, com supervisor
    PokemonGO-BOT.exe --treinar           treina o detector (com o bot parado)
    PokemonGO-BOT.exe --modulo src.x ...  uso interno (subprocessos)
"""
from __future__ import annotations

import os
import runpy
import sys

# opção -> (módulo, argumentos fixos, precisa de console)
ATALHOS = {
    "--calibrar": ("src.gui.calibrador", [], False),
    "--rotular": ("src.gui.rotulador", [], False),
    "--supervisor": ("src.rodar", [], True),
    "--treinar": ("src.visao.detector_yolo", ["treinar"], True),
}


def _abrir_console() -> bool:
    """O .exe é de janela (sem console). Para os modos de texto, abre um console novo, a não ser
    que a saída já esteja redirecionada (ex.: a janela chamando o verificador)."""
    if sys.stdout is not None:
        return False
    import ctypes
    if not ctypes.windll.kernel32.AllocConsole():
        return False
    sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
    sys.stderr = sys.stdout
    sys.stdin = open("CONIN$", "r", encoding="utf-8")
    return True


def _sem_console() -> None:
    """Sem console, print() e logging não podem quebrar: mandam para o nulo (o log vai para dados/)."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout


def _preparar() -> None:
    """Primeira execução numa máquina nova: pastas, calibração e modelos ao lado do .exe e config.json."""
    from src import caminhos
    from src.config import completar_config
    caminhos.preparar_primeira_execucao()
    completar_config()


def _rodar_modulo(modulo: str, args: list[str]) -> None:
    sys.argv = [modulo, *args]
    runpy.run_module(modulo, run_name="__main__", alter_sys=True)


def main() -> int:
    args = sys.argv[1:]
    opcao = args[0] if args else ""
    console = False
    codigo = 0
    try:
        if opcao == "--modulo" and len(args) >= 2:
            _sem_console()
            _preparar()
            _rodar_modulo(args[1], args[2:])
        elif opcao == "--verificar":
            console = _abrir_console()
            _sem_console()
            _preparar()
            from src import caminhos
            sys.argv = ["verificar_ambiente.py"]
            ns = runpy.run_path(str(caminhos.RECURSOS / "verificar_ambiente.py"), run_name="verificacao")
            codigo = ns["main"]()
        elif opcao in ATALHOS:
            modulo, fixos, precisa_console = ATALHOS[opcao]
            if precisa_console:
                console = _abrir_console()
            _sem_console()
            _preparar()
            _rodar_modulo(modulo, fixos + args[1:])
        else:
            _sem_console()
            _preparar()
            from src.gui.janela import main as janela
            janela()
    except SystemExit as e:
        codigo = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        if console:
            try:
                input("\nPressione Enter para fechar...")
            except Exception:  # noqa: BLE001
                pass
    return codigo


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # o treino (torch/ultralytics) pode abrir subprocessos
    sys.exit(main())
