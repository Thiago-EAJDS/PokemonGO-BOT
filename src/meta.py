"""Meta diária e ritmo.

A meta de capturas vem antes de qualquer filtro. O Ritmo observa a taxa de
capturas por encontro na janela recente e, no modo filtro de IV, baixa o
mínimo aos poucos (e por fim passa para "capturar tudo") se a projeção não
fechar a meta dentro do teto de encontros.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace

from .iv import FiltroIV


@dataclass
class Ajuste:
    modo: str
    filtro: FiltroIV
    mensagem: str


@dataclass
class Situacao:
    meta_batida: bool
    teto_atingido: bool
    atrasado: bool
    taxa: float
    projecao_final: float


class Ritmo:
    def __init__(self, meta: int, teto: int, passo_porcentagem: float = 5.0, passo_atributo: int = 1,
                 encontros_entre_ajustes: int = 50, margem: float = 0.05, relaxar: bool = True,
                 janela: int = 200):
        self.meta = int(meta)
        self.teto = int(teto)
        self.passo_porcentagem = float(passo_porcentagem)
        self.passo_atributo = int(passo_atributo)
        self.encontros_entre_ajustes = max(10, int(encontros_entre_ajustes))
        self.margem = float(margem)
        self.relaxar = relaxar
        self._janela: deque[bool] = deque(maxlen=janela)
        self._desde_ajuste = 0

    def registrar_encontro(self, capturado: bool) -> None:
        self._janela.append(bool(capturado))
        self._desde_ajuste += 1

    def taxa_recente(self, padrao: float) -> float:
        if len(self._janela) < 10:
            return padrao
        return sum(self._janela) / len(self._janela)

    def situacao(self, capturas: int, encontros: int) -> Situacao:
        taxa_geral = capturas / encontros if encontros >= 20 else 0.9
        taxa = self.taxa_recente(taxa_geral)
        restantes = max(0, self.teto - encontros)
        projecao = capturas + taxa * restantes
        return Situacao(
            meta_batida=capturas >= self.meta,
            teto_atingido=encontros >= self.teto,
            atrasado=projecao < self.meta * (1 + self.margem),
            taxa=taxa,
            projecao_final=projecao,
        )

    def avaliar(self, capturas: int, encontros: int, modo: str, filtro: FiltroIV) -> Ajuste | None:
        """Retorna um Ajuste quando o filtro precisa ser relaxado."""
        if modo != "filtro_iv" or not self.relaxar:
            return None
        if capturas >= self.meta or self._desde_ajuste < self.encontros_entre_ajustes:
            return None
        sit = self.situacao(capturas, encontros)
        if not sit.atrasado:
            return None
        faltam = self.meta - capturas
        restantes = max(0, self.teto - encontros)
        base = (f"ritmo {sit.taxa:.0%} de captura por encontro projeta {sit.projecao_final:.0f} "
                f"capturas (faltam {faltam}, restam {restantes} encontros)")
        self._desde_ajuste = 0
        self._janela.clear()
        if filtro.tipo == "atributos":
            novo = replace(filtro,
                           minimo_ataque=max(0, filtro.minimo_ataque - self.passo_atributo),
                           minimo_defesa=max(0, filtro.minimo_defesa - self.passo_atributo),
                           minimo_ps=max(0, filtro.minimo_ps - self.passo_atributo))
            if novo.minimo_ataque == novo.minimo_defesa == novo.minimo_ps == 0:
                return Ajuste("capturar_tudo", novo, f"{base}; filtro zerado -> modo CAPTURAR TUDO")
            return Ajuste("filtro_iv", novo, f"{base}; filtro baixado para {novo.descricao()}")
        novo_min = filtro.minimo_porcentagem - self.passo_porcentagem
        if novo_min <= 0:
            return Ajuste("capturar_tudo", replace(filtro, minimo_porcentagem=0),
                          f"{base}; filtro zerado -> modo CAPTURAR TUDO")
        novo = replace(filtro, minimo_porcentagem=novo_min)
        return Ajuste("filtro_iv", novo, f"{base}; filtro baixado para {novo.descricao()}")
