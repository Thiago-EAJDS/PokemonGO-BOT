"""Rede neural TREINADA nas nossas imagens para dizer se um recorte do mapa é Pokémon.

MobileNetV3-Small pré-treinada (ImageNet), com TODAS as camadas ajustadas nos recortes de
prints/treino/mapa/{pokemon,nada} (toques do bot, exploração, cliques do usuário, rotulador).
Variações artificiais a cada época (espelho, deslocamento, brilho/contraste de dia e noite, cor,
ruído tipo chuva) multiplicam os exemplos. Roda no processador (PyTorch CPU).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import cv2
import numpy as np

from .. import caminhos

log = logging.getLogger(__name__)

ARQ_PESOS = caminhos.PASTA_DADOS / "modelos" / "detector_cnn.pt"
ARQ_INFO = caminhos.PASTA_DADOS / "modelos" / "detector_cnn.json"
LADO = 96
_MEDIA = np.array([0.485, 0.456, 0.406], np.float32)
_DESVIO = np.array([0.229, 0.224, 0.225], np.float32)


def disponivel() -> bool:
    try:
        import torch  # noqa: F401
        import torchvision  # noqa: F401
        return True
    except Exception as e:  # noqa: BLE001  (extensão nativa quebrada não pode derrubar o bot)
        if not isinstance(e, ImportError):
            logging.getLogger("pogo.visao").warning("PyTorch/torchvision não carregou (%s); "
                                                   "usando o classificador antigo.", e)
        return False


def _rede(pretreinada: bool):
    import torch.nn as nn
    from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small
    m = mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.IMAGENET1K_V1 if pretreinada else None)
    m.classifier[3] = nn.Linear(m.classifier[3].in_features, 1)
    return m


def _preparar(cortes: list) -> "np.ndarray":
    """BGR (qualquer tamanho) -> lote float32 NCHW normalizado (LADO x LADO)."""
    xs = []
    for c in cortes:
        rgb = cv2.cvtColor(cv2.resize(c, (LADO, LADO)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        xs.append(((rgb - _MEDIA) / _DESVIO).transpose(2, 0, 1))
    return np.stack(xs) if xs else np.zeros((0, 3, LADO, LADO), np.float32)


def _variar(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Variação artificial de um recorte BGR 72x72 (aumento de dados)."""
    if rng.random() < 0.5:
        img = img[:, ::-1]
    dx, dy = rng.integers(-7, 8, 2)
    img = np.roll(img, (int(dy), int(dx)), axis=(0, 1))
    img = img.astype(np.float32)
    img = img * rng.uniform(0.6, 1.35) + rng.uniform(-30, 30)               # dia / noite
    m = img.mean()
    img = (img - m) * rng.uniform(0.75, 1.25) + m                            # contraste
    img = img * rng.uniform(0.9, 1.1, size=(1, 1, 3))                        # leve mudança de cor
    if rng.random() < 0.3:                                                   # "chuva": riscos claros
        for _ in range(int(rng.integers(3, 12))):
            x, y = int(rng.integers(0, img.shape[1])), int(rng.integers(0, img.shape[0]))
            cv2.line(img, (x, y), (x + 3, y + 10), (210, 210, 220), 1)
    img = img + rng.normal(0, 4, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


class DetectorCNN:
    tipo = "cnn"

    def __init__(self, modelo, info: dict):
        self.modelo = modelo
        self.info = info

    def probabilidades(self, cortes: list) -> np.ndarray:
        import torch
        if not cortes:
            return np.zeros(0, np.float32)
        torch.set_num_threads(2)
        out = []
        with torch.no_grad():
            for i in range(0, len(cortes), 128):
                x = torch.from_numpy(_preparar(cortes[i:i + 128]))
                out.append(torch.sigmoid(self.modelo(x)).numpy().ravel())
        return np.concatenate(out)

    def probabilidade(self, corte: np.ndarray) -> float:
        return float(self.probabilidades([corte])[0])

    def salvar(self) -> None:
        import torch
        ARQ_PESOS.parent.mkdir(parents=True, exist_ok=True)
        torch.save(self.modelo.state_dict(), ARQ_PESOS)
        ARQ_INFO.write_text(json.dumps(self.info, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def carregar(cls) -> "DetectorCNN | None":
        if not ARQ_PESOS.exists() or not disponivel():
            return None
        try:
            import torch
            m = _rede(pretreinada=False)
            m.load_state_dict(torch.load(ARQ_PESOS, map_location="cpu"))
            m.eval()
            info = json.loads(ARQ_INFO.read_text(encoding="utf-8")) if ARQ_INFO.exists() else {}
            return cls(m, info)
        except Exception as e:  # noqa: BLE001
            log.warning("Não carreguei a rede do detector: %s", e)
            return None


def _carregar_dados(pasta: Path | None = None, max_por_classe: int = 12000,
                    semente: int = 0) -> tuple[list, np.ndarray]:
    """Até `max_por_classe` exemplos de cada classe (o treino fica em poucos minutos): 60% os mais
    recentes (onde entram os rótulos novos) e 40% sorteados dos mais antigos."""
    pasta = pasta or (caminhos.PASTA_PRINTS / "treino" / "mapa")
    rng = np.random.default_rng(semente)
    imgs, ys = [], []
    for classe, y in (("pokemon", 1.0), ("nada", 0.0)):
        todos = sorted((pasta / classe).glob("*.png"))         # o nome começa pela data: ordem = idade
        if max_por_classe and len(todos) > max_por_classe:
            # rótulos HUMANOS (rotulador / correções do usuário) entram SEMPRE primeiro; os exemplos
            # que o bot gerou sozinho só completam o que sobrar (60% recentes, 40% sorteados)
            humanos = [a for a in todos if "_rotulo_" in a.name or "_usuario" in a.name]
            bot = [a for a in todos if a not in set(humanos)]
            arqs = humanos[-max_por_classe:]
            vagas = max_por_classe - len(arqs)
            if vagas > 0 and bot:
                novos = min(len(bot), int(vagas * 0.6))
                antigos = bot[:-novos] if novos else bot
                k = min(len(antigos), vagas - novos)
                sorteio = rng.choice(len(antigos), k, replace=False) if k else []
                arqs += [antigos[i] for i in sorted(sorteio)] + (bot[-novos:] if novos else [])
        else:
            arqs = todos
        for arq in arqs:
            img = cv2.imdecode(np.fromfile(str(arq), np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                imgs.append(img)
                ys.append(y)
    return imgs, np.array(ys, np.float32)


def acerto(det: "DetectorCNN", imgs: list, y: np.ndarray, corte: float = 0.5) -> float:
    """Fração acertada (Pokémon / não-Pokémon) num conjunto de prova."""
    if not len(imgs):
        return 0.0
    return round(float(((det.probabilidades(imgs) >= corte) == (y == 1)).mean()), 4)


def total_exemplos(pasta: Path | None = None) -> int:
    pasta = pasta or (caminhos.PASTA_PRINTS / "treino" / "mapa")
    return sum(1 for c in ("pokemon", "nada") for _ in (pasta / c).glob("*.png"))


def treinar(pasta: Path | None = None, epocas: int = 8, prova: float = 0.0, semente: int = 0,
            dados: tuple | None = None, nucleos: int = 2, max_por_classe: int = 12000,
            base: "DetectorCNN | None" = None) -> DetectorCNN:
    """Treina a rede. `prova` > 0 separa essa fração para medir em dados NÃO vistos (info).
    Com `base`, CONTINUA a partir dela (ajuste fino com passo menor): não esquece o que já sabia."""
    import torch
    import torch.nn as nn
    torch.manual_seed(semente)
    torch.set_num_threads(nucleos)           # jogando: 1-2 (o resto fica para o jogo); parado: todos
    imgs, Y = dados or _carregar_dados(pasta, max_por_classe=max_por_classe)
    if len(imgs) < 20 or Y.min() == Y.max():
        raise ValueError(f"dados insuficientes: {len(imgs)} exemplos")
    rng = np.random.default_rng(semente)
    idx = rng.permutation(len(imgs))
    n_prova = int(len(idx) * prova)
    te, tr = idx[:n_prova], idx[n_prova:]
    if base is not None:
        import copy
        m = copy.deepcopy(base.modelo)
        lr_f, lr_c = 5e-5, 2e-4
    else:
        m = _rede(pretreinada=True)
        lr_f, lr_c = 3e-4, 1e-3
    peso_pos = float((Y[tr] == 0).sum() / max(1, (Y[tr] == 1).sum()))
    perda = nn.BCEWithLogitsLoss(pos_weight=torch.tensor([peso_pos]))
    otim = torch.optim.AdamW([
        {"params": m.features.parameters(), "lr": lr_f},
        {"params": m.classifier.parameters(), "lr": lr_c},
    ], weight_decay=1e-4)
    t0 = time.time()
    for _ in range(epocas):
        m.train()
        ordem = rng.permutation(tr)
        for i in range(0, len(ordem), 48):
            lote = ordem[i:i + 48]
            x = torch.from_numpy(_preparar([_variar(imgs[j], rng) for j in lote]))
            y = torch.from_numpy(Y[lote]).unsqueeze(1)
            otim.zero_grad()
            perda(m(x), y).backward()
            otim.step()
    m.eval()
    det = DetectorCNN(m, {"tipo": "cnn", "exemplos": int(len(tr)), "pokemon": int(Y[tr].sum()),
                          "arquivos": total_exemplos(pasta),
                          "segundos_treino": round(time.time() - t0)})
    if base is not None:
        det.info["exemplos"] = int(base.info.get("exemplos", 0))      # o que o modelo-base já sabia
        det.info["ajuste_fino"] = int(len(tr))
    if n_prova:
        det.info["acerto_prova"] = acerto(det, [imgs[j] for j in te], Y[te])
        if base is not None:
            det.info["acerto_prova_base"] = acerto(base, [imgs[j] for j in te], Y[te])
        p = det.probabilidades([imgs[j] for j in te])
        y = Y[te] == 1
        for lim in (0.5, 0.65):
            q = p >= lim
            det.info[f"prova_{lim}"] = {"acha": round(float((q & y).sum() / max(1, y.sum())), 3),
                                        "precisao": round(float((q & y).sum() / max(1, q.sum())), 3)}
    log.info("Rede do detector treinada: %s", det.info)
    return det
