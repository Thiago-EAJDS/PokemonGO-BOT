"""Bolsa: descartar itens acima do limite configurado e contar pokébolas."""
from __future__ import annotations

import logging
import re
from collections import Counter

import cv2
import numpy as np
import pytesseract

from ...visao import ocr
from ..contexto import Contexto
from ..controle import Quadro
from ..erros import TempoEsgotado
from .base import Tarefa

log = logging.getLogger("pogo.bolsa")

_QTD = re.compile(r"[xX×]\s*(\d{1,4})\b")
MAX_TOQUES_MAIS = 300


def identificar_itens(linhas: list[tuple[str, int]], nomes: list[str],
                      similaridade: float = 0.88, distancia_qtd: int = 160) -> dict[str, tuple[int, int]]:
    """Casa linhas de OCR (texto, y) com nomes de item. Retorna
    {nome: (quantidade, y)} só para itens com nome E quantidade legíveis.

    Cada linha vale para no máximo um item (o mais parecido) e cada item fica
    com a linha mais parecida. O limiar alto evita trocar itens de nome
    próximo (ex.: 'Hiperpoção' x 'Superpoção' têm 0,80 de semelhança)."""
    por_linha: list[tuple[str, int, int, float]] = []   # (nome, qtd, y, sim)
    for i, (texto, y) in enumerate(linhas):
        m = _QTD.search(texto)
        qtd = int(m.group(1)) if m else None
        nome_lido = _QTD.sub("", texto).strip(" -:·")
        if qtd is None:
            # a quantidade fica embaixo do ícone (~110 px abaixo do nome), muitas vezes na mesma
            # linha de OCR da descrição ("x67 todos os seus PS."): procura nas linhas seguintes
            for prox_txt, prox_y in linhas[i + 1:i + 5]:
                if prox_y - y > distancia_qtd:
                    break
                m2 = _QTD.search(prox_txt)
                if m2:
                    qtd = int(m2.group(1))
                    break
        lido = ocr.normalizar_texto(nome_lido)
        if qtd is None or not lido:
            continue
        melhor: tuple[str, float] | None = None
        for nome in nomes:
            sim = 1.0 if lido == ocr.normalizar_texto(nome) else ocr.parecido(nome_lido, nome)
            if sim >= similaridade and (melhor is None or sim > melhor[1]):
                melhor = (nome, sim)
        if melhor:
            por_linha.append((melhor[0], qtd, y, melhor[1]))
    resultado: dict[str, tuple[int, int, float]] = {}
    for nome, qtd, y, sim in por_linha:
        if nome not in resultado or sim > resultado[nome][2]:
            resultado[nome] = (qtd, y, sim)
    return {n: (q, y) for n, (q, y, _) in resultado.items()}


