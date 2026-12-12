"""Área de transferência do Windows. O MuMu sincroniza o clipboard do Windows com o
Android; colar (KEYCODE_PASTE) é o único jeito de escrever ACENTOS no jogo, já que o
`input text` do Android só aceita ASCII. Tenta várias vezes: o MuMu às vezes está lendo."""
from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes

log = logging.getLogger("pogo.clipboard")
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def copiar(texto: str, tentativas: int = 20) -> bool:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.SetClipboardData.restype = wintypes.HANDLE
    dados = (texto + "\0").encode("utf-16-le")
    for _ in range(tentativas):
        if u32.OpenClipboard(None):
            try:
                u32.EmptyClipboard()
                h = k32.GlobalAlloc(GMEM_MOVEABLE, len(dados))
                p = k32.GlobalLock(h)
                ctypes.memmove(p, dados, len(dados))
                k32.GlobalUnlock(h)
                if u32.SetClipboardData(CF_UNICODETEXT, h):
                    return True
            finally:
                u32.CloseClipboard()
        time.sleep(0.1)
    log.warning("Não consegui escrever na área de transferência.")
    return False
