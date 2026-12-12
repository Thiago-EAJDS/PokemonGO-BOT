"""Histórico em SQLite (dados/historico.sqlite).

Cada evento é gravado na hora (commit imediato, modo WAL), então os
contadores do dia sobrevivem a fechamento do programa, queda de energia e
reinício do PC.
"""
from __future__ import annotations

import csv
import datetime as dt
import sqlite3
import threading
from pathlib import Path

from . import caminhos

CONTADORES = (
    "capturas", "encontros", "fugas", "fugas_filtro", "shinies", "pokestops", "transferidos",
    "ovos_chocados", "presentes_abertos", "presentes_enviados", "itens_descartados", "alimentacoes",
)

_ESQUEMA = f"""
CREATE TABLE IF NOT EXISTS dias (
    data TEXT PRIMARY KEY,
    {", ".join(f"{c} INTEGER NOT NULL DEFAULT 0" for c in CONTADORES)},
    melhor_iv REAL,
    pokebolas INTEGER,
    segundos_rodando REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS capturas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, data TEXT NOT NULL,
    especie TEXT, iv REAL, ataque INTEGER, defesa INTEGER, ps INTEGER,
    shiny INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS transferencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, data TEXT NOT NULL,
    especie TEXT, pc INTEGER, iv TEXT, motivo TEXT
);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, data TEXT NOT NULL, tipo TEXT NOT NULL, detalhe TEXT
);
CREATE TABLE IF NOT EXISTS estado (
    chave TEXT PRIMARY KEY, valor TEXT
);
CREATE INDEX IF NOT EXISTS idx_capturas_data ON capturas(data);
"""


