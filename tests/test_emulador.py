"""Recuperação do emulador (MuMu caiu) com emulador e dispositivo falsos.
Nunca usa o MuMuManager real."""
import json
import unittest
from unittest import mock

from src.dispositivo import ErroDispositivo
from src.emulador import Emulador
from tests.simulador import Cenario

SEM_SOM = {"notificacoes": {"som": False}}


class EmuFalso:
    """estado: 'pronto' | 'iniciando' | 'fechado' | 'travado' (pronto, mas o ADB não responde)."""

    def __init__(self, disp, estado="iniciando", ciclos_para_subir=3):
        self.disp, self.estado, self.ciclos = disp, estado, ciclos_para_subir
        self.aberturas = self.reinicios = 0

    def info(self):
        if self.estado == "iniciando":
            self.ciclos -= 1
            if self.ciclos <= 0:
                self.estado = "pronto"
                self.disp.offline = False
                self.disp.aberto = False          # Android recém-ligado: jogo fechado
        if self.estado == "fechado":
            return {"is_process_started": False}
        return {"is_process_started": True, "is_android_started": self.estado in ("pronto", "travado"),
                "player_state": "start_finished" if self.estado in ("pronto", "travado") else "starting_rom"}

    pronto = staticmethod(Emulador.pronto)
    processo_aberto = staticmethod(Emulador.processo_aberto)

    def abrir(self):
        self.aberturas += 1
        self.estado, self.ciclos = "iniciando", 3

    def reiniciar(self):
        self.reinicios += 1
        self.estado, self.ciclos = "iniciando", 3


def montar(estado="iniciando", observar=False, cair_no_print=5, cfg=None, com_emulador=True):
    c = Cenario(["mapa"], {**SEM_SOM, "funcoes": {"capturar": False}, **(cfg or {})}, observar=observar)
    d = c.disp
    d.offline = False
    print_original, conectar_original = d.print, d.conectar

    def print_():
        if d.prints + 1 == cair_no_print:
            d.offline = True
        if d.offline:
            d.prints += 1
            raise ErroDispositivo("device offline")
        return print_original()

    def conectar():
        if d.offline:
            raise ErroDispositivo("device offline")
        return conectar_original()

    d.print, d.conectar = print_, conectar
    c.emu = EmuFalso(d, estado)
    c.bot.emulador = c.emu if com_emulador else None
    c.limitar_prints(40)
    return c


class TestRecuperacaoEmulador(unittest.TestCase):
    def test_mumu_reinicia_sozinho_bot_espera_e_reabre_jogo(self):
        c = montar("iniciando")
        c.bot.rodar()
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")
        self.assertEqual((c.emu.aberturas, c.emu.reinicios), (0, 0))
        self.assertEqual(c.disp.aberturas, 1, "deve reabrir o jogo depois que o emulador volta")
        self.assertGreater(c.disp.prints, 10, "deve seguir rodando depois da recuperação")

    def test_mumu_fechado_e_aberto_pelo_bot(self):
        c = montar("fechado")
        c.bot.rodar()
        self.assertEqual(c.emu.aberturas, 1)
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")

    def test_pronto_sem_responder_reinicia_depois_de_1_min(self):
        c = montar("travado")
        c.bot.rodar()
        self.assertEqual(c.emu.reinicios, 1)
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")

    def test_observar_nunca_abre_nem_reinicia(self):
        c = montar("fechado", observar=True, cfg={"mumu": {"segundos_para_iniciar": 60}})
        c.bot.rodar()
        self.assertEqual((c.emu.aberturas, c.emu.reinicios), (0, 0))
        self.assertIn("não voltou", c.bot.motivo_parada)

    def test_limite_de_recuperacoes_por_hora(self):
        c = montar("pronto", cfg={"mumu": {"max_recuperacoes_hora": 2}})
        d = c.disp
        original = d.print

        def cai_a_cada_5():          # cai, volta (emulador "pronto"), cai de novo...
            if d.prints % 5 == 4:
                d.offline = True
            return original()

        d.print = cai_a_cada_5
        conectar = d.conectar

        def conectar_volta():
            d.offline = False
            return conectar()

        d.conectar = conectar_volta
        c.limitar_prints(200)
        c.bot.rodar()
        self.assertIn("caiu 3 vezes", c.bot.motivo_parada)

    def test_sem_emulador_so_espera_a_conexao_voltar(self):
        c = montar(com_emulador=False)
        d = c.disp
        conectar = d.conectar
        tentativas = {"n": 0}

        def volta_na_terceira():
            tentativas["n"] += 1
            if tentativas["n"] >= 3:
                d.offline = False
            return conectar()

        d.conectar = volta_na_terceira
        c.bot.rodar()
        self.assertEqual(c.bot.motivo_parada, "parado pelo usuário")

    def test_desligado_para_com_aviso(self):
        c = montar(cfg={"mumu": {"recuperar_automatico": False}})
        c.bot.rodar()
        self.assertIn("recuperação automática", c.bot.motivo_parada)


class TestEmuladorInfo(unittest.TestCase):
    def test_le_formato_de_uma_e_de_todas_as_instancias(self):
        e = Emulador("MuMuManager.exe", 0)
        um = {"player_state": "start_finished", "is_android_started": True}
        for saida in (json.dumps(um), json.dumps({"0": um})):
            with mock.patch.object(e, "_rodar", return_value=saida):
                self.assertTrue(Emulador.pronto(e.info()))
        with mock.patch.object(e, "_rodar", return_value="lixo"):
            self.assertIsNone(e.info())


if __name__ == "__main__":
    unittest.main()
