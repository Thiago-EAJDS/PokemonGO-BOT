"""Máquina de estados principal.

mapa -> encontro -> resultado -> mapa, com:
- timeout por tela (volta ao mapa se ficar presa);
- recuperação de tela desconhecida (fechar, voltar, tocar no centro,
  reiniciar o jogo) e parada com aviso após o limite (padrão 2 min);
- parada com aviso em telas de alerta (aviso de conta, atividade suspeita, login);
- reabertura do jogo se ele fechar ou o print congelar;
- recuperação do emulador (MuMu) se ele cair: espera, abre ou reinicia, reabre o jogo;
- tarefas (caixa, bolsa, ovos, companheiro, presentes) disparadas a partir do mapa.
"""
from __future__ import annotations

import logging
import threading
import time
import zlib
from collections import deque
from typing import Callable

import cv2

from .. import caminhos
from ..banco import Banco
from ..config import Config
from ..dispositivo import DispositivoBase, ErroDispositivo
from ..notificacao import avisar, resumo_do_dia
from ..visao import Calibracao, ElementoNaoCalibrado, Visao, catalogo
from .aprendiz import VELOCIDADES, AprendizArremesso, AprendizToques
from .treino import Coletor
from .contexto import Contexto, Sinais
from .controle import Controle, Quadro
from .erros import AlertaConta, FimDoDia, Parado, ParadaSeguranca, TarefaFalhou, TempoEsgotado
from .modulos.bolsa import ChecarBolas, LimparBolsa
from .modulos.caixa import LimpezaCaixa, montar_corte
from .modulos.captura import Captura
from .modulos.companheiro import Companheiro
from .modulos.incubadora import Incubadora
from .modulos.movimento import Movimento
from .modulos.pokestops import Pokestops
from .modulos.transferencia import TransferirPorBusca
from .modulos.presentes import Presentes

log = logging.getLogger("pogo.bot")


def _tela_branca(img, minimo: float = 0.8) -> bool:
    """Quase toda a parte central branca (entrada de encontro / transição do jogo)."""
    import cv2
    h = img.shape[0]
    hsv = cv2.cvtColor(img[int(h * 0.23):int(h * 0.94)], cv2.COLOR_BGR2HSV)
    return float(((hsv[..., 2] > 215) & (hsv[..., 1] < 45)).mean()) >= minimo

REQUISITOS_MINIMOS = ("mapa", "botao_fechar")
TELAS_DE_RESULTADO = ("captura_sucesso", "pos_captura")


