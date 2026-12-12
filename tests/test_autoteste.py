"""O autoteste do pacote (o mesmo que o empacotamento roda no .exe) passa pelo código."""
import tempfile
import unittest
from pathlib import Path

from src import autoteste


class TestAutoteste(unittest.TestCase):
    def test_carrega_tudo_que_o_bot_usa(self):
        with tempfile.TemporaryDirectory() as tmp:
            rel = Path(tmp) / "autoteste.txt"
            codigo = autoteste.main([str(rel)])
            texto = rel.read_text(encoding="utf-8")
        self.assertEqual(codigo, 0, texto)
        self.assertNotIn("FALHOU", texto)
        self.assertEqual(texto.count("OK "), len(autoteste.TESTES))


if __name__ == "__main__":
    unittest.main()
