"""Testes da lógica pura: IV, regras, espécies, meta, bolsa, busca, config."""
import ast
import json
import re
import tempfile
import unittest
from pathlib import Path

from src import caminhos
from src.bot.modulos.bolsa import identificar_itens
from src.bot.modulos.caixa import busca_por_estrelas
from src.config import Config, completar_config, mesclar
from src.dispositivo import texto_para_input
from src.especies import eh_lendario_ou_mitico
from src.iv import (IV, CorteTransferencia, FiltroIV, InfoPokemon, de_atributos, decidir_captura,
                    decidir_transferencia, interpretar_iv, iv_de_barras)
from src.meta import Ritmo
from src.visao.ocr import extrair_fracao


class TestInterpretarIV(unittest.TestCase):
    def test_formatos(self):
        casos = {
            "IV 93.3% (15/14/13)": (15, 14, 13, 93.3),
            "93,3% 15/14/13": (15, 14, 13, 93.3),
            "15/14/13": (15, 14, 13, 93.3),
            "A15 D14 S13": (15, 14, 13, 93.3),
            "Atk: 15 Def: 14 HP: 13": (15, 14, 13, 93.3),
            "0/0/0": (0, 0, 0, 0.0),
            "15|15|15": (15, 15, 15, 100.0),
        }
        for txt, (a, d, s, p) in casos.items():
            iv = interpretar_iv(txt)
            self.assertIsNotNone(iv, txt)
            self.assertEqual((iv.ataque, iv.defesa, iv.ps), (a, d, s), txt)
            self.assertAlmostEqual(iv.porcentagem, p, places=1, msg=txt)

    def test_so_porcentagem(self):
        self.assertEqual(interpretar_iv("IV: 82%").porcentagem, 82.0)
        self.assertEqual(interpretar_iv("100%").porcentagem, 100.0)
        self.assertEqual(interpretar_iv("IV 7O%").porcentagem, 70.0)   # O lido no lugar de 0

    def test_ilegivel_ou_incoerente(self):
        for txt in ("", "Pikachu", "CP 1234", "IV ??", "16/15/15", "99% (0/0/0)"):
            self.assertIsNone(interpretar_iv(txt), txt)

    def test_perfeito(self):
        self.assertTrue(de_atributos(15, 15, 15).perfeito)
        self.assertTrue(IV(porcentagem=100).perfeito)
        self.assertFalse(de_atributos(15, 15, 14).perfeito)

    def test_barras(self):
        self.assertEqual(iv_de_barras((1.0, 14 / 15, 0.0)), de_atributos(15, 14, 0))
        self.assertEqual(iv_de_barras((0.5 + 0.5 / 15, 0.2, 0.4)), de_atributos(8, 3, 6))
        self.assertIsNone(iv_de_barras((0.5, 0.5, 0.5)))      # 7,5: entre dois valores
        self.assertIsNone(iv_de_barras((None, 0.2, 0.2)))


class TestDecisaoCaptura(unittest.TestCase):
    f = FiltroIV(tipo="porcentagem", minimo_porcentagem=80)

    def test_capturar_tudo(self):
        self.assertTrue(decidir_captura("capturar_tudo", self.f, de_atributos(0, 0, 0), False)[0])

    def test_filtro(self):
        self.assertTrue(decidir_captura("filtro_iv", self.f, IV(porcentagem=80), False)[0])
        self.assertFalse(decidir_captura("filtro_iv", self.f, IV(porcentagem=79.9), False)[0])

    def test_shiny_sempre(self):
        self.assertTrue(decidir_captura("filtro_iv", self.f, de_atributos(0, 0, 0), True)[0])

    def test_iv_ilegivel_captura(self):
        self.assertTrue(decidir_captura("filtro_iv", self.f, None, False)[0])

    def test_atributos(self):
        f = FiltroIV(tipo="atributos", minimo_ataque=15, minimo_defesa=0, minimo_ps=10)
        self.assertTrue(decidir_captura("filtro_iv", f, de_atributos(15, 0, 10), False)[0])
        self.assertFalse(decidir_captura("filtro_iv", f, de_atributos(14, 15, 15), False)[0])


