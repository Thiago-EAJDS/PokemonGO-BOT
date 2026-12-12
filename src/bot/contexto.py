"""Contexto compartilhado pelos módulos: config, visão, controle, banco,
ritmo da meta, sinais para a interface e utilidades de espera."""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict
from typing import Callable, Iterable

from ..banco import Banco
from ..config import Config
from ..iv import FiltroIV
from ..meta import Ritmo
from ..visao import Achado, ElementoNaoCalibrado, Visao, catalogo
from .controle import Controle, Quadro
from .erros import AlertaConta, Parado, TempoEsgotado

log = logging.getLogger("pogo.bot")


class Sinais:
    """Ganchos para a interface. A implementação padrão não faz nada."""

    def quadro(self, q: Quadro, acoes: list) -> None: ...
    def status(self, dados: dict) -> None: ...
    def alerta(self, titulo: str, texto: str) -> None: ...
    def estado_bot(self, estado: str) -> None: ...

    def transferencias_para_confirmar(self, candidatos: list[dict]) -> None:
        """Mostra a lista ao usuário. A resposta volta por
        LimpezaCaixa.aprovar()/recusar() (o bot segue capturando enquanto isso)."""


class Contexto:
    def __init__(self, cfg: Config, visao: Visao, ctl: Controle, banco: Banco,
                 sinais: Sinais | None = None, relogio: Callable[[], float] = time.monotonic,
                 dormir: Callable[[float], None] | None = None):
        self.cfg = cfg
        self.visao = visao
        self.ctl = ctl
        self.banco = banco
        self.sinais = sinais or Sinais()
        self.relogio = relogio
        self._dormir_base = dormir or time.sleep
        self._parar = threading.Event()
        self._rodando = threading.Event()
        self._rodando.set()
        self.observar = ctl.observar

        # Estado da sessão
        self.sem_bolas = False
        self.atrasado = False
        self.pedidos: set[str] = set()   # tarefas pedidas por eventos (ex.: caixa cheia)
        self.tarefa_atual: str | None = None
        self.dia = banco.hoje()
        self.ritmo = self._novo_ritmo()
        self.modo, self.filtro = self._carregar_modo_do_dia()

    # ---------------------------------------------------------- meta / modo
    def _novo_ritmo(self) -> Ritmo:
        c = self.cfg
        return Ritmo(meta=c.get("meta_capturas_dia", 1000), teto=c.get("teto_encontros_dia", 8000),
                     passo_porcentagem=c.get("filtro_iv.passo_relaxar_porcentagem", 5),
                     passo_atributo=c.get("filtro_iv.passo_relaxar_atributo", 1),
                     encontros_entre_ajustes=c.get("filtro_iv.encontros_entre_ajustes", 50),
                     margem=c.get("filtro_iv.margem_seguranca_meta", 0.05),
                     relaxar=c.get("filtro_iv.relaxar_automatico", True))

    def filtro_configurado(self) -> FiltroIV:
        c = self.cfg
        return FiltroIV(tipo=c.get("filtro_iv.tipo", "porcentagem"),
                        minimo_porcentagem=float(c.get("filtro_iv.minimo_porcentagem", 80) or 0),
                        minimo_ataque=int(c.get("filtro_iv.minimo_atributos.ataque", 0) or 0),
                        minimo_defesa=int(c.get("filtro_iv.minimo_atributos.defesa", 0) or 0),
                        minimo_ps=int(c.get("filtro_iv.minimo_atributos.ps", 0) or 0))

    def _carregar_modo_do_dia(self) -> tuple[str, FiltroIV]:
        """O relaxamento do filtro vale para o dia inteiro, mesmo após reinício."""
        modo_cfg = self.cfg.get("modo_captura", "capturar_tudo")
        filtro = self.filtro_configurado()
        salvo = self.banco.obter(f"modo_do_dia:{self.dia}")
        if salvo and modo_cfg == "filtro_iv":
            try:
                d = json.loads(salvo)
                if d.get("base") == asdict(filtro) | {"modo": modo_cfg}:
                    return d["modo"], FiltroIV(**d["filtro"])
            except (ValueError, KeyError, TypeError):
                pass
        return modo_cfg, filtro

    def salvar_modo_do_dia(self) -> None:
        base = asdict(self.filtro_configurado()) | {"modo": self.cfg.get("modo_captura", "capturar_tudo")}
        self.banco.guardar(f"modo_do_dia:{self.dia}",
                           json.dumps({"modo": self.modo, "filtro": asdict(self.filtro), "base": base}))

    def checar_virada_do_dia(self) -> bool:
        hoje = self.banco.hoje()
        if hoje == self.dia:
            return False
        log.info("Virou o dia (%s -> %s): contadores e filtro recomeçam.", self.dia, hoje)
        self.dia = hoje
        self.ritmo = self._novo_ritmo()
        self.modo, self.filtro = self._carregar_modo_do_dia()
        self.sem_bolas = False
        return True

    # ---------------------------------------------------------- controle de execução
    def pedir_parada(self) -> None:
        self._parar.set()
        self._rodando.set()

    def pausar(self) -> None:
        self._rodando.clear()

    def retomar(self) -> None:
        self._rodando.set()

    @property
    def pausado(self) -> bool:
        return not self._rodando.is_set()

    @property
    def parada_pedida(self) -> bool:
        return self._parar.is_set()

    def checar(self) -> None:
        if self._parar.is_set():
            raise Parado()
        if not self._rodando.is_set():
            self.sinais.estado_bot("pausado")
            while not self._rodando.wait(0.3):
                if self._parar.is_set():
                    raise Parado()
            self.sinais.estado_bot("rodando")
        if self._parar.is_set():
            raise Parado()

    def dormir(self, segundos: float) -> None:
        fim = self.relogio() + segundos
        while True:
            self.checar()
            falta = fim - self.relogio()
            if falta <= 0:
                return
            self._dormir_base(min(0.25, falta))

    # ---------------------------------------------------------- tela
    def capturar(self) -> Quadro:
        self.checar()
        q = self.ctl.capturar()
        self.sinais.quadro(q, list(self.ctl.acoes))
        if q.rec.categoria == catalogo.ALERTA:
            raise AlertaConta(q.tela)
        return q

    def esperar_tela(self, ids: str | Iterable[str], timeout: float = 10.0,
                     intervalo: float | None = None) -> Quadro:
        alvo = {ids} if isinstance(ids, str) else set(ids)
        intervalo = intervalo if intervalo is not None else self.cfg.get("tempos.intervalo_print_s", 0.6)
        fim = self.relogio() + timeout
        while True:
            q = self.capturar()
            if q.tela in alvo:
                return q
            if self.relogio() >= fim:
                raise TempoEsgotado(f"esperava {sorted(alvo)}, vi {q.tela or 'tela desconhecida'}")
            self.dormir(intervalo)

    def esperar_sair(self, tela: str, timeout: float = 10.0) -> Quadro:
        fim = self.relogio() + timeout
        while True:
            q = self.capturar()
            if q.tela != tela or self.relogio() >= fim:
                return q
            self.dormir(self.cfg.get("tempos.intervalo_print_s", 0.6))

    # ---------------------------------------------------------- elementos
    def achar(self, q: Quadro, id_elem: str, limiar: float | None = None) -> Achado | None:
        try:
            return self.visao.achar(q.img, id_elem, limiar)
        except ElementoNaoCalibrado:
            return None

    def faltando(self, ids: Iterable[str]) -> list[str]:
        return [i for i in ids if not self.visao.calib.tem(i)]

    def tocar_achado(self, a: Achado, rotulo: str, menu: bool = False) -> bool:
        return self.ctl.tocar(a.x, a.y, rotulo, menu=menu)

    def achar_fechar(self, q: Quadro) -> Achado | None:
        """O X de fechar tem dois estilos no jogo (claro e escuro): tenta os calibrados."""
        melhor = None
        for nome in ("botao_fechar", "botao_fechar_2"):
            a = self.achar(q, nome)
            if a and (melhor is None or a.score > melhor.score):
                melhor = a
        return melhor

    def fechar_tela(self, q: Quadro) -> None:
        """Fecha a tela atual: X se houver, senão o botão voltar do Android."""
        x = self.achar_fechar(q)
        if x:
            self.tocar_achado(x, "botao_fechar")
        else:
            self.ctl.voltar()

    def voltar_ao_mapa(self, timeout: float = 40.0) -> Quadro:
        fim = self.relogio() + timeout
        while True:
            q = self.capturar()
            if q.tela == "mapa":
                return q
            if self.relogio() >= fim:
                raise TempoEsgotado(f"não consegui voltar ao mapa (tela: {q.tela or 'desconhecida'})")
            if q.tela in ("carregando", "erro_gps"):
                self.dormir(1.0)
                continue
            self.fechar_tela(q)
            self.dormir(1.2)

    # ---------------------------------------------------------- estado persistente
    def _chave_estado(self, chave: str) -> str:
        # Em modo observar o banco é outro (em memória); a chave é a mesma.
        return f"contador:{chave}"

    def incrementar_estado(self, chave: str, n: int = 1) -> int:
        valor = int(self.banco.obter(self._chave_estado(chave), "0") or 0) + n
        self.banco.guardar(self._chave_estado(chave), valor)
        return valor

    def valor_estado(self, chave: str) -> int:
        return int(self.banco.obter(self._chave_estado(chave), "0") or 0)

    def zerar_estado(self, chave: str) -> None:
        self.banco.guardar(self._chave_estado(chave), 0)

    # ---------------------------------------------------------- estatísticas
    def contadores(self) -> dict:
        return self.banco.dia()

    def publicar_status(self, extra: dict | None = None) -> None:
        d = self.contadores()
        sit = self.ritmo.situacao(d["capturas"], d["encontros"])
        dados = {
            **d,
            "por_hora": self.banco.capturas_ultima_hora(),
            "meta": self.ritmo.meta, "teto": self.ritmo.teto,
            "modo": self.modo, "filtro": self.filtro.descricao(),
            "sem_bolas": self.sem_bolas, "atrasado": sit.atrasado,
            "projecao": round(sit.projecao_final), "taxa": sit.taxa,
            "tarefa": self.tarefa_atual, "observar": self.observar,
        }
        if extra:
            dados.update(extra)
        self.sinais.status(dados)
