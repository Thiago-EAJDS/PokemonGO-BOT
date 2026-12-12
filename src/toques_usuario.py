"""Escuta os toques REAIS na tela do Android (os cliques do usuário na janela do MuMu).

Os toques do bot entram por `input tap` (camada do Android) e não aparecem aqui; os do usuário
chegam pela tela de toque (/dev/input/eventN) e aparecem. Assim o bot pode aprender com os
toques do usuário: tocou num ponto do mapa e abriu encontro = aquele ponto era Pokémon.
"""
from __future__ import annotations

import logging
import queue
import subprocess
import threading
import time

log = logging.getLogger(__name__)


class OuvinteToques:
    def __init__(self, adb_exe: str, serial: str, dispositivo: str, porta_servidor: int = 5037):
        self.toques: queue.Queue[tuple[int, int, float]] = queue.Queue()
        self._cmd = [adb_exe, "-P", str(porta_servidor), "-s", serial, "shell", "getevent", "-l", dispositivo]
        self._proc: subprocess.Popen | None = None
        self._parar = False
        threading.Thread(target=self._rodar, name="ouvinte-toques", daemon=True).start()

    def _rodar(self) -> None:
        while not self._parar:
            try:
                self._proc = subprocess.Popen(self._cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                              text=True, bufsize=1)
                x = y = None
                inicio = None
                x0 = y0 = None
                assert self._proc.stdout is not None
                for linha in self._proc.stdout:
                    partes = linha.split()
                    if len(partes) < 3:
                        continue
                    cod, val = partes[-2], partes[-1]
                    if cod == "ABS_MT_POSITION_X":
                        x = int(val, 16)
                    elif cod == "ABS_MT_POSITION_Y":
                        y = int(val, 16)
                    elif cod == "ABS_MT_TRACKING_ID":
                        if val == "ffffffff":            # dedo levantou
                            if inicio is not None and x is not None and y is not None and x0 is not None:
                                curto = time.time() - inicio < 0.5
                                parado = abs(x - x0) < 25 and abs(y - y0) < 25
                                if curto and parado:      # toque (não arrasto nem toque longo)
                                    self.toques.put((x, y, time.time()))
                            inicio = None
                        else:
                            # a posição deste toque chega DEPOIS (no mesmo pacote): lê no SYN_REPORT
                            inicio, x0, y0 = time.time(), None, None
                    elif cod == "SYN_REPORT" and inicio is not None and x0 is None:
                        x0, y0 = x, y
                    if self._parar:
                        break
            except Exception as e:  # noqa: BLE001 - tenta de novo; sem isso o bot só não aprende
                log.debug("Ouvinte de toques: %s", e)
            time.sleep(2.0)

    def fechar(self) -> None:
        self._parar = True
        if self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass
