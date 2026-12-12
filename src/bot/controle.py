"""Controle: ponte entre o bot (coordenadas de calibração) e o dispositivo
(pixels reais). No modo "somente observar" nenhum toque é enviado: a ação só
é registrada no log e na miniatura."""
from __future__ import annotations

import logging
import random
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from ..dispositivo import TECLA_ENTER, TECLA_VOLTAR, DispositivoBase
from ..visao import Reconhecimento, Visao

log = logging.getLogger("pogo.controle")


@dataclass
class Quadro:
    img: np.ndarray                    # já na resolução de calibração
    rec: Reconhecimento
    ts: float = field(default_factory=time.time)

    @property
    def tela(self) -> str | None:
        return self.rec.tela


@dataclass
class Acao:
    tipo: str            # toque | arrasto | tecla | texto | app
    rotulo: str
    pontos: tuple = ()
    ts: float = field(default_factory=time.time)
    executada: bool = True


class Controle:
    def __init__(self, disp: DispositivoBase, visao: Visao, observar: bool = True, tremor_px: int = 3):
        self.disp = disp
        self.visao = visao
        self.observar = observar
        self.tremor_px = tremor_px
        self._escala = (1.0, 1.0)
        self.acoes: deque[Acao] = deque(maxlen=20)
        self.ultimo: Quadro | None = None

    # ---------------------------------------------------------- tela
    def capturar(self) -> Quadro:
        if not hasattr(self, "_trava_print"):
            import threading
            self._trava_print = threading.Lock()
        with self._trava_print:                 # a análise em paralelo também tira prints
            real = self.disp.print()
        alt, larg = real.shape[:2]
        self._escala = self.visao.escala_para_real(larg, alt)
        img = self.visao.normalizar(real)
        q = Quadro(img, self.visao.identificar(img))
        self.ultimo = q
        return q

    def _real(self, x: float, y: float, tremor: bool = True) -> tuple[int, int]:
        sx, sy = self._escala
        t = self.tremor_px if tremor else 0
        dx = random.randint(-t, t) if t else 0
        dy = random.randint(-t, t) if t else 0
        return int(round(x * sx)) + dx, int(round(y * sy)) + dy

    def _registrar(self, acao: Acao) -> None:
        acao.executada = not self.observar
        self.acoes.append(acao)
        prefixo = "[OBSERVAR] tocaria" if self.observar else "toque"
        if acao.tipo == "toque":
            log.debug("%s %s em %s", prefixo, acao.rotulo, acao.pontos)
        elif self.observar:
            log.debug("[OBSERVAR] faria %s: %s %s", acao.tipo, acao.rotulo, acao.pontos)

    # ---------------------------------------------------------- ações
    def sob_menu(self, x: float, y: float) -> bool:
        """O ponto está embaixo do menu aberto do PGSharp (no último print)? O menu é desenhado por
        cima de tudo: um toque ali muda a velocidade, abre o mapa, o teleporte... (25/11: o Giro
        Rápido ficou embaixo da linha da velocidade e o bot foi de 9,3 a 60 km/h)."""
        q = self.ultimo
        if q is None:
            return False
        if getattr(self, "_zona_de", None) is not q:
            from ..visao import pgsharp_menu
            self._zona_de, self._zona = q, pgsharp_menu.zona(q.img)
        if self._zona is None:
            return False
        zx, zy, zw, zh = self._zona
        return zx <= x < zx + zw and zy <= y < zy + zh

    def tocar(self, x: float, y: float, rotulo: str = "", menu: bool = False) -> bool:
        """Toca; False se recusou porque o ponto está embaixo do menu do PGSharp (menu=True é para
        os toques que querem mesmo o menu)."""
        if not menu and self.sob_menu(x, y):
            log.info("Não toco em %s (%d, %d): está embaixo do menu do PGSharp.", rotulo or "ponto", x, y)
            return False
        self._registrar(Acao("toque", rotulo, ((int(x), int(y)),)))
        if not self.observar:
            self.disp.tocar(*self._real(x, y))
        return True

    def tocar_ponto(self, id_elem: str) -> bool:
        x, y = self.visao.ponto(id_elem)
        return self.tocar(x, y, id_elem)

    def arrastar(self, x1: float, y1: float, x2: float, y2: float, ms: int = 300, rotulo: str = "") -> None:
        self._registrar(Acao("arrasto", rotulo, ((int(x1), int(y1)), (int(x2), int(y2)))))
        if not self.observar:
            a, b = self._real(x1, y1), self._real(x2, y2)
            self.disp.arrastar(a[0], a[1], b[0], b[1], int(ms))

    def toque_longo(self, x: float, y: float, ms: int = 800, rotulo: str = "") -> None:
        if self.sob_menu(x, y):
            log.info("Não toco em %s (%d, %d): está embaixo do menu do PGSharp.", rotulo or "ponto", x, y)
            return
        self._registrar(Acao("toque", rotulo + " (longo)", ((int(x), int(y)),)))
        if not self.observar:
            a = self._real(x, y, tremor=False)
            self.disp.arrastar(a[0], a[1], a[0], a[1], int(ms))

    def voltar(self) -> None:
        self._registrar(Acao("tecla", "voltar"))
        if not self.observar:
            self.disp.tecla(TECLA_VOLTAR)

    def tecla(self, codigo: int, rotulo: str = "") -> None:
        self._registrar(Acao("tecla", rotulo or f"tecla {codigo}"))
        if not self.observar:
            self.disp.tecla(int(codigo))

    def enter(self) -> None:
        self._registrar(Acao("tecla", "enter"))
        if not self.observar:
            self.disp.tecla(TECLA_ENTER)

    def apagar_texto(self, vezes: int = 40) -> None:
        self._registrar(Acao("tecla", f"apagar x{vezes}"))
        if not self.observar:
            for _ in range(vezes):
                self.disp.tecla(67)  # KEYCODE_DEL

    def digitar(self, texto: str) -> None:
        self._registrar(Acao("texto", texto))
        if not self.observar:
            self.disp.digitar(texto)

    def reiniciar_jogo(self) -> None:
        self._registrar(Acao("app", "reiniciar jogo"))
        if not self.observar:
            self.disp.fechar_jogo()
            time.sleep(3)
            self.disp.abrir_jogo()

    def abrir_jogo(self) -> None:
        self._registrar(Acao("app", "abrir jogo"))
        if not self.observar:
            self.disp.abrir_jogo()
