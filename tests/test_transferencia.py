"""Transferência pela busca do jogo (caixa cheia), no simulador: OCR e clipboard simulados."""
import unittest
from unittest import mock

from src.bot.modulos.transferencia import EXCLUSOES, TransferirPorBusca, montar_filtro
from tests.simulador import BOTAO_FECHAR, Cenario, L, A, perto

SEM_SOM = {"notificacoes": {"som": False}}
TELAS = ["mapa", "menu_principal", "caixa_pokemon", "transferir_especiais", "transferir_confirmar"]
PONTOS = {"menu_botao_pokemon": (100, 450), "caixa_busca": (180, 120), "caixa_slot_1": (60, 200),
          "caixa_selecionar_tudo": (270, 55), "caixa_botao_transferir": (180, 590),
          "especiais_nao_incluir": (180, 510), "transferir_botao_sim": (180, 470)}
REGIOES = {"caixa_contador": [140, 54, 85, 20], "caixa_botao_transferir_texto": [30, 572, 300, 35],
           "transferir_texto": [50, 181, 260, 45], "transferir_aviso": [65, 357, 230, 63]}


def montar(textos: dict, especiais: bool = True):
    c = Cenario(TELAS, {**SEM_SOM, "funcoes": {"capturar": False},
                        "limpeza_caixa": {"ligado": True, "modo": "busca"}})
    for nome, xy in PONTOS.items():
        c.calib.definir_ponto(nome, xy, (L, A))
    for nome, r in REGIOES.items():
        c.calib.definir_regiao(nome, r, (L, A))
    d = c.disp
    estado = {"transferiu": False, "nao_incluir": False}
    d.regras_toque["mapa"] = lambda x, y: "menu_principal" if perto(x, y, (180, 600)) else None
    d.regras_toque["menu_principal"] = lambda x, y: "caixa_pokemon" if perto(x, y, PONTOS["menu_botao_pokemon"]) else None

    def na_caixa(x, y):
        if perto(x, y, PONTOS["caixa_botao_transferir"]):
            return "transferir_especiais" if especiais else "transferir_confirmar"
        return "mapa" if perto(x, y, BOTAO_FECHAR) else None

    def nos_especiais(x, y):
        if perto(x, y, PONTOS["especiais_nao_incluir"]):
            estado["nao_incluir"] = True
            return "transferir_confirmar"
        return None

    def na_confirmacao(x, y):
        if perto(x, y, PONTOS["transferir_botao_sim"]):
            estado["transferiu"] = True
            return "caixa_pokemon"
        return None

    d.regras_toque["caixa_pokemon"] = na_caixa
    d.regras_toque["transferir_especiais"] = nos_especiais
    d.regras_toque["transferir_confirmar"] = na_confirmacao
    d.regras_voltar.update({"transferir_confirmar": "caixa_pokemon", "transferir_especiais": "caixa_pokemon",
                            "caixa_pokemon": "mapa", "menu_principal": "mapa"})
    c.bot.ctx.pedidos.add("transferir_busca")
    c.limitar_prints(150)

    def ler(self, ctx, q, regiao, cor=None, psm=7):
        if regiao == "caixa_contador":
            return textos["contador_busca"] if estado.get("buscou") else textos["contador"]
        return textos[regiao]

    def copiar(texto):
        estado["buscou"] = True
        estado["filtro"] = texto
        return True

    return c, estado, ler, copiar


OK = {"contador": "325/325", "contador_busca": "(278)", "caixa_botao_transferir_texto": "TRANSFERIR (278)",
      "transferir_texto": "Quer transferir 271 Pokémon ao Professor?",
      "transferir_aviso": "Você não selecionou nenhum Pokémon Lendário, Mítico ou de evento."}


class TestTransferencia(unittest.TestCase):
    def rodar(self, textos, especiais=True):
        c, estado, ler, copiar = montar(textos, especiais)
        with mock.patch.object(TransferirPorBusca, "_ler", ler), \
                mock.patch("src.bot.modulos.transferencia.copiar", copiar):
            c.bot.rodar()
        return c, estado

    def test_transfere_sem_incluir_os_especiais(self):
        c, estado = self.rodar(OK)
        self.assertTrue(estado["nao_incluir"], "aviso de especiais: tem que tocar em NÃO INCLUIR")
        self.assertTrue(estado["transferiu"])
        self.assertEqual(c.banco.dia()["transferidos"], 271)
        self.assertIn("!lendário", estado["filtro"])

    def test_sem_a_frase_de_seguranca_cancela(self):
        c, estado = self.rodar({**OK, "transferir_aviso": "Você selecionou 1 Pokémon Lendário."})
        self.assertFalse(estado["transferiu"])
        self.assertEqual(c.banco.dia()["transferidos"], 0)

    def test_numero_do_botao_maior_que_o_filtro_cancela(self):
        c, estado = self.rodar({**OK, "caixa_botao_transferir_texto": "TRANSFERIR (300)"})
        self.assertFalse(estado["transferiu"])

    def test_caixa_com_espaco_nao_faz_nada(self):
        c, estado = montar({**OK, "contador": "120/325"})[:2]
        c.bot.ctx.pedidos.discard("transferir_busca")
        c.bot.transferencia.cheia_vista = True
        _, _, ler, copiar = montar(OK)
        with mock.patch.object(TransferirPorBusca, "_ler", lambda s, *a, **k: "120/325"), \
                mock.patch("src.bot.modulos.transferencia.copiar", copiar):
            c.bot.rodar()
        self.assertFalse(estado["transferiu"])

    def test_filtro_nunca_inclui_100_nem_0_e_exclui_os_especiais(self):
        f = montar_filtro(["0*", "1*", "2*", "4*"], ["Beldum"])
        self.assertTrue(f.startswith("0*,1*,2*&"))
        self.assertNotIn("4*,", f)
        self.assertIn("1-4ataque,1-4defesa,1-4ps", f)
        for x in EXCLUSOES:
            self.assertIn(f"!{x}", f)
        self.assertIn("!beldum", f)
        with self.assertRaises(ValueError):
            montar_filtro(["4*"])


if __name__ == "__main__":
    unittest.main()


class TestConfirmacaoPorTexto(unittest.TestCase):
    def _tela(self, linhas):
        import numpy as np
        import cv2
        img = np.full((1280, 720, 3), 255, np.uint8)
        for texto, y in linhas:
            cv2.putText(img, texto, (120, y), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (40, 40, 40), 3)
        return img

    def _rodar(self, img):
        from types import SimpleNamespace
        from src.bot.modulos.transferencia import TransferirPorBusca
        toques = []
        ctl = SimpleNamespace(tocar=lambda x, y, r="": toques.append((x, y)), voltar=lambda: toques.append("voltar"))
        ctx = SimpleNamespace(ctl=ctl, dormir=lambda s: None)
        n = TransferirPorBusca()._confirmar_por_texto(ctx, SimpleNamespace(img=img), 120)
        return n, toques

    def test_toca_no_transferir_do_botao(self):
        n, toques = self._rodar(self._tela([("Transferir 113 Pokemon?", 500), ("TRANSFERIR", 1000)]))
        self.assertEqual(n, 113)
        self.assertTrue(toques and toques[0] != "voltar" and toques[0][1] > 900, toques)

    def test_cancela_se_menciona_lendario(self):
        n, toques = self._rodar(self._tela([("Inclui um Lendario", 500), ("TRANSFERIR", 1000)]))
        self.assertIsNone(n)
        self.assertEqual(toques, ["voltar"])
