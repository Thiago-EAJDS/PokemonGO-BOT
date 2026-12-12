"""Aprendizado do arremesso, caçada com pausa do andar, Giro Rápido, DPI e limpeza de prints."""
import os
import random
import tempfile
import time
import unittest
from pathlib import Path

import cv2

from src.banco import Banco
from src.bot.aprendiz import FORCAS, AprendizArremesso
from src.limpeza import limpar_prints
from tests.simulador import BOTAO_FECHAR, PONTOS, Cenario, L, A, desenhar_com_x, perto
from tests.test_movimento import ICONE, Menu

SEM_SOM = {"notificacoes": {"som": False}}


class TestAprendiz(unittest.TestCase):
    def test_aprende_a_melhor_forca_por_especie_e_persiste(self):
        banco = Banco(":memory:")
        ap = AprendizArremesso(banco, explorar=0.0, aleatorio=random.Random(1))
        self.assertEqual(ap.escolher("Snorlax"), FORCAS[0])           # sem histórico: padrão
        for _ in range(4):
            ap.registrar("Snorlax", 1.05, True)
            ap.registrar("Snorlax", 0.75, False)
        self.assertEqual(ap.escolher("Snorlax"), 1.05)
        novo = AprendizArremesso(banco, explorar=0.0)                  # "reiniciou o bot"
        self.assertEqual(novo.escolher("snorlax"), 1.05)
        self.assertEqual(novo.escolher("Pidgey"), 1.05, "espécie nova usa o histórico geral")

    def test_recompensa_por_toque_prioriza_e_descarta(self):
        from src.bot.aprendiz import AprendizToques
        from src.visao.pokemon_mapa import Candidato
        banco = Banco(":memory:")
        ap = AprendizToques(banco)
        roxo, marrom = Candidato(100, 100, 50, 400, 138), Candidato(200, 200, 80, 400, 15)
        for _ in range(8):
            ap.registrar(roxo.tipo(), False)              # nunca deu Pokémon: sem recompensa
        for _ in range(3):
            ap.registrar(marrom.tipo(), True)             # deu Pokémon: recompensa
        self.assertTrue(ap.ignorar(roxo.tipo()))
        self.assertEqual(ap.ordenar([roxo, marrom]), [marrom])
        self.assertTrue(AprendizToques(banco).ignorar(roxo.tipo()), "a memória persiste")

    def test_explora_as_vezes(self):
        ap = AprendizArremesso(Banco(":memory:"), explorar=1.0, aleatorio=random.Random(3))
        self.assertGreater(len({ap.escolher("X") for _ in range(30)}), 2)


class TestLimpezaPrints(unittest.TestCase):
    def test_apaga_so_os_antigos(self):
        pasta = Path(tempfile.mkdtemp())
        (pasta / "sub").mkdir()
        velho, novo = pasta / "sub" / "velho.png", pasta / "novo.png"
        velho.write_bytes(b"x")
        novo.write_bytes(b"x")
        dez_dias = time.time() - 10 * 86400
        os.utime(velho, (dez_dias, dez_dias))
        self.assertEqual(limpar_prints(7, pasta), 1)
        self.assertFalse(velho.exists())
        self.assertTrue(novo.exists())
        self.assertEqual(limpar_prints(0, pasta), 0, "0 desliga a limpeza")

    def test_limite_de_tamanho_apaga_os_mais_antigos(self):
        pasta = Path(tempfile.mkdtemp())
        agora = time.time()
        for i in range(5):                                  # 5 arquivos de 400 KB, do mais velho ao mais novo
            a = pasta / f"p{i}.png"
            a.write_bytes(b"x" * 400 * 1024)
            os.utime(a, (agora - (5 - i) * 60, agora - (5 - i) * 60))
        self.assertEqual(limpar_prints(0, pasta, max_mb=1), 3)       # cabem 2 (800 KB)
        self.assertEqual(sorted(a.name for a in pasta.iterdir()), ["p3.png", "p4.png"])


class TestDpi(unittest.TestCase):
    def test_ajusta_dpi_proporcional_e_reinicia_o_jogo(self):
        c = Cenario(["mapa"], {**SEM_SOM, "funcoes": {"capturar": False}, "mumu": {"dpi_por_largura": 0.2667}})
        d = c.disp
        d.dpi = 240
        d.tela_fisica = lambda: (720, 1280)
        d.densidade = lambda: d.dpi
        d.definir_densidade = lambda v: setattr(d, "dpi", v)
        c.limitar_prints(3)
        c.bot.rodar()
        self.assertEqual(d.dpi, 192)
        self.assertEqual(d.aberturas, 1, "reinicia o jogo para o PGSharp redesenhar")

    def test_dpi_certo_nao_mexe(self):
        c = Cenario(["mapa"], {**SEM_SOM, "funcoes": {"capturar": False}, "mumu": {"dpi_por_largura": 0.2667}})
        d = c.disp
        d.tela_fisica, d.densidade = (lambda: (720, 1280)), (lambda: 192)
        d.definir_densidade = lambda v: self.fail("não devia mudar o DPI")
        c.limitar_prints(3)
        c.bot.rodar()
        self.assertEqual(d.aberturas, 0)


