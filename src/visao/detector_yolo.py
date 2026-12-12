"""Detector de OBJETOS (YOLO "nano") para os Pokémon no mapa: olha a tela inteira de uma vez
(~50-100 ms no processador) em vez de analisar ~200 recortes separados.

Aprende com os prints rotulados no rotulador (dados/deteccao: print inteiro + posição de TODOS
os Pokémon). Treina no processador a partir dos pesos pré-treinados do YOLO.

    .venv\\Scripts\\python.exe -m src.visao.detector_yolo treinar      # treina agora
"""
from __future__ import annotations

import json
import logging
import random
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

from .. import caminhos

log = logging.getLogger(__name__)

PASTA = caminhos.PASTA_DADOS / "deteccao"
ARQ_MARCAS = PASTA / "marcas.json"
ARQ_MODELO = caminhos.PASTA_DADOS / "modelos" / "detector_yolo.pt"
ARQ_INFO = caminhos.PASTA_DADOS / "modelos" / "detector_yolo.json"
LADO_CAIXA = 80                      # px (na tela 720x1280) da caixa em volta de cada Pokémon marcado


def disponivel() -> bool:
    try:
        import ultralytics  # noqa: F401
        return True
    except Exception as e:  # noqa: BLE001  (extensão nativa quebrada não pode derrubar o bot)
        if not isinstance(e, ImportError):
            logging.getLogger("pogo.visao").warning("PyTorch/torchvision não carregou (%s); "
                                                   "o detector de objetos fica desligado.", e)
        return False


def prints_rotulados() -> dict[str, list]:
    try:
        marcas = json.loads(ARQ_MARCAS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {n: m for n, m in marcas.items() if (PASTA / "imagens" / f"{n}.jpg").exists()}


def montar_dataset(destino: Path | None = None, frac_validacao: float = 0.15, semente: int = 0) -> Path:
    """Prints + marcas -> formato YOLO (images/ e labels/ de treino e validação + dados.yaml)."""
    destino = destino or (PASTA / "yolo")
    if destino.exists():
        shutil.rmtree(destino)
    marcas = prints_rotulados()
    nomes = sorted(marcas)
    random.Random(semente).shuffle(nomes)
    n_val = max(1, int(len(nomes) * frac_validacao)) if len(nomes) >= 5 else 0
    for parte, lista in (("val", nomes[:n_val]), ("train", nomes[n_val:])):
        (destino / "images" / parte).mkdir(parents=True, exist_ok=True)
        (destino / "labels" / parte).mkdir(parents=True, exist_ok=True)
        for nome in lista:
            shutil.copy(PASTA / "imagens" / f"{nome}.jpg", destino / "images" / parte / f"{nome}.jpg")
            linhas = [f"0 {x / 720:.5f} {y / 1280:.5f} {LADO_CAIXA / 720:.5f} {LADO_CAIXA / 1280:.5f}"
                      for x, y in marcas[nome]]
            (destino / "labels" / parte / f"{nome}.txt").write_text("\n".join(linhas), encoding="utf-8")
    yaml = destino / "dados.yaml"
    yaml.write_text(f"path: {destino.as_posix()}\ntrain: images/train\nval: images/{'val' if n_val else 'train'}\n"
                    "names:\n  0: pokemon\n", encoding="utf-8")
    return yaml


def treinar(epocas: int = 30, imgsz: int = 640, nucleos: int = 2) -> dict:
    """Treina o YOLO nano com os prints rotulados e salva em dados/modelos/detector_yolo.pt."""
    import torch
    from ultralytics import YOLO
    torch.set_num_threads(nucleos)           # jogando: 2 (o resto fica para o jogo); parado: todos
    marcas = prints_rotulados()
    if len(marcas) < 10:
        raise ValueError(f"poucos prints rotulados com posição: {len(marcas)} (marque mais no rotulador)")
    yaml = montar_dataset()
    modelo = YOLO(str(caminhos.ARQ_YOLO_BASE))
    r = modelo.train(data=str(yaml), epochs=epocas, imgsz=imgsz, device="cpu", workers=0, batch=8,
                     project=str(PASTA / "treinos"), name="atual", exist_ok=True, verbose=False, plots=False,
                     fliplr=0.5, hsv_v=0.5, degrees=0.0, mosaic=1.0)
    melhor = Path(r.save_dir) / "weights" / "best.pt"
    ARQ_MODELO.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(melhor, ARQ_MODELO)
    info = {"prints": len(marcas), "pokemon": sum(len(m) for m in marcas.values()), "epocas": epocas}
    try:
        info["mAP50"] = round(float(r.results_dict.get("metrics/mAP50(B)", 0)), 3)
        info["precisao"] = round(float(r.results_dict.get("metrics/precision(B)", 0)), 3)
        info["revocacao"] = round(float(r.results_dict.get("metrics/recall(B)", 0)), 3)
    except Exception:  # noqa: BLE001
        pass
    ARQ_INFO.write_text(json.dumps(info), encoding="utf-8")
    log.info("Detector de objetos treinado: %s", info)
    return info


class DetectorYOLO:
    def __init__(self, modelo, info: dict):
        self.modelo = modelo
        self.info = info

    @classmethod
    def carregar(cls) -> "DetectorYOLO | None":
        if not ARQ_MODELO.exists() or not disponivel():
            return None
        try:
            from ultralytics import YOLO
            info = json.loads(ARQ_INFO.read_text(encoding="utf-8")) if ARQ_INFO.exists() else {}
            return cls(YOLO(str(ARQ_MODELO)), info)
        except Exception as e:  # noqa: BLE001
            log.warning("Não carreguei o detector de objetos: %s", e)
            return None

    def detectar(self, img: np.ndarray, conf: float = 0.4) -> list[tuple[int, int, float]]:
        """[(x, y, confiança)] dos Pokémon na tela (coordenadas 720x1280)."""
        r = self.modelo.predict(img, conf=conf, imgsz=640, device="cpu", verbose=False)[0]
        out = []
        for caixa, c in zip(r.boxes.xywh.numpy(), r.boxes.conf.numpy()):
            out.append((int(caixa[0]), int(caixa[1]), float(c)))
        return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    if len(sys.argv) > 1 and sys.argv[1] == "treinar":
        import os
        from . import rede_cnn
        nucleos = os.cpu_count() or 4
        print("1/2 Rede do mapa (todos os exemplos, todos os núcleos)...", flush=True)
        r = rede_cnn.treinar(epocas=8, nucleos=nucleos)
        r.salvar()
        print("   pronto:", r.info, flush=True)
        if len(prints_rotulados()) >= 10:
            print("2/2 Detector de objetos (prints marcados no rotulador)...", flush=True)
            print("   pronto:", treinar(epocas=int(sys.argv[2]) if len(sys.argv) > 2 else 30, nucleos=nucleos))
        else:
            print("2/2 Detector de objetos: poucos prints marcados ainda (precisa de 10+).")
    else:
        print("prints rotulados com posição:", len(prints_rotulados()))
