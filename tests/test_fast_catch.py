"""Fast catch: acompanha a bola, não toca depois de sair e só conta o que tem prova."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

from src.bot.modulos.captura import Captura, Encontro
from src.visao.pokemon_mapa import bola_no_alvo

VAZIO = np.full((1280, 720, 3), (90, 160, 90), np.uint8)


def com_bola(x, y):
    img = VAZIO.copy()
    cv2.circle(img, (x, y), 14, (30, 30, 220), -1)
    return img


class Ctx(SimpleNamespace):
    """Contexto falso com relógio próprio e uma fila de telas (a última se repete)."""

    def __init__(self, telas):
        super().__init__(t=0.0, telas=list(telas), cfg=mock.Mock(), visao=mock.Mock(), ctl=mock.Mock(),
                         banco=mock.Mock(), ritmo=mock.Mock(), observar=False)
        self.cfg.get = lambda chave, padrao=None: padrao
        self.visao.calibrado.return_value = False
        self.visao.calib.resolucao = (720, 1280)

    def relogio(self):
        return self.t

    def dormir(self, s):
        self.t += s

    def capturar(self):
        self.t += 0.03
        tela, img = self.telas.pop(0) if len(self.telas) > 1 else self.telas[0]
        return SimpleNamespace(tela=tela, img=img)


def nova():
    c = Captura()
    c.multitoque = mock.Mock()
    c.atual = Encontro(inicio=0)
    c.coletor = None
    c._contar_captura = mock.Mock()
    c._avaliar_ritmo = mock.Mock()
    return c


class TestBola(unittest.TestCase):
    def test_bola_no_alvo(self):
        self.assertTrue(bola_no_alvo(VAZIO, com_bola(370, 610), (360, 600)))
        self.assertFalse(bola_no_alvo(VAZIO, com_bola(360, 1000), (360, 600)))      # ainda voando
        self.assertFalse(bola_no_alvo(com_bola(360, 600), com_bola(360, 600), (360, 600)))  # Pokémon vermelho

    def test_chegou_foge(self):
        c, ctx = nova(), Ctx([(None, com_bola(360, 1000)), (None, com_bola(360, 600)), ("mapa", VAZIO)])
        self.assertTrue(c._arremesso_rapido(ctx, 360, 1180, 360, 500, 150, VAZIO, (360, 600)))
        c.multitoque.subir.assert_called_once_with(1)
        self.assertEqual(c.multitoque.tocar.call_count, 2)          # centro + fugir

    def test_errou_nao_foge_e_solta_o_dedo(self):
        c, ctx = nova(), Ctx([(None, com_bola(360, 1000))])
        self.assertFalse(c._arremesso_rapido(ctx, 360, 1180, 360, 500, 150, VAZIO, (360, 600)))
        c.multitoque.subir.assert_called_once_with(1)
        c.multitoque.tocar.assert_not_called()

    def test_falha_no_meio_solta_o_dedo(self):
        c, ctx = nova(), Ctx([(None, VAZIO)])
        c.multitoque.arrastar.side_effect = [None, OSError("cabo")]
        with self.assertRaises(OSError):
            c._arremesso_rapido(ctx, 360, 1180, 360, 500, 150, VAZIO, (360, 600))
        c.multitoque.subir.assert_called_once_with(1)


class TestFuga(unittest.TestCase):
    def test_saiu_na_transicao_toca_uma_vez_so(self):
        c, ctx = nova(), Ctx([("encontro", VAZIO), (None, VAZIO), (None, VAZIO), ("mapa", VAZIO)])
        c._fugir_rapido(ctx, [])
        self.assertEqual(c.multitoque.tocar.call_count, 1)

    def test_preso_no_encontro_repete_com_limite(self):
        c, ctx = nova(), Ctx([("encontro", VAZIO)])
        c._fugir_rapido(ctx, [])
        self.assertEqual(c.multitoque.tocar.call_count, 3)


class TestProva(unittest.TestCase):
    def conferir(self, telas, xp=False):
        c, ctx = nova(), Ctx(telas)
        e = c.atual
        with mock.patch.object(Captura, "_xp_no_mapa", return_value=xp):
            c._conferir_captura_rapida(ctx)
        return c, ctx, e

    def test_dialogo_na_frente_cancela_e_acha_o_pe(self):
        c, ctx, _ = self.conferir([("pgsharp_parar_andar", VAZIO), ("mapa", VAZIO)], xp=True)
        c._contar_captura.assert_called_once()
        ctx.ctl.voltar.assert_called_once()

    def test_sem_prova_nao_conta_fuga(self):
        c, ctx, _ = self.conferir([("mapa", VAZIO)])
        c._contar_captura.assert_not_called()
        ctx.banco.incrementar.assert_not_called()
        self.assertIsNone(c.atual)

    def test_mapa_que_demora_tambem_nao_vira_fuga(self):
        c, ctx, e = self.conferir([(None, VAZIO)])
        self.assertTrue(e.indefinido)
        c.ao_voltar_ao_mapa(ctx)
        ctx.banco.incrementar.assert_not_called()

    def test_continua_no_encontro_segue_normal(self):
        c, _, e = self.conferir([("encontro", VAZIO)])
        self.assertIs(c.atual, e)
        self.assertFalse(e.indefinido)


if __name__ == "__main__":
    unittest.main()
