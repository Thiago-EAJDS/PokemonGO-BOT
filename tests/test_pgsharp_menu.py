"""Menu do PGSharp: achar aberto, ler a velocidade pelo ícone, nunca tocar embaixo sem querer."""
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from src.bot.controle import Controle
from src.bot.modulos.captura import Captura, Encontro
from src.bot.modulos.movimento import Movimento
from src.iv import de_atributos
from src.notificacao import resumo_do_dia
from src.visao import pgsharp_menu as pm


def tela(velocidade="9.3", estrela_y=256, aberto=True):
    """Mapa escuro com a estrela amarela e, se aberto, as 7 linhas do menu."""
    img = np.full((1280, 720, 3), 60, np.uint8)
    img[estrela_y - 14:estrela_y + 14, 7:35] = (0, 200, 255)          # amarelo (BGR)
    if aberto:
        for k in range(pm.LINHAS):
            y = estrela_y + pm.PRIMEIRA + pm.PASSO * k
            if k == pm.LINHA_VELOCIDADE:
                img[y - 16:y + 16, 6:38][pm._modelos()[velocidade] > 0] = 255
            elif k in pm.ICONES_FIXOS:
                n = int(round(pm.ICONES_FIXOS[k] * 32))
                img[y - 16:y - 16 + n, 6:38] = 255
    return img


class TestMenu(unittest.TestCase):
    def test_le_cada_velocidade(self):
        for v in pm.VELOCIDADES:
            self.assertEqual(pm.velocidade(tela(v)), v)
        self.assertIsNone(pm.velocidade(tela(aberto=False)))

    def test_toques_ate_9_3(self):
        self.assertEqual([pm.toques_para_alvo(v) for v in pm.VELOCIDADES], [0, 4, 3, 2, 1])

    def test_giro_rapido_de_25_11_cai_no_menu(self):
        q = SimpleNamespace(img=tela(estrela_y=256))
        ctl = Controle(mock.Mock(), mock.Mock(), observar=False)
        ctl.ultimo = q
        self.assertFalse(ctl.tocar(61, 347, "Giro Rápido"))       # era a linha da velocidade
        ctl.disp.tocar.assert_not_called()
        self.assertTrue(ctl.tocar(61, 347, "velocidade", menu=True))
        self.assertTrue(ctl.tocar(400, 700, "Pokémon"))
        ctl.ultimo = SimpleNamespace(img=tela(aberto=False))
        self.assertTrue(ctl.tocar(61, 347, "Giro Rápido"))

    def test_volta_para_9_3(self):
        telas = iter([tela("30.0"), tela("60.0"), tela("0.0"), tela("9.3")])
        ctx = mock.Mock(observar=False, relogio=lambda: 100.0)
        ctx.cfg.get = lambda c, p=None: p
        ctx.capturar.side_effect = lambda: SimpleNamespace(img=next(telas))
        m = Movimento()
        self.assertTrue(m.conferir_velocidade(ctx, SimpleNamespace(img=tela("18.6"))))
        self.assertEqual(ctx.ctl.tocar.call_count, 4)
        self.assertTrue(all(c.kwargs.get("menu") for c in ctx.ctl.tocar.call_args_list))
        m.ultima_velocidade = -1e9
        ctx.ctl.tocar.reset_mock()
        self.assertFalse(m.conferir_velocidade(ctx, SimpleNamespace(img=tela("9.3"))))
        ctx.ctl.tocar.assert_not_called()


class TestEspecial(unittest.TestCase):
    def test_shiny_e_iv_alto(self):
        ctx = mock.Mock()
        ctx.cfg.get = lambda c, p=None: p
        self.assertEqual(Captura._especial(ctx, Encontro(0, shiny=True)), "shiny")
        self.assertTrue(Captura._especial(ctx, Encontro(0, iv=de_atributos(15, 14, 13))))
        self.assertFalse(Captura._especial(ctx, Encontro(0, iv=de_atributos(10, 10, 10))))
        self.assertFalse(Captura._especial(ctx, Encontro(0)))

    def test_resumo(self):
        txt = resumo_do_dia({"capturas": 1000, "encontros": 1100, "fugas": 30, "fugas_filtro": 0, "shinies": 2,
                             "pokestops": 400, "transferidos": 800, "melhor_iv": 100.0,
                             "segundos_rodando": 36000}, 1000)
        self.assertIn("Capturas: 1000 de 1000", txt)
        self.assertIn("Shinies: 2", txt)
        self.assertIn("10h00 (100 capturas por hora)", txt)


if __name__ == "__main__":
    unittest.main()
