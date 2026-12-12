"""Aparência da janela: cores, estilo e peças visuais.

Direção (25/11): ferramenta de monitoramento, não painel de marketing. Grafite neutro com leve tom
esverdeado, um só destaque (verde-azulado, a cor de "capturado"), sem emojis, sem cartões com borda
em tudo: as seções se separam por espaço e por um título pequeno em maiúsculas. Números em fonte
monoespaçada para alinhar. Contraste do texto: TEXTO 13:1 e SUAVE 6:1 sobre FUNDO."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QFrame, QLabel, QSizePolicy, QVBoxLayout

# ---------------------------------------------------------------- tokens
FUNDO = "#16181a"          # área principal
LATERAL = "#1c1f22"        # coluna de opções e painéis
CAMPO = "#262a2e"          # campos e botões
BORDA = "#34393f"
TEXTO = "#e4e6e8"
SUAVE = "#99a1a9"
APAGADO = "#5d656d"
DESTAQUE = "#2b8a74"       # botão principal, seleção, barra de progresso (branco sobre ele: 4,6:1)
DESTAQUE_CLARO = "#4fc3a1"
VERDE, AMARELO, VERMELHO = "#4fc3a1", "#d8a84a", "#e57373"
MONO = "Cascadia Mono, Consolas, monospace"

ESTILO = f"""
QWidget {{ background: {FUNDO}; color: {TEXTO}; font-family: "Segoe UI"; font-size: 10pt; }}
QToolTip {{ background: {CAMPO}; color: {TEXTO}; border: 1px solid {BORDA}; padding: 4px; }}
QFrame#lateral {{ background: {LATERAL}; border-right: 1px solid {BORDA}; }}
QFrame#lateral QWidget, QFrame#painel QWidget {{ background: transparent; }}
QFrame#painel {{ background: {LATERAL}; border-radius: 4px; }}
QFrame#linha_h {{ background: {BORDA}; max-height: 1px; min-height: 1px; border: none; }}
QLabel#secao {{ color: {SUAVE}; font-size: 8pt; font-weight: 600; }}
QLabel#suave {{ color: {SUAVE}; }}
QLabel#nota {{ color: {SUAVE}; font-size: 9pt; }}
QLabel#marca {{ font-size: 11pt; font-weight: 600; }}
QLabel#grande {{ font-family: {MONO}; font-size: 30pt; font-weight: 600; }}
QLabel#numero {{ font-family: {MONO}; font-size: 13pt; }}
QLabel#valor {{ font-family: {MONO}; }}
QLabel#imagem {{ background: #0f1112; border-radius: 4px; color: {SUAVE}; }}
QPushButton {{ background: {CAMPO}; border: 1px solid {BORDA}; border-radius: 4px; padding: 6px 14px; }}
QPushButton:hover {{ background: #2f3439; }}
QPushButton:focus {{ border: 1px solid {DESTAQUE_CLARO}; }}
QPushButton:disabled {{ color: {APAGADO}; background: {LATERAL}; }}
QPushButton#principal {{ background: {DESTAQUE}; border: 1px solid {DESTAQUE}; color: white;
                         font-weight: 600; padding: 6px 28px; }}
QPushButton#principal:hover {{ background: #31997f; }}
QPushButton#principal:focus {{ border: 1px solid white; }}
QPushButton#aba {{ padding: 3px 10px; border-radius: 3px; color: {SUAVE}; background: transparent;
                   border: 1px solid transparent; }}
QPushButton#aba:checked {{ color: {TEXTO}; background: {CAMPO}; border: 1px solid {BORDA}; }}
QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit {{ background: {CAMPO}; border: 1px solid {BORDA};
    border-radius: 4px; padding: 4px 8px; min-height: 20px; }}
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QLineEdit:focus {{ border: 1px solid {DESTAQUE_CLARO}; }}
QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {APAGADO}; background: {LATERAL}; }}
QComboBox QAbstractItemView {{ background: {CAMPO}; selection-background-color: {DESTAQUE}; }}
QProgressBar {{ background: {CAMPO}; border: none; border-radius: 2px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {DESTAQUE_CLARO}; border-radius: 2px; }}
QPlainTextEdit {{ background: transparent; border: none; padding: 2px; }}
QScrollArea {{ border: none; }}
QTabWidget::pane {{ border: 1px solid {BORDA}; border-radius: 4px; }}
QTabBar::tab {{ background: {LATERAL}; padding: 6px 12px; border: 1px solid {BORDA}; color: {SUAVE}; }}
QTabBar::tab:selected {{ background: {CAMPO}; color: {TEXTO}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #454b52; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; }}
QScrollBar::handle:horizontal {{ background: #454b52; border-radius: 4px; min-width: 30px; }}
QTableWidget {{ background: {CAMPO}; gridline-color: {BORDA}; }}
QHeaderView::section {{ background: {LATERAL}; border: 1px solid {BORDA}; padding: 4px; }}
"""


def rotulo(texto: str, tipo: str = "") -> QLabel:
    r = QLabel(texto)
    if tipo:
        r.setObjectName(tipo)
    return r


def titulo_secao(texto: str) -> QLabel:
    """Título pequeno em maiúsculas, com espaçamento entre letras (o QSS não faz letter-spacing)."""
    r = rotulo(texto.upper(), "secao")
    f = r.font()
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
    r.setFont(f)
    return r


def linha_h() -> QFrame:
    f = QFrame()
    f.setObjectName("linha_h")
    return f


def cartao(titulo: str = "", tipo: str = "painel") -> tuple[QFrame, QVBoxLayout]:
    """Bloco com título de seção. tipo="painel" tem fundo próprio (para o que é um objeto à parte:
    imagem do jogo, atividade); tipo="" é só agrupamento, sem fundo nem borda."""
    f = QFrame()
    if tipo:
        f.setObjectName(tipo)
    lay = QVBoxLayout(f)
    m = 14 if tipo else 0
    lay.setContentsMargins(m, m - 2 if m else 0, m, m)
    lay.setSpacing(8)
    if titulo:
        lay.addWidget(titulo_secao(titulo))
    return f, lay


class Interruptor(QCheckBox):
    """Caixa de marcar com cara de interruptor (texto à esquerda, chave à direita)."""

    L, A = 32, 16

    def __init__(self, texto: str = ""):
        super().__init__(texto)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + self.L + 16, 28)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _evento):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ativo = self.isEnabled()
        p.setPen(QColor(TEXTO if ativo else APAGADO))
        p.drawText(self.rect().adjusted(0, 0, -self.L - 8, 0),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        r = QRectF(self.width() - self.L - 2, (self.height() - self.A) / 2, self.L, self.A)
        cor = QColor(DESTAQUE if self.isChecked() else "#474d54")
        if not ativo:
            cor.setAlpha(110)
        p.setBrush(cor)
        p.setPen(QPen(QColor(DESTAQUE_CLARO), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, self.A / 2, self.A / 2)
        d = self.A - 6
        x = r.right() - d - 3 if self.isChecked() else r.left() + 3
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("white" if ativo else "#8a9199"))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
