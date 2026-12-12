"""Módulo de dispositivo: conexão ADB com o MuMu, print, toque, arrasto e
controle do app do jogo. Coordenadas aqui são sempre em pixels reais do
emulador; a conversão de/para a resolução de calibração fica no Controle
(src/bot/controle.py)."""
from __future__ import annotations

import logging
import re
import subprocess
import time
from typing import Protocol

import numpy as np
from PIL import Image

log = logging.getLogger("pogo.dispositivo")

TECLA_VOLTAR = 4
TECLA_ENTER = 66


class ErroDispositivo(RuntimeError):
    pass


def texto_para_input(texto: str) -> str:
    """Prepara texto para `adb shell input text`: só ASCII, espaço vira %s e
    tudo vai entre aspas simples para o shell não interpretar * ! & ,"""
    if any(ord(c) > 127 for c in texto):
        raise ValueError(f"'input text' do Android não aceita acentos: {texto!r}")
    seguro = texto.replace("%", r"\%").replace(" ", "%s").replace("'", "")
    return f"'{seguro}'"


class DispositivoBase(Protocol):
    def conectar(self) -> None: ...
    def print(self) -> np.ndarray: ...
    def tocar(self, x: int, y: int) -> None: ...
    def arrastar(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None: ...
    def tecla(self, codigo: int) -> None: ...
    def digitar(self, texto: str) -> None: ...
    def abrir_jogo(self) -> None: ...
    def fechar_jogo(self) -> None: ...
    def jogo_em_primeiro_plano(self) -> bool: ...


class DispositivoADB:
    """Toques e controle do app por ADB. O print usa a captura rápida do MuMu
    (`captura`) quando disponível e cai para o ADB se ela falhar."""

    def __init__(self, host: str, porta: int, pacote: str, porta_servidor: int = 5037,
                 adb_exe: str = "adb", captura=None):
        if not porta:
            raise ErroDispositivo("Porta ADB não configurada (config.json > adb.porta).")
        self.serial = f"{host}:{porta}"
        self.pacote = pacote
        self.porta_servidor = porta_servidor
        self.adb_exe = adb_exe or "adb"
        self.captura = captura
        self._avisou_fallback = False
        self._dev = None

    # ------------------------------------------------------------ conexão
    def conectar(self, tentativas: int = 3) -> None:
        import adbutils

        cliente = adbutils.AdbClient(host="127.0.0.1", port=self.porta_servidor)
        ultimo_erro: Exception | None = None
        for i in range(tentativas):
            try:
                try:
                    cliente.connect(self.serial, timeout=10)
                except Exception as e:  # noqa: BLE001 - servidor ADB pode não estar rodando
                    if i == 0:
                        subprocess.run([self.adb_exe, "start-server"], capture_output=True, timeout=20)
                    raise e
                dev = cliente.device(serial=self.serial)
                if dev.get_state() == "device":
                    self._dev = dev
                    log.info("Conectado ao emulador %s", self.serial)
                    return
            except Exception as e:  # noqa: BLE001
                ultimo_erro = e
            time.sleep(2)
        raise ErroDispositivo(f"Não consegui conectar em {self.serial}: {ultimo_erro}")

    @property
    def dev(self):
        if self._dev is None:
            self.conectar()
        return self._dev

    def _com_reconexao(self, func, *args):
        try:
            return func(*args)
        except Exception as e:  # noqa: BLE001
            log.warning("Falha ADB (%s); reconectando", e)
            self._dev = None
            self.conectar()
            return func(*args)

    # ------------------------------------------------------------ tela
    def print(self) -> np.ndarray:
        """Print da tela em BGR (formato do OpenCV)."""
        if self.captura is not None:
            try:
                return self.captura.capturar()
            except Exception as e:  # noqa: BLE001
                if not self._avisou_fallback:
                    log.warning("Captura rápida do MuMu falhou (%s); usando print via ADB (lento).", e)
                    self._avisou_fallback = True
        return self.print_adb()

    def print_adb(self) -> np.ndarray:
        def _p():
            img = self.dev.screenshot()
            if not isinstance(img, Image.Image):
                raise ErroDispositivo(f"print inesperado do ADB: {type(img).__name__}")
            arr = np.asarray(img.convert("RGB"))
            return arr[:, :, ::-1].copy()
        return self._com_reconexao(_p)

    def tocar(self, x: int, y: int) -> None:
        self._com_reconexao(lambda: self.dev.shell(f"input tap {int(x)} {int(y)}"))

    def arrastar(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self._com_reconexao(lambda: self.dev.shell(
            f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(ms)}"))

    def tecla(self, codigo: int) -> None:
        self._com_reconexao(lambda: self.dev.shell(f"input keyevent {int(codigo)}"))

    def digitar(self, texto: str) -> None:
        """Digita texto ASCII no campo focado (o 'input text' do Android não
        aceita acentos)."""
        self._com_reconexao(lambda: self.dev.shell(f"input text {texto_para_input(texto)}"))

    # ------------------------------------------------------------ app
    def abrir_jogo(self) -> None:
        log.info("Abrindo o jogo (%s)", self.pacote)
        self._com_reconexao(lambda: self.dev.shell(
            f"monkey -p {self.pacote} -c android.intent.category.LAUNCHER 1"))

    def fechar_jogo(self) -> None:
        log.info("Fechando o jogo (%s)", self.pacote)
        self._com_reconexao(lambda: self.dev.shell(f"am force-stop {self.pacote}"))

    def jogo_em_primeiro_plano(self) -> bool:
        try:
            atual = self._com_reconexao(lambda: self.dev.app_current())
            return bool(atual and atual.package == self.pacote)
        except Exception as e:  # noqa: BLE001
            log.debug("app_current falhou: %s", e)
            # Sem certeza: não reinicia o jogo à toa.
            return True

    def tela_fisica(self) -> tuple[int, int] | None:
        """(largura, altura) física da tela do Android, via `wm size`."""
        saida = self._com_reconexao(lambda: self.dev.shell("wm size"))
        m = re.search(r"Physical size:\s*(\d+)x(\d+)", saida or "")
        return (int(m.group(1)), int(m.group(2))) if m else None

    def densidade(self) -> int | None:
        """DPI em uso (o override do `wm density`, se houver)."""
        saida = self._com_reconexao(lambda: self.dev.shell("wm density")) or ""
        m = re.search(r"Override density:\s*(\d+)", saida) or re.search(r"Physical density:\s*(\d+)", saida)
        return int(m.group(1)) if m else None

    def definir_densidade(self, dpi: int) -> None:
        log.info("Ajustando o DPI do Android para %d.", dpi)
        self._com_reconexao(lambda: self.dev.shell(f"wm density {int(dpi)}"))

    def pacotes_instalados(self, filtro: str = "") -> list[str]:
        saida = self._com_reconexao(lambda: self.dev.shell("pm list packages"))
        nomes = [l.replace("package:", "").strip() for l in saida.splitlines() if l.strip()]
        return [n for n in nomes if filtro.lower() in n.lower()]


def criar_dispositivo(cfg) -> "DispositivoADB":
    """Monta o dispositivo a partir do config: ADB do próprio MuMu (o ADB 37
    do platform-tools transfere dados muito devagar com o MuMu) e captura
    rápida pela DLL do MuMu, se habilitada e disponível."""
    from .captura_mumu import CapturaMuMu, localizar_adb_mumu, localizar_pasta_mumu

    pasta = localizar_pasta_mumu(cfg.get("mumu.pasta", "") or "")
    adb_exe = cfg.get("adb.executavel", "") or ""
    if not adb_exe:
        mumu_adb = localizar_adb_mumu(pasta)
        adb_exe = str(mumu_adb) if mumu_adb else "adb"
    captura = None
    if cfg.get("mumu.captura_rapida", True) and pasta:
        try:
            captura = CapturaMuMu(pasta, int(cfg.get("mumu.instancia", 0) or 0))
        except Exception as e:  # noqa: BLE001
            log.warning("Captura rápida do MuMu indisponível (%s); prints serão via ADB.", e)
    porta = cfg.get("adb.porta")
    return DispositivoADB(cfg.get("adb.host", "127.0.0.1"), int(porta) if porta else 0, cfg.get("jogo.pacote"),
                          int(cfg.get("adb.porta_servidor_adb", 5037)), adb_exe=adb_exe, captura=captura)
