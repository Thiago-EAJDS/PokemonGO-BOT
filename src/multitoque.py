"""Toques com VÁRIOS dedos ao mesmo tempo (o `input tap/swipe` do ADB só faz um).

Escreve eventos de toque do protocolo multitoque do Linux (tipo B) direto na tela de toque do
Android (/dev/input/eventN), por um canal `adb exec-in` que fica aberto. O usuário `shell` do
ADB pertence ao grupo `input`, então não precisa de root. Usado pela captura rápida (segurar o
botão de troca de bola com um dedo enquanto o outro joga a Pokébola).
"""
from __future__ import annotations

import logging
import struct
import subprocess
import time

log = logging.getLogger(__name__)

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
SYN_REPORT = 0
BTN_TOUCH = 0x14A
ABS_MT_SLOT, ABS_MT_TRACKING_ID = 0x2F, 0x39
ABS_MT_POSITION_X, ABS_MT_POSITION_Y = 0x35, 0x36


def evento(tipo: int, codigo: int, valor: int) -> bytes:
    """struct input_event de 64 bits: timeval (2 x int64, o kernel preenche), u16, u16, s32."""
    return struct.pack("<qqHHi", 0, 0, tipo, codigo, valor)


def achar_tela_de_toque(adb_exe: str, serial: str, porta_servidor: int = 5037) -> str | None:
    """Procura o dispositivo de entrada com multitoque (ABS_MT_SLOT) e toque direto."""
    try:
        saida = subprocess.run([adb_exe, "-P", str(porta_servidor), "-s", serial, "shell", "getevent -pl"],
                               capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("Não consegui listar os dispositivos de entrada: %s", e)
        return None
    atual, tem_mt = None, False
    for linha in saida.splitlines():
        if linha.startswith("add device"):
            if atual and tem_mt:
                return atual
            atual, tem_mt = linha.split(":", 1)[1].strip(), False
        elif "ABS_MT_SLOT" in linha:
            tem_mt = True
    return atual if atual and tem_mt else None


class Multitoque:
    def __init__(self, adb_exe: str, serial: str, dispositivo: str, porta_servidor: int = 5037):
        self.dispositivo = dispositivo
        self._proc = subprocess.Popen(
            [adb_exe, "-P", str(porta_servidor), "-s", serial, "exec-in", f"cat > {dispositivo}"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._id = 100
        self._dedos_na_tela = 0

    def _enviar(self, *eventos: bytes) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(b"".join(eventos) + evento(EV_SYN, SYN_REPORT, 0))
        self._proc.stdin.flush()

    def descer(self, slot: int, x: int, y: int) -> None:
        self._id += 1
        evs = [evento(EV_ABS, ABS_MT_SLOT, slot), evento(EV_ABS, ABS_MT_TRACKING_ID, self._id),
               evento(EV_ABS, ABS_MT_POSITION_X, int(x)), evento(EV_ABS, ABS_MT_POSITION_Y, int(y))]
        if self._dedos_na_tela == 0:
            evs.append(evento(EV_KEY, BTN_TOUCH, 1))
        self._dedos_na_tela += 1
        self._enviar(*evs)

    def mover(self, slot: int, x: int, y: int) -> None:
        self._enviar(evento(EV_ABS, ABS_MT_SLOT, slot), evento(EV_ABS, ABS_MT_POSITION_X, int(x)),
                     evento(EV_ABS, ABS_MT_POSITION_Y, int(y)))

    def subir(self, slot: int) -> None:
        evs = [evento(EV_ABS, ABS_MT_SLOT, slot), evento(EV_ABS, ABS_MT_TRACKING_ID, -1)]
        self._dedos_na_tela = max(0, self._dedos_na_tela - 1)
        if self._dedos_na_tela == 0:
            evs.append(evento(EV_KEY, BTN_TOUCH, 0))
        self._enviar(*evs)

    def arrastar(self, slot: int, x1: float, y1: float, x2: float, y2: float, ms: float,
                 passo_ms: float = 8.0, soltar: bool = True) -> None:
        """Arrasto com o dedo `slot` em `ms` milissegundos (velocidade constante)."""
        n = max(2, int(ms / passo_ms))
        t0 = time.perf_counter()
        self.descer(slot, x1, y1)
        for i in range(1, n + 1):
            alvo = t0 + (ms / 1000.0) * i / n
            espera = alvo - time.perf_counter()
            if espera > 0:
                time.sleep(espera)
            self.mover(slot, x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n)
        if soltar:
            self.subir(slot)

    def tocar(self, slot: int, x: int, y: int, ms: float = 40) -> None:
        self.descer(slot, x, y)
        time.sleep(ms / 1000.0)
        self.subir(slot)

    def fechar(self) -> None:
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
            self._proc.terminate()
        except OSError:
            pass
