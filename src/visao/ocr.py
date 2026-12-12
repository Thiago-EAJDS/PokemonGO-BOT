"""OCR com Tesseract: localização do executável e pré-processamento."""
from __future__ import annotations

import logging
import os
import re
import shutil
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np

from .. import caminhos

log = logging.getLogger("pogo.ocr")
_pronto = False


def _env_usuario(nome: str) -> str | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as k:
            return winreg.QueryValueEx(k, nome)[0]
    except Exception:  # noqa: BLE001
        return None


def preparar() -> None:
    """Configura o pytesseract mesmo num terminal aberto antes da instalação."""
    global _pronto
    if _pronto:
        return
    import pytesseract
    embutido = caminhos.PASTA_TESSERACT / "tesseract.exe"
    if embutido.exists():
        pytesseract.pytesseract.tesseract_cmd = str(embutido)
        os.environ["TESSDATA_PREFIX"] = str(caminhos.pasta_sem_acento(caminhos.PASTA_TESSERACT / "tessdata"))
        _pronto = True
        return
    exe = shutil.which("tesseract")
    if not exe:
        padrao = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if padrao.exists():
            exe = str(padrao)
    if exe:
        pytesseract.pytesseract.tesseract_cmd = exe
    if not os.environ.get("TESSDATA_PREFIX"):
        v = _env_usuario("TESSDATA_PREFIX")
        if v:
            os.environ["TESSDATA_PREFIX"] = v
    _pronto = True


def preprocessar(img: np.ndarray, escala: float = 3.0, inverter: bool | None = None) -> np.ndarray:
    """Cinza, amplia e binariza (Otsu). Garante texto escuro em fundo claro."""
    cinza = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    if escala != 1.0:
        cinza = cv2.resize(cinza, None, fx=escala, fy=escala, interpolation=cv2.INTER_CUBIC)
    _, bin_ = cv2.threshold(cinza, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if inverter is None:
        inverter = bin_.mean() < 127  # fundo escuro -> inverte
    if inverter:
        bin_ = 255 - bin_
    return cv2.copyMakeBorder(bin_, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)


def ler(img: np.ndarray, idioma: str = "por", psm: int = 7, permitidos: str | None = None,
        preprocessar_img: bool = True) -> str:
    preparar()
    import pytesseract
    if img is None or img.size == 0:
        return ""
    entrada = preprocessar(img) if preprocessar_img else img
    cfg = f"--psm {psm}"
    if permitidos:
        cfg += f" -c tessedit_char_whitelist={permitidos}"
    try:
        return pytesseract.image_to_string(entrada, lang=idioma, config=cfg, timeout=15).strip()
    except Exception as e:  # noqa: BLE001
        log.warning("OCR falhou: %s", e)
        return ""


def so_texto_branco(img: np.ndarray, margem: int = 12) -> np.ndarray:
    """Texto branco sobre fundo que muda (borda da Pokébola, céu, mapa): vira texto
    preto sobre branco puro, com margem. Melhora muito o OCR desses números/nomes."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    branco = cv2.inRange(hsv, np.array([0, 0, 190], np.uint8), np.array([179, 60, 255], np.uint8))
    limpo = cv2.copyMakeBorder(255 - branco, margem, margem, margem, margem, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(limpo, cv2.COLOR_GRAY2BGR)


def so_texto_cor(img: np.ndarray, hsv_min, hsv_max, margem: int = 12, escala: float = 2.0) -> np.ndarray:
    """Igual a so_texto_branco, mas para texto de uma cor qualquer (ex.: laranja ou escuro
    sobre fundo branco): os pixels da cor viram texto preto sobre branco puro."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    texto = cv2.inRange(hsv, np.array(hsv_min, np.uint8), np.array(hsv_max, np.uint8))
    limpo = cv2.copyMakeBorder(255 - texto, margem, margem, margem, margem, cv2.BORDER_CONSTANT, value=255)
    limpo = cv2.resize(limpo, None, fx=escala, fy=escala, interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(limpo, cv2.COLOR_GRAY2BGR)


TEXTO_ESCURO = ((0, 0, 0), (179, 255, 140))
TEXTO_LARANJA = ((5, 100, 150), (25, 255, 255))


def ler_numero_branco(img: np.ndarray) -> int | None:
    txt = ler(so_texto_branco(img), psm=7, permitidos="0123456789")
    m = re.search(r"\d+", txt or "")
    return int(m.group()) if m else None


def ler_numero(img: np.ndarray) -> int | None:
    txt = ler(img, idioma="eng", psm=7, permitidos="0123456789")
    m = re.search(r"\d+", txt)
    return int(m.group()) if m else None


def ler_fracao(img: np.ndarray) -> tuple[int, int] | None:
    """Lê 'A/B' (ex.: contador da caixa '312/350')."""
    txt = ler(img, idioma="eng", psm=7, permitidos="0123456789/")
    return extrair_fracao(txt)


def extrair_fracao(txt: str) -> tuple[int, int] | None:
    m = re.search(r"(\d{1,5})\s*/\s*(\d{1,5})", txt or "")
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2))
    return (a, b) if b > 0 and a <= b * 2 else None


def linhas_com_posicao(img: np.ndarray, idioma: str = "por") -> list[tuple[str, int]]:
    """Agrupa o texto por linha e devolve (texto, y_central) na escala da imagem."""
    preparar()
    import pytesseract
    escala = 2.0
    entrada = preprocessar(img, escala=escala)
    try:
        d = pytesseract.image_to_data(entrada, lang=idioma, config="--psm 6",
                                      output_type=pytesseract.Output.DICT, timeout=30)
    except Exception as e:  # noqa: BLE001
        log.warning("OCR (dados) falhou: %s", e)
        return []
    linhas: dict[tuple[int, int, int], list[tuple[str, int, int]]] = {}
    for i, palavra in enumerate(d["text"]):
        if not palavra.strip() or float(d["conf"][i]) < 0:
            continue
        chave = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        yc = d["top"][i] + d["height"][i] // 2
        linhas.setdefault(chave, []).append((palavra, d["left"][i], yc))
    out = []
    for palavras in linhas.values():
        palavras.sort(key=lambda p: p[1])
        texto = " ".join(p[0] for p in palavras)
        y = int((sum(p[2] for p in palavras) / len(palavras) - 10) / escala)  # desconta a borda
        out.append((texto, y))
    out.sort(key=lambda t: t[1])
    return out


def normalizar_texto(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def parecido(a: str, b: str) -> float:
    return SequenceMatcher(None, normalizar_texto(a), normalizar_texto(b)).ratio()
