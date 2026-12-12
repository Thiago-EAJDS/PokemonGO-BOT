"""Avisos ao usuário: som no PC e, se configurado, Telegram e/ou Discord."""
from __future__ import annotations

import json
import logging
import threading
import urllib.parse
import urllib.request

log = logging.getLogger("pogo.aviso")


def _post(url: str, dados: dict, json_body: bool) -> None:
    if json_body:
        corpo = json.dumps(dados).encode()
        req = urllib.request.Request(url, data=corpo, headers={"Content-Type": "application/json"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(dados).encode())
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()


def resumo_do_dia(d: dict, meta: int) -> str:
    """Resumo curto do dia para o aviso de meta batida."""
    horas = float(d.get("segundos_rodando") or 0) / 3600
    linhas = [
        f"Capturas: {d.get('capturas', 0)} de {meta}",
        f"Encontros: {d.get('encontros', 0)} (fugas: {d.get('fugas', 0)}, puladas pelo filtro: "
        f"{d.get('fugas_filtro', 0)})",
        f"Shinies: {d.get('shinies', 0)}",
        f"Pokéstops: {d.get('pokestops', 0)}",
        f"Transferidos: {d.get('transferidos', 0)}",
    ]
    if d.get("melhor_iv") is not None:
        linhas.append(f"Melhor IV: {float(d['melhor_iv']):.1f}%")
    if horas > 0:
        linhas.append(f"Tempo rodando: {int(horas)}h{int(horas % 1 * 60):02d} "
                      f"({d.get('capturas', 0) / horas:.0f} capturas por hora)")
    return "\n".join(linhas)


def avisar(cfg, titulo: str, texto: str = "") -> None:
    """Dispara o aviso em segundo plano; falhas só vão para o log."""
    mensagem = f"[PokemonGO-BOT] {titulo}" + (f"\n{texto}" if texto else "")

    def _enviar():
        if cfg.get("notificacoes.som", True):
            try:
                import winsound
                for _ in range(3):
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:  # noqa: BLE001
                pass
        token = cfg.get("notificacoes.telegram_token") or ""
        chat = cfg.get("notificacoes.telegram_chat_id") or ""
        if token and chat:
            try:
                _post(f"https://api.telegram.org/bot{token}/sendMessage", {"chat_id": chat, "text": mensagem}, False)
            except Exception as e:  # noqa: BLE001
                log.warning("Telegram falhou: %s", type(e).__name__)
        elif token and not chat:
            log.warning("Telegram: falta notificacoes.telegram_chat_id no config.json")
        hook = cfg.get("notificacoes.discord_webhook") or ""
        if hook:
            try:
                _post(hook, {"content": mensagem}, True)
            except Exception as e:  # noqa: BLE001
                log.warning("Discord falhou: %s", type(e).__name__)

    threading.Thread(target=_enviar, daemon=True, name="aviso").start()