class Bot:
    def __init__(self, cfg: Config, disp: DispositivoBase, sinais: Sinais | None = None,
                 calib: Calibracao | None = None, banco: Banco | None = None,
                 relogio: Callable[[], float] = time.monotonic, dormir: Callable[[float], None] | None = None,
                 salvar_desconhecidas: bool = True, emulador=None):
        """`emulador`: src.emulador.Emulador para se recuperar quando o MuMu cai
        (None = só espera e reconecta; os testes nunca passam o real)."""
        self.cfg = cfg
        self.emulador = emulador
        self._recuperacoes: deque[float] = deque()
        self.sinais = sinais or Sinais()
        self.calib = calib or Calibracao()
        self.visao = Visao(self.calib)
        observar = bool(cfg.get("somente_observar", True))
        self.ctl = Controle(disp, self.visao, observar=observar)
        if banco is None:
            # No modo observar as estatísticas ficam só em memória: nada do
            # que o bot "faria" entra no histórico real.
            banco = Banco(":memory:" if observar else caminhos.ARQ_BANCO, cfg.get("hora_virada_dia", 0))
        self.banco = banco
        self.ctx = Contexto(cfg, self.visao, self.ctl, banco, self.sinais, relogio=relogio, dormir=dormir)
        self.disp = disp
        self.salvar_desconhecidas = salvar_desconhecidas

        self.captura = Captura()
        self.pokestops = Pokestops()
        self.movimento = Movimento()
        self.movimento.salvar_prints = salvar_desconhecidas
        self.captura.movimento = self.movimento
        self.captura.aprendiz = AprendizArremesso(self.banco, opcoes=VELOCIDADES, prefixo="velocidade")
        from .modelo_arremesso import ModeloArremesso
        self.captura.modelo = ModeloArremesso(self.banco) if cfg.get("captura.modelo_arremesso", True) else None
        self.captura.aprendiz_toques = AprendizToques(self.banco)
        self.captura.coletor = Coletor(ligado=salvar_desconhecidas and bool(cfg.get("treino.coletar", True)))
        self.captura.classificador = self._carregar_detector() if salvar_desconhecidas else None
        from ..visao import rede_cnn
        usa_rede = getattr(self.captura.classificador, "tipo", "") == "cnn"
        self.captura.retreinar = ((self._retreinar_em_fundo if usa_rede else self._carregar_classificador)
                                  if salvar_desconhecidas else None)
        self.captura.carregar_lista_negra()
        self._iniciar_detector_objetos(salvar_desconhecidas)
        self.ouvinte = None
        self._toque_usuario = None          # (corte, x, y, quando) esperando o resultado
        self._ultimo_mapa = None            # (img, quando): o mapa logo antes do toque do usuário
        if salvar_desconhecidas and cfg.get("treino.aprender_toques_usuario", True) and hasattr(disp, "adb_exe"):
            try:
                from ..multitoque import achar_tela_de_toque
                from ..toques_usuario import OuvinteToques
                tela = achar_tela_de_toque(disp.adb_exe, disp.serial, getattr(disp, "porta_servidor", 5037))
                if tela:
                    self.ouvinte = OuvinteToques(disp.adb_exe, disp.serial, tela, getattr(disp, "porta_servidor", 5037))
                    log.info("Aprendendo também com os toques do usuário (%s).", tela)
            except Exception as e:  # noqa: BLE001
                log.warning("Sem aprendizado pelos toques do usuário: %s", e)
        if cfg.get("captura.captura_rapida", False) and hasattr(disp, "adb_exe") and hasattr(disp, "serial"):
            try:
                from ..multitoque import Multitoque, achar_tela_de_toque
                tela = achar_tela_de_toque(disp.adb_exe, disp.serial, getattr(disp, "porta_servidor", 5037))
                if tela:
                    self.captura.multitoque = Multitoque(disp.adb_exe, disp.serial, tela,
                                                         getattr(disp, "porta_servidor", 5037))
                    log.info("Fast catch ligado (multitoque em %s).", tela)
            except Exception as e:  # noqa: BLE001 - sem multitoque, captura normal
                log.warning("Sem multitoque (fast catch desligado): %s", e)
        self.caixa = LimpezaCaixa()
        self.incubadora = Incubadora()
        self.transferencia = TransferirPorBusca()
        self.tarefas = [self.transferencia, self.caixa, ChecarBolas(), LimparBolsa(), self.incubadora,
                        Companheiro(), Presentes()]

        self._thread: threading.Thread | None = None
        self.estado = "parado"
        self._tela: str | None = None
        self._tela_desde = 0.0
        self._desconhecida_desde: float | None = None
        self._passo_recuperacao = 0
        self._reiniciou_nesta_desconhecida = False
        self._hash: int | None = None
        self._hash_desde = 0.0
        self._ultimo_check_app = -1e9
        self._ultimo_status = -1e9
        self._ultimo_movimento = -1e9
        self._ultimo_print_salvo = -1e9
        self._ultima_limpeza = -1e9
        self._ultimo_tempo = None
        self._logado: set[str] = set()
        self._observados: set[str] = set()
        self.motivo_parada = ""

    # ================================================================ controle externo
    def iniciar(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.rodar, name="bot", daemon=True)
        self._thread.start()

    def pausar(self) -> None:
        self.ctx.pausar()
        self._mudar_estado("pausado")

    def retomar(self) -> None:
        self.ctx.retomar()
        self._mudar_estado("rodando")

    def parar(self, esperar: float = 0) -> None:
        self.ctx.pedir_parada()
        if esperar and self._thread:
            self._thread.join(esperar)

    @property
    def rodando(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _mudar_estado(self, estado: str) -> None:
        self.estado = estado
        self.sinais.estado_bot(estado)

    # ================================================================ execução
    def rodar(self) -> None:
        self._mudar_estado("rodando")
        modo = "SOMENTE OBSERVAR (nenhum toque será enviado)" if self.ctx.observar else "AUTOMÁTICO"
        log.info("Bot iniciado em modo %s. Meta %d capturas, teto %d encontros.",
                 modo, self.ctx.ritmo.meta, self.ctx.ritmo.teto)
        try:
            self._preparar()
            while True:
                try:
                    self.passo()
                except ErroDispositivo as e:
                    self._recuperar_emulador(e)
                except (TempoEsgotado, TarefaFalhou, ElementoNaoCalibrado) as e:
                    # uma tela esperada não veio (pop-up de medalha, notícia...): não para o bot;
                    # o próximo passo reconhece a tela atual e a trata (X, voltar, recuperação)
                    log.warning("Passo interrompido (%s); seguindo.", e)
                    self.ctx.dormir(0.5)
        except Parado:
            self.motivo_parada = "parado pelo usuário"
            log.info("Bot parado pelo usuário.")
        except FimDoDia as e:
            self.motivo_parada = str(e)
            log.info("Fim do dia: %s", e)
            if str(e).startswith("meta batida"):         # na partida ("já batida") não repete
                if self.cfg.get("notificacoes.avisar_meta", True):
                    avisar(self.cfg, "Meta batida", resumo_do_dia(self.banco.dia(), self.ctx.ritmo.meta))
            else:
                avisar(self.cfg, "Bot encerrou", str(e))
            self.sinais.alerta("Bot encerrou", str(e))
            if self.cfg.get("fechar_jogo_ao_terminar", False) and not self.ctx.observar:
                try:
                    self.disp.fechar_jogo()
                except Exception:  # noqa: BLE001
                    pass
        except ParadaSeguranca as e:
            texto = self._texto_alerta(e)
            self.motivo_parada = texto
            log.error("PARADA DE SEGURANÇA: %s", texto)
            self._salvar_print("alerta")
            avisar(self.cfg, "Bot parou — verifique a conta", texto)
            self.sinais.alerta("Bot parou", texto)
        except Exception as e:  # noqa: BLE001
            self.motivo_parada = f"erro: {e}"
            log.exception("Erro inesperado; bot parado.")
            self._salvar_print("erro")
            avisar(self.cfg, "Bot parou com erro", str(e))
            self.sinais.alerta("Bot parou com erro", str(e))
        finally:
            self._contabilizar_tempo(final=True)
            self.ctx.publicar_status({"estado": "parado"})
            self._mudar_estado("parado")

    # ================================================================ emulador caiu
    def _recuperar_emulador(self, erro: Exception) -> None:
        """O emulador parou de responder (ADB offline, print falhando). Espera o
        MuMu voltar; se estiver fechado, abre; se ficar "pronto" sem responder,
        reinicia. Depois reconecta e reabre o jogo. No modo observar só espera."""
        ctx, cfg = self.ctx, self.cfg
        if not cfg.get("mumu.recuperar_automatico", True):
            raise ParadaSeguranca(f"O emulador parou de responder ({erro}) e a recuperação automática "
                                  "está desligada.")
        agora = ctx.relogio()
        while self._recuperacoes and agora - self._recuperacoes[0] > 3600:
            self._recuperacoes.popleft()
        maximo = int(cfg.get("mumu.max_recuperacoes_hora", 3))
        if len(self._recuperacoes) >= maximo:
            raise ParadaSeguranca(f"O MuMu caiu {len(self._recuperacoes) + 1} vezes na última hora; "
                                  "parei para você verificar (driver de vídeo, FPS, memória).")
        self._recuperacoes.append(agora)
        log.warning("Emulador não responde (%s). Tentando recuperar (%d/%d na última hora)...",
                    erro, len(self._recuperacoes), maximo)
        self._mudar_estado("recuperando")
        ctx.publicar_status({"estado": "recuperando", "tela": None})

        limite = float(cfg.get("mumu.segundos_para_iniciar", 240))
        inicio = ctx.relogio()
        acao_feita = False
        pronto_sem_responder_desde: float | None = None
        while True:
            ctx.checar()
            decorrido = ctx.relogio() - inicio
            info = self.emulador.info() if self.emulador else None
            pronto = self.emulador.pronto(info) if self.emulador else True
            if pronto:
                try:
                    self.disp.conectar()
                    self.disp.print()
                    break
                except Exception as e:  # noqa: BLE001
                    log.debug("Emulador ainda sem responder: %s", e)
                    pronto_sem_responder_desde = pronto_sem_responder_desde or ctx.relogio()
            else:
                pronto_sem_responder_desde = None
            if self.emulador and not ctx.observar and not acao_feita:
                if not self.emulador.processo_aberto(info):
                    self.emulador.abrir()
                    acao_feita = True
                elif pronto_sem_responder_desde is not None and ctx.relogio() - pronto_sem_responder_desde >= 60:
                    self.emulador.reiniciar()
                    acao_feita = True
            if decorrido >= limite:
                raise ParadaSeguranca(f"O emulador não voltou em {limite:.0f} s ({erro}).")
            ctx.dormir(5)

        log.info("Emulador respondendo de novo após %.0f s.", ctx.relogio() - inicio)
        self._ajustar_dpi()
        self._tela = None
        self._hash = None
        self._desconhecida_desde = None
        self._ultimo_check_app = -1e9
        if not ctx.observar and not self.disp.jogo_em_primeiro_plano():
            log.info("Reabrindo o jogo após a recuperação do emulador.")
            ctx.ctl.abrir_jogo()
            ctx.dormir(float(cfg.get("jogo.segundos_para_abrir", 60)))
        self._mudar_estado("rodando")

    def _carregar_detector(self):
        """Detector "é Pokémon?". Com PyTorch: a rede TREINADA nas nossas imagens (salva em
        dados/modelos; se não houver, treina agora) e um retreino em segundo plano para incluir
        os exemplos novos. Sem PyTorch: o classificador antigo."""
        from ..visao import rede_cnn
        if not (rede_cnn.disponivel() and self.cfg.get("treino.rede_treinada", True)):
            return self._carregar_classificador()
        modelo = rede_cnn.DetectorCNN.carregar()
        if modelo is None:
            try:
                modelo = rede_cnn.treinar(epocas=int(self.cfg.get("treino.epocas", 6)))
                modelo.salvar()
            except Exception as e:  # noqa: BLE001
                log.warning("Não treinei a rede do detector (%s); usando o classificador antigo.", e)
                return self._carregar_classificador()
        else:
            novos = rede_cnn.total_exemplos() - int(modelo.info.get("arquivos", 0))
            if novos >= int(self.cfg.get("treino.minimo_novos_retreino", 500)):
                self._retreinar_em_fundo(modelo)
            else:
                log.info("Detector: %d exemplos novos desde o último treino (retreina a partir de %d).",
                         novos, int(self.cfg.get("treino.minimo_novos_retreino", 500)))
        log.info("Detector: rede treinada nas nossas imagens (%s).", modelo.info)
        return modelo

    def _iniciar_detector_objetos(self, ligado: bool) -> None:
        """Detector de objetos (YOLO): usa o modelo salvo e, se houver prints rotulados novos
        suficientes, retreina em segundo plano e troca quando terminar."""
        from ..visao import detector_yolo as dy
        if not ligado or not dy.disponivel() or not self.cfg.get("captura.usar_yolo", True):
            return
        self.captura.yolo = dy.DetectorYOLO.carregar()
        if self.captura.yolo is not None:
            log.info("Detector de objetos ligado (%s).", self.captura.yolo.info)
        n = len(dy.prints_rotulados())
        feitos = (self.captura.yolo.info.get("prints", 0) if self.captura.yolo else 0)
        if not self.cfg.get("treino.yolo_durante_jogo", False):
            # treinar o detector de objetos pesa no processador e derruba a fluidez do jogo:
            # fica para quando o bot está parado (treinar_detector.bat)
            if n >= int(self.cfg.get("treino.yolo_min_prints", 60)) and n - feitos >= int(self.cfg.get("treino.yolo_novos", 20)):
                log.info("Detector de objetos: %d prints marcados prontos para treinar. Com o bot parado, "
                         "rode treinar_detector.bat.", n)
            return
        if n < int(self.cfg.get("treino.yolo_min_prints", 60)) or n - feitos < int(self.cfg.get("treino.yolo_novos", 20)):
            if self.captura.yolo is None:
                log.info("Detector de objetos: %d prints rotulados com posição (precisa de %d para treinar).",
                         n, int(self.cfg.get("treino.yolo_min_prints", 60)))
            return

        log.info("Detector de objetos: treinando em segundo plano com %d prints marcados (pode levar um tempo).", n)

        def treinar():
            try:
                dy.treinar(epocas=int(self.cfg.get("treino.yolo_epocas", 30)))
                self.captura.yolo = dy.DetectorYOLO.carregar()
                log.info("Detector de objetos treinado e ligado (%d prints).", n)
            except Exception as e:  # noqa: BLE001
                log.warning("Treino do detector de objetos falhou: %s", e)
        threading.Thread(target=treinar, name="treino-yolo", daemon=True).start()

    def _retreinar_em_fundo(self, base=None):
        """Retreina a rede numa thread (~1,5 min) e troca o modelo quando terminar."""
        from ..visao import rede_cnn
        if getattr(self, "_treinando", False) or not rede_cnn.disponivel():
            return None
        base = base or self.captura.classificador
        if getattr(base, "tipo", "") != "cnn":
            log.info("Retreino não iniciado: sem modelo atual para partir dele.")
            return None                        # nunca treina do zero por cima do modelo salvo
        self._treinando = True

        def treinar():
            try:
                # jogando: leve (1 núcleo, amostra menor; os rótulos humanos entram primeiro)
                # parte do modelo ATUAL (ajuste fino) e só troca se acertar pelo menos o mesmo numa
                # prova separada: antes o retreino leve (5 mil exemplos, do zero) sobrescrevia o
                # modelo completo (20 mil) e o bot "emburrecia" com o tempo (2026-11-22)
                # (o modelo vem por argumento: na partida self.captura.classificador ainda é None)
                novo = rede_cnn.treinar(epocas=int(self.cfg.get("treino.epocas", 6)),
                                        nucleos=int(self.cfg.get("treino.nucleos_jogando", 1)),
                                        max_por_classe=int(self.cfg.get("treino.max_por_classe_jogando", 2500)),
                                        prova=0.15, base=base)
                a, b = novo.info.get("acerto_prova", 0), novo.info.get("acerto_prova_base", 0)
                if a < b:
                    log.info("Retreino descartado: o novo acertou %.1f%% na prova, o atual %.1f%%; fico com o atual.",
                             a * 100, b * 100)
                    return
                novo.salvar()
                self.captura.classificador = novo
                log.info("Detector: classificador treinado com %d exemplos (%d Pokémon) [rede, em segundo plano].",
                         novo.info.get("exemplos", 0), novo.info.get("pokemon", 0))
            except Exception as e:  # noqa: BLE001
                log.warning("Retreino da rede falhou: %s", e)
            finally:
                self._treinando = False
        threading.Thread(target=treinar, name="retreino-detector", daemon=True).start()
        return None

    def _carregar_classificador(self):
        """Treina o classificador "é Pokémon?" com os toques já registrados (se houver exemplos
        suficientes das duas classes); senão usa o modelo salvo, se existir."""
        from ..visao import classificador as cl
        minimo = int(self.cfg.get("treino.minimo_exemplos", 30))
        try:
            pasta = caminhos.PASTA_PRINTS / "treino" / "mapa"
            n_pok = len(list((pasta / "pokemon").glob("*.png")))
            n_nada = len(list((pasta / "nada").glob("*.png")))
            if n_pok + n_nada >= minimo and min(n_pok, n_nada) >= 10:
                modelo = cl.treinar()
                modelo.salvar()
                log.info("Detector: classificador treinado com %d exemplos (%d Pokémon).", n_pok + n_nada, n_pok)
                return modelo
        except Exception as e:  # noqa: BLE001 - sem classificador o bot segue com o detector de cor
            log.warning("Não treinei o classificador: %s", e)
        modelo = cl.Classificador.carregar()
        if modelo is not None:
            log.info("Detector: usando o classificador salvo (%s).", modelo.info)
        return modelo

    def _ajustar_dpi(self) -> None:
        """Mantém o PGSharp na mesma proporção da calibração em qualquer resolução:
        DPI = largura física × `mumu.dpi_por_largura` (ex.: 720 × 0,2667 = 192).
        O jogo se ajusta ao tamanho da tela; o PGSharp, ao DPI. Se mudar com o jogo
        aberto, reinicia o jogo para o PGSharp redesenhar."""
        k = self.cfg.get("mumu.dpi_por_largura")
        if not k or not hasattr(self.disp, "densidade"):
            return
        try:
            tela = self.disp.tela_fisica()
            atual = self.disp.densidade()
        except Exception as e:  # noqa: BLE001
            log.debug("Não consegui ler o DPI: %s", e)
            return
        if not tela:
            return
        alvo = int(round(min(tela) * float(k)))
        if atual == alvo:
            return
        if self.ctx.observar:
            log.info("[OBSERVAR] DPI %s difere do proporcional %d: ajustaria.", atual, alvo)
            return
        self.disp.definir_densidade(alvo)
        if self.disp.jogo_em_primeiro_plano():
            log.info("Reiniciando o jogo para o PGSharp usar o DPI %d.", alvo)
            self.ctx.ctl.reiniciar_jogo()
            self.ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)))

    @staticmethod
    def _texto_alerta(e: ParadaSeguranca) -> str:
        if isinstance(e, AlertaConta):
            item = catalogo.TELAS_POR_ID.get(str(e))
            return f"Tela de alerta: {item.descricao if item else e}"
        return str(e)

    def _preparar(self) -> None:
        falta = self.ctx.faltando(REQUISITOS_MINIMOS)
        if falta:
            raise ParadaSeguranca("Calibração mínima ausente: " + ", ".join(falta) +
                                  ". Use a ferramenta de calibração antes de iniciar.")
        self.disp.conectar()
        self._limpar_prints()
        self._ajustar_dpi()
        d = self.banco.dia()
        if d["capturas"] >= self.ctx.ritmo.meta:
            raise FimDoDia(f"meta de hoje já batida ({d['capturas']} capturas)")
        for m in [self.captura, self.pokestops, *self.tarefas]:
            if m.ligado(self.ctx):
                m.habilitado(self.ctx)  # loga o que falta calibrar
        if (self.cfg.get("limpeza_caixa.ligado", True) and self.cfg.get("limpeza_caixa.modo", "busca") == "individual"
                and not montar_corte(self.cfg).valido()):
            log.warning("Limpeza da caixa sem corte de IV definido: nada será transferido.")
        self._ultimo_tempo = self.ctx.relogio()

    def _contabilizar_tempo(self, final: bool = False) -> None:
        agora = self.ctx.relogio()
        if self._ultimo_tempo is not None and not self.ctx.pausado:
            self.banco.somar_tempo(max(0.0, agora - self._ultimo_tempo))
        self._ultimo_tempo = None if final else agora

    # ================================================================ um passo do laço
    def _limpar_prints(self) -> None:
        """Ao iniciar e depois a cada hora: tira prints velhos e mantém a pasta abaixo do limite."""
        self._ultima_limpeza = self.ctx.relogio()
        if not self.salvar_desconhecidas:      # testes: não mexe na pasta real
            return
        from ..limpeza import limpar_prints
        limpar_prints(float(self.cfg.get("prints.dias_guardar", 2) or 0),
                      max_mb=float(self.cfg.get("prints.max_mb", 300) or 0), excluir=("treino", "shiny"))
        # dados de treino: limite próprio e limpeza por VALOR (os exemplos rotulados nunca saem)
        from ..limpeza import limpar_treino
        try:
            import json
            rotulados = set(json.loads((caminhos.PASTA_DADOS / "rotulados.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            rotulados = set()
        limpar_treino(caminhos.PASTA_PRINTS / "treino", max_mb=float(self.cfg.get("treino.max_mb", 1000) or 0),
                      dias=float(self.cfg.get("treino.dias_guardar", 14) or 0), rotulados=rotulados)

    def passo(self) -> None:
        ctx = self.ctx
        ctx.checar()
        if ctx.relogio() - self._ultima_limpeza >= 3600:
            self._limpar_prints()
        self._contabilizar_tempo()
        ctx.checar_virada_do_dia()
        d = self.banco.dia()
        if d["capturas"] >= ctx.ritmo.meta:
            raise FimDoDia(f"meta batida: {d['capturas']} capturas em {d['encontros']} encontros")
        if d["encontros"] >= ctx.ritmo.teto and self.captura.atual is None:
            # (só depois de fechar a contabilidade do último encontro)
            raise FimDoDia(f"teto de encontros atingido ({d['encontros']}) com {d['capturas']} capturas")

        agora = ctx.relogio()
        if not ctx.observar and agora - self._ultimo_check_app >= 15:
            self._ultimo_check_app = agora
            if not self.disp.jogo_em_primeiro_plano():
                log.warning("O jogo não está aberto; reabrindo.")
                ctx.ctl.abrir_jogo()
                ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)) / 3)

        q = ctx.capturar()
        novo = q.tela != self._tela
        if novo:
            self._tela, self._tela_desde = q.tela, agora
        self._aprender_toques_usuario(q)
        self._checar_congelado(q, agora)
        self._vigiar_progresso(q, d, agora)

        cat = q.rec.categoria
        if cat is None:
            self._tela_desconhecida(q, agora)
        else:
            self._desconhecida_desde = None
            self._passo_recuperacao = 0
            self._reiniciou_nesta_desconhecida = False
            if cat == catalogo.ESPERAR:
                ctx.dormir(1.0)
            elif cat == catalogo.ERRO:
                self._tratar_erro(q, novo)
            elif cat == catalogo.FECHAR:
                if novo:
                    self.captura.marcar_evitar(ctx, q.tela)
                    log.info("%sTela fora do escopo (%s); fechando.", "[OBSERVAR] " if ctx.observar else "",
                             q.tela)
                if not ctx.observar:
                    ctx.fechar_tela(q)
                    ctx.dormir(1.5)
            else:
                self._despachar(q, novo)
                self._checar_timeout(q, agora)

        if agora - self._ultimo_status >= 2:
            self._ultimo_status = agora
            ctx.publicar_status({"estado": self.estado, "tela": q.tela})
        ctx.dormir(float(self.cfg.get("tempos.intervalo_print_s", 0.6)))

    # ================================================================ despacho
    def _aprender_toques_usuario(self, q: Quadro) -> None:
        """Toque do USUÁRIO num ponto do mapa: abriu encontro = era Pokémon; abriu tela com X /
        diálogo de parar o andar / pokéstop = não era. Vira exemplo de treino (rótulo humano)."""
        if self.ouvinte is None or self.captura.coletor is None:
            return
        agora = time.time()
        if q.tela == "mapa":
            self._ultimo_mapa = (q.img, agora)
        try:
            while True:
                x, y, quando = self.ouvinte.toques.get_nowait()
                m = self._ultimo_mapa
                if m is not None and 0 <= quando - m[1] <= 2.0 and self.captura.toque_pendente is None:
                    from .treino import recorte
                    self._toque_usuario = (recorte(m[0], x, y), x, y, quando)
        except Exception:  # noqa: BLE001 - fila vazia
            pass
        t = self._toque_usuario
        if t is None:
            return
        corte, x, y, quando = t
        resultado = None
        if q.tela == "encontro":
            resultado = True
        elif q.tela in ("pgsharp_parar_andar", "pokestop", "ginasio", "reide") or (
                q.rec.categoria is None and self.ctx.achar_fechar(q) is not None):
            resultado = False
        elif agora - quando > 4.0:
            self._toque_usuario = None              # nada aconteceu: não ensina nada
            return
        if resultado is not None:
            self._toque_usuario = None
            self.captura.coletor.toque_mapa(corte, "usuario", resultado)
            self.captura.exemplos_novos += 1
            log.info("Aprendi com o SEU toque em (%d, %d): %s.", x, y,
                     "era Pokémon" if resultado else "não era Pokémon")

    def _despachar(self, q: Quadro, novo: bool) -> None:
        ctx, t = self.ctx, q.tela
        if t == "mapa":
            self.captura.ao_voltar_ao_mapa(ctx)
            self._no_mapa(q)
        elif t == "encontro":
            if self.captura.habilitado(ctx):
                self.captura.no_encontro(ctx, q)
            elif not ctx.observar:
                if not (ctx.visao.calibrado("encontro_botao_fugir")
                        and ctx.ctl.tocar_ponto("encontro_botao_fugir")):
                    ctx.fechar_tela(q)
                ctx.dormir(1.5)
        elif t in TELAS_DE_RESULTADO:
            self.captura.no_resultado(ctx, q)
        elif t in ("pokestop", "pokestop_girado"):
            if self.pokestops.habilitado(ctx):
                self.pokestops.na_tela(ctx, q)
            elif not ctx.observar:
                ctx.fechar_tela(q)
                ctx.dormir(1.0)
        elif t == "pgsharp_parar_andar":
            if novo:
                self.captura.marcar_evitar(ctx, "o diálogo de parar o andar (toque no chão)")
            self.movimento.na_pergunta_parar(ctx, q, novo)
        elif t == "pgsharp_parar_pausar":
            self.movimento.na_pergunta_parar_pausar(ctx, q, novo)
        elif t == "subiu_nivel":
            if novo:
                log.info("Subiu de nível: resgatando as recompensas.")
            if not ctx.observar:
                if ctx.visao.calibrado("nivel_resgatar"):
                    ctx.ctl.tocar_ponto("nivel_resgatar")
                else:
                    ctx.fechar_tela(q)
                ctx.dormir(1.5)
        elif t == "estoque_cheio":
            # o toque ERA num Pokémon (só não deu para abrir): não aprende nada com ele
            self.captura._descartar_toque("estoque de Pokémon cheio")
            if novo:
                log.warning("Estoque de Pokémon cheio: fechando o aviso e transferindo.")
            self.transferencia.cheia_vista = True
            if not ctx.observar:
                ctx.fechar_tela(q)
                ctx.dormir(1.0)
        elif t == "ovo_chocando":
            self.incubadora.ovo_chocando(ctx, q, novo)
        elif ctx.observar:
            self._observar_tela(q, novo)
        else:
            # Menus soltos fora de uma tarefa: volta para o mapa.
            if novo:
                log.debug("Tela %s fora de tarefa; voltando ao mapa.", t)
            ctx.fechar_tela(q)
            ctx.dormir(1.2)

    def _no_mapa(self, q: Quadro) -> None:
        ctx = self.ctx
        self.transferencia.notar_mapa(ctx, q)
        for tarefa in self.tarefas:
            if tarefa.ligado(ctx) and tarefa.habilitado(ctx) and tarefa.devida(ctx):
                self._executar_tarefa(tarefa)
                return
        pokestops_ok = self.pokestops.habilitado(ctx)
        if ctx.sem_bolas and not pokestops_ok:
            raise ParadaSeguranca("Pokébolas acabaram e o giro de pokéstops está desligado ou sem calibração.")
        if self.movimento.conferir_velocidade(ctx, q):
            return
        agiu = False
        if pokestops_ok:
            agiu = self.pokestops.no_mapa(ctx, q)
        if not agiu and self.captura.habilitado(ctx):
            agiu = self.captura.no_mapa(ctx, q)
        if self.movimento.ligado(ctx) and self.movimento.habilitado(ctx):
            if ctx.relogio() - self._ultimo_movimento >= float(self.cfg.get("movimento.a_cada_s", 15)):
                if agiu:        # houve toque: o print `q` ficou velho; o movimento lê um novo
                    q = ctx.capturar()
                    if q.tela != "mapa":
                        return
                self._ultimo_movimento = ctx.relogio()
                self.movimento.no_mapa(ctx, q)

    def _executar_tarefa(self, tarefa) -> None:
        ctx = self.ctx
        ctx.tarefa_atual = tarefa.nome
        ctx.publicar_status({"estado": self.estado, "tela": "mapa"})
        log.info("Tarefa: %s", tarefa.nome)
        try:
            tarefa.executar(ctx)
        except (TempoEsgotado, TarefaFalhou, ElementoNaoCalibrado) as e:
            log.warning("Tarefa %s falhou: %s. Tento de novo em %d s.", tarefa.nome, e,
                        tarefa.espera_apos_falha_s)
            tarefa.marcar_falha(ctx)
            try:
                ctx.voltar_ao_mapa()
            except TempoEsgotado:
                pass
        finally:
            ctx.tarefa_atual = None

    # ================================================================ observar
    def _observar_tela(self, q: Quadro, novo: bool) -> None:
        """Em modo observar, telas de menus viram relatório do que o bot faria."""
        ctx = self.ctx
        if q.tela == "pokemon_detalhe" and self.caixa.ligado(ctx):
            try:
                info = self.caixa._ler_info(ctx, q)  # sem avaliação: nenhum toque
            except ElementoNaoCalibrado as e:
                if novo:
                    log.info("[OBSERVAR] Página de Pokémon: falta calibrar %s", e)
                return
            if info.chave() in self._observados:
                return
            self._observados.add(info.chave())
            from ..iv import decidir_transferencia
            ok, motivo = decidir_transferencia(info, montar_corte(self.cfg))
            log.info("[OBSERVAR] %s PC %s IV %s shiny=%s fav=%s -> %s (%s)", info.nome or "?", info.pc,
                     info.iv or "?", info.shiny, info.favorito, "TRANSFERIRIA" if ok else "manteria", motivo)
        elif novo:
            log.info("[OBSERVAR] Tela: %s", q.tela)

    # ================================================================ erros e recuperação
    def _tratar_erro(self, q: Quadro, novo: bool) -> None:
        ctx, t = self.ctx, q.tela
        if novo:
            log.info("%sTela de aviso/erro: %s", "[OBSERVAR] " if ctx.observar else "", t)
        if t == "aviso_caixa_cheia":
            if novo:
                if self.caixa.ligado(ctx) and self.caixa.habilitado(ctx):
                    ctx.pedidos.add(self.caixa.nome)
                elif "caixa_cheia" not in self._logado:
                    self._logado.add("caixa_cheia")
                    avisar(self.cfg, "Caixa de Pokémon cheia", "A limpeza automática está desligada ou sem calibração.")
                    log.warning("Caixa cheia e limpeza indisponível: as capturas vão falhar.")
        elif t == "aviso_bolsa_cheia" and novo:
            ctx.pedidos.add("limpar_bolsa")
        if ctx.observar:
            return
        if t == "erro_rede":
            b = ctx.achar(q, "botao_tentar_novamente")
            ctx.tocar_achado(b, "tentar novamente") if b else ctx.fechar_tela(q)
            ctx.dormir(3.0)
        elif t == "app_nao_responde":
            b = ctx.achar(q, "botao_fechar_app")
            ctx.tocar_achado(b, "fechar app") if b else ctx.ctl.voltar()
            ctx.dormir(3.0)
            ctx.ctl.abrir_jogo()
            ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)) / 3)
        else:
            b = ctx.achar(q, "botao_ok")
            if b:
                ctx.tocar_achado(b, "ok")
            else:
                ctx.fechar_tela(q)
            ctx.dormir(1.5)

    def _tela_desconhecida(self, q: Quadro, agora: float) -> None:
        ctx = self.ctx
        if self._desconhecida_desde is None:
            self._desconhecida_desde = agora
            self._passo_recuperacao = 0
            self._ultimo_x_desconhecida = -1e9
            self._salvar_print("desconhecida", q)
        dur = agora - self._desconhecida_desde
        if not ctx.observar and _tela_branca(q.img) and dur < float(self.cfg.get("tempos.entrada_encontro_max_s", 20)):
            # tela quase toda branca = entrada do encontro ("X selvagem apareceu!") carregando:
            # só esperar. O "voltar" da recuperação aqui FOGE do Pokémon (2026-11-22) e o toque
            # que abriu o encontro virava "inconclusivo" (aprendizado perdido).
            return
        tp = self.captura.toque_pendente
        entrando = (not ctx.observar and tp is not None
                    and agora - tp[1] < float(self.cfg.get("tempos.entrada_encontro_max_s", 20)))
        if not entrando:
            self.captura.tela_incerta()        # toque no mapa seguido de tela estranha: inconclusivo
        if (self.emulador is not None and not ctx.observar and int(q.img.max()) < 20
                and dur >= float(self.cfg.get("mumu.tela_preta_s", 30))):
            # tela toda preta (ex.: depois de o Windows suspender): reabrir o jogo não resolve,
            # só reiniciar o Android; a recuperação do emulador reconecta e reabre o jogo
            log.warning("Tela preta há %.0f s: reiniciando o Android do MuMu.", dur)
            self._desconhecida_desde = None
            self.emulador.reiniciar()
            raise ErroDispositivo("tela preta (Android reiniciado)")
        if self.captura.esperando_resultado(ctx) and (ctx.observar or ctx.achar_fechar(q) is None):
            return     # bola balançando / animação da Pokédex (sem X): só esperar; com X, fecha já
        # Tela que não conhecemos mas tem o X (pokéstop já girado, de evento, da Rocket...): fecha logo.
        if (not ctx.observar and dur >= float(self.cfg.get("tempos.desconhecida_com_x_s", 1.5))
                and agora - self._ultimo_x_desconhecida >= 3):
            x = ctx.achar_fechar(q)
            if x:
                self._ultimo_x_desconhecida = agora
                # tem X = não é a entrada de um encontro (essa não tem X): o toque não era Pokémon
                self.captura.marcar_evitar(ctx, "uma tela que não é Pokémon (com X)")
                self.captura.tela_incerta()
                log.info("Tela desconhecida com X; fechando.")
                ctx.tocar_achado(x, "botao_fechar")
                ctx.dormir(0.8)
                return
        if entrando:
            # logo depois de tocar num Pokémon: zoom da câmera / clarão de entrada do encontro
            # (lento com o processador ocupado). Recuperar aqui ("voltar") cancela o encontro.
            return
        limite = float(self.cfg.get("tempos.tela_desconhecida_max_s", 120))
        if ctx.observar:
            if dur > limite and "desconhecida" not in self._logado:
                self._logado.add("desconhecida")
                log.warning("[OBSERVAR] Tela não reconhecida há mais de %.0f s (em modo automático o bot pararia).",
                            limite)
            return
        if dur > limite:
            raise ParadaSeguranca(f"Tela não reconhecida por mais de {limite:.0f} s "
                                  f"(print salvo em prints/desconhecidas).")
        intervalo = float(self.cfg.get("tempos.tela_desconhecida_recuperar_s", 8))
        if dur < intervalo * (self._passo_recuperacao + 1):
            return
        acao = self._passo_recuperacao % 3
        self._passo_recuperacao += 1
        if dur > limite / 2 and not self._reiniciou_nesta_desconhecida:
            log.warning("Tela desconhecida há %.0f s; reiniciando o jogo.", dur)
            self._reiniciou_nesta_desconhecida = True
            ctx.ctl.reiniciar_jogo()
            ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)) / 3)
            # o jogo está carregando: o relógio da tela desconhecida recomeça (senão a parada de
            # segurança dispara no meio do carregamento, como em 2026-11-17 22:30)
            self._desconhecida_desde = ctx.relogio()
            self._passo_recuperacao = 0
            return
        log.info("Tela desconhecida há %.0f s; tentativa de recuperação %d.", dur, self._passo_recuperacao)
        if acao == 0:
            ctx.fechar_tela(q)
        elif acao == 1:
            ctx.ctl.voltar()
        elif ctx.visao.calibrado("tela_centro"):
            ctx.ctl.tocar_ponto("tela_centro")
        ctx.dormir(1.5)

    def _checar_timeout(self, q: Quadro, agora: float) -> None:
        ctx = self.ctx
        if ctx.observar or q.tela == "mapa":
            return
        por_tela = self.cfg.get("tempos.timeout_por_tela_s", {}) or {}
        limite = float(por_tela.get(q.tela, self.cfg.get("tempos.timeout_padrao_s", 45)))
        if agora - self._tela_desde > limite:
            log.warning("Presa na tela %s há mais de %.0f s; voltando ao mapa.", q.tela, limite)
            self._tela_desde = agora
            self.captura.atual = None if q.tela == "encontro" else self.captura.atual
            try:
                ctx.voltar_ao_mapa(timeout=30)
            except TempoEsgotado:
                log.warning("Não voltou ao mapa; reiniciando o jogo.")
                ctx.ctl.reiniciar_jogo()
                ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)) / 3)

    def _checar_congelado(self, q: Quadro, agora: float) -> None:
        limite = float(self.cfg.get("tempos.print_parado_reiniciar_s", 90) or 0)
        if not limite or self.ctx.observar:
            return
        pequeno = cv2.resize(q.img, (64, 36), interpolation=cv2.INTER_AREA)
        h = zlib.crc32(pequeno.tobytes())
        if h != self._hash:
            self._hash, self._hash_desde = h, agora
            return
        if agora - self._hash_desde > limite:
            log.warning("A tela não muda há %.0f s (jogo travado?); reiniciando o jogo.", agora - self._hash_desde)
            self._hash_desde = agora
            self.ctx.ctl.reiniciar_jogo()
            self.ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)) / 3)

    def _vigiar_progresso(self, q: Quadro, d: dict, agora: float) -> None:
        """Tela que se mexe mas nada acontece (25/11: horas no "mapa" sem os toques fazerem efeito):
        sem encontro, captura nem pokéstop por alguns minutos, reinicia o jogo. Se continuar sem
        progresso, espera cada vez mais (10, 20, 40 min) e avisa."""
        limite = float(self.cfg.get("tempos.sem_progresso_min", 10) or 0) * 60
        ativo = self.cfg.get("funcoes.capturar", True) or self.cfg.get("funcoes.pokestops", True)
        marca = (d["encontros"], d["capturas"], d["pokestops"])
        v = getattr(self, "_vigia", None)
        parado_antes = v is not None and agora - v["passo"] > 120     # pausa ou tarefa longa
        if v is None or marca != v["marca"]:
            self._vigia = {"marca": marca, "desde": agora, "passo": agora, "vezes": 0}
            return
        v["passo"] = agora
        if not limite or not ativo or self.ctx.observar or parado_antes:
            v["desde"] = agora
            return
        if agora - v["desde"] < limite * 2 ** min(v["vezes"], 2):
            return
        v["vezes"] += 1
        log.warning("Vigia: %.0f min sem encontro nem pokéstop (tela '%s'); reiniciando o jogo (%dª vez seguida).",
                    (agora - v["desde"]) / 60, q.tela, v["vezes"])
        self._salvar_print("sem_progresso", q)
        self.banco.evento("sem_progresso", f"tela {q.tela}, vez {v['vezes']}")
        if v["vezes"] == 3:
            avisar(self.cfg, "Bot sem progresso", "Reiniciei o jogo 3 vezes e nada mudou. Dê uma olhada.")
        self.ctx.ctl.reiniciar_jogo()
        self.ctx.dormir(float(self.cfg.get("jogo.segundos_para_abrir", 60)) / 3)
        v["desde"] = v["passo"] = self.ctx.relogio()

    def _salvar_print(self, tipo: str, q: Quadro | None = None) -> None:
        if not self.salvar_desconhecidas:
            return
        agora = time.time()
        if tipo == "desconhecida" and agora - self._ultimo_print_salvo < 5:
            return
        self._ultimo_print_salvo = agora
        q = q or self.ctl.ultimo
        if q is None:
            return
        try:
            pasta = caminhos.PASTA_PRINTS / ("desconhecidas" if tipo == "desconhecida" else "alertas")
            pasta.mkdir(parents=True, exist_ok=True)
            arq = pasta / f"{tipo}_{time.strftime('%Y%m%d_%H%M%S')}.png"
            ok, buf = cv2.imencode(".png", q.img)
            if ok:
                buf.tofile(str(arq))
                log.info("Print salvo: %s", arq.relative_to(caminhos.RAIZ))
        except Exception as e:  # noqa: BLE001
            log.debug("Não salvou print: %s", e)
