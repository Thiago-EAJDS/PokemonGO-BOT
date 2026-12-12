"""Testes da interface em modo offscreen (sem abrir janelas de verdade)."""
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["POGO_SEM_DIAGNOSTICO"] = "1"   # a janela não consulta o MuMu de verdade nos testes

from PySide6.QtWidgets import QApplication  # noqa: E402

from src import caminhos  # noqa: E402
from src.banco import Banco  # noqa: E402
from src.config import Config  # noqa: E402
from src.iv import de_atributos  # noqa: E402
from src.visao import Calibracao  # noqa: E402
from tests.simulador import ROTULO, desenhar_tela  # noqa: E402

app = QApplication.instance() or QApplication([])


def processar(ms=50):
    import time
    fim = time.time() + ms / 1000
    while time.time() < fim:
        app.processEvents()


class TestFormulario(unittest.TestCase):
    def test_ida_e_volta_preserva_config(self):
        from src.gui.formulario import ABAS, Formulario
        f = Formulario()
        f.criar_principais()
        self.abas = [f.criar_aba(campos) for campos in ABAS.values()]   # mantém os widgets vivos
        cfg = Config.carregar(Path("__nao_existe__.json"))
        cfg.set("bolsa.limites", {"Poção": 10, "Reviver": 5})
        cfg.set("limpeza_caixa.especies_protegidas", ["Dratini", "Larvitar"])
        cfg.set("limpeza_caixa.iv_corte_porcentagem", 62.5)
        cfg.set("adb.porta", 16384)
        antes = cfg.dados()
        f.carregar(cfg)
        f.aplicar(cfg)
        self.assertEqual(cfg.dados(), antes)

    def test_todo_campo_do_formulario_existe_no_config(self):
        from src.gui.formulario import ABAS, PRINCIPAIS
        cfg = Config.carregar(Path("__nao_existe__.json"))
        for campos in [*ABAS.values(), PRINCIPAIS]:
            for c in campos:
                if c.tipo != "titulo":
                    self.assertNotEqual(cfg.get(c.caminho, "__falta__"), "__falta__", c.caminho)

    def test_valor_invalido_nao_grava_nada(self):
        from src.gui.formulario import ABAS, Formulario
        f = Formulario()
        f.criar_principais()
        self.abas = [f.criar_aba(campos) for campos in ABAS.values()]
        cfg = Config.carregar(Path("__nao_existe__.json"))
        f.carregar(cfg)
        antes = cfg.dados()
        f.widgets["limpeza_caixa.iv_corte_porcentagem"][1].setText("abc")
        with self.assertRaises(ValueError):
            f.aplicar(cfg)
        self.assertEqual(cfg.dados(), antes)


