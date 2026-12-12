"""Ferramenta de calibração: recorta telas e elementos a partir dos seus prints.

Uso:  .venv\\Scripts\\python.exe -m src.gui.calibrador

1. "Abrir print" (ou "Capturar do emulador").
2. Escolha um item na lista da esquerda (a descrição diz o que marcar).
3. Arraste um retângulo (âncora, template, região, cor) ou clique (ponto).
4. "Gravar no item". Use "Testar neste print" para ver o que o bot reconhece.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDoubleSpinBox, QFileDialog, QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPushButton, QSpinBox, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget, QCheckBox, QLineEdit)

from .. import caminhos
from ..visao import Calibracao, Visao, catalogo
from .comum import bgr_para_pixmap

ICONE_OK, ICONE_FALTA, ICONE_OPCIONAL = "✔", "✖", "○"


class VisorImagem(QGraphicsView):
    """Mostra o print; arrastar = retângulo, clicar = ponto (coordenadas do print)."""

    selecionou = Signal(object)  # ("rect", [x,y,w,h]) ou ("ponto", (x,y))

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QBrush(QColor(30, 30, 30)))
        self._pix: QGraphicsPixmapItem | None = None
        self._inicio: QPointF | None = None
        self._ret = None
        self._marcas: list = []
        self.tamanho = (0, 0)

    def mostrar(self, img: np.ndarray) -> None:
        self.scene().clear()
        self._marcas.clear()
        self._ret = None
        self._pix = self.scene().addPixmap(bgr_para_pixmap(img))
        self.tamanho = (img.shape[1], img.shape[0])
        self.scene().setSceneRect(QRectF(0, 0, *self.tamanho))
        self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._pix:
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def limpar_marcas(self):
        for m in self._marcas:
            self.scene().removeItem(m)
        self._marcas.clear()

    def marcar(self, rect, cor: QColor, texto: str = "") -> None:
        x, y, w, h = rect
        r = self.scene().addRect(QRectF(x, y, w, h), QPen(cor, 2))
        self._marcas.append(r)
        if texto:
            t = QGraphicsSimpleTextItem(texto)
            t.setBrush(QBrush(cor))
            t.setPos(x, max(0, y - 18))
            self.scene().addItem(t)
            self._marcas.append(t)

    def _limitar(self, p: QPointF) -> QPointF:
        w, h = self.tamanho
        return QPointF(min(max(p.x(), 0), w - 1), min(max(p.y(), 0), h - 1))

    def mousePressEvent(self, e):
        if self._pix and e.button() == Qt.MouseButton.LeftButton:
            self._inicio = self._limitar(self.mapToScene(e.position().toPoint()))
            if self._ret:
                self.scene().removeItem(self._ret)
            self._ret = self.scene().addRect(QRectF(self._inicio, self._inicio), QPen(QColor(255, 60, 60), 2))
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._inicio is not None and self._ret:
            p = self._limitar(self.mapToScene(e.position().toPoint()))
            self._ret.setRect(QRectF(self._inicio, p).normalized())
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._inicio is not None and self._ret:
            r = self._ret.rect()
            if r.width() < 4 and r.height() < 4:
                self.selecionou.emit(("ponto", (int(self._inicio.x()), int(self._inicio.y()))))
            else:
                self.selecionou.emit(("rect", [int(r.x()), int(r.y()), int(r.width()), int(r.height())]))
            self._inicio = None
        super().mouseReleaseEvent(e)


class Calibrador(QMainWindow):
    def __init__(self, calib: Calibracao | None = None, capturar_print=None):
        super().__init__()
        self.setWindowTitle("PokemonGO-BOT — Calibração")
        self.resize(1300, 850)
        self.calib = calib or Calibracao()
        self.visao = Visao(self.calib)
        self.capturar_print = capturar_print
        self.img: np.ndarray | None = None
        self.selecao = None

        self.arvore = QTreeWidget()
        self.arvore.setHeaderLabels(["Item", "Tipo"])
        self.arvore.setColumnWidth(0, 250)
        self.arvore.currentItemChanged.connect(self._item_mudou)
        self.filtro = QLineEdit(placeholderText="Filtrar itens…")
        self.filtro.textChanged.connect(self._filtrar)
        self.descricao = QLabel(wordWrap=True)
        self.descricao.setMinimumHeight(90)
        self.descricao.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.progresso = QLabel()

        self.visor = VisorImagem()
        self.visor.selecionou.connect(self._selecionou)
        self.info_sel = QLabel("Nada selecionado")

        b_abrir = QPushButton("Abrir print…")
        b_abrir.clicked.connect(self._abrir)
        b_cap = QPushButton("Capturar do emulador")
        b_cap.clicked.connect(self._capturar)
        b_cap.setEnabled(capturar_print is not None)
        self.b_gravar = QPushButton("Gravar no item")
        self.b_gravar.clicked.connect(self._gravar)
        b_limpar = QPushButton("Apagar item")
        b_limpar.clicked.connect(self._apagar)
        b_testar = QPushButton("Testar neste print")
        b_testar.clicked.connect(self._testar)
        self.margem = QSpinBox(minimum=0, maximum=600, value=40, suffix=" px de folga")
        self.limiar = QDoubleSpinBox(minimum=0.5, maximum=0.99, singleStep=0.01, value=0.85, decimals=2)
        self.tela_inteira = QCheckBox("procurar na tela inteira")

        barra = QVBoxLayout()
        linha1 = QHBoxLayout()
        for w in (b_abrir, b_cap, self.b_gravar, b_limpar, b_testar):
            linha1.addWidget(w)
        linha1.addStretch()
        linha2 = QHBoxLayout()
        linha2.addWidget(QLabel("Folga de busca:"))
        linha2.addWidget(self.margem)
        linha2.addWidget(QLabel("Limiar:"))
        linha2.addWidget(self.limiar)
        linha2.addWidget(self.tela_inteira)
        linha2.addStretch()
        barra.addLayout(linha1)
        barra.addLayout(linha2)

        esq = QWidget()
        le = QVBoxLayout(esq)
        le.addWidget(self.progresso)
        le.addWidget(self.filtro)
        le.addWidget(self.arvore, 1)
        le.addWidget(self.descricao)
        dir_ = QWidget()
        ld = QVBoxLayout(dir_)
        ld.addLayout(barra)
        ld.addWidget(self.visor, 1)
        ld.addWidget(self.info_sel)
        div = QSplitter()
        div.addWidget(esq)
        div.addWidget(dir_)
        div.setSizes([380, 920])
        self.setCentralWidget(div)
        self._montar_arvore()

    # ---------------------------------------------------------- catálogo
    def _montar_arvore(self):
        atual = self.arvore.currentItem()
        atual_id = atual.data(0, Qt.ItemDataRole.UserRole) if atual else None
        self.arvore.clear()
        g_telas = QTreeWidgetItem(["Telas", ""])
        self.arvore.addTopLevelItem(g_telas)
        grupos: dict[str, QTreeWidgetItem] = {}
        feitos = total = 0
        for t in catalogo.TELAS:
            ok = self.calib.tela(t.id) is not None
            n = len(self.calib.tela(t.id)["ancoras"]) if ok else 0
            it = QTreeWidgetItem([f"{ICONE_OK if ok else ICONE_FALTA} {t.id}", f"tela ({n} âncora{'s' * (n != 1)})"])
            it.setData(0, Qt.ItemDataRole.UserRole, ("tela", t.id))
            g_telas.addChild(it)
            feitos += ok
            total += 1
        g_elem = QTreeWidgetItem(["Elementos", ""])
        self.arvore.addTopLevelItem(g_elem)
        for e in catalogo.ELEMENTOS:
            grupo = grupos.get(e.tela)
            if grupo is None:
                grupo = QTreeWidgetItem([f"em: {e.tela if e.tela != '*' else 'várias telas'}", ""])
                g_elem.addChild(grupo)
                grupos[e.tela] = grupo
            ok = self.calib.elemento(e.id) is not None
            icone = ICONE_OK if ok else (ICONE_FALTA if e.obrigatorio else ICONE_OPCIONAL)
            it = QTreeWidgetItem([f"{icone} {e.id}", e.tipo])
            it.setData(0, Qt.ItemDataRole.UserRole, ("elem", e.id))
            grupo.addChild(it)
            feitos += ok
            total += 1
        self.arvore.expandAll()
        res = self.calib.resolucao
        self.progresso.setText(f"Calibrados: {feitos}/{total} itens"
                               + (f" — resolução {res[0]}x{res[1]}" if res else " — sem resolução definida"))
        if atual_id:
            self._selecionar_id(atual_id)
        self._filtrar(self.filtro.text())

    def _selecionar_id(self, alvo):
        it = self.arvore.invisibleRootItem()
        pilha = [it]
        while pilha:
            no = pilha.pop()
            for i in range(no.childCount()):
                f = no.child(i)
                if f.data(0, Qt.ItemDataRole.UserRole) == alvo:
                    self.arvore.setCurrentItem(f)
                    return
                pilha.append(f)

    def _filtrar(self, texto: str):
        texto = texto.lower().strip()
        raiz = self.arvore.invisibleRootItem()
        for i in range(raiz.childCount()):
            self._filtrar_no(raiz.child(i), texto)

    def _filtrar_no(self, no: QTreeWidgetItem, texto: str) -> bool:
        if no.childCount() == 0:
            vis = not texto or texto in no.text(0).lower()
            no.setHidden(not vis)
            return vis
        algum = False
        for i in range(no.childCount()):
            algum |= self._filtrar_no(no.child(i), texto)
        no.setHidden(not algum)
        return algum

    def _item_atual(self):
        it = self.arvore.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def _item_mudou(self, *_):
        sel = self._item_atual()
        if not sel:
            self.descricao.setText("")
            return
        tipo, id_ = sel
        if tipo == "tela":
            t = catalogo.TELAS_POR_ID[id_]
            self.descricao.setText(
                f"<b>Tela {id_}</b> ({t.categoria})<br>{t.descricao}<br><br>"
                "Arraste um retângulo sobre algo que <b>só</b> aparece nesta tela e sempre no mesmo lugar. "
                "Pode gravar mais de uma âncora: todas precisam bater.")
        else:
            e = catalogo.ELEMENTOS_POR_ID[id_]
            como = {catalogo.TEMPLATE: "Arraste um retângulo justo em volta do elemento.",
                    catalogo.PONTO: "Clique no ponto exato.",
                    catalogo.REGIAO: "Arraste um retângulo cobrindo a área.",
                    catalogo.COR: "Arraste um retângulo pequeno DENTRO da cor (sem bordas)."}[e.tipo]
            self.descricao.setText(f"<b>{id_}</b> — {e.tipo} {'(obrigatório)' if e.obrigatorio else '(opcional)'}"
                                   f"<br>{e.descricao}<br>Tela: {e.tela}<br><br>{como}")
            existente = self.calib.elemento(id_)
            if existente and "limiar" in existente:
                self.limiar.setValue(existente["limiar"])
        self._mostrar_existente(sel)

    def _mostrar_existente(self, sel):
        if self.img is None:
            return
        self.visor.limpar_marcas()
        tipo, id_ = sel
        verde = QColor(60, 220, 60)
        if tipo == "tela" and self.calib.tela(id_):
            for a in self.calib.tela(id_)["ancoras"]:
                self.visor.marcar(a.get("recorte", a["regiao"]), verde, "âncora")
                self.visor.marcar(a["regiao"], QColor(60, 160, 60, 120))
        elif tipo == "elem":
            e = self.calib.elemento(id_)
            if not e:
                return
            if e["tipo"] == "ponto":
                x, y = e["xy"]
                self.visor.marcar([x - 6, y - 6, 12, 12], verde, id_)
            elif e["tipo"] == "regiao":
                self.visor.marcar(e["rect"], verde, id_)
            elif e["tipo"] == "template":
                self.visor.marcar(e.get("recorte", e["regiao"]), verde, id_)
                self.visor.marcar(e["regiao"], QColor(60, 160, 60, 120))

    # ---------------------------------------------------------- imagem
    def _abrir(self):
        arq, _ = QFileDialog.getOpenFileName(self, "Abrir print", str(caminhos.PASTA_PRINTS), "Imagens (*.png *.jpg)")
        if arq:
            img = cv2.imdecode(np.fromfile(arq, dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                QMessageBox.warning(self, "Erro", "Não consegui abrir a imagem.")
                return
            self._carregar(img, Path(arq).name)

    def _capturar(self):
        try:
            img = self.capturar_print()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Erro", f"Não consegui capturar: {e}")
            return
        caminhos.PASTA_PRINTS.mkdir(exist_ok=True)
        import time
        arq = caminhos.PASTA_PRINTS / f"calib_{time.strftime('%Y%m%d_%H%M%S')}.png"
        ok, buf = cv2.imencode(".png", img)
        if ok:
            buf.tofile(str(arq))
        self._carregar(img, arq.name)

    def _carregar(self, img: np.ndarray, nome: str):
        res = self.calib.resolucao
        if res and (img.shape[1], img.shape[0]) != res:
            QMessageBox.warning(self, "Resolução diferente",
                                f"Este print é {img.shape[1]}x{img.shape[0]}, a calibração é {res[0]}x{res[1]}. "
                                "Use prints na mesma resolução do emulador.")
            return
        self.img = img
        self.visor.mostrar(img)
        self.setWindowTitle(f"PokemonGO-BOT — Calibração — {nome}")
        sel = self._item_atual()
        if sel:
            self._mostrar_existente(sel)

    def _selecionou(self, sel):
        self.selecao = sel
        if sel[0] == "ponto":
            self.info_sel.setText(f"Ponto selecionado: {sel[1]}")
        else:
            x, y, w, h = sel[1]
            self.info_sel.setText(f"Retângulo: x={x} y={y} largura={w} altura={h}")

    # ---------------------------------------------------------- gravação
    def _gravar(self):
        alvo = self._item_atual()
        if self.img is None or not alvo or not self.selecao:
            QMessageBox.information(self, "Calibração", "Abra um print, escolha um item e faça a seleção.")
            return
        tipo, id_ = alvo
        forma, valor = self.selecao
        res = (self.img.shape[1], self.img.shape[0])
        try:
            if tipo == "tela":
                if forma != "rect":
                    raise ValueError("Para telas, arraste um retângulo.")
                self.calib.adicionar_ancora(id_, self.img, valor, self.margem.value(), self.limiar.value())
            else:
                e = catalogo.ELEMENTOS_POR_ID[id_]
                if e.tipo == catalogo.PONTO:
                    xy = valor if forma == "ponto" else (valor[0] + valor[2] // 2, valor[1] + valor[3] // 2)
                    self.calib.definir_ponto(id_, xy, res)
                elif forma != "rect":
                    raise ValueError("Este item precisa de um retângulo.")
                elif e.tipo == catalogo.TEMPLATE:
                    self.calib.definir_template(id_, self.img, valor, self.margem.value(), self.limiar.value(),
                                                busca_tela_inteira=self.tela_inteira.isChecked())
                elif e.tipo == catalogo.REGIAO:
                    self.calib.definir_regiao(id_, valor, res)
                elif e.tipo == catalogo.COR:
                    faixa = self.calib.definir_cor(id_, self.img, valor)
                    self.info_sel.setText(f"Faixa HSV: {faixa['hsv_min']} a {faixa['hsv_max']}")
            self.calib.salvar()
        except ValueError as e:
            QMessageBox.warning(self, "Calibração", str(e))
            return
        self._montar_arvore()
        self._mostrar_existente(alvo)

    def _apagar(self):
        alvo = self._item_atual()
        if not alvo:
            return
        tipo, id_ = alvo
        if QMessageBox.question(self, "Apagar", f"Apagar a calibração de '{id_}'?") != QMessageBox.StandardButton.Yes:
            return
        if tipo == "tela":
            self.calib.limpar_tela(id_)
        else:
            self.calib.remover_elemento(id_)
        self.calib.salvar()
        self._montar_arvore()
        self.visor.limpar_marcas()

    def _testar(self):
        if self.img is None:
            return
        self.visor.limpar_marcas()
        rec = self.visao.identificar(self.img)
        top = sorted(rec.candidatos.items(), key=lambda kv: -kv[1])[:5]
        achados = []
        for e in catalogo.ELEMENTOS:
            el = self.calib.elemento(e.id)
            if not el:
                continue
            if el["tipo"] == "template":
                a = self.visao.achar(self.img, e.id)
                if a:
                    self.visor.marcar(a.rect, QColor(255, 200, 0), f"{e.id} {a.score:.2f}")
                    achados.append(e.id)
            elif el["tipo"] == "cor":
                for b in self.visao.blobs_cor(self.img, e.id)[:10]:
                    self.visor.marcar(b.rect, QColor(0, 200, 255), e.id)
        self.info_sel.setText(
            f"Tela reconhecida: <b>{rec.tela or 'NENHUMA'}</b> — melhores: "
            + ", ".join(f"{k} {v:.2f}" for k, v in top)
            + (f" | templates achados: {', '.join(achados)}" if achados else ""))
        self.info_sel.setTextFormat(Qt.TextFormat.RichText)


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    capturar = None
    try:
        from ..config import Config
        from ..dispositivo import criar_dispositivo
        cfg = Config.carregar()
        if cfg.get("adb.porta"):
            capturar = criar_dispositivo(cfg).print
    except Exception:  # noqa: BLE001
        capturar = None
    w = Calibrador(capturar_print=capturar)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
