"""Painel de estatísticas (janela separada)."""
from __future__ import annotations

from PySide6.QtCharts import QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView, QValueAxis
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import caminhos
from ..banco import Banco

CAMPOS_DIA = [
    ("capturas", "Capturas"), ("encontros", "Encontros"), ("fugas", "Fugas"),
    ("fugas_filtro", "Fugas pelo filtro"), ("shinies", "Shinies"), ("pokestops", "Pokéstops girados"),
    ("transferidos", "Transferidos"), ("ovos_chocados", "Ovos chocados"), ("melhor_iv", "Melhor IV"),
    ("pokebolas", "Pokébolas restantes"), ("tempo", "Tempo rodando"), ("por_hora", "Capturas por hora"),
    ("presentes_abertos", "Presentes abertos"), ("presentes_enviados", "Presentes enviados"),
    ("itens_descartados", "Itens descartados"), ("alimentacoes", "Alimentações do companheiro"),
]


def formatar_tempo(seg: float) -> str:
    seg = int(seg or 0)
    return f"{seg // 3600}h{(seg % 3600) // 60:02d}m"


def capturas_por_hora(d: dict) -> float:
    horas = (d.get("segundos_rodando") or 0) / 3600
    return d["capturas"] / horas if horas > 0.01 else 0.0


class JanelaEstatisticas(QWidget):
    def __init__(self, banco: Banco | None = None):
        super().__init__()
        self.setWindowTitle("PokemonGO-BOT — Estatísticas")
        self.resize(1000, 720)
        self.banco = banco or Banco(caminhos.ARQ_BANCO)

        self.valores: dict[str, QLabel] = {}
        grade = QGridLayout()
        for i, (chave, rotulo) in enumerate(CAMPOS_DIA):
            l = QLabel("—")
            l.setStyleSheet("font-size: 18px; font-weight: bold;")
            grade.addWidget(QLabel(rotulo), (i // 4) * 2, i % 4)
            grade.addWidget(l, (i // 4) * 2 + 1, i % 4)
            self.valores[chave] = l
        caixa_dia = QGroupBox("Hoje")
        caixa_dia.setLayout(grade)

        self.grafico = QChartView()
        self.grafico.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.grafico.setMinimumHeight(260)

        self.tab_hist = self._tabela(["Dia", "Capturas", "Encontros", "Fugas", "Shinies", "Pokéstops",
                                      "Transferidos", "Ovos", "Melhor IV", "Tempo", "Capt./hora"])
        self.tab_shiny = self._tabela(["Quando", "Espécie", "IV"])
        self.tab_iv100 = self._tabela(["Quando", "Espécie", "IV", "Shiny"])
        abas = QTabWidget()
        abas.addTab(self.tab_hist, "Histórico por dia")
        abas.addTab(self.tab_shiny, "Shinies")
        abas.addTab(self.tab_iv100, "IV 100%")

        b_atualizar = QPushButton("Atualizar")
        b_atualizar.clicked.connect(self.atualizar)
        b_csv = QPushButton("Exportar CSV…")
        b_csv.clicked.connect(self._exportar)
        botoes = QHBoxLayout()
        botoes.addStretch()
        botoes.addWidget(b_atualizar)
        botoes.addWidget(b_csv)

        lay = QVBoxLayout(self)
        lay.addWidget(caixa_dia)
        lay.addWidget(self.grafico)
        lay.addWidget(abas, 1)
        lay.addLayout(botoes)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.atualizar)
        self._timer.start(5000)
        self.atualizar()

    @staticmethod
    def _tabela(colunas: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(colunas))
        t.setHorizontalHeaderLabels(colunas)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        return t

    @staticmethod
    def _preencher(t: QTableWidget, linhas: list[list]) -> None:
        t.setRowCount(len(linhas))
        for i, linha in enumerate(linhas):
            for j, v in enumerate(linha):
                item = QTableWidgetItem("" if v is None else str(v))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setItem(i, j, item)

    def atualizar(self) -> None:
        d = self.banco.dia()
        for chave, l in self.valores.items():
            if chave == "tempo":
                l.setText(formatar_tempo(d.get("segundos_rodando")))
            elif chave == "por_hora":
                l.setText(f"{capturas_por_hora(d):.0f}")
            elif chave == "melhor_iv":
                l.setText(f"{d['melhor_iv']:.1f}%" if d.get("melhor_iv") is not None else "—")
            elif chave == "pokebolas":
                l.setText(str(d["pokebolas"]) if d.get("pokebolas") is not None else "—")
            else:
                l.setText(str(d.get(chave, 0)))

        hist = self.banco.historico(365)
        self._preencher(self.tab_hist, [
            [h["data"], h["capturas"], h["encontros"], h["fugas"], h["shinies"], h["pokestops"],
             h["transferidos"], h["ovos_chocados"],
             f"{h['melhor_iv']:.1f}%" if h["melhor_iv"] is not None else "",
             formatar_tempo(h["segundos_rodando"]), f"{capturas_por_hora(h):.0f}"] for h in hist])
        self._preencher(self.tab_shiny, [[s["ts"], s["especie"] or "?",
                                          f"{s['iv']:.1f}%" if s["iv"] is not None else "?"]
                                         for s in self.banco.shinies()])
        self._preencher(self.tab_iv100, [[s["ts"], s["especie"] or "?", "100%", "sim" if s["shiny"] else ""]
                                         for s in self.banco.iv100()])
        self._grafico(list(reversed(hist[:30])))

    def _grafico(self, dias: list[dict]) -> None:
        serie = QBarSeries()
        conj = QBarSet("Capturas")
        conj.append([float(d["capturas"]) for d in dias] or [0.0])
        serie.append(conj)
        chart = QChart()
        chart.addSeries(serie)
        chart.setTitle("Capturas por dia (últimos 30 dias)")
        chart.legend().hide()
        eixo_x = QBarCategoryAxis()
        eixo_x.append([d["data"][5:] for d in dias] or ["—"])
        chart.addAxis(eixo_x, Qt.AlignmentFlag.AlignBottom)
        serie.attachAxis(eixo_x)
        eixo_y = QValueAxis()
        eixo_y.setRange(0, max([d["capturas"] for d in dias] + [10]) * 1.1)
        eixo_y.setLabelFormat("%d")
        chart.addAxis(eixo_y, Qt.AlignmentFlag.AlignLeft)
        serie.attachAxis(eixo_y)
        self.grafico.setChart(chart)

    def _exportar(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, "Exportar CSV para…", str(caminhos.PASTA_DADOS))
        if not pasta:
            return
        arquivos = self.banco.exportar_csv(pasta)
        QMessageBox.information(self, "Exportado", "Arquivos gerados:\n" + "\n".join(str(a) for a in arquivos))