GIRO = (40, 300)


class TestGiroRapido(unittest.TestCase):
    def test_um_toque_no_giro_rapido_gira_e_conta(self):
        c = Cenario(["mapa", "pokestop"], {**SEM_SOM, "funcoes": {"capturar": False, "pokestops": True}})
        d = c.disp

        def desenhar(nome, shiny=False, blobs=()):
            img = desenhar_com_x(nome, shiny, blobs)
            if nome == "pokestop":
                cv2.circle(img, GIRO, 16, (250, 250, 250), 3)
                cv2.circle(img, GIRO, 6, (250, 250, 250), -1)
            return img

        d.desenhar = desenhar
        d.blobs = [(200, 380)]
        c.calib.definir_cor("cor_pokestop", desenhar("mapa", blobs=d.blobs), [194, 374, 12, 12])
        c.calib.definir_regiao("mapa_area_alcance", [0, 250, 360, 300], (L, A))
        c.calib.definir_template("pgsharp_giro_rapido", desenhar("pokestop"), [GIRO[0] - 20, GIRO[1] - 20, 40, 40],
                                 limiar=0.9)
        d.regras_toque["mapa"] = lambda x, y: "pokestop" if perto(x, y, (200, 380)) else None

        def girar(x, y):
            if perto(x, y, GIRO, 12):
                d.blobs = []
                return "mapa"
            return None

        d.regras_toque["pokestop"] = girar
        c.limitar_prints(40)
        c.bot.rodar()
        self.assertEqual(c.banco.dia()["pokestops"], 1)
        self.assertEqual(d.arrastos, [], "com Giro Rápido não arrasta o disco")


# ---------------------------------------------------------------- caçada com pausa do andar
PAUSAR, PARAR = (240, 400), (320, 400)


class MenuComPausa(Menu):
    """Menu do PGSharp com três estados: ligado, pausado e desligado."""

    def __init__(self):
        super().__init__(y=200, ligado=True)
        self.pausado = False

    def desenhar(self, nome, shiny=False, blobs=()):
        if nome == "mapa" and self.pausado:
            img = desenhar_com_x(nome, shiny, blobs)
            cv2.rectangle(img, (44, self.y), (150, self.y + ICONE), (30, 30, 30), -1)
            cv2.putText(img, "AA PAUSA", (48, self.y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (250, 250, 250), 1)
            return img
        return super().desenhar(nome, shiny, blobs)


class TestCacaComPausa(unittest.TestCase):
    def test_pausa_caca_parado_e_retoma(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura", "pgsharp_parar_pausar",
                     "pgsharp_andar_auto"],
                    {**SEM_SOM, "teto_encontros_dia": 1,
                     "movimento": {"modo": "andar_automatico", "a_cada_s": 5},
                     "captura": {"caca_a_cada_s": 0, "aprender_arremesso": False}})
        menu = MenuComPausa()
        d = c.disp
        d.desenhar = menu.desenhar
        img = menu.desenhar("mapa")
        c.calib.definir_template("pgsharp_andar_auto_texto", img, [44, menu.y, 106, ICONE], limiar=0.8,
                                 busca_tela_inteira=True)
        c.calib.definir_cor("cor_andar_auto_ligado", img, [18, menu.y + 4, 12, 12])
        menu.pausado = True
        c.calib.definir_template("pgsharp_andar_pausado_texto", menu.desenhar("mapa"), [44, menu.y, 106, ICONE],
                                 limiar=0.8, busca_tela_inteira=True)
        menu.pausado = False
        for nome, xy in {"gpx_loop": (60, 300), "gpx_ok": (300, 360), "parar_pausar_pausar": PAUSAR}.items():
            c.calib.definir_ponto(nome, xy, (L, A))
        c.calib.definir_ponto("pokestop_centro", (180, 320), (L, A))

        eventos = []
        alvo_pokemon = PONTOS["mapa_avatar"]

        def no_mapa(x, y):
            if perto(x, y, (97, menu.y + 12), 40):
                if menu.pausado:
                    menu.pausado = False
                    eventos.append("retomou")
                    return None
                return "pgsharp_parar_pausar"
            if menu.pausado and abs(x - alvo_pokemon[0]) > 100:     # só acerta parado
                eventos.append("toque_caca")
                return "encontro" if len([e for e in eventos if e == "toque_caca"]) == 3 else None
            return None

        def no_dialogo(x, y):
            if perto(x, y, PAUSAR, 20):
                menu.pausado = True
                eventos.append("pausou")
                return "mapa"
            if perto(x, y, PARAR, 20):
                self.fail("nunca deve tocar em PARAR")
            return None

        d.regras_toque["mapa"] = no_mapa
        d.regras_toque["pgsharp_parar_pausar"] = no_dialogo
        d.regras_arrasto["encontro"] = lambda x1, y1, x2, y2: "captura_sucesso" if y2 < y1 else None
        d.regras_toque["captura_sucesso"] = lambda x, y: "pos_captura"
        d.regras_toque["pos_captura"] = lambda x, y: "mapa" if perto(x, y, BOTAO_FECHAR) else None
        d.regras_voltar["pgsharp_parar_pausar"] = "mapa"
        c.limitar_prints(400)
        c.bot.rodar()
        self.assertIn("pausou", eventos)
        self.assertEqual(c.banco.dia()["capturas"], 1)
        self.assertLess(eventos.index("pausou"), eventos.index("toque_caca"))


