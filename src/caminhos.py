"""Caminhos fixos do projeto.

Rodando pelo código, tudo fica na pasta do projeto. Rodando pelo pacote (.exe do PyInstaller):
  - RAIZ (pasta do .exe) guarda o que é do usuário: config.json, dados/, prints/, calibracao/;
  - RECURSOS (pasta interna do pacote) traz o que vem pronto: config.exemplo.json, a calibração de
    fábrica, os modelos treinados e o Tesseract. `preparar_primeira_execucao` copia para RAIZ o que
    faltar, sem nunca sobrescrever o que o usuário já tem.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

CONGELADO = bool(getattr(sys, "frozen", False))
RAIZ = Path(sys.executable).resolve().parent if CONGELADO else Path(__file__).resolve().parent.parent
RECURSOS = Path(getattr(sys, "_MEIPASS", RAIZ)) if CONGELADO else RAIZ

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


def preparar_primeira_execucao() -> None:
    """Cria as pastas e copia a calibração e os modelos que vêm prontos para onde o bot os usa
    (só o que falta: calibração e treinos do usuário são preservados)."""
    garantir_pastas()
    _copiar_faltando(PASTA_CALIBRACAO_PADRAO, PASTA_CALIBRACAO)
    PASTA_MODELOS.mkdir(parents=True, exist_ok=True)
    if PASTA_MODELOS_PADRAO.is_dir():
        for arq in PASTA_MODELOS_PADRAO.iterdir():
            if arq.is_file() and arq.name != ARQ_YOLO_BASE.name and not (PASTA_MODELOS / arq.name).exists():
                shutil.copy2(arq, PASTA_MODELOS / arq.name)


def comando(modulo: str, *args: str) -> list[str]:
    """Linha de comando para rodar um módulo do bot noutro processo (pelo código ou pelo .exe)."""
    if CONGELADO:
        return [sys.executable, "--modulo", modulo, *args]
    return [sys.executable, "-m", modulo, *args]
