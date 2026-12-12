"""Simulador do emulador para testes: telas sintéticas + dispositivo falso."""
from __future__ import annotations

import tempfile
import zlib
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from src.banco import Banco
from src.bot.contexto import Sinais
from src.bot.maquina import Bot
from src.config import Config
from src.visao import Calibracao

L, A = 360, 640
ROTULO = (10, 10, 300, 50)          # onde fica o nome da tela (âncora)
ESTRELA = (300, 80, 40, 40)         # indicador de shiny no encontro


def _fundo(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = rng.integers(40, 90, size=(A // 8, L // 8, 3), dtype=np.uint8)
    return cv2.resize(base, (L, A), interpolation=cv2.INTER_NEAREST)


def desenhar_tela(nome: str, shiny: bool = False, blobs: list[tuple[int, int]] = ()) -> np.ndarray:
    img = _fundo(zlib.crc32(nome.encode()) % 1000)
    x, y, w, h = ROTULO
    cv2.rectangle(img, (x, y), (x + w, y + h), (235, 235, 235), -1)
    cv2.putText(img, nome.upper()[:14], (x + 6, y + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    if shiny:
        sx, sy, sw, sh = ESTRELA
        pts = np.array([[sx + 20, sy], [sx + 26, sy + 15], [sx + 40, sy + 15], [sx + 29, sy + 25],
                        [sx + 33, sy + 40], [sx + 20, sy + 31], [sx + 7, sy + 40], [sx + 11, sy + 25],
                        [sx, sy + 15], [sx + 14, sy + 15]], np.int32)
        cv2.fillPoly(img, [pts], (0, 215, 255))
    for bx, by in blobs:
        cv2.circle(img, (bx, by), 14, (230, 160, 20), -1)   # pokéstop azul (BGR)
    return img


class DispFalso:
    """Dispositivo falso. `regras_toque[tela]` recebe (x, y) e devolve a nova
    tela (ou None para ficar); `regras_arrasto[tela]` idem para arrastos."""

    def __init__(self, tela_inicial: str = "mapa"):
        self.tela = tela_inicial
        self.toques: list[tuple[str, int, int]] = []
        self.arrastos: list[tuple[str, tuple]] = []
        self.teclas: list[int] = []
        self.textos: list[str] = []
        self.aberto = True
        self.aberturas = 0
        self.shiny = False
        self.blobs: list[tuple[int, int]] = []
        self.regras_toque: dict[str, Callable] = {}
        self.regras_arrasto: dict[str, Callable] = {}
        self.regras_voltar: dict[str, str] = {}
        self.prints = 0
        self.ao_print: Callable[["DispFalso"], None] | None = None
        self.desenhar = desenhar_tela

    def conectar(self) -> None:
        pass

    def print(self) -> np.ndarray:
        self.prints += 1
        if self.ao_print:
            self.ao_print(self)
        return self.desenhar(self.tela, shiny=self.shiny and self.tela == "encontro",
                             blobs=self.blobs if self.tela == "mapa" else [])

    def tocar(self, x: int, y: int) -> None:
        self.toques.append((self.tela, x, y))
        regra = self.regras_toque.get(self.tela)
        if regra:
            nova = regra(x, y)
            if nova:
                self.tela = nova

    def arrastar(self, x1, y1, x2, y2, ms=300) -> None:
        self.arrastos.append((self.tela, (x1, y1, x2, y2)))
        regra = self.regras_arrasto.get(self.tela)
        if regra:
            nova = regra(x1, y1, x2, y2)
            if nova:
                self.tela = nova

    def tecla(self, codigo: int) -> None:
        self.teclas.append(codigo)
        if codigo == 4 and self.tela in self.regras_voltar:
            self.tela = self.regras_voltar[self.tela]

    def digitar(self, texto: str) -> None:
        self.textos.append(texto)

    def abrir_jogo(self) -> None:
        self.aberto = True
        self.aberturas += 1

    def fechar_jogo(self) -> None:
        self.aberto = False

    def jogo_em_primeiro_plano(self) -> bool:
        return self.aberto


def perto(x, y, alvo, raio=30) -> bool:
    return abs(x - alvo[0]) <= raio and abs(y - alvo[1]) <= raio


PONTOS = {
    "mapa_avatar": (180, 420), "mapa_botao_menu": (180, 600), "mapa_botao_perfil": (40, 600),
    "encontro_bola": (180, 580), "encontro_alvo": (180, 300), "encontro_botao_fugir": (30, 70),
    "pokestop_centro": (180, 320), "tela_centro": (180, 320),
    "menu_botao_pokemon": (100, 450), "menu_botao_itens": (260, 450),
    "caixa_slot_1": (60, 200), "caixa_slot_2": (180, 200), "caixa_slot_4": (60, 320),
    "caixa_busca": (180, 120), "detalhe_menu": (320, 600),
}
BOTAO_FECHAR = (180, 615)   # onde o X é desenhado


def desenhar_com_x(nome, shiny=False, blobs=()):
    img = desenhar_tela(nome, shiny, blobs)
    if nome != "mapa":
        cv2.circle(img, BOTAO_FECHAR, 18, (250, 250, 250), -1)
        cv2.line(img, (170, 605), (190, 625), (30, 30, 30), 3)
        cv2.line(img, (190, 605), (170, 625), (30, 30, 30), 3)
    return img


class Cenario:
    """Monta calibração, config e bot sobre o DispFalso."""

    def __init__(self, telas: list[str], cfg_extra: dict | None = None, observar: bool = False):
        self.tmp = Path(tempfile.mkdtemp(prefix="pogo_teste_"))
        self.disp = DispFalso()
        self.disp.desenhar = desenhar_com_x
        self.calib = Calibracao(self.tmp / "calibracao.json", self.tmp / "recortes")
        for t in telas:
            self.calib.adicionar_ancora(t, desenhar_com_x(t), list(ROTULO), margem=10, limiar=0.9)
        for nome, xy in PONTOS.items():
            self.calib.definir_ponto(nome, xy, (L, A))
        bx, by = BOTAO_FECHAR
        self.calib.definir_template("botao_fechar", desenhar_com_x("encontro"), [bx - 12, by - 12, 24, 24],
                                    margem=10, limiar=0.9)
        self.relogio_s = 0.0
        dados = {"somente_observar": observar, "meta_capturas_dia": 3, "teto_encontros_dia": 50,
                 "captura": {"detectar_pokemon": False},   # o mapa sintético não tem Pokémon desenhados
                 "tempos": {"intervalo_print_s": 0.5, "print_parado_reiniciar_s": 0},
                 "limpeza_caixa": {"ligado": False}, "funcoes": {"pokestops": False, "limpar_bolsa": False,
                                                                 "presentes": False, "incubadora": False,
                                                                 "companheiro": False}}
        if cfg_extra:
            from src.config import mesclar
            dados = mesclar(dados, cfg_extra)
        self.cfg = Config.de_dict(dados)
        self.banco = Banco(":memory:")
        self.sinais = SinaisTeste()
        self.bot = Bot(self.cfg, self.disp, self.sinais, calib=self.calib, banco=self.banco,
                       relogio=self.relogio, dormir=self.dormir, salvar_desconhecidas=False)

    def relogio(self) -> float:
        return self.relogio_s

    def dormir(self, s: float) -> None:
        self.relogio_s += s

    def limitar_prints(self, n: int) -> None:
        def _ao_print(d):
            if d.prints > n:
                self.bot.ctx.pedir_parada()
        self.disp.ao_print = _ao_print


class SinaisTeste(Sinais):
    def __init__(self):
        self.alertas: list[tuple[str, str]] = []
        self.confirmacoes: list[list[dict]] = []
        self.ultimo_status: dict = {}

    def alerta(self, titulo, texto):
        self.alertas.append((titulo, texto))

    def status(self, dados):
        self.ultimo_status = dados

    def transferencias_para_confirmar(self, candidatos):
        self.confirmacoes.append(candidatos)
