"""Testes do reconhecimento (OpenCV real sobre telas sintéticas)."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from src.visao import Calibracao, ElementoNaoCalibrado, Visao
from tests.simulador import ESTRELA, ROTULO, A, L, desenhar_tela


def nova_calib():
    tmp = Path(tempfile.mkdtemp())
    return Calibracao(tmp / "c.json", tmp / "rec")


class TestTelas(unittest.TestCase):
    def setUp(self):
        self.calib = nova_calib()
        for t in ("mapa", "encontro", "pokestop", "aviso_conta"):
            self.calib.adicionar_ancora(t, desenhar_tela(t), list(ROTULO), margem=10, limiar=0.9)
        self.v = Visao(self.calib)

    def test_identifica_cada_tela(self):
        for t in ("mapa", "encontro", "pokestop", "aviso_conta"):
            r = self.v.identificar(desenhar_tela(t))
            self.assertEqual(r.tela, t, r.candidatos)

    def test_desconhecida(self):
        r = self.v.identificar(desenhar_tela("bolsa"))
        self.assertIsNone(r.tela, r.candidatos)

    def test_alerta_tem_categoria(self):
        self.assertEqual(self.v.identificar(desenhar_tela("aviso_conta")).categoria, "alerta")

    def test_outra_resolucao_e_normalizada(self):
        grande = cv2.resize(desenhar_tela("encontro"), (L * 2, A * 2), interpolation=cv2.INTER_LINEAR)
        self.assertEqual(self.v.identificar(grande).tela, "encontro")
        self.assertEqual(self.v.escala_para_real(L * 2, A * 2), (2.0, 2.0))

    def test_tolerante_a_deslocamento_pequeno(self):
        img = desenhar_tela("mapa")
        desloc = np.roll(img, 6, axis=1)
        self.assertEqual(self.v.identificar(desloc).tela, "mapa")

    def test_persistencia(self):
        self.calib.salvar()
        de_novo = Calibracao(self.calib.arquivo, self.calib.pasta_recortes)
        self.assertEqual(Visao(de_novo).identificar(desenhar_tela("pokestop")).tela, "pokestop")

    def test_resolucao_diferente_na_calibracao_e_recusada(self):
        with self.assertRaises(ValueError):
            self.calib.adicionar_ancora("bolsa", np.zeros((100, 100, 3), np.uint8), [0, 0, 10, 10])


class TestElementos(unittest.TestCase):
    def setUp(self):
        self.calib = nova_calib()
        self.shiny = desenhar_tela("encontro", shiny=True)
        self.calib.definir_template("encontro_shiny", self.shiny, list(ESTRELA), margem=20, limiar=0.85)
        self.calib.definir_ponto("mapa_avatar", (180, 420), (L, A))
        self.calib.definir_regiao("encontro_iv", [10, 100, 200, 40], (L, A))
        self.v = Visao(self.calib)

    def test_achar_e_nao_achar(self):
        a = self.v.achar(self.shiny, "encontro_shiny")
        self.assertIsNotNone(a)
        self.assertAlmostEqual(a.x, ESTRELA[0] + ESTRELA[2] // 2, delta=2)
        self.assertIsNone(self.v.achar(desenhar_tela("encontro"), "encontro_shiny"))

    def test_ponto_regiao_e_falta(self):
        self.assertEqual(self.v.ponto("mapa_avatar"), (180, 420))
        self.assertEqual(self.v.recorte_regiao(self.shiny, "encontro_iv").shape[:2], (40, 200))
        with self.assertRaises(ElementoNaoCalibrado):
            self.v.ponto("encontro_bola")
        with self.assertRaises(ElementoNaoCalibrado):
            self.v.ponto("encontro_iv")   # tipo errado

    def test_achar_todos(self):
        img = desenhar_tela("ovos")
        for x in (60, 180, 300):
            cv2.circle(img, (x, 300), 20, (255, 255, 255), -1)
            cv2.circle(img, (x, 300), 8, (0, 0, 200), -1)
        self.calib.definir_template("ovo_sem_incubadora", img, [35, 275, 50, 50], limiar=0.9,
                                    busca_tela_inteira=True)
        achados = self.v.achar_todos(img, "ovo_sem_incubadora")
        self.assertEqual(sorted(a.x for a in achados), [60, 180, 300])

    def test_cor(self):
        img = desenhar_tela("mapa", blobs=[(100, 400), (250, 450)])
        self.calib.definir_cor("cor_pokestop", img, [94, 394, 12, 12])
        self.calib.definir_regiao("mapa_area_alcance", [0, 300, 360, 250], (L, A))
        blobs = self.v.blobs_cor(img, "cor_pokestop", "mapa_area_alcance")
        self.assertEqual(sorted((b.x, b.y) for b in blobs), [(100, 400), (250, 450)])
        self.assertEqual(self.v.blobs_cor(desenhar_tela("mapa"), "cor_pokestop", "mapa_area_alcance"), [])

    def test_barra(self):
        img = np.full((A, L, 3), 200, np.uint8)
        x0, w = 20, 300
        for i, valor in enumerate((15, 7, 0)):
            y = 100 + i * 50
            cv2.rectangle(img, (x0, y), (x0 + w, y + 12), (210, 210, 210), -1)     # trilho cinza
            fim = x0 + int(round(w * valor / 15))
            if valor:
                cv2.rectangle(img, (x0, y), (fim - 1, y + 12), (30, 140, 240), -1)  # laranja
            self.calib.definir_regiao(f"barra_{i}", [x0, y, w, 13], (L, A))
        fr = [self.v.fracao_barra(img, f"barra_{i}") for i in range(3)]
        self.assertAlmostEqual(fr[0], 1.0, delta=0.01)
        self.assertAlmostEqual(fr[1], 7 / 15, delta=0.01)
        self.assertEqual(fr[2], 0.0)


if __name__ == "__main__":
    unittest.main()
