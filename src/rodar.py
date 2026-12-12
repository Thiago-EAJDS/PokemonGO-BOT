"""Roda o bot ao vivo, sem a janela, com um supervisor.

    .venv\\Scripts\\python.exe -m src.rodar                 # supervisor até 23:30 ou a meta do dia
    .venv\\Scripts\\python.exe -m src.rodar --ate 06:40     # supervisor até esse horário
    .venv\\Scripts\\python.exe -m src.rodar --bloco 3600    # um bloco só, de N segundos

O supervisor roda o bot em blocos de 1 h (cada bloco recomeça limpo e retreina o detector),
reinicia se o bot cair, para ao bater a meta de capturas do dia e NUNCA reinicia depois de um
alerta de conta. Logs e relatório ficam em dados/logs/ (fora do git).
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import caminhos

PASTA_LOGS = caminhos.PASTA_DADOS / "logs"
# funções que o bot ao vivo usa (as demais ficam desligadas: PGSharp já cuida da incubadora etc.)
FUNCOES = {"capturar": True, "pokestops": True, "limpar_bolsa": True, "presentes": False,
           "incubadora": False, "companheiro": False}


def rodar_bloco(segundos: float) -> int:
    from .bot.maquina import Bot
    from .config import Config, mesclar
    from .dispositivo import criar_dispositivo
    from .emulador import criar_emulador

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    base = Config.carregar()
    dados = mesclar(copy.deepcopy(base._dados), {"somente_observar": False, "funcoes": FUNCOES,
                                                 "notificacoes": {"som": False}})
    cfg = Config(dados, None)
    disp = criar_dispositivo(cfg)
    disp.conectar()
    bot = Bot(cfg, disp, emulador=criar_emulador(cfg))
    threading.Timer(segundos, bot.ctx.pedir_parada).start()
    t0 = time.time()
    bot.rodar()
    d = bot.banco.dia()
    print(f"--- fim após {time.time() - t0:.0f} s; motivo: {bot.motivo_parada}", flush=True)
    print(f"--- hoje: capturas={d['capturas']} encontros={d['encontros']} fugas={d['fugas']} "
          f"pokestops={d['pokestops']}", flush=True)
    return 0


def _resumo_bloco(log: Path, motivo: str) -> str:
    linhas = log.read_text(encoding="utf-8", errors="replace").splitlines()
    c = lambda s: sum(s in linha for linha in linhas)  # noqa: E731
    return (f"[{dt.datetime.now():%d/%m %H:%M}] {log.name}: {motivo}\n"
            f"  capturas {c('Capturado')} | encontros {c('Encontro ')} | arremessos {c('Arremesso em')} "
            f"(acertos {c('ACERTOU')}) | pokéstops {c('Pokéstop girado')} | transferência {c('transferido(s)')}\n"
            f"  toques: abriram Pokémon {c('ENCONTRO (recompensa)')}, nada {c(': nada (chance')}, "
            f"inconclusivos {c('inconclusivo')} | exploração: era Pokémon {c('ERA Pokémon (eu teria')}, "
            f"não era {c('não era Pokémon (ignorar')} | seus toques {c('SEU toque')} | "
            f"retreinos {c('classificador treinado')} | ginásio/X {c('com X)')}\n"
            f"  aprendizado acumulado (entra no próximo treino): {_contar_exemplos()}\n")


def _contar_exemplos() -> str:
    """Exemplos de treino por origem: prova de que o bot aprende com o que ele mesmo faz."""
    pasta = caminhos.PASTA_PRINTS / "treino" / "mapa"
    pok = list((pasta / "pokemon").glob("*.png"))
    nada = list((pasta / "nada").glob("*.png"))
    humanos = sum(1 for f in pok if "_rotulo_" in f.name or "_usuario" in f.name)
    explorou = sum(1 for f in pok if "_explorou" in f.name)
    return (f"Pokémon confirmados {len(pok)} (seus rótulos {humanos}, toques do bot que abriram encontro "
            f"{len(pok) - humanos}, dos quais vindos da exploração {explorou}) | 'não é' {len(nada)}")


def supervisor(ate: dt.datetime, meta: int | None) -> int:
    from .banco import Banco
    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
    while dt.datetime.now() < ate:
        restante = int((ate - dt.datetime.now()).total_seconds())
        log = PASTA_LOGS / f"bloco_{dt.datetime.now():%Y%m%d_%H%M}.log"
        inicio = dt.datetime.now()
        with open(log, "w", encoding="utf-8") as f:
            p = subprocess.run(caminhos.comando("src.rodar", "--bloco", str(max(60, min(3600, restante)))),
                               stdout=f, stderr=subprocess.STDOUT, cwd=str(caminhos.RAIZ))
        texto = log.read_text(encoding="utf-8", errors="replace")
        motivo = next((l for l in texto.splitlines() if l.startswith("--- fim")), f"saiu com código {p.returncode}")
        resumo = _resumo_bloco(log, motivo)
        with open(PASTA_LOGS / "relatorio.txt", "a", encoding="utf-8") as f:
            f.write(resumo)
        print(resumo, flush=True)
        baixo = texto.lower()
        if "tela de alerta" in baixo or "aviso de conta" in baixo or "atividade suspeita" in baixo:
            print("ALERTA DE CONTA: o supervisor parou e não reinicia. Confira o jogo.", flush=True)
            return 2
        try:
            capturas = Banco(caminhos.ARQ_BANCO).dia().get("capturas", 0)
            if meta and capturas >= meta:
                print(f"Meta do dia batida ({capturas} capturas): supervisor terminou.", flush=True)
                return 0
        except Exception:  # noqa: BLE001
            pass
        if (dt.datetime.now() - inicio).total_seconds() < 120:
            time.sleep(30)                 # caiu logo no começo: espera antes de tentar de novo
    print("Horário final atingido: supervisor terminou.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Roda o bot ao vivo com supervisor.")
    ap.add_argument("--bloco", type=float, help="roda um bloco só, de N segundos")
    ap.add_argument("--ate", default="23:30", help="horário final do supervisor (HH:MM)")
    ap.add_argument("--meta", type=int, default=None, help="para ao bater N capturas no dia (padrão: meta do config)")
    a = ap.parse_args(argv)
    if a.bloco:
        return rodar_bloco(a.bloco)
    h, m = (int(v) for v in a.ate.split(":"))
    ate = dt.datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
    if ate <= dt.datetime.now():
        ate += dt.timedelta(days=1)
    meta = a.meta
    if meta is None:
        from .config import Config
        meta = int(Config.carregar().get("meta_capturas_dia", 1000) or 1000)
    print(f"Supervisor: até {ate:%d/%m %H:%M} ou {meta} capturas no dia. Logs em {PASTA_LOGS}", flush=True)
    return supervisor(ate, meta)


if __name__ == "__main__":
    sys.exit(main())
