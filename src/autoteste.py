"""Autoteste do pacote: carrega tudo o que o bot carrega ao jogar, sem tocar no emulador.

    PokemonGO-BOT.exe --modulo src.autoteste RELATORIO.txt
    .venv\\Scripts\\python.exe -m src.autoteste RELATORIO.txt

Sai com código 0 se tudo carregou e 1 se algo falhou; o relatório vai para o arquivo dado (no .exe de
janela não há console). O empacotamento roda isto no .exe pronto e não gera o .zip se falhar: abrir a
janela e passar no verificador não prova que o detector carrega (foi assim que um pacote saiu sem a
extensão nativa do torchvision).
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

import numpy as np


def _torch_e_torchvision() -> str:
    import torch
    import torchvision
    from torchvision.ops import nms
    caixas = torch.tensor([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=torch.float32)
    manter = nms(caixas, torch.tensor([0.9, 0.8, 0.7]), 0.5).tolist()
    assert manter == [0, 2], manter
    return f"torch {torch.__version__}, torchvision {torchvision.__version__}, nms ok"


def _rede_cnn() -> str:
    from .visao import rede_cnn
    det = rede_cnn.DetectorCNN.carregar()
    assert det is not None, "modelo detector_cnn não encontrado"
    p = det.probabilidade(np.zeros((96, 96, 3), np.uint8))
    assert 0.0 <= p <= 1.0, p
    return f"rede treinada carregada ({det.info.get('arquivos', '?')} exemplos)"


def _yolo() -> str:
    from .visao import detector_yolo as dy
    det = dy.DetectorYOLO.carregar()
    assert det is not None, "modelo detector_yolo não encontrado"
    achados = det.detectar(np.zeros((1280, 720, 3), np.uint8))
    return f"YOLO carregado, {len(achados)} detecção(ões) numa tela preta"


def _classificador_onnx() -> str:
    from .visao import classificador
    assert classificador.rede_disponivel(), "MobileNetV2 (ONNX) indisponível"
    x = classificador.caracteristicas_rede([np.zeros((64, 64, 3), np.uint8)])
    return f"MobileNetV2 ONNX ok ({x.shape[1]} características)"


def _ocr() -> str:
    import cv2
    from .visao import ocr
    img = np.full((80, 400, 3), 255, np.uint8)
    cv2.putText(img, "1234", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4)
    texto = ocr.ler(img, psm=7, permitidos="0123456789")
    # a fonte do OpenCV engana o OCR num dígito ou outro; aqui importa o Tesseract rodar com o idioma
    assert sum(c.isdigit() for c in texto) >= 3, repr(texto)
    return f"Tesseract rodou (leu {texto.strip()!r} de '1234')"


TESTES = [("torch/torchvision", _torch_e_torchvision), ("rede do detector", _rede_cnn),
          ("detector YOLO", _yolo), ("classificador ONNX", _classificador_onnx), ("OCR", _ocr)]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    from . import caminhos
    caminhos.preparar_primeira_execucao()   # numa máquina nova os modelos ainda não foram para dados/
    linhas, falhou = [], False
    for nome, teste in TESTES:
        t0 = time.time()
        try:
            linhas.append(f"OK     {nome}: {teste()} ({time.time() - t0:.1f} s)")
        except Exception:  # noqa: BLE001
            falhou = True
            linhas.append(f"FALHOU {nome}:\n{traceback.format_exc()}")
    relatorio = "\n".join(linhas) + "\n"
    if argv:
        Path(argv[0]).write_text(relatorio, encoding="utf-8")
    if sys.stdout is not None:
        print(relatorio, end="")
    return 1 if falhou else 0


if __name__ == "__main__":
    sys.exit(main())
