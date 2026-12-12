"""Captura: tocar em Pokémon no mapa, decidir (shiny / filtro de IV), lançar
bolas até capturar ou o Pokémon fugir, e contar tudo para a meta."""
from __future__ import annotations

import logging
import math
import random
import time
import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from ...iv import IV, decidir_captura, interpretar_iv
from ...notificacao import avisar
from ...visao import ocr
from ...visao.shiny import achar_linha_iv, emoji_shiny
from ...visao.pokemon_mapa import (Candidato, achar_pokemon_encontro, baloes_rosa, bola_no_alvo, detectar_pokemon,
                                   movimento_na_regiao, onde_caiu, perto_de_estrutura)
from ..aprendiz import AprendizArremesso
from ..treino import recorte
from ..contexto import Contexto
from ..controle import Quadro
from ..erros import TempoEsgotado
from .base import Modulo

log = logging.getLogger("pogo.captura")


def limpar_nome(texto: str) -> str:
    """'Spheal / PC 374' -> 'Spheal'. Tira o PC, símbolos e lixo de OCR; usa a palavra
    mais longa (o nome) para que a mesma espécie gere sempre a mesma chave."""
    if not texto:
        return ""
    antes = re.split(r"/|\bP\s*C\b|\bCP\b", texto, maxsplit=1, flags=re.IGNORECASE)[0]
    palavras = re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'\-.]{2,}", antes)
    if not palavras:
        return ""
    nome = max(palavras, key=len).strip("-.'")
    return nome[:1].upper() + nome[1:].lower()


@dataclass
class Encontro:
    inicio: float
    nome: str = ""
    iv: IV | None = None
    indefinido: bool = False        # fast catch sem prova do resultado (nem captura nem fuga)
    shiny: bool = False
    linha_vista: bool = False       # a linha do IV (PGSharp) já apareceu: o shiny foi conferido
    capturar: bool = True
    motivo: str = ""
    fugimos: bool = False
    arremessos: int = 0
    ultimo_arremesso: float = -1e9
    bola_ok: bool = False
    fruta_ok: bool = False
    toques_fugir: int = 0
    correcao_vel: float = 0.0       # ajuste da velocidade dentro do encontro (curto/longo)
    ultimo_fugir: float = -1e9
    anotacoes: list = field(default_factory=list)
    leitura: object = None          # nome/IV lidos em paralelo (Future), sem atrasar o 1º arremesso


