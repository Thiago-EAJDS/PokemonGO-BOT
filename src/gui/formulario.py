"""Formulário de configuração gerado a partir de uma lista de campos."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget, QHBoxLayout)

from ..config import Config
from .tema import Interruptor

BOLAS = ["pokebola", "grande_bola", "ultra_bola"]
FRUTAS = ["fruta_frambo", "fruta_nanab", "fruta_pinap", "fruta_frambo_dourada", "fruta_pinap_prateada"]


@dataclass
class Campo:
    caminho: str
    rotulo: str
    tipo: str = "int"          # int, float, bool, escolha, texto, senha, lista, opcional_int,
    #                            opcional_float, tabela, titulo
    opcoes: tuple = ()
    minimo: float = 0
    maximo: float = 1_000_000
    dica: str = ""
    nomes: dict | None = None  # escolha: valor -> texto mostrado


def T(rotulo):  # título de seção
    return Campo("", rotulo, "titulo")


NOMES_BOLAS = {"pokebola": "Poké Bola", "grande_bola": "Grande Bola", "ultra_bola": "Ultra Bola"}
NOMES_FRUTAS = {"fruta_frambo": "Frambo", "fruta_nanab": "Nanab", "fruta_pinap": "Pinap",
                "fruta_frambo_dourada": "Frambo Dourada", "fruta_pinap_prateada": "Pinap Prateada"}
NOMES_MODOS = {"capturar_tudo": "Todos os Pokémon", "filtro_iv": "Só acima de um IV", "so_shiny": "Só shiny"}

# opções da tela principal (o resto fica em Avançado)
PRINCIPAIS: list[Campo] = [
    Campo("meta_capturas_dia", "Meta de capturas do dia", "int", minimo=1, maximo=100_000,
          dica="Pode mudar com o bot rodando: vale na hora."),
    Campo("captura.captura_rapida", "Fast catch (experimental)", "bool",
          dica="Joga a bola e sai do encontro na hora. Ainda em teste. Só muda com o bot parado."),
    Campo("modo_captura", "O que capturar", "escolha", tuple(NOMES_MODOS), nomes=NOMES_MODOS,
          dica="Vale a partir do próximo Iniciar."),
    Campo("filtro_iv.minimo_porcentagem", "IV mínimo (%)", "float", maximo=100),
    Campo("so_shiny_ignora_iv", "Shiny com qualquer IV", "bool",
          dica="Ligado: pega todo shiny. Desligado: só o shiny com o IV mínimo acima."),
    Campo("captura.bola", "Bola comum", "escolha", tuple(BOLAS), nomes=NOMES_BOLAS),
    Campo("funcoes.capturar", "Capturar Pokémon", "bool"),
    Campo("funcoes.pokestops", "Girar pokéstops", "bool"),
    Campo("funcoes.limpar_bolsa", "Limpar bolsa", "bool"),
    Campo("limpeza_caixa.ligado", "Transferir Pokémon", "bool",
          dica="Só com o filtro aprovado: nunca shiny, lendário, favorito nem os outros protegidos."),
    Campo("bolsa.limites", "Limites dos itens", "tabela"),
]

ABAS: dict[str, list[Campo]] = {
    "Geral": [
        T("Modo"),
        Campo("somente_observar", "Somente observar (não toca em nada)", "bool",
              dica="Reconhece e registra o que faria, sem enviar toques. Use para validar a calibração. "
                   "Vale a partir do próximo Iniciar."),
        T("Limites do dia"),
        Campo("teto_encontros_dia", "Teto de encontros", "int", minimo=1),
        Campo("hora_virada_dia", "Hora em que o dia vira (0–23)", "int", maximo=23),
        Campo("fechar_jogo_ao_terminar", "Fechar o jogo ao bater a meta", "bool"),
        T("Emulador"),
        Campo("adb.porta", "Porta ADB do MuMu", "opcional_int", maximo=65535,
              dica="MuMu > Configurações > Outros (ou o ícone ADB no Multi-instância)."),
        Campo("adb.host", "Host ADB", "texto"),
        Campo("jogo.pacote", "Pacote do jogo", "texto"),
        Campo("jogo.segundos_para_abrir", "Segundos para o jogo abrir", "int", minimo=10),
        Campo("mumu.recuperar_automatico", "Se o MuMu cair, reabrir sozinho", "bool",
              dica="Espera o MuMu voltar (ou abre/reinicia pelo MuMuManager), reconecta e reabre o jogo."),
        Campo("mumu.segundos_para_iniciar", "Tempo máximo para o MuMu voltar (s)", "int", minimo=30),
        Campo("mumu.max_recuperacoes_hora", "Máximo de recuperações por hora", "int", minimo=1, maximo=20,
              dica="Passou disso, o bot para e avisa."),
    ],
    "Captura": [
        T("Filtro de IV (modo filtro_iv)"),
        Campo("filtro_iv.tipo", "Tipo de filtro", "escolha", ("porcentagem", "atributos")),
        Campo("filtro_iv.minimo_atributos.ataque", "Ataque mínimo", "int", maximo=15),
        Campo("filtro_iv.minimo_atributos.defesa", "Defesa mínima", "int", maximo=15),
        Campo("filtro_iv.minimo_atributos.ps", "PS mínimo", "int", maximo=15),
        Campo("filtro_iv.relaxar_automatico", "Baixar o filtro se a meta não fechar", "bool"),
        Campo("filtro_iv.passo_relaxar_porcentagem", "Passo de redução (%)", "float", minimo=1, maximo=50),
        Campo("filtro_iv.passo_relaxar_atributo", "Passo de redução (atributo)", "int", minimo=1, maximo=15),
        Campo("filtro_iv.encontros_entre_ajustes", "Encontros entre ajustes", "int", minimo=10),
        T("Shiny e IV alto (bola e fruta especiais)"),
        Campo("captura.iv_alto_porcentagem", "IV alto a partir de (%)", "float", minimo=1, maximo=100),
        Campo("captura.bola_shiny", "Bola especial", "escolha", tuple(BOLAS), nomes=NOMES_BOLAS),
        Campo("captura.fruta", "Fruta especial", "escolha", tuple(FRUTAS), nomes=NOMES_FRUTAS),
        Campo("captura.max_arremessos", "Máximo de arremessos por encontro", "int", minimo=1, maximo=50),
        Campo("captura.pokebolas_para_parar_captura", "Parar de capturar com até N bolas", "int"),
        Campo("captura.pokebolas_minimas_retomar", "Voltar a capturar com N bolas", "int"),
        T("Arremesso"),
        Campo("captura.forca_arremesso", "Força (0–1)", "float", maximo=1),
        Campo("captura.duracao_arremesso_ms", "Duração do arrasto (ms)", "int", minimo=50, maximo=2000),
        Campo("captura.espera_pos_arremesso_s", "Espera após arremesso (s)", "float", minimo=1, maximo=30),
        T("Busca no mapa"),
        Campo("captura.pontos_busca_raio", "Raio dos toques ao redor do avatar (px)", "int", minimo=20, maximo=1000),
        Campo("captura.pontos_busca_quantidade", "Pontos por anel", "int", minimo=4, maximo=48),
    ],
    "Pokéstops e movimento": [
        Campo("pokestops.intervalo_minimo_s", "Intervalo mínimo entre pokéstops (s)", "float"),
        Campo("pokestops.checar_bolsa_a_cada_giros", "Sem bolas: conferir bolsa a cada N giros", "int", minimo=1),
        Campo("pokestops.area_minima_px", "Tamanho mínimo da mancha de cor (px)", "int", minimo=10),
        T("Movimento (recursos do PGSharp; o bot não mexe no GPS)"),
        Campo("movimento.modo", "Modo", "escolha", ("nenhum", "andar_automatico", "toque", "joystick"),
              dica="andar_automatico: liga o Andar Automático do PGSharp (Loop) e religa se parar. "
                   "toque: toca no mapa perto do avatar. joystick: arrasta o joystick do PGSharp."),
        Campo("movimento.a_cada_s", "Mover / conferir a cada (s)", "float", minimo=1),
        Campo("movimento.andar_auto_reserva", "Andar automático: modo reserva", "escolha",
              ("toque", "joystick", "nenhum"),
              dica="Usado se o andar automático não estiver calibrado ou falhar 3 vezes seguidas (por 10 min)."),
        Campo("movimento.andar_auto_paradas", "Andar automático: nº de pokéstops (vazio = o do PGSharp)",
              "opcional_int", minimo=1, maximo=97),
        Campo("movimento.andar_auto_limiar_azul", "Andar automático: sensibilidade do ícone azul", "float",
              minimo=0.01, maximo=2,
              dica="Pixels azuis mínimos, em proporção ao tamanho do texto, para considerar ligado."),
        Campo("movimento.raio_toque", "Toque: distância do avatar (px)", "int", minimo=30, maximo=800),
        Campo("movimento.duracao_ms", "Duração de cada movimento (ms)", "int", minimo=200, maximo=20000),
        Campo("movimento.trocar_direcao_a_cada_s", "Trocar de direção a cada (s)", "float", minimo=5),
        Campo("movimento.raio_joystick", "Raio do joystick (px)", "int", minimo=10, maximo=400),
    ],
    "Caixa": [
        Campo("limpeza_caixa.modo_confirmacao", "Modo de confirmação (mostra a lista e espera meu OK)", "bool"),
        T("Corte (transfere IV igual ou inferior)"),
        Campo("limpeza_caixa.tipo_corte", "Tipo de corte", "escolha", ("porcentagem", "atributos")),
        Campo("limpeza_caixa.iv_corte_porcentagem", "Corte de IV (%) — vazio = não transfere", "opcional_float",
              maximo=100),
        Campo("limpeza_caixa.iv_corte_atributos.ataque", "Corte de ataque (vazio = ignora)", "opcional_int",
              maximo=15),
        Campo("limpeza_caixa.iv_corte_atributos.defesa", "Corte de defesa (vazio = ignora)", "opcional_int",
              maximo=15),
        Campo("limpeza_caixa.iv_corte_atributos.ps", "Corte de PS (vazio = ignora)", "opcional_int", maximo=15),
        Campo("limpeza_caixa.combinacao_atributos", "Atributos: transferir se", "escolha", ("todos", "qualquer"),
              dica="todos = todos os atributos no corte ou abaixo; qualquer = basta um."),
        Campo("limpeza_caixa.especies_protegidas", "Espécies protegidas (separe por vírgula)", "lista"),
        T("Quando limpar"),
        Campo("limpeza_caixa.a_cada_n_capturas", "A cada N capturas", "int"),
        Campo("limpeza_caixa.checar_contagem_a_cada_capturas", "Conferir contador da caixa a cada N capturas",
              "int"),
        Campo("limpeza_caixa.margem_caixa_cheia", "Considerar cheia quando faltarem N vagas", "int"),
        T("Como ler"),
        Campo("limpeza_caixa.fonte_iv", "Fonte do IV", "escolha", ("avaliacao", "pgsharp"),
              dica="avaliacao = barras da avaliação do jogo; pgsharp = texto do PGSharp na página do Pokémon."),
        Campo("limpeza_caixa.usar_busca_do_jogo", "Usar busca do jogo por estrelas para pré-filtrar", "bool"),
        Campo("limpeza_caixa.busca_extra", "Termos extras de busca (ASCII, ex.: &!shiny)", "texto"),
        Campo("limpeza_caixa.max_por_rodada", "Máximo de Pokémon por rodada", "int", minimo=1),
        Campo("limpeza_caixa.caixa_linhas_visiveis", "Linhas visíveis na grade", "int", minimo=1, maximo=10),
        Campo("limpeza_caixa.saturacao_barra", "Saturação mínima da barra preenchida", "int", maximo=255),
    ],
    "Bolsa": [
        Campo("bolsa.a_cada_minutos", "A cada (min)", "float", minimo=1),
        Campo("bolsa.ajuste_y_lixeira", "Ajuste vertical da lixeira (px)", "int", minimo=-200, maximo=200),
    ],
    "Avisos e tempos": [
        T("Avisos"),
        Campo("notificacoes.som", "Tocar som no PC", "bool"),
        Campo("notificacoes.avisar_shiny", "Avisar shiny capturado (com o IV)", "bool"),
        Campo("notificacoes.avisar_iv_100", "Avisar IV 100% capturado", "bool"),
        Campo("notificacoes.avisar_meta", "Avisar meta batida, com o resumo do dia", "bool"),
        Campo("notificacoes.telegram_token", "Telegram: token do bot", "senha"),
        Campo("notificacoes.telegram_chat_id", "Telegram: chat id", "texto"),
        Campo("notificacoes.discord_webhook", "Discord: webhook", "senha"),
        T("Tempos"),
        Campo("tempos.intervalo_print_s", "Intervalo entre prints (s)", "float", minimo=0.1, maximo=10),
        Campo("tempos.tela_desconhecida_max_s", "Parar após tela desconhecida por (s)", "float", minimo=30),
        Campo("tempos.tela_desconhecida_recuperar_s", "Tentar recuperar a cada (s)", "float", minimo=2),
        Campo("tempos.print_parado_reiniciar_s", "Reiniciar se a tela congelar por (s) — 0 desliga", "float"),
        Campo("tempos.sem_progresso_min", "Vigia: reiniciar o jogo após (min) sem progresso — 0 desliga",
              "float"),
        Campo("tempos.timeout_padrao_s", "Tempo máximo numa tela (s)", "float", minimo=5),
    ],
}


class TabelaLimites(QWidget):
    def __init__(self):
        super().__init__()
        self.tab = QTableWidget(0, 2)
        self.tab.setHorizontalHeaderLabels(["Item", "Manter no máximo"])
        self.tab.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tab.setMinimumHeight(220)
        mais = QPushButton("+ item")
        mais.clicked.connect(lambda: self.adicionar("", 0))
        menos = QPushButton("− remover selecionado")
        menos.clicked.connect(lambda: self.tab.removeRow(self.tab.currentRow()))
        b = QHBoxLayout()
        b.addWidget(mais)
        b.addWidget(menos)
        b.addStretch()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tab)
        lay.addLayout(b)

    def adicionar(self, nome: str, qtd: int):
        r = self.tab.rowCount()
        self.tab.insertRow(r)
        self.tab.setItem(r, 0, QTableWidgetItem(nome))
        self.tab.setItem(r, 1, QTableWidgetItem(str(qtd)))

    def definir(self, valor: dict):
        self.tab.setRowCount(0)
        for n, q in (valor or {}).items():
            self.adicionar(n, q)

    def valor(self) -> dict:
        out = {}
        for r in range(self.tab.rowCount()):
            n = (self.tab.item(r, 0).text() if self.tab.item(r, 0) else "").strip()
            q = (self.tab.item(r, 1).text() if self.tab.item(r, 1) else "").strip()
            if n:
                try:
                    out[n] = max(0, int(q))
                except ValueError:
                    raise ValueError(f"Quantidade inválida para '{n}': {q!r}")
        return out


class Formulario:
    """Cria as abas e sincroniza widgets <-> Config."""

    def __init__(self):
        self.widgets: dict[str, tuple[Campo, Any]] = {}

    def criar_aba(self, campos: list[Campo]) -> QWidget:
        conteudo = QWidget()
        form = QFormLayout(conteudo)
        for c in campos:
            if c.tipo == "titulo":
                l = QLabel(f"<b>{c.rotulo}</b>")
                form.addRow(l)
                continue
            w = Interruptor(c.rotulo) if c.tipo == "bool" else self._widget(c)
            if c.dica:
                w.setToolTip(c.dica)
            if c.tipo == "bool":
                form.addRow(w)
            else:
                form.addRow(c.rotulo, w)
            self.widgets[c.caminho] = (c, w)
        rolagem = QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setWidget(conteudo)
        return rolagem

    def criar_principais(self) -> None:
        """Cria os campos da tela principal (a janela decide onde cada um fica)."""
        for c in PRINCIPAIS:
            w = Interruptor(c.rotulo) if c.tipo == "bool" else self._widget(c)
            if c.tipo == "float":
                w.setDecimals(0)
            w.setToolTip(c.dica)
            w.setAccessibleName(c.rotulo)
            self.widgets[c.caminho] = (c, w)

    def w(self, caminho: str):
        return self.widgets[caminho][1]

    @staticmethod
    def _widget(c: Campo):
        if c.tipo == "bool":
            return QCheckBox(c.rotulo)
        if c.tipo == "int":
            w = QSpinBox()
            w.setRange(int(c.minimo), int(c.maximo))
            return w
        if c.tipo == "float":
            w = QDoubleSpinBox()
            w.setRange(c.minimo, c.maximo)
            w.setDecimals(2)
            return w
        if c.tipo == "escolha":
            w = QComboBox()
            for o in c.opcoes:
                w.addItem((c.nomes or {}).get(o, o), o)
            return w
        if c.tipo == "senha":
            w = QLineEdit()
            w.setEchoMode(QLineEdit.EchoMode.Password)
            return w
        if c.tipo == "tabela":
            return TabelaLimites()
        w = QLineEdit()
        if c.tipo.startswith("opcional"):
            w.setPlaceholderText("vazio = não definido")
        return w

    def carregar(self, cfg: Config) -> None:
        for caminho, (c, w) in self.widgets.items():
            v = cfg.get(caminho)
            if c.tipo == "bool":
                w.setChecked(bool(v))
            elif c.tipo == "int":
                w.setValue(int(v or 0))
            elif c.tipo == "float":
                w.setValue(float(v or 0))
            elif c.tipo == "escolha":
                i = w.findData(str(v))
                w.setCurrentIndex(max(0, i))
            elif c.tipo == "lista":
                w.setText(", ".join(v or []))
            elif c.tipo == "tabela":
                w.definir(v or {})
            elif c.tipo.startswith("opcional"):
                w.setText("" if v is None else str(v))
            else:
                w.setText("" if v is None else str(v))

    def aplicar(self, cfg: Config) -> None:
        """Valida tudo antes de gravar qualquer coisa (ValueError com o campo)."""
        novos: dict[str, Any] = {}
        for caminho, (c, w) in self.widgets.items():
            if c.tipo == "bool":
                novos[caminho] = w.isChecked()
            elif c.tipo in ("int", "float"):
                novos[caminho] = w.value()
            elif c.tipo == "escolha":
                novos[caminho] = w.currentData()
            elif c.tipo == "lista":
                novos[caminho] = [s.strip() for s in w.text().split(",") if s.strip()]
            elif c.tipo == "tabela":
                novos[caminho] = w.valor()
            elif c.tipo.startswith("opcional"):
                txt = w.text().strip().replace(",", ".")
                if not txt:
                    novos[caminho] = None
                else:
                    try:
                        num = float(txt) if c.tipo == "opcional_float" else int(txt)
                    except ValueError:
                        raise ValueError(f"'{c.rotulo}': valor inválido {txt!r}")
                    if not (c.minimo <= num <= c.maximo):
                        raise ValueError(f"'{c.rotulo}': use um valor entre {c.minimo:g} e {c.maximo:g}")
                    novos[caminho] = num
            else:
                novos[caminho] = w.text().strip()
        for caminho, v in novos.items():
            cfg.set(caminho, v)
