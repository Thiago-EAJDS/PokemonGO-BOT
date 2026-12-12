"""Caixa cheia -> transfere pela BUSCA do próprio jogo (rápido e seguro).

Fluxo validado ao vivo em 2026-11-17:
  menu (Pokébola) -> POKÉMON -> Buscar -> cola o filtro -> Enter
  -> segura o 1º (modo seleção) -> SELECIONAR TUDO -> confere "TRANSFERIR (N)"
  -> TRANSFERIR -> [aviso de especiais: sempre NÃO INCLUIR]
  -> confirmação final: só confirma se o jogo disser que não há Lendário,
     Mítico ou de evento selecionado; senão CANCELA.

O filtro é montado do config: estrelas permitidas (IV), nunca 0% (pelo menos um
atributo acima de zero), e exclusões fixas: brilhante, lendário, mítico,
ultracriaturas, favorito, traje, sombroso, sortudo, 4*. Acentos exigem colar
pela área de transferência (src/clipboard.py).
"""
from __future__ import annotations

import logging
import re
import time

import cv2
import numpy as np

from ...clipboard import copiar
from ...dispositivo import TECLA_ENTER
from ...visao import ocr
from ..contexto import Contexto
from ..controle import Quadro
from ..erros import TarefaFalhou, TempoEsgotado
from .base import Tarefa

log = logging.getLogger("pogo.transferencia")

EXCLUSOES = ("brilhante", "lendário", "mítico", "ultracriaturas", "favorito", "traje", "sombroso",
             "sortudo", "4*")
TECLA_COLAR = 279
TECLA_APAGAR = 67


def montar_filtro(estrelas: list[str], extras: list[str] | None = None) -> str:
    """Ex.: ['0*','1*','2*'] -> '0*,1*,2*&1-4ataque,1-4defesa,1-4ps&!brilhante&...'."""
    validas = [e for e in estrelas if e in ("0*", "1*", "2*", "3*")]      # 4* nunca
    if not validas:
        raise ValueError("nenhuma faixa de estrelas permitida")
    partes = [",".join(validas), "1-4ataque,1-4defesa,1-4ps"]          # nunca 0% (0/0/0)
    partes += [f"!{x}" for x in EXCLUSOES]
    partes += [f"!{x.strip().lower()}" for x in (extras or []) if x.strip()]
    return "&".join(partes)


def numero_entre_parenteses(texto: str) -> int | None:
    m = re.search(r"\((\d+)\)", texto or "")
    return int(m.group(1)) if m else None


def caixa_cheia_no_mapa(ctx: Contexto, q: Quadro) -> bool:
    """Centro da Pokébola do mapa fica laranja quando a caixa está cheia (cinza normalmente)."""
    if not ctx.visao.calibrado("mapa_centro_pokebola") or not ctx.visao.calibrado("cor_caixa_cheia"):
        return False
    x, y, w, h = ctx.visao.regiao("mapa_centro_pokebola")
    laranja = ctx.visao.contar_cor(q.img, "cor_caixa_cheia", (x, y, w, h))
    return laranja >= 0.5 * w * h


