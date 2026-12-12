# -*- mode: python ; coding: utf-8 -*-
# Gera dist/PokemonGO-BOT/ (PokemonGO-BOT.exe + arquivos/). Use empacotamento/empacotar.py, que prepara o
# Tesseract antes e monta o .zip depois.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

RAIZ = Path(SPECPATH).parent

datas = [
    (str(RAIZ / "config.exemplo.json"), "."),
    (str(RAIZ / "verificar_ambiente.py"), "."),
    (str(RAIZ / "calibracao"), "calibracao"),
    (str(RAIZ / "modelos"), "modelos"),
    (str(RAIZ / "tesseract"), "tesseract"),
]
datas += collect_data_files("ultralytics")
datas += collect_data_files("adbutils")

hiddenimports = collect_submodules("src")

a = Analysis(
    [str(RAIZ / "lancador.py")],
    pathex=[str(RAIZ)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "IPython", "jupyter", "notebook", "tensorboard", "pytest"],
    noarchive=False,
)
# o PyInstaller acha as DLLs do tesseract.exe e copia de novo na raiz de arquivos/ (~117 MB a mais):
# elas já vão em arquivos/tesseract/, ao lado do executável que as usa
PASTA_TESS = (RAIZ / "tesseract").resolve()
# tira só as cópias soltas na raiz (destino sem pasta); as de arquivos/tesseract/ ficam
a.binaries = [b for b in a.binaries
              if not (Path(b[1]).resolve().parent == PASTA_TESS and len(Path(b[0]).parts) == 1)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PokemonGO-BOT",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    contents_directory="arquivos",   # pasta do programa: ao lado do .exe só fica esta pasta
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="PokemonGO-BOT",
)
