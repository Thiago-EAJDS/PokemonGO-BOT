"""Limpeza automática da caixa de Pokémon.

Segurança (nesta ordem, qualquer dúvida = NÃO transfere):
- só transfere com IV lido e <= corte configurado;
- nunca transfere shiny, lendário, mítico, Ultracriatura, favorito,
  companheiro, IV 100% ou espécie protegida;
- nome ilegível ou detector de proteção indisponível = não transfere;
- em modo de confirmação, primeiro só revisa e mostra a lista; transfere
  apenas o que o usuário aprovar (conferindo nome+PC+IV de novo na hora).
"""
from __future__ import annotations

import logging
import threading
import time

from ...iv import CorteTransferencia, InfoPokemon, decidir_transferencia, interpretar_iv, iv_de_barras
from ...visao import ocr
from ..contexto import Contexto
from ..controle import Quadro
from ..erros import TarefaFalhou, TempoEsgotado
from .base import Tarefa

log = logging.getLogger("pogo.caixa")

FAIXAS_ESTRELAS = (("0*", 0.0), ("1*", 51.1), ("2*", 66.7), ("3*", 82.2))


def busca_por_estrelas(corte_porcentagem: float) -> str:
    """Busca do jogo que cobre todo IV <= corte (nunca inclui 4*)."""
    faixas = [f for f, inicio in FAIXAS_ESTRELAS if inicio <= corte_porcentagem]
    return ",".join(faixas)


def montar_corte(cfg) -> CorteTransferencia:
    return CorteTransferencia(
        tipo=cfg.get("limpeza_caixa.tipo_corte", "porcentagem"),
        porcentagem=cfg.get("limpeza_caixa.iv_corte_porcentagem"),
        ataque=cfg.get("limpeza_caixa.iv_corte_atributos.ataque"),
        defesa=cfg.get("limpeza_caixa.iv_corte_atributos.defesa"),
        ps=cfg.get("limpeza_caixa.iv_corte_atributos.ps"),
        combinacao=cfg.get("limpeza_caixa.combinacao_atributos", "todos"),
        protegidas=tuple(cfg.get("limpeza_caixa.especies_protegidas", []) or ()),
    )


