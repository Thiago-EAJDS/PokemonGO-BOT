"""Shiny no encontro: emoji de estrelas na linha do IV do PGSharp (caixa escura no topo da tela).

A caixa é semitransparente: o que está atrás dela fica apagado, e só o texto e os emojis ficam
vivos. A linha normal é branca (o número do IV pode ser verde, azul ou roxo); o emoji é amarelo.
"""
from __future__ import annotations

import cv2
import numpy as np

# medidas em 720x1280: faixa de altura da linha e folga máxima entre símbolos da mesma linha
Y0, Y1, CENTRO, FOLGA = 253, 284, 360, 14


def achar_linha_iv(img: np.ndarray) -> tuple[int, int] | None:
    """(x0, x1) do texto da linha do IV, ou None se ela não está na tela (720x1280)."""
    if img is None or img.shape[:2] != (1280, 720):
        return None
    vivos = img[Y0:Y1].max(axis=2) > 200
    colunas = vivos.sum(axis=0) >= 2
    xs = np.flatnonzero(colunas)
    xs = xs[(xs > 120) & (xs < 600)]
    if len(xs) == 0:
        return None
    grupos = np.split(xs, np.flatnonzero(np.diff(xs) > FOLGA) + 1)
    g = min(grupos, key=lambda v: 0 if v[0] <= CENTRO <= v[-1] else min(abs(v - CENTRO)))
    x0, x1 = int(g[0]), int(g[-1]) + 1
    # a linha é centralizada e começa com o triângulo branco; fundo claro não passa por aqui
    if not 110 <= x1 - x0 <= 330 or abs((x0 + x1) / 2 - CENTRO) > 45:
        return None
    if vivos[:, x0:x1].mean() > 0.45:
        return None
    tri = img[Y0:Y1, x0:x0 + 18]
    branco = (tri.min(axis=2) > 200).sum()
    return (x0, x1) if branco >= 45 else None


def emoji_shiny(img: np.ndarray) -> tuple[bool | None, int]:
    """(shiny?, pixels amarelos vivos). None = a linha do IV não está visível (não dá para saber)."""
    linha = achar_linha_iv(img)
    if linha is None:
        return None, 0
    hsv = cv2.cvtColor(img[Y0:Y1, linha[0]:linha[1]], cv2.COLOR_BGR2HSV)
    amarelo = cv2.inRange(hsv, (14, 110, 205), (36, 255, 255))
    n, _, est, _ = cv2.connectedComponentsWithStats(amarelo, connectivity=8)
    maior = int(max((e[cv2.CC_STAT_AREA] for e in est[1:]), default=0))
    return maior >= 40, maior
