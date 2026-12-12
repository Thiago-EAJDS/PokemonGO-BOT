"""Peças comuns da interface: conversão de imagem e ponte de sinais."""
from __future__ import annotations

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage, QPixmap

from ..bot.contexto import Sinais


def bgr_para_pixmap(img: np.ndarray) -> QPixmap:
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


def anotar(img: np.ndarray, rotulo: str, acoes: list, observar: bool) -> np.ndarray:
    """Desenha na miniatura a tela reconhecida e as últimas ações."""
    out = img.copy()
    h, w = out.shape[:2]
    esp = max(1, w // 300)
    cv2.rectangle(out, (0, 0), (w, 34 * esp), (0, 0, 0), -1)
    cv2.putText(out, rotulo[:40], (8, 24 * esp), cv2.FONT_HERSHEY_SIMPLEX, 0.7 * esp, (80, 255, 80), 2 * esp)
    cor = (0, 220, 255) if observar else (60, 60, 255)
    for a in acoes[-6:]:
        if not a.pontos:
            continue
        if a.tipo == "arrasto" and len(a.pontos) == 2:
            cv2.arrowedLine(out, a.pontos[0], a.pontos[1], cor, 3 * esp, tipLength=0.15)
        else:
            x, y = a.pontos[0]
            cv2.circle(out, (x, y), 14 * esp, cor, 3 * esp)
        x, y = a.pontos[-1]
        cv2.putText(out, a.rotulo[:18], (x + 10, y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5 * esp, cor, esp)
    return out


class SinaisQt(QObject, Sinais):
    """Recebe chamadas da thread do bot e as entrega à thread da interface."""

    sig_quadro = Signal(object, object)
    sig_status = Signal(dict)
    sig_alerta = Signal(str, str)
    sig_estado = Signal(str)
    sig_confirmar = Signal(list)
    sig_log = Signal(str, int)

    def quadro(self, q, acoes):
        self.sig_quadro.emit(q, acoes)

    def status(self, dados):
        self.sig_status.emit(dict(dados))

    def alerta(self, titulo, texto):
        self.sig_alerta.emit(titulo, texto)

    def estado_bot(self, estado):
        self.sig_estado.emit(estado)

    def transferencias_para_confirmar(self, candidatos):
        self.sig_confirmar.emit(list(candidatos))

    def log(self, linha: str, nivel: int):
        self.sig_log.emit(linha, nivel)
