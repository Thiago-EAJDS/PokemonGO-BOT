"""Log em arquivo (dados/bot.log, rotativo) e repasse para a interface."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from typing import Callable

from . import caminhos

FORMATO = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
log = logging.getLogger("pogo")


class RepasseHandler(logging.Handler):
    """Entrega cada linha formatada a uma função (usada pela janela)."""

    def __init__(self, destino: Callable[[str, int], None]):
        super().__init__()
        self.destino = destino
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.destino(self.format(record), record.levelno)
        except Exception:  # noqa: BLE001 - log nunca pode derrubar o bot
            pass


_configurado = False


def configurar(nivel: int = logging.INFO, console: bool = True) -> logging.Logger:
    global _configurado
    if _configurado:
        return log
    caminhos.preparar_primeira_execucao()
    log.setLevel(logging.DEBUG)
    arq = RotatingFileHandler(caminhos.ARQ_LOG, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    arq.setLevel(logging.DEBUG)
    arq.setFormatter(logging.Formatter(FORMATO))
    log.addHandler(arq)
    if console and sys.stderr is not None:
        con = logging.StreamHandler()
        con.setLevel(nivel)
        con.setFormatter(logging.Formatter(FORMATO, "%H:%M:%S"))
        log.addHandler(con)
    _configurado = True
    return log


def ligar_interface(destino: Callable[[str, int], None], nivel: int = logging.INFO) -> RepasseHandler:
    h = RepasseHandler(destino)
    h.setLevel(nivel)
    log.addHandler(h)
    return h
