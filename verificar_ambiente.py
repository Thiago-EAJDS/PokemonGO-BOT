"""Verificação do ambiente do PokemonGO-BOT.

Uso (na raiz do projeto):
    .venv\\Scripts\\python.exe verificar_ambiente.py
No pacote: PokemonGO-BOT.exe --verificar (ou o botão "Verificar ambiente" da janela).

Imprime uma tabela com OK / AVISO / FALHOU, a versão encontrada e,
em caso de falha, o comando para corrigir. Sai com código 1 se houver FALHOU.

AVISO é usado só para itens informativos que não impedem o funcionamento
(ex.: pacote do requirements.txt que ainda não é importado pelo código).
"""
from __future__ import annotations

import ast
import importlib
import importlib.metadata as md
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from src import caminhos  # noqa: E402

RAIZ = caminhos.RAIZ
OK, AVISO, FALHOU = "OK", "AVISO", "FALHOU"

# Nome de distribuição (requirements.txt) -> nome usado no import.
# Ao adicionar dependência nova cujo import tenha nome diferente, inclua aqui.
DIST_PARA_IMPORT = {
    "opencv-python": "cv2",
    "opencv-python-headless": "cv2",
    "pillow": "PIL",
    "pyside6": "PySide6",
    "numpy": "numpy",
    "pytesseract": "pytesseract",
    "adbutils": "adbutils",
}

PASTAS_IGNORADAS_NA_VARREDURA = {".venv", ".git", "__pycache__", "prints", "dados", "calibracao",
                                 "build", "dist", "empacotamento", "modelos", "tesseract"}

resultados: list[tuple[str, str, str, str]] = []  # (item, status, versão/detalhe, correção)


def registrar(item: str, status: str, detalhe: str = "", correcao: str = "") -> None:
    resultados.append((item, status, detalhe, correcao))


