"""Vigia: sem progresso, reinicia o jogo; com progresso ou pausa, não."""
import unittest
from types import SimpleNamespace
from unittest import mock

from src.bot.maquina import Bot


class TestVigia(unittest.TestCase):
    def setUp(self):
        self.b = Bot.__new__(Bot)
        self.b.cfg = mock.Mock()
        self.b.cfg.get = lambda c, p=None: p
        self.b.banco = mock.Mock()
        self.b._salvar_print = mock.Mock()
        self.t = 0.0
        self.b.ctx = mock.Mock(observar=False, relogio=lambda: self.t)
        self.reinicios = self.b.ctx.ctl.reiniciar_jogo
        self.d = {"encontros": 5, "capturas": 5, "pokestops": 1}

    def passar(self, minutos, passo=10):
        with mock.patch("src.bot.maquina.avisar") as avisar:
            for _ in range(int(minutos * 60 / passo)):
                self.b._vigiar_progresso(SimpleNamespace(tela="mapa"), self.d, self.t)
                self.t += passo
        return avisar

    def test_sem_progresso_reinicia_com_espera_crescente_e_avisa(self):
        self.passar(9)
        self.assertEqual(self.reinicios.call_count, 0)
        self.passar(2)
        self.assertEqual(self.reinicios.call_count, 1)
        self.passar(15)
        self.assertEqual(self.reinicios.call_count, 1)
        self.passar(8)
        self.assertEqual(self.reinicios.call_count, 2)
        self.passar(45).assert_called_once()
        self.assertEqual(self.reinicios.call_count, 3)

    def test_com_progresso_nao_reinicia(self):
        for _ in range(6):
            self.passar(8)
            self.d = dict(self.d, encontros=self.d["encontros"] + 1)
        self.reinicios.assert_not_called()

    def test_pausa_nao_conta(self):
        self.passar(5)
        self.t += 3600
        self.passar(8)
        self.reinicios.assert_not_called()

    def test_observando_nunca_reinicia(self):
        self.b.ctx.observar = True
        self.passar(60)
        self.reinicios.assert_not_called()


if __name__ == "__main__":
    unittest.main()