class Banco:
    def __init__(self, arquivo: Path | str | None = None, hora_virada: int = 0,
                 relogio=None):
        self.arquivo = str(arquivo or caminhos.ARQ_BANCO)
        if self.arquivo != ":memory:":
            Path(self.arquivo).parent.mkdir(parents=True, exist_ok=True)
        self.hora_virada = int(hora_virada)
        self._agora = relogio or dt.datetime.now
        self._trava = threading.RLock()
        self._con = sqlite3.connect(self.arquivo, check_same_thread=False, timeout=30)
        self._con.row_factory = sqlite3.Row
        if self.arquivo != ":memory:":
            self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(_ESQUEMA)
        self._con.commit()

    # ---------------------------------------------------------- datas
    def hoje(self) -> str:
        agora = self._agora() - dt.timedelta(hours=self.hora_virada)
        return agora.date().isoformat()

    def _ts(self) -> str:
        return self._agora().isoformat(timespec="seconds")

    def _garantir_dia(self, data: str) -> None:
        self._con.execute("INSERT OR IGNORE INTO dias(data) VALUES (?)", (data,))

    # ---------------------------------------------------------- contadores
    def incrementar(self, campo: str, n: int = 1) -> int:
        if campo not in CONTADORES:
            raise ValueError(campo)
        with self._trava:
            d = self.hoje()
            self._garantir_dia(d)
            self._con.execute(f"UPDATE dias SET {campo} = {campo} + ? WHERE data = ?", (n, d))
            self._con.commit()
            return int(self._con.execute(f"SELECT {campo} FROM dias WHERE data=?", (d,)).fetchone()[0])

    def definir_pokebolas(self, qtd: int) -> None:
        with self._trava:
            d = self.hoje()
            self._garantir_dia(d)
            self._con.execute("UPDATE dias SET pokebolas=? WHERE data=?", (int(qtd), d))
            self._con.commit()

    def somar_tempo(self, segundos: float) -> None:
        with self._trava:
            d = self.hoje()
            self._garantir_dia(d)
            self._con.execute("UPDATE dias SET segundos_rodando = segundos_rodando + ? WHERE data=?",
                              (float(segundos), d))
            self._con.commit()

    def dia(self, data: str | None = None) -> dict:
        with self._trava:
            d = data or self.hoje()
            self._garantir_dia(d)
            self._con.commit()
            return dict(self._con.execute("SELECT * FROM dias WHERE data=?", (d,)).fetchone())

    def historico(self, limite: int = 365) -> list[dict]:
        with self._trava:
            linhas = self._con.execute("SELECT * FROM dias ORDER BY data DESC LIMIT ?", (limite,)).fetchall()
            return [dict(l) for l in linhas]

    # ---------------------------------------------------------- registros
    def registrar_captura(self, especie: str = "", iv=None, shiny: bool = False) -> None:
        with self._trava:
            d = self.hoje()
            self._garantir_dia(d)
            porc = getattr(iv, "porcentagem", None)
            self._con.execute(
                "INSERT INTO capturas(ts, data, especie, iv, ataque, defesa, ps, shiny) VALUES (?,?,?,?,?,?,?,?)",
                (self._ts(), d, especie or None, porc, getattr(iv, "ataque", None),
                 getattr(iv, "defesa", None), getattr(iv, "ps", None), int(bool(shiny))))
            self._con.execute(f"UPDATE dias SET capturas = capturas + 1{', shinies = shinies + 1' if shiny else ''}"
                              " WHERE data=?", (d,))
            if porc is not None:
                self._con.execute("UPDATE dias SET melhor_iv = MAX(COALESCE(melhor_iv, 0), ?) WHERE data=?",
                                  (porc, d))
            self._con.commit()

    def capturas_ultima_hora(self) -> int:
        desde = (self._agora() - dt.timedelta(hours=1)).isoformat(timespec="seconds")
        with self._trava:
            return int(self._con.execute("SELECT COUNT(*) FROM capturas WHERE ts >= ?", (desde,)).fetchone()[0])

    def registrar_transferencia(self, especie: str, pc, iv, motivo: str) -> None:
        with self._trava:
            d = self.hoje()
            self._garantir_dia(d)
            self._con.execute("INSERT INTO transferencias(ts, data, especie, pc, iv, motivo) VALUES (?,?,?,?,?,?)",
                              (self._ts(), d, especie, pc, str(iv) if iv else None, motivo))
            self._con.execute("UPDATE dias SET transferidos = transferidos + 1 WHERE data=?", (d,))
            self._con.commit()

    def evento(self, tipo: str, detalhe: str = "") -> None:
        with self._trava:
            self._con.execute("INSERT INTO eventos(ts, data, tipo, detalhe) VALUES (?,?,?,?)",
                              (self._ts(), self.hoje(), tipo, detalhe))
            self._con.commit()

    def shinies(self, limite: int = 500) -> list[dict]:
        with self._trava:
            return [dict(l) for l in self._con.execute(
                "SELECT ts, especie, iv FROM capturas WHERE shiny=1 ORDER BY ts DESC LIMIT ?", (limite,))]

    def iv100(self, limite: int = 500) -> list[dict]:
        with self._trava:
            return [dict(l) for l in self._con.execute(
                "SELECT ts, especie, iv, shiny FROM capturas WHERE iv >= 99.95 "
                "OR (ataque=15 AND defesa=15 AND ps=15) ORDER BY ts DESC LIMIT ?", (limite,))]

    # ---------------------------------------------------------- estado chave/valor
    def obter(self, chave: str, padrao: str | None = None) -> str | None:
        with self._trava:
            l = self._con.execute("SELECT valor FROM estado WHERE chave=?", (chave,)).fetchone()
            return l[0] if l else padrao

    def guardar(self, chave: str, valor) -> None:
        with self._trava:
            self._con.execute("INSERT INTO estado(chave, valor) VALUES (?, ?) "
                              "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (chave, str(valor)))
            self._con.commit()

    # ---------------------------------------------------------- exportação
    def exportar_csv(self, pasta: Path | str) -> list[Path]:
        pasta = Path(pasta)
        pasta.mkdir(parents=True, exist_ok=True)
        saidas = []
        with self._trava:
            for tabela in ("dias", "capturas", "transferencias", "eventos"):
                cur = self._con.execute(f"SELECT * FROM {tabela} ORDER BY 1")
                arq = pasta / f"pogo_{tabela}.csv"
                with arq.open("w", newline="", encoding="utf-8-sig") as f:
                    w = csv.writer(f, delimiter=";")
                    w.writerow([c[0] for c in cur.description])
                    w.writerows(cur.fetchall())
                saidas.append(arq)
        return saidas

    def fechar(self) -> None:
        with self._trava:
            self._con.close()
