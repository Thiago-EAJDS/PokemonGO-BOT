"""Classificador "é Pokémon?" para as manchas do mapa, treinado com os próprios toques do bot.

Dados: prints/treino/mapa/pokemon/*.png (toque abriu encontro) e .../nada/*.png (não abriu).
Modelo: regressão logística em numpy (sem dependência nova) sobre características simples
do recorte 72x72: cores (matiz ponderado pela saturação), quanto há de branco/ciano/roxo,
brilho, saturação e quantidade de bordas. Salvo em dados/modelo_pokemon.json.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import cv2
import numpy as np

from .. import caminhos

log = logging.getLogger("pogo.classificador")
ARQ_MODELO = caminhos.PASTA_DADOS / "modelo_pokemon.json"


def caracteristicas(corte: np.ndarray) -> np.ndarray:
    """Vetor de características de um recorte BGR (qualquer tamanho; usa o miolo)."""
    img = cv2.resize(corte, (72, 72))
    miolo = img[12:60, 12:60]
    hsv = cv2.cvtColor(miolo, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.float32)
    H, S, V = hsv[:, 0], hsv[:, 1] / 255.0, hsv[:, 2] / 255.0
    hist = np.bincount((H // 15).astype(int), weights=S, minlength=12)[:12]
    hist = hist / (hist.sum() + 1e-6)
    branco = np.mean((S < 0.18) & (V > 0.78))
    ciano = np.mean((H >= 85) & (H <= 102) & (S > 0.45) & (V > 0.78))
    roxo = np.mean((H >= 125) & (H <= 170) & (S > 0.15) & (V > 0.5))
    escuro = np.mean(V < 0.25)
    cinza = cv2.cvtColor(miolo, cv2.COLOR_BGR2GRAY)
    bordas = np.mean(cv2.Canny(cinza, 60, 140) > 0)
    contraste = float(cinza.std()) / 64.0
    return np.concatenate([hist, [S.mean(), S.std(), V.mean(), V.std(), branco, ciano, roxo, escuro,
                                  bordas, contraste]]).astype(np.float32)


ARQ_REDE = caminhos.PASTA_DADOS / "modelos" / "mobilenetv2-12.onnx"
_REDE = None
_MEDIA_IMAGENET = np.array([0.485, 0.456, 0.406], np.float32).reshape(1, 3, 1, 1)
_DESVIO_IMAGENET = np.array([0.229, 0.224, 0.225], np.float32).reshape(1, 3, 1, 1)


def rede_disponivel() -> bool:
    return ARQ_REDE.exists()


def caracteristicas_rede(cortes: list) -> np.ndarray:
    """Rede neural de visão pré-treinada (MobileNetV2, ImageNet) rodando no OpenCV: cada recorte
    vira uma "impressão" de 1000 números que descreve FORMAS, não só cores. Em lote (rápido)."""
    global _REDE
    if _REDE is None:
        _REDE = cv2.dnn.readNetFromONNX(np.frombuffer(ARQ_REDE.read_bytes(), np.uint8))  # aceita pasta com acento
    saidas = []
    for i in range(0, len(cortes), 64):
        blob = cv2.dnn.blobFromImages(cortes[i:i + 64], 1 / 255.0, (128, 128), swapRB=True)
        _REDE.setInput((blob - _MEDIA_IMAGENET) / _DESVIO_IMAGENET)
        saidas.append(_REDE.forward())
    return np.vstack(saidas).astype(np.float32) if saidas else np.zeros((0, 1000), np.float32)


def _extrair(cortes: list, tipo: str) -> np.ndarray:
    if tipo == "rede":
        return caracteristicas_rede(cortes)
    return np.array([caracteristicas(c) for c in cortes], np.float32)


class Classificador:
    def __init__(self, pesos: np.ndarray, vies: float, media: np.ndarray, desvio: np.ndarray, info: dict):
        self.pesos, self.vies, self.media, self.desvio, self.info = pesos, vies, media, desvio, info

    @property
    def tipo(self) -> str:
        return self.info.get("tipo", "cor")

    def probabilidades(self, cortes: list) -> np.ndarray:
        if not cortes:
            return np.zeros(0, np.float32)
        x = (_extrair(cortes, self.tipo) - self.media) / self.desvio
        return 1.0 / (1.0 + np.exp(-(x @ self.pesos + self.vies)))

    def probabilidade(self, corte: np.ndarray) -> float:
        return float(self.probabilidades([corte])[0])

    def salvar(self, arq: Path = ARQ_MODELO) -> None:
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(json.dumps({"pesos": self.pesos.tolist(), "vies": self.vies, "media": self.media.tolist(),
                                   "desvio": self.desvio.tolist(), "info": self.info}), encoding="utf-8")

    @classmethod
    def carregar(cls, arq: Path = ARQ_MODELO) -> "Classificador | None":
        if not arq.exists():
            return None
        try:
            d = json.loads(arq.read_text(encoding="utf-8"))
            return cls(np.array(d["pesos"], np.float32), float(d["vies"]), np.array(d["media"], np.float32),
                       np.array(d["desvio"], np.float32), d.get("info", {}))
        except (ValueError, KeyError) as e:
            log.warning("Modelo do detector inválido (%s); ignorando.", e)
            return None


def avaliar(pasta: Path | None = None, rodadas: int = 5, semente: int = 0) -> dict:
    """Acerto em dados que o modelo NÃO viu (80% treino / 20% prova, várias rodadas)."""
    X, Y = _dados(pasta)
    rng = np.random.default_rng(semente)
    acertos, precisoes, revocacoes = [], [], []
    for _ in range(rodadas):
        idx = rng.permutation(len(Y))
        corte = int(len(Y) * 0.8)
        tr, te = idx[:corte], idx[corte:]
        m = _ajustar(X[tr], Y[tr])
        p = 1 / (1 + np.exp(-(((X[te] - m.media) / m.desvio) @ m.pesos + m.vies))) >= 0.5
        y = Y[te] == 1
        acertos.append(np.mean(p == y))
        precisoes.append(np.sum(p & y) / max(1, np.sum(p)))       # dos "é Pokémon", quantos eram
        revocacoes.append(np.sum(p & y) / max(1, np.sum(y)))      # dos Pokémon, quantos achou
    return {"exemplos": int(len(Y)), "pokemon": int(Y.sum()), "acerto": round(float(np.mean(acertos)), 3),
            "precisao": round(float(np.mean(precisoes)), 3), "revocacao": round(float(np.mean(revocacoes)), 3)}


def _dados(pasta: Path | None = None, tipo: str = "cor") -> tuple[np.ndarray, np.ndarray]:
    pasta = pasta or (caminhos.PASTA_PRINTS / "treino" / "mapa")
    imgs, ys = [], []
    for classe, y in (("pokemon", 1.0), ("nada", 0.0)):
        for arq in sorted((pasta / classe).glob("*.png")):
            img = cv2.imdecode(np.fromfile(str(arq), np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                imgs.append(img)
                ys.append(y)
    X, Y = _extrair(imgs, tipo) if imgs else np.zeros((0, 1)), np.array(ys, np.float32)
    if len(X) < 10 or Y.min() == Y.max():
        raise ValueError(f"dados insuficientes: {len(X)} exemplos, {int(Y.sum()) if len(Y) else 0} Pokémon")
    return X, Y


def _ajustar(X: np.ndarray, Y: np.ndarray, epocas: int = 3000, l2: float = 0.01) -> Classificador:
    media, desvio = X.mean(0), X.std(0) + 1e-6
    Xn = (X - media) / desvio
    peso_amostra = np.where(Y == 1, 0.5 / max(Y.mean(), 1e-6), 0.5 / max(1 - Y.mean(), 1e-6))
    w, b = np.zeros(X.shape[1], np.float32), 0.0
    for _ in range(epocas):
        p = 1 / (1 + np.exp(-(Xn @ w + b)))
        g = (p - Y) * peso_amostra
        w -= 0.1 * (Xn.T @ g / len(Y) + l2 * w)
        b -= 0.1 * float(g.mean())
    return Classificador(w, b, media, desvio, {})


def treinar(pasta: Path | None = None, epocas: int = 3000, l2: float = 0.01,
            tipo: str | None = None) -> Classificador:
    """Treina com prints/treino/mapa. Classes desbalanceadas recebem pesos iguais. Com a rede
    neural disponível, usa as "impressões" dela (acha bem mais Pokémon, ver avaliar)."""
    tipo = tipo or ("rede" if rede_disponivel() else "cor")
    if tipo == "rede":
        epocas, l2 = min(epocas, 1500), max(l2, 0.1)
    X, Y = _dados(pasta, tipo)
    m = _ajustar(X, Y, epocas, l2)
    p = 1 / (1 + np.exp(-(((X - m.media) / m.desvio) @ m.pesos + m.vies)))
    m.info = {"tipo": tipo, "exemplos": int(len(Y)), "pokemon": int(Y.sum()),
              "acerto_treino": round(float(np.mean((p >= 0.5) == (Y == 1))), 3)}
    log.info("Detector treinado: %s", m.info)
    return m
