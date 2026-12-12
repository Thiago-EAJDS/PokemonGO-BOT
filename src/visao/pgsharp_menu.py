"""Menu flutuante do PGSharp (estrela + 7 linhas: Mapa, velocidade, Andar Automático, Filtros, Favoritos,
Teleportar, Configurações). Ele é desenhado por cima de TUDO, inclusive do botão de Giro Rápido; um toque
que cai na linha da velocidade troca a velocidade (9,3 -> 18,6 -> 30 -> 60 -> 0 -> 9,3; medido em 25/11).
Por isso o bot nunca toca sobre o menu sem querer e confere sempre a velocidade."""
from __future__ import annotations

import cv2
import numpy as np

from .. import caminhos

PASSO = 38                       # altura de cada linha (720x1280)
PRIMEIRA = 44                    # centro da 1ª linha (Mapa) abaixo do centro da estrela
LINHAS = 7
LARGURA = 200                    # o texto mais longo ("Configurações") termina em ~160
LINHA_VELOCIDADE = 1
# ordem do ciclo de velocidades do PGSharp (cada toque passa para a seguinte)
VELOCIDADES = ("9.3", "18.6", "30.0", "60.0", "0.0")
ALVO = "9.3"


def achar_estrela(img: np.ndarray) -> tuple[int, int] | None:
    """Centro da estrela amarela do PGSharp (canto esquerdo), aberta ou recolhida."""
    faixa = img[0:900, 0:60]
    hsv = cv2.cvtColor(faixa, cv2.COLOR_BGR2HSV)
    n, _, st, ct = cv2.connectedComponentsWithStats(cv2.inRange(hsv, (15, 150, 180), (30, 255, 255)))
    melhores = [i for i in range(1, n) if st[i][4] >= 150 and 18 <= st[i][2] <= 45 and 18 <= st[i][3] <= 45]
    if not melhores:
        return None
    i = max(melhores, key=lambda i: st[i][4])
    return int(ct[i][0]), int(ct[i][1])


def _icone(img: np.ndarray, estrela: tuple[int, int], linha: int) -> np.ndarray:
    """Máscara dos pixels brancos do ícone da linha (independe do fundo do mapa)."""
    y = estrela[1] + PRIMEIRA + PASSO * linha
    r = img[max(0, y - 16):y + 16, 6:38]
    return (r.min(axis=2) > 200).astype(np.uint8) if r.size else np.zeros((32, 32), np.uint8)


# fração de pixels brancos no ícone das linhas que não mudam (medido em 450 prints de 25/11, dia e noite)
ICONES_FIXOS = {0: 0.40, 3: 0.20, 4: 0.27, 5: 0.32, 6: 0.37}


def menu_aberto(img: np.ndarray) -> tuple[int, int] | None:
    """Estrela do menu se as linhas estiverem ABERTAS (os ícones fixos estão no lugar)."""
    e = achar_estrela(img)
    if e is None or e[1] + PRIMEIRA + PASSO * (LINHAS - 1) + 16 > img.shape[0]:
        return None
    certos = sum(abs(float(_icone(img, e, k).mean()) - esperado) <= 0.06 for k, esperado in ICONES_FIXOS.items())
    return e if certos >= 4 else None


def zona(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """(x, y, w, h) coberto pelo menu aberto, ou None."""
    e = menu_aberto(img)
    if e is None:
        return None
    y0 = e[1] - 22
    return 0, y0, LARGURA, PRIMEIRA + PASSO * LINHAS + 22


def ponto_linha(estrela: tuple[int, int], linha: int) -> tuple[int, int]:
    return 90, estrela[1] + PRIMEIRA + PASSO * linha


_MODELOS: dict[str, np.ndarray] | None = None


def _modelos() -> dict[str, np.ndarray]:
    global _MODELOS
    if _MODELOS is None:
        _MODELOS = {}
        for v in VELOCIDADES:
            arq = caminhos.PASTA_RECORTES / f"pgsharp_velocidade_{v}.png"
            m = cv2.imdecode(np.fromfile(str(arq), np.uint8), cv2.IMREAD_GRAYSCALE) if arq.exists() else None
            if m is not None:
                _MODELOS[v] = (m > 127).astype(np.uint8)
    return _MODELOS


def velocidade(img: np.ndarray) -> str | None:
    """Velocidade escolhida no PGSharp pelo ícone da linha ("9.3", "18.6", ...), ou None se o menu
    não estiver aberto ou o ícone não for reconhecido com folga."""
    e = menu_aberto(img)
    modelos = _modelos()
    if e is None or not modelos:
        return None
    m = _icone(img, e, LINHA_VELOCIDADE)
    notas = []
    for v, mod in modelos.items():
        melhor = 0.0
        for dy in range(-3, 4):          # pequena folga vertical
            a = np.roll(m, dy, axis=0)
            uniao = np.logical_or(a, mod).sum()
            melhor = max(melhor, np.logical_and(a, mod).sum() / uniao if uniao else 0)
        notas.append((melhor, v))
    notas.sort(reverse=True)
    if notas[0][0] < 0.55 or (len(notas) > 1 and notas[0][0] - notas[1][0] < 0.1):
        return None
    return notas[0][1]


def toques_para_alvo(atual: str) -> int:
    """Quantos toques na linha da velocidade levam de `atual` ao alvo (9,3)."""
    return (VELOCIDADES.index(ALVO) - VELOCIDADES.index(atual)) % len(VELOCIDADES)
