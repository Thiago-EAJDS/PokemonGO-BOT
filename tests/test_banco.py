import csv
import datetime as dt
import tempfile
import threading
import unittest
from pathlib import Path

from src.banco import Banco
from src.iv import de_atributos


class TestBanco(unittest.TestCase):
    def test_virada_do_dia_com_hora_configurada(self):
        agora = [dt.datetime(2026, 11, 16, 23, 30)]
        b = Banco(":memory:", hora_virada=0, relogio=lambda: agora[0])
        b.incrementar("encontros", 5)
        agora[0] = dt.datetime(2026, 11, 17, 0, 10)
        self.assertEqual(b.dia()["encontros"], 0)
        self.assertEqual(b.dia("2026-11-16")["encontros"], 5)
        b4 = Banco(":memory:", hora_virada=4, relogio=lambda: agora[0])
        self.assertEqual(b4.hoje(), "2026-11-16")   # antes das 4h ainda é "ontem"

    def test_registros_e_exportacao(self):
        tmp = Path(tempfile.mkdtemp())
        b = Banco(tmp / "h.sqlite")
        b.registrar_captura("Dratini", de_atributos(15, 15, 15), shiny=True)
        b.registrar_captura("Pidgey", de_atributos(1, 2, 3))
        b.registrar_transferencia("Pidgey", 10, de_atributos(1, 2, 3), "IV baixo")
        b.evento("teste", "x")
        d = b.dia()
        self.assertEqual((d["capturas"], d["shinies"], d["transferidos"], d["melhor_iv"]), (2, 1, 1, 100.0))
        self.assertEqual(len(b.shinies()), 1)
        self.assertEqual(len(b.iv100()), 1)
        arquivos = b.exportar_csv(tmp / "csv")
        self.assertEqual(len(arquivos), 4)
        with (tmp / "csv" / "pogo_capturas.csv").open(encoding="utf-8-sig") as f:
            linhas = list(csv.reader(f, delimiter=";"))
        self.assertEqual(len(linhas), 3)
        b.fechar()

    def test_concorrencia(self):
        b = Banco(Path(tempfile.mkdtemp()) / "h.sqlite")
        def trabalho():
            for _ in range(200):
                b.incrementar("pokestops")
        ts = [threading.Thread(target=trabalho) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(b.dia()["pokestops"], 800)

    def test_campo_invalido(self):
        with self.assertRaises(ValueError):
            Banco(":memory:").incrementar("drop table")


if __name__ == "__main__":
    unittest.main()
