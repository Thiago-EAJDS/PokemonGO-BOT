"""Incubadora automática e tratamento da animação de ovo chocando."""
from __future__ import annotations

import logging

from ..contexto import Contexto
from ..controle import Quadro
from ..erros import TempoEsgotado
from .base import Tarefa

log = logging.getLogger("pogo.ovos")


class Incubadora(Tarefa):
    nome = "incubadora"
    chave_liga = "funcoes.incubadora"
    chave_intervalo_min = "incubadora.checar_a_cada_minutos"
    telas = ("mapa", "menu_principal", "caixa_pokemon", "ovos", "ovo_detalhe", "escolher_incubadora")
    elementos = ("mapa_botao_menu", "menu_botao_pokemon", "caixa_aba_ovos", "ovo_sem_incubadora",
                 "ovo_iniciar", "incubadora_infinita", "botao_fechar")

    def __init__(self) -> None:
        super().__init__()
        self._chocando_desde: float | None = None

    def executar(self, ctx: Contexto) -> None:
        if ctx.observar:
            log.info("[OBSERVAR] Abriria os ovos para preencher incubadoras livres.")
            self.marcar_feita(ctx)
            return
        ctx.voltar_ao_mapa()
        ctx.ctl.tocar_ponto("mapa_botao_menu")
        ctx.esperar_tela("menu_principal", timeout=8)
        ctx.ctl.tocar_ponto("menu_botao_pokemon")
        ctx.esperar_tela("caixa_pokemon", timeout=10)
        ctx.ctl.tocar_ponto("caixa_aba_ovos")
        colocados = 0
        try:
            for _ in range(9):
                q = ctx.esperar_tela("ovos", timeout=8)
                ovos = ctx.visao.achar_todos(q.img, "ovo_sem_incubadora", maximo=12)
                if not ovos:
                    break
                ctx.tocar_achado(ovos[0], "ovo sem incubadora")
                try:
                    q = ctx.esperar_tela("ovo_detalhe", timeout=6)
                except TempoEsgotado:
                    break
                b = ctx.achar(q, "ovo_iniciar")
                if not b:
                    log.info("Ovo selecionado não tem 'Iniciar incubação'; parando.")
                    ctx.fechar_tela(q)
                    break
                ctx.tocar_achado(b, "iniciar incubação")
                q = ctx.esperar_tela("escolher_incubadora", timeout=6)
                inc = ctx.achar(q, "incubadora_infinita")
                if not inc and not ctx.cfg.get("incubadora.so_infinita", False):
                    inc = ctx.achar(q, "incubadora_comum")
                if not inc:
                    log.info("Nenhuma incubadora livre%s.",
                             " (só infinita)" if ctx.cfg.get("incubadora.so_infinita", False) else "")
                    ctx.fechar_tela(q)
                    break
                ctx.tocar_achado(inc, "incubadora")
                colocados += 1
                ctx.dormir(2.0)
                q = ctx.capturar()
                if q.tela not in ("ovos", "ovo_detalhe"):
                    ctx.dormir(2.0)
                q = ctx.capturar()
                if q.tela == "ovo_detalhe":
                    ctx.fechar_tela(q)
        finally:
            if colocados:
                log.info("%d ovo(s) colocado(s) para chocar.", colocados)
            ctx.voltar_ao_mapa()
        self.marcar_feita(ctx)

    # ------------------------------------------------- animação (a qualquer momento)
    def ovo_chocando(self, ctx: Contexto, q: Quadro, novo: bool) -> None:
        if novo:
            log.info("%sOvo chocando!", "[OBSERVAR] " if ctx.observar else "")
            if not ctx.observar:
                ctx.banco.incrementar("ovos_chocados")
                ctx.pedidos.add(self.nome)  # incubadora ficou livre
        if not ctx.observar and ctx.visao.calibrado("tela_centro"):
            ctx.ctl.tocar_ponto("tela_centro")
            ctx.dormir(1.5)
