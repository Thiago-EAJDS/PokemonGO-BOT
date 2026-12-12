"""Reconhecimento de telas e elementos com OpenCV.

Todas as imagens recebidas são normalizadas para a resolução de calibração
antes da análise; todos os resultados estão nessa resolução."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from . import catalogo
from .calibracao import LIMIAR_PADRAO, Calibracao


class ElementoNaoCalibrado(KeyError):
    def __init__(self, id_elem: str):
        super().__init__(id_elem)
        self.id_elem = id_elem

    def __str__(self) -> str:
        return f"elemento '{self.id_elem}' não calibrado"


@dataclass
class Achado:
    x: int
    y: int
    score: float
    rect: tuple[int, int, int, int]


@dataclass
class Reconhecimento:
    tela: str | None
    score: float
    candidatos: dict[str, float] = field(default_factory=dict)

    @property
    def categoria(self) -> str | None:
        if self.tela is None:
            return None
        item = catalogo.TELAS_POR_ID.get(self.tela)
        return item.categoria if item else catalogo.NORMAL


def _filtrar(img: np.ndarray, filtro: str | None) -> np.ndarray:
    """Pré-processamento opcional de área e modelo antes do casamento.
    "texto_branco": só os pixels brancos (texto sobre fundo que muda, como o
    menu do PGSharp por cima do mapa)."""
    if filtro == "texto_branco":
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        mascara = cv2.inRange(hsv, np.array([0, 0, 200], np.uint8), np.array([179, 60, 255], np.uint8))
        # suaviza: tolera traços 1–2 px mais grossos/finos (ex.: print 720x1280 ampliado para 900x1600)
        return cv2.GaussianBlur(mascara, (5, 5), 0)
    return img


def _casar(area: np.ndarray, modelo: np.ndarray) -> tuple[float, tuple[int, int]]:
    """Melhor casamento do modelo na área: (score 0..1, canto superior esquerdo)."""
    ah, aw = area.shape[:2]
    mh, mw = modelo.shape[:2]
    if mh > ah or mw > aw or mh == 0 or mw == 0:
        return 0.0, (0, 0)
    if float(modelo.std()) < 4.0:
        # Modelo quase liso: correlação normalizada não funciona; usa diferença.
        res = cv2.matchTemplate(area, modelo, cv2.TM_SQDIFF_NORMED)
        res = np.nan_to_num(res, nan=1.0, posinf=1.0, neginf=1.0)
        val, _, loc, _ = cv2.minMaxLoc(res)
        return float(max(0.0, 1.0 - val)), loc
    res = cv2.matchTemplate(area, modelo, cv2.TM_CCOEFF_NORMED)
    res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
    _, val, _, loc = cv2.minMaxLoc(res)
    return float(val), loc


def _recortar(img: np.ndarray, rect) -> tuple[np.ndarray, int, int]:
    x, y, w, h = [int(v) for v in rect]
    alt, larg = img.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(larg, x + w), min(alt, y + h)
    return img[y0:y1, x0:x1], x0, y0


class Visao:
    def __init__(self, calib: Calibracao):
        self.calib = calib

    # ---------------------------------------------------------- resolução
    def normalizar(self, img: np.ndarray) -> np.ndarray:
        ref = self.calib.resolucao
        if not ref:
            return img
        alt, larg = img.shape[:2]
        if (larg, alt) == ref:
            return img
        return cv2.resize(img, ref, interpolation=cv2.INTER_AREA)

    def escala_para_real(self, larg_real: int, alt_real: int) -> tuple[float, float]:
        ref = self.calib.resolucao
        if not ref:
            return 1.0, 1.0
        return larg_real / ref[0], alt_real / ref[1]

    # ---------------------------------------------------------- telas
    def pontuar_tela(self, img: np.ndarray, id_tela: str) -> tuple[float, bool]:
        """(menor score entre as âncoras, todas passaram do limiar?). Com variantes (ex.: dia e
        noite), vale a variante que passou; se nenhuma passou, a de maior score."""
        t = self.calib.tela(id_tela)
        if not t:
            return 0.0, False
        melhor = (0.0, False)
        for grupo in [t["ancoras"], *t.get("variantes", [])]:
            if not grupo:
                continue
            menor, passou = 1.0, True
            for a in grupo:
                area, _, _ = _recortar(img, a["regiao"])
                f = a.get("filtro")
                score, _ = _casar(_filtrar(area, f), _filtrar(self.calib.imagem(a["arquivo"]), f))
                menor = min(menor, score)
                if score < a.get("limiar", LIMIAR_PADRAO):
                    passou = False
            if (passou, menor) > (melhor[1], melhor[0]):
                melhor = (menor, passou)
        return melhor

    def identificar(self, img: np.ndarray) -> Reconhecimento:
        img = self.normalizar(img)
        candidatos: dict[str, float] = {}
        aprovadas: list[tuple[int, float, str]] = []
        for id_tela in self.calib.dados["telas"]:
            score, passou = self.pontuar_tela(img, id_tela)
            candidatos[id_tela] = round(score, 3)
            if passou:
                cat = catalogo.TELAS_POR_ID.get(id_tela)
                # alerta > diálogo sobreposto (vence a tela que fica escurecida por baixo) > demais
                prioridade = 2 if cat and cat.categoria == catalogo.ALERTA else 1 if cat and cat.sobreposta else 0
                aprovadas.append((prioridade, score, id_tela))
        if not aprovadas:
            return Reconhecimento(None, max(candidatos.values(), default=0.0), candidatos)
        aprovadas.sort(reverse=True)
        _, score, id_tela = aprovadas[0]
        return Reconhecimento(id_tela, score, candidatos)

    # ---------------------------------------------------------- elementos
    def _elem(self, id_elem: str, tipo: str | None = None) -> dict:
        e = self.calib.elemento(id_elem)
        if not e or (tipo and e.get("tipo") != tipo):
            raise ElementoNaoCalibrado(id_elem)
        return e

    def calibrado(self, id_elem: str) -> bool:
        return self.calib.elemento(id_elem) is not None

    def ponto(self, id_elem: str) -> tuple[int, int]:
        e = self._elem(id_elem, catalogo.PONTO)
        return int(e["xy"][0]), int(e["xy"][1])

    def regiao(self, id_elem: str) -> tuple[int, int, int, int]:
        e = self._elem(id_elem, catalogo.REGIAO)
        return tuple(int(v) for v in e["rect"])  # type: ignore[return-value]

    def recorte_regiao(self, img: np.ndarray, id_elem: str) -> np.ndarray:
        img = self.normalizar(img)
        area, _, _ = _recortar(img, self.regiao(id_elem))
        return area

    def achar(self, img: np.ndarray, id_elem: str, limiar: float | None = None,
              regiao: tuple[int, int, int, int] | None = None) -> Achado | None:
        e = self._elem(id_elem, catalogo.TEMPLATE)
        img = self.normalizar(img)
        melhor: Achado | None = None
        # modelo principal e, se houver, as aparências alternativas (ex.: de dia)
        for m in [e, *e.get("alternativas", [])]:
            modelo = self.calib.imagem(m["arquivo"])
            area, ox, oy = _recortar(img, regiao or m["regiao"])
            score, (lx, ly) = _casar(_filtrar(area, m.get("filtro")), _filtrar(modelo, m.get("filtro")))
            if score < (limiar if limiar is not None else m.get("limiar", LIMIAR_PADRAO)):
                continue
            mh, mw = modelo.shape[:2]
            x, y = ox + lx, oy + ly
            if melhor is None or score > melhor.score:
                melhor = Achado(x + mw // 2, y + mh // 2, score, (x, y, mw, mh))
        return melhor

    def achar_todos(self, img: np.ndarray, id_elem: str, limiar: float | None = None,
                    maximo: int = 50, regiao: tuple[int, int, int, int] | None = None) -> list[Achado]:
        e = self._elem(id_elem, catalogo.TEMPLATE)
        img = self.normalizar(img)
        modelo = self.calib.imagem(e["arquivo"])
        lim = limiar if limiar is not None else e.get("limiar", LIMIAR_PADRAO)
        area, ox, oy = _recortar(img, regiao or e["regiao"])
        mh, mw = modelo.shape[:2]
        if mh > area.shape[0] or mw > area.shape[1]:
            return []
        res = cv2.matchTemplate(_filtrar(area, e.get("filtro")), _filtrar(modelo, e.get("filtro")),
                                cv2.TM_CCOEFF_NORMED)
        res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
        achados: list[Achado] = []
        for _ in range(maximo):
            _, val, _, (lx, ly) = cv2.minMaxLoc(res)
            if val < lim:
                break
            x, y = ox + lx, oy + ly
            achados.append(Achado(x + mw // 2, y + mh // 2, float(val), (x, y, mw, mh)))
            # supressão: zera a vizinhança do pico
            y0, y1 = max(0, ly - mh // 2), min(res.shape[0], ly + mh // 2 + 1)
            x0, x1 = max(0, lx - mw // 2), min(res.shape[1], lx + mw // 2 + 1)
            res[y0:y1, x0:x1] = -1.0
        achados.sort(key=lambda a: (a.y, a.x))
        return achados

    # ---------------------------------------------------------- cor
    def blobs_cor(self, img: np.ndarray, id_cor: str, id_regiao: str | None = None,
                  area_minima: int = 150) -> list[Achado]:
        e = self._elem(id_cor, catalogo.COR)
        img = self.normalizar(img)
        if id_regiao:
            area, ox, oy = _recortar(img, self.regiao(id_regiao))
        else:
            area, ox, oy = img, 0, 0
        hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
        mascara = cv2.inRange(hsv, np.array(e["hsv_min"], np.uint8), np.array(e["hsv_max"], np.uint8))
        mascara = cv2.morphologyEx(mascara, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, _, stats, centros = cv2.connectedComponentsWithStats(mascara)
        out = []
        for i in range(1, n):
            x, y, w, h, a = stats[i]
            if a >= area_minima:
                cx, cy = centros[i]
                out.append(Achado(int(cx) + ox, int(cy) + oy, float(a), (x + ox, y + oy, w, h)))
        out.sort(key=lambda b: -b.score)
        return out

    def contar_cor(self, img: np.ndarray, id_cor: str, rect: tuple[int, int, int, int]) -> int:
        """Quantos pixels do retângulo `rect` (x, y, w, h) estão na faixa da cor
        calibrada. Sem filtro morfológico: serve para traços finos (ícones)."""
        e = self._elem(id_cor, catalogo.COR)
        img = self.normalizar(img)
        area, _, _ = _recortar(img, rect)
        if area.size == 0:
            return 0
        hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
        mascara = cv2.inRange(hsv, np.array(e["hsv_min"], np.uint8), np.array(e["hsv_max"], np.uint8))
        return int(cv2.countNonZero(mascara))

    def fracao_barra(self, img: np.ndarray, id_regiao: str, saturacao_min: int = 70) -> float:
        """Fração preenchida de uma barra horizontal: mede, na faixa central da
        região, até onde vão pixels coloridos (saturados) a partir da esquerda.
        Cinza (vazio) tem saturação baixa."""
        area = self.recorte_regiao(img, id_regiao)
        if area.size == 0:
            raise ValueError(f"região '{id_regiao}' vazia")
        hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
        h = hsv.shape[0]
        faixa = hsv[max(0, h // 2 - 2): h // 2 + 3, :, 1]
        coloridas = (faixa >= saturacao_min).mean(axis=0) >= 0.5
        if not coloridas.any():
            return 0.0
        return float(np.nonzero(coloridas)[0].max() + 1) / coloridas.size
