"""Gera o pacote portátil: dist/PokemonGO-BOT-vX.Y.Z-windows.zip

    .venv\\Scripts\\python.exe -m pip install -r requirements-build.txt
    .venv\\Scripts\\python.exe empacotamento\\empacotar.py [--versao 1.2.3] [--tesseract "C:\\...\\Tesseract-OCR"]

Passos: monta tesseract/ (se não existir), roda o PyInstaller, copia README e licenças para arquivos/
e compacta. A pasta do programa fica só com PokemonGO-BOT.exe e arquivos/.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA_BUILD = RAIZ / "build"
PASTA_DIST = RAIZ / "dist"
NOME = "PokemonGO-BOT"
MODELOS = ("detector_yolo.pt", "detector_yolo.json", "detector_cnn.pt", "detector_cnn.json",
           "mobilenetv2-12.onnx", "yolov8n.pt")


def versao_do_codigo() -> str:
    texto = (RAIZ / "src" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', texto).group(1)


def rodar(cmd: list[str]) -> None:
    print(">", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=RAIZ)


def autoteste(pasta: Path) -> int:
    """Roda o .exe pronto carregando tudo o que o bot carrega ao jogar (src/autoteste.py). Abrir a janela
    e passar no verificador não basta: um pacote já saiu com o detector quebrado. O que o teste cria na
    pasta (arquivos/usuario/) é apagado depois, para não ir no .zip."""
    antes = {p for p in pasta.rglob("*")}
    relatorio = PASTA_BUILD / "autoteste.txt"
    relatorio.parent.mkdir(parents=True, exist_ok=True)
    relatorio.unlink(missing_ok=True)
    print("> autoteste do pacote", flush=True)
    codigo = subprocess.run([str(pasta / f"{NOME}.exe"), "--modulo", "src.autoteste", str(relatorio)],
                            cwd=pasta, timeout=600).returncode
    texto = relatorio.read_text(encoding="utf-8") if relatorio.exists() else "(sem relatório)\n"
    print(texto, end="", flush=True)
    for p in sorted({p for p in pasta.rglob("*")} - antes, key=lambda p: len(p.parts), reverse=True):
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    if codigo != 0 or "FALHOU" in texto or not relatorio.exists():
        print(f"autoteste do pacote falhou (código {codigo}): o .zip não foi gerado")
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--versao", default="")
    ap.add_argument("--tesseract", default="", help="pasta do Tesseract instalado (para montar tesseract/)")
    a = ap.parse_args()
    versao = (a.versao or versao_do_codigo()).lstrip("v")

    faltando = [m for m in MODELOS if not (RAIZ / "modelos" / m).exists()]
    if faltando:
        print("faltam modelos em modelos/:", ", ".join(faltando))
        return 1
    if not (RAIZ / "tesseract" / "tesseract.exe").exists():
        rodar([sys.executable, str(RAIZ / "empacotamento" / "preparar_tesseract.py")] + ([a.tesseract] if a.tesseract else []))

    rodar([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--distpath", str(PASTA_DIST), "--workpath", str(PASTA_BUILD),
           str(RAIZ / "empacotamento" / f"{NOME}.spec")])

    pasta = PASTA_DIST / NOME
    for arq in ("README.md", "LICENSE", "AVISOS_DE_TERCEIROS.md"):
        shutil.copy2(RAIZ / arq, pasta / "arquivos" / arq)
    tess = pasta / "arquivos" / "tesseract"
    if not (tess / "tesseract.exe").exists() or not (tess / "libtesseract-5.dll").exists() \
            or not (tess / "tessdata" / "por.traineddata").exists():
        print("tesseract incompleto no pacote:", tess)
        return 1
    sobrando = sorted(p.name for p in pasta.iterdir() if p.name not in (f"{NOME}.exe", "arquivos"))
    if sobrando:
        print("itens inesperados na pasta do programa:", ", ".join(sobrando))
        return 1

    if autoteste(pasta) != 0:
        return 1

    zip_ = PASTA_DIST / f"{NOME}-v{versao}-windows.zip"
    zip_.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for arq in sorted(pasta.rglob("*")):
            if arq.is_file():
                z.write(arq, Path(NOME) / arq.relative_to(pasta))
    tam_pasta = sum(p.stat().st_size for p in pasta.rglob("*") if p.is_file())
    print(f"\npasta: {pasta} ({tam_pasta / 1e6:.0f} MB)")
    print(f"zip:   {zip_} ({zip_.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
