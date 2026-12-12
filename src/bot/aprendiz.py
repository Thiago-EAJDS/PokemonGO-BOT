"""Aprendizado do arremesso: qual força acerta cada espécie.

Pokémon maiores ou mais longe da câmera pedem arremessos mais fortes. Para cada
espécie (e um geral, para quem ainda não tem histórico) guardamos acertos e
tentativas de cada força candidata. A escolha usa a melhor taxa (com um
"empurrão" para forças pouco testadas) e, às vezes, explora outra. A memória
fica no banco (chave/valor) e sobrevive a reinícios.
"""
from __future__ import annotations

import json
import random

FORCAS = (0.75, 0.9, 0.6, 1.05, 0.5, 1.2)
# Velocidade do arrasto (px/ms na resolução da calibração). O alcance do arremesso no jogo vem
# da velocidade: em 2026-11-17, 32 de 37 erros a ~2,4 px/ms caíram CURTOS; acertos antigos ~2,7.
VELOCIDADES = (2.8, 3.1, 2.5, 3.4, 3.8, 4.2)
GERAL = "*"


class AprendizArremesso:
    def __init__(self, banco, explorar: float = 0.1, aleatorio: random.Random | None = None,
                 opcoes: tuple = FORCAS, prefixo: str = "arremesso"):
        self.banco = banco
        self.explorar = explorar
        self.rng = aleatorio or random.Random()
        self.opcoes = tuple(opcoes)
        self.prefixo = prefixo
        self._cache: dict[str, dict[str, list[int]]] = {}

    @staticmethod
    def _chave(especie: str) -> str:
        return (especie or "").strip().lower() or GERAL

    def _stats(self, especie: str) -> dict[str, list[int]]:
        k = self._chave(especie)
        if k not in self._cache:
            try:
                bruto = self.banco.obter(f"{self.prefixo}:{k}", "") or ""
                self._cache[k] = json.loads(bruto) if bruto else {}
            except (ValueError, TypeError):
                self._cache[k] = {}
        return self._cache[k]

    @staticmethod
    def _nota(st: list[int]) -> float:
        acertos, tentativas = st
        return (acertos + 1) / (tentativas + 2)       # média com prior 50%

    def escolher(self, especie: str = "") -> float:
        if self.rng.random() < self.explorar:
            return self.rng.choice(self.opcoes)
        for k in (especie, GERAL):
            st = self._stats(k)
            if sum(v[1] for v in st.values()) >= 3:
                melhor = max(self.opcoes, key=lambda f: self._nota(st.get(str(f), [0, 0])))
                return melhor
        return self.opcoes[0]

    def registrar(self, especie: str, forca: float, acertou: bool) -> None:
        for k in {self._chave(especie), GERAL}:
            st = self._stats(k)
            v = st.setdefault(str(forca), [0, 0])
            v[0] += int(bool(acertou))
            v[1] += 1
            try:
                self.banco.guardar(f"{self.prefixo}:{k}", json.dumps(st))
            except Exception:  # noqa: BLE001 - aprender não pode derrubar a captura
                pass

    def resumo(self, especie: str = "") -> str:
        st = self._stats(especie)
        return ", ".join(f"{f}: {a}/{t}" for f, (a, t) in sorted(st.items())) or "sem histórico"


class AprendizToques:
    """Recompensa por toque no mapa. Cada mancha detectada tem um "tipo" (faixa de cor +
    tamanho). Toque que abre um encontro = recompensa (acerto); toque que não abre nada,
    ou abre outra coisa (pokéstop, ginásio) = sem recompensa. Tipos que dão Pokémon passam
    na frente; tipos que nunca dão (pokéstop girado, pedaço de rua) são ignorados."""

    def __init__(self, banco, minimo_para_ignorar: int = 8, nota_para_ignorar: float = 0.12):
        self.banco = banco
        self.minimo = minimo_para_ignorar
        self.corte = nota_para_ignorar
        self._cache: dict[str, list[int]] = {}

    def _st(self, tipo: str) -> list[int]:
        if tipo not in self._cache:
            try:
                bruto = self.banco.obter(f"toque:{tipo}", "") or ""
                self._cache[tipo] = json.loads(bruto) if bruto else [0, 0]
            except (ValueError, TypeError):
                self._cache[tipo] = [0, 0]
        return self._cache[tipo]

    def nota(self, tipo: str) -> float:
        acertos, tentativas = self._st(tipo)
        return (acertos + 1) / (tentativas + 2)

    def ignorar(self, tipo: str) -> bool:
        return self._st(tipo)[1] >= self.minimo and self.nota(tipo) < self.corte

    def registrar(self, tipo: str, recompensa: bool) -> None:
        st = self._st(tipo)
        st[0] += int(bool(recompensa))
        st[1] += 1
        try:
            self.banco.guardar(f"toque:{tipo}", json.dumps(st))
        except Exception:  # noqa: BLE001
            pass

    def ordenar(self, candidatos: list) -> list:
        """Tira os tipos sem futuro e ordena por distância ponderada pela chance de dar Pokémon."""
        bons = [c for c in candidatos if not self.ignorar(c.tipo())]
        return sorted(bons, key=lambda c: c.distancia / (0.25 + self.nota(c.tipo())))
