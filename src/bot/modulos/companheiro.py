"""Alimentar o companheiro quando estiver com fome."""
from __future__ import annotations

import logging

from ..contexto import Contexto
from ..erros import TempoEsgotado
from .base import Tarefa

log = logging.getLogger("pogo.companheiro")


class Companheiro(Tarefa):
    nome = "companheiro"
    chave_liga = "funcoes.companheiro"
    chave_intervalo_min = "companheiro.checar_a_cada_minutos"
    telas = ("mapa", "perfil", "companheiro", "lista_frutas")
    elementos = ("mapa_botao_perfil", "perfil_botao_companheiro", "companheiro_com_fome",
                 "companheiro_botao_fruta", "companheiro_alvo", "companheiro_fruta", "botao_fechar")

    def requisitos(self, ctx: Contexto) -> list[str]:
        return list(self.telas) + list(self.elementos) + [ctx.cfg.get("companheiro.fruta", "fruta_frambo")]

    def executar(self, ctx: Contexto) -> None:
        fruta = ctx.cfg.get("companheiro.fruta", "fruta_frambo")
        if ctx.observar:
            log.info("[OBSERVAR] Abriria o companheiro para ver se está com fome (fruta: %s).", fruta)
            self.marcar_feita(ctx)
            return
        ctx.voltar_ao_mapa()
        ctx.ctl.tocar_ponto("mapa_botao_perfil")
        ctx.esperar_tela("perfil", timeout=8)
        ctx.ctl.tocar_ponto("perfil_botao_companheiro")
        alimentou = 0
        try:
            for _ in range(3):
                q = ctx.esperar_tela("companheiro", timeout=10)
                if not ctx.achar(q, "companheiro_com_fome"):
                    break
                ctx.ctl.tocar_ponto("companheiro_botao_fruta")
                try:
                    q = ctx.esperar_tela("lista_frutas", timeout=6)
                except TempoEsgotado:
                    break
                a = ctx.achar(q, fruta)
                if not a:
                    log.info("Fruta %s não encontrada para o companheiro.", fruta)
                    ctx.ctl.voltar()
                    break
                ctx.tocar_achado(a, fruta)
                ctx.esperar_tela("companheiro", timeout=6)
                fx, fy = ctx.visao.ponto("companheiro_fruta")
                cx, cy = ctx.visao.ponto("companheiro_alvo")
                ctx.ctl.arrastar(fx, fy, cx, cy, 600, "dar fruta ao companheiro")
                ctx.dormir(4.0)
                alimentou += 1
                ctx.banco.incrementar("alimentacoes")
        finally:
            if alimentou:
                log.info("Companheiro alimentado (%d fruta(s)).", alimentou)
            ctx.voltar_ao_mapa()
        self.marcar_feita(ctx)
