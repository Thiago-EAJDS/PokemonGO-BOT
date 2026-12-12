"""OCR real com o Tesseract instalado (pulado se o Tesseract não existir)."""
import shutil
import unittest
from pathlib import Path

import cv2
import numpy as np

from src.bot.modulos.bolsa import identificar_itens
from src.iv import interpretar_iv
from src.visao import ocr

TEM_TESSERACT = bool(shutil.which("tesseract") or Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe").exists())


def texto(t: str, larg=420, alt=60, fundo=(40, 40, 40), cor=(255, 255, 255), escala=1.0) -> np.ndarray:
    img = np.full((alt, larg, 3), fundo, np.uint8)
    cv2.putText(img, t, (10, int(alt * 0.7)), cv2.FONT_HERSHEY_SIMPLEX, escala, cor, 2, cv2.LINE_AA)
    return img


@unittest.skipUnless(TEM_TESSERACT, "Tesseract não instalado")
class TestOCRReal(unittest.TestCase):
    def test_iv_branco_no_escuro(self):
        lido = ocr.ler(texto("IV 93.3% (15/14/13)"), idioma="eng")
        iv = interpretar_iv(lido)
        self.assertIsNotNone(iv, lido)
        self.assertEqual((iv.ataque, iv.defesa, iv.ps), (15, 14, 13), lido)

    def test_iv_escuro_no_claro(self):
        lido = ocr.ler(texto("IV 100% (15/15/15)", fundo=(240, 240, 240), cor=(20, 20, 20)), idioma="eng")
        self.assertTrue(interpretar_iv(lido).perfeito, lido)

    def test_numero_e_fracao(self):
        self.assertEqual(ocr.ler_numero(texto("x 128", larg=160)), 128)
        self.assertEqual(ocr.ler_fracao(texto("312/350", larg=200)), (312, 350))

    def test_linhas_da_bolsa(self):
        img = np.full((260, 420, 3), 245, np.uint8)
        for i, t in enumerate(["Pocao x35", "Superpocao x12", "Reviver x40"]):
            cv2.putText(img, t, (10, 50 + i * 80), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 2, cv2.LINE_AA)
        linhas = ocr.linhas_com_posicao(img, idioma="por")
        itens = identificar_itens(linhas, ["Poção", "Superpoção", "Reviver"])
        self.assertEqual({k: v[0] for k, v in itens.items()}, {"Poção": 35, "Superpoção": 12, "Reviver": 40},
                         linhas)
        # y de cada linha perto de onde foi desenhada (base 50/130/210, centro ~10px acima)
        for nome, base in (("Poção", 50), ("Superpoção", 130), ("Reviver", 210)):
            self.assertAlmostEqual(itens[nome][1], base - 10, delta=15)

    def test_portugues_disponivel(self):
        lido = ocr.ler(texto("Poção Brilhante", larg=360), idioma="por")
        self.assertIn("brilhante", ocr.normalizar_texto(lido))


if __name__ == "__main__":
    unittest.main()
