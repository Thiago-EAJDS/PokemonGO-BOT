"""Controle do emulador MuMu pelo MuMuManager.exe (linha de comando oficial):
saber se a instância está pronta, abrir e reiniciar. Usado para o bot se
recuperar sozinho quando o MuMu cai (ex.: tempo limite do driver de vídeo)."""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

log = logging.getLogger("pogo.emulador")


class Emulador:
    def __init__(self, manager: Path, instancia: int = 0):
        self.manager = Path(manager)
        self.instancia = int(instancia)

    def _rodar(self, *args: str, timeout: float = 60) -> str:
        r = subprocess.run([str(self.manager), *args], capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return r.stdout

    def info(self) -> dict | None:
        """Estado da instância (player_state, is_android_started...) ou None."""
        try:
            dados = json.loads(self._rodar("info", "-v", str(self.instancia), timeout=30) or "null")
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            log.debug("MuMuManager info falhou: %s", e)
            return None
        if isinstance(dados, dict) and str(self.instancia) in dados:   # formato de "-v all"
            dados = dados[str(self.instancia)]
        return dados if isinstance(dados, dict) else None

    @staticmethod
    def pronto(info: dict | None) -> bool:
        return bool(info and info.get("player_state") == "start_finished" and info.get("is_android_started"))

    @staticmethod
    def processo_aberto(info: dict | None) -> bool:
        return bool(info and info.get("is_process_started"))

    def resolucao(self) -> tuple[int, int, float] | None:
        """(largura, altura, dpi) configurados na instância, ou None se não der para ler."""
        try:
            d = json.loads(self._rodar("setting", "-v", str(self.instancia), "-k", "resolution_width",
                                       "-k", "resolution_height", "-k", "resolution_dpi", timeout=30) or "null")
            return int(float(d["resolution_width"])), int(float(d["resolution_height"])), float(d["resolution_dpi"])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
            log.debug("MuMuManager setting falhou: %s", e)
            return None

    def abrir(self) -> None:
        log.warning("Abrindo o MuMu (instância %d).", self.instancia)
        self._rodar("control", "-v", str(self.instancia), "launch")

    def reiniciar(self) -> None:
        log.warning("Reiniciando o MuMu (instância %d).", self.instancia)
        self._rodar("control", "-v", str(self.instancia), "restart")


def criar_emulador(cfg) -> Emulador | None:
    """Emulador a partir do config, ou None se o MuMuManager.exe não for achado."""
    from .captura_mumu import localizar_pasta_mumu

    pasta = localizar_pasta_mumu(cfg.get("mumu.pasta", "") or "")
    if not pasta:
        return None
    for rel in ("nx_main/MuMuManager.exe", "shell/MuMuManager.exe"):
        if (pasta / rel).exists():
            return Emulador(pasta / rel, int(cfg.get("mumu.instancia", 0) or 0))
    achados = sorted(pasta.glob("**/MuMuManager.exe"))
    return Emulador(achados[0], int(cfg.get("mumu.instancia", 0) or 0)) if achados else None