class TestJanelas(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(caminhos.ARQ_CONFIG_EXEMPLO, self.tmp / "config.exemplo.json")
        self.patches = [
            mock.patch.object(caminhos, "ARQ_CONFIG", self.tmp / "config.json"),
            mock.patch.object(caminhos, "ARQ_CONFIG_EXEMPLO", self.tmp / "config.exemplo.json"),
            mock.patch.object(caminhos, "ARQ_BANCO", self.tmp / "h.sqlite"),
            mock.patch.object(caminhos, "ARQ_CALIBRACAO", self.tmp / "calib.json"),
            mock.patch.object(caminhos, "PASTA_RECORTES", self.tmp / "rec"),
            mock.patch.object(caminhos, "ARQ_LOG", self.tmp / "bot.log"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_avisos_ficam_ate_resolver(self):
        from PySide6.QtWidgets import QPushButton
        from src.diagnostico import Aviso, Resultado
        from src.gui import janela
        w = janela.JanelaPrincipal()
        aviso = Aviso("idioma", "O Android do MuMu está em 'en-US'.")
        for _ in range(2):                         # cada checagem (a cada 60 s) mostra de novo
            w._diag_rodando = True
            w._diagnostico_pronto(Resultado([aviso], {}))
            processar(50)
            self.assertEqual(w.caixa_avisos.count(), 1)
            botoes = [b.text() for b in w.caixa_avisos.itemAt(0).widget().findChildren(QPushButton)]
            self.assertNotIn("Dispensar", botoes)  # não dá para esconder: só resolvendo
        w._diagnostico_pronto(Resultado([], {}))   # resolvido: a faixa some
        processar(50)
        self.assertEqual(w.caixa_avisos.count(), 0)
        w.close()

    def test_janela_principal(self):
        from src.gui import janela
        w = janela.JanelaPrincipal()   # caminhos apontam para a pasta temporária
        self.assertTrue((self.tmp / "config.json").exists())
        # status vindo de outra thread chega à janela
        t = threading.Thread(target=lambda: w.sinais.status({"capturas": 7, "meta": 1000, "encontros": 9,
                                                              "teto": 8000, "modo": "capturar_tudo"}))
        t.start()
        t.join()
        processar(100)
        self.assertEqual(w.progresso.value(), 7)
        # salvar configuração escreve o arquivo
        w.form.widgets["meta_capturas_dia"][1].setValue(1234)
        self.assertTrue(w.salvar_config())
        self.assertEqual(Config.carregar(caminhos.ARQ_CONFIG, caminhos.ARQ_CONFIG_EXEMPLO).get("meta_capturas_dia"),
                         1234)
        # painel ao lado do Iniciar: fast catch desligado por padrão; meta vale na hora
        self.assertFalse(w.c_fast.isChecked())
        w.c_fast.setChecked(True)
        self.assertTrue(w.salvar_config())
        w.bot = mock.Mock(rodando=True)
        w.c_meta.setValue(1000)
        self.assertEqual(w.bot.ctx.ritmo.meta, 1000)
        w._estado("rodando")
        self.assertFalse(w.c_fast.isEnabled())
        w._estado("parado")
        self.assertTrue(w.c_fast.isEnabled())
        w.bot = None
        # só aparece o que faz sentido para o modo escolhido
        modo, ignora = w.form.w("modo_captura"), w.form.w("so_shiny_ignora_iv")
        for valor, shiny_iv, mostra_iv, mostra_ignora in (("capturar_tudo", True, False, False),
                                                          ("filtro_iv", True, True, False),
                                                          ("so_shiny", True, False, True),
                                                          ("so_shiny", False, True, True)):
            modo.setCurrentIndex(modo.findData(valor))
            ignora.setChecked(shiny_iv)
            self.assertEqual((w._linha_iv.isEnabled(), ignora.isEnabled()), (mostra_iv, mostra_ignora))
        # as opções da tela principal se salvam sozinhas; "Andar sozinho" acompanha o modo do Avançado
        w.c_andar.setChecked(False)
        self.assertEqual(w.form.w("movimento.modo").currentData(), "nenhum")
        processar(800)
        salvo = Config.carregar(caminhos.ARQ_CONFIG, caminhos.ARQ_CONFIG_EXEMPLO)
        self.assertEqual((salvo.get("modo_captura"), salvo.get("so_shiny_ignora_iv"), salvo.get("movimento.modo")),
                         ("so_shiny", False, "nenhum"))
        # log simples e técnico
        w._log("10:00:00 Capturado Munna IV 60.0% (9/9/9) em 1 arremesso(s) — 5/1000 hoje", 20)
        w._log("10:00:01 Pokémon parado após 0.4 s (deslocamento 2 px); arremessando.", 20)
        self.assertIn("Capturado: Munna (IV 60.0%) — 5/1000 hoje", w.log_simples.toPlainText())
        self.assertNotIn("parado após", w.log_simples.toPlainText())
        self.assertIn("parado após", w.log.toPlainText())
        w.b_tecnico.click()
        self.assertIs(w.pilha_log.currentWidget(), w.log)
        salvo = Config.carregar(caminhos.ARQ_CONFIG, caminhos.ARQ_CONFIG_EXEMPLO)
        self.assertEqual((salvo.get("meta_capturas_dia"), salvo.get("captura.captura_rapida")), (1000, True))
        # iniciar sem porta avisa e não cria bot (o exemplo já vem com 16384: zera para o teste)
        w.cfg.set("adb.porta", None)
        w.form.carregar(w.cfg)
        with mock.patch.object(janela.QMessageBox, "warning") as aviso:
            w.iniciar()
        aviso.assert_called_once()
        self.assertIsNone(w.bot)
        w.close()

    def test_estatisticas(self):
        from src.gui.estatisticas import JanelaEstatisticas
        b = Banco(":memory:")
        b.registrar_captura("Dratini", de_atributos(15, 15, 15), shiny=True)
        b.incrementar("pokestops", 4)
        b.somar_tempo(3600)
        w = JanelaEstatisticas(b)
        self.assertEqual(w.valores["capturas"].text(), "1")
        self.assertEqual(w.valores["por_hora"].text(), "1")
        self.assertEqual(w.valores["melhor_iv"].text(), "100.0%")
        self.assertEqual(w.tab_shiny.rowCount(), 1)
        self.assertEqual(w.tab_iv100.rowCount(), 1)
        w.close()

    def test_calibrador_grava_itens(self):
        from src.gui.calibrador import Calibrador
        calib = Calibracao(self.tmp / "c.json", self.tmp / "rec")
        w = Calibrador(calib)
        w._carregar(desenhar_tela("mapa"), "teste.png")
        w._selecionar_id(("tela", "mapa"))
        w._selecionou(("rect", list(ROTULO)))
        w._gravar()
        w._selecionar_id(("elem", "mapa_avatar"))
        w._selecionou(("ponto", (180, 420)))
        w._gravar()
        w._selecionar_id(("elem", "cor_pokestop"))
        w._selecionou(("rect", [100, 300, 10, 10]))
        w._gravar()
        recarregada = Calibracao(self.tmp / "c.json", self.tmp / "rec")
        self.assertIsNotNone(recarregada.tela("mapa"))
        self.assertEqual(recarregada.elemento("mapa_avatar")["xy"], [180, 420])
        self.assertEqual(recarregada.elemento("cor_pokestop")["tipo"], "cor")
        w._testar()
        self.assertIn("mapa", w.info_sel.text())
        w.close()

    def test_dialogo_confirmacao(self):
        from src.gui.janela import DialogoConfirmacao
        d = DialogoConfirmacao([{"chave": "a", "nome": "Pidgey"}, {"chave": "b", "nome": "Rattata"}])
        d.marcas[1].setChecked(False)
        self.assertEqual(d.aprovadas(), ["a"])


if __name__ == "__main__":
    unittest.main()
