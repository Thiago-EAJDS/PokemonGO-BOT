"""Coleta de dados para o bot aprender com o próprio jogo.

- Toques no mapa: recorte em volta de cada mancha tocada, separado pelo resultado
  (prints/treino/mapa/pokemon ou .../nada). Serve para treinar o detector.
- Arremessos: print de antes + sequência do voo da bola, com alvo/força/velocidade e
  resultado no nome (prints/treino/arremessos/<id>/). Serve para a mira em circuito fechado.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import cv2
import numpy as np

from .. import caminhos

log = logging.getLogger("pogo.treino")
LADO = 72


def _gravar(arq: Path, img: np.ndarray) -> None:
    try:
        arq.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".png", img)
        if ok:
            buf.tofile(str(arq))
    except Exception as e:  # noqa: BLE001 - coletar nunca pode derrubar o bot
        log.debug("Não gravei %s: %s", arq, e)


def _gravar_jpg(arq: Path, img: np.ndarray, escala: float = 0.5, qualidade: int = 85) -> None:
    try:
        arq.parent.mkdir(parents=True, exist_ok=True)
        menor = cv2.resize(img, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", menor, [cv2.IMWRITE_JPEG_QUALITY, qualidade])
        if ok:
            buf.tofile(str(arq))
    except Exception as e:  # noqa: BLE001
        log.debug("Não gravei %s: %s", arq, e)


def recorte(img: np.ndarray, x: int, y: int, lado: int = LADO) -> np.ndarray:
    """Recorte quadrado centrado em (x, y), com borda preta se encostar na beirada."""
    m = lado // 2
    borda = cv2.copyMakeBorder(img, m, m, m, m, cv2.BORDER_CONSTANT, value=(0, 0, 0))
    return borda[y:y + lado, x:x + lado].copy()


class Coletor:
    def __init__(self, ligado: bool, pasta: Path | None = None):
        self.ligado = ligado
        self.pasta = pasta or (caminhos.PASTA_PRINTS / "treino")

    def toque_mapa(self, corte: np.ndarray | None, tipo: str, abriu_encontro: bool) -> None:
        if not self.ligado or corte is None:
            return
        classe = "pokemon" if abriu_encontro else "nada"
        _gravar(self.pasta / "mapa" / classe / f"{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}_{tipo}.png",
                corte)

    def mapa_marcado(self, img: np.ndarray, candidatos: list, avatar: tuple[int, int], motivo: str) -> None:
        """Print do mapa com os candidatos marcados (para conferir Pokémon que passaram batido)."""
        if not self.ligado:
            return
        vis = img.copy()
        cv2.drawMarker(vis, (int(avatar[0]), int(avatar[1])), (255, 255, 0), cv2.MARKER_CROSS, 30, 2)
        for i, c in enumerate(candidatos):
            cv2.circle(vis, (c.x, c.y), 24, (0, 0, 255), 3)
            cv2.putText(vis, str(i + 1), (c.x + 20, c.y - 16), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
        _gravar_jpg(self.pasta / "cacadas" / f"{time.strftime('%Y%m%d_%H%M%S')}_{motivo}_{len(candidatos)}.jpg", vis)
        # cópia LIMPA em tamanho real para o rotulador (o usuário marca os Pokémon que o bot não viu)
        _gravar_jpg(self.pasta / "limpos" / f"{time.strftime('%Y%m%d_%H%M%S')}_{motivo}.jpg", img,
                    escala=1.0, qualidade=92)

    def arremesso(self, antes: np.ndarray, quadros: list[tuple[float, np.ndarray]], info: dict) -> None:
        """`quadros`: (segundos depois do arremesso, imagem). `info` vai no nome da pasta."""
        if not self.ligado or antes is None:
            return
        rotulo = "_".join(f"{k}{v}" for k, v in info.items())
        pasta = self.pasta / "arremessos" / f"{time.strftime('%Y%m%d_%H%M%S')}_{rotulo}"
        # metade do tamanho, JPG: ~20x menor que PNG cheio (coordenadas do nome são da tela inteira)
        _gravar_jpg(pasta / "antes.jpg", antes)
        if "x" in info and "y" in info:             # prova visual: onde o bot mirou
            mira = antes.copy()
            cv2.drawMarker(mira, (int(info["x"]), int(info["y"])), (0, 0, 255), cv2.MARKER_CROSS, 70, 6)
            cv2.circle(mira, (int(info["x"]), int(info["y"])), 40, (0, 0, 255), 4)
            _gravar_jpg(pasta / "mira.jpg", mira)
        for t, img in quadros:
            _gravar_jpg(pasta / f"t{int(t * 1000):04d}.jpg", img)
