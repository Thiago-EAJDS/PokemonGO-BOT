"""Movimento: andar automático do PGSharp, toque e reserva, sobre o simulador."""
import math
import unittest

import cv2

from tests.simulador import BOTAO_FECHAR, PONTOS, Cenario, desenhar_com_x, perto

SEM_SOM = {"notificacoes": {"som": False}}
TELAS = ["mapa", "pgsharp_andar_auto"]
GPX = {"gpx_loop": (60, 300), "gpx_ok": (300, 360), "gpx_quantidade": (180, 240)}
ICONE = 24
ESTRELA = (330, 90)


class Menu:
    """Desenha no mapa o item 'Andar Automático' do menu do PGSharp, numa
    altura que pode mudar, com o ícone azul (ligado) ou branco (desligado)."""

    def __init__(self, y: int = 120, ligado: bool = False, visivel: bool = True):
        self.y, self.ligado, self.visivel = y, ligado, visivel

    def desenhar(self, nome, shiny=False, blobs=()):
        img = desenhar_com_x(nome, shiny, blobs)
        if nome == "mapa":
            cv2.circle(img, ESTRELA, 12, (0, 215, 255), -1)          # estrela do PGSharp
            cv2.circle(img, ESTRELA, 5, (30, 30, 200), -1)
        if nome == "mapa" and self.visivel:
            y = self.y
            cv2.rectangle(img, (14, y), (14 + ICONE, y + ICONE), (255, 60, 0) if self.ligado else (245, 245, 245), -1)
            cv2.rectangle(img, (44, y), (150, y + ICONE), (30, 30, 30), -1)
            cv2.putText(img, "ANDAR AUTO", (48, y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (250, 250, 250), 1)
        return img

    def texto_rect(self):
        return [44, self.y, 106, ICONE]


def montar(cfg_mov: dict | None = None, calibrar_andar: bool = True, observar: bool = False):
    mov = {"modo": "andar_automatico", "a_cada_s": 5, **(cfg_mov or {})}
    c = Cenario(TELAS, {**SEM_SOM, "funcoes": {"capturar": False}, "movimento": mov}, observar=observar)
    menu = Menu()
    c.menu = menu
    c.disp.desenhar = menu.desenhar
    if calibrar_andar:
        menu.y = 120
        c.calib.definir_template("pgsharp_andar_auto_texto", menu.desenhar("mapa"), menu.texto_rect(),
                                 limiar=0.8, busca_tela_inteira=True)
        menu.ligado = True
        c.calib.definir_cor("cor_andar_auto_ligado", menu.desenhar("mapa"), [18, 124, 12, 12])
        menu.ligado = False
        for nome, xy in GPX.items():
            c.calib.definir_ponto(nome, xy, (360, 640))
    menu.y = 260                       # o menu "mudou de altura" depois da calibração
    c.limitar_prints(60)
    return c


def regras_andar(c, menu, liga_no_ok: bool = True):
    """Toque no texto abre o diálogo; OK volta ao mapa com o andar ligado."""
    d = c.disp

    def no_mapa(x, y):
        if perto(x, y, (97, menu.y + 12), 40):
            if menu.ligado:          # tocar com ele ligado o desligaria
                menu.ligado = False
                return None
            return "pgsharp_andar_auto"
        return None

    def no_dialogo(x, y):
        if perto(x, y, GPX["gpx_ok"]):
            menu.ligado = liga_no_ok
            return "mapa"
        return "mapa" if perto(x, y, BOTAO_FECHAR) else None

    d.regras_toque["mapa"] = no_mapa
    d.regras_toque["pgsharp_andar_auto"] = no_dialogo
    d.regras_voltar["pgsharp_andar_auto"] = "mapa"


class TestAndarAutomatico(unittest.TestCase):
    def test_liga_quando_desligado_e_depois_so_confere(self):
        c = montar()
        regras_andar(c, c.menu)
        c.bot.rodar()
        self.assertTrue(c.menu.ligado)
        dialogo = [t for t in c.disp.toques if t[0] == "pgsharp_andar_auto"]
        self.assertTrue(any(perto(x, y, GPX["gpx_loop"]) for _, x, y in dialogo))
        self.assertTrue(any(perto(x, y, GPX["gpx_ok"]) for _, x, y in dialogo))
        no_texto = [t for t in c.disp.toques if t[0] == "mapa" and perto(t[1], t[2], (97, 272), 40)]
        self.assertEqual(len(no_texto), 1, "deve tocar no 'Andar Automático' uma única vez")

    def test_ja_ligado_nao_toca(self):
        c = montar()
        c.menu.ligado = True
        regras_andar(c, c.menu)
        c.bot.rodar()
        self.assertTrue(c.menu.ligado)
        self.assertEqual(c.disp.toques, [])

    def test_quantidade_de_pokestops(self):
        c = montar({"andar_auto_paradas": 30})
        regras_andar(c, c.menu)
        c.bot.rodar()
        self.assertIn("30", c.disp.textos)

    def test_observar_nao_toca(self):
        c = montar(observar=True)
        regras_andar(c, c.menu)
        with self.assertLogs("pogo.movimento", "INFO") as logs:
            c.bot.rodar()
        self.assertEqual(c.disp.toques, [])
        self.assertFalse(c.menu.ligado)
        self.assertTrue(any("[OBSERVAR] Andar automático desligado" in m for m in logs.output))

    def test_menu_escondido_nao_toca(self):
        c = montar()
        c.menu.visivel = False
        regras_andar(c, c.menu)
        c.bot.rodar()
        self.assertEqual(c.disp.toques, [])

    def test_menu_recolhido_abre_pela_estrela_uma_vez(self):
        c = montar()
        ex, ey = ESTRELA
        c.calib.definir_template("pgsharp_botao_menu", c.menu.desenhar("mapa"), [ex - 14, ey - 14, 28, 28],
                                 limiar=0.9, busca_tela_inteira=True)
        c.menu.visivel = False
        regras_andar(c, c.menu)
        regra_mapa = c.disp.regras_toque["mapa"]

        def no_mapa(x, y):
            if perto(x, y, ESTRELA, 16):
                c.menu.visivel = not c.menu.visivel
                return None
            return regra_mapa(x, y) if c.menu.visivel else None

        c.disp.regras_toque["mapa"] = no_mapa
        c.bot.rodar()
        self.assertTrue(c.menu.visivel)
        self.assertTrue(c.menu.ligado)
        na_estrela = [t for t in c.disp.toques if t[0] == "mapa" and perto(t[1], t[2], ESTRELA, 16)]
        self.assertEqual(len(na_estrela), 1)

    def test_falhas_seguidas_passam_para_reserva_toque(self):
        c = montar({"andar_auto_reserva": "toque"})
        c.limitar_prints(200)
        regras_andar(c, c.menu, liga_no_ok=False)      # OK não liga o andar
        c.bot.rodar()
        oks = [t for t in c.disp.toques if t[0] == "pgsharp_andar_auto" and perto(t[1], t[2], GPX["gpx_ok"])]
        self.assertEqual(len(oks), 3)
        ax, ay = PONTOS["mapa_avatar"]
        reserva = [t for t in c.disp.toques if t[0] == "mapa" and abs(math.hypot(t[1] - ax, t[2] - ay) - 200) < 8]
        self.assertTrue(reserva, "depois de 3 falhas deve andar por toque")

    def test_sem_calibracao_usa_reserva(self):
        c = montar({"andar_auto_reserva": "toque"}, calibrar_andar=False)
        c.bot.rodar()
        ax, ay = PONTOS["mapa_avatar"]
        self.assertTrue(c.disp.toques)
        for _, x, y in c.disp.toques:
            self.assertAlmostEqual(math.hypot(x - ax, y - ay), 200, delta=8)


CANCELAR, OK = (220, 400), (300, 400)


class TestPerguntaPararAndar(unittest.TestCase):
    def montar(self, calibrar_cancelar=True, observar=False):
        c = Cenario(["mapa", "pgsharp_parar_andar"],
                    {**SEM_SOM, "funcoes": {"capturar": False}, "movimento": {"modo": "nenhum"}},
                    observar=observar)
        if calibrar_cancelar:
            c.calib.definir_ponto("parar_andar_cancelar", CANCELAR, (360, 640))
        c.parou = False
        d = c.disp
        d.tela = "pgsharp_parar_andar"

        def no_dialogo(x, y):
            if perto(x, y, OK, 20):
                c.parou = True
                return "mapa"
            return "mapa" if perto(x, y, CANCELAR, 20) else None

        d.regras_toque["pgsharp_parar_andar"] = no_dialogo
        d.regras_voltar["pgsharp_parar_andar"] = "mapa"
        c.limitar_prints(10)
        return c

    def test_responde_cancelar(self):
        c = self.montar()
        c.bot.rodar()
        self.assertFalse(c.parou)
        self.assertEqual(c.disp.tela, "mapa")
        self.assertEqual(c.bot.movimento.cancelamentos, 1)
        self.assertTrue(all(not perto(x, y, OK, 20) for _, x, y in c.disp.toques))

    def test_sem_ponto_usa_voltar(self):
        c = self.montar(calibrar_cancelar=False)
        c.bot.rodar()
        self.assertFalse(c.parou)
        self.assertEqual(c.disp.tela, "mapa")
        self.assertIn(4, c.disp.teclas)

    def test_observar_nao_responde(self):
        c = self.montar(observar=True)
        c.bot.rodar()
        self.assertEqual((c.disp.toques, c.disp.teclas), ([], []))
        self.assertEqual(c.disp.tela, "pgsharp_parar_andar")


class TestToque(unittest.TestCase):
    def test_toca_a_distancia_do_avatar_dentro_da_area(self):
        c = montar({"modo": "toque", "raio_toque": 150}, calibrar_andar=False)
        c.calib.definir_regiao("mapa_area_toque", [100, 300, 260, 300], (360, 640))
        c.bot.rodar()
        self.assertTrue(c.disp.toques)
        for _, x, y in c.disp.toques:
            self.assertTrue(97 <= x <= 363 and 297 <= y <= 603, (x, y))

    def test_nenhum_nao_mexe(self):
        c = montar({"modo": "nenhum"}, calibrar_andar=False)
        c.bot.rodar()
        self.assertEqual(c.disp.toques, [])


if __name__ == "__main__":
    unittest.main()
