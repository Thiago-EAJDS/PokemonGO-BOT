"""Checagem silenciosa do ambiente (roda em segundo plano na janela).

Faz sozinha o que dá para fazer sem perguntar (achar a pasta do MuMu, descobrir a porta ADB da
instância) e só devolve avisos do que precisa de uma ação da pessoa. Nunca muda nada no MuMu.
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import caminhos

log = logging.getLogger("pogo.diagnostico")

URL_MUMU = "https://www.mumuplayer.com/"
RESOLUCOES_OK = {(1280, 720), (720, 1280)}
DPI_OK = 240


@dataclass(frozen=True)
class Aviso:
    chave: str
    texto: str
    acao: str = ""          # "link_mumu", "calibrar" ou "" (só texto)
    rotulo_acao: str = ""


@dataclass
class Resultado:
    avisos: list[Aviso]
    ajustes: dict          # caminho do config -> valor (gravados sem perguntar)
    jogo_ok: bool = False  # Pokémon GO confirmado no MuMu (não precisa checar de novo)


def _tesseract_disponivel() -> bool:
    return ((caminhos.PASTA_TESSERACT / "tesseract.exe").exists() or bool(shutil.which("tesseract"))
            or Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe").exists())


def _calibracao_minima() -> bool:
    from .visao.calibracao import Calibracao
    return bool(Calibracao().tela("mapa"))


def diagnosticar(cfg, *, checar_jogo: bool = True,
                 localizar: Callable | None = None,
                 criar_emulador: Callable | None = None,
                 criar_dispositivo: Callable | None = None,
                 tesseract_ok: Callable[[], bool] = _tesseract_disponivel,
                 calibracao_ok: Callable[[], bool] = _calibracao_minima) -> Resultado:
    if localizar is None:
        from .captura_mumu import localizar_pasta_mumu as localizar
    if criar_emulador is None:
        from .emulador import criar_emulador
    if criar_dispositivo is None:
        from .dispositivo import criar_dispositivo

    avisos: list[Aviso] = []
    ajustes: dict = {}
    jogo_ok = False

    if not tesseract_ok():
        avisos.append(Aviso("tesseract", "Tesseract (leitura de texto) não encontrado. Baixe o pacote do "
                                         "PokemonGO-BOT de novo ou instale o Tesseract com português."))
    try:
        if not calibracao_ok():
            avisos.append(Aviso("calibracao", "Falta calibrar a tela do mapa.", "calibrar", "Calibrar"))
    except Exception as e:  # noqa: BLE001
        log.debug("calibração ilegível: %s", e)

    pasta = localizar(cfg.get("mumu.pasta", "") or "")
    if not pasta:
        avisos.append(Aviso("mumu_ausente", "MuMu Player não encontrado neste computador.",
                            "link_mumu", "Baixar MuMu"))
        return Resultado(avisos, ajustes)
    if not cfg.get("mumu.pasta"):
        ajustes["mumu.pasta"] = str(pasta)

    emu = criar_emulador(cfg)
    if emu is None:
        return Resultado(avisos, ajustes)
    info = emu.info()

    porta = (info or {}).get("adb_port")
    try:
        porta = int(porta) if porta else None
    except (TypeError, ValueError):
        porta = None
    if porta and porta != cfg.get("adb.porta"):
        ajustes["adb.porta"] = porta

    res = emu.resolucao()
    if res:
        larg, alt, dpi = res
        if (larg, alt) not in RESOLUCOES_OK or round(dpi) != DPI_OK:
            avisos.append(Aviso("resolucao", f"O MuMu está em {larg} x {alt}, DPI {round(dpi)}. A calibração pronta "
                                             "é para 1280 x 720, DPI 240 (MuMu > Configurações > Exibição > "
                                             "Tablet). Mude e reinicie o MuMu."))

    if emu.pronto(info):
        pacote = cfg.get("jogo.pacote", "com.nianticlabs.pokemongo")
        try:
            # só consultas leves: sem a captura rápida pela DLL (não disputa o MuMu com o bot)
            disp = criar_dispositivo(_ConfigComAjustes(cfg, {**ajustes, "mumu.captura_rapida": False}))
            disp.conectar(tentativas=1)
            if checar_jogo:
                saida = disp.dev.shell(f"pm path {pacote}") or ""
                if "package:" in saida:
                    jogo_ok = True
                else:
                    avisos.append(Aviso("jogo_ausente", "Pokémon GO (PGSharp) não está instalado no MuMu. Instale "
                                                        "o PGSharp no MuMu e faça login na conta."))
            idioma = idioma_android(disp)
            if idioma and not idioma.lower().startswith("pt"):
                avisos.append(Aviso("idioma", f"O Android do MuMu está em '{idioma}'. O bot lê os textos do jogo "
                                              "em português: mude o idioma em MuMu > Configurações do Android > "
                                              "Sistema > Idiomas para Português e reabra o jogo."))
        except Exception as e:  # noqa: BLE001
            log.debug("ADB indisponível na checagem: %s", e)
            avisos.append(Aviso("adb", f"O MuMu está aberto, mas o ADB não respondeu na porta "
                                       f"{ajustes.get('adb.porta', cfg.get('adb.porta'))}. Ligue o ADB em "
                                       "MuMu > Configurações > Outros."))
    return Resultado(avisos, ajustes, jogo_ok)


def idioma_android(disp) -> str:
    """Idioma do Android (o Pokémon GO usa o do sistema). Vazio se o aparelho não informar."""
    for prop in ("persist.sys.locale", "persist.sys.language", "ro.product.locale"):
        try:
            v = (disp.dev.shell(f"getprop {prop}") or "").strip()
        except Exception:  # noqa: BLE001
            v = ""
        if v:
            return v
    return ""


class _ConfigComAjustes:
    """Leitura do config com os ajustes ainda não gravados por cima (para conectar já na porta certa)."""

    def __init__(self, cfg, ajustes: dict):
        self._cfg, self._ajustes = cfg, ajustes

    def get(self, caminho: str, padrao=None):
        if caminho in self._ajustes:
            return self._ajustes[caminho]
        return self._cfg.get(caminho, padrao)

