"""Janela principal do PokemonGO-BOT."""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import caminhos, registro
from ..config import Config, completar_config
from .comum import SinaisQt, anotar, bgr_para_pixmap
from .atividade import resumir
from .formulario import ABAS, NOMES_MODOS, PRINCIPAIS, Formulario, TabelaLimites
from .tema import AMARELO, BORDA, ESTILO, SUAVE, VERDE, VERMELHO, Interruptor, cartao, rotulo, titulo_secao

log = logging.getLogger("pogo.gui")


class DialogoConfirmacao(QDialog):
    """Lista do que a limpeza transferiria; o usuário marca e confirma."""

    def __init__(self, candidatos: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Confirmar transferência")
        self.resize(720, 520)
        self.candidatos = candidatos
        texto = QLabel(f"A limpeza encontrou <b>{len(candidatos)}</b> Pokémon para transferir. "
                       "Desmarque o que quiser manter. Nada é transferido sem este OK; "
                       "cada um é conferido de novo (nome, PC e IV) antes de transferir.")
        texto.setWordWrap(True)
        self.tab = QTableWidget(len(candidatos), 5)
        self.tab.setHorizontalHeaderLabels(["Transferir", "Nome", "PC", "IV", "Motivo"])
        self.tab.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.marcas = []
        for i, c in enumerate(candidatos):
            cb = QCheckBox()
            cb.setChecked(True)
            self.marcas.append(cb)
            self.tab.setCellWidget(i, 0, cb)
            for j, chave in enumerate(("nome", "pc", "iv", "motivo"), start=1):
                self.tab.setItem(i, j, QTableWidgetItem(str(c.get(chave, ""))))
        botoes = QDialogButtonBox()
        botoes.addButton("Transferir marcados", QDialogButtonBox.ButtonRole.AcceptRole)
        botoes.addButton("Recusar tudo", QDialogButtonBox.ButtonRole.RejectRole)
        botoes.accepted.connect(self.accept)
        botoes.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(texto)
        lay.addWidget(self.tab, 1)
        lay.addWidget(botoes)

    def aprovadas(self) -> list[str]:
        return [c["chave"] for c, cb in zip(self.candidatos, self.marcas) if cb.isChecked()]


class _SinaisDiagnostico(QObject):
    pronto = Signal(object)


class JanelaPrincipal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PokemonGO-BOT")
        self.resize(1280, 860)
        self.setMinimumSize(1060, 720)
        caminhos.preparar_primeira_execucao()
        adicionadas = completar_config()
        self.cfg = Config.carregar()
        self.bot = None
        self.disp = None
        self.sinais = SinaisQt()
        self._ultimo_quadro = None
        self._janela_stats = None
        self._janela_calib = None
        self._dialogo = None
        self._diag = _SinaisDiagnostico()
        self._diag.pronto.connect(self._diagnostico_pronto)
        self._diag_rodando = False
        self._jogo_ok = False
        self._avisos_fechados: set[str] = set()

        registro.configurar(console=False)
        registro.ligar_interface(self.sinais.log)
        self.sinais.sig_log.connect(self._log)
        self.sinais.sig_status.connect(self._status)
        self.sinais.sig_quadro.connect(self._quadro)
        self.sinais.sig_alerta.connect(self._alerta)
        self.sinais.sig_estado.connect(self._estado)
        self.sinais.sig_confirmar.connect(self._confirmar)

        self.setStyleSheet(ESTILO)
        self.form = Formulario()
        self.form.criar_principais()
        self._criar_avancado()               # cria os campos técnicos (janela separada)
        self.form.carregar(self.cfg)
        self.c_meta = self.form.w("meta_capturas_dia")
        self.c_fast = self.form.w("captura.captura_rapida")
        self.c_meta.setKeyboardTracking(False)           # só vale o número digitado por inteiro
        self.c_meta.valueChanged.connect(self._mudou_meta)

        central = QWidget()
        lc = QHBoxLayout(central)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(0)
        # coluna de opções com largura fixa: se um dia precisar rolar, a barra não aperta o conteúdo
        lateral = QFrame()
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(330)
        ll = QVBoxLayout(lateral)
        ll.setContentsMargins(0, 0, 0, 0)
        esquerda = QWidget()
        esquerda.setLayout(self._opcoes())
        rolagem = QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rolagem.setWidget(esquerda)
        ll.addWidget(rolagem)
        lc.addWidget(lateral)
        direita = QVBoxLayout()
        direita.setContentsMargins(22, 14, 18, 16)
        direita.setSpacing(18)
        direita.addLayout(self._topo())
        self.caixa_avisos = QVBoxLayout()      # avisos do ambiente: só aparecem quando há algo a fazer
        self.caixa_avisos.setSpacing(8)
        direita.addLayout(self.caixa_avisos)
        direita.addLayout(self._painel(), 1)
        lc.addLayout(direita, 1)
        self.setCentralWidget(central)

        # as opções da tela principal são salvas sozinhas
        self._timer_salvar = QTimer(self)
        self._timer_salvar.setSingleShot(True)
        self._timer_salvar.setInterval(600)
        self._timer_salvar.timeout.connect(lambda: self.salvar_config(avisar=False))
        for campo in PRINCIPAIS:
            w = self.form.w(campo.caminho)
            sinal = {"bool": "toggled", "escolha": "currentIndexChanged", "float": "valueChanged"}.get(campo.tipo)
            if sinal:
                getattr(w, sinal).connect(lambda *_: self._timer_salvar.start())
        self._ajustar_opcoes()

        self._timer_quadro = QTimer(self)
        self._timer_quadro.timeout.connect(self._pintar_quadro)
        self._timer_quadro.start(500)
        self._timer_diag = QTimer(self)        # confere de novo de tempos em tempos (só com o bot parado)
        self._timer_diag.timeout.connect(self._diagnosticar)
        self._timer_diag.start(60_000)
        self._estado("parado")
        if adicionadas:
            log.info("config.json atualizado com %d chave(s) nova(s) do exemplo.", len(adicionadas))
        self._mostrar_progresso_do_banco()
        self._avisos_iniciais()
        import os
        if os.environ.pop("POGO_AUTOINICIAR", "") == "1":     # veio do botão "Reiniciar"
            QTimer.singleShot(1500, self.iniciar)

    # ================================================================ partes da janela
    def _topo(self) -> QHBoxLayout:
        self.b_iniciar = QPushButton("Iniciar")
        self.b_iniciar.setObjectName("principal")
        self.b_pausar = QPushButton("Pausar")
        self.b_parar = QPushButton("Parar")
        self.b_reiniciar = QPushButton("Reiniciar")
        self.b_reiniciar.setToolTip("Para o bot, abre o programa de novo (com o código atualizado) e liga o bot.")
        b_stats = QPushButton("Estatísticas")
        b_avancado = QPushButton("Avançado")
        for b, acao in ((self.b_iniciar, self.iniciar), (self.b_pausar, self.pausar), (self.b_parar, self.parar),
                        (self.b_reiniciar, self.reiniciar), (b_stats, self.ver_estatisticas),
                        (b_avancado, self.abrir_avancado)):
            b.clicked.connect(acao)
            b.setMinimumHeight(34)
        self.l_estado = rotulo("Parado")
        self.l_estado.setTextFormat(Qt.TextFormat.RichText)
        linha = QHBoxLayout()
        linha.setSpacing(8)
        linha.addWidget(rotulo("PokemonGO-BOT", "marca"))
        linha.addSpacing(18)
        linha.addWidget(self.l_estado)
        linha.addStretch()
        for w in (b_stats, b_avancado):
            linha.addWidget(w)
        linha.addSpacing(16)
        for w in (self.b_reiniciar, self.b_parar, self.b_pausar, self.b_iniciar):
            linha.addWidget(w)
        return linha

    def _com_rotulo(self, caminho: str) -> QWidget:
        """Rótulo à esquerda e campo à direita, numa linha só."""
        c, w = self.form.widgets[caminho]
        caixa = QWidget()
        lay = QHBoxLayout(caixa)
        lay.setContentsMargins(0, 0, 0, 0)
        r = rotulo(c.rotulo)
        r.setBuddy(w)
        lay.addWidget(r)
        lay.addStretch()
        w.setFixedWidth(140)
        lay.addWidget(w)
        return caixa

    def _opcoes(self) -> QVBoxLayout:
        f = self.form.w
        coluna = QVBoxLayout()
        coluna.setContentsMargins(18, 16, 18, 16)
        coluna.setSpacing(22)

        quadro, lay = cartao("Meta do dia", tipo="")
        lay.addWidget(self._com_rotulo("meta_capturas_dia"))
        lay.addWidget(f("captura.captura_rapida"))
        coluna.addWidget(quadro)

        quadro, lay = cartao("Captura", tipo="")
        f("modo_captura").setFixedWidth(140)
        self._linha_modo = self._com_rotulo("modo_captura")
        self._linha_iv = self._com_rotulo("filtro_iv.minimo_porcentagem")
        # Nada aparece nem some ao trocar as opções (antes a coluna mudava de altura e ganhava
        # barra de rolagem): o que não vale para o modo atual fica apagado, e a nota explica.
        self._nota_captura = rotulo("", "nota")
        self._nota_captura.setWordWrap(True)
        self._nota_captura.setMinimumHeight(self._nota_captura.fontMetrics().lineSpacing() * 2 + 2)
        for w in (self._linha_modo, f("so_shiny_ignora_iv"), self._linha_iv, self._com_rotulo("captura.bola"),
                  self._nota_captura):
            lay.addWidget(w)
        coluna.addWidget(quadro)

        quadro, lay = cartao("O que o bot faz", tipo="")
        self.c_andar = Interruptor("Andar sozinho")
        self.c_andar.setToolTip("Andar Automático do PGSharp, sempre a 9,3 km/h. Outros modos ficam em Avançado.")
        modo = f("movimento.modo")
        self.c_andar.setChecked(modo.currentData() != "nenhum")
        self.c_andar.toggled.connect(self._mudou_andar)
        modo.currentIndexChanged.connect(self._sincronizar_andar)
        for w in (f("funcoes.capturar"), f("funcoes.pokestops"), self.c_andar, f("funcoes.limpar_bolsa"),
                  f("limpeza_caixa.ligado")):
            lay.addWidget(w)
        b_limites = QPushButton("Limites dos itens da bolsa")
        b_limites.clicked.connect(self.abrir_limites)
        lay.addSpacing(4)
        lay.addWidget(b_limites)
        coluna.addWidget(quadro)
        coluna.addStretch()
        for caminho in ("modo_captura", "filtro_iv.tipo"):
            f(caminho).currentIndexChanged.connect(self._ajustar_opcoes)
        f("so_shiny_ignora_iv").toggled.connect(self._ajustar_opcoes)
        return coluna

    def _painel(self) -> QVBoxLayout:
        coluna = QVBoxLayout()
        coluna.setSpacing(16)

        # resumo: capturas de hoje em destaque, os outros números do dia ao lado
        linha = QHBoxLayout()
        linha.setSpacing(0)
        self.l_capturas = rotulo("0", "grande")
        self.l_de = rotulo("de 1000 capturas hoje", "suave")
        bloco = QVBoxLayout()
        bloco.setSpacing(0)
        bloco.addWidget(titulo_secao("Hoje"))
        bloco.addWidget(self.l_capturas)
        bloco.addWidget(self.l_de)
        linha.addLayout(bloco)
        linha.addStretch()
        self.l_info: dict[str, QLabel] = {}
        for chave, nome in (("por_hora", "Por hora"), ("projecao", "Projeção"), ("shinies", "Shinies")):
            b = QVBoxLayout()
            b.setSpacing(2)
            self.l_info[chave] = rotulo("—", "numero")
            for w in (titulo_secao(nome), self.l_info[chave]):
                w.setAlignment(Qt.AlignmentFlag.AlignRight)
                b.addWidget(w)
            b.addStretch()
            linha.addSpacing(36)
            linha.addLayout(b)
        coluna.addLayout(linha)
        self.progresso = QProgressBar()
        self.progresso.setTextVisible(False)
        coluna.addWidget(self.progresso)

        grade = QGridLayout()
        grade.setHorizontalSpacing(12)
        grade.setVerticalSpacing(6)
        itens = [("encontros", "Encontros"), ("fugas", "Fugas"), ("pokestops", "Pokéstops"),
                 ("pokebolas", "Pokébolas"), ("modo", "Modo"), ("tela", "Tela"), ("tarefa", "Tarefa")]
        for i, (chave, nome) in enumerate(itens):
            self.l_info[chave] = rotulo("—", "valor")
            grade.addWidget(rotulo(nome, "suave"), i // 4, (i % 4) * 2)
            grade.addWidget(self.l_info[chave], i // 4, (i % 4) * 2 + 1)
            grade.setColumnStretch((i % 4) * 2 + 1, 1)
        coluna.addLayout(grade)

        baixo = QHBoxLayout()
        baixo.setSpacing(12)
        quadro, lay = cartao("Jogo")
        self.miniatura = rotulo("A imagem do jogo aparece aqui quando o bot inicia.", "imagem")
        self.miniatura.setWordWrap(True)
        self.miniatura.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.miniatura.setMinimumSize(230, 380)
        self.miniatura.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        lay.addWidget(self.miniatura, 1)
        baixo.addWidget(quadro, 2)

        quadro, lay = cartao()
        cabeca = QHBoxLayout()
        cabeca.addWidget(titulo_secao("Atividade"))
        cabeca.addStretch()
        self.b_simples, self.b_tecnico = QPushButton("Resumo"), QPushButton("Log técnico")
        grupo = QButtonGroup(self)
        for i, b in enumerate((self.b_simples, self.b_tecnico)):
            b.setObjectName("aba")
            b.setCheckable(True)
            grupo.addButton(b, i)
            cabeca.addWidget(b)
        self.b_simples.setChecked(True)
        lay.addLayout(cabeca)
        self.log_simples, self.log = QPlainTextEdit(), QPlainTextEdit()
        self.log.setFont(QFont("Consolas", 9))
        self.log.setStyleSheet("font-family: Consolas; font-size: 9pt;")
        self.log_simples.setPlaceholderText("Nada ainda. Capturas, pokéstops, descartes e avisos aparecem aqui "
                                            "quando o bot começar.")
        self.pilha_log = QStackedWidget()
        for t in (self.log_simples, self.log):
            t.setReadOnly(True)
            t.setMaximumBlockCount(3000)
            self.pilha_log.addWidget(t)
        grupo.idClicked.connect(self.pilha_log.setCurrentIndex)
        lay.addWidget(self.pilha_log, 1)
        baixo.addWidget(quadro, 3)
        coluna.addLayout(baixo, 1)
        return coluna

    def _criar_avancado(self):
        self._avancado = QDialog(self)
        self._avancado.setWindowTitle("Avançado")
        self._avancado.resize(760, 640)
        lay = QVBoxLayout(self._avancado)
        aviso = rotulo("Ajustes técnicos. No dia a dia não é preciso mexer aqui.", "suave")
        lay.addWidget(aviso)
        abas = QTabWidget()
        for nome, campos in ABAS.items():
            abas.addTab(self.form.criar_aba(campos), nome)
        lay.addWidget(abas, 1)
        linha = QHBoxLayout()
        ferramentas = QHBoxLayout()
        for texto, acao, dica in (
                ("Rotular prints", self.abrir_rotulador, "Marque os Pokémon nos prints do mapa para o detector aprender"),
                ("Treinar detector", self.treinar_detector, "Treina o detector com os prints rotulados (bot parado)"),
                ("Modo supervisor", self.abrir_supervisor, "Joga sem esta janela, em blocos de 1 h, até a meta do dia")):
            b = QPushButton(texto)
            b.setToolTip(dica)
            b.clicked.connect(acao)
            ferramentas.addWidget(b)
        ferramentas.addStretch()
        lay.addLayout(ferramentas)
        for texto, acao in (("Calibração", self.abrir_calibracao), ("Verificar ambiente", self.verificar_ambiente)):
            b = QPushButton(texto)
            b.clicked.connect(acao)
            linha.addWidget(b)
        linha.addStretch()
        cancelar, salvar = QPushButton("Cancelar"), QPushButton("Salvar")
        salvar.setObjectName("principal")
        cancelar.clicked.connect(self._avancado.reject)
        salvar.clicked.connect(lambda: self.salvar_config() and self._avancado.accept())
        linha.addWidget(cancelar)
        linha.addWidget(salvar)
        lay.addLayout(linha)

    def abrir_avancado(self):
        self.salvar_config(avisar=False)             # o Cancelar volta para o que está salvo
        self._avancado.setModal(True)
        if self._avancado.exec() != QDialog.DialogCode.Accepted:
            self.form.carregar(self.cfg)

    def abrir_limites(self):
        d = QDialog(self)
        d.setWindowTitle("Limites dos itens da bolsa")
        d.resize(460, 460)
        lay = QVBoxLayout(d)
        lay.addWidget(rotulo("Quantos de cada item guardar (o nome como aparece no jogo).", "suave"))
        tabela = TabelaLimites()
        tabela.definir(self.form.w("bolsa.limites").valor())
        lay.addWidget(tabela, 1)
        botoes = QDialogButtonBox()
        botoes.addButton("Salvar", QDialogButtonBox.ButtonRole.AcceptRole)
        botoes.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        lay.addWidget(botoes)
        botoes.rejected.connect(d.reject)

        def salvar():
            try:
                valor = tabela.valor()
            except ValueError as e:
                QMessageBox.warning(d, "Limites", str(e))
                return
            self.form.w("bolsa.limites").definir(valor)
            if self.salvar_config():
                d.accept()
        botoes.accepted.connect(salvar)
        d.exec()

    def _ajustar_opcoes(self, *_):
        """Mostra só o que faz sentido para a escolha atual."""
        f = self.form.w
        modo = f("modo_captura").currentData()
        usa_iv = modo == "filtro_iv" or (modo == "so_shiny" and not f("so_shiny_ignora_iv").isChecked())
        por_atributo = f("filtro_iv.tipo").currentData() == "atributos"
        rodando = getattr(self, "_rodando", False)
        f("so_shiny_ignora_iv").setEnabled(modo == "so_shiny" and not rodando)
        self._linha_iv.setEnabled(usa_iv and not por_atributo and not rodando)
        if modo == "capturar_tudo":
            nota = "Captura todo Pokémon. Shiny e IV alto recebem a bola e a fruta especiais."
        elif usa_iv and por_atributo:
            nota = "O IV mínimo está por atributo: ajuste em Avançado."
        elif modo == "so_shiny" and not usa_iv:
            nota = "Captura todo shiny, com qualquer IV, e foge dos outros."
        elif modo == "so_shiny":
            nota = "Captura só o shiny com o IV mínimo acima."
        else:
            nota = "Foge de quem tem IV abaixo do mínimo."
        self._nota_captura.setText(nota + (" Muda no próximo Iniciar." if rodando else ""))

    def _mudou_andar(self, ligado: bool):
        modo = self.form.w("movimento.modo")
        if ligado != (modo.currentData() != "nenhum"):
            modo.setCurrentIndex(modo.findData("andar_automatico" if ligado else "nenhum"))
            self._timer_salvar.start()

    def _sincronizar_andar(self, *_):
        self.c_andar.setChecked(self.form.w("movimento.modo").currentData() != "nenhum")

    # ================================================================ configuração
    def salvar_config(self, avisar: bool = True) -> bool:
        self._timer_salvar.stop()
        try:
            self.form.aplicar(self.cfg)
        except ValueError as e:
            QMessageBox.warning(self, "Configuração", str(e))
            return False
        self.cfg.salvar()
        if not (self.bot and self.bot.rodando):
            self.disp = None   # porta/caminhos podem ter mudado
        if avisar:
            log.info("Configuração salva.")
        return True

    def _mudou_meta(self, meta: int):
        """Meta mudada ao lado do Iniciar: salva e vale na hora, mesmo com o bot rodando."""
        self.cfg.set("meta_capturas_dia", int(meta))
        self.cfg.salvar()
        self._mostrar_progresso_do_banco()
        if self.bot and self.bot.rodando:
            self.bot.ctx.ritmo.meta = int(meta)
            log.info("Meta do dia agora é %d capturas.", meta)

    def _avisos_iniciais(self):
        self._diagnosticar()

    # ================================================================ checagem silenciosa do ambiente
    def _diagnosticar(self):
        """Confere o ambiente numa thread; a janela só mostra algo se precisar de uma ação."""
        import os
        if self._diag_rodando or (self.bot and self.bot.rodando) or os.environ.get("POGO_SEM_DIAGNOSTICO"):
            return
        self._diag_rodando = True
        checar_jogo = not self._jogo_ok

        def trabalho():
            from ..diagnostico import Resultado, diagnosticar
            try:
                r = diagnosticar(self.cfg, checar_jogo=checar_jogo)
            except Exception as e:  # noqa: BLE001
                log.debug("checagem do ambiente falhou: %s", e)
                r = Resultado([], {})
            self._diag.pronto.emit(r)

        threading.Thread(target=trabalho, name="diagnostico", daemon=True).start()

    def _diagnostico_pronto(self, r):
        self._diag_rodando = False
        if r.ajustes and not (self.bot and self.bot.rodando):
            self.salvar_config(avisar=False)
            for caminho, valor in r.ajustes.items():
                self.cfg.set(caminho, valor)
            self.cfg.salvar()
            self.form.carregar(self.cfg)
            self.disp = None
            log.debug("Ajustado sozinho: %s", ", ".join(f"{k}={v}" for k, v in r.ajustes.items()))
        self._jogo_ok = self._jogo_ok or r.jogo_ok
        self._mostrar_avisos([a for a in r.avisos if a.chave not in self._avisos_fechados])

    def _mostrar_avisos(self, avisos):
        while self.caixa_avisos.count():
            w = self.caixa_avisos.takeAt(0).widget()
            if w:
                w.deleteLater()
        for a in avisos:
            faixa = QFrame()
            faixa.setObjectName("aviso")
            faixa.setStyleSheet(f"QFrame#aviso {{ background: #2a2417; border: 1px solid {BORDA}; "
                                f"border-left: 3px solid {AMARELO}; border-radius: 4px; }}"
                                "QFrame#aviso QLabel { background: transparent; }")
            linha = QHBoxLayout(faixa)
            linha.setContentsMargins(12, 8, 8, 8)
            texto = QLabel(a.texto)
            texto.setWordWrap(True)
            linha.addWidget(texto, 1)
            if a.acao:
                b = QPushButton(a.rotulo_acao)
                b.clicked.connect(lambda _=False, acao=a.acao: self._acao_aviso(acao))
                linha.addWidget(b)
            fechar = QPushButton("Dispensar")
            fechar.setToolTip("Esconde este aviso até abrir o programa de novo")
            fechar.clicked.connect(lambda _=False, chave=a.chave, f=faixa: self._dispensar(chave, f))
            linha.addWidget(fechar)
            self.caixa_avisos.addWidget(faixa)

    def _dispensar(self, chave: str, faixa: QFrame):
        self._avisos_fechados.add(chave)
        faixa.hide()
        faixa.deleteLater()

    def _acao_aviso(self, acao: str):
        if acao == "link_mumu":
            from ..diagnostico import URL_MUMU
            QDesktopServices.openUrl(QUrl(URL_MUMU))
        elif acao == "calibrar":
            self.abrir_calibracao()

    def _mostrar_progresso_do_banco(self):
        try:
            from ..banco import Banco
            b = Banco(caminhos.ARQ_BANCO, self.cfg.get("hora_virada_dia", 0))
            d = b.dia()
            b.fechar()
            self._mostrar_capturas(d["capturas"], int(self.cfg.get("meta_capturas_dia", 1000)))
            self.l_info["shinies"].setText(str(d.get("shinies", 0)))
        except Exception:  # noqa: BLE001
            pass

    def _mostrar_capturas(self, capturas: int, meta: int):
        self.progresso.setMaximum(meta)
        self.progresso.setValue(min(capturas, meta))
        self.l_capturas.setText(str(capturas))
        self.l_de.setText(f"de {meta} capturas hoje")

    # ================================================================ controle
    def iniciar(self):
        if self.bot and self.bot.rodando:
            return
        if not self.salvar_config():
            return
        porta = self.cfg.get("adb.porta")
        if not porta:
            QMessageBox.warning(self, "Porta ADB", "Defina a porta ADB do MuMu em Avançado > Geral.")
            return
        from ..bot.maquina import Bot
        from ..dispositivo import criar_dispositivo
        if self.disp is None:
            self.disp = criar_dispositivo(self.cfg)
        from ..emulador import criar_emulador
        self.bot = Bot(self.cfg, self.disp, self.sinais, emulador=criar_emulador(self.cfg))
        self._mostrar_progresso_do_banco()
        self.bot.iniciar()

    def pausar(self):
        if not self.bot or not self.bot.rodando:
            return
        if self.bot.ctx.pausado:
            self.bot.retomar()
        else:
            self.bot.pausar()

    def parar(self):
        if self.bot and self.bot.rodando:
            log.info("Parando…")
            self.bot.parar()

    def reiniciar(self):
        """Para o bot, abre o programa de novo já ligando o bot e fecha esta janela."""
        import os
        import subprocess
        import sys
        log.info("Reiniciando o programa…")
        if self.bot and self.bot.rodando:
            self.bot.parar(esperar=10)
        env = dict(os.environ, POGO_AUTOINICIAR="1")
        subprocess.Popen(caminhos.comando("src"), cwd=str(caminhos.RAIZ), env=env)
        self.bot = None
        QApplication.instance().quit()

    def closeEvent(self, e):
        if self._timer_salvar.isActive():
            self.salvar_config(avisar=False)
        if self.bot and self.bot.rodando:
            if QMessageBox.question(self, "Sair", "O bot está rodando. Parar e sair?") != \
                    QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.bot.parar(esperar=10)
        e.accept()

    # ================================================================ sinais do bot
    def _log(self, linha: str, nivel: int):
        cor = {logging.WARNING: AMARELO, logging.ERROR: VERMELHO, logging.CRITICAL: VERMELHO}.get(nivel)
        if cor:
            self.log.appendHtml(f'<span style="color:{cor}">{linha.replace("<", "&lt;")}</span>')
        else:
            self.log.appendPlainText(linha)
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        simples = resumir(linha, nivel)
        if simples:
            self.log_simples.appendPlainText(simples)
            self.log_simples.moveCursor(QTextCursor.MoveOperation.End)

    def _estado(self, estado: str):
        rotulos = {"rodando": "Rodando", "pausado": "Pausado", "parado": "Parado"}
        observar = self.cfg.get("somente_observar", True)
        txt = rotulos.get(estado, estado)
        if estado == "rodando" and observar:
            txt += " (somente observar)"
        cor = {"rodando": VERDE, "pausado": AMARELO}.get(estado, SUAVE)
        self.l_estado.setText(f'<span style="color:{cor}; font-weight:600">{txt}</span>')
        rodando = self._rodando = estado in ("rodando", "pausado")
        self.b_iniciar.setVisible(not rodando)
        self.b_pausar.setVisible(rodando)
        self.b_parar.setVisible(rodando)
        self.b_iniciar.setEnabled(not rodando)
        self.form.w("modo_captura").setEnabled(not rodando)       # o filtro vale no próximo Iniciar
        self._ajustar_opcoes()
        self.c_fast.setEnabled(not rodando)
        self.b_pausar.setEnabled(rodando)
        self.b_parar.setEnabled(rodando)
        self.b_pausar.setText("Retomar" if estado == "pausado" else "Pausar")

    def _status(self, d: dict):
        self._mostrar_capturas(int(d.get("capturas", 0)), int(d.get("meta", 1000)))
        self.l_info["por_hora"].setText(str(d.get("por_hora", "—")))
        self.l_info["encontros"].setText(f"{d.get('encontros', 0)} / {d.get('teto', 0)}")
        self.l_info["fugas"].setText(f"{d.get('fugas', 0)} (+{d.get('fugas_filtro', 0)} filtro)")
        self.l_info["shinies"].setText(str(d.get("shinies", 0)))
        self.l_info["pokestops"].setText(str(d.get("pokestops", 0)))
        pb = d.get("pokebolas")
        self.l_info["pokebolas"].setText(("—" if pb is None else str(pb)) + (" (sem bolas)" if d.get("sem_bolas") else ""))
        modo = d.get("modo", "")
        self.l_info["modo"].setText(NOMES_MODOS.get(modo, modo) + (f" {d.get('filtro')}" if modo == "filtro_iv" else ""))
        self.l_info["projecao"].setText(f"{d.get('projecao', 0)}" + (" (atrasado)" if d.get("atrasado") else ""))
        self.l_info["tela"].setText(str(d.get("tela") or "desconhecida").replace("_", " "))
        self.l_info["tarefa"].setText(str(d.get("tarefa") or "—").replace("_", " "))

    def _quadro(self, q, acoes):
        self._ultimo_quadro = (q, acoes)

    def _pintar_quadro(self):
        if not self._ultimo_quadro:
            return
        q, acoes = self._ultimo_quadro
        self._ultimo_quadro = None
        agora = time.time()
        recentes = [a for a in acoes if agora - a.ts < 3]
        rotulo = f"{q.tela or 'DESCONHECIDA'} ({q.rec.score:.2f})"
        img = anotar(q.img, rotulo, recentes, self.cfg.get("somente_observar", True))
        pix = bgr_para_pixmap(img)
        self.miniatura.setPixmap(pix.scaled(self.miniatura.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))

    def _alerta(self, titulo: str, texto: str):
        caixa = QMessageBox(QMessageBox.Icon.Warning, titulo, texto, parent=self)
        caixa.setModal(False)
        caixa.show()
        QApplication.alert(self)

    def _confirmar(self, candidatos: list):
        if not self.bot:
            return
        if self._dialogo:
            self._dialogo.close()
        self._dialogo = DialogoConfirmacao(candidatos, self)
        QApplication.alert(self)
        bot = self.bot

        def fim(resultado):
            if resultado == QDialog.DialogCode.Accepted and self._dialogo.aprovadas():
                bot.caixa.aprovar(bot.ctx, self._dialogo.aprovadas())
            else:
                bot.caixa.recusar(bot.ctx)
        self._dialogo.finished.connect(fim)
        self._dialogo.show()

    # ================================================================ outras janelas
    def ver_estatisticas(self):
        from .estatisticas import JanelaEstatisticas
        if self._janela_stats is None:
            self._janela_stats = JanelaEstatisticas()
        self._janela_stats.show()
        self._janela_stats.raise_()
        self._janela_stats.atualizar()

    def abrir_calibracao(self):
        from .calibrador import Calibrador
        captura = None
        porta = self.cfg.get("adb.porta")
        if porta:
            from ..dispositivo import criar_dispositivo
            if self.disp is None:
                self.disp = criar_dispositivo(self.cfg)
            captura = self.disp.print
        self._janela_calib = Calibrador(capturar_print=captura)
        self._janela_calib.show()

    # ================================================================ ferramentas (antes eram .bat)
    def _abrir_ferramenta(self, opcao: str, modulo: str, args: tuple = (), console: bool = False):
        if caminhos.CONGELADO:
            cmd = [sys.executable, opcao]            # o .exe abre o próprio console quando precisa
            flags = 0
        else:
            cmd = caminhos.comando(modulo, *args)
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if console else 0
        subprocess.Popen(cmd, cwd=str(caminhos.RAIZ), creationflags=flags)

    def abrir_rotulador(self):
        self._abrir_ferramenta("--rotular", "src.gui.rotulador")

    def treinar_detector(self):
        if self.bot and self.bot.rodando:
            QMessageBox.information(self, "Treinar detector", "Pare o bot antes de treinar.")
            return
        if QMessageBox.question(self, "Treinar detector",
                                "O treino usa bastante o processador por 30 a 60 minutos e abre uma janela "
                                "de texto com o andamento. Não inicie o bot enquanto treina. Continuar?") \
                != QMessageBox.StandardButton.Yes:
            return
        self._abrir_ferramenta("--treinar", "src.visao.detector_yolo", ("treinar",), console=True)

    def abrir_supervisor(self):
        if self.bot and self.bot.rodando:
            QMessageBox.information(self, "Modo supervisor", "Pare o bot desta janela antes de usar o supervisor.")
            return
        if QMessageBox.question(self, "Modo supervisor",
                                "O supervisor joga DE VERDADE (sem 'Somente observar'), sem esta janela: blocos de "
                                "1 h, reinicia se cair e para na meta do dia ou às 23:30. Para parar, feche a janela "
                                "de texto dele.\n\nEsta janela será fechada para não haver dois bots. Continuar?") \
                != QMessageBox.StandardButton.Yes:
            return
        self._abrir_ferramenta("--supervisor", "src.rodar", console=True)
        self.close()

    def verificar_ambiente(self):
        try:
            cmd = ([sys.executable, "--verificar"] if caminhos.CONGELADO
                   else [sys.executable, str(caminhos.RAIZ / "verificar_ambiente.py")])
            r = subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                               text=True, encoding="utf-8", errors="replace", timeout=180, cwd=caminhos.RAIZ)
            saida = r.stdout + r.stderr
        except Exception as e:  # noqa: BLE001
            saida = f"Falhou: {e}"
        d = QDialog(self)
        d.setWindowTitle("Verificação do ambiente")
        d.resize(1000, 600)
        t = QPlainTextEdit(saida)
        t.setReadOnly(True)
        t.setFont(QFont("Consolas", 9))
        QVBoxLayout(d).addWidget(t)
        d.show()


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("PokemonGO-BOT")
    w = JanelaPrincipal()
    w.show()
    sys.exit(app.exec())
