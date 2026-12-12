"""Apaga prints antigos (prints/ e subpastas) para não acumular no disco.
Os recortes da calibração ficam em calibracao/recortes e nunca são apagados.
Os recortes de treino do detector (prints/treino) seguem as mesmas regras."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from . import caminhos

log = logging.getLogger("pogo.limpeza")
EXTENSOES = (".png", ".jpg", ".jpeg")


def limpar_prints(dias: float, pasta: Path | None = None, max_mb: float = 0,
                  excluir: tuple[str, ...] = ()) -> int:
    """Remove imagens com mais de `dias` dias e, se a pasta passar de `max_mb`, as mais
    antigas até caber. 0 desliga cada regra. `excluir`: subpastas (nome) que ficam de fora
    (ex.: "treino", que tem limite próprio). Retorna quantas apagou."""
    pasta = pasta or caminhos.PASTA_PRINTS
    if not pasta.exists():
        return 0
    arquivos = [a for a in pasta.rglob("*") if a.is_file() and a.suffix.lower() in EXTENSOES
                and not any(p in excluir for p in a.relative_to(pasta).parts[:-1])]
    arquivos.sort(key=lambda a: a.stat().st_mtime)            # mais antigos primeiro
    apagar: list[Path] = []
    if dias and dias > 0:
        limite = time.time() - dias * 86400
        apagar = [a for a in arquivos if a.stat().st_mtime < limite]
    if max_mb and max_mb > 0:
        restantes = [a for a in arquivos if a not in apagar]
        total = sum(a.stat().st_size for a in restantes)
        maximo = max_mb * 1024 * 1024
        for a in restantes:
            if total <= maximo:
                break
            apagar.append(a)
            total -= a.stat().st_size
    apagados = 0
    for a in apagar:
        try:
            a.unlink()
            apagados += 1
        except OSError as e:
            log.debug("Não apaguei %s: %s", a, e)
    if apagados:
        log.info("Limpeza de prints: %d apagado(s) (mais de %g dia(s) ou acima de %g MB).", apagados, dias, max_mb)
    return apagados


def limpar_treino(pasta: Path, max_mb: float = 1000, dias: float = 14, rotulados: set[str] | None = None) -> int:
    """Limpeza dos dados de treino por VALOR, não só por idade:
      - `mapa/` (recortes rotulados: é com eles que a rede aprende) NUNCA é apagado;
      - primeiro saem os diagnósticos (fast_catch, cacadas anotadas, quadros de arremesso),
        depois os prints limpos já rotulados e, por último, os ainda não rotulados (mais velhos antes).
    Também apaga, nessas pastas, o que passou de `dias`. Devolve quantos arquivos apagou."""
    if not pasta.exists():
        return 0
    rotulados = rotulados or set()
    agora = time.time()
    prioridade = {"fast_catch": 0, "cacadas": 1, "arremessos": 2}
    candidatos: list[tuple[int, float, Path, int]] = []          # (ordem, mtime, arquivo, bytes)
    total = 0
    for arq in pasta.rglob("*"):
        if not arq.is_file():
            continue
        try:
            st = arq.stat()
        except OSError:
            continue
        total += st.st_size
        rel = arq.relative_to(pasta).parts
        if rel[0] == "mapa":
            continue                                         # exemplos de treino: nunca
        if rel[0] == "limpos":
            ordem = 3 if arq.name in rotulados else 4
        else:
            ordem = prioridade.get(rel[0], 2)
        candidatos.append((ordem, st.st_mtime, arq, st.st_size))
    apagados = 0
    limite = max_mb * 1024 * 1024
    for ordem, mtime, arq, tam in sorted(candidatos, key=lambda c: (c[0], c[1])):
        velho = dias and agora - mtime > dias * 86400
        if total <= limite and not velho:
            continue
        try:
            arq.unlink()
            total -= tam
            apagados += 1
        except OSError:
            pass
    for d in sorted((p for p in pasta.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()                                        # pastas vazias (ex.: arremessos/<id>)
        except OSError:
            pass
    if apagados:
        log.info("Treino: %d arquivo(s) apagado(s) (diagnósticos antes; exemplos rotulados preservados).", apagados)
    return apagados
