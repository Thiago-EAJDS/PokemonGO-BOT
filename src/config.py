"""Configuração em JSON.

config.exemplo.json define todas as chaves e os valores padrão.
config.json guarda os valores do usuário; chaves ausentes nele caem no padrão.
"""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any

from . import caminhos


def mesclar(base: dict, por_cima: dict) -> dict:
    """Mescla recursiva: valores de `por_cima` vencem; dicts são combinados."""
    out = copy.deepcopy(base)
    for k, v in por_cima.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = mesclar(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _ler_json(arq: Path) -> dict:
    return json.loads(arq.read_text(encoding="utf-8"))


def completar_config(arq_config: Path | None = None, arq_exemplo: Path | None = None) -> list[str]:
    """Acrescenta ao config.json as chaves do exemplo que faltam, sem mexer
    nos valores já definidos. Retorna a lista de chaves adicionadas."""
    arq_config = arq_config or caminhos.ARQ_CONFIG
    arq_exemplo = arq_exemplo or caminhos.ARQ_CONFIG_EXEMPLO
    exemplo = _ler_json(arq_exemplo)
    atual = _ler_json(arq_config) if arq_config.exists() else {}
    adicionadas: list[str] = []

    def preencher(dst: dict, src: dict, prefixo: str) -> None:
        for k, v in src.items():
            if k not in dst:
                dst[k] = copy.deepcopy(v)
                adicionadas.append(prefixo + k)
            elif isinstance(v, dict) and isinstance(dst[k], dict):
                preencher(dst[k], v, prefixo + k + ".")

    preencher(atual, exemplo, "")
    if adicionadas or not arq_config.exists():
        arq_config.write_text(json.dumps(atual, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return adicionadas


class Config:
    """Acesso por caminho pontuado: cfg.get("captura.bola")."""

    def __init__(self, dados: dict, arquivo: Path | None = None):
        self._dados = dados
        self._arquivo = arquivo
        self._trava = threading.RLock()

    @classmethod
    def carregar(cls, arq_config: Path | None = None, arq_exemplo: Path | None = None) -> "Config":
        arq_config = arq_config or caminhos.ARQ_CONFIG
        arq_exemplo = arq_exemplo or caminhos.ARQ_CONFIG_EXEMPLO
        padrao = _ler_json(arq_exemplo)
        usuario = _ler_json(arq_config) if arq_config.exists() else {}
        return cls(mesclar(padrao, usuario), arq_config)

    @classmethod
    def de_dict(cls, dados: dict, base: dict | None = None) -> "Config":
        padrao = base if base is not None else _ler_json(caminhos.ARQ_CONFIG_EXEMPLO)
        return cls(mesclar(padrao, dados), None)

    def get(self, caminho: str, padrao: Any = None) -> Any:
        with self._trava:
            no: Any = self._dados
            for parte in caminho.split("."):
                if not isinstance(no, dict) or parte not in no:
                    return padrao
                no = no[parte]
            return copy.deepcopy(no)

    def set(self, caminho: str, valor: Any) -> None:
        with self._trava:
            partes = caminho.split(".")
            no = self._dados
            for parte in partes[:-1]:
                no = no.setdefault(parte, {})
            no[partes[-1]] = valor

    def dados(self) -> dict:
        with self._trava:
            return copy.deepcopy(self._dados)

    def salvar(self) -> None:
        if not self._arquivo:
            return
        with self._trava:
            tmp = self._arquivo.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self._arquivo)
