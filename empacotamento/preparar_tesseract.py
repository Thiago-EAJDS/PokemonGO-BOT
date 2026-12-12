"""Monta a pasta tesseract/ (embutida no pacote) a partir de um Tesseract instalado.

    python empacotamento/preparar_tesseract.py ["C:\\Program Files\\Tesseract-OCR"]

Copia só o tesseract.exe e as DLLs de que ele depende (achadas pela tabela de imports, de forma
recursiva), os idiomas por/eng/osd e a licença. O português vem da instalação, de
%LOCALAPPDATA%\\tessdata ou, se não houver, do repositório oficial tesseract-ocr/tessdata.
"""
from __future__ import annotations

import os
import shutil
import sys
import urllib.request
from pathlib import Path

import pefile

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "tesseract"
IDIOMAS = ("por", "eng", "osd")
URL_IDIOMA = "https://github.com/tesseract-ocr/tessdata/raw/main/{}.traineddata"


def dependencias(exe: Path, pasta: Path) -> set[str]:
    """DLLs da própria pasta do Tesseract usadas pelo exe (as do Windows ficam de fora)."""
    disponiveis = {p.name.lower(): p.name for p in pasta.glob("*.dll")}
    achadas: set[str] = set()
    fila = [exe]
    while fila:
        pe = pefile.PE(str(fila.pop()), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        entradas = list(getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])) + list(getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", []))
        for e in entradas:
            nome = e.dll.decode(errors="replace").lower()
            if nome in disponiveis and nome not in achadas:
                achadas.add(nome)
                fila.append(pasta / disponiveis[nome])
        pe.close()
    return {disponiveis[n] for n in achadas}


def achar_idioma(idioma: str, origem: Path) -> Path | None:
    candidatos = [origem / "tessdata" / f"{idioma}.traineddata"]
    if os.environ.get("TESSDATA_PREFIX"):
        candidatos.append(Path(os.environ["TESSDATA_PREFIX"]) / f"{idioma}.traineddata")
    if os.environ.get("LOCALAPPDATA"):
        candidatos.append(Path(os.environ["LOCALAPPDATA"]) / "tessdata" / f"{idioma}.traineddata")
    return next((c for c in candidatos if c.exists()), None)


def main() -> int:
    origem = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"C:\Program Files\Tesseract-OCR")
    exe = origem / "tesseract.exe"
    if not exe.exists():
        print(f"tesseract.exe não encontrado em {origem}")
        return 1
    if DESTINO.exists():
        shutil.rmtree(DESTINO)
    (DESTINO / "tessdata").mkdir(parents=True)
    shutil.copy2(exe, DESTINO)
    dlls = sorted(dependencias(exe, origem))
    for d in dlls:
        shutil.copy2(origem / d, DESTINO)
    for idioma in IDIOMAS:
        alvo = DESTINO / "tessdata" / f"{idioma}.traineddata"
        achado = achar_idioma(idioma, origem)
        if achado:
            shutil.copy2(achado, alvo)
        else:
            print(f"baixando {idioma}.traineddata ...")
            urllib.request.urlretrieve(URL_IDIOMA.format(idioma), alvo)
    for nome in ("LICENSE", "AUTHORS"):
        for p in (origem / nome, origem / "doc" / nome):
            if p.exists():
                shutil.copy2(p, DESTINO / f"{nome}.txt")
                break
    total = sum(p.stat().st_size for p in DESTINO.rglob("*") if p.is_file())
    print(f"tesseract/: {len(dlls)} DLLs, idiomas {', '.join(IDIOMAS)}, {total / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
