"""Rotulador: o usuário marca os Pokémon nos prints do mapa e o bot aprende com isso.

Sem esta ferramenta o detector só aprende com o que ele mesmo toca (os Pokémon que ele não
reconhece nunca viram exemplo). Aqui cada clique vira um exemplo de "é Pokémon" e pontos longe
de qualquer clique viram exemplos de "não é Pokémon". Tudo fica no PC (prints/treino/mapa).

Uso: .venv\\Scripts\\python.exe -m src.gui.rotulador
  clique esquerdo = marca um Pokémon | clique direito = desmarca o mais próximo
  Enter / "Próximo" = salva e vai para o próximo | "Sem Pokémon" = print sem nenhum
  "Pular" = não salva nada deste print
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import caminhos
from ..bot.treino import recorte

PASTA_TREINO = caminhos.PASTA_PRINTS / "treino"
ARQ_FEITOS = caminhos.PASTA_DADOS / "rotulados.json"
ESCALA = 0.6                     # 720x1280 -> 432x768 na tela
AVATAR = (358, 810)
NEGATIVOS_POR_PRINT = 10
DIST_MIN_NEGATIVO = 70           # px longe de qualquer Pokémon marcado


def fontes() -> list[Path]:
    arqs = list((PASTA_TREINO / "limpos").glob("*.jpg")) + list((caminhos.PASTA_PRINTS / "andar_auto").glob("*.png"))
    return sorted(arqs, key=lambda a: a.stat().st_mtime, reverse=True)


def carregar_feitos() -> set[str]:
    try:
        return set(json.loads(ARQ_FEITOS.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


PASTA_DETECCAO = caminhos.PASTA_DADOS / "deteccao"
ARQ_MARCAS = PASTA_DETECCAO / "marcas.json"


def registrar_marcas(img: np.ndarray, marcas: list[tuple[int, int]], nome: str) -> None:
    """Guarda o print INTEIRO e a posição de todos os Pokémon marcados (para o detector de objetos,
    que aprende com a tela toda). Fica em dados/deteccao, que a limpeza nunca apaga."""
    (PASTA_DETECCAO / "imagens").mkdir(parents=True, exist_ok=True)
    cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(str(PASTA_DETECCAO / "imagens" / f"{nome}.jpg"))
    try:
        todas = json.loads(ARQ_MARCAS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        todas = {}
    todas[nome] = [[int(x), int(y)] for x, y in marcas]
    ARQ_MARCAS.write_text(json.dumps(todas), encoding="utf-8")


def incerteza(modelo, img: np.ndarray) -> float:
    """Quanto a rede está em dúvida neste print (pontos com nota entre 0,2 e 0,8): os mais
    duvidosos ensinam mais e aparecem primeiro."""
    pts = [(x, y) for y in range(int(1280 * 0.36), int(1280 * 0.84), 72) for x in range(30, 690, 72)
           if ((x - AVATAR[0]) ** 2 + ((y - AVATAR[1]) * 1.4) ** 2) ** 0.5 <= 720 * 0.45]
    notas = modelo.probabilidades([recorte(img, x, y) for x, y in pts])
    return float(np.sum((notas > 0.2) & (notas < 0.8)) + 0.5 * np.sum(notas >= 0.8))


def salvar_exemplos(img: np.ndarray, marcas: list[tuple[int, int]], nome: str) -> tuple[int, int]:
    """Grava os recortes: positivos (com pequenos deslocamentos) e negativos longe das marcas."""
    h, w = img.shape[:2]
    agora = time.strftime("%Y%m%d_%H%M%S")
    pos = PASTA_TREINO / "mapa" / "pokemon"
    neg = PASTA_TREINO / "mapa" / "nada"
    pos.mkdir(parents=True, exist_ok=True)
    neg.mkdir(parents=True, exist_ok=True)
    n_pos = n_neg = 0
    for i, (x, y) in enumerate(marcas):
        for j, (dx, dy) in enumerate(((0, 0), (-6, 0), (6, 0), (0, -6), (0, 6))):
            cv2.imencode(".png", recorte(img, x + dx, y + dy))[1].tofile(str(pos / f"{agora}_rotulo_{nome}_{i}_{j}.png"))
            n_pos += 1
    rng = random.Random(hash(nome) & 0xFFFF)
    tentativas = 0
    while n_neg < NEGATIVOS_POR_PRINT and tentativas < 400:
        tentativas += 1
        x, y = rng.randint(40, w - 40), rng.randint(int(h * 0.36), int(h * 0.84))
        if abs(x - AVATAR[0]) < 45 and -90 < y - AVATAR[1] < 50:
            continue                                   # o próprio avatar
        if any((x - a) ** 2 + (y - b) ** 2 < DIST_MIN_NEGATIVO ** 2 for a, b in marcas):
            continue
        cv2.imencode(".png", recorte(img, x, y))[1].tofile(str(neg / f"{agora}_rotulo_{nome}_n{n_neg}.png"))
        n_neg += 1
    return n_pos, n_neg


def _escala_para_tela() -> float:
    """Tamanho de desenho que cabe na altura disponível da tela (só a exibição muda)."""
    try:
        tela = QApplication.primaryScreen().availableGeometry()
        return max(0.3, min(ESCALA, (tela.height() - 90) / 1280.0))
    except Exception:  # noqa: BLE001
        return ESCALA


class Rotulador(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Ensinar o bot: marque TODOS os Pokémon do mapa")
        self.feitos = carregar_feitos()
        self.lista = [a for a in fontes() if a.name not in self.feitos]
        self.modelo = None
        self.corte_sugestao = 0.6
        self._ordem_pronta = None
        # rede + ordenação por dúvida em segundo plano: a janela abre na hora
        import threading
        threading.Thread(target=self._preparar_em_fundo, daemon=True).start()
        self._timer_ordem = QTimer(self)
        self._timer_ordem.timeout.connect(self._aplicar_ordem)
        self._timer_ordem.start(500)
        self.i = 0
        self.marcas: list[tuple[int, int]] = []
        self.img: np.ndarray | None = None
        self.sugestoes: list[tuple[int, int]] = []
        self.total_pos = self.total_neg = 0
        self.quadro = QLabel()
        self.quadro.mousePressEvent = self._clique
        self.info = QLabel()
        self.info.setWordWrap(True)
        bt_prox, bt_vazio, bt_pular = QPushButton("Próximo (Enter)"), QPushButton("Sem Pokémon"), QPushButton("Pular")
        bt_prox.clicked.connect(lambda: self._salvar_e_seguir(False))
        bt_vazio.clicked.connect(lambda: self._salvar_e_seguir(True))
        bt_pular.clicked.connect(self._pular)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=lambda: self._salvar_e_seguir(False))
        # imagem à esquerda; texto e botões à DIREITA (sobra altura na tela)
        self.escala = _escala_para_tela()
        lado = QVBoxLayout()
        self.info.setFixedWidth(260)
        lado.addWidget(self.info)
        for b in (bt_prox, bt_vazio, bt_pular):
            lado.addWidget(b)
        lado.addStretch(1)
        lay = QHBoxLayout(self)
        lay.addWidget(self.quadro)
        lay.addLayout(lado)
        self._abrir()

    def _preparar_em_fundo(self) -> None:
        self._carregar_classificador()
        self._ordem_pronta = self._ordenar_por_duvida(list(self.lista[1:]))

    def _aplicar_ordem(self) -> None:
        if self._ordem_pronta is None:
            return
        ordem, self._ordem_pronta = self._ordem_pronta, None
        self._timer_ordem.stop()
        resto = [a for a in ordem if a in set(self.lista[self.i + 1:])]
        self.lista = self.lista[:self.i + 1] + resto
        if self.img is not None and not self.sugestoes:
            self.sugestoes = self._sugerir()
            self._desenhar()

    def _ordenar_por_duvida(self, lista: list, maximo: int = 30) -> list:
        """Aprendizado ativo: entre os prints mais recentes, mostra primeiro onde a rede tem dúvida."""
        if self.modelo is None or not lista:
            return lista
        notas = []
        for arq in lista[:maximo]:
            img = cv2.imdecode(np.fromfile(str(arq), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            notas.append((incerteza(self.modelo, cv2.resize(img, (720, 1280))), arq))
        ordenados = [a for _, a in sorted(notas, key=lambda n: -n[0])]
        return ordenados + [a for a in lista if a not in set(ordenados)]

    def _carregar_classificador(self) -> None:
        self.modelo = None
        self.corte_sugestao = 0.6
        try:
            from ..visao.rede_cnn import DetectorCNN
            self.modelo = DetectorCNN.carregar()
            self.corte_sugestao = 0.95
        except Exception:  # noqa: BLE001 - as sugestões são só referência
            pass
        if self.modelo is None:
            try:
                from ..visao.classificador import Classificador
                self.modelo = Classificador.carregar()
                self.corte_sugestao = 0.6
            except Exception:  # noqa: BLE001
                pass

    def _abrir(self) -> None:
        while self.i < len(self.lista):
            img = cv2.imdecode(np.fromfile(str(self.lista[self.i]), np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                self.img = cv2.resize(img, (720, 1280)) if img.shape[:2] != (1280, 720) else img
                self.marcas = []
                self.sugestoes = self._sugerir()
                self._desenhar()
                return
            self.i += 1
        self.img = None
        self.quadro.setText("Acabaram os prints. Obrigado! O bot vai retreinar com os novos exemplos "
                            "na próxima vez que reiniciar (ou a cada 20 exemplos novos).")
        self._atualizar_info()

    def _sugerir(self) -> list[tuple[int, int]]:
        """Onde a grade do bot tocaria hoje (laranja): só referência para o usuário comparar."""
        if self.modelo is None or self.img is None:
            return []
        pts = [(x, y) for y in range(int(1280 * 0.36), int(1280 * 0.84), 32) for x in range(30, 690, 32)
               if ((x - AVATAR[0]) ** 2 + ((y - AVATAR[1]) * 1.4) ** 2) ** 0.5 <= 720 * 0.42]
        notas = self.modelo.probabilidades([recorte(self.img, x, y) for x, y in pts])
        escolhidos: list[tuple[int, int]] = []
        for p, (x, y) in sorted(zip(notas, pts), reverse=True):
            if p < self.corte_sugestao:
                break
            if all((x - a) ** 2 + (y - b) ** 2 > 50 ** 2 for a, b in escolhidos):
                escolhidos.append((x, y))
        return escolhidos

    def _desenhar(self) -> None:
        vis = self.img.copy()
        for x, y in self.sugestoes:
            cv2.circle(vis, (x, y), 30, (0, 165, 255), 2)
        for x, y in self.marcas:
            cv2.circle(vis, (x, y), 26, (0, 230, 0), 4)
        vis = cv2.resize(vis, None, fx=self.escala, fy=self.escala)
        rgb = cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)
        qimg = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888)
        self.quadro.setPixmap(QPixmap.fromImage(qimg.copy()))
        self._atualizar_info()

    def _atualizar_info(self) -> None:
        self.info.setText(
            f"Print {min(self.i + 1, len(self.lista))} de {len(self.lista)}  |  marcados agora: {len(self.marcas)}  |  "
            f"exemplos salvos nesta sessão: {self.total_pos} de Pokémon, {self.total_neg} de 'não é'\n"
            "Clique esquerdo: marca um Pokémon (verde). Clique direito: desmarca. "
            "Laranja = onde o bot acha que tem Pokémon hoje (só referência). Marque TODOS os Pokémon.")

    def _clique(self, ev) -> None:
        if self.img is None:
            return
        # o clique volta para as coordenadas REAIS do print (720x1280): a rotulação não muda
        x, y = int(ev.position().x() / self.escala), int(ev.position().y() / self.escala)
        if ev.button() == Qt.MouseButton.RightButton:
            if self.marcas:
                self.marcas.remove(min(self.marcas, key=lambda m: (m[0] - x) ** 2 + (m[1] - y) ** 2))
        else:
            self.marcas.append((x, y))
        self._desenhar()

    def _marcar_feito(self) -> None:
        self.feitos.add(self.lista[self.i].name)
        ARQ_FEITOS.parent.mkdir(parents=True, exist_ok=True)
        ARQ_FEITOS.write_text(json.dumps(sorted(self.feitos)), encoding="utf-8")

    def _salvar_e_seguir(self, vazio: bool) -> None:
        if self.img is None:
            return
        if not self.marcas and not vazio:
            self.info.setText("Nenhum Pokémon marcado. Se o print não tem Pokémon, use 'Sem Pokémon'; "
                              "senão, clique neles.")
            return
        p, n = salvar_exemplos(self.img, [] if vazio else self.marcas, self.lista[self.i].stem)
        registrar_marcas(self.img, [] if vazio else self.marcas, self.lista[self.i].stem)
        self.total_pos += p
        self.total_neg += n
        self._marcar_feito()
        self.i += 1
        self._abrir()

    def _pular(self) -> None:
        if self.img is None:
            return
        self._marcar_feito()
        self.i += 1
        self._abrir()


def main() -> int:
    app = QApplication(sys.argv)
    w = Rotulador()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
