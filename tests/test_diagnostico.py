"""Checagem silenciosa do ambiente: ajustes automáticos e avisos só quando há algo a fazer."""
import unittest
from pathlib import Path

from src.diagnostico import diagnosticar


class Cfg:
    def __init__(self, **valores):
        self.v = {"mumu.pasta": "", "adb.porta": 16384, "jogo.pacote": "com.nianticlabs.pokemongo", **valores}

    def get(self, caminho, padrao=None):
        return self.v.get(caminho, padrao)


class Emu:
    def __init__(self, info=None, res=(1280, 720, 240.0)):
        self._info, self._res = info, res

    def info(self):
        return self._info

    def resolucao(self):
        return self._res

    @staticmethod
    def pronto(info):
        return bool(info and info.get("player_state") == "start_finished" and info.get("is_android_started"))


class Disp:
    def __init__(self, saida="package:/data/app/base.apk", falha=None, props=None):
        self.saida, self.falha, self.cfg_usado = saida, falha, None
        self.props = {"ro.product.locale": "pt-BR"} if props is None else props
        self.dev = self

    def conectar(self, tentativas=1):
        if self.falha:
            raise self.falha

    def shell(self, cmd):
        if cmd.startswith("getprop "):
            return self.props.get(cmd.split()[1], "") + "\n"
        return self.saida


PRONTO = {"player_state": "start_finished", "is_android_started": True, "adb_port": 16416}


def rodar(cfg=None, pasta=Path("C:/MuMu"), emu=None, disp=None, **kw):
    cfg = cfg or Cfg()
    disp = disp or Disp()
    usados = []

    def criar_disp(c):
        usados.append(c)
        return disp

    r = diagnosticar(cfg, localizar=lambda _: pasta, criar_emulador=lambda _: emu or Emu(PRONTO),
                     criar_dispositivo=criar_disp, tesseract_ok=lambda: True, calibracao_ok=lambda: True, **kw)
    return r, usados


class TestDiagnostico(unittest.TestCase):
    def test_tudo_certo_sem_avisos_e_ajusta_sozinho(self):
        r, usados = rodar()
        self.assertEqual(r.avisos, [])
        self.assertTrue(r.jogo_ok)
        # pasta do MuMu e porta da instância gravadas sem perguntar
        self.assertEqual(r.ajustes, {"mumu.pasta": str(Path("C:/MuMu")), "adb.porta": 16416})
        # a conexão de teste já usa a porta nova e não liga a captura pela DLL
        self.assertEqual(usados[0].get("adb.porta"), 16416)
        self.assertFalse(usados[0].get("mumu.captura_rapida"))

    def test_sem_mumu_avisa_com_link(self):
        r, _ = rodar(pasta=None)
        self.assertEqual([(a.chave, a.acao) for a in r.avisos], [("mumu_ausente", "link_mumu")])

    def test_resolucao_errada_avisa_mas_nao_muda(self):
        r, _ = rodar(emu=Emu(PRONTO, res=(1920, 1080, 280.0)))
        self.assertEqual([a.chave for a in r.avisos], ["resolucao"])
        self.assertIn("1920 x 1080", r.avisos[0].texto)

    def test_retrato_tambem_vale(self):
        r, _ = rodar(emu=Emu(PRONTO, res=(720, 1280, 240.0)))
        self.assertEqual(r.avisos, [])

    def test_jogo_nao_instalado(self):
        r, _ = rodar(disp=Disp(saida=""))
        self.assertEqual([a.chave for a in r.avisos], ["jogo_ausente"])
        self.assertFalse(r.jogo_ok)

    def test_adb_sem_resposta(self):
        r, _ = rodar(disp=Disp(falha=RuntimeError("offline")))
        self.assertEqual([a.chave for a in r.avisos], ["adb"])

    def test_mumu_fechado_nao_avisa_nada(self):
        r, usados = rodar(emu=Emu({"is_process_started": False}))
        self.assertEqual(r.avisos, [])
        self.assertEqual(usados, [])          # nem tenta o ADB
        self.assertNotIn("adb.porta", r.ajustes)

    def test_jogo_ja_confirmado_nao_checa_de_novo(self):
        r, _ = rodar(disp=Disp(saida=""), checar_jogo=False)
        self.assertEqual(r.avisos, [])        # sem 'pm path': não acusa jogo ausente
        self.assertFalse(r.jogo_ok)

    def test_android_em_outro_idioma_avisa_sempre(self):
        for _ in range(2):                    # volta em toda checagem, até mudar o idioma
            r, _u = rodar(disp=Disp(props={"persist.sys.locale": "en-US"}), checar_jogo=False)
            self.assertEqual([a.chave for a in r.avisos], ["idioma"])
            self.assertIn("en-US", r.avisos[0].texto)

    def test_portugues_de_portugal_tambem_vale(self):
        r, _ = rodar(disp=Disp(props={"persist.sys.locale": "", "ro.product.locale": "pt-PT"}))
        self.assertEqual(r.avisos, [])

    def test_idioma_desconhecido_nao_avisa(self):
        r, _ = rodar(disp=Disp(props={}))
        self.assertEqual(r.avisos, [])

    def test_config_com_pasta_nao_sobrescreve(self):
        r, _ = rodar(cfg=Cfg(**{"mumu.pasta": "D:/Outra/MuMu"}))
        self.assertNotIn("mumu.pasta", r.ajustes)

    def test_tesseract_e_calibracao_faltando(self):
        r = diagnosticar(Cfg(), localizar=lambda _: None, tesseract_ok=lambda: False, calibracao_ok=lambda: False)
        self.assertEqual([a.chave for a in r.avisos], ["tesseract", "calibracao", "mumu_ausente"])
        self.assertEqual(r.avisos[1].acao, "calibrar")


if __name__ == "__main__":
    unittest.main()
