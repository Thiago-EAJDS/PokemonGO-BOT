"""Dados de calibração: calibracao/calibracao.json + recortes em calibracao/recortes/.

Formato:
{
  "resolucao": [largura, altura],             # resolução dos prints usados
  "telas": {
    "mapa": {"ancoras": [{"arquivo": "mapa_1.png", "regiao": [x, y, w, h], "limiar": 0.85}]}
  },
  "elementos": {
    "botao_fechar":  {"tipo": "template", "arquivo": "botao_fechar.png", "regiao": [x, y, w, h], "limiar": 0.85},
    "mapa_avatar":   {"tipo": "ponto", "xy": [x, y]},
    "encontro_iv":   {"tipo": "regiao", "rect": [x, y, w, h]},
    "cor_pokestop":  {"tipo": "cor", "hsv_min": [h, s, v], "hsv_max": [h, s, v]}
  }
}
`regiao` de template/âncora é a área onde o recorte é PROCURADO (o recorte em si
fica no arquivo). Todas as coordenadas estão na resolução de calibração.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import cv2
import numpy as np

from .. import caminhos

LIMIAR_PADRAO = 0.85
MARGEM_BUSCA_PADRAO = 40


class Calibracao:
    def __init__(self, arquivo: Path | None = None, pasta_recortes: Path | None = None):
        arquivo = arquivo or caminhos.ARQ_CALIBRACAO
        self.arquivo = arquivo
        self.pasta_recortes = pasta_recortes or caminhos.PASTA_RECORTES
        self._trava = threading.RLock()
        self.dados: dict = {"resolucao": None, "telas": {}, "elementos": {}}
        self._cache_img: dict[str, np.ndarray] = {}
        if arquivo.exists():
            self.dados = json.loads(arquivo.read_text(encoding="utf-8"))
            self.dados.setdefault("telas", {})
            self.dados.setdefault("elementos", {})
            self.dados.setdefault("resolucao", None)

    # ---------------------------------------------------------- leitura
    @property
    def resolucao(self) -> tuple[int, int] | None:
        r = self.dados.get("resolucao")
        return (int(r[0]), int(r[1])) if r else None

    def tela(self, id_tela: str) -> dict | None:
        t = self.dados["telas"].get(id_tela)
        return t if t and t.get("ancoras") else None

    def elemento(self, id_elem: str) -> dict | None:
        return self.dados["elementos"].get(id_elem)

    def tem(self, id_item: str) -> bool:
        return self.tela(id_item) is not None or self.elemento(id_item) is not None

    def imagem(self, arquivo: str) -> np.ndarray:
        with self._trava:
            if arquivo not in self._cache_img:
                caminho = self.pasta_recortes / arquivo
                img = cv2.imdecode(np.fromfile(str(caminho), dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise FileNotFoundError(f"Recorte de calibração ausente ou inválido: {caminho}")
                self._cache_img[arquivo] = img
            return self._cache_img[arquivo]

    # ---------------------------------------------------------- escrita
    def definir_resolucao(self, largura: int, altura: int) -> None:
        atual = self.resolucao
        if atual and atual != (largura, altura):
            raise ValueError(f"Este print é {largura}x{altura}, mas a calibração é {atual[0]}x{atual[1]}. "
                             "Use prints na mesma resolução (ou apague a calibração para recomeçar).")
        self.dados["resolucao"] = [largura, altura]

    def _salvar_recorte(self, nome: str, img: np.ndarray, rect: list[int]) -> str:
        x, y, w, h = rect
        recorte = img[y:y + h, x:x + w]
        if recorte.size == 0:
            raise ValueError("Recorte vazio.")
        self.pasta_recortes.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".png", recorte)
        if not ok:
            raise ValueError("Falha ao codificar o recorte.")
        buf.tofile(str(self.pasta_recortes / nome))
        self._cache_img.pop(nome, None)
        return nome

    @staticmethod
    def area_busca(rect: list[int], margem: int, largura: int, altura: int) -> list[int]:
        x, y, w, h = rect
        x0, y0 = max(0, x - margem), max(0, y - margem)
        x1, y1 = min(largura, x + w + margem), min(altura, y + h + margem)
        return [x0, y0, x1 - x0, y1 - y0]

    def adicionar_ancora(self, id_tela: str, img: np.ndarray, rect: list[int],
                         margem: int = MARGEM_BUSCA_PADRAO, limiar: float = LIMIAR_PADRAO,
                         filtro: str | None = None, variante: int = 0) -> None:
        """`filtro` opcional ("texto_branco"): compara só o texto branco (diálogos escuros do PGSharp).
        `variante` > 0: âncora de uma aparência alternativa da tela (ex.: mapa de dia); a tela é
        reconhecida se TODAS as âncoras de qualquer uma das variantes baterem."""
        with self._trava:
            alt, larg = img.shape[:2]
            self.definir_resolucao(larg, alt)
            tela = self.dados["telas"].setdefault(id_tela, {"ancoras": []})
            usados = {a["arquivo"] for grupo in [tela["ancoras"], *tela.get("variantes", [])] for a in grupo}
            if variante > 0:
                variantes = tela.setdefault("variantes", [])
                while len(variantes) < variante:
                    variantes.append([])
                ancoras = variantes[variante - 1]
            else:
                ancoras = tela["ancoras"]
            n = len(usados) + 1
            while f"tela_{id_tela}_{n}.png" in usados:
                n += 1
            nome = f"tela_{id_tela}_{n}.png"
            self._salvar_recorte(nome, img, rect)
            ancoras.append({"arquivo": nome, "regiao": self.area_busca(rect, margem, larg, alt),
                            "recorte": list(rect), "limiar": limiar})
            if filtro:
                ancoras[-1]["filtro"] = filtro

    def limpar_tela(self, id_tela: str) -> None:
        with self._trava:
            self.dados["telas"].pop(id_tela, None)

    def definir_template(self, id_elem: str, img: np.ndarray, rect: list[int],
                         margem: int = MARGEM_BUSCA_PADRAO, limiar: float = LIMIAR_PADRAO,
                         busca_tela_inteira: bool = False, filtro: str | None = None) -> None:
        """`filtro` opcional ("texto_branco"): compara só o texto branco, ignorando o fundo."""
        with self._trava:
            alt, larg = img.shape[:2]
            self.definir_resolucao(larg, alt)
            nome = f"elem_{id_elem}.png"
            self._salvar_recorte(nome, img, rect)
            regiao = [0, 0, larg, alt] if busca_tela_inteira else self.area_busca(rect, margem, larg, alt)
            self.dados["elementos"][id_elem] = {"tipo": "template", "arquivo": nome, "regiao": regiao,
                                                "recorte": list(rect), "limiar": limiar}
            if filtro:
                self.dados["elementos"][id_elem]["filtro"] = filtro

    def acrescentar_alternativa(self, id_elem: str, img: np.ndarray, rect: list[int],
                                margem: int = MARGEM_BUSCA_PADRAO, limiar: float = LIMIAR_PADRAO,
                                busca_tela_inteira: bool = False, filtro: str | None = None) -> None:
        """Outra aparência do MESMO elemento (ex.: de dia, sobre fundo claro). O elemento é
        achado se o modelo principal OU qualquer alternativa bater."""
        with self._trava:
            e = self.dados["elementos"][id_elem]
            alts = e.setdefault("alternativas", [])
            alt, larg = img.shape[:2]
            nome = f"elem_{id_elem}_alt{len(alts) + 1}.png"
            self._salvar_recorte(nome, img, rect)
            regiao = [0, 0, larg, alt] if busca_tela_inteira else self.area_busca(rect, margem, larg, alt)
            alts.append({"arquivo": nome, "regiao": regiao, "recorte": list(rect), "limiar": limiar})
            if filtro:
                alts[-1]["filtro"] = filtro

    def definir_ponto(self, id_elem: str, xy: tuple[int, int], resolucao: tuple[int, int]) -> None:
        with self._trava:
            self.definir_resolucao(*resolucao)
            self.dados["elementos"][id_elem] = {"tipo": "ponto", "xy": [int(xy[0]), int(xy[1])]}

    def definir_regiao(self, id_elem: str, rect: list[int], resolucao: tuple[int, int]) -> None:
        with self._trava:
            self.definir_resolucao(*resolucao)
            self.dados["elementos"][id_elem] = {"tipo": "regiao", "rect": [int(v) for v in rect]}

    def definir_cor(self, id_elem: str, img: np.ndarray, rect: list[int], folga: tuple[int, int, int] = (8, 50, 50)) -> dict:
        """Calcula a faixa HSV a partir da amostra (percentis 5–95 + folga)."""
        with self._trava:
            alt, larg = img.shape[:2]
            self.definir_resolucao(larg, alt)
            x, y, w, h = rect
            hsv = cv2.cvtColor(img[y:y + h, x:x + w], cv2.COLOR_BGR2HSV).reshape(-1, 3)
            if len(hsv) == 0:
                raise ValueError("Amostra vazia.")
            lo = np.percentile(hsv, 5, axis=0) - np.array(folga)
            hi = np.percentile(hsv, 95, axis=0) + np.array(folga)
            lo = np.clip(lo, 0, [179, 255, 255]).astype(int).tolist()
            hi = np.clip(hi, 0, [179, 255, 255]).astype(int).tolist()
            self.dados["elementos"][id_elem] = {"tipo": "cor", "hsv_min": lo, "hsv_max": hi}
            return self.dados["elementos"][id_elem]

    def definir_cor_faixa(self, id_elem: str, hsv_min: list[int], hsv_max: list[int]) -> None:
        """Faixa HSV exata (quando medida a partir de vários prints)."""
        with self._trava:
            self.dados["elementos"][id_elem] = {"tipo": "cor", "hsv_min": [int(v) for v in hsv_min],
                                                "hsv_max": [int(v) for v in hsv_max]}

    def remover_elemento(self, id_elem: str) -> None:
        with self._trava:
            self.dados["elementos"].pop(id_elem, None)

    def ajustar_limiar(self, id_item: str, limiar: float) -> None:
        with self._trava:
            if id_item in self.dados["elementos"] and "limiar" in self.dados["elementos"][id_item]:
                self.dados["elementos"][id_item]["limiar"] = float(limiar)
            elif id_item in self.dados["telas"]:
                for a in self.dados["telas"][id_item]["ancoras"]:
                    a["limiar"] = float(limiar)

    def salvar(self) -> None:
        with self._trava:
            self.arquivo.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.arquivo.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.arquivo)
