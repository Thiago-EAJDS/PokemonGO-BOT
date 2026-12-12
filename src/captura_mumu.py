"""Captura rápida de tela pela DLL do próprio MuMu (external_renderer_ipc.dll).

O `screencap` do Android leva vários segundos no MuMu; a DLL entrega o quadro
renderizado em ~30 ms. É captura de tela do emulador (não lê memória do jogo).
Se a DLL falhar, o dispositivo cai para o print via ADB.
"""
from __future__ import annotations

import ctypes
import logging
import os
import string
import threading
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("pogo.mumu")

# nomes das pastas de instalação conhecidas, procuradas dentro de "Arquivos de Programas" de cada disco
NOMES_PASTA = ("MuMuPlayer", "MuMuPlayerGlobal-12.0", "MuMuPlayer-12.0", "MuMu Player 12")


def _pastas_registro() -> list[Path]:
    """Pastas de instalação do MuMu anotadas pelo instalador no registro do Windows."""
    achadas: list[Path] = []
    try:
        import winreg
    except ImportError:
        return achadas
    raizes = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
              (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for raiz, caminho in raizes:
        try:
            with winreg.OpenKey(raiz, caminho) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as app:
                            nome = str(winreg.QueryValueEx(app, "DisplayName")[0])
                            if "mumu" not in nome.lower():
                                continue
                            for campo in ("InstallLocation", "UninstallString", "DisplayIcon"):
                                try:
                                    v = str(winreg.QueryValueEx(app, campo)[0]).strip().strip('"')
                                except OSError:
                                    continue
                                if v:
                                    pv = Path(v.split('"')[0])
                                    achadas.append(pv if campo == "InstallLocation" else pv.parent)
                    except OSError:
                        continue
        except OSError:
            continue
    # DisplayIcon fica em <pasta>\nx_main\: sobe um nível quando for o caso
    return [a.parent if a.name.lower() in ("nx_main", "shell") else a for a in achadas]


def _pastas_padrao() -> list[Path]:
    bases: list[Path] = []
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if os.environ.get(var):
            bases.append(Path(os.environ[var]))
    for letra in string.ascii_uppercase:          # outros discos (ex.: D:\Program Files)
        raiz = Path(f"{letra}:\\")
        if letra not in "AB" and raiz.exists():
            bases += [raiz / "Program Files", raiz / "Program Files (x86)", raiz]
    vistos, saida = set(), []
    for b in bases:
        for nome in NOMES_PASTA:
            for c in (b / "Netease" / nome, b / nome):
                if str(c).lower() not in vistos:
                    vistos.add(str(c).lower())
                    saida.append(c)
    return saida


class ErroCapturaMuMu(RuntimeError):
    pass


def localizar_pasta_mumu(pasta_cfg: str = "") -> Path | None:
    """Pasta de instalação do MuMu: config > processo em execução > registro do Windows > locais padrão
    (Arquivos de Programas de cada disco)."""
    candidatos: list[Path] = []
    if pasta_cfg:
        candidatos.append(Path(pasta_cfg))
    try:
        import subprocess
        saida = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-Process MuMuNxMain,MuMuPlayer -ErrorAction SilentlyContinue | Select-Object -First 1).Path"],
            capture_output=True, text=True, timeout=15).stdout.strip()
        if saida:
            candidatos.append(Path(saida).parent.parent)
    except Exception:  # noqa: BLE001
        pass
    candidatos += _pastas_registro()
    candidatos += _pastas_padrao()
    for c in candidatos:
        if c.is_dir() and localizar_dll(c):
            return c
    return None


def localizar_dll(pasta: Path) -> Path | None:
    achados = sorted(pasta.glob("**/shell/sdk/external_renderer_ipc.dll"), reverse=True)  # versão mais nova 1º
    if not achados:
        achados = sorted(pasta.glob("**/sdk/external_renderer_ipc.dll"))
    return achados[0] if achados else None


def localizar_adb_mumu(pasta: Path | None) -> Path | None:
    if not pasta:
        return None
    for rel in ("nx_main/adb.exe", "shell/adb.exe"):
        if (pasta / rel).exists():
            return pasta / rel
    achados = sorted(pasta.glob("**/adb.exe"))
    return achados[0] if achados else None


def rgba_invertido_para_bgr(buf: np.ndarray, largura: int, altura: int) -> np.ndarray:
    """A DLL entrega RGBA de baixo para cima; converte para BGR na orientação normal."""
    arr = buf[: largura * altura * 4].reshape(altura, largura, 4)
    return cv2.flip(cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR), 0)


class CapturaMuMu:
    def __init__(self, pasta: Path, instancia: int = 0):
        self.pasta = Path(pasta)
        self.instancia = int(instancia)
        dll = localizar_dll(self.pasta)
        if not dll:
            raise ErroCapturaMuMu(f"external_renderer_ipc.dll não encontrada em {self.pasta}")
        self.dll = dll
        self._lib = ctypes.CDLL(str(dll))
        self._lib.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
        self._lib.nemu_connect.restype = ctypes.c_int
        self._lib.nemu_disconnect.argtypes = [ctypes.c_int]
        self._lib.nemu_capture_display.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_int,
                                                   ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                                   ctypes.c_void_p]
        self._lib.nemu_capture_display.restype = ctypes.c_int
        self._handle = 0
        self._buf = None
        self._trava = threading.Lock()

    def conectar(self) -> None:
        with self._trava:
            if self._handle:
                return
            h = self._lib.nemu_connect(str(self.pasta), self.instancia)
            if not h:
                raise ErroCapturaMuMu("nemu_connect falhou (MuMu aberto? instância certa? "
                                      "logo após abrir o MuMu pode levar alguns segundos)")
            self._handle = h
            log.info("Captura rápida do MuMu conectada (instância %d).", self.instancia)

    def fechar(self) -> None:
        with self._trava:
            if self._handle:
                try:
                    self._lib.nemu_disconnect(self._handle)
                finally:
                    self._handle = 0

    def _capturar_uma_vez(self) -> np.ndarray:
        larg, alt = ctypes.c_int(), ctypes.c_int()
        r = self._lib.nemu_capture_display(self._handle, 0, 0, ctypes.byref(larg), ctypes.byref(alt), None)
        if r != 0 or larg.value <= 0 or alt.value <= 0:
            raise ErroCapturaMuMu(f"tamanho da tela indisponível (código {r})")
        tamanho = larg.value * alt.value * 4
        if self._buf is None or len(self._buf) != tamanho:
            self._buf = (ctypes.c_ubyte * tamanho)()
        r = self._lib.nemu_capture_display(self._handle, 0, tamanho, ctypes.byref(larg), ctypes.byref(alt),
                                           self._buf)
        if r != 0:
            raise ErroCapturaMuMu(f"captura falhou (código {r})")
        return rgba_invertido_para_bgr(np.frombuffer(self._buf, np.uint8), larg.value, alt.value)

    def capturar(self) -> np.ndarray:
        self.conectar()
        with self._trava:
            try:
                return self._capturar_uma_vez()
            except ErroCapturaMuMu:
                # reconecta uma vez (ex.: emulador reiniciado)
                try:
                    self._lib.nemu_disconnect(self._handle)
                except Exception:  # noqa: BLE001
                    pass
                self._handle = 0
        self.conectar()
        with self._trava:
            return self._capturar_uma_vez()
