"""Caminhos fixos do projeto.

Rodando pelo código, tudo fica na pasta do projeto. Rodando pelo pacote (.exe do PyInstaller), a pasta
do programa tem só o PokemonGO-BOT.exe e a pasta arquivos/:
  - RECURSOS (arquivos/) traz o que vem pronto: config.exemplo.json, a calibração de fábrica, os modelos
    treinados e o Tesseract;
  - RAIZ (arquivos/usuario/) guarda o que é do usuário: config.json, dados/, prints/, calibracao/.
`preparar_primeira_execucao` copia para RAIZ o que faltar, sem nunca sobrescrever o que o usuário já tem.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

CONGELADO = bool(getattr(sys, "frozen", False))
PASTA_EXE = Path(sys.executable).resolve().parent if CONGELADO else Path(__file__).resolve().parent.parent
RECURSOS = Path(getattr(sys, "_MEIPASS", PASTA_EXE / "arquivos")) if CONGELADO else PASTA_EXE
RAIZ = RECURSOS / "usuario" if CONGELADO else PASTA_EXE

PASTA_PRINTS = RAIZ / "prints"
PASTA_DADOS = RAIZ / "dados"
PASTA_MODELOS = PASTA_DADOS / "modelos"
PASTA_CALIBRACAO = RAIZ / "calibracao"
PASTA_RECORTES = PASTA_CALIBRACAO / "recortes"
ARQ_CALIBRACAO = PASTA_CALIBRACAO / "calibracao.json"
ARQ_CONFIG = RAIZ / "config.json"
ARQ_CONFIG_EXEMPLO = RECURSOS / "config.exemplo.json"
ARQ_BANCO = PASTA_DADOS / "historico.sqlite"
ARQ_LOG = PASTA_DADOS / "bot.log"

# o que vem pronto (versionado no repositório ou embutido no pacote)
PASTA_MODELOS_PADRAO = RECURSOS / "modelos"
PASTA_CALIBRACAO_PADRAO = RECURSOS / "calibracao"
PASTA_TESSERACT = RECURSOS / "tesseract"
ARQ_YOLO_BASE = PASTA_MODELOS_PADRAO / "yolov8n.pt"


def garantir_pastas() -> None:
    for p in (PASTA_PRINTS, PASTA_DADOS, PASTA_CALIBRACAO, PASTA_RECORTES):
        p.mkdir(parents=True, exist_ok=True)


def _copiar_faltando(origem: Path, destino: Path) -> None:
    if not origem.is_dir() or origem.resolve() == destino.resolve():
        return
    for arq in origem.rglob("*"):
        alvo = destino / arq.relative_to(origem)
        if arq.is_file() and not alvo.exists():
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(arq, alvo)


ITENS_DO_USUARIO = ("config.json", "dados", "prints", "calibracao")


def migrar_pasta_antiga(origem: Path, destino: Path) -> list[str]:
    """A v1.1.0 guardava config.json, dados/, prints/ e calibracao/ ao lado do .exe: move para arquivos/usuario/
    (só o que ainda não existe no destino). Retorna o que foi movido."""
    movidos = []
    if origem.resolve() == destino.resolve():
        return movidos
    for nome in ITENS_DO_USUARIO:
        antigo, novo = origem / nome, destino / nome
        if antigo.exists() and not novo.exists():
            destino.mkdir(parents=True, exist_ok=True)
            shutil.move(str(antigo), str(novo))
            movidos.append(nome)
    return movidos


def preparar_primeira_execucao() -> None:
    """Cria as pastas e copia a calibração e os modelos que vêm prontos para onde o bot os usa
    (só o que falta: calibração e treinos do usuário são preservados)."""
    if CONGELADO:
        migrar_pasta_antiga(PASTA_EXE, RAIZ)
    garantir_pastas()
    _copiar_faltando(PASTA_CALIBRACAO_PADRAO, PASTA_CALIBRACAO)
    PASTA_MODELOS.mkdir(parents=True, exist_ok=True)
    if PASTA_MODELOS_PADRAO.is_dir():
        for arq in PASTA_MODELOS_PADRAO.iterdir():
            if arq.is_file() and arq.name != ARQ_YOLO_BASE.name and not (PASTA_MODELOS / arq.name).exists():
                shutil.copy2(arq, PASTA_MODELOS / arq.name)


def _ascii(p: Path | str) -> bool:
    try:
        str(p).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def pasta_sem_acento(pasta: Path) -> Path:
    """Caminho da pasta sem acentos, para programas que não aceitam (ex.: Tesseract 5.5 com o tessdata).
    Tenta o nome curto do Windows (8.3); se o disco não tiver nomes curtos, copia a pasta uma vez para
    %ProgramData%\\PokemonGO-BOT\\<nome>."""
    if _ascii(pasta) or not pasta.is_dir():
        return pasta
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(pasta), buf, 32768) and _ascii(buf.value):
            return Path(buf.value)
    except Exception:  # noqa: BLE001
        pass
    import os
    destino = Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "PokemonGO-BOT" / pasta.name
    if not _ascii(destino):
        return pasta
    try:
        _copiar_faltando(pasta, destino)
        return destino
    except OSError:
        return pasta


def comando(modulo: str, *args: str) -> list[str]:
    """Linha de comando para rodar um módulo do bot noutro processo (pelo código ou pelo .exe)."""
    if CONGELADO:
        return [sys.executable, "--modulo", modulo, *args]
    return [sys.executable, "-m", modulo, *args]
