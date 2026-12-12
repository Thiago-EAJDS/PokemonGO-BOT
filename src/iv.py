"""IV: leitura do texto do PGSharp e regras de captura / transferência.

Tudo aqui é lógica pura (sem tela), coberta por testes em tests/test_iv.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .especies import eh_lendario_ou_mitico
from .visao.ocr import normalizar_texto


@dataclass(frozen=True)
class IV:
    ataque: int | None = None
    defesa: int | None = None
    ps: int | None = None
    porcentagem: float | None = None

    @property
    def tem_atributos(self) -> bool:
        return None not in (self.ataque, self.defesa, self.ps)

    @property
    def perfeito(self) -> bool:
        if self.tem_atributos:
            return self.ataque == self.defesa == self.ps == 15
        return self.porcentagem is not None and self.porcentagem >= 99.95

    def __str__(self) -> str:
        p = f"{self.porcentagem:.1f}%" if self.porcentagem is not None else "?%"
        if self.tem_atributos:
            return f"{p} ({self.ataque}/{self.defesa}/{self.ps})"
        return p


def de_atributos(a: int, d: int, s: int) -> IV:
    return IV(a, d, s, round((a + d + s) / 45 * 100, 1))


_ATR = r"(1[0-5]|[0-9])"


def interpretar_iv(texto: str) -> IV | None:
    """Extrai IV de textos como:
    'IV 93.3% (15/14/13)', '93%', 'A15 D14 S13', 'Atk 15 Def 14 HP 13',
    '15/14/13', 'IV: 100'. Retorna None se não houver nada confiável."""
    if not texto:
        return None
    t = texto.replace(",", ".").replace("|", "/").replace("\\", "/")
    # Correções típicas de OCR em números
    t = re.sub(r"(?<=\d)[oO]|[oO](?=\d)", "0", t)
    t = re.sub(r"(?<=\d)[lI]|[lI](?=\d)", "1", t)

    atributos = None
    m = re.search(rf"(?<!\d){_ATR}\s*/\s*{_ATR}\s*/\s*{_ATR}(?!\d)", t)
    if m:
        atributos = tuple(int(g) for g in m.groups())
    else:
        m = re.search(rf"(?:a|atk|atq|ataque)\s*:?\s*{_ATR}\D{{1,6}}(?:d|def|defesa)\s*:?\s*{_ATR}"
                      rf"\D{{1,6}}(?:s|sta|hp|ps|vida)\s*:?\s*{_ATR}(?!\d)", t, re.IGNORECASE)
        if m:
            atributos = tuple(int(g) for g in m.groups())

    porc = None
    m = re.search(r"(?<![\d.])(100|[1-9]?\d)(?:\.(\d))?\s*%", t)
    if not m:
        m = re.search(r"\bIV\s*:?\s*(100|[1-9]?\d)(?:\.(\d))?(?![\d/])", t, re.IGNORECASE)
    if m:
        porc = float(m.group(1) + ("." + m.group(2) if m.group(2) else ""))

    if atributos:
        calc = de_atributos(*atributos)
        if porc is not None and abs(porc - calc.porcentagem) > 1.5:
            # porcentagem e atributos discordam: leitura duvidosa
            return None
        return calc
    if porc is not None and 0 <= porc <= 100:
        return IV(porcentagem=porc)
    return None


def iv_de_barras(fracoes: tuple[float, float, float], tolerancia: float = 0.03) -> IV | None:
    """Converte a fração preenchida das 3 barras de avaliação em atributos 0–15.
    Recusa (None) se alguma fração estiver longe de um valor inteiro."""
    valores = []
    for f in fracoes:
        if f is None or not (0.0 <= f <= 1.0001):
            return None
        bruto = f * 15
        inteiro = round(bruto)
        if abs(bruto - inteiro) / 15 > tolerancia:
            return None
        valores.append(int(min(15, max(0, inteiro))))
    return de_atributos(*valores)


# ------------------------------------------------------------------ captura

@dataclass
class FiltroIV:
    tipo: str = "porcentagem"              # "porcentagem" | "atributos"
    minimo_porcentagem: float = 80.0
    minimo_ataque: int = 0
    minimo_defesa: int = 0
    minimo_ps: int = 0

    def descricao(self) -> str:
        if self.tipo == "atributos":
            return f"ataque>={self.minimo_ataque} defesa>={self.minimo_defesa} ps>={self.minimo_ps}"
        return f">={self.minimo_porcentagem:g}%"


def decidir_captura(modo: str, filtro: FiltroIV, iv: IV | None, shiny: bool, ignorar_iv: bool = True,
                    conferido: bool = True) -> tuple[bool, str]:
    """(capturar?, motivo). Shiny sempre captura, menos no modo "so_shiny" sem `ignorar_iv`, em que ele
    também precisa passar no filtro de IV. No modo filtro, IV ilegível captura (a meta vem antes do
    filtro; a seleção fica para a limpeza). No "so_shiny", se não deu para conferir (`conferido`),
    captura: melhor um comum a mais do que perder um shiny."""
    if modo == "so_shiny":
        if not shiny:
            return (False, "não é shiny") if conferido else (True, "não deu para conferir se é shiny")
        if ignorar_iv:
            return True, "shiny"
        ok, motivo = decidir_captura("filtro_iv", filtro, iv, False)
        return ok, f"shiny; {motivo}"
    if shiny:
        return True, "shiny"
    if modo != "filtro_iv":
        return True, "capturar tudo"
    if iv is None:
        return True, "IV ilegível (captura e decide na limpeza)"
    if filtro.tipo == "atributos":
        if not iv.tem_atributos:
            return True, "IV sem atributos (captura e decide na limpeza)"
        ok = (iv.ataque >= filtro.minimo_ataque and iv.defesa >= filtro.minimo_defesa
              and iv.ps >= filtro.minimo_ps)
        return ok, f"IV {iv} {'atende' if ok else 'abaixo de'} {filtro.descricao()}"
    ok = iv.porcentagem is not None and iv.porcentagem >= filtro.minimo_porcentagem
    return ok, f"IV {iv} {'atende' if ok else 'abaixo de'} {filtro.descricao()}"


# ------------------------------------------------------------------ transferência

@dataclass
class InfoPokemon:
    nome: str = ""
    pc: int | None = None
    iv: IV | None = None
    shiny: bool = False
    favorito: bool = False
    companheiro: bool = False
    lendario: bool = False      # indicador visual na tela
    detectores_ok: bool = True  # False se algum detector de proteção não pôde rodar

    def chave(self) -> str:
        return f"{normalizar_texto(self.nome)}|{self.pc}|{self.iv}"


@dataclass
class CorteTransferencia:
    tipo: str = "porcentagem"          # "porcentagem" | "atributos"
    porcentagem: float | None = None
    ataque: int | None = None
    defesa: int | None = None
    ps: int | None = None
    combinacao: str = "todos"          # "todos": todos os atributos <= corte; "qualquer": algum
    protegidas: tuple[str, ...] = ()

    def valido(self) -> bool:
        if self.tipo == "atributos":
            return any(v is not None for v in (self.ataque, self.defesa, self.ps))
        return self.porcentagem is not None

    def descricao(self) -> str:
        if self.tipo == "atributos":
            return (f"atributos <= {self.ataque}/{self.defesa}/{self.ps} ({self.combinacao})")
        return f"IV <= {self.porcentagem:g}%"


def decidir_transferencia(p: InfoPokemon, corte: CorteTransferencia) -> tuple[bool, str]:
    """(transferir?, motivo). Qualquer dúvida -> não transfere."""
    if not corte.valido():
        return False, "corte de IV não configurado"
    if not p.detectores_ok:
        return False, "detector de proteção indisponível"
    if p.shiny:
        return False, "shiny"
    if p.favorito:
        return False, "favorito"
    if p.companheiro:
        return False, "companheiro"
    if p.lendario:
        return False, "lendário/mítico (indicador)"
    if not normalizar_texto(p.nome):
        return False, "nome ilegível (não dá para checar lendário/protegida)"
    if eh_lendario_ou_mitico(p.nome):
        return False, "lendário/mítico"
    for esp in corte.protegidas:
        if normalizar_texto(esp) and normalizar_texto(esp) == normalizar_texto(p.nome):
            return False, "espécie protegida"
    if p.iv is None:
        return False, "IV ilegível"
    if p.iv.perfeito:
        return False, "IV 100%"
    if corte.tipo == "atributos":
        if not p.iv.tem_atributos:
            return False, "IV sem atributos"
        pares = [(v, c) for v, c in ((p.iv.ataque, corte.ataque), (p.iv.defesa, corte.defesa),
                                     (p.iv.ps, corte.ps)) if c is not None]
        testes = [v <= c for v, c in pares]
        ok = all(testes) if corte.combinacao == "todos" else any(testes)
        return ok, f"IV {p.iv} {'dentro' if ok else 'fora'} do corte {corte.descricao()}"
    if p.iv.porcentagem is None:
        return False, "IV ilegível"
    ok = p.iv.porcentagem <= corte.porcentagem
    return ok, f"IV {p.iv} {'<=' if ok else '>'} {corte.porcentagem:g}%"
