"""Atividade simples: traduz as mensagens do log em frases curtas para o usuário final.

As mensagens que não estão aqui ficam só no log técnico; erros e paradas aparecem sempre."""
from __future__ import annotations

import logging
import re

# (padrão na mensagem, frase). A primeira que casar vale.
REGRAS = [
    (r"Capturado (shiny )?(.+?) IV (\S+)(?: \(.*?\))? em (\d+) arremesso.* — (\d+/\d+) hoje",
     lambda m: f"{'Shiny capturado' if m[1] else 'Capturado'}: {m[2]}"
               + (f" (IV {m[3]})" if m[3] != "?" else "") + f" — {m[5]} hoje"),
    (r"SHINY! (.+?)(?: \(encontro.*)?$", lambda m: f"Shiny encontrado: {m[1]}"),
    (r"Fast catch INDEFINIDO", lambda m: "Fast catch sem confirmação"),
    (r"Fast catch não saiu|não vi a bola chegar", lambda m: "Fast catch não deu certo; captura normal"),
    (r"^Pokémon (.*?)\s?fugiu após", lambda m: f"Fugiu: {m[1] or 'Pokémon'}"),
    (r"Limite de \d+ arremessos", lambda m: "Muitos arremessos; saí do encontro"),
    (r"^(?:Encontro \d+: (.+?) IV .*|Conferido: IV .*)-> FUGIR \((.+)\)",
     lambda m: f"Pulei: {m[1] or 'Pokémon'} ({m[2]})"),
    (r"[Pp]okéstop girado.*\((\d+) hoje\)", lambda m: f"Pokéstop girado ({m[1]} hoje)"),
    (r"Descartado (\d+) x (.+)", lambda m: f"Bolsa: descartei {m[1]} {m[2]}"),
    (r"(\d+) Pokémon transferido", lambda m: f"Transferidos: {m[1]} Pokémon"),
    (r"Caixa de Pokémon cheia", lambda m: "Caixa de Pokémon cheia"),
    (r"Pokébolas acabando", lambda m: "Pokébolas acabando: só girando pokéstops"),
    (r"voltando a tentar capturar", lambda m: "Voltando a capturar"),
    (r"^Velocidade do PGSharp em (\S+) km/h", lambda m: f"Velocidade estava em {m[1]} km/h; voltei para 9,3"),
    (r"^Vigia: (.+)", lambda m: m[1]),
    (r"Bot iniciado", lambda m: "Bot iniciado"),
    (r"Bot parado|[Mm]eta batida|meta de hoje já batida", lambda m: m.string),
    (r"^Meta do dia agora", lambda m: m.string),
    (r"PARADA DE SEGURANÇA", lambda m: m.string),
    (r"^Função '(\w+)' bloqueada", lambda m: None),
    (r"^Tarefa \w+ falhou", lambda m: None),
    (r"^Não toco em ", lambda m: None),
]
_REGRAS = [(re.compile(p), f) for p, f in REGRAS]


def resumir(linha: str, nivel: int = logging.INFO) -> str | None:
    """Linha do log ("HH:MM:SS mensagem") -> frase simples, ou None se não interessa ao usuário."""
    hora, _, msg = linha.partition(" ")
    msg = msg.splitlines()[0] if msg else ""
    for padrao, frase in _REGRAS:
        m = padrao.search(msg)
        if m:
            texto = frase(m)
            return f"{hora[:5]}  {texto}" if texto else None
    if nivel >= logging.ERROR:
        return f"{hora[:5]}  Erro: {msg}"
    if nivel >= logging.WARNING:
        return f"{hora[:5]}  Aviso: {msg}"
    return None
