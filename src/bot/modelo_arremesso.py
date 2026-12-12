"""Modelo de aprendizado do arremesso (regressão): distância até o Pokémon -> velocidade do arrasto.

Cada arremesso vira um exemplo com o resultado:
  - acertou -> a velocidade usada era a certa para aquela distância;
  - curto   -> a certa era MAIOR (alvo = usada + passo);
  - longo   -> a certa era MENOR (alvo = usada - passo).
A cada previsão o modelo é reajustado (mínimos quadrados ponderados, polinômio de grau 2 na
distância, exemplos recentes pesam mais). A exploração é um ruído pequeno que diminui com o
número de exemplos perto daquela distância. Os exemplos ficam no banco (persistem entre sessões).
"""
from __future__ import annotations

import json
import math
import random

import numpy as np

CHAVE = "modelo_arremesso:exemplos"
RESULTADOS = ("acertou", "curto", "longo")


class ModeloArremesso:
    def __init__(self, banco, passo: float = 0.35, maximo: int = 600, padrao: float = 3.2,
                 limites: tuple[float, float] = (2.0, 5.5), aleatorio: random.Random | None = None):
        self.banco = banco
        self.passo = passo
        self.maximo = maximo
        self.padrao = padrao
        self.limites = limites
        self.rng = aleatorio or random.Random()
        bruto = banco.obter(CHAVE, "") if banco is not None else ""
        try:
            self.exemplos: list[list] = json.loads(bruto) if bruto else []
        except ValueError:
            self.exemplos = []

    # ------------------------------------------------------------------ dados
    def registrar(self, dist: float, vel: float, resultado: str, altura: float | None = None) -> None:
        if resultado not in RESULTADOS:
            return                      # esquiva / indefinido: não ensina nada
        ex = [round(float(dist), 1), round(float(vel), 3), resultado]
        if altura:
            ex.append(int(altura))      # tamanho do Pokémon na tela
        self.exemplos.append(ex)
        self.exemplos = self.exemplos[-self.maximo:]
        if self.banco is not None:
            self.banco.guardar(CHAVE, json.dumps(self.exemplos))

    def _alvos(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        d, y, w = [], [], []
        n = len(self.exemplos)
        for i, ex in enumerate(self.exemplos):
            dist, vel, res = ex[0], ex[1], ex[2]
            alvo = vel if res == "acertou" else vel + self.passo if res == "curto" else vel - self.passo
            d.append(dist / 1000.0)
            y.append(alvo)
            recencia = 0.5 + 0.5 * (i + 1) / n          # recentes pesam até 2x mais
            w.append(recencia * (1.5 if res == "acertou" else 1.0))
        return np.array(d), np.array(y), np.array(w)

    # --------------------------------------------------------------- previsão
    def coeficientes(self) -> np.ndarray | None:
        if len(self.exemplos) < 5:
            return None
        d, y, w = self._alvos()
        grau = 2 if len(self.exemplos) >= 30 and np.ptp(d) > 0.15 else 1 if np.ptp(d) > 0.05 else 0
        X = np.vander(d, grau + 1, increasing=True)
        # regularização leve (ridge) para não oscilar com poucos exemplos
        lam = 0.05 * np.eye(grau + 1)
        lam[0, 0] = 0.0
        W = np.diag(w)
        try:
            return np.linalg.solve(X.T @ W @ X + lam, X.T @ W @ y)
        except np.linalg.LinAlgError:
            return None

    def prever(self, dist: float, altura: float | None = None) -> float:
        c = self.coeficientes()
        if c is None:
            return self.padrao
        v = float(sum(ci * (dist / 1000.0) ** k for k, ci in enumerate(c)))
        # MEMÓRIA: arremessos em Pokémon de distância e TAMANHO parecidos valem mais que a média
        # geral (o 2º Snorlax usa o que o 1º ensinou, em vez de recalibrar do zero)
        local, peso = self._memoria(dist, altura)
        if local is not None:
            a = min(1.0, peso / 3.0)
            v = a * local + (1 - a) * v
        return min(self.limites[1], max(self.limites[0], v))

    def _memoria(self, dist: float, altura: float | None) -> tuple[float | None, float]:
        n = len(self.exemplos)
        soma = soma_p = 0.0
        for i, ex in enumerate(self.exemplos):
            d, vel, res = ex[0], ex[1], ex[2]
            w = math.exp(-((d - dist) / 60.0) ** 2)
            if altura and len(ex) > 3:
                w *= math.exp(-((ex[3] - altura) / max(25.0, altura * 0.25)) ** 2)
            elif altura:
                w *= 0.3                  # exemplo antigo, sem tamanho: vale menos
            if w < 0.05:
                continue
            w *= (0.5 + 0.5 * (i + 1) / n) * (1.5 if res == "acertou" else 1.0)
            alvo = vel if res == "acertou" else vel + self.passo if res == "curto" else vel - self.passo
            soma += w * alvo
            soma_p += w
        return (soma / soma_p, soma_p) if soma_p > 0 else (None, 0.0)

    def vizinhos(self, dist: float, raio: float = 80.0) -> int:
        return sum(1 for e in self.exemplos if abs(e[0] - dist) <= raio)

    def escolher(self, dist: float, altura: float | None = None) -> tuple[float, float]:
        """(velocidade a usar, ruído de exploração aplicado)."""
        base = self.prever(dist, altura)
        sigma = max(0.05, 0.4 / math.sqrt(1 + self.vizinhos(dist)))
        ruido = self.rng.gauss(0.0, sigma)
        v = min(self.limites[1], max(self.limites[0], base + ruido))
        return v, ruido

    def confianca(self, dist: float, altura: float | None) -> tuple[int, float]:
        """(quantos arremessos parecidos — distância e tamanho —, taxa de acerto deles)."""
        parecidos = [e for e in self.exemplos if abs(e[0] - dist) <= 60 and
                     (not altura or (len(e) > 3 and abs(e[3] - altura) <= max(25, altura * 0.25)))]
        parecidos = parecidos[-20:]
        if not parecidos:
            return 0, 0.0
        return len(parecidos), sum(1 for e in parecidos if e[2] == "acertou") / len(parecidos)

    def taxa_recente(self, n: int = 30) -> float | None:
        ult = self.exemplos[-n:]
        return sum(1 for e in ult if e[2] == "acertou") / len(ult) if ult else None
