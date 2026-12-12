"""Girar pokéstops ao alcance (detectados pela cor calibrada no mapa)."""
from __future__ import annotations

import logging

from ...visao.pokemon_mapa import alcance_avatar, dentro_do_alcance
from ...visao import pgsharp_menu
from ..contexto import Contexto
from ..controle import Quadro
from .base import Modulo

log = logging.getLogger("pogo.pokestops")


class Pokestops(Modulo):
    nome = "pokestops"
    chave_liga = "funcoes.pokestops"
    telas = ("mapa", "pokestop", "pokestop_girado")
    elementos = ("cor_pokestop", "mapa_area_alcance", "pokestop_centro", "botao_fechar")

    def requisitos(self, ctx: Contexto) -> list[str]:
        if ctx.visao.calibrado("pgsharp_giro_rapido"):      # Giro Rápido: um toque gira e fecha
            return ["mapa", "pokestop", "cor_pokestop", "mapa_area_alcance", "pgsharp_giro_rapido"]
        return super().requisitos(ctx)

    def __init__(self) -> None:
        super().__init__()
        self.giro_pendente = False
        self.tentativas = 0
        self.ultimo_toque = -1e9
        self._logou_observar = False

    def no_mapa(self, ctx: Contexto, q: Quadro) -> bool:
        if ctx.relogio() - self.ultimo_toque < float(ctx.cfg.get("pokestops.intervalo_minimo_s", 4)):
            return False
        area_min = int(ctx.cfg.get("pokestops.area_minima_px", 150))
        raios = None
        if ctx.visao.calibrado("mapa_avatar"):
            raios = alcance_avatar(q.img, ctx.visao.ponto("mapa_avatar"))
        if raios is not None:
            # só o que está DENTRO do círculo branco de alcance (fora dá "Poképarada muito longe")
            av = ctx.visao.ponto("mapa_avatar")
            blobs = [b for b in ctx.visao.blobs_cor(q.img, "cor_pokestop", None, area_minima=area_min)
                     if dentro_do_alcance(b.x, b.y, av, raios, float(ctx.cfg.get("pokestops.folga_alcance", 0.95)))]
        else:
            blobs = ctx.visao.blobs_cor(q.img, "cor_pokestop", "mapa_area_alcance", area_minima=area_min)
        if not blobs:
            return False
        ax, ay = ctx.visao.ponto("mapa_avatar") if ctx.visao.calibrado("mapa_avatar") else (blobs[0].x, blobs[0].y)
        alvo = min(blobs[:5], key=lambda b: (b.x - ax) ** 2 + (b.y - ay) ** 2)
        if ctx.observar:
            log.info("[OBSERVAR] Pokéstop ao alcance em (%d, %d): tocaria nele.", alvo.x, alvo.y)
        ctx.ctl.tocar(alvo.x, alvo.y, "pokéstop")
        self.ultimo_toque = ctx.relogio()
        self.tentativas = 0
        ctx.dormir(1.5)
        return True

    def _giro_rapido(self, ctx: Contexto, q: Quadro) -> bool:
        """Giro Rápido do PGSharp: um toque no botão gira o pokéstop e volta ao mapa."""
        botao = ctx.achar(q, "pgsharp_giro_rapido")
        if botao is None:
            return False
        if ctx.observar:
            if not self._logou_observar:
                log.info("[OBSERVAR] Pokéstop aberto: tocaria no Giro Rápido do PGSharp.")
                self._logou_observar = True
            return True
        estrela = None
        if ctx.ctl.sob_menu(botao.x, botao.y):
            # o menu do PGSharp cobre o botão (um toque cairia na velocidade): recolhe, gira e reabre
            estrela = pgsharp_menu.menu_aberto(q.img)
            ctx.ctl.tocar(*estrela, "estrela do PGSharp (recolher menu)", menu=True)
            ctx.dormir(1.0)
            q = ctx.capturar()
            botao = ctx.achar(q, "pgsharp_giro_rapido") if q.tela == "pokestop" else None
        if botao is None or not ctx.tocar_achado(botao, "Giro Rápido"):
            if estrela is not None:
                ctx.ctl.tocar(*estrela, "estrela do PGSharp (reabrir menu)", menu=True)
            return False
        ctx.dormir(1.5)
        if estrela is not None:
            ctx.ctl.tocar(*estrela, "estrela do PGSharp (reabrir menu)", menu=True)
            ctx.dormir(1.0)
        q2 = ctx.capturar()
        if q2.tela == "pokestop":           # não girou (longe demais / já girado): fecha
            self.tentativas += 1
            if self.tentativas >= 2:
                log.info("Giro Rápido não fechou o pokéstop; fechando.")
                ctx.fechar_tela(q2)
                self.tentativas = 0
            return True
        n = ctx.banco.incrementar("pokestops")
        self.tentativas = 0
        log.info("Pokéstop girado com o Giro Rápido (%d hoje)", n)
        if ctx.sem_bolas:
            giros = ctx.incrementar_estado("giros_sem_bolas")
            if giros >= int(ctx.cfg.get("pokestops.checar_bolsa_a_cada_giros", 15)):
                ctx.pedidos.add("checar_bolas")
        return True

    def na_tela(self, ctx: Contexto, q: Quadro) -> None:
        if q.tela == "pokestop" and self._giro_rapido(ctx, q):
            return
        if q.tela == "pokestop":
            if ctx.observar:
                if not self._logou_observar:
                    log.info("[OBSERVAR] Pokéstop aberto: giraria o disco.")
                    self._logou_observar = True
                return
            if self.tentativas >= 3:
                log.info("Pokéstop não girou após 3 tentativas (longe demais?); fechando.")
                ctx.fechar_tela(q)
                self.tentativas = 0
                self.giro_pendente = False
                ctx.dormir(1.0)
                return
            if not ctx.visao.calibrado("pokestop_centro"):   # só Giro Rápido calibrado e botão sumiu
                ctx.fechar_tela(q)
                ctx.dormir(1.0)
                return
            cx, cy = ctx.visao.ponto("pokestop_centro")
            larg = q.img.shape[1]
            ctx.ctl.arrastar(cx - larg * 0.3, cy, cx + larg * 0.3, cy, 250, "girar pokéstop")
            self.tentativas += 1
            self.giro_pendente = True
            ctx.dormir(1.5)
            return

        # pokestop_girado
        self._logou_observar = False
        if self.giro_pendente and not ctx.observar:
            n = ctx.banco.incrementar("pokestops")
            log.info("Pokéstop girado (%d hoje)", n)
            if ctx.sem_bolas:
                giros = ctx.incrementar_estado("giros_sem_bolas")
                if giros >= int(ctx.cfg.get("pokestops.checar_bolsa_a_cada_giros", 15)):
                    ctx.pedidos.add("checar_bolas")
        self.giro_pendente = False
        self.tentativas = 0
        if not ctx.observar:
            ctx.fechar_tela(q)
            ctx.dormir(1.0)
