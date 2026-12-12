"""Movimento do avatar pelos recursos do PGSharp (o bot nunca altera o GPS).

Modos (config `movimento.modo`):
- "nenhum": o bot não mexe no movimento.
- "andar_automatico": usa o "Andar Automático" do PGSharp (rota GPX em Loop
  pelos pokéstops). O bot só confere, pela cor do ícone no menu do PGSharp,
  se ele continua ligado e o religa quando para. Se não estiver calibrado ou
  falhar seguidas vezes, usa o modo reserva (`movimento.andar_auto_reserva`).
- "toque": toca num ponto do mapa perto do avatar (andar por toque do PGSharp),
  mantendo a direção por um tempo.
- "joystick": arrasta o joystick do PGSharp numa direção.
"""
from __future__ import annotations

import logging
import math
import random
import time

import cv2

from ... import caminhos
from ...visao import pgsharp_menu
from ..contexto import Contexto
from ..controle import Quadro
from ..erros import TempoEsgotado
from .base import Modulo

log = logging.getLogger("pogo.movimento")

REQUISITOS = {
    "joystick": ("mapa_joystick",),
    "toque": ("mapa_avatar",),
    "andar_automatico": ("pgsharp_andar_auto", "pgsharp_andar_auto_texto", "cor_andar_auto_ligado",
                         "gpx_loop", "gpx_ok"),
}
FALHAS_PARA_RESERVA = 3
MINUTOS_RESERVA = 10


