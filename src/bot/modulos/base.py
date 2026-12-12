"""Base dos módulos (funções com liga/desliga)."""
from __future__ import annotations

import logging
import time

from ..contexto import Contexto

log = logging.getLogger("pogo.bot")


class Modulo:
    nome = "modulo"
    chave_liga: str | None = None     # caminho no config do liga/desliga
    telas: tuple[str, ...] = ()
    elementos: tuple[str, ...] = ()

    def __init__(self) -> None:
        self._avisou_bloqueio = False

    def requisitos(self, ctx: Contexto) -> list[str]:
        return list(self.telas) + list(self.elementos)

    def ligado(self, ctx: Contexto) -> bool:
        return bool(ctx.cfg.get(self.chave_liga, True)) if self.chave_liga else True

    def faltando(self, ctx: Contexto) -> list[str]:
        return ctx.faltando(self.requisitos(ctx))

    def habilitado(self, ctx: Contexto) -> bool:
        if not self.ligado(ctx):
            return False
        falta = self.faltando(ctx)
        if falta:
            if not self._avisou_bloqueio:
                log.warning("Função '%s' bloqueada: falta calibrar %s", self.nome, ", ".join(falta))
                self._avisou_bloqueio = True
            return False
        self._avisou_bloqueio = False
        return True


class Tarefa(Modulo):
    """Função que sai do mapa, faz um procedimento e volta ao mapa."""

    chave_intervalo_min: str | None = None   # caminho no config (minutos)
    intervalo_padrao_min: float = 60.0
    espera_apos_falha_s = 600.0

    def __init__(self) -> None:
        super().__init__()
        self._bloqueada_ate = 0.0

    def intervalo_s(self, ctx: Contexto) -> float:
        if not self.chave_intervalo_min:
            return self.intervalo_padrao_min * 60
        return float(ctx.cfg.get(self.chave_intervalo_min, self.intervalo_padrao_min) or 0) * 60

    def ultima(self, ctx: Contexto) -> float:
        try:
            return float(ctx.banco.obter(f"ultima:{self.nome}", "0") or 0)
        except ValueError:
            return 0.0

    def devida(self, ctx: Contexto) -> bool:
        if time.time() < self._bloqueada_ate:
            return False
        if self.nome in ctx.pedidos:
            return True
        return time.time() - self.ultima(ctx) >= self.intervalo_s(ctx)

    def marcar_feita(self, ctx: Contexto) -> None:
        ctx.banco.guardar(f"ultima:{self.nome}", time.time())
        ctx.pedidos.discard(self.nome)

    def marcar_falha(self, ctx: Contexto) -> None:
        self._bloqueada_ate = time.time() + self.espera_apos_falha_s
        ctx.pedidos.discard(self.nome)

    def executar(self, ctx: Contexto) -> None:
        raise NotImplementedError