class Captura(Modulo):
    nome = "capturar"
    chave_liga = "funcoes.capturar"
    telas = ("mapa", "encontro")
    elementos = ("mapa_avatar", "encontro_bola", "encontro_alvo", "botao_fechar")

    def __init__(self) -> None:
        super().__init__()
        self.atual: Encontro | None = None
        self.idx_busca = 0
        self.bola_atual: str | None = None
        self._avisou_iv = False
        self.movimento = None             # o Bot liga: pausar o andar automático para caçar parado
        self.aprendiz: AprendizArremesso | None = None
        self.modelo = None                         # o Bot liga: ModeloArremesso (regressão)
        self.cacando = False
        self.toques_caca = 0
        self.fim_ultima_caca = -1e9
        self.aguardar_resultado_ate = -1e9   # após acerto/OK: animações; não "recuperar" a tela
        self.ultimo_toque: tuple[int, float] | None = None   # (índice do ponto de busca, quando)
        self.evitar: dict[int, float] = {}   # pontos que abriram algo que não é Pokémon
        self.tentados: list[tuple[int, int]] = []   # posições já tocadas nesta caçada
        self.aprendiz_toques = None                  # o Bot liga (recompensa por toque no mapa)
        self.sem_bolas_desde = -1e9
        self.vistos_seguidos = 0
        self.ultimo_mapa_marcado = -1e9
        self.toque_pendente: tuple | None = None   # (tipo da mancha, quando tocou, recorte)
        self.coletor = None                        # o Bot liga: guarda dados de treino
        self.classificador = None                  # o Bot liga se houver dados: "é Pokémon?"
        self.retreinar = None                      # o Bot liga: função que retreina o classificador
        self.ultimos_arremessos: list[bool] = []   # trava das bolas (acertou?)
        self._executor = None
        self.ultima_exploracao = -1e9
        self._sucesso_desde = None
        self._sucesso_print = False
        self.janela_corte = {"abriu": 0, "nada": 0, "era": 0, "nao": 0}
        self._corte_auto: float | None = None
        self.yolo = None                           # o Bot liga: detector de objetos (se treinado)
        import threading as _th
        self._trava_cand = _th.RLock()
        self._analise = None
        self._analise_ligada = False
        self._thread_analise = None
        self.exploracao_pendente = False
        self._linha_ultima = None                  # (encontro, posição, texto) da última linha do IV vista
        self._esperando_info = False               # encontro ainda sem a informação que o modo exige
        self.multitoque = None                     # o Bot liga: Multitoque (fast catch)
        self.depois_rapida_ate = -1e9
        self.diag_rapida = 0
        self.lista_negra: list = []                # recortes que abriram ginásio/reide/etc.
        self.bolas_conhecidas: int | None = None
        self.encontros_desde_bolas = 0
        self.mira_ruim_ate = -1e9
        self.exemplos_novos = 0
        self.proxima_caca = -1e9
        self.encontros_na_caca = 0

    def marcar_evitar(self, ctx: Contexto, motivo: str, certeza: bool = True) -> None:
        """O último toque de busca abriu algo que não é Pokémon (pokéstop da Rocket, ginásio,
        reide, pokéstop já girado...): não tocar mais naquele ponto até o fim da volta."""
        if self.toque_pendente is not None:
            if certeza:
                corte = self.toque_pendente[2]
                if corte is not None and getattr(corte, "size", 0):
                    # lista negra visual: ginásio, reide, Power Spot... não toca mais em nada parecido
                    self.lista_negra.append(corte)
                    self.lista_negra = self.lista_negra[-int(ctx.cfg.get("captura.lista_negra_max", 80)):]
                    self._salvar_lista_negra(corte)
                self._recompensar_toque(ctx, False)      # abriu algo conhecido que não é Pokémon
            else:
                self.tela_incerta()
        if self.ultimo_toque is None or ctx.relogio() - self.ultimo_toque[1] > 6:
            return
        idx = self.ultimo_toque[0]
        self.evitar[idx] = ctx.relogio() + float(ctx.cfg.get("captura.evitar_ponto_s", 300))
        self.ultimo_toque = None
        log.info("Ponto de busca %d abriu %s; evitando esse ponto.", idx, motivo)

    def esperando_resultado(self, ctx: Contexto) -> bool:
        return ctx.relogio() < self.aguardar_resultado_ate

    def _fugir(self, ctx: Contexto) -> None:
        """Botão de fugir se calibrado; senão o voltar do Android (que foge do encontro)."""
        if not (ctx.visao.calibrado("encontro_botao_fugir") and ctx.ctl.tocar_ponto("encontro_botao_fugir")):
            ctx.ctl.voltar()

    # ================================================================ mapa
    def ao_voltar_ao_mapa(self, ctx: Contexto) -> None:
        """Chamado quando o mapa aparece: fecha a contabilidade do encontro."""
        self.aguardar_resultado_ate = -1e9
        e = self.atual
        if e is None:
            return
        self.atual = None
        if ctx.observar:
            return
        if e.indefinido:
            ctx.ritmo.registrar_encontro(False)
            log.info("Fast catch INDEFINIDO: %s; não conta captura nem fuga.", e.nome or "Pokémon")
        elif not e.fugimos:
            n = ctx.banco.incrementar("fugas")
            ctx.ritmo.registrar_encontro(False)
            log.info("Pokémon %sfugiu após %d arremesso(s) (fugas hoje: %d)",
                     f"{e.nome} " if e.nome else "", e.arremessos, n)
        self._avaliar_ritmo(ctx)

    def pontos_busca(self, ctx: Contexto) -> list[tuple[int, int]]:
        ax, ay = ctx.visao.ponto("mapa_avatar")
        r = float(ctx.cfg.get("captura.pontos_busca_raio", 230))
        n = max(4, int(ctx.cfg.get("captura.pontos_busca_quantidade", 12)))
        pts = []
        for anel, fator in enumerate((1.0, 0.6)):
            for i in range(n):
                ang = 2 * math.pi * (i + 0.5 * anel) / n
                pts.append((int(ax + r * fator * math.cos(ang)), int(ay + r * fator * 0.8 * math.sin(ang))))
        return pts

    def no_mapa(self, ctx: Contexto, q: Quadro) -> bool:
        """Tenta abrir um encontro. Retorna True se tocou em algo."""
        if ctx.sem_bolas:
            if ctx.relogio() - self.sem_bolas_desde > 60 * float(ctx.cfg.get("captura.reconferir_bolas_min", 10)):
                log.info("Reconferindo as Pokébolas: voltando a tentar capturar.")
                ctx.sem_bolas = False         # o próximo encontro relê (e confirma) a quantidade
            elif self.cacando:                # sem bolas no meio da caçada: volta a andar (pokéstops)
                self._terminar_caca(ctx)
                return True
            else:
                return False
        if ctx.cfg.get("captura.detectar_pokemon", True):
            return self._no_mapa_direto(ctx, q)
        alvo = None
        if ctx.visao.calibrado("pokemon_mapa"):
            try:
                achados = ctx.visao.achar_todos(q.img, "pokemon_mapa", maximo=10)
            except Exception:  # noqa: BLE001
                achados = []
            if achados:
                ax, ay = ctx.visao.ponto("mapa_avatar")
                melhor = min(achados, key=lambda a: (a.x - ax) ** 2 + (a.y - ay) ** 2)
                alvo = (melhor.x, melhor.y, "pokemon_mapa")
        pts = self.pontos_busca(ctx)
        if alvo is None and not self._preparar_caca(ctx, q, len(pts)):
            return False
        if alvo is None:
            agora = ctx.relogio()
            for _ in range(len(pts)):                 # pula pontos marcados para evitar
                idx = self.idx_busca % len(pts)
                if self.evitar.get(idx, 0) <= agora:
                    break
                self.idx_busca += 1
                self.toques_caca += 1
            x, y = pts[idx]
            self.idx_busca += 1
            self.toques_caca += 1
            self.ultimo_toque = (idx, agora)
            alvo = (x, y, f"ponto de busca {idx}")
        ctx.ctl.tocar(alvo[0], alvo[1], alvo[2])
        ctx.dormir(float(ctx.cfg.get("captura.espera_toque_mapa_s", 0.8)))
        if self.cacando and self.toques_caca >= len(pts):
            self._terminar_caca(ctx)
        return True

    # ---------------------------------------------------------------- caça direta (detecção)
    def _candidatos(self, ctx: Contexto, q: Quadro, minimo: float | None = None,
                    andando: bool = False, corte_grade: float | None = None) -> list:
        with self._trava_cand:
            return self._candidatos_sem_trava(ctx, q, minimo, andando, corte_grade)

    def _analisador(self, ctx: Contexto) -> None:
        """PROCESSAMENTO EM PARALELO: enquanto o bot anda caçando, analisa o mapa o tempo todo;
        na hora de tocar, o resultado (recente) já está pronto."""
        while not ctx.parada_pedida:
            if not self._analise_ligada:
                time.sleep(0.15)
                continue
            try:
                q = ctx.ctl.capturar()
                if q.tela != "mapa":
                    time.sleep(0.2)
                    continue
                minimo = float(ctx.cfg.get("captura.prob_minima_andando", 0.5))
                t0 = time.monotonic()
                cands = self._candidatos(ctx, q, minimo, andando=True)
                self._analise = (q, cands, time.monotonic())
                # no máximo N análises por segundo: o resto do processador fica para o jogo
                folga = 1.0 / float(ctx.cfg.get("captura.analise_por_segundo", 3)) - (time.monotonic() - t0)
                if folga > 0:
                    time.sleep(folga)
            except Exception as e:  # noqa: BLE001 - a linha principal segue analisando sozinha
                log.debug("Análise em paralelo: %s", e)
                time.sleep(0.5)

    def _candidatos_sem_trava(self, ctx: Contexto, q: Quadro, minimo: float | None = None,
                              andando: bool = False, corte_grade: float | None = None) -> list:
        """Candidatos a Pokémon, do melhor para o pior. Duas fontes, ambas julgadas pelo
        classificador (treinado com os toques do próprio bot):
          - GRADE: varre a área do avatar recorte por recorte (acha Pokémon de qualquer cor);
          - COR RARA: as manchas do detector antigo (só somam candidatos).
        Nada perto de reide/ginásio com reide/Power Spot (balão rosa), nada parecido com o que
        já abriu ginásio/reide (lista negra) e nada onde já se tocou."""
        avatar = ctx.visao.ponto("mapa_avatar")
        alcance = float(ctx.cfg.get("captura.alcance_deteccao", 0.42))
        # detector de objetos + rede de recortes JUNTOS: cada um cobre o que o outro perde
        # (ex.: o de objetos treinado só com prints de noite não vê quase nada de dia)
        do_yolo = (self._yolo_brutos(ctx, q, avatar, alcance)
                   if self.yolo is not None and bool(ctx.cfg.get("captura.usar_yolo", True)) else [])
        cands = detectar_pokemon(q.img, avatar, alcance)
        probs: dict[tuple[int, int], float] = {}
        rede = getattr(self.classificador, "tipo", "") == "cnn"
        if self.classificador is not None:
            if rede:
                # a rede treinada dá notas bem decididas: cortes próprios (medidos em telas não vistas)
                minimo = float(ctx.cfg.get("captura.rede_minimo", 0.9))
                if corte_grade is not None:
                    corte_grade = float(ctx.cfg.get("captura.rede_explorar", 0.5))
                else:
                    corte_grade = self.corte_rede(ctx)
            if minimo is None:
                minimo = float(ctx.cfg.get("captura.prob_minima_pokemon", 0.0))
            for c, pr in zip(cands, self.classificador.probabilidades([recorte(q.img, c.x, c.y) for c in cands])):
                probs[(c.x, c.y)] = float(pr)
            cands = [c for c in cands if probs[(c.x, c.y)] >= minimo]
            if bool(ctx.cfg.get("captura.grade", True)):
                corte = corte_grade if corte_grade is not None else float(
                    ctx.cfg.get("captura.grade_minimo_andando" if andando else "captura.grade_minimo",
                                0.75 if andando else 0.6))
                for c, p in self._varrer_grade(ctx, q, avatar, alcance, corte):
                    if all((c.x - o.x) ** 2 + (c.y - o.y) ** 2 > 40 ** 2 for o in cands):
                        cands.append(c)
                        probs[(c.x, c.y)] = p
        for c, conf in do_yolo:
            if all((c.x - o.x) ** 2 + (c.y - o.y) ** 2 > 40 ** 2 for o in cands):
                cands.append(c)
                probs[(c.x, c.y)] = max(probs.get((c.x, c.y), 0.0), conf)
        baloes = baloes_rosa(q.img)
        if baloes:
            cands = [c for c in cands if not perto_de_estrutura(c.x, c.y, baloes)]
        raio = float(ctx.cfg.get("captura.raio_ja_tentado_px", 28))
        cands = [c for c in cands
                 if all((c.x - x) ** 2 + (c.y - y) ** 2 > raio * raio for x, y in self.tentados)]
        if self.lista_negra and cands:
            limiar = float(ctx.cfg.get("captura.lista_negra_semelhanca", 0.7))
            cands = [c for c in cands if not self._parece_lista_negra(recorte(q.img, c.x, c.y), limiar)]
        if self.classificador is not None:
            return sorted(cands, key=lambda c: c.distancia / (0.2 + probs.get((c.x, c.y), 0.0)))
        return self.aprendiz_toques.ordenar(cands) if self.aprendiz_toques else cands

    def _yolo_brutos(self, ctx: Contexto, q: Quadro, avatar, alcance: float) -> list:
        """Detector de objetos: [(Candidato, confiança)] na área de procura (sem os filtros comuns)."""
        h, w = q.img.shape[:2]
        ax, ay = avatar
        out = []
        try:
            dets = self.yolo.detectar(q.img, float(ctx.cfg.get("captura.yolo_conf", 0.4)))
        except Exception as e:  # noqa: BLE001
            log.debug("Detector de objetos falhou: %s", e)
            return out
        for x, y, conf in dets:
            dist = ((x - ax) ** 2 + ((y - ay) * 1.4) ** 2) ** 0.5
            if dist > w * alcance or (abs(x - ax) < 40 and -90 < y - ay < 50) or not (h * 0.3 < y < h * 0.87):
                continue
            out.append((Candidato(x, y, dist, 600, 0), conf))
        return out

    def _varrer_grade(self, ctx: Contexto, q: Quadro, avatar, alcance: float, corte: float) -> list:
        """Varre a área em volta do avatar em grade e devolve [(Candidato, prob)] com um por
        Pokémon (supressão de não-máximos)."""
        img = q.img
        h, w = img.shape[:2]
        ax, ay = avatar
        passo = int(ctx.cfg.get("captura.grade_passo_px", 32))
        posicoes = []
        for y in range(int(h * 0.36), int(h * 0.84), passo):
            for x in range(30, w - 30, passo):
                dist = ((x - ax) ** 2 + ((y - ay) * 1.4) ** 2) ** 0.5
                if dist > w * alcance or (abs(x - ax) < 40 and -90 < y - ay < 50):
                    continue
                posicoes.append((x, y, dist))
        notas = self.classificador.probabilidades([recorte(img, x, y) for x, y, _ in posicoes])
        pontos = sorted(((float(p), x, y, d) for p, (x, y, d) in zip(notas, posicoes)), reverse=True)
        escolhidos: list = []
        hsv = None
        for p, x, y, dist in pontos:
            if p < corte:
                break
            if any((x - c.x) ** 2 + (y - c.y) ** 2 <= 50 ** 2 for c, _ in escolhidos):
                continue
            if hsv is None:
                hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            matiz = int(np.median(hsv[max(0, y - 12):y + 12, max(0, x - 12):x + 12, 0]))
            escolhidos.append((Candidato(x, y, dist, 600, matiz), p))
        return escolhidos

    def corte_rede(self, ctx: Contexto) -> float:
        """Corte da rede: o ajustado automaticamente (salvo no banco) ou o do config."""
        if self._corte_auto is None and bool(ctx.cfg.get("captura.auto_corte", True)):
            try:
                v = ctx.banco.obter("auto:rede_corte", "")
                self._corte_auto = float(v) if v else None
            except (ValueError, AttributeError):
                self._corte_auto = None
        if self._corte_auto is not None and bool(ctx.cfg.get("captura.auto_corte", True)):
            return self._corte_auto
        return float(ctx.cfg.get("captura.rede_corte", 0.9))

    def _ajustar_corte(self, ctx: Contexto) -> None:
        """AJUSTE AUTOMÁTICO do corte, medido no próprio jogo:
          - precisão = toques normais que abriram Pokémon / toques normais;
          - perda    = explorações que ERAM Pokémon / explorações (o que o corte deixava passar).
        Acerta bem e perde muito -> baixa o corte; erra muito -> sobe. Passo pequeno, com limites."""
        if not bool(ctx.cfg.get("captura.auto_corte", True)) or getattr(self.classificador, "tipo", "") != "cnn":
            return
        j = self.janela_corte
        normais = j["abriu"] + j["nada"]
        if normais < int(ctx.cfg.get("captura.auto_min_toques", 20)):
            return
        precisao = j["abriu"] / normais
        explor = j["era"] + j["nao"]
        perda = j["era"] / explor if explor else 0.0
        atual = self.corte_rede(ctx)
        passo = float(ctx.cfg.get("captura.auto_passo", 0.03))
        lo, hi = float(ctx.cfg.get("captura.auto_min", 0.6)), float(ctx.cfg.get("captura.auto_max", 0.95))
        novo = atual
        if precisao < float(ctx.cfg.get("captura.auto_precisao_min", 0.6)):
            novo = min(hi, atual + passo)
        elif (explor >= int(ctx.cfg.get("captura.auto_min_exploracoes", 8))
              and precisao >= float(ctx.cfg.get("captura.auto_precisao_boa", 0.75))
              and perda >= float(ctx.cfg.get("captura.auto_perda_max", 0.4))):
            novo = max(lo, atual - passo)
        elif explor < int(ctx.cfg.get("captura.auto_min_exploracoes", 8)):
            return                                   # espera mais explorações antes de fechar a janela
        log.info("Ajuste do corte: precisão %.0f%% (%d toques), perda %.0f%% (%d explorações) -> corte %.2f%s",
                 100 * precisao, normais, 100 * perda, explor, novo, "" if novo == atual else f" (era {atual:.2f})")
        self._corte_auto = round(novo, 3)
        try:
            ctx.banco.guardar("auto:rede_corte", str(self._corte_auto))
        except AttributeError:
            pass
        self.janela_corte = {"abriu": 0, "nada": 0, "era": 0, "nao": 0}

    def tela_incerta(self) -> None:
        """Apareceu uma tela que o bot não reconhece depois do toque: o resultado do toque
        fica inconclusivo (trava contra aprender errado)."""
        if self.toque_pendente is not None:
            self.toque_pendente = self.toque_pendente[:6] + (True,)

    def _descartar_toque(self, motivo: str) -> None:
        if self.exploracao_pendente:
            log.info("Exploração: inconclusiva (%s).", motivo)
        self.exploracao_pendente = False
        if self.toque_pendente is not None:
            log.info("Toque em mancha %s: inconclusivo (%s); não aprendo nada com ele.",
                     self.toque_pendente[0], motivo)
        self.toque_pendente = None

    def _mancha_perto(self, ctx: Contexto, q: Quadro, x: int, y: int, corte=None, raio: int | None = None):
        """A coisa tocada continua ali (o toque pode ter passado raspando)? Compara o recorte de
        ANTES do toque com a imagem de agora perto do mesmo ponto (rodar o detector de novo
        oscila de um print para outro). Devolve (x, y) de onde ela está agora, ou None."""
        if corte is None or corte.size == 0:
            return None
        raio = int(raio if raio is not None else ctx.cfg.get("captura.raio_mesma_mancha_px", 40))
        ch, cw = corte.shape[:2]
        h, w = q.img.shape[:2]
        x0, y0 = max(0, x - cw // 2 - raio), max(0, y - ch // 2 - raio)
        x1, y1 = min(w, x + cw // 2 + raio + 1), min(h, y + ch // 2 + raio + 1)
        area = q.img[y0:y1, x0:x1]
        if area.shape[0] < ch or area.shape[1] < cw:
            return None
        res = cv2.matchTemplate(area, corte, cv2.TM_CCOEFF_NORMED)
        _, val, _, (lx, ly) = cv2.minMaxLoc(res)
        if val < float(ctx.cfg.get("captura.mesma_mancha_semelhanca", 0.7)):
            return None
        return x0 + lx + cw // 2, y0 + ly + ch // 2

    def _recompensar_toque(self, ctx: Contexto, abriu_encontro: bool) -> None:
        """Fecha a conta do último toque no mapa: encontro = recompensa; o resto não."""
        if self.toque_pendente is None:
            return
        tipo, _, corte = self.toque_pendente[:3]
        self.toque_pendente = None
        explorou = self.exploracao_pendente
        if explorou:
            self.janela_corte["era" if abriu_encontro else "nao"] += 1
        else:
            self.janela_corte["abriu" if abriu_encontro else "nada"] += 1
        self._ajustar_corte(ctx)
        if explorou:
            tipo = f"{tipo}_explorou"          # marca no arquivo: dá para contar o que a exploração ensinou
        if self.exploracao_pendente:
            # o ERRO DE OMISSÃO medido: um ponto que o bot ignoraria e que era (ou não) Pokémon
            self.exploracao_pendente = False
            if abriu_encontro:
                log.info("Exploração: ERA Pokémon (eu teria deixado passar) -> exemplo CONFIRMADO salvo para a rede.")
            else:
                log.info("Exploração: não era Pokémon (ignorar estava certo).")
        if self.coletor is not None and not ctx.observar:
            self.coletor.toque_mapa(corte, tipo, abriu_encontro)
            self.exemplos_novos += 1
            if self.retreinar is not None and                     self.exemplos_novos >= int(ctx.cfg.get("treino.retreinar_a_cada", 20)):
                self.exemplos_novos = 0
                novo = self.retreinar()           # aprende DURANTE o jogo, não só ao reiniciar
                if novo is not None:
                    self.classificador = novo
        if self.aprendiz_toques and not ctx.observar:
            self.aprendiz_toques.registrar(tipo, abriu_encontro)
            log.info("Toque em mancha %s: %s (chance aprendida %.0f%%)", tipo,
                     "ENCONTRO (recompensa)" if abriu_encontro else "nada", 100 * self.aprendiz_toques.nota(tipo))

    def _no_mapa_direto(self, ctx: Contexto, q: Quadro) -> bool:
        """Vê os Pokémon no mapa e toca direto neles, do mais perto para o mais longe.
        Andando: só pausa quando há candidato perto; quando acabam, retoma o andar."""
        agora = ctx.relogio()
        if self.toque_pendente is not None:
            if agora - self.toque_pendente[1] < float(ctx.cfg.get("captura.janela_encontro_s", 1.2)):
                return True                      # o encontro pode estar abrindo: não toca de novo ainda
            _, _, corte, px, py, tentativa, incerto = self.toque_pendente
            if incerto:
                self._descartar_toque("apareceu uma tela que não reconheço")
            else:
                perto = self._mancha_perto(ctx, q, px, py, corte)
                tipo_p = self.toque_pendente[0]
                if perto is None:
                    # a mancha sumiu ou andou: pode ter sido um Pokémon que se mexeu
                    self._descartar_toque("a mancha sumiu ou mudou de lugar")
                elif tentativa < int(ctx.cfg.get("captura.toques_para_negar", 2)):
                    # continua ali: o toque pode ter passado raspando; confere com mais um toque
                    nx, ny = perto
                    self.toque_pendente = (tipo_p, agora, corte, nx, ny, tentativa + 1, False)
                    self.toques_caca += 1
                    log.info("Toque em mancha %s sem resultado; a mancha continua ali, confiro de novo em (%d, %d).",
                             tipo_p, nx, ny)
                    ctx.ctl.tocar(nx, ny, f"Pokémon em ({nx}, {ny}) (conferindo)")
                    ctx.dormir(float(ctx.cfg.get("captura.espera_toque_mapa_s", 0.8)))
                    return True
                elif agora < self.depois_rapida_ate:
                    self._descartar_toque("pode ser a 'sombra' de um Pokémon do fast catch")
                else:
                    self._recompensar_toque(ctx, False)   # falhou de novo no mesmo lugar: não é Pokémon
        if agora < self.mira_ruim_ate and not self.cacando:
            return False      # trava das bolas: mira ruim recente, não começa caçada agora
        mov = self.movimento
        if (mov is not None and not self.cacando and mov.modo_efetivo(ctx) == "andar_automatico"
                and mov._estado_logado is None and ctx.relogio() - mov.ultimo_abrir_menu >= 60):
            return False     # menu do PGSharp fechado: deixa o movimento abrir a estrela antes de caçar
        com_pausa = mov is not None and mov.andando(ctx) and mov.pode_pausar(ctx)
        if not self.cacando and not com_pausa and agora - self.fim_ultima_caca > 60:
            self.tentados.clear()                 # parado sem andar: de vez em quando tenta de novo
        cands = self._candidatos(ctx, q)
        if self.coletor is not None and not ctx.observar and not self.cacando \
                and agora - self.ultimo_mapa_marcado >= float(ctx.cfg.get("treino.mapa_a_cada_s", 30)):
            # de tempos em tempos, um print com o que o detector viu (para achar Pokémon que passaram batido)
            self.ultimo_mapa_marcado = agora
            self.coletor.mapa_marcado(q.img, cands, ctx.visao.ponto("mapa_avatar"), "andando")
        if not cands:
            self.vistos_seguidos = 0
            if self.cacando:
                self._terminar_caca(ctx)
                return True                  # houve toque (retomar): o próximo passo lê print novo
            return False
        if com_pausa and not self.cacando and bool(ctx.cfg.get("captura.cacar_andando", True)):
            # caça SEM pausar o andar (pausar e retomar custava vários segundos por caçada): só toca
            # onde o classificador tem confiança alta, porque um toque no chão abre o diálogo
            # "Parar Andar Automático?" (que o movimento cancela)
            if self.classificador is not None:
                pronta = None
                if bool(ctx.cfg.get("captura.analise_paralela", True)):
                    if self._thread_analise is None or not self._thread_analise.is_alive():
                        import threading
                        self._thread_analise = threading.Thread(target=self._analisador, args=(ctx,),
                                                                name="analise-mapa", daemon=True)
                        self._thread_analise.start()
                    self._analise_ligada = True
                    a = self._analise
                    if a is not None and time.monotonic() - a[2] <= float(ctx.cfg.get("captura.analise_idade_max_s", 1.2)):
                        pronta = a
                if pronta is not None:
                    q, cands = pronta[0], list(pronta[1])          # resultado já pronto: toca na hora
                    self._analise = None
                    raio = float(ctx.cfg.get("captura.raio_ja_tentado_px", 28))
                    cands = [c for c in cands if all((c.x - x) ** 2 + (c.y - y) ** 2 > raio * raio
                                                     for x, y in self.tentados)]
                else:
                    cands = self._candidatos(ctx, q, float(ctx.cfg.get("captura.prob_minima_andando", 0.5)),
                                             andando=True)
                if (agora - self.ultima_exploracao >= float(ctx.cfg.get("captura.explorar_a_cada_s", 20))
                        and random.random() < float(ctx.cfg.get("captura.explorar_chance", 0.3))):
                    # EXPLORAÇÃO: toca no melhor candidato "incerto" (que não entraria pelo corte de
                    # confiança) para aprender com ele: sem isso o classificador só aprende com o que
                    # já acha e nunca com o que deixa passar. Roda mesmo havendo candidatos confiáveis.
                    # notas baixas também (espécies que a rede nunca viu ficam com 0,3-0,5): sem isso
                    # elas nunca seriam tocadas e o bot nunca aprenderia com elas
                    incertos = [c for c in self._candidatos(ctx, q, corte_grade=float(
                                    ctx.cfg.get("captura.explorar_nota_minima", 0.35)))
                                if all((c.x - o.x) ** 2 + (c.y - o.y) ** 2 > 40 ** 2 for o in cands)]
                    if incertos:
                        cands = incertos[:1]
                        self.ultima_exploracao = agora
                        self.exploracao_pendente = True
                        log.info("Explorando: toque num candidato incerto em (%d, %d) para aprender.",
                                 cands[0].x, cands[0].y)
            if not cands:
                return False
            if len(self.tentados) > 20:
                self.tentados = self.tentados[-10:]
            self.toques_caca = 0
        elif com_pausa and not self.cacando:
            if agora < self.proxima_caca:
                return False
            # andando, um print isolado engana (mapa em movimento): só pausa se 2 prints seguidos virem
            self.vistos_seguidos += 1
            if self.vistos_seguidos < int(ctx.cfg.get("captura.prints_para_pausar", 2)):
                return False
            self.vistos_seguidos = 0
            if ctx.observar:
                log.info("[OBSERVAR] %d Pokémon perto; pausaria o andar e tocaria em (%d, %d).",
                         len(cands), cands[0].x, cands[0].y)
                self.proxima_caca = agora + 20
                return False
            if not mov.pausar(ctx, q):
                log.info("Não consegui pausar o andar; tento de novo depois.")
                mov.pausa_pedida = False
                self.proxima_caca = agora + 15
                return False
            self.cacando = True
            self.toques_caca = 0
            self.encontros_na_caca = 0
            q = ctx.capturar()                    # parado: posições novas, exatas
            if q.tela != "mapa":
                return True
            cands = self._candidatos(ctx, q)
            log.info("Andar pausado: %d Pokémon por perto.", len(cands))
            if self.coletor is not None:
                self.coletor.mapa_marcado(q.img, cands, ctx.visao.ponto("mapa_avatar"), "cacada")
            if not cands:
                self._terminar_caca(ctx)
                return True
        if self.toques_caca >= int(ctx.cfg.get("captura.max_toques_caca", 30)):
            self._terminar_caca(ctx)
            return True
        alvo = cands[0]
        corte = recorte(q.img, alvo.x, alvo.y)
        tx, ty = alvo.x, alvo.y
        if bool(ctx.cfg.get("captura.rastrear_antes_do_toque", True)):
            # a análise leva ~1-2 s e, andando, o mapa anda: procura o MESMO Pokémon num print novo
            q2 = ctx.capturar()
            if q2.tela != "mapa":
                return True
            raio_r = int(ctx.cfg.get("captura.raio_rastreio_px", 110))
            novo = self._mancha_perto(ctx, q2, alvo.x, alvo.y, corte, raio=raio_r)
            if novo is None and self.yolo is not None:
                # o Pokémon do mapa fica ANIMADO (pula, gira): a comparação de recortes falhava
                # em ~390 de cada ~450 achados (2026-11-22). O detector de objetos o reacha.
                try:
                    dets = self.yolo.detectar(q2.img, float(ctx.cfg.get("captura.yolo_conf", 0.4)) * 0.75)
                except Exception:  # noqa: BLE001
                    dets = []
                perto = [(x, y) for x, y, _ in dets if (x - alvo.x) ** 2 + (y - alvo.y) ** 2 <= raio_r ** 2]
                if perto:
                    novo = min(perto, key=lambda p: (p[0] - alvo.x) ** 2 + (p[1] - alvo.y) ** 2)
            if novo is None:
                # só desiste do ponto na 2ª falha seguida perto dele (antes: na 1ª, para sempre)
                agora_r = ctx.relogio()
                self.falhas_rastreio = [(x, y, t) for x, y, t in getattr(self, "falhas_rastreio", [])
                                        if agora_r - t < 30]
                if any((x - alvo.x) ** 2 + (y - alvo.y) ** 2 <= 60 ** 2 for x, y, _ in self.falhas_rastreio):
                    self.tentados.append((alvo.x, alvo.y))
                self.falhas_rastreio.append((alvo.x, alvo.y, agora_r))
                log.debug("Candidato em (%d, %d) não reencontrado no print novo; não toco.", alvo.x, alvo.y)
                return True
            tx, ty = novo
            # andando, o mapa continua se mexendo entre este print e o toque: prevê a posição
            # no instante do toque pela velocidade medida entre os dois prints
            dt = float(getattr(q2, "ts", 0) - getattr(q, "ts", 0))
            if 0.05 < dt < 3.0:
                lat = float(ctx.cfg.get("captura.latencia_toque_s", 0.25))
                vx, vy = (tx - alvo.x) / dt, (ty - alvo.y) / dt
                if abs(vx) * lat < 120 and abs(vy) * lat < 120:      # ignora saltos absurdos
                    tx, ty = int(tx + vx * lat), int(ty + vy * lat)
            q = q2
        self.tentados.append((tx, ty))
        self.toques_caca += 1
        self.ultimo_toque = (-1, agora)
        self.toque_pendente = (alvo.tipo(), ctx.relogio(), corte, tx, ty, 1, False)
        ctx.ctl.tocar(tx, ty, f"Pokémon em ({tx}, {ty})")
        ctx.dormir(float(ctx.cfg.get("captura.espera_toque_mapa_s", 0.8)))
        return True

    # ---------------------------------------------------------------- caçada parada
    def _preparar_caca(self, ctx: Contexto, q: Quadro, n_pontos: int) -> bool:
        """Com o andar automático, caça em rajadas: pausa o andar, toca uma volta
        completa de pontos em torno do avatar (parado, os toques acertam) e retoma.
        Entre rajadas o avatar anda. Retorna False se não é hora de tocar."""
        mov = self.movimento
        if mov is None or not mov.andando(ctx):
            return True                     # sem andar automático: toca normalmente
        if self.cacando:
            return True
        if ctx.relogio() - self.fim_ultima_caca < float(ctx.cfg.get("captura.caca_a_cada_s", 25)):
            return False                    # andando entre rajadas
        if not mov.pode_pausar(ctx):
            return True                     # sem calibração de pausa: tenta andando mesmo
        if ctx.observar:
            log.info("[OBSERVAR] Pausaria o andar automático para caçar parado.")
            self.fim_ultima_caca = ctx.relogio()
            return False
        if not mov.pausar(ctx, q):
            log.info("Não consegui pausar o andar; tento de novo depois.")
            mov.pausa_pedida = False
            self.fim_ultima_caca = ctx.relogio()
            return False
        log.info("Andar pausado: caçando em volta do avatar (%d pontos).", n_pontos)
        self.cacando = True
        self.toques_caca = 0
        return True

    def _terminar_caca(self, ctx: Contexto) -> None:
        self.cacando = False
        self.toques_caca = 0
        self.evitar.clear()                       # andando, o mapa muda: os pontos valem de novo
        self.tentados.clear()
        agora = ctx.relogio()
        self.fim_ultima_caca = agora
        # achou algo: pode pausar de novo logo; só alarme falso: espera mais (não trava o andar)
        espera = "captura.caca_a_cada_s" if self.encontros_na_caca else "captura.caca_sem_sucesso_s"
        self.proxima_caca = agora + float(ctx.cfg.get(espera, 3 if self.encontros_na_caca else 20))
        if self.movimento is not None and self.movimento.pausa_pedida:
            log.info("Caça terminada (%d encontro(s)); retomando o andar automático.", self.encontros_na_caca)
            self.movimento.retomar(ctx)

    # ================================================================ encontro
    def no_encontro(self, ctx: Contexto, q: Quadro) -> None:
        self.aguardar_resultado_ate = -1e9          # o Pokémon escapou da bola: segue o encontro
        if self.atual is None:
            self._iniciar(ctx, q)
        e = self.atual
        assert e is not None
        e.indefinido = False                        # ainda no encontro: a história continua
        self._completar_leitura(e)
        self._conferir_shiny(ctx, q, e)
        if (self._esperando_info and e.arremessos == 0 and not e.fugimos
                and ctx.relogio() - e.inicio < float(ctx.cfg.get("captura.espera_iv_s", 3))):
            # a linha do PGSharp aparece um pouco depois do encontro: tenta de novo
            if e.iv is None and (ctx.modo == "filtro_iv" or e.shiny):
                e.iv = self._ler_iv(ctx, q)
            if not self._falta_informacao(ctx, e):
                self._esperando_info = False
                self._decidir(ctx, e)
                log.info("Conferido: IV %s -> %s (%s)", e.iv or "?", "CAPTURAR" if e.capturar else "FUGIR", e.motivo)
                if not e.capturar and not ctx.observar:
                    e.fugimos = True
                    ctx.banco.incrementar("fugas_filtro")
                    ctx.ritmo.registrar_encontro(False)
                    self._fugir(ctx)
                    e.ultimo_fugir = ctx.relogio()
                    e.toques_fugir = 1
                    return
            else:
                return             # ainda não sei: no filtro, não arremessa antes de saber
        if ctx.observar:
            return  # decisão já registrada no log; nada mais a fazer
        agora = ctx.relogio()

        if e.fugimos or not e.capturar:
            if agora - e.ultimo_fugir >= 3.0:
                if e.toques_fugir >= 4:
                    ctx.fechar_tela(q)
                else:
                    self._fugir(ctx)
                e.toques_fugir += 1
                e.ultimo_fugir = agora
            return

        if e.arremessos >= int(ctx.cfg.get("captura.max_arremessos", 12)):
            log.info("Limite de %d arremessos; desistindo do encontro.", e.arremessos)
            e.fugimos = True
            ctx.banco.incrementar("fugas")
            ctx.ritmo.registrar_encontro(False)
            self._fugir(ctx)
            e.ultimo_fugir = agora
            return

        if not self._bola_pronta(ctx, q, e, agora):
            return

        if not e.bola_ok:
            especial = self._especial(ctx, e)
            if especial:
                log.info("Pokémon especial (%s): usando a bola especial.", especial)
            self._escolher_bola(ctx, "captura.bola_shiny" if especial else "captura.bola")
            e.bola_ok = True
            return  # novo print antes de arremessar
        if not e.fruta_ok:
            e.fruta_ok = True
            if self._usar_fruta(ctx, e):
                self._aplicar_fruta(ctx, ctx.cfg.get("captura.fruta", "fruta_frambo_dourada"))
                return
        acertou = self._arremessar(ctx, q)
        e.arremessos += 1
        e.ultimo_arremesso = ctx.relogio()


    def _bola_pronta(self, ctx: Contexto, q: Quadro, e: Encontro, agora: float) -> bool:
        decorrido = agora - e.ultimo_arremesso
        if ctx.visao.calibrado("encontro_bola_pronta"):
            return decorrido >= 2.5 and ctx.achar(q, "encontro_bola_pronta") is not None
        return decorrido >= float(ctx.cfg.get("captura.espera_pos_arremesso_s", 9))

    @staticmethod
    def _especial(ctx: Contexto, e: Encontro) -> str:
        """Shiny ou IV alto merecem a bola e a fruta especiais (pedido de 25/11). Fruta em todo
        encontro não existe mais: o PGSharp gratuito já faz isso."""
        if e.shiny:
            return "shiny"
        pct = getattr(e.iv, "porcentagem", None)
        if pct is not None and pct >= float(ctx.cfg.get("captura.iv_alto_porcentagem", 90)):
            return f"IV {pct:.0f}%"
        return ""

    def _usar_fruta(self, ctx: Contexto, e: Encontro) -> bool:
        if not ctx.visao.calibrado("encontro_botao_frutas"):
            return False
        return bool(self._especial(ctx, e))

    @staticmethod
    def _decidir(ctx: Contexto, e: Encontro) -> None:
        e.capturar, e.motivo = decidir_captura(
            ctx.modo, ctx.filtro, e.iv, e.shiny, bool(ctx.cfg.get("so_shiny_ignora_iv", True)),
            e.shiny or e.linha_vista)

    @staticmethod
    def _falta_informacao(ctx: Contexto, e: Encontro) -> bool:
        """O modo precisa de algo que ainda não apareceu na tela (IV ou a linha do PGSharp)?"""
        if ctx.modo == "filtro_iv":
            return e.iv is None and not e.shiny
        if ctx.modo == "so_shiny":
            if not e.shiny:
                return not e.linha_vista
            return e.iv is None and not ctx.cfg.get("so_shiny_ignora_iv", True)
        return False

    def _iniciar(self, ctx: Contexto, q: Quadro) -> None:
        self._analise_ligada = False                 # no encontro, a análise do mapa descansa
        self._analise = None
        e = Encontro(inicio=ctx.relogio())
        self.atual = e
        self.encontros_na_caca += 1
        self._recompensar_toque(ctx, True)            # o toque abriu um encontro: recompensa
        n = ctx.banco.incrementar("encontros")
        e.shiny = self._detectar_shiny(ctx, q, e)
        if ctx.modo == "filtro_iv":
            e.nome = self._ler_nome(ctx, q)
            e.iv = self._ler_iv(ctx, q)       # a decisão depende do IV: lê antes
        elif ctx.modo == "so_shiny":
            if e.shiny:                           # quase todo encontro é fuga: só lê o que interessa
                e.nome = self._ler_nome(ctx, q)
                e.iv = self._ler_iv(ctx, q)
        else:
            # nome e IV só servem para o registro: OCR (~2 s) roda em paralelo com a mira e o arremesso
            quadro = Quadro(q.img.copy(), q.rec)
            e.leitura = self._pool().submit(lambda: (self._ler_nome(ctx, quadro), self._ler_iv(ctx, quadro)))

        # quantidade de bolas (OCR ~1,7 s): de tempos em tempos, ou sempre que o estoque está baixo
        self.encontros_desde_bolas += 1
        a_cada = int(ctx.cfg.get("captura.ler_bolas_a_cada", 5))
        if self.bolas_conhecidas is None or self.bolas_conhecidas <= 20 or self.encontros_desde_bolas >= a_cada:
            self.encontros_desde_bolas = 0
            qtd = self._ler_qtd_bolas(ctx, q)
            if qtd is not None:
                self.bolas_conhecidas = qtd
        else:
            qtd = None
        limite = int(ctx.cfg.get("captura.pokebolas_para_parar_captura", 3))
        if qtd is not None and qtd <= limite and not e.shiny and not self._confirmar_poucas_bolas(ctx, qtd):
            qtd = None
        if qtd is not None:
            ctx.banco.definir_pokebolas(qtd)
            if qtd <= limite and not e.shiny:
                ctx.sem_bolas = True
                self.sem_bolas_desde = ctx.relogio()
                e.fugimos = True
                e.capturar = False
                e.motivo = f"só {qtd} bolas; modo só pokéstops"
                log.warning("Pokébolas acabando (%d). Só girando pokéstops até repor.", qtd)
                ctx.ritmo.registrar_encontro(False)
                return

        self._decidir(ctx, e)
        self._esperando_info = self._falta_informacao(ctx, e)
        alvo = e.nome or "Pokémon"
        prefixo = "[OBSERVAR] " if ctx.observar else ""
        if e.shiny:
            self._guardar_shiny(q)
            log.info("%sSHINY! %s (encontro %d)", prefixo, alvo, n)
        if e.capturar:
            log.info("%sEncontro %d: %s IV %s -> CAPTURAR (%s)", prefixo, n, alvo, e.iv or "?", e.motivo)
        else:
            e.fugimos = True
            log.info("%sEncontro %d: %s IV %s -> FUGIR (%s)", prefixo, n, alvo, e.iv or "?", e.motivo)
            if not ctx.observar:
                ctx.banco.incrementar("fugas_filtro")
                ctx.ritmo.registrar_encontro(False)
                self._fugir(ctx)
                e.ultimo_fugir = ctx.relogio()
                e.toques_fugir = 1

    @staticmethod
    def _pasta_lista_negra():
        from ... import caminhos
        return caminhos.PASTA_DADOS / "lista_negra"

    def _salvar_lista_negra(self, corte) -> None:
        """Guarda em disco: a lista negra vale também depois de reiniciar o bot."""
        try:
            pasta = self._pasta_lista_negra()
            pasta.mkdir(parents=True, exist_ok=True)
            cv2.imencode(".png", corte)[1].tofile(str(pasta / f"{time.strftime('%Y%m%d_%H%M%S')}.png"))
            for velho in sorted(pasta.glob("*.png"))[:-80]:       # guarda os 80 mais recentes
                velho.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            log.debug("Não salvei a lista negra: %s", e)

    def carregar_lista_negra(self) -> None:
        try:
            for arq in sorted(self._pasta_lista_negra().glob("*.png"))[-80:]:
                img = cv2.imdecode(np.fromfile(str(arq), np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    self.lista_negra.append(img)
            if self.lista_negra:
                log.info("Lista negra: %d visuais de ginásio/reide/Power Spot carregados.", len(self.lista_negra))
        except Exception as e:  # noqa: BLE001
            log.debug("Não carreguei a lista negra: %s", e)

    def _parece_lista_negra(self, corte, limiar: float) -> bool:
        for ruim in self.lista_negra:
            if ruim.shape != corte.shape:
                continue
            # compara com folga de alguns pixels (a mesma coisa um pouco deslocada)
            area = cv2.copyMakeBorder(corte, 8, 8, 8, 8, cv2.BORDER_REPLICATE)
            if float(cv2.matchTemplate(area, ruim, cv2.TM_CCOEFF_NORMED).max()) >= limiar:
                return True
        return False

    def _pool(self):
        if self._executor is None:
            from concurrent.futures import ThreadPoolExecutor
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr-encontro")
        return self._executor

    def _completar_leitura(self, e: Encontro | None, esperar: bool = False) -> None:
        """Junta o nome/IV lidos em paralelo (esperar=True: na hora de registrar a captura)."""
        if e is None or e.leitura is None:
            return
        if not esperar and not e.leitura.done():
            return
        try:
            e.nome, e.iv = e.leitura.result(timeout=10)
        except Exception as erro:  # noqa: BLE001 - leitura é só para o registro
            log.debug("Leitura do nome/IV falhou: %s", erro)
        e.leitura = None

    # ---------------------------------------------------------------- leitura
    def _ler_iv(self, ctx: Contexto, q: Quadro) -> IV | None:
        if not ctx.visao.calibrado("encontro_iv"):
            if ctx.modo == "filtro_iv" and not self._avisou_iv:
                log.warning("Modo filtro de IV, mas 'encontro_iv' não está calibrado: capturando tudo.")
                self._avisou_iv = True
            return None
        txt = ocr.ler(ctx.visao.recorte_regiao(q.img, "encontro_iv"), idioma="eng", psm=7)
        iv = interpretar_iv(txt)
        log.debug("OCR IV encontro: %r -> %s", txt, iv)
        return iv

    def _ler_nome(self, ctx: Contexto, q: Quadro) -> str:
        if not ctx.visao.calibrado("encontro_nome"):
            return ""
        recorte = ctx.visao.recorte_regiao(q.img, "encontro_nome")
        return limpar_nome(ocr.ler(ocr.so_texto_branco(recorte), idioma="por", psm=7))

    def _conferir_shiny(self, ctx: Contexto, q: Quadro, e: Encontro) -> None:
        """A linha do IV pode aparecer depois do 1º print do encontro: confere até vê-la."""
        if e.shiny or e.linha_vista or not self._detectar_shiny(ctx, q, e):
            return
        e.shiny = True
        self._guardar_shiny(q)
        log.info("SHINY! %s", e.nome or "Pokémon")
        if not e.fugimos:
            if ctx.modo == "so_shiny" and e.iv is None:
                e.iv = self._ler_iv(ctx, q)
            self._decidir(ctx, e)
            e.bola_ok = e.fruta_ok = False              # bola e fruta próprias do shiny

    def _linha_repetida(self, ctx: Contexto, q: Quadro, e: Encontro | None) -> bool:
        """A linha do IV fica na tela depois do encontro: igual à do encontro ANTERIOR e logo no
        começo deste, pode ser a velha (espera um pouco; se continuar igual, é a deste mesmo)."""
        img = ctx.visao.normalizar(q.img)
        linha = achar_linha_iv(img)
        texto = img[253:284, 230:490].min(axis=2) > 200
        velha = self._linha_ultima
        if (e is not None and velha is not None and linha is not None and velha[0] is not e
                and ctx.relogio() - e.inicio < float(ctx.cfg.get("captura.espera_linha_nova_s", 2.0))
                and abs(linha[0] - velha[1][0]) <= 2 and abs(linha[1] - velha[1][1]) <= 2
                and (texto != velha[2]).sum() < 0.1 * max(1, velha[2].sum())):
            return True
        if e is not None:
            self._linha_ultima = (e, linha, texto)
        return False

    @staticmethod
    def _guardar_shiny(q: Quadro) -> None:
        """Guarda o print: serve para o usuário conferir e para calibrar o símbolo perto do nome."""
        if q.img.shape[:2] != (1280, 720):              # simulador dos testes
            return
        try:
            from ... import caminhos
            pasta = caminhos.PASTA_PRINTS / "shiny"
            pasta.mkdir(parents=True, exist_ok=True)
            cv2.imencode(".png", q.img)[1].tofile(str(pasta / f"shiny_{time.strftime('%Y%m%d_%H%M%S')}.png"))
        except Exception as erro:  # noqa: BLE001 - o print é só registro
            log.debug("Print do shiny não salvo: %s", erro)

    def _detectar_shiny(self, ctx: Contexto, q: Quadro, e: Encontro | None = None) -> bool:
        emoji, pixels = emoji_shiny(ctx.visao.normalizar(q.img))     # sinal mais seguro: linha do PGSharp
        if emoji is not None:
            repetida = self._linha_repetida(ctx, q, e)
            if e is not None and not repetida:
                e.linha_vista = True
            log.debug("Linha do IV: shiny=%s (%d px amarelos)", emoji, pixels)
            if emoji and not repetida:
                return True
        if ctx.visao.calibrado("encontro_shiny") and ctx.achar(q, "encontro_shiny"):
            return True
        if ctx.visao.calibrado("encontro_info_shiny"):
            txt = ocr.normalizar_texto(ocr.ler(ctx.visao.recorte_regiao(q.img, "encontro_info_shiny"),
                                                idioma="por", psm=6))
            palavras = ctx.cfg.get("captura.palavras_shiny", ["shiny", "brilhante"])
            return any(ocr.normalizar_texto(p) in txt for p in palavras if p)
        return False

    def _ler_qtd_bolas(self, ctx: Contexto, q: Quadro) -> int | None:
        if not ctx.visao.calibrado("encontro_qtd_bolas"):
            return None
        return ocr.ler_numero_branco(ctx.visao.recorte_regiao(q.img, "encontro_qtd_bolas"))

    def _confirmar_poucas_bolas(self, ctx: Contexto, qtd: int) -> bool:
        """Leitura baixa só vale se um segundo print disser o mesmo (um OCR errado
        não pode parar a captura)."""
        ctx.dormir(0.4)
        q2 = ctx.capturar()
        if q2.tela != "encontro":
            return False
        segunda = self._ler_qtd_bolas(ctx, q2)
        if segunda != qtd:
            log.info("Leitura de bolas instável (%s, depois %s); ignorando.", qtd, segunda)
            return False
        return True

    # ---------------------------------------------------------------- ações
    def _escolher_bola(self, ctx: Contexto, chave_cfg: str) -> None:
        desejada = ctx.cfg.get(chave_cfg) or ctx.cfg.get("captura.bola", "pokebola")
        ordem = [desejada] + [b for b in ctx.cfg.get("captura.bolas_reserva", []) if b != desejada]
        if desejada == self.bola_atual or not ctx.visao.calibrado("encontro_botao_bolas"):
            return
        if not ctx.visao.calibrado("lista_bolas"):
            return
        ctx.ctl.tocar_ponto("encontro_botao_bolas")
        try:
            q = ctx.esperar_tela("lista_bolas", timeout=5)
        except TempoEsgotado:
            log.debug("Lista de bolas não abriu")
            return
        for b in ordem:
            a = ctx.achar(q, f"bola_{b}")
            if a:
                ctx.tocar_achado(a, f"bola {b}")
                self.bola_atual = b
                if b != desejada:
                    log.info("Sem %s; usando %s", desejada, b)
                break
        else:
            log.info("Nenhuma das bolas %s encontrada na lista; mantendo a atual.", ordem)
            ctx.ctl.voltar()
        try:
            ctx.esperar_tela("encontro", timeout=5)
        except TempoEsgotado:
            pass

    def _aplicar_fruta(self, ctx: Contexto, fruta: str) -> None:
        if not ctx.visao.calibrado("lista_frutas"):
            return
        ctx.ctl.tocar_ponto("encontro_botao_frutas")
        try:
            q = ctx.esperar_tela("lista_frutas", timeout=5)
        except TempoEsgotado:
            return
        a = ctx.achar(q, fruta)
        if not a:
            log.info("Fruta %s não encontrada; seguindo sem fruta.", fruta)
            ctx.ctl.voltar()
            return
        ctx.tocar_achado(a, fruta)
        try:
            ctx.esperar_tela("encontro", timeout=5)
        except TempoEsgotado:
            return
        bx, by = ctx.visao.ponto("encontro_bola")
        ax, ay = ctx.visao.ponto("encontro_alvo")
        ctx.ctl.arrastar(bx, by, ax, ay, 500, "dar fruta")
        ctx.dormir(2.0)

    def _arremessar(self, ctx: Contexto, q: Quadro | None = None) -> bool:
        bx, by = ctx.visao.ponto("encontro_bola")
        ax, ay = ctx.visao.ponto("encontro_alvo")          # alvo padrão (Pokémon perto)
        base = max(1.0, by - ay)
        achado = achar_pokemon_encontro(q.img) if q is not None else None
        from ...visao import pokemon_mapa as _pm
        altura = _pm.ULTIMA_ALTURA if achado else None      # tamanho do Pokémon (Snorlax != Pidgey)
        if achado and achado[1] < by - 80:
            ax, ay = achado                                  # mira no Pokémon de verdade
        if q is not None and not ctx.observar:
            q = self._esperar_parado(ctx, q, (int(ax), int(ay)))
            if self.atual is not None:
                self._conferir_shiny(ctx, q, self.atual)     # print mais novo, antes de jogar a bola
        ay = ay - float(ctx.cfg.get("captura.mira_acima_px", 15))    # mira um pouco acima do centro
        dist = max(1.0, by - ay)
        # a chave do aprendizado é a faixa de distância (a física do arremesso depende dela)
        chave = f"dist{int(dist // 120)}"
        e = self.atual
        aprender = bool(ctx.cfg.get("captura.aprender_arremesso", True)) and self.aprendiz is not None
        # VELOCIDADE do arrasto (px/ms) é o que define o alcance: aprendida por distância e
        # corrigida dentro do encontro conforme onde a bola caiu (curto -> mais rápido)
        if self.modelo is not None and bool(ctx.cfg.get("captura.aprender_arremesso", True)):
            # modelo de regressão: distância exata -> velocidade contínua (exploração decrescente)
            vel, _ruido = self.modelo.escolher(dist, altura)
            aprender = True
        else:
            vel = self.aprendiz.escolher(chave) if aprender else float(ctx.cfg.get("captura.velocidade_px_ms", 2.8))
        correcao = e.correcao_vel if e else 0.0
        vel_usada = min(5.0, max(2.0, vel + correcao))
        compr = min(1100.0, max(500.0, dist * 1.35))                 # comprimento do arrasto
        dx, dy = ax - bx, ay - by
        norma = max(1.0, (dx * dx + dy * dy) ** 0.5)
        ex = bx + dx / norma * compr + random.randint(-4, 4)
        ey = by + dy / norma * compr
        ms = compr / vel_usada
        rapida_segura = False
        if self.multitoque is not None and self.modelo is not None and e is not None and not e.shiny:
            # fast catch SÓ quando arremessos parecidos (distância e tamanho) quase sempre acertam:
            # num caso difícil a fuga faria perder o Pokémon
            n_par, taxa = self.modelo.confianca(dist, altura)
            rapida_segura = (n_par >= int(ctx.cfg.get("captura.rapida_min_parecidos", 5))
                             and taxa >= float(ctx.cfg.get("captura.rapida_min_acerto", 0.9)))
        if (rapida_segura and not ctx.observar and bool(ctx.cfg.get("captura.captura_rapida", False))):
            fugiu = self._arremesso_rapido(ctx, bx, by, ex, ey, ms, q.img if q is not None else None,
                                           (int(ax), int(ay)))
            log.info("Arremesso RÁPIDO em %s (alvo %d,%d, %dpx, %.2f px/ms): %s.", e.nome or "Pokémon", ax, ay,
                     dist, vel_usada, "fugi do encontro" if fugiu else "não fugi")
            if fugiu:
                self._conferir_captura_rapida(ctx)
                return False
        else:
            ctx.ctl.arrastar(bx, by, ex, ey, int(ms), "arremesso")
        if ctx.observar:
            return False
        acertou, quadros = self._acertou(ctx)
        resultado = "acertou"
        if not acertou:
            esquivou = q is not None and self._pokemon_esquivou(q.img, quadros, (int(ax), int(ay)))
            resultado = "esquivou" if esquivou else (onde_caiu(q.img, quadros, (int(ax), int(ay)))
                                                     if q is not None else "indefinido")
        if self.coletor is not None and q is not None:
            self.coletor.arremesso(q.img, quadros, {"x": int(ax), "y": int(ay), "v": round(vel_usada, 2),
                                                    "ms": int(ms), "r": resultado})
        if resultado != "esquivou":
            # trava das bolas: mira quebrada não pode queimar o estoque inteiro
            self.ultimos_arremessos.append(acertou)
            self.ultimos_arremessos = self.ultimos_arremessos[-20:]
            if len(self.ultimos_arremessos) >= 20 and sum(self.ultimos_arremessos) <= 1:
                pausa = float(ctx.cfg.get("captura.pausa_mira_ruim_s", 900))
                self.mira_ruim_ate = ctx.relogio() + pausa
                self.ultimos_arremessos = []
                log.warning("Só %s acerto(s) nos últimos 20 arremessos: mira com problema. Parando de capturar "
                            "por %.0f min para não gastar as bolas.", "1" if acertou else "0/1", pausa / 60)
                ctx.banco.evento("mira_ruim", "<=1 acerto em 20")
        if acertou:     # bola balançando, cartão "TOTAL", Pokédex: não tentar "recuperar" a tela
            self.aguardar_resultado_ate = ctx.relogio() + float(ctx.cfg.get("captura.espera_resultado_s", 30))
        passo = float(ctx.cfg.get("captura.passo_correcao_vel", 0.35))
        if e is not None and resultado == "curto":
            e.correcao_vel += passo                                   # próximo arremesso mais rápido
        elif e is not None and resultado == "longo":
            e.correcao_vel -= passo
        nome = e.nome if e and e.nome else "Pokémon"
        log.info("Arremesso em %s (alvo %d,%d, %dpx, %.2f px/ms, %d ms): %s", nome, ax, ay, dist, vel_usada, ms,
                 {"acertou": "ACERTOU (recompensa)", "esquivou": "errou: o Pokémon se mexeu (não conta)",
                  "curto": "errou CURTO (próximo mais rápido)", "longo": "errou LONGO (próximo mais devagar)"}
                 .get(resultado, "errou"))
        if not aprender or resultado == "esquivou":
            return acertou
        if self.modelo is not None:
            # acertou / curto / longo viram exemplos do modelo (o resto não ensina nada)
            self.modelo.registrar(dist, vel_usada, resultado, altura)
            return acertou
        # recompensa vai para a velocidade que acertou; erro de mira conta contra a velocidade usada
        self.aprendiz.registrar(chave, min(self.aprendiz.opcoes, key=lambda o: abs(o - vel_usada)), acertou)
        return acertou

    @staticmethod
    def _esperar_parado(ctx: Contexto, q: Quadro, alvo: tuple[int, int]) -> Quadro:
        """Pokémon pulam e atacam de tempos em tempos; uma bola que chega nessa hora passa por
        baixo. Espera (no máximo alguns segundos) até 3 prints seguidos sem movimento no alvo."""
        # Critério: o CENTRO do Pokémon não muda de lugar (num pulo ele sobe dezenas de pixels;
        # respirando/grama balançando, fica no mesmo ponto). Contar pixels mudados não serve.
        limite = float(ctx.cfg.get("captura.limiar_deslocamento_px", 8))
        fim = ctx.relogio() + float(ctx.cfg.get("captura.espera_parado_max_s", 1.5))
        inicio = ctx.relogio()
        anterior = q
        pos_ant = achar_pokemon_encontro(q.img)
        parados, maior = 0, 0.0
        while ctx.relogio() < fim:
            ctx.dormir(0.12)
            atual = ctx.capturar()
            if atual.tela != "encontro":
                return anterior
            pos = achar_pokemon_encontro(atual.img)
            if pos is None or pos_ant is None:
                desloc = 999.0
            else:
                desloc = max(abs(pos[0] - pos_ant[0]), abs(pos[1] - pos_ant[1]))
            maior = max(maior, desloc if desloc < 999 else 0)
            parados = parados + 1 if desloc <= limite else 0
            anterior, pos_ant = atual, pos
            if parados >= 2:
                log.info("Pokémon parado após %.1f s (deslocamento %.0f px); arremessando.",
                         ctx.relogio() - inicio, desloc)
                return atual
        log.info("Pokémon não parou em %.1f s (maior deslocamento %.0f px, limite %.0f px); arremessando assim mesmo.",
                 ctx.relogio() - inicio, maior, limite)
        return anterior

    @staticmethod
    def _pokemon_esquivou(antes, quadros, alvo: tuple[int, int], limite: float = 0.5) -> bool:
        """Num erro: o Pokémon se mexeu muito durante o voo? (comparando com o print de antes;
        a bola, o círculo e a interface mudam a imagem mesmo num acerto: ~0,3-0,4; um pulo
        ou ataque passa de ~0,55 nos voos medidos em 2026-11-17)."""
        if not quadros:
            return False
        return max(movimento_na_regiao(antes, img, alvo, raio=90) for _, img in quadros) > limite

    @staticmethod
    def _acertou(ctx: Contexto) -> bool:
        """Com a bola no ar a tela do encontro some nos dois casos (o ícone da câmera
        se esconde). Num ERRO a bola cai e a tela do encontro volta em ~2 s; num
        ACERTO a bola fica balançando por mais tempo (ou já vem o resultado).
        Então: acertou se o encontro NÃO reaparece entre `inicio` e `janela`."""
        t0 = ctx.relogio()
        inicio = t0 + float(ctx.cfg.get("captura.inicio_janela_acerto_s", 1.2))
        fim = t0 + float(ctx.cfg.get("captura.janela_acerto_s", 2.6))
        quadros: list[tuple[float, object]] = []      # o voo da bola (para a mira aprender)
        while ctx.relogio() < fim:
            ctx.dormir(0.15 if ctx.relogio() < inicio else 0.3)
            q = ctx.capturar()
            if ctx.relogio() < inicio:
                quadros.append((ctx.relogio() - t0, q.img))
            if q.tela in ("captura_sucesso", "pos_captura"):
                return True, quadros
            if ctx.relogio() >= inicio and q.tela == "encontro":
                return False, quadros
        return True, quadros

    # ================================================================ resultado
    def _contar_captura(self, ctx: Contexto, e: Encontro, rapida: bool = False) -> None:
        self._completar_leitura(e, esperar=True)
        ctx.banco.registrar_captura(e.nome, e.iv, e.shiny)
        if e.shiny and ctx.cfg.get("notificacoes.avisar_shiny", True):
            avisar(ctx.cfg, "Shiny capturado", f"{e.nome or 'Pokémon'}, IV {e.iv or 'não lido'}")
        elif getattr(e.iv, "perfeito", False) and ctx.cfg.get("notificacoes.avisar_iv_100", True):
            avisar(ctx.cfg, "IV 100% capturado", f"{e.nome or 'Pokémon'}, IV {e.iv}")
        ctx.ritmo.registrar_encontro(True)
        ctx.incrementar_estado("capturas_desde_limpeza")
        ctx.incrementar_estado("capturas_desde_checagem")
        d = ctx.banco.dia()
        log.info("Capturado %s%s IV %s em %d arremesso(s)%s — %d/%d hoje",
                 "shiny " if e.shiny else "", e.nome or "Pokémon", e.iv or "?", e.arremessos,
                 " (captura rápida)" if rapida else "", d["capturas"], ctx.ritmo.meta)
        self._avaliar_ritmo(ctx)

    @staticmethod
    def _xp_no_mapa(img) -> bool:
        """Balão laranja "+N PE" no canto inferior esquerdo do mapa: aparece logo depois de uma
        captura (medido em prints reais: ~7000-10000 px laranja com o balão, <1500 sem)."""
        h, w = img.shape[:2]
        r = img[int(h * 0.925):int(h * 0.995), 0:int(w * 0.42)]
        laranja = cv2.inRange(cv2.cvtColor(r, cv2.COLOR_BGR2HSV), (8, 120, 200), (24, 255, 255))
        return cv2.countNonZero(laranja) >= 4000

    def _arremesso_rapido(self, ctx: Contexto, bx, by, ex, ey, ms, antes=None, alvo=None) -> bool:
        """FAST CATCH (o "bug" do jogo): um dedo segura o botão de troca de bola arrastado para a
        esquerda, o outro joga a Pokébola; quando a bola chega no Pokémon, solta e foge.
        False = não vi a bola chegar (errou?): não foge, segue o arremesso normal."""
        mt = self.multitoque
        sx, sy = (ctx.visao.ponto("encontro_botao_bolas") if ctx.visao.calibrado("encontro_botao_bolas")
                  else (630, 1130))
        arrasto = int(ctx.cfg.get("captura.rapida_arrasto_px", 110))
        diag = self.diag_rapida < int(ctx.cfg.get("captura.rapida_diagnostico", 40))
        self.diag_rapida += 1
        quadros: list = []
        try:
            try:
                mt.arrastar(1, sx, sy, sx - arrasto, sy, 120, soltar=False)  # segura (dedo 1)
                time.sleep(0.05)
                mt.arrastar(0, bx, by, ex, ey, ms)                           # joga (dedo 2)
                chegou = self._esperar_bola_chegar(ctx, antes, alvo, quadros)
            finally:
                mt.subir(1)                                                  # nunca deixa o dedo preso
            if not chegou:
                log.info("Fast catch: não vi a bola chegar no Pokémon; seguindo o arremesso normal.")
                return False
            time.sleep(0.03)
            largura, altura = ctx.visao.calib.resolucao or (720, 1280)
            mt.tocar(0, largura // 2, altura // 2, 40)                       # toque no centro: o botão
            time.sleep(float(ctx.cfg.get("captura.rapida_ate_fugir_s", 0.12)))   # de fugir aparece
            self._fugir_rapido(ctx, quadros)
            return True
        finally:
            if diag and quadros:
                self._salvar_diagnostico(quadros)

    @staticmethod
    def _esperar_bola_chegar(ctx: Contexto, antes, alvo, quadros: list) -> bool:
        """Acompanha o voo pelos prints até a bola estar sobre o Pokémon."""
        inicio = ctx.relogio()
        fim = inicio + float(ctx.cfg.get("captura.rapida_voo_max_s", 1.5))
        while ctx.relogio() < fim:
            q = ctx.capturar()
            quadros.append((f"voo_{int((ctx.relogio() - inicio) * 1000):04d}", q.img))
            if bola_no_alvo(antes, q.img, alvo):
                return True
            ctx.dormir(0.03)
        return False

    def _fugir_rapido(self, ctx: Contexto, quadros: list) -> None:
        """Toca em fugir e ACOMPANHA a tela: só toca de novo se o encontro continuar lá. Um toque
        depois de sair cai no mapa e abre o "Parar andar automático?"."""
        fx, fy = (ctx.visao.ponto("encontro_botao_fugir") if ctx.visao.calibrado("encontro_botao_fugir")
                  else (73, 105))
        for n in range(1, int(ctx.cfg.get("captura.rapida_max_fugir", 3)) + 1):
            self.multitoque.tocar(0, fx, fy, 35)
            fim = ctx.relogio() + float(ctx.cfg.get("captura.rapida_espera_fugir_s", 0.9))
            no_encontro = 0
            while ctx.relogio() < fim:
                ctx.dormir(0.08)
                q = ctx.capturar()
                quadros.append((f"fuga{n}_{q.tela or 'desconhecida'}", q.img))
                if q.tela not in ("encontro", None):
                    return
                no_encontro = no_encontro + 1 if q.tela == "encontro" else 0
                if no_encontro >= 4:                  # continua no encontro: o toque não valeu
                    break

    def _salvar_diagnostico(self, quadros: list) -> None:
        pasta = self.coletor.pasta / "fast_catch" if self.coletor is not None else None
        if pasta is None:
            return
        try:
            pasta.mkdir(parents=True, exist_ok=True)
            carimbo = time.strftime("%Y%m%d_%H%M%S")
            for i, (nome, img) in enumerate(quadros):
                cv2.imencode(".jpg", cv2.resize(img, None, fx=0.5, fy=0.5))[1].tofile(str(pasta / f"{carimbo}_{i:02d}_{nome}.jpg"))
        except Exception as erro:  # noqa: BLE001 - só diagnóstico
            log.debug("Diagnóstico do fast catch não salvo: %s", erro)

    def _conferir_captura_rapida(self, ctx: Contexto) -> None:
        """Depois do fast catch: no mapa, o balão "+PE" = capturou. Sem ele não há prova de nada:
        conta como INDEFINIDO (nem captura nem fuga)."""
        e = self.atual
        inicio = ctx.relogio()
        espera = float(ctx.cfg.get("captura.captura_rapida_espera_s", 4.0))
        tolerancia = float(ctx.cfg.get("captura.rapida_tolerancia_s", 1.5))
        fim = inicio + espera
        viu_mapa = ganhou = viu_dialogo = False
        while ctx.relogio() < fim:
            ctx.dormir(0.2)
            q = ctx.capturar()
            # a saída do encontro tem uma transição: só conclui "não saiu" se o encontro persistir
            if q.tela in ("captura_sucesso", "pos_captura") or (
                    q.tela == "encontro" and ctx.relogio() - inicio > tolerancia):
                log.info("Fast catch não saiu do encontro (tela '%s'); seguindo normal.", q.tela)
                return
            if q.tela == "pgsharp_parar_andar":       # um toque caiu no mapa: cancela e continua olhando
                if not viu_dialogo:
                    fim = ctx.relogio() + espera
                viu_dialogo = True
                if ctx.visao.calibrado("parar_andar_cancelar"):
                    ctx.ctl.tocar_ponto("parar_andar_cancelar")
                else:
                    ctx.ctl.voltar()
                ctx.dormir(0.4)
            elif q.tela == "mapa":
                viu_mapa = True
                if self._xp_no_mapa(q.img):
                    ganhou = True
                    break
        if e is None:
            return
        if not viu_mapa and not viu_dialogo:
            e.indefinido = True                       # ainda numa tela desconhecida: o mapa encerra depois
            return
        self.atual = None
        self.aguardar_resultado_ate = -1e9
        self.depois_rapida_ate = ctx.relogio() + float(ctx.cfg.get("captura.sombra_s", 60))
        if ganhou:
            self._contar_captura(ctx, e, rapida=True)
        else:
            ctx.ritmo.registrar_encontro(False)
            log.info("Fast catch INDEFINIDO: sem '+PE' no mapa%s (%s); não conta captura nem fuga.",
                     " e com o diálogo de andar" if viu_dialogo else "", e.nome or "Pokémon")

    def _captura_rapida(self, ctx: Contexto) -> None:
        """CAPTURA RÁPIDA: a bola acertou e está balançando; foge do encontro na hora (o jogo
        decide a captura do mesmo jeito) e pula animação, OK e tela de resultado. Se pegou, o
        mapa mostra o balão "+PE"; se não aparecer, o Pokémon escapou."""
        e = self.atual
        if e is None or e.shiny:                   # shiny: segue o caminho normal, sem arriscar
            return
        q = ctx.capturar()
        if q.tela in ("captura_sucesso", "pos_captura") or q.tela == "encontro":
            log.info("Captura rápida não aplicada: tela já era '%s'.", q.tela)
            return                                 # já veio o resultado / a bola soltou: fluxo normal
        log.info("Captura rápida: bola balançando (tela '%s'); fugindo do encontro.", q.tela)
        self._fugir(ctx)
        fim = ctx.relogio() + float(ctx.cfg.get("captura.captura_rapida_espera_s", 4.0))
        viu_mapa = ganhou = False
        while ctx.relogio() < fim:
            ctx.dormir(0.3)
            q = ctx.capturar()
            if q.tela in ("captura_sucesso", "pos_captura"):
                return                             # a fuga não pegou a tempo: fluxo normal
            if q.tela == "mapa":
                viu_mapa = True
                if self._xp_no_mapa(q.img):
                    ganhou = True
                    break
        if not viu_mapa:
            return
        self.atual = None
        self.aguardar_resultado_ate = -1e9
        if ganhou:
            self._contar_captura(ctx, e, rapida=True)
        else:
            n = ctx.banco.incrementar("fugas")
            ctx.ritmo.registrar_encontro(False)
            log.info("Captura rápida: sem '+PE' no mapa; %s escapou (fugas hoje: %d).", e.nome or "o Pokémon", n)

    def no_resultado(self, ctx: Contexto, q: Quadro) -> None:
        e = self.atual
        if e is not None:
            self.atual = None
            if not ctx.observar:
                self._contar_captura(ctx, e)
        if ctx.observar:
            return
        if q.tela == "captura_sucesso":
            agora = ctx.relogio()
            if self._sucesso_desde is None or agora - self._sucesso_desde > 60:
                self._sucesso_desde = agora
            ok = ctx.achar(q, "botao_ok")
            if ok:
                ctx.tocar_achado(ok, "botao_ok")
            else:
                # OK não reconhecido (layout diferente): botão verde pela cor -> X -> voltar
                from .transferencia import _botao_verde
                verde = _botao_verde(q.img)
                x = ctx.achar_fechar(q)
                if agora - self._sucesso_desde > 3 and not self._sucesso_print:
                    self._sucesso_print = True
                    try:
                        from ... import caminhos
                        pasta = caminhos.PASTA_PRINTS / "alertas"
                        pasta.mkdir(parents=True, exist_ok=True)
                        cv2.imencode(".png", q.img)[1].tofile(str(pasta / f"captura_sucesso_sem_ok_{time.strftime('%Y%m%d_%H%M%S')}.png"))
                    except Exception:  # noqa: BLE001
                        pass
                if verde is not None:
                    ctx.ctl.tocar(verde[0], verde[1], "botão verde (OK)")
                elif x is not None:
                    ctx.tocar_achado(x, "botao_fechar")
                elif agora - self._sucesso_desde > float(ctx.cfg.get("captura.sucesso_voltar_s", 8)):
                    ctx.ctl.voltar()
                elif ctx.visao.calibrado("tela_centro"):
                    ctx.ctl.tocar_ponto("tela_centro")
            # depois do OK pode vir a animação da Pokédex (espécie nova): esperar sem "recuperar"
            self.aguardar_resultado_ate = ctx.relogio() + float(ctx.cfg.get("captura.espera_pokedex_s", 20))
            ctx.dormir(float(ctx.cfg.get("captura.espera_apos_ok_s", 0.4)))
        else:
            ctx.fechar_tela(q)
            self.aguardar_resultado_ate = -1e9
            ctx.dormir(float(ctx.cfg.get("captura.espera_apos_x_s", 0.5)))

    def _avaliar_ritmo(self, ctx: Contexto) -> None:
        d = ctx.banco.dia()
        sit = ctx.ritmo.situacao(d["capturas"], d["encontros"])
        if sit.atrasado != ctx.atrasado:
            ctx.atrasado = sit.atrasado
            if sit.atrasado:
                log.info("Ritmo abaixo do necessário (projeção %d de %d).", sit.projecao_final, ctx.ritmo.meta)
        aj = ctx.ritmo.avaliar(d["capturas"], d["encontros"], ctx.modo, ctx.filtro)
        if aj:
            ctx.modo, ctx.filtro = aj.modo, aj.filtro
            ctx.salvar_modo_do_dia()
            log.warning("AJUSTE DE META: %s", aj.mensagem)
            ctx.banco.evento("ajuste_filtro", aj.mensagem)