def _botao_verde(img) -> tuple[int, int] | None:
    """Centro do botão verde grande (TRANSFERIR) na metade de baixo da tela."""
    h, w = img.shape[:2]
    y0 = int(h * 0.5)
    hsv = cv2.cvtColor(img[y0:], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (35, 60, 150), (95, 255, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, _, st, ct = cv2.connectedComponentsWithStats(m)
    melhor = None
    for i in range(1, n):
        x, y, bw, bh, a = (int(v) for v in st[i])
        if bw >= w * 0.4 and h * 0.03 <= bh <= h * 0.12 and (melhor is None or a > melhor[0]):
            melhor = (a, int(ct[i][0]), int(ct[i][1]) + y0)
    return (melhor[1], melhor[2]) if melhor else None


class TransferirPorBusca(Tarefa):
    nome = "transferir_busca"
    espera_apos_falha_s = 30.0          # caixa cheia trava a captura: tenta de novo logo
    chave_liga = "limpeza_caixa.ligado"
    intervalo_padrao_min = 1e9          # não é por tempo: é por caixa cheia / N capturas
    telas = ("mapa", "menu_principal", "caixa_pokemon", "transferir_especiais", "transferir_confirmar")
    elementos = ("mapa_botao_menu", "menu_botao_pokemon", "caixa_busca", "caixa_contador", "caixa_slot_1",
                 "caixa_selecionar_tudo", "caixa_botao_transferir", "caixa_botao_transferir_texto",
                 "especiais_nao_incluir", "transferir_texto", "transferir_aviso", "transferir_botao_sim",
                 "botao_fechar")

    def __init__(self) -> None:
        super().__init__()
        self.cheia_vista = False

    @staticmethod
    def _print_diagnostico(q, nome: str) -> None:
        try:
            from ... import caminhos
            pasta = caminhos.PASTA_PRINTS / "alertas"
            pasta.mkdir(parents=True, exist_ok=True)
            cv2.imencode(".png", q.img)[1].tofile(str(pasta / f"transferir_{nome}_{time.strftime('%Y%m%d_%H%M%S')}.png"))
        except Exception:  # noqa: BLE001 - só diagnóstico
            pass

    def ligado(self, ctx: Contexto) -> bool:
        return super().ligado(ctx) and ctx.cfg.get("limpeza_caixa.modo", "busca") == "busca"

    def notar_mapa(self, ctx: Contexto, q: Quadro) -> None:
        """Chamado a cada mapa: guarda se a Pokébola está laranja (caixa cheia)."""
        if caixa_cheia_no_mapa(ctx, q):
            if not self.cheia_vista:
                log.info("Caixa de Pokémon cheia (Pokébola laranja no mapa).")
            self.cheia_vista = True

    def devida(self, ctx: Contexto) -> bool:
        if time.time() < self._bloqueada_ate:
            return False
        if self.nome in ctx.pedidos or self.cheia_vista:
            return True
        n = int(ctx.cfg.get("limpeza_caixa.a_cada_n_capturas", 100) or 0)
        return bool(n and ctx.valor_estado("capturas_desde_limpeza") >= n)

    # ------------------------------------------------------------ execução
    def executar(self, ctx: Contexto) -> None:
        if ctx.observar:
            log.info("[OBSERVAR] Caixa: abriria a busca com o filtro %s e transferiria.",
                     montar_filtro(self._estrelas(ctx), self._extras(ctx)))
            self.marcar_feita(ctx)
            self.cheia_vista = False
            return
        try:
            n = self._transferir(ctx)
            log.info("Caixa: %d Pokémon transferido(s).", n)
            if n:
                ctx.banco.incrementar("transferidos", n)
        finally:
            self.cheia_vista = False
            ctx.zerar_estado("capturas_desde_limpeza")
            self.marcar_feita(ctx)
            ctx.voltar_ao_mapa()

    @staticmethod
    def _estrelas(ctx: Contexto) -> list[str]:
        return list(ctx.cfg.get("limpeza_caixa.estrelas_transferir", ["0*", "1*", "2*"]) or [])

    @staticmethod
    def _extras(ctx: Contexto) -> list[str]:
        return list(ctx.cfg.get("limpeza_caixa.excluir_extra", []) or [])

    def _ler(self, ctx: Contexto, q: Quadro, regiao: str, cor=None, psm: int = 7) -> str:
        """`cor`: faixa HSV do texto (ex.: ocr.TEXTO_ESCURO / ocr.TEXTO_LARANJA) sobre fundo claro."""
        img = ctx.visao.recorte_regiao(q.img, regiao)
        if cor is not None:
            img = ocr.so_texto_cor(img, *cor)
        return ocr.ler(img, psm=psm, preprocessar_img=cor is None)

    def _transferir(self, ctx: Contexto) -> int:
        filtro = montar_filtro(self._estrelas(ctx), self._extras(ctx))
        ctx.ctl.tocar_ponto("mapa_botao_menu")
        ctx.esperar_tela("menu_principal", timeout=8)
        ctx.ctl.tocar_ponto("menu_botao_pokemon")
        q = ctx.esperar_tela("caixa_pokemon", timeout=10)
        contagem = ocr.extrair_fracao(self._ler(ctx, q, "caixa_contador"))
        minimo = float(ctx.cfg.get("limpeza_caixa.ocupacao_minima", 0.9))
        if contagem and contagem[1] and contagem[0] / contagem[1] < minimo and self.nome not in ctx.pedidos:
            log.info("Caixa com %d/%d (abaixo de %.0f%%); nada a fazer.", contagem[0], contagem[1], minimo * 100)
            return 0
        # busca com o filtro (colado: o `input text` do Android não aceita acentos)
        ctx.ctl.tocar_ponto("caixa_busca")
        ctx.dormir(1.0)
        ctx.ctl.apagar_texto(80)
        if not copiar(filtro):
            raise TarefaFalhou("não consegui copiar o filtro para a área de transferência")
        ctx.dormir(0.8)
        ctx.ctl.tecla(TECLA_COLAR)
        ctx.dormir(0.8)
        ctx.ctl.enter()
        ctx.dormir(2.5)
        q = ctx.esperar_tela("caixa_pokemon", timeout=8)
        n_busca = numero_entre_parenteses(self._ler(ctx, q, "caixa_contador"))
        log.info("Caixa: o filtro achou %s Pokémon.", n_busca)
        if not n_busca:
            return 0
        # seleção múltipla: segurar o 1º e "selecionar tudo"
        x, y = ctx.visao.ponto("caixa_slot_1")
        # Pokémon da coluna do MEIO: a coluna da esquerda fica embaixo do menu do PGSharp
        # (que tem "Teleportar") quando ele está aberto
        largura = ctx.visao.calib.resolucao[0] if ctx.visao.calib.resolucao else 720
        x = largura // 2
        ctx.ctl.toque_longo(x, y, int(ctx.cfg.get("limpeza_caixa.toque_longo_ms", 1500)), "2º da caixa (seleção)")
        ctx.dormir(1.5)
        self._print_diagnostico(ctx.capturar(), "apos_toque_longo")
        ctx.ctl.tocar_ponto("caixa_selecionar_tudo")
        ctx.dormir(2.0)
        q = ctx.capturar()
        n_botao = numero_entre_parenteses(self._ler(ctx, q, "caixa_botao_transferir_texto"))
        if n_botao is None or n_botao > n_busca:
            self._print_diagnostico(q, "botao")
            ctx.ctl.voltar()
            raise TarefaFalhou(f"botão TRANSFERIR com {n_botao}, filtro achou {n_busca}: cancelado")
        ctx.ctl.tocar_ponto("caixa_botao_transferir")
        return self._confirmar(ctx, n_botao)

    def _confirmar_por_texto(self, ctx: Contexto, q, n_selecionados: int) -> int | None:
        """Confirmação em tela não calibrada: toca no "TRANSFERIR" mais embaixo (o botão), se o
        texto da tela for seguro (sem lendário/mítico selecionado; número <= selecionados)."""
        import pytesseract
        dados = pytesseract.image_to_data(cv2.cvtColor(q.img, cv2.COLOR_BGR2GRAY), lang="por",
                                          output_type=pytesseract.Output.DICT)
        palavras = [(ocr.normalizar_texto(w), x + bw // 2, y + bh // 2)
                    for w, x, y, bw, bh in zip(dados["text"], dados["left"], dados["top"],
                                               dados["width"], dados["height"]) if w.strip()]
        texto = " ".join(p for p, _, _ in palavras)
        botoes = [(x, y) for p, x, y in palavras if "transferir" in p and y > q.img.shape[0] * 0.4]
        verde = _botao_verde(q.img)                      # TRANSFERIR: letra branca sobre verde
        if verde is not None and "transfer" in texto:
            botoes = [verde]
        if not botoes:
            log.warning("Caixa: tela de confirmação sem botão TRANSFERIR: CANCELANDO.")
            ctx.ctl.voltar()
            return None
        if ("lend" in texto or "mitic" in texto) and "nenhum" not in texto:
            log.warning("Caixa: confirmação menciona lendário/mítico (%r): CANCELANDO.", texto[:120])
            ctx.ctl.voltar()
            return None
        numeros = [int(p) for p, _, _ in palavras if p.isdigit()]
        n = max(numeros) if numeros else n_selecionados
        if n > n_selecionados:
            log.warning("Caixa: confirmação com %d (selecionei %d): CANCELANDO.", n, n_selecionados)
            ctx.ctl.voltar()
            return None
        x, y = max(botoes, key=lambda b: b[1])
        ctx.dormir(float(ctx.cfg.get("limpeza_caixa.espera_antes_confirmar_s", 1.0)) if hasattr(ctx, "cfg") else 1.0)
        log.info("Caixa: confirmação em outro layout; tocando em TRANSFERIR (%d, %d).", x, y)
        ctx.ctl.tocar(x, y, "TRANSFERIR (confirmação)")
        ctx.dormir(5.0)                                      # doces caindo
        return n

    def _confirmar(self, ctx: Contexto, n_selecionados: int) -> int:
        for _ in range(3):
            try:
                q = ctx.esperar_tela(("transferir_especiais", "transferir_confirmar"), timeout=8)
            except TempoEsgotado:
                # depois do NÃO INCLUIR pode vir uma confirmação com outro layout: acha "TRANSFERIR"
                # por OCR e confirma, com as mesmas travas de segurança
                q = ctx.capturar()
                self._print_diagnostico(q, "confirmacao_desconhecida")
                n = self._confirmar_por_texto(ctx, q, n_selecionados)
                if n is None:
                    raise
                return n
            if q.tela == "transferir_especiais":
                log.info("Caixa: há Pokémon especiais (Dinamax, XXS/XXL...) na seleção: NÃO INCLUIR.")
                ctx.ctl.tocar_ponto("especiais_nao_incluir")
                ctx.dormir(1.5)
                continue
            pergunta = self._ler(ctx, q, "transferir_texto", ocr.TEXTO_ESCURO, psm=6)
            aviso = ocr.normalizar_texto(self._ler(ctx, q, "transferir_aviso", ocr.TEXTO_LARANJA, psm=6))
            m = re.search(r"(\d+)", pergunta or "")
            n = int(m.group(1)) if m else None
            seguro = "nao selecionou nenhum" in aviso or ("nenhum" in aviso and "lend" in aviso)
            if n is None or n > n_selecionados or not seguro:
                log.warning("Caixa: confirmação inesperada (n=%s, aviso=%r): CANCELANDO.", n, aviso)
                ctx.ctl.voltar()
                raise TarefaFalhou("confirmação de transferência inesperada")
            ctx.ctl.tocar_ponto("transferir_botao_sim")
            ctx.dormir(5.0)                                  # doces caindo
            return n
        raise TarefaFalhou("diálogos de transferência não terminaram")
