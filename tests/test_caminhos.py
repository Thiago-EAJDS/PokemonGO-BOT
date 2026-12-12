"""Caminhos em máquinas diferentes: pasta com acento para o Tesseract."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import caminhos


class TestPastaSemAcento(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="caminhos_"))
        self.pasta = self.tmp / "Usuário João" / "tessdata"
        self.pasta.mkdir(parents=True)
        (self.pasta / "por.traineddata").write_bytes(b"x" * 10)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sem_acento_fica_igual(self):
        p = self.tmp / "normal"
        p.mkdir()
        self.assertEqual(caminhos.pasta_sem_acento(p), p)

    def test_com_acento_volta_sem_acento(self):
        r = caminhos.pasta_sem_acento(self.pasta)
        str(r).encode("ascii")                       # não pode levantar
        self.assertTrue((r / "por.traineddata").exists())

    def test_sem_nome_curto_copia_para_programdata(self):
        programdata = self.tmp / "ProgramData"
        with mock.patch("ctypes.windll.kernel32.GetShortPathNameW", return_value=0), \
                mock.patch.dict(os.environ, {"ProgramData": str(programdata)}):
            r = caminhos.pasta_sem_acento(self.pasta)
        self.assertEqual(r, programdata / "PokemonGO-BOT" / "tessdata")
        self.assertEqual((r / "por.traineddata").read_bytes(), b"x" * 10)


if __name__ == "__main__":
    unittest.main()