class TestTransferencia(unittest.TestCase):
    corte = CorteTransferencia(tipo="porcentagem", porcentagem=60, protegidas=("Dratini",))

    def p(self, **kw):
        base = dict(nome="Pidgey", pc=100, iv=IV(porcentagem=40))
        base.update(kw)
        return InfoPokemon(**base)

    def test_transfere_abaixo_do_corte(self):
        self.assertTrue(decidir_transferencia(self.p(), self.corte)[0])
        self.assertTrue(decidir_transferencia(self.p(iv=IV(porcentagem=60)), self.corte)[0])  # igual
        self.assertFalse(decidir_transferencia(self.p(iv=IV(porcentagem=60.1)), self.corte)[0])

    def test_protecoes(self):
        casos = {
            "shiny": self.p(shiny=True), "favorito": self.p(favorito=True),
            "companheiro": self.p(companheiro=True), "indicador": self.p(lendario=True),
            "lendario": self.p(nome="Mewtwo"), "mitico": self.p(nome="Mew"), "ultra": self.p(nome="Kartana"),
            "protegida": self.p(nome="dratini"), "iv None": self.p(iv=None),
            "nome vazio": self.p(nome=" "), "detector": self.p(detectores_ok=False),
        }
        for rotulo, poke in casos.items():
            self.assertFalse(decidir_transferencia(poke, self.corte)[0], rotulo)

    def test_100_nunca(self):
        c = CorteTransferencia(tipo="porcentagem", porcentagem=100)
        self.assertFalse(decidir_transferencia(self.p(iv=de_atributos(15, 15, 15)), c)[0])
        self.assertTrue(decidir_transferencia(self.p(iv=de_atributos(15, 15, 14)), c)[0])

    def test_sem_corte(self):
        self.assertFalse(decidir_transferencia(self.p(), CorteTransferencia())[0])

    def test_atributos(self):
        todos = CorteTransferencia(tipo="atributos", ataque=10, defesa=10, ps=10, combinacao="todos")
        qualquer = CorteTransferencia(tipo="atributos", ataque=10, defesa=10, ps=10, combinacao="qualquer")
        poke = self.p(iv=de_atributos(5, 15, 15))
        self.assertFalse(decidir_transferencia(poke, todos)[0])
        self.assertTrue(decidir_transferencia(poke, qualquer)[0])
        self.assertFalse(decidir_transferencia(self.p(iv=IV(porcentagem=10)), todos)[0])  # sem atributos
        so_ataque = CorteTransferencia(tipo="atributos", ataque=3)
        self.assertTrue(decidir_transferencia(self.p(iv=de_atributos(3, 15, 15)), so_ataque)[0])


class TestEspecies(unittest.TestCase):
    def test_reconhece(self):
        for n in ("Mewtwo", "MEWTW0", "Ho-Oh", "Tapu Koko", "tapu koko", "Rayquaza", "Raykuaza", "Mew",
                  "Zacian", "Type: Null", "Celebi"):
            self.assertTrue(eh_lendario_ou_mitico(n), n)

    def test_comuns(self):
        for n in ("Pidgey", "Meowth", "Raichu", "Eevee", "Magikarp", "Rattata", "Zubat", "Lapras", ""):
            self.assertFalse(eh_lendario_ou_mitico(n), n)