class TestRobustez(unittest.TestCase):
    def test_tempo_esgotado_no_passo_nao_para_o_bot(self):
        from unittest import mock
        from src.bot.erros import TempoEsgotado
        c = Cenario(["mapa"], {**SEM_SOM})
        chamadas = {"n": 0}

        def no_mapa(ctx, q):
            chamadas["n"] += 1
            if chamadas["n"] == 1:
                raise TempoEsgotado("esperava ['mapa'], vi tela desconhecida")   # pop-up de medalha
            return False

        c.limitar_prints(20)
        with mock.patch.object(c.bot.captura, "no_mapa", side_effect=no_mapa), \
                mock.patch.object(c.bot.captura, "habilitado", return_value=True):
            c.bot.rodar()
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")
        self.assertGreater(chamadas["n"], 3, "seguiu rodando depois do erro")


class TestOndeCaiu(unittest.TestCase):
    def quadros(self, y_bola):
        import numpy as np
        antes = np.full((1280, 720, 3), (60, 90, 40), np.uint8)
        cv2.circle(antes, (360, 650), 60, (20, 20, 220), -1)          # Pokémon VERMELHO (não confundir)
        voo = []
        for i, y in enumerate((900, 700, y_bola, y_bola)):
            img = antes.copy()
            cv2.circle(img, (360, y), 9, (0, 0, 230), -1)               # a bola (vermelho novo, pequeno)
            voo.append((0.15 * (i + 1), img))
        return antes, voo

    def test_curto_e_longo(self):
        from src.visao.pokemon_mapa import onde_caiu
        antes, voo = self.quadros(820)
        self.assertEqual(onde_caiu(antes, voo, (360, 650)), "curto")
        antes, voo = self.quadros(470)
        self.assertEqual(onde_caiu(antes, voo, (360, 650)), "longo")
        self.assertEqual(onde_caiu(antes, voo[:2], (360, 650)), "indefinido")


class TestAlcance(unittest.TestCase):
    def test_mede_o_circulo_branco_e_separa_dentro_de_fora(self):
        import numpy as np
        from src.visao.pokemon_mapa import alcance_avatar, dentro_do_alcance
        img = np.full((1280, 720, 3), (110, 60, 50), np.uint8)
        cv2.ellipse(img, (358, 810), (145, 150), 0, 0, 360, (250, 250, 250), 3)   # círculo de alcance
        raios = alcance_avatar(img, (358, 810))
        self.assertIsNotNone(raios)
        self.assertAlmostEqual(raios[0], 144, delta=4)
        self.assertAlmostEqual(raios[1], 149, delta=4)
        self.assertTrue(dentro_do_alcance(420, 860, (358, 810), raios))
        self.assertFalse(dentro_do_alcance(497, 1039, (358, 810), raios))       # o "muito longe" real