class LimpezaCaixa(Tarefa):
    nome = "limpeza_caixa"
    chave_liga = "limpeza_caixa.ligado"
    intervalo_padrao_min = 1e9  # não é por tempo: é por capturas / caixa cheia

    def __init__(self) -> None:
        super().__init__()
        self._trava = threading.Lock()
        self.pendentes: list[dict] | None = None   # aguardando OK do usuário
        self.aprovadas: set[str] | None = None
        self._avisou_pendente = False
        self._avisou_corte = False

    # ---------------------------------------------------------- requisitos
    def requisitos(self, ctx: Contexto) -> list[str]:
        r = ["mapa", "menu_principal", "caixa_pokemon", "pokemon_detalhe", "pokemon_menu",
             "transferir_confirmar", "mapa_botao_menu", "menu_botao_pokemon", "caixa_contador",
             "caixa_slot_1", "caixa_slot_2", "caixa_slot_4", "detalhe_menu", "detalhe_nome", "detalhe_pc",
             "detalhe_shiny", "detalhe_favorito", "menu_transferir", "transferir_sim", "botao_fechar"]
        if ctx.cfg.get("limpeza_caixa.fonte_iv", "avaliacao") == "avaliacao":
            r += ["avaliacao_barras", "menu_avaliar", "avaliacao_barra_ataque", "avaliacao_barra_defesa",
                  "avaliacao_barra_ps", "tela_centro"]
        else:
            r += ["detalhe_iv"]
        return r

    def ligado(self, ctx: Contexto) -> bool:
        """Modo antigo (Pokémon por Pokémon): só com limpeza_caixa.modo = "individual"."""
        return super().ligado(ctx) and ctx.cfg.get("limpeza_caixa.modo", "busca") == "individual"

    def habilitado(self, ctx: Contexto) -> bool:
        if not super().habilitado(ctx):
            return False
        if not montar_corte(ctx.cfg).valido():
            if not self._avisou_corte:
                log.warning("Limpeza da caixa ligada, mas o corte de IV não foi definido "
                            "(limpeza_caixa.iv_corte_porcentagem / iv_corte_atributos). Nada será transferido.")
                self._avisou_corte = True
            return False
        return True

    # ---------------------------------------------------------- aprovação (thread da interface)
    def aprovar(self, ctx: Contexto, chaves: list[str]) -> None:
        with self._trava:
            self.aprovadas = set(chaves)
            self.pendentes = None
            self._avisou_pendente = False
        log.info("Transferência aprovada para %d Pokémon; será feita na próxima ida à caixa.", len(chaves))
        ctx.pedidos.add(self.nome)

    def recusar(self, ctx: Contexto) -> None:
        with self._trava:
            self.pendentes = None
            self.aprovadas = None
        log.info("Lista de transferência recusada.")

    # ---------------------------------------------------------- agendamento
    def devida(self, ctx: Contexto) -> bool:
        if time.time() < self._bloqueada_ate or self._gatilho(ctx) is None:
            return False
        with self._trava:
            if self.pendentes is not None and self.aprovadas is None:
                if not self._avisou_pendente:
                    log.warning("Limpeza da caixa aguardando sua confirmação na janela.")
                    self._avisou_pendente = True
                ctx.pedidos.discard(self.nome)
                return False
        return True

    def _gatilho(self, ctx: Contexto) -> str | None:
        if self.nome in ctx.pedidos:
            return "pedido"
        n = int(ctx.cfg.get("limpeza_caixa.a_cada_n_capturas", 100) or 0)
        if n and ctx.valor_estado("capturas_desde_limpeza") >= n:
            return f"{n} capturas"
        chk = int(ctx.cfg.get("limpeza_caixa.checar_contagem_a_cada_capturas", 25) or 0)
        if chk and ctx.valor_estado("capturas_desde_checagem") >= chk:
            return "checar contagem"
        return None

    # ---------------------------------------------------------- execução
    def executar(self, ctx: Contexto) -> None:
        gatilho = self._gatilho(ctx) or "agendado"
        if ctx.observar:
            log.info("[OBSERVAR] Abriria a caixa (%s).", gatilho)
            self.marcar_feita(ctx)
            return
        q = self._abrir_caixa(ctx)
        cont = ocr.ler_fracao(ctx.visao.recorte_regiao(q.img, "caixa_contador"))
        ctx.zerar_estado("capturas_desde_checagem")
        margem = int(ctx.cfg.get("limpeza_caixa.margem_caixa_cheia", 20))
        cheia = cont is not None and (cont[1] - cont[0]) <= margem
        log.info("Caixa: %s%s", f"{cont[0]}/{cont[1]}" if cont else "contador ilegível",
                 " (cheia ou quase)" if cheia else "")
        with self._trava:
            aprovadas = self.aprovadas
        if gatilho == "checar contagem" and not cheia and aprovadas is None:
            ctx.voltar_ao_mapa()
            self.marcar_feita(ctx)
            return

        corte = montar_corte(ctx.cfg)
        busca = self._aplicar_busca(ctx, corte)
        try:
            confirmar = bool(ctx.cfg.get("limpeza_caixa.modo_confirmacao", True))
            if confirmar and aprovadas is None:
                candidatos = self._varrer(ctx, corte, transferir=False, aprovadas=None)
                if candidatos:
                    with self._trava:
                        self.pendentes = candidatos
                    log.info("Revisão: %d Pokémon seriam transferidos. Aguardando sua confirmação.",
                             len(candidatos))
                    ctx.sinais.transferencias_para_confirmar(candidatos)
                    if cheia:
                        ctx.sinais.alerta("Caixa cheia", "Confirme a lista de transferência na janela do bot.")
                else:
                    log.info("Revisão: nada a transferir.")
            else:
                feitos = self._varrer(ctx, corte, transferir=True,
                                      aprovadas=aprovadas if confirmar else None)
                log.info("Limpeza concluída: %d transferido(s).", len(feitos))
                with self._trava:
                    self.aprovadas = None
            ctx.zerar_estado("capturas_desde_limpeza")
        finally:
            if busca:
                self._limpar_busca(ctx)
        ctx.voltar_ao_mapa()
        self.marcar_feita(ctx)

    # ---------------------------------------------------------- navegação
    def _abrir_caixa(self, ctx: Contexto) -> Quadro:
        ctx.voltar_ao_mapa()
        ctx.ctl.tocar_ponto("mapa_botao_menu")
        ctx.esperar_tela("menu_principal", timeout=8)
        ctx.ctl.tocar_ponto("menu_botao_pokemon")
        return ctx.esperar_tela("caixa_pokemon", timeout=10)

    def _aplicar_busca(self, ctx: Contexto, corte: CorteTransferencia) -> str:
        if not ctx.cfg.get("limpeza_caixa.usar_busca_do_jogo", True) or not ctx.visao.calibrado("caixa_busca"):
            return ""
        partes = []
        if corte.tipo == "porcentagem" and corte.porcentagem is not None:
            partes.append(busca_por_estrelas(float(corte.porcentagem)))
        extra = (ctx.cfg.get("limpeza_caixa.busca_extra", "") or "").strip()
        if extra:
            partes.append(extra)
        texto = "&".join(p for p in partes if p)
        if not texto:
            return ""
        ctx.ctl.tocar_ponto("caixa_busca")
        ctx.dormir(1.0)
        ctx.ctl.apagar_texto()
        ctx.ctl.digitar(texto)
        ctx.ctl.enter()
        ctx.dormir(1.5)
        ctx.esperar_tela("caixa_pokemon", timeout=8)
        log.info("Busca na caixa: %s", texto)
        return texto

    def _limpar_busca(self, ctx: Contexto) -> None:
        try:
            q = ctx.capturar()
            if q.tela != "caixa_pokemon":
                return
            ctx.ctl.tocar_ponto("caixa_busca")
            ctx.dormir(1.0)
            ctx.ctl.apagar_texto()
            ctx.ctl.enter()
            ctx.dormir(1.0)
        except (TempoEsgotado, TarefaFalhou):
            pass

    def _slot(self, ctx: Contexto, k: int) -> tuple[int, int]:
        x1, y1 = ctx.visao.ponto("caixa_slot_1")
        x2, _ = ctx.visao.ponto("caixa_slot_2")
        _, y4 = ctx.visao.ponto("caixa_slot_4")
        return x1 + (k % 3) * (x2 - x1), y1 + (k // 3) * (y4 - y1)

    # ---------------------------------------------------------- varredura
    def _varrer(self, ctx: Contexto, corte: CorteTransferencia, transferir: bool,
                aprovadas: set[str] | None) -> list[dict]:
        limite = int(ctx.cfg.get("limpeza_caixa.max_por_rodada", 60))
        max_k = 3 * int(ctx.cfg.get("limpeza_caixa.caixa_linhas_visiveis", 4))
        k = vistos = 0
        resultado: list[dict] = []
        ultima_transferida: str | None = None
        while vistos < limite:
            ctx.esperar_tela("caixa_pokemon", timeout=10)
            if k >= max_k:
                log.info("Muitos Pokémon mantidos nesta busca (%d); encerrando a rodada.", k)
                break
            x, y = self._slot(ctx, k)
            ctx.ctl.tocar(x, y, f"slot {k + 1}")
            try:
                q = ctx.esperar_tela("pokemon_detalhe", timeout=6)
            except TempoEsgotado:
                log.info("Slot %d não abriu um Pokémon: fim da lista.", k + 1)
                break
            info = self._ler_info(ctx, q)
            vistos += 1
            ok, motivo = decidir_transferencia(info, corte)
            item = {"chave": info.chave(), "nome": info.nome, "pc": info.pc, "iv": str(info.iv or "?"),
                    "motivo": motivo}

            if transferir and ultima_transferida and info.chave() == ultima_transferida:
                log.warning("Mesmo Pokémon após transferir (%s): a transferência pode ter falhado.", info.chave())
                ok = False
                motivo = "repetido após transferência"

            if not transferir:
                log.info("[revisão] %s PC %s IV %s -> %s (%s)", info.nome or "?", info.pc, info.iv or "?",
                         "TRANSFERIR" if ok else "manter", motivo)
                if ok:
                    resultado.append(item)
                k += 1
                self._fechar_detalhe(ctx)
                continue

            if ok and aprovadas is not None and info.chave() not in aprovadas:
                ok, motivo = False, "não estava na lista aprovada"
            if ok and self._transferir(ctx):
                ctx.banco.registrar_transferencia(info.nome, info.pc, info.iv, motivo)
                log.info("Transferido %s PC %s IV %s (%s)", info.nome, info.pc, info.iv, motivo)
                resultado.append(item)
                ultima_transferida = info.chave()
                if aprovadas is not None:
                    aprovadas.discard(info.chave())
            else:
                log.info("Mantido %s PC %s IV %s (%s)", info.nome or "?", info.pc, info.iv or "?", motivo)
                k += 1
                self._fechar_detalhe(ctx)
        return resultado

    def _fechar_detalhe(self, ctx: Contexto) -> None:
        for _ in range(4):
            q = ctx.capturar()
            if q.tela == "caixa_pokemon":
                return
            ctx.fechar_tela(q)
            ctx.dormir(1.0)
        ctx.esperar_tela("caixa_pokemon", timeout=6)

    # ---------------------------------------------------------- leitura de um Pokémon
    def _ler_info(self, ctx: Contexto, q: Quadro) -> InfoPokemon:
        v = ctx.visao
        nome = ocr.ler(v.recorte_regiao(q.img, "detalhe_nome"), idioma="por", psm=7)
        pc = ocr.ler_numero(v.recorte_regiao(q.img, "detalhe_pc"))
        shiny = ctx.achar(q, "detalhe_shiny") is not None
        favorito = ctx.achar(q, "detalhe_favorito") is not None
        companheiro = ctx.achar(q, "detalhe_companheiro") is not None
        lendario = ctx.achar(q, "detalhe_lendario") is not None
        iv = None
        if v.calibrado("detalhe_iv"):
            iv = interpretar_iv(ocr.ler(v.recorte_regiao(q.img, "detalhe_iv"), idioma="eng", psm=7))
        protegido = shiny or favorito or companheiro or lendario
        if iv is None and not protegido and ctx.cfg.get("limpeza_caixa.fonte_iv", "avaliacao") == "avaliacao":
            iv = self._avaliar(ctx)
        return InfoPokemon(nome=nome, pc=pc, iv=iv, shiny=shiny, favorito=favorito,
                           companheiro=companheiro, lendario=lendario,
                           detectores_ok=v.calibrado("detalhe_shiny") and v.calibrado("detalhe_favorito"))

    def _avaliar(self, ctx: Contexto):
        ctx.ctl.tocar_ponto("detalhe_menu")
        try:
            q = ctx.esperar_tela("pokemon_menu", timeout=5)
        except TempoEsgotado:
            return None
        a = ctx.achar(q, "menu_avaliar")
        if not a:
            ctx.ctl.voltar()
            ctx.esperar_tela("pokemon_detalhe", timeout=5)
            return None
        ctx.tocar_achado(a, "avaliar")
        iv = None
        sat = int(ctx.cfg.get("limpeza_caixa.saturacao_barra", 70))
        for _ in range(15):
            ctx.dormir(1.0)
            q = ctx.capturar()
            if q.tela == "avaliacao_barras":
                ctx.dormir(1.5)  # barras animam ao aparecer
                leituras = []
                for _ in range(2):
                    q = ctx.capturar()
                    fr = tuple(ctx.visao.fracao_barra(q.img, f"avaliacao_barra_{n}", sat)
                               for n in ("ataque", "defesa", "ps"))
                    leituras.append(iv_de_barras(fr))
                    ctx.dormir(0.6)
                iv = leituras[0] if leituras[0] is not None and leituras[0] == leituras[1] else None
                log.debug("Avaliação: %s", leituras)
                break
            if q.tela == "pokemon_detalhe":
                break
            ctx.ctl.tocar_ponto("tela_centro")
        # Sai da avaliação até voltar à página do Pokémon
        for _ in range(10):
            q = ctx.capturar()
            if q.tela == "pokemon_detalhe":
                return iv
            ctx.ctl.tocar_ponto("tela_centro")
            ctx.dormir(1.0)
        raise TarefaFalhou("não consegui sair da avaliação")

    def _transferir(self, ctx: Contexto) -> bool:
        ctx.ctl.tocar_ponto("detalhe_menu")
        try:
            q = ctx.esperar_tela("pokemon_menu", timeout=5)
            a = ctx.achar(q, "menu_transferir")
            if not a:
                log.warning("Opção Transferir não encontrada no menu.")
                ctx.ctl.voltar()
                return False
            ctx.tocar_achado(a, "transferir")
            q = ctx.esperar_tela("transferir_confirmar", timeout=5)
            s = ctx.achar(q, "transferir_sim")
            if not s:
                log.warning("Botão Sim da transferência não encontrado.")
                ctx.ctl.voltar()
                return False
            ctx.tocar_achado(s, "confirmar transferência")
            q = ctx.esperar_tela(("caixa_pokemon", "pokemon_detalhe"), timeout=10)
            if q.tela == "pokemon_detalhe":
                self._fechar_detalhe(ctx)
            return True
        except TempoEsgotado as e:
            log.warning("Transferência não concluída: %s", e)
            self._fechar_detalhe(ctx)
            return False