class TestRitmo(unittest.TestCase):
    def test_relaxa_ate_capturar_tudo(self):
        r = Ritmo(meta=100, teto=200, passo_porcentagem=30, encontros_entre_ajustes=10)
        filtro = FiltroIV(minimo_porcentagem=80)
        modo = "filtro_iv"
        enc = cap = 0
        ajustes = []
        for _ in range(60):
            enc += 1
            r.registrar_encontro(False)
            aj = r.avaliar(cap, enc, modo, filtro)
            if aj:
                modo, filtro = aj.modo, aj.filtro
                ajustes.append(aj)
        self.assertEqual([a.filtro.minimo_porcentagem for a in ajustes[:2]], [50, 20])
        self.assertEqual(modo, "capturar_tudo")

    def test_nao_relaxa_se_no_ritmo(self):
        r = Ritmo(meta=100, teto=8000, encontros_entre_ajustes=10)
        f = FiltroIV(minimo_porcentagem=80)
        for i in range(50):
            r.registrar_encontro(i % 2 == 0)
            self.assertIsNone(r.avaliar(i // 2, i + 1, "filtro_iv", f))

    def test_atributos(self):
        r = Ritmo(meta=100, teto=120, passo_atributo=5, encontros_entre_ajustes=10)
        f = FiltroIV(tipo="atributos", minimo_ataque=10, minimo_defesa=5, minimo_ps=0)
        for _ in range(10):
            r.registrar_encontro(False)
        aj = r.avaliar(0, 10, "filtro_iv", f)
        self.assertEqual((aj.filtro.minimo_ataque, aj.filtro.minimo_defesa), (5, 0))

    def test_situacao(self):
        r = Ritmo(meta=1000, teto=8000)
        self.assertTrue(r.situacao(1000, 1200).meta_batida)
        self.assertTrue(r.situacao(10, 8000).teto_atingido)


class TestBolsa(unittest.TestCase):
    def test_identificar(self):
        linhas = [("Poção x35", 100), ("Superpoção x 12", 200), ("Hiperpoção", 300), ("x7", 320),
                  ("Reviver x 40", 400), ("Frambo x3", 500)]
        r = identificar_itens(linhas, ["Poção", "Superpoção", "Hiperpoção", "Reviver"])
        self.assertEqual(r["Poção"], (35, 100))
        self.assertEqual(r["Superpoção"], (12, 200))
        self.assertEqual(r["Hiperpoção"], (7, 300))
        self.assertEqual(r["Reviver"], (40, 400))

    def test_nao_confunde_nomes_parecidos(self):
        r = identificar_itens([("Hiperpoção x 20", 100)], ["Superpoção"])
        self.assertEqual(r, {})

    def test_sem_quantidade(self):
        self.assertEqual(identificar_itens([("Poção", 100)], ["Poção"]), {})


class TestDiversos(unittest.TestCase):
    def test_busca_estrelas(self):
        self.assertEqual(busca_por_estrelas(40), "0*")
        self.assertEqual(busca_por_estrelas(60), "0*,1*")
        self.assertEqual(busca_por_estrelas(80), "0*,1*,2*")
        self.assertEqual(busca_por_estrelas(100), "0*,1*,2*,3*")

    def test_texto_input(self):
        self.assertEqual(texto_para_input("0*,1*&!4*"), "'0*,1*&!4*'")
        self.assertEqual(texto_para_input("a b"), "'a%sb'")
        with self.assertRaises(ValueError):
            texto_para_input("lendário")

    def test_fracao(self):
        self.assertEqual(extrair_fracao("POKEMON 312/350"), (312, 350))
        self.assertEqual(extrair_fracao("312 / 3500"), (312, 3500))
        self.assertIsNone(extrair_fracao("abc"))


class TestConfig(unittest.TestCase):
    def test_mesclar(self):
        self.assertEqual(mesclar({"a": {"b": 1, "c": 2}}, {"a": {"b": 5}}), {"a": {"b": 5, "c": 2}})

    def test_completar_preserva_valores(self):
        tmp = Path(tempfile.mkdtemp())
        exemplo = tmp / "ex.json"
        exemplo.write_text(json.dumps({"a": 1, "b": {"c": 2, "d": 3}}), encoding="utf-8")
        cfg = tmp / "cfg.json"
        cfg.write_text(json.dumps({"a": 9, "b": {"c": 7}, "extra": True}), encoding="utf-8")
        self.assertEqual(completar_config(cfg, exemplo), ["b.d"])
        self.assertEqual(json.loads(cfg.read_text(encoding="utf-8")),
                         {"a": 9, "b": {"c": 7, "d": 3}, "extra": True})

    def test_toda_chave_usada_no_codigo_existe_no_exemplo(self):
        """Garante que nenhum cfg.get('x.y') do código caia num padrão escondido."""
        exemplo = Config.carregar(caminhos.ARQ_CONFIG_EXEMPLO.with_name("__nao_existe__.json"))
        faltando = set()
        for arq in (caminhos.RAIZ / "src").rglob("*.py"):
            arvore = ast.parse(arq.read_text(encoding="utf-8"))
            for no in ast.walk(arvore):
                if (isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "get"
                        and no.args and isinstance(no.args[0], ast.Constant) and isinstance(no.args[0].value, str)):
                    chave = no.args[0].value
                    alvo = no.func.value
                    nome_alvo = getattr(alvo, "attr", getattr(alvo, "id", ""))
                    if nome_alvo in ("cfg",) and re.fullmatch(r"[a-z_]+(\.[a-z_]+)*", chave):
                        if exemplo.get(chave, "__falta__") == "__falta__":
                            faltando.add(f"{chave} ({arq.name})")
        self.assertEqual(sorted(faltando), [])


if __name__ == "__main__":
    unittest.main()