class TestDeteccaoPokemon(unittest.TestCase):
    def mapa(self):
        """Mapa noturno liso (azul) com um Pokémon (mancha marrom) e um pokéstop (disco ciano)."""
        import numpy as np
        img = np.full((1280, 720, 3), (120, 60, 50), np.uint8)              # BGR azul escuro
        cv2.rectangle(img, (0, 900), (720, 940), (140, 60, 90), -1)          # rua
        cv2.ellipse(img, (450, 700), (14, 16), 0, 0, 360, (40, 90, 150), -1)  # Pokémon marrom (~0,1% da tela)
        cv2.ellipse(img, (250, 760), (16, 8), 0, 0, 360, (250, 230, 60), -1)   # disco ciano de pokéstop
        return img

    def test_acha_pokemon_colado_num_ginasio(self):
        """Caso real de 2026-11-17: Pokémon colados num ginásio viravam uma mancha grande e sumiam."""
        import numpy as np
        from src.visao.pokemon_mapa import detectar_pokemon
        img = np.full((1280, 720, 3), (120, 60, 50), np.uint8)
        cv2.rectangle(img, (480, 820), (620, 980), (40, 40, 220), -1)          # "ginásio" vermelho grande
        cv2.ellipse(img, (470, 790), (15, 17), 0, 0, 360, (60, 190, 90), -1)   # Pokémon verde encostado
        cands = detectar_pokemon(img, (358, 810))
        self.assertTrue(any(perto(c.x, c.y, (470, 790), 15) for c in cands), [(c.x, c.y) for c in cands])

    def test_acha_o_pokemon_e_ignora_pokestop_e_rua(self):
        from src.visao.pokemon_mapa import detectar_pokemon
        cands = detectar_pokemon(self.mapa(), (358, 810))
        self.assertEqual(len(cands), 1, cands)
        self.assertTrue(perto(cands[0].x, cands[0].y, (450, 700), 10))

    def test_bot_toca_direto_no_pokemon(self):
        c = Cenario(["mapa", "encontro", "captura_sucesso", "pos_captura"],
                    {**SEM_SOM, "teto_encontros_dia": 1, "captura": {"detectar_pokemon": True,
                                                                     "aprender_arremesso": False}})
        img = cv2.resize(self.mapa(), (L, A))
        d = c.disp
        rotulo = desenhar_com_x("mapa")[10:60, 10:310]

        def desenhar(nome, shiny=False, blobs=()):
            if nome != "mapa":
                return desenhar_com_x(nome, shiny, blobs)
            out = img.copy()
            out[10:60, 10:310] = rotulo
            return out

        d.desenhar = desenhar
        alvo = (450 * L // 720, 700 * A // 1280)
        d.regras_toque["mapa"] = lambda x, y: "encontro" if perto(x, y, alvo, 12) else None
        d.regras_arrasto["encontro"] = lambda x1, y1, x2, y2: "captura_sucesso" if y2 < y1 else None
        d.regras_toque["captura_sucesso"] = lambda x, y: "pos_captura"
        d.regras_toque["pos_captura"] = lambda x, y: "mapa" if perto(x, y, BOTAO_FECHAR) else None
        c.limitar_prints(60)
        c.bot.rodar()
        toques_mapa = [t for t in d.toques if t[0] == "mapa"]
        self.assertEqual(c.banco.dia()["capturas"], 1)
        self.assertEqual(len(toques_mapa), 1, "um toque, direto no Pokémon")


if __name__ == "__main__":
    unittest.main()


class TestTravaAprendizado(unittest.TestCase):
    """Só aprende com toque no mapa quando tem certeza do que aconteceu."""

    def _captura(self):
        from types import SimpleNamespace
        from src.bot.aprendiz import AprendizToques
        from src.bot.modulos.captura import Captura
        cap = Captura()
        cap.aprendiz_toques = AprendizToques(Banco(":memory:"))
        ctx = SimpleNamespace(observar=False, relogio=lambda: 10.0, cfg={})
        cap.toque_pendente = ("h6m", 9.0, None, 100, 100, 1, False)
        cap.ultimo_toque = (-1, 9.0)
        return cap, ctx

    def test_tela_desconhecida_deixa_o_toque_inconclusivo(self):
        cap, ctx = self._captura()
        cap.marcar_evitar(ctx, "uma tela que não é Pokémon", certeza=False)
        self.assertTrue(cap.toque_pendente[6], "fica marcado como incerto")
        cap._descartar_toque("teste")
        self.assertIsNone(cap.toque_pendente)
        self.assertEqual(cap.aprendiz_toques.nota("h6m"), AprendizToques_nota_inicial(cap))

    def test_tela_conhecida_que_nao_e_pokemon_conta_como_nada(self):
        cap, ctx = self._captura()
        cap.marcar_evitar(ctx, "gym")
        self.assertIsNone(cap.toque_pendente)
        self.assertLess(cap.aprendiz_toques.nota("h6m"), AprendizToques_nota_inicial(cap))


def AprendizToques_nota_inicial(cap):
    from src.bot.aprendiz import AprendizToques
    return AprendizToques(Banco(":memory:")).nota("h6m")


class TestMiraEncontro(unittest.TestCase):
    def test_mira_no_pokemon_e_nao_nas_flores_do_chao(self):
        """Caso real de 2026-11-18: de dia a bola ia para as flores perto da Pokébola."""
        import numpy as np
        from src.visao.pokemon_mapa import achar_pokemon_encontro
        img = np.zeros((1280, 720, 3), np.uint8)
        img[:420] = (235, 190, 120)                                   # céu
        img[420:] = (60, 150, 70)                                     # grama
        for x in range(60, 700, 90):                                  # flores coloridas embaixo
            cv2.circle(img, (x, 950), 14, (200, 120, 255), -1)
        cv2.ellipse(img, (380, 600), (70, 80), 0, 0, 360, (180, 100, 230), -1)   # Pokémon
        alvo = achar_pokemon_encontro(img)
        self.assertIsNotNone(alvo)
        self.assertTrue(perto(alvo[0], alvo[1], (380, 600), 40), alvo)


class TestMiraUI(unittest.TestCase):
    def test_nao_mira_na_etiqueta_nem_no_nome(self):
        """A etiqueta escura do PGSharp e a faixa do nome (texto branco) ficam no centro, acima do Pokémon."""
        import numpy as np
        from src.visao.pokemon_mapa import achar_pokemon_encontro
        img = np.zeros((1280, 720, 3), np.uint8)
        img[:] = (110, 80, 40)                                                   # fundo noturno
        cv2.rectangle(img, (240, 245), (480, 285), (30, 20, 10), -1)             # etiqueta escura
        cv2.putText(img, "L17 IV84", (255, 275), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (60, 200, 255), 2)
        cv2.rectangle(img, (200, 390), (520, 440), (60, 50, 40), -1)             # faixa do nome
        cv2.putText(img, "Weedle PC 209", (215, 428), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        cv2.ellipse(img, (360, 680), (40, 50), 0, 0, 360, (60, 150, 220), -1)   # Pokémon
        alvo = achar_pokemon_encontro(img)
        self.assertIsNotNone(alvo)
        self.assertTrue(perto(alvo[0], alvo[1], (360, 680), 40), alvo)


class TestListaNegra(unittest.TestCase):
    def test_nao_toca_de_novo_em_algo_parecido_com_ginasio(self):
        import numpy as np
        from types import SimpleNamespace
        from src.bot.modulos.captura import Captura
        from src.bot.treino import recorte
        img = np.full((1280, 720, 3), (120, 60, 50), np.uint8)
        cv2.rectangle(img, (180, 300), (240, 380), (40, 40, 220), -1)      # "ginásio"
        cv2.circle(img, (210, 320), 12, (250, 250, 250), -1)
        cap = Captura()
        ctx = SimpleNamespace(observar=False, relogio=lambda: 10.0, cfg={})
        cap.toque_pendente = ("h0g", 9.0, recorte(img, 210, 340), 210, 340, 1, False)
        cap.ultimo_toque = (-1, 9.0)
        cap.marcar_evitar(ctx, "ginásio")
        self.assertEqual(len(cap.lista_negra), 1)
        outra = np.roll(img, 150, axis=1)                                  # o mapa andou
        self.assertTrue(cap._parece_lista_negra(recorte(outra, 363, 343), 0.7))
        self.assertFalse(cap._parece_lista_negra(recorte(img, 500, 900), 0.7))


class TestModeloArremesso(unittest.TestCase):
    def _modelo(self):
        from src.bot.modelo_arremesso import ModeloArremesso
        return ModeloArremesso(Banco(":memory:"), aleatorio=random.Random(1))

    def test_curto_aumenta_e_longo_diminui(self):
        m = self._modelo()
        for _ in range(10):
            m.registrar(600, 3.0, "curto")          # 3.0 não chega: a certa é maior
        self.assertGreater(m.prever(600), 3.2)
        m2 = self._modelo()
        for _ in range(10):
            m2.registrar(600, 4.0, "longo")         # 4.0 passa: a certa é menor
        self.assertLess(m2.prever(600), 3.8)

    def test_aprende_que_longe_precisa_de_mais_forca(self):
        m = self._modelo()
        for _ in range(15):
            m.registrar(400, 3.0, "acertou")
            m.registrar(800, 4.2, "acertou")
        self.assertAlmostEqual(m.prever(400), 3.0, delta=0.15)
        self.assertAlmostEqual(m.prever(800), 4.2, delta=0.15)
        self.assertGreater(m.prever(600), m.prever(400))

    def test_exploracao_diminui_com_experiencia(self):
        m = self._modelo()
        poucos = [abs(m.escolher(600)[1]) for _ in range(200)]
        for _ in range(60):
            m.registrar(600, 3.5, "acertou")
        muitos = [abs(m.escolher(600)[1]) for _ in range(200)]
        self.assertLess(sum(muitos) / 200, sum(poucos) / 200)

    def test_memoria_persiste(self):
        from src.bot.modelo_arremesso import ModeloArremesso
        b = Banco(":memory:")
        m = ModeloArremesso(b)
        for _ in range(8):
            m.registrar(500, 3.4, "acertou")
        self.assertEqual(len(ModeloArremesso(b).exemplos), 8)


class TestBalaoRosa(unittest.TestCase):
    def test_bloqueia_estrutura_debaixo_do_balao_do_reide(self):
        import numpy as np
        from src.visao.pokemon_mapa import baloes_rosa, perto_de_estrutura
        img = np.full((1280, 720, 3), (150, 170, 90), np.uint8)
        cv2.rectangle(img, (300, 470), (434, 501), (130, 30, 222), -1)        # balão rosa "20:30:44"
        cv2.putText(img, "20:30:44", (308, 494), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        b = baloes_rosa(img)
        self.assertEqual(len(b), 1, b)
        self.assertTrue(perto_de_estrutura(367, 600, b))      # o ginásio/reide logo abaixo
        self.assertFalse(perto_de_estrutura(150, 900, b))     # um Pokémon longe dali


class TestRastreio(unittest.TestCase):
    def test_reencontra_o_pokemon_depois_que_o_mapa_andou(self):
        import numpy as np
        from types import SimpleNamespace
        from src.bot.modulos.captura import Captura
        from src.bot.treino import recorte
        img = np.full((1280, 720, 3), (120, 150, 90), np.uint8)
        cv2.ellipse(img, (300, 700), (18, 22), 0, 0, 360, (40, 120, 230), -1)
        cv2.circle(img, (295, 690), 6, (255, 255, 255), -1)
        corte = recorte(img, 300, 700)
        depois = np.roll(img, (40, 60), axis=(0, 1))                     # mapa andou 60 px e 40 px
        ctx = SimpleNamespace(cfg={})
        novo = Captura()._mancha_perto(ctx, SimpleNamespace(img=depois), 300, 700, corte, raio=110)
        self.assertIsNotNone(novo)
        self.assertTrue(perto(novo[0], novo[1], (360, 740), 6), novo)


class TestCapturaRapida(unittest.TestCase):
    def test_reconhece_o_balao_de_experiencia(self):
        import numpy as np
        from src.bot.modulos.captura import Captura
        mapa = np.full((1280, 720, 3), (150, 170, 90), np.uint8)
        self.assertFalse(Captura._xp_no_mapa(mapa))
        cv2.rectangle(mapa, (20, 1200), (240, 1255), (70, 160, 245), -1)   # "+300 PE" laranja
        cv2.putText(mapa, "+300 PE", (40, 1240), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        self.assertTrue(Captura._xp_no_mapa(mapa))


class TestRotulador(unittest.TestCase):
    def test_marcas_viram_exemplos_e_negativos_ficam_longe(self):
        import numpy as np
        import src.gui.rotulador as r
        pasta = Path(tempfile.mkdtemp())
        antiga, r.PASTA_TREINO = r.PASTA_TREINO, pasta
        try:
            img = np.full((1280, 720, 3), (120, 150, 90), np.uint8)
            p, n = r.salvar_exemplos(img, [(200, 700), (500, 900)], "teste")
        finally:
            r.PASTA_TREINO = antiga
        self.assertEqual(p, 10)                                   # 2 marcas x 5 deslocamentos
        self.assertEqual(n, r.NEGATIVOS_POR_PRINT)
        self.assertEqual(len(list((pasta / "mapa" / "pokemon").glob("*.png"))), 10)
        self.assertEqual(len(list((pasta / "mapa" / "nada").glob("*.png"))), n)


class TestRodar(unittest.TestCase):
    def test_resumo_do_bloco_conta_os_eventos(self):
        from src.rodar import _resumo_bloco
        log = Path(tempfile.mkdtemp()) / "bloco.log"
        log.write_text("x Capturado A\nx Capturado B\nx Arremesso em A: ACERTOU (recompensa)\n"
                       "x Exploração: ERA Pokémon (eu teria deixado passar)\nx Aprendi com o SEU toque\n",
                       encoding="utf-8")
        r = _resumo_bloco(log, "--- fim")
        self.assertIn("capturas 2", r)
        self.assertIn("era Pokémon 1", r)
        self.assertIn("seus toques 1", r)


class TestRedeCNN(unittest.TestCase):
    def test_rede_aprende_a_separar_dois_tipos_de_recorte(self):
        from src.visao import rede_cnn
        if not rede_cnn.disponivel():
            self.skipTest("sem PyTorch")
        import numpy as np
        rng = np.random.default_rng(0)
        pok, nada = [], []
        for _ in range(30):
            a = np.full((72, 72, 3), (120, 150, 90), np.uint8)
            cv2.circle(a, (36, 36), 16, (40, 120, 230), -1)                # "Pokémon"
            pok.append(a)
            nada.append(np.full((72, 72, 3), (120, 150, 90), np.uint8) + rng.integers(0, 8, (72, 72, 3)).astype(np.uint8))
        det = rede_cnn.treinar(epocas=3, dados=(pok + nada, np.array([1.0] * 30 + [0.0] * 30, np.float32)))
        self.assertGreater(det.probabilidade(pok[0]), det.probabilidade(nada[0]))
        # ajuste fino a partir do modelo atual: mantém o que sabia e mede os dois na mesma prova
        dados = (pok + nada, np.array([1.0] * 30 + [0.0] * 30, np.float32))
        fino = rede_cnn.treinar(epocas=1, dados=dados, base=det, prova=0.2)
        self.assertIn("acerto_prova_base", fino.info)
        self.assertEqual(fino.info["exemplos"], det.info["exemplos"])
        self.assertGreater(fino.probabilidade(pok[0]), fino.probabilidade(nada[0]))


class TestRetreinoEmFundo(unittest.TestCase):
    def _rodar(self, base, novo_acerto):
        from types import SimpleNamespace as NS
        from unittest import mock
        from src.bot import maquina
        from src.visao import rede_cnn
        novo = mock.Mock(info={"acerto_prova": novo_acerto, "acerto_prova_base": 0.9})
        bot = NS(cfg={}, captura=NS(classificador=None))      # como na partida: ainda None
        class Thread:                                          # roda na hora
            def __init__(self, target, **_): self.target = target
            def start(self): self.target()
        with mock.patch.object(rede_cnn, "disponivel", return_value=True),                 mock.patch.object(rede_cnn, "treinar", return_value=novo) as tr,                 mock.patch.object(maquina.threading, "Thread", Thread):
            maquina.Bot._retreinar_em_fundo(bot, base)
        return bot, novo, tr

    def test_parte_do_modelo_carregado_e_so_troca_se_nao_piorar(self):
        from types import SimpleNamespace as NS
        base = NS(tipo="cnn")
        bot, novo, tr = self._rodar(base, 0.85)
        self.assertIs(tr.call_args.kwargs["base"], base)
        novo.salvar.assert_not_called()
        self.assertIsNone(bot.captura.classificador)
        bot, novo, _ = self._rodar(base, 0.95)
        novo.salvar.assert_called_once()
        self.assertIs(bot.captura.classificador, novo)

    def test_sem_modelo_nunca_treina_do_zero(self):
        _, novo, tr = self._rodar(None, 0.99)
        tr.assert_not_called()
        novo.salvar.assert_not_called()


class TestLimpezaTreino(unittest.TestCase):
    def test_exemplos_rotulados_ficam_e_diagnosticos_saem_primeiro(self):
        from src.limpeza import limpar_treino
        pasta = Path(tempfile.mkdtemp())
        def criar(rel, kb, dias_atras=0):
            a = pasta / rel
            a.parent.mkdir(parents=True, exist_ok=True)
            a.write_bytes(b"x" * kb * 1024)
            t = time.time() - dias_atras * 86400
            os.utime(a, (t, t))
            return a
        rotulo = criar("mapa/pokemon/velho.png", 200, dias_atras=30)          # velho, mas vale ouro
        cacada = criar("cacadas/a.jpg", 300)
        arremesso = criar("arremessos/x/antes.jpg", 300)
        limpo_rotulado = criar("limpos/ja.jpg", 300)
        limpo_novo = criar("limpos/novo.jpg", 300)
        limpar_treino(pasta, max_mb=0.75, dias=14, rotulados={"ja.jpg"})       # cabe ~768 KB
        self.assertTrue(rotulo.exists(), "recorte rotulado nunca é apagado")
        self.assertFalse(cacada.exists())
        self.assertFalse(arremesso.exists())
        self.assertFalse(limpo_rotulado.exists(), "print já rotulado sai antes do não rotulado")
        self.assertTrue(limpo_novo.exists())


class TestRotuladorEscala(unittest.TestCase):
    def test_clique_vira_a_mesma_coordenada_real_em_qualquer_tamanho(self):
        import numpy as np
        from types import SimpleNamespace
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from src.gui.rotulador import Rotulador
        w = Rotulador()
        w.img = np.zeros((1280, 720, 3), np.uint8)
        reais = []
        for escala in (0.6, 0.45, 0.35):
            w.escala, w.marcas = escala, []
            ev = SimpleNamespace(position=lambda e=escala: QPointF(300 * e, 900 * e),
                                 button=lambda: Qt.MouseButton.LeftButton)
            w._clique(ev)
            reais.append(w.marcas[0])
        self.assertEqual(reais, [(300, 900)] * 3)


class TestMemoriaArremesso(unittest.TestCase):
    def test_segundo_snorlax_lembra_a_calibracao_do_primeiro(self):
        from src.bot.modelo_arremesso import ModeloArremesso
        m = ModeloArremesso(Banco(":memory:"), aleatorio=random.Random(1))
        for _ in range(40):
            m.registrar(600, 3.0, "acertou", 60)          # Pokémon pequenos acertam com 3,0
        for v in (3.0, 3.35, 3.7):
            m.registrar(600, v, "curto", 250)             # 1º Snorlax: curto, curto, curto...
        m.registrar(600, 4.05, "acertou", 250)            # ... e acerta com 4,05
        self.assertGreater(m.prever(600, 250), 3.8, "o 2º Snorlax já começa perto do que funcionou")
        self.assertLess(m.prever(600, 60), 3.2, "os pequenos não mudam")


class TestAjusteCorte(unittest.TestCase):
    def _cap(self):
        from types import SimpleNamespace
        from src.bot.modulos.captura import Captura
        cap = Captura()
        cap.classificador = SimpleNamespace(tipo="cnn")
        banco = Banco(":memory:")
        ctx = SimpleNamespace(cfg={"captura.rede_corte": 0.9}, banco=banco, observar=False, relogio=lambda: 0.0)
        return cap, ctx, banco

    def _resultados(self, cap, ctx, abriu, nada, era, nao):
        for _ in range(abriu):
            cap.toque_pendente = ("h1m", 0, None, 0, 0, 1, False); cap._recompensar_toque(ctx, True)
        for _ in range(nada):
            cap.toque_pendente = ("h1m", 0, None, 0, 0, 1, False); cap._recompensar_toque(ctx, False)
        for _ in range(era):
            cap.exploracao_pendente = True
            cap.toque_pendente = ("h1m", 0, None, 0, 0, 1, False); cap._recompensar_toque(ctx, True)
        for _ in range(nao):
            cap.exploracao_pendente = True
            cap.toque_pendente = ("h1m", 0, None, 0, 0, 1, False); cap._recompensar_toque(ctx, False)

    def test_acerta_bem_e_perde_muito_baixa_o_corte(self):
        cap, ctx, banco = self._cap()
        self._resultados(cap, ctx, abriu=18, nada=2, era=6, nao=2)
        self.assertAlmostEqual(cap.corte_rede(ctx), 0.87, places=3)
        self.assertEqual(banco.obter("auto:rede_corte"), "0.87", "fica salvo para o próximo início")

    def test_erra_muito_sobe_o_corte(self):
        cap, ctx, _ = self._cap()
        self._resultados(cap, ctx, abriu=8, nada=12, era=0, nao=0)
        self.assertAlmostEqual(cap.corte_rede(ctx), 0.93, places=3)

    def test_pouca_amostra_nao_mexe_e_limites_valem(self):
        cap, ctx, _ = self._cap()
        self._resultados(cap, ctx, abriu=5, nada=5, era=0, nao=0)
        self.assertAlmostEqual(cap.corte_rede(ctx), 0.9)
        for _ in range(10):
            self._resultados(cap, ctx, abriu=5, nada=15, era=0, nao=0)
        self.assertLessEqual(cap.corte_rede(ctx), 0.95)


class TestDetectorYolo(unittest.TestCase):
    def test_base_do_detector_tem_uma_caixa_por_pokemon_marcado(self):
        import json
        import numpy as np
        import src.visao.detector_yolo as dy
        tmp = Path(tempfile.mkdtemp())
        (tmp / "imagens").mkdir()
        antigo = (dy.PASTA, dy.ARQ_MARCAS)
        dy.PASTA, dy.ARQ_MARCAS = tmp, tmp / "marcas.json"
        try:
            for i in range(6):
                cv2.imwrite(str(tmp / "imagens" / f"p{i}.jpg"), np.zeros((1280, 720, 3), np.uint8))
            dy.ARQ_MARCAS.write_text(json.dumps({f"p{i}": [[360, 640], [100, 900]] for i in range(6)}))
            yaml = dy.montar_dataset(tmp / "yolo")
            rotulos = list((tmp / "yolo" / "labels").rglob("*.txt"))
        finally:
            dy.PASTA, dy.ARQ_MARCAS = antigo
        self.assertTrue(yaml.exists())
        self.assertEqual(len(rotulos), 6)
        linha = rotulos[0].read_text().splitlines()[0].split()
        self.assertEqual(linha[0], "0")
        self.assertEqual(len(rotulos[0].read_text().splitlines()), 2)


class TestAnaliseParalela(unittest.TestCase):
    def test_deixa_o_resultado_pronto_e_para_junto_com_o_bot(self):
        import threading
        from types import SimpleNamespace
        from src.bot.modulos.captura import Captura
        cap = Captura()
        cap._candidatos_sem_trava = lambda ctx, q, *a, **k: ["candidato"]
        parar = threading.Event()
        ctx = SimpleNamespace(cfg={}, ctl=SimpleNamespace(capturar=lambda: SimpleNamespace(tela="mapa", img=None)))
        ctx = type("Ctx", (), {"cfg": {}, "ctl": ctx.ctl, "parada_pedida": property(lambda self: parar.is_set())})()
        cap._analise_ligada = True
        t = threading.Thread(target=cap._analisador, args=(ctx,), daemon=True)
        t.start()
        for _ in range(50):
            if cap._analise is not None:
                break
            time.sleep(0.02)
        self.assertEqual(cap._analise[1], ["candidato"])
        parar.set()
        t.join(timeout=2)
        self.assertFalse(t.is_alive(), "a linha paralela para junto com o bot")
