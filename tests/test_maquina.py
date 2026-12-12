"""Testes de ponta a ponta da máquina de estados sobre o simulador."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.banco import Banco
from src.iv import IV, InfoPokemon
from src.bot.maquina import Bot
from src.bot.modulos import caixa as mod_caixa
from tests.simulador import BOTAO_FECHAR, ESTRELA, PONTOS, Cenario, desenhar_com_x, perto, L, A

SEM_SOM = {"notificacoes": {"som": False}}


def regras_captura(c: Cenario, resultados=("captura_sucesso",)):
    """mapa -> (qualquer toque) encontro -> arremesso -> resultados em sequência."""
    d = c.disp
    seq = list(resultados)
    estado = {"i": 0}
    d.regras_toque["mapa"] = lambda x, y: "encontro"

    def arrasto_encontro(x1, y1, x2, y2):
        if y2 >= y1:            # não é arremesso para cima
            return None
        r = seq[estado["i"] % len(seq)]
        estado["i"] += 1
        return r

    d.regras_arrasto["encontro"] = arrasto_encontro
    d.regras_toque["encontro"] = lambda x, y: "mapa" if perto(x, y, PONTOS["encontro_botao_fugir"]) else None
    d.regras_toque["captura_sucesso"] = lambda x, y: "pos_captura"
    d.regras_toque["pos_captura"] = lambda x, y: "mapa" if perto(x, y, BOTAO_FECHAR) else None


class TestCaptura(unittest.TestCase):
    def test_bate_a_meta_e_para(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"], SEM_SOM)
        regras_captura(c, ("encontro", "captura_sucesso"))   # escapa da 1ª bola, captura na 2ª
        c.limitar_prints(2000)
        c.bot.rodar()
        d = c.banco.dia()
        self.assertEqual(d["capturas"], 3)
        self.assertEqual(d["encontros"], 3)
        self.assertEqual(d["fugas"], 0)
        self.assertIn("meta batida", c.bot.motivo_parada)
        arremessos = [a for a in c.disp.arrastos if a[0] == "encontro"]
        self.assertEqual(len(arremessos), 6)

    def test_pokemon_foge_conta_fuga(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"],
                    {**SEM_SOM, "teto_encontros_dia": 4})
        regras_captura(c, ("mapa",))                          # foge na primeira bola
        c.limitar_prints(2000)
        c.bot.rodar()
        d = c.banco.dia()
        self.assertEqual((d["capturas"], d["encontros"], d["fugas"]), (0, 4, 4))
        self.assertIn("teto", c.bot.motivo_parada)

    def test_limite_de_arremessos(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"],
                    {**SEM_SOM, "teto_encontros_dia": 1, "captura": {"max_arremessos": 3}})
        regras_captura(c, ("encontro",))                      # nunca captura
        c.limitar_prints(2000)
        c.bot.rodar()
        self.assertEqual(c.banco.dia()["fugas"], 1)
        self.assertEqual(len([a for a in c.disp.arrastos if a[0] == "encontro"]), 3)

    def test_contadores_sobrevivem_a_reinicio(self):
        arq = Path(tempfile.mkdtemp()) / "h.sqlite"
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"], SEM_SOM)
        c.bot.banco = c.bot.ctx.banco = Banco(arq)
        regras_captura(c)
        c.bot.banco.registrar_captura("Pidgey")
        c.bot.banco.registrar_captura("Rattata")
        c.bot.banco.fechar()
        # "reinicia o PC": banco reaberto do disco
        c2 = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"], SEM_SOM)
        b2 = Banco(arq)
        c2.bot = Bot(c2.cfg, c2.disp, c2.sinais, calib=c2.calib, banco=b2, relogio=c2.relogio,
                     dormir=c2.dormir, salvar_desconhecidas=False)
        regras_captura(c2)
        c2.limitar_prints(2000)
        c2.bot.rodar()
        self.assertEqual(b2.dia()["capturas"], 3)
        self.assertEqual(b2.dia()["encontros"], 1)   # só precisou de mais um


class TestFiltroEShiny(unittest.TestCase):
    def cenario(self, extra):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"],
                    {**SEM_SOM, "modo_captura": "filtro_iv", **extra})
        c.calib.definir_regiao("encontro_iv", [10, 100, 200, 40], (L, A))
        regras_captura(c)
        c.limitar_prints(3000)
        return c

    def test_foge_de_iv_baixo_e_relaxa_ate_fechar_meta(self):
        c = self.cenario({"teto_encontros_dia": 60, "filtro_iv": {"minimo_porcentagem": 80,
                          "passo_relaxar_porcentagem": 40, "encontros_entre_ajustes": 10}})
        with mock.patch("src.bot.modulos.captura.ocr.ler", return_value="IV 30% (5/4/5)"):
            c.bot.rodar()
        d = c.banco.dia()
        self.assertEqual(d["capturas"], 3)
        self.assertGreaterEqual(d["fugas_filtro"], 20)
        self.assertEqual(c.bot.ctx.modo, "capturar_tudo")
        self.assertIn("meta batida", c.bot.motivo_parada)

    def test_shiny_sempre_capturado(self):
        c = self.cenario({"teto_encontros_dia": 3, "filtro_iv": {"relaxar_automatico": False}})
        c.calib.definir_template("encontro_shiny", desenhar_com_x("encontro", shiny=True), list(ESTRELA),
                                 margem=20, limiar=0.85)
        c.disp.shiny = True
        with mock.patch("src.bot.modulos.captura.ocr.ler", return_value="IV 0% (0/0/0)"):
            c.bot.rodar()
        d = c.banco.dia()
        self.assertEqual((d["capturas"], d["shinies"], d["fugas_filtro"]), (3, 3, 0))
        self.assertEqual(len(c.banco.shinies()), 3)

    def test_so_shiny_foge_dos_comuns_sem_relaxar_pela_meta(self):
        c = self.cenario({"teto_encontros_dia": 30, "modo_captura": "so_shiny",
                          "filtro_iv": {"encontros_entre_ajustes": 10}})
        with mock.patch("src.bot.modulos.captura.emoji_shiny", return_value=(False, 0)), \
                mock.patch("src.bot.modulos.captura.Captura._linha_repetida", return_value=False):
            c.bot.rodar()
        d = c.banco.dia()
        self.assertEqual(d["capturas"], 0)
        self.assertGreaterEqual(d["fugas_filtro"], 25)
        self.assertEqual(c.bot.ctx.modo, "so_shiny")

    def test_so_shiny_captura_o_shiny(self):
        c = self.cenario({"teto_encontros_dia": 3, "modo_captura": "so_shiny"})
        with mock.patch("src.bot.modulos.captura.emoji_shiny", return_value=(True, 90)), \
                mock.patch("src.bot.modulos.captura.Captura._linha_repetida", return_value=False), \
                mock.patch("src.bot.modulos.captura.ocr.ler", return_value="IV 0% (0/0/0)"):
            c.bot.rodar()
        self.assertEqual((c.banco.dia()["capturas"], c.banco.dia()["shinies"]), (3, 3))

    def test_iv_alto_capturado_e_melhor_iv(self):
        c = self.cenario({})
        with mock.patch("src.bot.modulos.captura.ocr.ler", return_value="IV 100% (15/15/15)"):
            c.bot.rodar()
        self.assertEqual(c.banco.dia()["capturas"], 3)
        self.assertEqual(c.banco.dia()["melhor_iv"], 100.0)
        self.assertEqual(len(c.banco.iv100()), 3)


class TestSeguranca(unittest.TestCase):
    def test_alerta_de_conta_para(self):
        c = Cenario(["mapa", "encontro", "aviso_conta"], SEM_SOM)
        c.disp.regras_toque["mapa"] = lambda x, y: None

        def virar(d):
            if d.prints == 5:
                d.tela = "aviso_conta"
            if d.prints > 50:
                c.bot.ctx.pedir_parada()
        c.disp.ao_print = virar
        c.bot.rodar()
        self.assertIn("alerta", c.bot.motivo_parada.lower())
        self.assertTrue(c.sinais.alertas)
        self.assertLessEqual(c.disp.prints, 6)

    def test_tela_desconhecida_tenta_recuperar_e_para_em_2_min(self):
        c = Cenario(["mapa"], SEM_SOM)
        c.disp.tela = "algo_estranho"
        c.limitar_prints(5000)
        c.bot.rodar()
        self.assertIn("não reconhecida", c.bot.motivo_parada)
        self.assertIn(4, c.disp.teclas)              # tentou "voltar"
        self.assertGreaterEqual(c.disp.aberturas, 1)  # reiniciou o jogo
        self.assertGreaterEqual(c.relogio_s, 120)

    def test_tela_desconhecida_que_se_resolve_nao_para(self):
        c = Cenario(["mapa"], {**SEM_SOM, "funcoes": {"capturar": False}})
        c.disp.tela = "algo_estranho"
        c.disp.regras_voltar["algo_estranho"] = "mapa"
        c.limitar_prints(200)
        c.bot.rodar()
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")

    def test_reabre_jogo_fechado(self):
        c = Cenario(["mapa"], {**SEM_SOM, "funcoes": {"capturar": False}})
        c.disp.aberto = False
        c.limitar_prints(20)
        c.bot.rodar()
        self.assertEqual(c.disp.aberturas, 1)

    def test_fora_do_escopo_fecha(self):
        c = Cenario(["mapa", "reide"], {**SEM_SOM, "funcoes": {"capturar": False}})
        c.disp.tela = "reide"
        c.disp.regras_toque["reide"] = lambda x, y: "mapa" if perto(x, y, BOTAO_FECHAR) else None
        c.limitar_prints(20)
        c.bot.rodar()
        self.assertEqual(c.disp.tela, "mapa")

    def test_sem_calibracao_minima_nao_inicia(self):
        c = Cenario([], SEM_SOM)
        c.bot.rodar()
        self.assertIn("Calibração mínima", c.bot.motivo_parada)
        self.assertEqual(c.disp.toques, [])

    def test_sem_bolas_e_sem_pokestops_para(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"], SEM_SOM)
        c.calib.definir_regiao("encontro_qtd_bolas", [250, 560, 60, 30], (L, A))
        regras_captura(c)
        c.limitar_prints(500)
        with mock.patch("src.bot.modulos.captura.ocr.ler_numero_branco", return_value=2):
            c.bot.rodar()
        self.assertTrue(c.bot.ctx.sem_bolas)
        self.assertIn("Pokébolas acabaram", c.bot.motivo_parada)
        self.assertEqual(c.banco.dia()["pokebolas"], 2)


class TestObservar(unittest.TestCase):
    def test_nao_toca_em_nada(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura", "reide"],
                    {**SEM_SOM, "modo_captura": "filtro_iv"}, observar=True)
        c.calib.definir_regiao("encontro_iv", [10, 100, 200, 40], (L, A))
        regras_captura(c)
        telas = iter(["mapa"] * 5 + ["encontro"] * 10 + ["captura_sucesso"] * 3 + ["reide"] * 3 + ["xyz"] * 400)

        def trocar(d):
            try:
                d.tela = next(telas)
            except StopIteration:
                c.bot.ctx.pedir_parada()
        c.disp.ao_print = trocar
        with mock.patch("src.bot.modulos.captura.ocr.ler", return_value="IV 20%"), \
                self.assertLogs("pogo", level="INFO") as logs:
            c.bot.rodar()
        self.assertEqual((c.disp.toques, c.disp.arrastos, c.disp.teclas), ([], [], []))
        texto = "\n".join(logs.output)
        self.assertIn("[OBSERVAR] Encontro 1", texto)
        self.assertIn("FUGIR", texto)
        self.assertEqual(c.banco.dia()["encontros"], 1)
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")   # desconhecida não para


class TestPokestops(unittest.TestCase):
    def test_gira_e_conta(self):
        c = Cenario(["mapa", "pokestop", "pokestop_girado"],
                    {**SEM_SOM, "funcoes": {"capturar": False, "pokestops": True}})
        d = c.disp
        d.blobs = [(200, 380)]
        img = desenhar_com_x("mapa", blobs=d.blobs)
        c.calib.definir_cor("cor_pokestop", img, [194, 374, 12, 12])
        c.calib.definir_regiao("mapa_area_alcance", [0, 250, 360, 300], (L, A))
        d.regras_toque["mapa"] = lambda x, y: "pokestop" if perto(x, y, (200, 380)) else None
        d.regras_arrasto["pokestop"] = lambda *a: "pokestop_girado"

        def fechar(x, y):
            if perto(x, y, BOTAO_FECHAR):
                d.blobs = []          # ficou roxo
                return "mapa"
        d.regras_toque["pokestop_girado"] = fechar
        c.limitar_prints(60)
        c.bot.rodar()
        self.assertEqual(c.banco.dia()["pokestops"], 1)
        self.assertEqual(d.tela, "mapa")


# ============================================================== limpeza da caixa
CAIXA = [
    InfoPokemon("Pidgey", 100, IV(porcentagem=30)),                 # transferir
    InfoPokemon("Rattata", 120, IV(porcentagem=10), shiny=True),    # shiny
    InfoPokemon("Zubat", 90, IV(porcentagem=20), favorito=True),    # favorito
    InfoPokemon("Eevee", 500, IV(porcentagem=90)),                  # acima do corte
    InfoPokemon("Mewtwo", 3000, IV(porcentagem=20)),                # lendário
    InfoPokemon("Weedle", 50, None),                                 # IV ilegível
    InfoPokemon("Caterpie", 60, IV(15, 15, 15, 100.0)),            # 100%
    InfoPokemon("Spearow", 80, IV(porcentagem=45)),                 # transferir
]
TRANSF = (100, 300, 160, 40)
SIM = (100, 420, 160, 40)


def desenhar_caixa(nome, shiny=False, blobs=()):
    import cv2
    img = desenhar_com_x(nome, shiny, blobs)
    if nome == "pokemon_menu":
        x, y, w, h = TRANSF
        cv2.rectangle(img, (x, y), (x + w, y + h), (40, 200, 40), -1)
        cv2.putText(img, "TRANSF", (x + 10, y + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    if nome == "transferir_confirmar":
        x, y, w, h = SIM
        cv2.rectangle(img, (x, y), (x + w, y + h), (200, 40, 40), -1)
        cv2.putText(img, "SIM", (x + 40, y + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    return img


class TestCaixa(unittest.TestCase):
    def montar(self):
        telas = ["mapa", "menu_principal", "caixa_pokemon", "pokemon_detalhe", "pokemon_menu",
                 "transferir_confirmar"]
        c = Cenario([], {**SEM_SOM, "funcoes": {"capturar": False},
                         "limpeza_caixa": {"ligado": True, "modo": "individual", "modo_confirmacao": True, "iv_corte_porcentagem": 50,
                                           "fonte_iv": "pgsharp", "usar_busca_do_jogo": False}})
        c.disp.desenhar = desenhar_caixa
        from tests.simulador import ROTULO
        for t in telas:
            c.calib.adicionar_ancora(t, desenhar_caixa(t), list(ROTULO), margem=10, limiar=0.9)
        for r in ("caixa_contador", "detalhe_nome", "detalhe_pc", "detalhe_iv"):
            c.calib.definir_regiao(r, [10, 100, 100, 30], (L, A))
        for t in ("detalhe_shiny", "detalhe_favorito"):
            c.calib.definir_template(t, desenhar_com_x("encontro", shiny=True), list(ESTRELA), limiar=0.85)
        x, y, w, h = TRANSF
        c.calib.definir_template("menu_transferir", desenhar_caixa("pokemon_menu"), [x + 5, y + 5, w - 10, h - 10])
        x, y, w, h = SIM
        c.calib.definir_template("transferir_sim", desenhar_caixa("transferir_confirmar"),
                                 [x + 5, y + 5, w - 10, h - 10])

        d = c.disp
        self.caixa = list(CAIXA)
        self.aberto = None
        slots = [(PONTOS["caixa_slot_1"][0] + (k % 3) * 120, PONTOS["caixa_slot_1"][1] + (k // 3) * 120)
                 for k in range(12)]

        def toque_caixa(x, y):
            if perto(x, y, BOTAO_FECHAR):
                return "mapa"
            for k, s in enumerate(slots):
                if perto(x, y, s, 20) and k < len(self.caixa):
                    self.aberto = k
                    return "pokemon_detalhe"
        d.regras_toque["mapa"] = lambda x, y: "menu_principal" if perto(x, y, PONTOS["mapa_botao_menu"]) else None
        d.regras_toque["menu_principal"] = lambda x, y: (
            "caixa_pokemon" if perto(x, y, PONTOS["menu_botao_pokemon"]) else
            "mapa" if perto(x, y, BOTAO_FECHAR) else None)
        d.regras_toque["caixa_pokemon"] = toque_caixa
        d.regras_toque["pokemon_detalhe"] = lambda x, y: (
            "pokemon_menu" if perto(x, y, PONTOS["detalhe_menu"]) else
            "caixa_pokemon" if perto(x, y, BOTAO_FECHAR) else None)
        d.regras_toque["pokemon_menu"] = lambda x, y: (
            "transferir_confirmar" if perto(x, y, (TRANSF[0] + 80, TRANSF[1] + 20), 40) else None)
        d.regras_voltar["pokemon_menu"] = "pokemon_detalhe"

        def confirmar(x, y):
            if perto(x, y, (SIM[0] + 80, SIM[1] + 20), 40):
                self.caixa.pop(self.aberto)
                return "caixa_pokemon"
        d.regras_toque["transferir_confirmar"] = confirmar
        return c

    def rodar(self, c, prints=600):
        c.bot.ctx._parar.clear()
        c.disp.prints = 0
        c.limitar_prints(prints)
        ler = lambda _self, ctx, q: self.caixa[self.aberto]
        with mock.patch.object(mod_caixa.LimpezaCaixa, "_ler_info", ler), \
                mock.patch("src.bot.modulos.caixa.ocr.ler_fracao", return_value=(340, 350)):
            c.bot.rodar()

    def test_confirmacao_depois_transferencia(self):
        c = self.montar()
        c.bot.ctx.pedidos.add("limpeza_caixa")
        self.rodar(c)
        # 1ª rodada: só revisa, não transfere nada
        self.assertEqual(len(self.caixa), len(CAIXA))
        self.assertEqual(len(c.sinais.confirmacoes), 1)
        nomes = [x["nome"] for x in c.sinais.confirmacoes[0]]
        self.assertEqual(nomes, ["Pidgey", "Spearow"])
        self.assertEqual(c.disp.tela, "mapa")
        # Usuário aprova só o Pidgey
        c.bot.caixa.aprovar(c.bot.ctx, [c.sinais.confirmacoes[0][0]["chave"]])
        self.rodar(c)
        self.assertEqual([p.nome for p in self.caixa], [p.nome for p in CAIXA if p.nome != "Pidgey"])
        self.assertEqual(c.banco.dia()["transferidos"], 1)
        self.assertEqual(c.disp.tela, "mapa")

    def test_automatico_transfere_so_o_permitido(self):
        c = self.montar()
        c.cfg.set("limpeza_caixa.modo_confirmacao", False)
        c.bot.ctx.pedidos.add("limpeza_caixa")
        self.rodar(c)
        restantes = [p.nome for p in self.caixa]
        self.assertEqual(restantes, ["Rattata", "Zubat", "Eevee", "Mewtwo", "Weedle", "Caterpie"])
        self.assertEqual(c.banco.dia()["transferidos"], 2)

    def test_sem_corte_nao_roda(self):
        c = self.montar()
        c.cfg.set("limpeza_caixa.iv_corte_porcentagem", None)
        c.cfg.set("limpeza_caixa.modo_confirmacao", False)
        c.bot.ctx.pedidos.add("limpeza_caixa")
        self.rodar(c, prints=40)
        self.assertEqual(len(self.caixa), len(CAIXA))
        self.assertEqual(c.disp.toques, [])


if __name__ == "__main__":
    unittest.main()
