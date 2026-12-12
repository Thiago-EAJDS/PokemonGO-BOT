"""Shiny pela linha do IV do PGSharp (imagens sintéticas no formato 720x1280)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from src.iv import FiltroIV, de_atributos, decidir_captura
from src.bot.modulos.captura import Captura, Encontro
from src.visao.shiny import achar_linha_iv, emoji_shiny


def tela(emoji=False, linha=True, fundo=(200, 220, 120), cor_iv=(255, 255, 255)):
    img = np.full((1280, 720, 3), fundo, np.uint8)
    if not linha:
        return img
    x1 = 475 if emoji else 452
    img[249:290, 256:x1 + 14] //= 2                     # caixa escura semitransparente
    cv2.fillPoly(img, [np.array([[272, 262], [288, 262], [280, 272]])], (255, 255, 255))
    for x in range(294, x1 - 24, 12):                   # letras
        cv2.rectangle(img, (x, 260), (x + 6, 278), cor_iv if 330 < x < 350 else (255, 255, 255), 2)
    cx = x1 - 12
    if emoji:
        cv2.fillPoly(img, [np.array([[cx, 258], [cx + 4, 265], [cx + 11, 269], [cx + 4, 273], [cx, 280],
                                     [cx - 4, 273], [cx - 11, 269], [cx - 4, 265]])], (50, 200, 255))
    return img


class TestSoShiny(unittest.TestCase):
    def decidir(self, iv, shiny, ignorar=True, conferido=True):
        return decidir_captura("so_shiny", FiltroIV(minimo_porcentagem=80), iv, shiny, ignorar, conferido)[0]

    def test_comum_nunca(self):
        self.assertFalse(self.decidir(de_atributos(15, 15, 15), False))

    def test_shiny_ignorando_o_iv(self):
        self.assertTrue(self.decidir(de_atributos(0, 0, 1), True))

    def test_shiny_so_com_o_iv_do_filtro(self):
        self.assertFalse(self.decidir(de_atributos(0, 0, 1), True, ignorar=False))
        self.assertTrue(self.decidir(de_atributos(15, 15, 14), True, ignorar=False))
        self.assertTrue(self.decidir(None, True, ignorar=False))          # IV ilegível: não perde o shiny

    def test_sem_conferir_captura(self):
        self.assertTrue(self.decidir(None, False, conferido=False))

    def test_nos_outros_modos_shiny_sempre(self):
        for modo in ("capturar_tudo", "filtro_iv"):
            self.assertTrue(decidir_captura(modo, FiltroIV(), de_atributos(0, 0, 1), True, False)[0])


class TestShiny(unittest.TestCase):
    def test_com_e_sem_emoji(self):
        self.assertIs(emoji_shiny(tela(emoji=True))[0], True)
        self.assertIs(emoji_shiny(tela())[0], False)

    def test_numero_do_iv_colorido_nao_e_shiny(self):
        for cor in ((0, 255, 0), (220, 170, 20), (220, 0, 220)):
            self.assertIs(emoji_shiny(tela(cor_iv=cor))[0], False)

    def test_fundo_amarelo_atras_da_caixa_nao_e_shiny(self):
        self.assertIs(emoji_shiny(tela(fundo=(40, 210, 255)))[0], False)

    def test_sem_linha_nao_sabe(self):
        self.assertIsNone(emoji_shiny(tela(linha=False))[0])
        self.assertIsNone(achar_linha_iv(np.zeros((640, 360, 3), np.uint8)))

    def test_linha_que_aparece_depois_do_primeiro_print(self):
        c, e = Captura(), Encontro(inicio=99, bola_ok=True, fugimos=False, capturar=False)
        ctx = mock.Mock()
        ctx.visao.normalizar = lambda img: img
        ctx.visao.calibrado.return_value = False
        ctx.relogio.return_value = 100.0
        ctx.cfg.get = lambda chave, padrao=None: padrao
        ctx.modo, ctx.filtro = "capturar_tudo", FiltroIV()
        c.atual = e
        with mock.patch.object(Captura, "_guardar_shiny") as salvar:
            c._conferir_shiny(ctx, mock.Mock(img=tela(linha=False)), e)
            self.assertEqual((e.shiny, e.linha_vista), (False, False))
            c._conferir_shiny(ctx, mock.Mock(img=tela(emoji=True)), e)
        self.assertEqual((e.shiny, e.capturar, e.motivo, e.bola_ok), (True, True, "shiny", False))
        salvar.assert_called_once()
        # a linha do shiny que sobrou na tela não marca o encontro seguinte...
        outro = c.atual = Encontro(inicio=99.5)
        c._conferir_shiny(ctx, mock.Mock(img=tela(emoji=True)), outro)
        self.assertFalse(outro.shiny)
        # ...e a linha seguinte (a do próprio encontro) continua sendo conferida
        self.assertFalse(outro.linha_vista)
        # se depois de um tempo continua igual, é a linha deste encontro mesmo
        ctx.relogio.return_value = 103.0
        with mock.patch.object(Captura, "_guardar_shiny"):
            c._conferir_shiny(ctx, mock.Mock(img=tela(emoji=True)), outro)
        self.assertTrue(outro.shiny)


if __name__ == "__main__":
    unittest.main()