def rodar(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace", cwd=RAIZ)
        return p.returncode, (p.stdout + p.stderr).strip()
    except FileNotFoundError:
        return -1, "não encontrado"
    except subprocess.TimeoutExpired:
        return -2, "tempo esgotado"


def path_persistido() -> list[str]:
    """PATH gravado no registro (usuário + máquina). Pega mudanças feitas
    depois que este terminal foi aberto."""
    dirs: list[str] = []
    try:
        import winreg
        chaves = [
            (winreg.HKEY_CURRENT_USER, r"Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ]
        for raiz, sub in chaves:
            try:
                with winreg.OpenKey(raiz, sub) as k:
                    valor, _ = winreg.QueryValueEx(k, "Path")
                    dirs += [os.path.expandvars(d) for d in valor.split(";") if d]
            except OSError:
                pass
    except ImportError:
        pass
    return dirs


def env_persistida(nome: str) -> str | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as k:
            return winreg.QueryValueEx(k, nome)[0]
    except Exception:
        return None


def localizar_exe(nome: str) -> tuple[str | None, bool]:
    """Retorna (caminho, está_no_path_deste_processo)."""
    achado = shutil.which(nome)
    if achado:
        return achado, True
    for d in path_persistido():
        cand = Path(d) / f"{nome}.exe"
        if cand.exists():
            return str(cand), False
    return None, False


def carregar_config() -> dict | None:
    try:
        return json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return None


# ----------------------------------------------------------------- checagens

def checar_python() -> None:
    v = sys.version_info
    ver = f"{v.major}.{v.minor}.{v.micro}"
    if v >= (3, 11):
        registrar("Python 3.11+", OK, ver)
    else:
        registrar("Python 3.11+", FALHOU, ver, "winget install --id Python.Python.3.12 -e")
    ativo = sys.prefix != sys.base_prefix and Path(sys.prefix).resolve() == (RAIZ / ".venv").resolve()
    if ativo:
        registrar(".venv ativo", OK, sys.prefix)
    else:
        registrar(".venv ativo", FALHOU, sys.executable,
                  r".venv\Scripts\python.exe verificar_ambiente.py  (ou .venv\Scripts\activate)")


def ler_requirements() -> list[str]:
    nomes = []
    for linha in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines():
        linha = linha.split("#")[0].strip()
        if not linha or linha.startswith("-"):          # opções do pip (ex.: --extra-index-url)
            continue
        nomes.append(re.split(r"[<>=!~\[;\s]", linha, maxsplit=1)[0])
    return nomes


def nome_import(dist: str) -> str:
    return DIST_PARA_IMPORT.get(dist.lower(), dist.replace("-", "_"))


def checar_pacotes(reqs: list[str]) -> None:
    for dist in reqs:
        item = f"pacote {dist}"
        try:
            ver = md.version(dist)
        except md.PackageNotFoundError:
            registrar(item, FALHOU, "não instalado", r".venv\Scripts\python.exe -m pip install -r requirements.txt")
            continue
        try:
            importlib.import_module(nome_import(dist))
            registrar(item, OK, ver)
        except Exception as e:  # noqa: BLE001
            registrar(item, FALHOU, f"{ver}, import falhou: {e}",
                      rf".venv\Scripts\python.exe -m pip install --force-reinstall {dist}")


def modulos_importados_no_codigo() -> set[str]:
    locais = {p.stem for p in RAIZ.glob("*.py")} | {p.name for p in RAIZ.iterdir() if p.is_dir()}
    encontrados: set[str] = set()
    for arq in RAIZ.rglob("*.py"):
        if any(parte in PASTAS_IGNORADAS_NA_VARREDURA for parte in arq.relative_to(RAIZ).parts):
            continue
        try:
            arvore = ast.parse(arq.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                nomes = [a.name for a in no.names]
            elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
                nomes = [no.module]
            else:
                continue
            for n in nomes:
                topo = n.split(".")[0]
                if topo not in sys.stdlib_module_names and topo not in locais and topo != "__future__":
                    encontrados.add(topo)
    return encontrados


def checar_consistencia_requirements(reqs: list[str]) -> None:
    usados = modulos_importados_no_codigo()
    declarados = {nome_import(d): d for d in reqs}
    faltando = sorted(usados - declarados.keys())
    sobrando = sorted(declarados[m] for m in declarados.keys() - usados)
    if faltando:
        registrar("imports fora do requirements", FALHOU, ", ".join(faltando),
                  "adicione ao requirements.txt e ao DIST_PARA_IMPORT deste script")
    else:
        registrar("imports fora do requirements", OK, "nenhum")
    if sobrando:
        registrar("requirements não usados", AVISO, ", ".join(sobrando),
                  "normal enquanto a etapa que usa o pacote não foi escrita")
    else:
        registrar("requirements não usados", OK, "nenhum")




def checar_tesseract() -> str | None:
    embutido = caminhos.PASTA_TESSERACT / "tesseract.exe"
    if embutido.exists():
        os.environ["TESSDATA_PREFIX"] = str(caminhos.pasta_sem_acento(caminhos.PASTA_TESSERACT / "tessdata"))
        cod, out = rodar([str(embutido), "--version"])
        ver = out.splitlines()[0].replace("tesseract ", "") if out else "?"
        registrar("Tesseract", OK if cod == 0 else FALHOU, f"{ver} (embutido)",
                  "" if cod == 0 else "baixe o pacote de novo (pasta _internal/tesseract incompleta)")
        cod, out = rodar([str(embutido), "--list-langs"])
        langs = [l.strip() for l in out.splitlines()[1:]]
        registrar("Tesseract idioma por", OK if "por" in langs else FALHOU, ", ".join(langs) or out[:60],
                  "" if "por" in langs else "baixe o pacote de novo")
        return str(embutido)
    exe, no_path = localizar_exe("tesseract")
    if not exe:
        padrao = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if padrao.exists():
            registrar("Tesseract no PATH", FALHOU, f"instalado em {padrao.parent}, fora do PATH",
                      r"[Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path','User') + ';C:\Program Files\Tesseract-OCR', 'User')")
            exe = str(padrao)
        else:
            registrar("Tesseract no PATH", FALHOU, "não instalado", "winget install --id UB-Mannheim.TesseractOCR -e")
            return None
    else:
        cod, out = rodar([exe, "--version"])
        ver = out.splitlines()[0].replace("tesseract ", "") if out else "?"
        registrar("Tesseract no PATH", OK, ver if no_path else f"{ver} (PATH salvo; reabra o terminal)")

    if not os.environ.get("TESSDATA_PREFIX"):
        persistida = env_persistida("TESSDATA_PREFIX")
        if persistida:
            os.environ["TESSDATA_PREFIX"] = persistida
    cod, out = rodar([exe, "--list-langs"])
    langs = [l.strip() for l in out.splitlines()[1:]]
    if "por" in langs:
        registrar("Tesseract idioma por", OK, ", ".join(langs))
    else:
        registrar("Tesseract idioma por", FALHOU, ", ".join(langs) or out[:60],
                  r'curl.exe -L -o "$env:LOCALAPPDATA\tessdata\por.traineddata" '
                  r"https://github.com/tesseract-ocr/tessdata/raw/main/por.traineddata  "
                  r"(+ TESSDATA_PREFIX=%LOCALAPPDATA%\tessdata)")
    return exe


def checar_mumu_e_ponta_a_ponta(adb_exe: str | None, tess_exe: str | None, cfg: dict | None) -> None:
    """Usa o mesmo dispositivo do bot (ADB do MuMu + captura rápida pela DLL).
    Não chama o adb do PATH aqui: versão diferente derrubaria o servidor ADB do MuMu."""
    porta = (cfg or {}).get("adb", {}).get("porta")
    if not porta:
        registrar("MuMu (conexão ADB)", FALHOU, "porta ADB não definida",
                  'preencha "adb": {"porta": ...} no config.json (MuMu > Configurações > Outros/ADB)')
        registrar("captura rápida do MuMu", FALHOU, "pulado (sem conexão)", "")
        registrar("print + OCR ponta a ponta", FALHOU, "pulado (sem conexão)", "")
        return
    try:
        sys.path.insert(0, str(RAIZ))
        from src.config import Config
        from src.dispositivo import criar_dispositivo
        disp = criar_dispositivo(Config.carregar())
        disp.conectar(tentativas=2)
        modelo = disp.dev.shell("getprop ro.product.model").strip()
        registrar("MuMu (conexão ADB)", OK, f"{disp.serial} ({modelo}) via {Path(disp.adb_exe).name}"
                  + (" do MuMu" if "Netease" in disp.adb_exe else ""))
    except Exception as e:  # noqa: BLE001
        registrar("MuMu (conexão ADB)", FALHOU, str(e)[:80],
                  "abra o MuMu, confirme a porta (MuMuManager.exe info -v all) e rode de novo")
        registrar("captura rápida do MuMu", FALHOU, "pulado (sem conexão)", "")
        registrar("print + OCR ponta a ponta", FALHOU, "pulado (sem conexão)", "")
        return

    if disp.captura is None:
        registrar("captura rápida do MuMu", AVISO, "DLL indisponível: prints via ADB (vários segundos cada)",
                  'confira "mumu.pasta" no config.json')
    else:
        try:
            disp.captura.capturar()
            t = time.time()
            for _ in range(5):
                disp.captura.capturar()
            ms = (time.time() - t) / 5 * 1000
            registrar("captura rápida do MuMu", OK if ms < 500 else AVISO, f"{ms:.0f} ms por print (DLL do MuMu)")
        except Exception as e:  # noqa: BLE001
            registrar("captura rápida do MuMu", AVISO, f"falhou: {e}"[:80],
                      "abra o MuMu e espere terminar de iniciar; o bot usa ADB enquanto isso")

    # Teste real: print -> arquivo -> OCR
    try:
        import cv2
        import pytesseract
        img = disp.print()
        destino = RAIZ / "prints" / f"verificacao_{time.strftime('%Y%m%d_%H%M%S')}.png"
        destino.parent.mkdir(exist_ok=True)
        ok, buf = cv2.imencode(".png", img)
        buf.tofile(str(destino))
    except Exception as e:  # noqa: BLE001
        registrar("print + OCR ponta a ponta", FALHOU, f"print falhou: {e}"[:80], "verifique a conexão")
        return
    if not tess_exe:
        registrar("print + OCR ponta a ponta", FALHOU, f"print OK ({destino.name}), OCR sem Tesseract", "")
        return
    try:
        pytesseract.pytesseract.tesseract_cmd = tess_exe
        texto = pytesseract.image_to_string(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), lang="por", timeout=60)
        palavras = len(texto.split())
        registrar("print + OCR ponta a ponta", OK,
                  f"{img.shape[1]}x{img.shape[0]} -> {destino.name}; OCR leu {palavras} palavras")
    except Exception as e:  # noqa: BLE001
        registrar("print + OCR ponta a ponta", FALHOU, f"print OK, OCR falhou: {e}"[:80], "verifique o Tesseract")


def chaves(d: dict, prefixo: str = "") -> set[str]:
    out = set()
    for k, v in d.items():
        caminho = f"{prefixo}{k}"
        out.add(caminho)
        if isinstance(v, dict):
            out |= chaves(v, caminho + ".")
    return out


def checar_config() -> dict | None:
    arq = RAIZ / "config.json"
    if not arq.exists():
        registrar("config.json", FALHOU, "não existe", "abra o PokemonGO-BOT uma vez: ele cria o config.json")
        return None
    try:
        cfg = json.loads(arq.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        registrar("config.json", FALHOU, f"JSON inválido: linha {e.lineno}, col {e.colno}", "corrija o arquivo")
        return None
    exemplo = json.loads(caminhos.ARQ_CONFIG_EXEMPLO.read_text(encoding="utf-8"))
    faltando = sorted(chaves(exemplo) - chaves(cfg))
    if faltando:
        registrar("config.json", FALHOU, f"faltam {len(faltando)} chave(s): " + ", ".join(faltando),
                  r'.venv\Scripts\python.exe -c "from src.config import completar_config as c; print(c())"'
                  "  (acrescenta só as chaves que faltam, sem mudar seus valores)")
    else:
        registrar("config.json", OK, f"{len(chaves(exemplo))} chaves conferidas")
    return cfg



# ----------------------------------------------------------------- saída

def imprimir() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    larg_item = max(len(r[0]) for r in resultados)
    larg_det = min(60, max(len(r[2]) for r in resultados))
    linha = f"+-{'-' * larg_item}-+--------+-{'-' * larg_det}-+"
    print(linha)
    print(f"| {'Item'.ljust(larg_item)} | Status | {'Versão / detalhe'.ljust(larg_det)} |")
    print(linha)
    for item, status, det, _ in resultados:
        det = det if len(det) <= larg_det else det[: larg_det - 3] + "..."
        print(f"| {item.ljust(larg_item)} | {status.ljust(6)} | {det.ljust(larg_det)} |")
    print(linha)
    falhas = [r for r in resultados if r[1] == FALHOU]
    avisos = [r for r in resultados if r[1] == AVISO]
    if falhas or avisos:
        print("\nComo corrigir:")
        for item, status, _, corr in falhas + avisos:
            if corr:
                print(f"  [{status}] {item}: {corr}")
    print(f"\nResumo: {sum(r[1] == OK for r in resultados)} OK, {len(avisos)} AVISO, {len(falhas)} FALHOU")
    return 1 if falhas else 0


def checar_rede_neural() -> None:
    """Rede de visão do detector de Pokémon (MobileNetV2 em ONNX, roda no OpenCV). Opcional:
    sem ela o detector usa o classificador de cor (acha menos Pokémon)."""
    arq = caminhos.PASTA_MODELOS / "mobilenetv2-12.onnx"
    url = "https://github.com/onnx/models/raw/main/validated/vision/classification/mobilenet/model/mobilenetv2-12.onnx"
    if not arq.exists():
        registrar("Rede neural do detector", AVISO, "não baixada (detector usa só cor)",
                  f'curl -L -o dados/modelos/mobilenetv2-12.onnx "{url}"')
        return
    try:
        import cv2
        import numpy as np
        cv2.dnn.readNetFromONNX(np.frombuffer(arq.read_bytes(), np.uint8))
        registrar("Rede neural do detector", OK, f"MobileNetV2 ({arq.stat().st_size // 1_000_000} MB)")
    except Exception as e:  # noqa: BLE001
        registrar("Rede neural do detector", FALHOU, f"não carrega: {e}", f'baixe de novo: curl -L -o "{arq}" "{url}"')


def main() -> int:
    caminhos.preparar_primeira_execucao()
    try:
        from src.config import completar_config
        completar_config()   # cria o config.json do exemplo se ainda não existir
    except Exception:  # noqa: BLE001  (sem dependências instaladas: a checagem de pacotes avisa)
        pass
    if caminhos.CONGELADO:
        registrar("PokemonGO-BOT (pacote)", OK, str(RAIZ))
    else:
        checar_python()
        reqs = ler_requirements()
        checar_pacotes(reqs)
        checar_consistencia_requirements(reqs)
    checar_rede_neural()
    tess = checar_tesseract()
    cfg = checar_config()
    # o bot usa o adb.exe do próprio MuMu (outra versão derruba o servidor ADB dele): não exige adb no PATH
    checar_mumu_e_ponta_a_ponta(None, tess, cfg)
    return imprimir()


if __name__ == "__main__":
    sys.exit(main())