class _BaseBolsa(Tarefa):
    def _abrir_bolsa(self, ctx: Contexto) -> Quadro:
        ctx.voltar_ao_mapa()
        for tentativa in range(3):                # o toque no menu às vezes se perde
            ctx.ctl.tocar_ponto("mapa_botao_menu")
            try:
                ctx.esperar_tela("menu_principal", timeout=8 if tentativa == 2 else 4)
                break
            except TempoEsgotado:
                if tentativa == 2:
                    raise
        ctx.ctl.tocar_ponto("menu_botao_itens")
        return ctx.esperar_tela("bolsa", timeout=10)

    def _ler_pagina(self, ctx: Contexto, q: Quadro, nomes: list[str]) -> dict:
        """{nome: (quantidade, y da lixeira)} dos itens legíveis da tela."""
        if ctx.visao.calibrado("bolsa_lixeira"):
            achados = ctx.visao.achar_todos(q.img, "bolsa_lixeira")
            return ler_linhas(ctx.visao.normalizar(q.img), [a.y for a in achados], nomes)
        x0, y0, _, _ = ctx.visao.regiao("bolsa_lista")
        linhas = ocr.linhas_com_posicao(ctx.visao.recorte_regiao(q.img, "bolsa_lista"), idioma="por")
        return {n: (qtd, y + y0) for n, (qtd, y) in identificar_itens(linhas, nomes).items()}

    def _rolar(self, ctx: Contexto) -> None:
        x, y, w, h = ctx.visao.regiao("bolsa_lista")
        cx = x + w // 2
        # meia lista por vez: cada item passa pela área de leitura (abaixo do menu do PGSharp)
        ctx.ctl.arrastar(cx, y + int(h * 0.75), cx, y + int(h * 0.25), 700, "rolar bolsa")
        ctx.dormir(1.2)

    def _varrer(self, ctx: Contexto, nomes: list[str], ao_achar) -> None:
        """Percorre a bolsa até o fim. `ao_achar` devolve "reler" quando mexeu na lista (a página é
        lida de novo, sem gastar o limite de páginas)."""
        paginas = releituras = 0
        anterior = None
        while paginas < int(ctx.cfg.get("bolsa.max_paginas", 20)):
            q = ctx.esperar_tela("bolsa", timeout=8)
            if ao_achar(q, self._ler_pagina(ctx, q, nomes)) == "reler":
                releituras += 1
                if releituras >= int(ctx.cfg.get("bolsa.max_releituras", 120)):
                    log.warning("Bolsa: releituras demais; paro por aqui.")
                    return
                continue
            x, y, w, h = ctx.visao.regiao("bolsa_lista")
            lista = q.img[y:y + h, x + w // 2:x + w].astype(np.int16)
            if anterior is not None and np.abs(lista - anterior).mean() < 1.0:
                return                                        # rolou e nada mudou: fim da lista
            anterior = lista
            paginas += 1
            self._rolar(ctx)


def achar_menu_aberto(img) -> tuple[int, int] | None:
    """Ponto da estrela do PGSharp se o menu dele estiver ABERTO por cima da bolsa (quadradinhos
    cinza embaixo da estrela); None se estiver recolhido ou não achar."""
    faixa = img[0:700, 0:60]
    hsv = cv2.cvtColor(faixa, cv2.COLOR_BGR2HSV)
    n, _, st, ct = cv2.connectedComponentsWithStats(cv2.inRange(hsv, (15, 150, 180), (30, 255, 255)))
    for i in sorted(range(1, n), key=lambda i: -st[i][4]):
        x, y = int(ct[i][0]), int(ct[i][1])
        if st[i][4] < 150 or not 18 <= st[i][2] <= 45 or not 18 <= st[i][3] <= 45:
            continue
        # 1º quadradinho: cinza médio, de 28 a 62 px abaixo da estrela
        q = img[y + 26:y + 64, 4:42].astype(int)
        cinza = (np.abs(q.max(axis=2) - q.min(axis=2)) < 25) & (q.mean(axis=2) > 80) & (q.mean(axis=2) < 170)
        return (x, y) if cinza.mean() > 0.3 else None
    return None


# posições em relação à lixeira de cada item, medidas em prints reais 720x1280 (25/11/2026)
NOME_DY, NOME_X = (-8, 46), (222, 640)
QTD_DY, QTD_X = (106, 152), (44, 165)


def ler_quantidade(img, ty: int) -> int | None:
    """Quantidade do item cuja lixeira está em y=ty. Lê de 4 jeitos e só aceita se pelo menos 2
    concordarem e nenhum discordar (o menu do PGSharp pode estar por cima)."""
    r = img[ty + QTD_DY[0]:ty + QTD_DY[1], QTD_X[0]:QTD_X[1]]
    if r.shape[0] < QTD_DY[1] - QTD_DY[0]:
        return None
    escuro = r.max(axis=2)
    mascaras = [np.where(escuro < lim, 0, 255).astype(np.uint8) for lim in (150, 165, 180)]
    mascaras.append(cv2.threshold(cv2.cvtColor(r, cv2.COLOR_BGR2GRAY), 0, 255, cv2.THRESH_OTSU)[1])
    votos: Counter = Counter()
    for m in mascaras:
        m = cv2.copyMakeBorder(cv2.resize(m, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC), 20, 20, 20, 20,
                               cv2.BORDER_CONSTANT, value=255)
        txt = pytesseract.image_to_string(m, config="--psm 7 -c tessedit_char_whitelist=x0123456789").strip()
        achado = re.fullmatch(r"x?(\d{1,4})", txt)
        if achado:
            votos[int(achado.group(1))] += 1
    if len(votos) != 1:
        return None
    valor, n = votos.most_common(1)[0]
    return valor if n >= 2 else None


def ler_linhas(img, lixeiras: list[int], nomes: list[str], similaridade: float = 0.88) -> dict[str, tuple[int, int]]:
    """Cada lixeira é um item: o nome e a quantidade ficam em posições fixas em relação a ela."""
    achados: dict[str, tuple[int, int, float]] = {}
    for ty in lixeiras:
        if ty + NOME_DY[0] < 180 or ty + QTD_DY[1] > img.shape[0]:
            continue                                          # cortado pelo topo ou pelo fim da tela
        lido = ocr.ler(img[ty + NOME_DY[0]:ty + NOME_DY[1], NOME_X[0]:NOME_X[1]], idioma="por", psm=7)
        notas = [(1.0 if ocr.normalizar_texto(lido) == ocr.normalizar_texto(n) else ocr.parecido(lido, n), n)
                 for n in nomes]
        nota, nome = max(notas, default=(0.0, ""))
        if nota < similaridade:
            continue
        qtd = ler_quantidade(img, ty)
        if qtd is None:
            log.debug("Bolsa: quantidade de %s ilegível nesta posição.", nome)
            continue
        if nome not in achados or nota > achados[nome][2]:
            achados[nome] = (qtd, ty, nota)
    return {n: (q, y) for n, (q, y, _) in achados.items()}


def _ler_qtd(img) -> int | None:
    """Número grande do diálogo de descarte: leitura normal e, se falhar, só dígitos binarizados."""
    lido = ocr.ler_numero(img)
    if lido is not None:
        return lido
    try:
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        for modo in ("fixo", "otsu"):                     # dois jeitos de separar o número do fundo
            if modo == "fixo":
                _, b = cv2.threshold(g, 150, 255, cv2.THRESH_BINARY)
            else:
                _, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            b = cv2.copyMakeBorder(cv2.resize(b, None, fx=2, fy=2), 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
            for psm in (7, 8):
                txt = pytesseract.image_to_string(b, config=f"--psm {psm} -c tessedit_char_whitelist=0123456789").strip()
                if txt.isdigit():
                    return int(txt)
        return None
    except Exception:  # noqa: BLE001
        return None


def titulo_confere(titulo: str, nome: str) -> bool:
    """"Descartar Poção Máxima?" é de "Poção Máxima" (e não de "Poção")?"""
    lido = re.sub(r"^\W*descartar\s*", "", titulo.strip(), flags=re.IGNORECASE).rstrip("?! .")
    return ocr.normalizar_texto(lido) == ocr.normalizar_texto(nome) or ocr.parecido(lido, nome) >= 0.88


class LimparBolsa(_BaseBolsa):
    nome = "limpar_bolsa"
    chave_liga = "funcoes.limpar_bolsa"
    chave_intervalo_min = "bolsa.a_cada_minutos"
    telas = ("mapa", "menu_principal", "bolsa", "bolsa_descartar")
    elementos = ("mapa_botao_menu", "menu_botao_itens", "bolsa_lista", "bolsa_coluna_lixeira",
                 "bolsa_descartar_mais", "bolsa_descartar_qtd", "bolsa_descartar_ok", "botao_fechar")

    def __init__(self) -> None:
        super().__init__()
        self._avisou_vazio = False

    def habilitado(self, ctx: Contexto) -> bool:
        if not super().habilitado(ctx):
            return False
        if not ctx.cfg.get("bolsa.limites"):
            if not self._avisou_vazio:
                log.warning("Limpar bolsa ligado, mas nenhum limite definido em bolsa.limites.")
                self._avisou_vazio = True
            return False
        return True

    def executar(self, ctx: Contexto) -> None:
        limites: dict = ctx.cfg.get("bolsa.limites", {})
        if ctx.observar:
            log.info("[OBSERVAR] Abriria a bolsa para descartar excesso de: %s", ", ".join(limites))
            self.marcar_feita(ctx)
            return
        self._abrir_bolsa(ctx)
        nomes = list(limites)
        nomes_bolas = ctx.cfg.get("bolsa.nomes_bolas", {})
        todos = nomes + [n for n in nomes_bolas.values() if n not in nomes]
        bolas: dict[str, int] = {}
        vistos: dict[str, int] = {}              # última quantidade lida
        esperado: dict[str, int] = {}            # quanto deve sobrar depois do último descarte
        falhas: Counter = Counter()
        lote = max(1, int(ctx.cfg.get("bolsa.max_por_descarte", 50)))

        def ao_achar(q: Quadro, itens: dict) -> str | None:
            for chave, nome_b in nomes_bolas.items():
                if nome_b in itens:
                    bolas[chave] = itens[nome_b][0]
            for nome in nomes:
                if nome not in itens:
                    continue
                qtd, y = itens[nome]
                vistos[nome] = qtd
                if nome in esperado and qtd != esperado[nome]:
                    # a conta não fecha: leitura errada antes ou agora. Não arrisca descartar a mais.
                    log.warning("Bolsa: %s devia estar em %d e li %d; deixo esse item para a próxima.",
                                nome, esperado[nome], qtd)
                    falhas[nome] = 99
                    esperado.pop(nome)
                excesso = qtd - int(limites[nome])
                if excesso <= 0 or falhas[nome] >= 3:
                    continue
                parte = min(excesso, lote)
                if self._descartar(ctx, nome, y, parte):
                    esperado[nome] = vistos[nome] = qtd - parte
                else:
                    falhas[nome] += 1
                return "reler"
            return None

        estrela = self._recolher_menu(ctx)
        try:
            self._varrer(ctx, todos, ao_achar)
        finally:
            if bolas:
                ctx.banco.definir_pokebolas(sum(bolas.values()))
            if estrela is not None:
                ctx.ctl.tocar(*estrela, "estrela do PGSharp (reabrir menu)", menu=True)
                ctx.dormir(0.8)
            ctx.voltar_ao_mapa()
        acima = [f"{n} ({vistos[n]}, limite {limites[n]})" for n in nomes if n in vistos and vistos[n] > int(limites[n])]
        if acima:
            log.warning("Bolsa: ainda acima do limite: %s", ", ".join(acima))
        nao_vistos = [n for n in nomes if n not in vistos]
        log.info("Bolsa conferida: %s%s", ", ".join(f"{n} {v}" for n, v in vistos.items()) or "nenhum item lido",
                 f". Não vi (não tem ou ilegível): {', '.join(nao_vistos)}" if nao_vistos else "")
        self.marcar_feita(ctx)

    def _recolher_menu(self, ctx: Contexto) -> tuple[int, int] | None:
        """O menu do PGSharp tapa a quantidade do 1º item da lista: recolhe durante a limpeza."""
        ponto = achar_menu_aberto(ctx.capturar().img)
        if ponto is None:
            return None
        ctx.ctl.tocar(*ponto, "estrela do PGSharp (recolher menu)", menu=True)
        ctx.dormir(1.2)
        return ponto

    def _descartar(self, ctx: Contexto, nome: str, y: int, quantidade: int) -> bool:
        lx, _ = ctx.visao.ponto("bolsa_coluna_lixeira")
        ctx.ctl.tocar(lx, y + int(ctx.cfg.get("bolsa.ajuste_y_lixeira", 0)), f"lixeira {nome}")
        try:
            q = ctx.esperar_tela("bolsa_descartar", timeout=5)
        except TempoEsgotado:
            log.warning("Diálogo de descarte não abriu para %s.", nome)
            return False
        mx, my = ctx.visao.ponto("bolsa_descartar_mais")
        pausa = float(ctx.cfg.get("bolsa.intervalo_mais_s", 0.25))   # toques rápidos demais se perdem
        # o diálogo diz o nome do item: confere antes de mexer em qualquer coisa
        titulo = ocr.ler(q.img[415:480, 120:600], idioma="por", psm=7) if q.img.shape[:2] == (1280, 720) else None
        if titulo is not None and not titulo_confere(titulo, nome):
            log.warning("O diálogo de descarte não é de %s (li %r); cancelando.", nome, titulo)
            ctx.fechar_tela(q)
            ctx.dormir(1.0)
            return False
        faltam = quantidade - 1
        if faltam > 12:
            # segurar o + sobe ~10 por segundo (medido em 25/11): vai quase lá e o resto é no toque
            segurar = faltam - 5
            ctx.ctl.arrastar(mx, my, mx, my,
                             int(1000 * segurar / float(ctx.cfg.get("bolsa.mais_por_segundo", 9.5))), "segurar +")
            faltam = 0                        # a conferência abaixo completa com + / -
        for _ in range(faltam):
            ctx.ctl.tocar(mx, my, "+")
            ctx.dormir(pausa)
        lido = None
        for _ in range(4):                    # confere e corrige com + / - até bater (ou desistir)
            ctx.dormir(0.8)
            q = ctx.capturar()
            lido = _ler_qtd(ctx.visao.recorte_regiao(q.img, "bolsa_descartar_qtd"))
            if lido is None or lido == quantidade:
                break
            if lido < quantidade:
                for _ in range(quantidade - lido):
                    ctx.ctl.tocar(mx, my, "+")
                    ctx.dormir(pausa)
            elif ctx.visao.calibrado("bolsa_descartar_menos"):
                for _ in range(lido - quantidade):
                    ctx.ctl.tocar_ponto("bolsa_descartar_menos")
                    ctx.dormir(pausa)
            else:
                break
        if lido != quantidade:
            log.warning("Quantidade no descarte de %s ficou %s (queria %d); cancelando por segurança.",
                        nome, lido, quantidade)
            ctx.fechar_tela(q)
            ctx.dormir(1.0)
            return False
        ctx.ctl.tocar_ponto("bolsa_descartar_ok")
        try:
            ctx.esperar_tela("bolsa", timeout=6)
        except TempoEsgotado:
            return False
        ctx.banco.incrementar("itens_descartados", quantidade)
        log.info("Descartado %d x %s", quantidade, nome)
        return True


class ChecarBolas(_BaseBolsa):
    """Só roda a pedido (modo sem bolas): lê o total de bolas na bolsa."""
    nome = "checar_bolas"
    intervalo_padrao_min = 1e9
    telas = ("mapa", "menu_principal", "bolsa")
    elementos = ("mapa_botao_menu", "menu_botao_itens", "bolsa_lista", "botao_fechar")

    def devida(self, ctx: Contexto) -> bool:
        return self.nome in ctx.pedidos and ctx.sem_bolas

    def habilitado(self, ctx: Contexto) -> bool:
        if self.faltando(ctx):
            # Sem calibração da bolsa: volta a tentar encontros e deixa o
            # contador do encontro decidir.
            if self.nome in ctx.pedidos:
                ctx.pedidos.discard(self.nome)
                ctx.sem_bolas = False
                ctx.zerar_estado("giros_sem_bolas")
                log.info("Tentando capturar de novo (bolsa não calibrada para contar bolas).")
            return False
        return True

    def executar(self, ctx: Contexto) -> None:
        ctx.zerar_estado("giros_sem_bolas")
        if ctx.observar:
            self.marcar_feita(ctx)
            return
        nomes_bolas: dict = ctx.cfg.get("bolsa.nomes_bolas", {})
        usar = [ctx.cfg.get("captura.bola", "pokebola")] + list(ctx.cfg.get("captura.bolas_reserva", []))
        nomes = [nomes_bolas[b] for b in usar if b in nomes_bolas]
        total: dict[str, int] = {}

        def ao_achar(q, itens):
            for n in nomes:
                if n in itens:
                    total[n] = itens[n][0]
            return None

        self._abrir_bolsa(ctx)
        try:
            self._varrer(ctx, nomes, ao_achar)
        finally:
            ctx.voltar_ao_mapa()
        soma = sum(total.values())
        minimo = int(ctx.cfg.get("captura.pokebolas_minimas_retomar", 50))
        ctx.banco.definir_pokebolas(soma)
        if soma >= minimo:
            ctx.sem_bolas = False
            log.info("Bolas repostas (%d >= %d). Voltando a capturar.", soma, minimo)
        else:
            log.info("Bolas na bolsa: %d (mínimo para voltar: %d). Seguindo nos pokéstops.", soma, minimo)
        self.marcar_feita(ctx)
