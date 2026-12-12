"""Limpeza da bolsa: descarta em partes até chegar no limite, sem nunca passar dele."""
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from src.bot.modulos import bolsa
from src.bot.modulos.bolsa import LimparBolsa


class Jogo:
    """Bolsa falsa: páginas com itens; descartar() tira de verdade."""

    def __init__(self, paginas, limites):
        self.paginas, self.pag, self.limites = paginas, 0, limites
        self.descartes = []
        self.ctx = mock.Mock(observar=False)
        cfg = {"bolsa.limites": limites, "bolsa.nomes_bolas": {}}
        self.ctx.cfg.get = lambda c, p=None: cfg.get(c, p)
        self.ctx.visao.regiao.return_value = (40, 500, 600, 740)
        self.ctx.esperar_tela = lambda *a, **k: SimpleNamespace(
            img=np.full((1280, 720, 3), 10 + self.pag * 40, np.uint8))
        self.t = LimparBolsa()
        self.t._abrir_bolsa = mock.Mock()
        self.t.marcar_feita = mock.Mock()
        self.t._ler_pagina = lambda ctx, q, nomes: {n: (v, 300) for n, v in self.paginas[self.pag].items()}
        self.t._rolar = self.rolar
        self.t._descartar = self.descartar
        self.t._recolher_menu = lambda ctx: None

    def rolar(self, ctx):
        self.pag = min(self.pag + 1, len(self.paginas) - 1)

    def descartar(self, ctx, nome, y, n):
        self.descartes.append((nome, n))
        self.paginas[self.pag][nome] -= n
        return True

    def rodar(self):
        self.t.executar(self.ctx)
        return self


class TestLimpar(unittest.TestCase):
    def test_vai_ate_o_limite_em_todas_as_paginas(self):
        j = Jogo([{"Poké Bola": 87, "Ultra Bola": 68}, {"Reviver": 23}, {"Poção": 5}],
                 {"Poké Bola": 50, "Ultra Bola": 150, "Reviver": 0, "Poção": 5}).rodar()
        self.assertEqual(j.paginas, [{"Poké Bola": 50, "Ultra Bola": 68}, {"Reviver": 0}, {"Poção": 5}])
        self.assertEqual([n for _, n in j.descartes], [37, 23])

    def test_muito_excesso_nao_gasta_as_paginas(self):
        j = Jogo([{"Reviver": 400}, {"Poção": 30}], {"Reviver": 0, "Poção": 0}).rodar()
        self.assertEqual(j.paginas, [{"Reviver": 0}, {"Poção": 0}])

    def test_conta_que_nao_fecha_para_o_item(self):
        j = Jogo([{"Reviver": 40}], {"Reviver": 0})
        j.t._descartar = lambda ctx, nome, y, n: j.descartes.append(n) or True       # diz que tirou; não tirou
        j.rodar()
        self.assertEqual(j.descartes, [40])

    def test_falha_tenta_tres_vezes(self):
        j = Jogo([{"Reviver": 40}], {"Reviver": 0})
        j.t._descartar = lambda ctx, nome, y, n: bool(j.descartes.append(n))
        j.rodar()
        self.assertEqual(len(j.descartes), 3)


class TestDialogo(unittest.TestCase):
    def test_titulo(self):
        self.assertTrue(bolsa.titulo_confere("Descartar Poção Máxima?", "Poção Máxima"))
        self.assertFalse(bolsa.titulo_confere("Descartar Poção Máxima?", "Poção"))
        self.assertFalse(bolsa.titulo_confere("Descartar Hiperpoção?", "Superpoção"))
        self.assertFalse(bolsa.titulo_confere("Descartar Fruta Frambo dourada?", "Fruta Frambo"))
        self.assertFalse(bolsa.titulo_confere("", "Poção"))

    def descartar(self, titulo, leituras, quantidade=37):
        t, ctx = LimparBolsa(), mock.Mock()
        ctx.cfg.get = lambda c, p=None: p
        ctx.visao.ponto.return_value = (500, 570)
        ctx.esperar_tela.return_value = SimpleNamespace(img=np.zeros((1280, 720, 3), np.uint8))
        with mock.patch.object(bolsa.ocr, "ler", return_value=titulo), \
                mock.patch.object(bolsa, "_ler_qtd", side_effect=leituras):
            return t._descartar(ctx, "Poção", 300, quantidade), ctx

    def test_item_errado_cancela(self):
        ok, ctx = self.descartar("Descartar Poção Máxima?", [37])
        self.assertFalse(ok)
        ctx.ctl.tocar_ponto.assert_not_called()
        ctx.fechar_tela.assert_called_once()

    def test_segura_e_completa_no_toque(self):
        ok, ctx = self.descartar("Descartar Poção?", [33, 37])
        self.assertTrue(ok)
        ctx.ctl.arrastar.assert_called_once()
        ctx.ctl.tocar_ponto.assert_called_once_with("bolsa_descartar_ok")

    def test_quantidade_ilegivel_nunca_confirma(self):
        ok, ctx = self.descartar("Descartar Poção?", [None])
        self.assertFalse(ok)
        ctx.ctl.tocar_ponto.assert_not_called()


class TestLeitura(unittest.TestCase):
    def ler(self, textos):
        with mock.patch.object(bolsa.pytesseract, "image_to_string", side_effect=textos):
            return bolsa.ler_quantidade(np.full((1280, 720, 3), 255, np.uint8), 500)

    def test_so_aceita_leitura_concordante(self):
        self.assertEqual(self.ler(["87", "x87", "", "87"]), 87)
        self.assertIsNone(self.ler(["1", "113", "113", "113"]))
        self.assertIsNone(self.ler(["87", "", "", ""]))

    def test_item_fora_da_lista_e_ignorado(self):
        img = np.full((1280, 720, 3), 255, np.uint8)
        with mock.patch.object(bolsa.ocr, "ler", return_value="Fruta Frambo dourada"), \
                mock.patch.object(bolsa, "ler_quantidade", return_value=113):
            self.assertEqual(bolsa.ler_linhas(img, [500], ["Fruta Frambo", "Poké Bola"]), {})
            self.assertEqual(bolsa.ler_linhas(img, [500], ["Fruta Frambo dourada"]),
                             {"Fruta Frambo dourada": (113, 500)})


if __name__ == "__main__":
    unittest.main()