class Movimento(Modulo):
    nome = "movimento"

    def __init__(self) -> None:
        super().__init__()
        self.angulo = random.uniform(0, 2 * math.pi)
        self.ultima_troca = -1e9
        self.falhas_andar = 0
        self.reserva_ate = -1e9
        self._estado_logado: str | None = None
        self._avisou_reserva = False
        self.cancelamentos = 0
        self.ultimo_abrir_menu = -1e9
        self.ultimo_reinicio_encolhido = -1e9
        self.ultima_leitura = ""
        self.salvar_prints = False        # o Bot liga fora dos testes
        self.pausa_pedida = False         # a captura pediu para ficar parado
        self.ultima_velocidade = -1e9

    # ------------------------------------------------------------ modo
    def modo(self, ctx: Contexto) -> str:
        return str(ctx.cfg.get("movimento.modo", "nenhum") or "nenhum")

    def modo_efetivo(self, ctx: Contexto) -> str:
        """Modo que vai rodar agora: o configurado ou, no andar automático sem
        calibração / em pausa por falhas, o modo reserva."""
        modo = self.modo(ctx)
        if modo != "andar_automatico":
            return modo
        reserva = str(ctx.cfg.get("movimento.andar_auto_reserva", "toque") or "nenhum")
        falta = ctx.faltando(REQUISITOS["andar_automatico"])
        em_pausa = ctx.relogio() < self.reserva_ate
        if falta or em_pausa:
            if not self._avisou_reserva:
                motivo = f"falta calibrar {', '.join(falta)}" if falta else "falhou ao ligar"
                log.warning("Andar automático indisponível (%s); usando o modo reserva '%s'.", motivo, reserva)
                self._avisou_reserva = True
            return reserva if reserva in ("toque", "joystick") else "nenhum"
        self._avisou_reserva = False
        return modo

    # ------------------------------------------------------------ velocidade
    def conferir_velocidade(self, ctx: Contexto, q: Quadro) -> bool:
        """A velocidade do PGSharp tem que ficar SEMPRE em 9,3 km/h: acima disso o jogo mostra
        "você está andando rápido demais", trava o bot e os Pokémon não têm tempo de carregar.
        Lê o ícone da linha da velocidade e, se mudou, toca nela até voltar (o ciclo é fixo).
        True se tocou (o print `q` ficou velho)."""
        if ctx.observar or ctx.relogio() - self.ultima_velocidade < float(
                ctx.cfg.get("movimento.conferir_velocidade_s", 10)):
            return False
        self.ultima_velocidade = ctx.relogio()
        atual = pgsharp_menu.velocidade(q.img)
        if atual is None or atual == pgsharp_menu.ALVO:
            return False
        log.warning("Velocidade do PGSharp em %s km/h; voltando para %s km/h.", atual, pgsharp_menu.ALVO)
        self._salvar_print_estado(f"velocidade_{atual}", q)
        for _ in range(len(pgsharp_menu.VELOCIDADES) + 1):
            estrela = pgsharp_menu.menu_aberto(q.img)
            if estrela is None:
                break
            ctx.ctl.tocar(*pgsharp_menu.ponto_linha(estrela, pgsharp_menu.LINHA_VELOCIDADE),
                          "velocidade do PGSharp", menu=True)
            ctx.dormir(1.5)
            q = ctx.capturar()
            atual = pgsharp_menu.velocidade(q.img)
            if atual == pgsharp_menu.ALVO:
                log.info("Velocidade do PGSharp de volta em %s km/h.", atual)
                return True
        log.error("Não consegui voltar a velocidade do PGSharp para %s km/h (li %s).", pgsharp_menu.ALVO, atual)
        return True

    def ligado(self, ctx: Contexto) -> bool:
        return self.modo(ctx) != "nenhum"

    def requisitos(self, ctx: Contexto) -> list[str]:
        return list(REQUISITOS.get(self.modo_efetivo(ctx), ()))

    # ------------------------------------------------------------ laço
    def no_mapa(self, ctx: Contexto, q: Quadro) -> None:
        modo = self.modo_efetivo(ctx)
        if modo == "andar_automatico":
            self._andar_automatico(ctx, q)
        elif modo == "toque":
            self._toque(ctx)
        elif modo == "joystick":
            self._joystick(ctx)

    def _direcao(self, ctx: Contexto) -> float:
        agora = ctx.relogio()
        if agora - self.ultima_troca >= float(ctx.cfg.get("movimento.trocar_direcao_a_cada_s", 90)):
            self.angulo = (self.angulo + random.uniform(math.pi / 3, math.pi)) % (2 * math.pi)
            self.ultima_troca = agora
        return self.angulo

    # ------------------------------------------------------------ joystick
    def _joystick(self, ctx: Contexto) -> None:
        ang = self._direcao(ctx)
        jx, jy = ctx.visao.ponto("mapa_joystick")
        r = float(ctx.cfg.get("movimento.raio_joystick", 60))
        ctx.ctl.arrastar(jx, jy, jx + r * math.cos(ang), jy + r * math.sin(ang),
                         int(ctx.cfg.get("movimento.duracao_ms", 4000)), "joystick")

    # ------------------------------------------------------------ toque
    def _ponto_toque(self, ctx: Contexto) -> tuple[float, float]:
        ax, ay = ctx.visao.ponto("mapa_avatar")
        r = float(ctx.cfg.get("movimento.raio_toque", 200))
        area = ctx.visao.regiao("mapa_area_toque") if ctx.visao.calibrado("mapa_area_toque") else None
        ang = self._direcao(ctx)
        for _ in range(6):
            x, y = ax + r * math.cos(ang), ay + r * math.sin(ang)
            if area is None:
                return x, y
            rx, ry, rw, rh = area
            if rx <= x < rx + rw and ry <= y < ry + rh:
                if ang != self.angulo:
                    self.angulo = ang          # mantém a direção que coube na área
                return x, y
            ang = (ang + math.pi / 3) % (2 * math.pi)
        rx, ry, rw, rh = area
        return min(max(x, rx), rx + rw - 1), min(max(y, ry), ry + rh - 1)

    def _toque(self, ctx: Contexto) -> None:
        x, y = self._ponto_toque(ctx)
        if ctx.observar:
            log.info("[OBSERVAR] Movimento por toque: tocaria no mapa em (%d, %d).", x, y)
        ctx.ctl.tocar(x, y, "andar (toque)")

    # ------------------------------------------------------------ pergunta "Parar Andar Automático?"
    def na_pergunta_parar(self, ctx: Contexto, q: Quadro, novo: bool) -> None:
        """Um toque no mapa (ex.: ponto de busca da captura que não acertou um
        Pokémon) com o andar ligado abre essa pergunta: responde sempre CANCELAR."""
        if ctx.observar:
            if novo:
                log.info("[OBSERVAR] Pergunta 'Parar Andar Automático?': tocaria CANCELAR.")
            return
        if novo:
            self.cancelamentos += 1
            log.debug("Pergunta 'Parar Andar Automático?' -> CANCELAR (%d)", self.cancelamentos)
        if ctx.visao.calibrado("parar_andar_cancelar"):
            ctx.ctl.tocar_ponto("parar_andar_cancelar")
        else:
            ctx.ctl.voltar()
        ctx.dormir(0.8)

    def na_pergunta_parar_pausar(self, ctx: Contexto, q: Quadro, novo: bool) -> None:
        """'Parar/Pausar Andar Automático?' (só PAUSAR e PARAR): o bot nunca
        escolhe nenhum dos dois; o voltar do Android fecha e o andar continua."""
        if ctx.observar:
            if novo:
                log.info("[OBSERVAR] Pergunta 'Parar/Pausar Andar Automático?': fecharia com voltar.")
            return
        if novo:
            log.warning("Pergunta 'Parar/Pausar Andar Automático?' aberta; fechando com voltar.")
        ctx.ctl.voltar()
        ctx.dormir(0.8)

    # ------------------------------------------------------------ andar automático
    def estado_andar(self, ctx: Contexto, q: Quadro) -> str | None:
        """'ligado', 'desligado' ou None (menu do PGSharp não está visível).

        Acha o texto 'Andar Automático' em qualquer altura e conta, no quadrado
        à esquerda dele (onde fica o ícone), os pixels do azul de 'ligado'.
        Pausado, o PGSharp troca o texto por 'AA(Pausado)': devolve 'pausado'."""
        icone = self._ler_icone(ctx, q)
        if icone is not None:
            return icone
        achado = ctx.achar(q, "pgsharp_andar_auto_texto")
        if achado is None:
            if ctx.achar(q, "pgsharp_andar_pausado_texto") is not None:
                self.ultima_leitura = "pausado"
                return "pausado"
            return None
        tx, ty, _, th = achado.rect
        lado = 2.5 * th
        cy = ty + th / 2
        rect = (int(tx - lado), int(cy - lado / 2), int(lado), int(lado))
        azuis = ctx.visao.contar_cor(q.img, "cor_andar_auto_ligado", rect)
        limiar = float(ctx.cfg.get("movimento.andar_auto_limiar_azul", 0.12))
        ligado = azuis >= limiar * th * th
        self.ultima_leitura = f"{azuis}px_texto{achado.score:.2f}"
        log.debug("Ícone do andar automático: %d px azuis (mínimo %.0f) -> %s",
                  azuis, limiar * th * th, "ligado" if ligado else "desligado")
        return "ligado" if ligado else "desligado"

    def _achar_icone(self, ctx: Contexto, q: Quadro):
        """Ícone da linha do Andar Automático (quadrado escuro: legível de dia e de noite, ao
        contrário do texto branco). Devolve ("andar" | "pausado", achado) ou None."""
        melhor = None
        for nome, elem in (("andar", "pgsharp_icone_andar"), ("pausado", "pgsharp_icone_pausado")):
            if not ctx.visao.calibrado(elem):
                continue
            a = ctx.achar(q, elem)
            if a is not None and (melhor is None or a.score > melhor[1].score):
                melhor = (nome, a)
        return melhor

    def _ler_icone(self, ctx: Contexto, q: Quadro) -> str | None:
        ic = self._achar_icone(ctx, q)
        if ic is None:
            return None
        nome, a = ic
        if nome == "pausado":
            self.ultima_leitura = f"icone_pausado{a.score:.2f}"
            return "pausado"
        azuis = ctx.visao.contar_cor(q.img, "cor_andar_auto_ligado", a.rect)
        minimo = float(ctx.cfg.get("movimento.icone_limiar_azul", 0.05)) * a.rect[2] * a.rect[3]
        self.ultima_leitura = f"icone{a.score:.2f}_{azuis}px"
        return "ligado" if azuis >= minimo else "desligado"

    def _linha_andar(self, ctx: Contexto, q: Quadro, texto: str):
        """Onde tocar na linha do Andar Automático: o texto ou, se não der para ler, o ícone."""
        achado = ctx.achar(q, texto)
        if achado is not None:
            return achado
        ic = self._achar_icone(ctx, q)
        if ic is None:
            return None
        if (texto == "pgsharp_andar_pausado_texto") != (ic[0] == "pausado"):
            return None
        return ic[1]

    def _salvar_print_estado(self, estado: str | None, q: Quadro) -> None:
        """Guarda o print quando a leitura do andar muda (diagnóstico de oscilação)."""
        if not self.salvar_prints:
            return
        try:
            pasta = caminhos.PASTA_PRINTS / "andar_auto"
            pasta.mkdir(parents=True, exist_ok=True)
            leitura = self.ultima_leitura if estado else "sem_menu"
            arq = pasta / f"{time.strftime('%Y%m%d_%H%M%S')}_{estado or 'nenhum'}_{leitura}.png"
            ok, buf = cv2.imencode(".png", q.img)
            if ok:
                buf.tofile(str(arq))
        except Exception as e:  # noqa: BLE001
            log.debug("Não salvei o print do andar: %s", e)

    def _logar_estado(self, estado: str | None, q: Quadro | None = None) -> None:
        if estado == self._estado_logado:
            return
        if q is not None:
            self._salvar_print_estado(estado, q)
        self._estado_logado = estado
        if estado == "ligado":
            log.info("Andar automático do PGSharp: ligado.")
        elif estado == "pausado":
            log.info("Andar automático do PGSharp: pausado.")
        elif estado == "desligado":
            log.info("Andar automático do PGSharp: desligado.")
        else:
            log.warning("Menu do PGSharp não visível: não consigo conferir o andar automático "
                        "(deixe o menu do PGSharp aberto).")

    def _conferir_pgsharp_encolhido(self, ctx: Contexto, q: Quadro) -> None:
        """Depois de o Android reiniciar, o PGSharp às vezes se desenha menor que a calibração
        (estrela de ~18 px em vez de ~33): nada do menu é reconhecido. Reabrir o jogo resolve."""
        if ctx.observar or ctx.relogio() - self.ultimo_reinicio_encolhido < 1800:
            return
        estrela = ctx.visao.calib.elemento("pgsharp_botao_menu")
        if not estrela:
            return
        esperado = estrela["recorte"][2]
        hsv = cv2.cvtColor(q.img[0:int(q.img.shape[0] * 0.3), 0:int(q.img.shape[1] * 0.1)], cv2.COLOR_BGR2HSV)
        n, _, st, _ = cv2.connectedComponentsWithStats(cv2.inRange(hsv, (15, 150, 180), (30, 255, 255)))
        tamanhos = [int(s[2]) for s in st[1:] if s[4] > 40 and abs(int(s[2]) - int(s[3])) <= 4]
        if tamanhos and max(tamanhos) < esperado * 0.75:
            self.ultimo_reinicio_encolhido = ctx.relogio()
            log.warning("Menu do PGSharp desenhado menor que o calibrado (estrela %d px, esperado ~%d); "
                        "reabrindo o jogo.", max(tamanhos), esperado)
            ctx.ctl.reiniciar_jogo()
            ctx.dormir(float(ctx.cfg.get("jogo.segundos_para_abrir", 60)))

    def _abrir_menu_pgsharp(self, ctx: Contexto, q: Quadro) -> Quadro | None:
        """Menu do PGSharp recolhido: toca na estrela (no máximo 1x por minuto,
        para nunca ficar abrindo e fechando). Devolve o novo quadro ou None."""
        if ctx.observar or ctx.relogio() - self.ultimo_abrir_menu < 60:
            return None
        estrela = ctx.achar(q, "pgsharp_botao_menu")
        if estrela is None:
            self._conferir_pgsharp_encolhido(ctx, q)
            return None
        self.ultimo_abrir_menu = ctx.relogio()
        log.info("Menu do PGSharp recolhido; abrindo pela estrela.")
        ctx.tocar_achado(estrela, "estrela do PGSharp", menu=True)
        ctx.dormir(1.5)
        q2 = ctx.capturar()
        return q2 if q2.tela == "mapa" else None

    def _andar_automatico(self, ctx: Contexto, q: Quadro) -> None:
        estado = self.estado_andar(ctx, q)
        if estado is None:
            q2 = self._abrir_menu_pgsharp(ctx, q)
            if q2 is not None:
                q, estado = q2, self.estado_andar(ctx, q2)
        self._logar_estado(estado, q)
        if estado == "pausado":
            if not self.pausa_pedida:      # ninguém pediu a pausa (ex.: sobrou de antes): retoma
                self.retomar(ctx, q)
            return
        if estado != "desligado":
            if estado == "ligado":
                self.falhas_andar = 0
            return
        # Só toca depois de confirmar num segundo print: tocar com ele ligado o desligaria.
        ctx.dormir(1.0)
        q2 = ctx.capturar()
        if q2.tela != "mapa":
            return
        confirmacao = self.estado_andar(ctx, q2)
        if confirmacao != "desligado":
            log.info("Leitura do andar mudou na confirmação (desligado -> %s); não toco.", confirmacao)
            self._logar_estado(confirmacao, q2)
            return
        if ctx.observar:
            log.info("[OBSERVAR] Andar automático desligado: ligaria (toque em 'Andar Automático', "
                     "Loop, OK).")
            return
        if self._ligar_andar(ctx, q2):
            self.falhas_andar = 0
            log.info("Andar automático ligado pelo bot (Loop).")
            return
        self.falhas_andar += 1
        log.warning("Não consegui ligar o andar automático (%d/%d).", self.falhas_andar, FALHAS_PARA_RESERVA)
        if self.falhas_andar >= FALHAS_PARA_RESERVA:
            self.falhas_andar = 0
            self.reserva_ate = ctx.relogio() + MINUTOS_RESERVA * 60
            log.warning("Andar automático falhou %d vezes; modo reserva por %d min.",
                        FALHAS_PARA_RESERVA, MINUTOS_RESERVA)

    # ------------------------------------------------------------ pausar / retomar (para caçar parado)
    def andando(self, ctx: Contexto) -> bool:
        """O bot está usando o andar automático (ligado ou pausado por ele)."""
        return self.modo_efetivo(ctx) == "andar_automatico" and self._estado_logado in ("ligado", "pausado")

    def pode_pausar(self, ctx: Contexto) -> bool:
        return not ctx.faltando(("pgsharp_andar_pausado_texto", "pgsharp_parar_pausar", "parar_pausar_pausar"))

    def pausar(self, ctx: Contexto, q: Quadro) -> bool:
        """Pausa o andar: toque em 'Andar Automático' -> PAUSAR. True se ficou pausado."""
        self.pausa_pedida = True
        if self.estado_andar(ctx, q) == "pausado":
            return True
        achado = self._linha_andar(ctx, q, "pgsharp_andar_auto_texto")
        if achado is None or ctx.observar:
            return False
        ctx.tocar_achado(achado, "Andar Automático (pausar)", menu=True)
        try:
            ctx.esperar_tela("pgsharp_parar_pausar", timeout=6)
        except TempoEsgotado:
            ctx.voltar_ao_mapa()
            return False
        ctx.ctl.tocar_ponto("parar_pausar_pausar")
        ctx.dormir(1.2)
        try:
            q2 = ctx.esperar_tela("mapa", timeout=8)
        except TempoEsgotado:            # pop-up no caminho (medalha, notícia...): o laço trata
            return False
        estado = self.estado_andar(ctx, q2)
        self._logar_estado(estado, q2)
        return estado == "pausado"

    def retomar(self, ctx: Contexto, q: Quadro | None = None) -> bool:
        """Retoma o andar pausado: um toque em 'AA(Pausado)'."""
        self.pausa_pedida = False
        q = ctx.capturar()        # sempre um print novo: um velho pode mostrar "pausado" já retomado
        if q.tela != "mapa" or ctx.observar:
            return False
        achado = self._linha_andar(ctx, q, "pgsharp_andar_pausado_texto")
        if achado is None:
            return self.estado_andar(ctx, q) == "ligado"
        ctx.tocar_achado(achado, "AA(Pausado) (retomar)", menu=True)
        ctx.dormir(1.2)
        q2 = ctx.capturar()
        estado = self.estado_andar(ctx, q2)
        self._logar_estado(estado, q2)
        return estado == "ligado"

    def _ligar_andar(self, ctx: Contexto, q: Quadro) -> bool:
        achado = self._linha_andar(ctx, q, "pgsharp_andar_auto_texto")
        if achado is None:
            return False
        ctx.tocar_achado(achado, "Andar Automático", menu=True)
        try:
            ctx.esperar_tela("pgsharp_andar_auto", timeout=8)
        except TempoEsgotado:
            ctx.voltar_ao_mapa()
            return False
        paradas = ctx.cfg.get("movimento.andar_auto_paradas")
        if paradas and ctx.visao.calibrado("gpx_quantidade"):
            ctx.ctl.tocar_ponto("gpx_quantidade")
            ctx.dormir(0.5)
            ctx.ctl.apagar_texto(4)
            ctx.ctl.digitar(str(int(paradas)))
            ctx.dormir(0.5)
        ctx.ctl.tocar_ponto("gpx_loop")
        ctx.dormir(0.5)
        ctx.ctl.tocar_ponto("gpx_ok")
        ctx.dormir(3.0)
        try:
            q = ctx.esperar_tela("mapa", timeout=10)
        except TempoEsgotado:
            ctx.voltar_ao_mapa()
            return False
        return self.estado_andar(ctx, q) == "ligado"
