"""Presentes: uma vez por dia, abrir os presentes recebidos e enviar um
presente a cada amigo (percorrendo a lista de amigos)."""
from __future__ import annotations

import logging
import time

import cv2
import numpy as np

from ..contexto import Contexto
from ..erros import TempoEsgotado
from .base import Tarefa

log = logging.getLogger("pogo.presentes")


class Presentes(Tarefa):
    nome = "presentes"
    chave_liga = "funcoes.presentes"
    telas = ("mapa", "perfil", "amigos", "amigo_detalhe")
    elementos = ("mapa_botao_perfil", "perfil_aba_amigos", "amigos_linha_1", "amigos_linha_2",
                 "amigos_area_lista", "botao_fechar")

    def requisitos(self, ctx: Contexto) -> list[str]:
        r = list(self.telas) + list(self.elementos)
        if ctx.cfg.get("presentes.abrir", True):
            r += ["presente_abrir", "amigo_abrir_presente", "presente_abrir_toque"]
        if ctx.cfg.get("presentes.enviar", True):
            r += ["escolher_presente", "amigo_enviar_presente", "escolher_presente_primeiro",
                  "escolher_presente_enviar"]
        return r

    def devida(self, ctx: Contexto) -> bool:
        """Uma vez por dia (a data da última rodada fica no banco)."""
        return time.time() >= self._bloqueada_ate and ctx.banco.obter("presentes_dia") != ctx.banco.hoje()

    def executar(self, ctx: Contexto) -> None:
        if ctx.observar:
            log.info("[OBSERVAR] Abriria a lista de amigos para abrir/enviar presentes.")
            self.marcar_feita(ctx)
            ctx.banco.guardar("presentes_dia", ctx.banco.hoje())
            return
        ctx.voltar_ao_mapa()
        ctx.ctl.tocar_ponto("mapa_botao_perfil")
        ctx.esperar_tela("perfil", timeout=8)
        ctx.ctl.tocar_ponto("perfil_aba_amigos")
        ctx.esperar_tela("amigos", timeout=10)

        x1, y1 = ctx.visao.ponto("amigos_linha_1")
        _, y2 = ctx.visao.ponto("amigos_linha_2")
        passo = max(1, y2 - y1)
        ax, ay, aw, ah = ctx.visao.regiao("amigos_area_lista")
        por_pagina = max(1, int((ay + ah - y1) // passo) + 1)
        maximo = int(ctx.cfg.get("presentes.max_amigos_por_dia", 200))
        abertos = enviados = visitados = 0
        anterior = None
        try:
            while visitados < maximo:
                q = ctx.esperar_tela("amigos", timeout=8)
                atual = cv2.cvtColor(ctx.visao.recorte_regiao(q.img, "amigos_area_lista"), cv2.COLOR_BGR2GRAY)
                if anterior is not None and atual.shape == anterior.shape and \
                        float(np.mean(cv2.absdiff(atual, anterior))) < 2.0:
                    break  # a rolagem não mudou nada: fim da lista
                anterior = atual
                for i in range(por_pagina):
                    if visitados >= maximo:
                        break
                    y = y1 + i * passo
                    if y > ay + ah:
                        break
                    a, e = self._visitar(ctx, x1, y)
                    abertos += a
                    enviados += e
                    visitados += 1
                ctx.esperar_tela("amigos", timeout=8)
                ctx.ctl.arrastar(ax + aw // 2, y1 + (por_pagina - 1) * passo, ax + aw // 2, y1,
                                 900, "rolar amigos")
                ctx.dormir(1.5)
        finally:
            log.info("Presentes: %d amigo(s) visitado(s), %d aberto(s), %d enviado(s).",
                     visitados, abertos, enviados)
            ctx.voltar_ao_mapa()
        ctx.banco.guardar("presentes_dia", ctx.banco.hoje())
        self.marcar_feita(ctx)

    def _visitar(self, ctx: Contexto, x: int, y: int) -> tuple[int, int]:
        abertos = enviados = 0
        ctx.ctl.tocar(x, y, "amigo")
        try:
            q = ctx.esperar_tela("amigo_detalhe", timeout=6)
        except TempoEsgotado:
            return 0, 0
        if ctx.cfg.get("presentes.abrir", True):
            a = ctx.achar(q, "amigo_abrir_presente")
            if a:
                ctx.tocar_achado(a, "abrir presente")
                if self._abrir(ctx):
                    abertos = 1
                    ctx.banco.incrementar("presentes_abertos")
                q = ctx.esperar_tela("amigo_detalhe", timeout=10)
        if ctx.cfg.get("presentes.enviar", True):
            a = ctx.achar(q, "amigo_enviar_presente")
            if a:
                ctx.tocar_achado(a, "enviar presente")
                if self._enviar(ctx):
                    enviados = 1
                    ctx.banco.incrementar("presentes_enviados")
        # volta para a lista
        for _ in range(4):
            q = ctx.capturar()
            if q.tela == "amigos":
                break
            ctx.fechar_tela(q)
            ctx.dormir(1.2)
        return abertos, enviados

    def _abrir(self, ctx: Contexto) -> bool:
        try:
            ctx.esperar_tela("presente_abrir", timeout=8)
        except TempoEsgotado:
            return False
        for _ in range(12):  # toques até os itens aparecerem e a tela voltar
            q = ctx.capturar()
            if q.tela == "amigo_detalhe":
                return True
            ctx.ctl.tocar_ponto("presente_abrir_toque")
            ctx.dormir(1.5)
        return True

    def _enviar(self, ctx: Contexto) -> bool:
        try:
            ctx.esperar_tela("escolher_presente", timeout=6)
        except TempoEsgotado:
            return False
        ctx.ctl.tocar_ponto("escolher_presente_primeiro")
        ctx.dormir(1.0)
        q = ctx.capturar()
        b = ctx.achar(q, "escolher_presente_enviar")
        if not b:
            ctx.ctl.voltar()
            return False
        ctx.tocar_achado(b, "confirmar envio")
        for _ in range(8):
            ctx.dormir(1.5)
            q = ctx.capturar()
            if q.tela == "amigo_detalhe":
                return True
            if ctx.visao.calibrado("tela_centro"):
                ctx.ctl.tocar_ponto("tela_centro")
        return True
