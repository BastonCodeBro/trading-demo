"""Broker DEMO: conti virtuali salvati in SQLite. Nessun ordine reale viene mai inviato a nessuno.

Posizioni:
  direzione  1 = long (guadagna se il prezzo sale), -1 = short (guadagna se il prezzo scende)
  margine    soldi del conto bloccati nella posizione (per lo short fanno da garanzia)
  prezzo_medio  prezzo di carico già comprensivo della commissione di apertura
  valore = margine + direzione * quantita * (prezzo_attuale - prezzo_medio)
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_SISTEMA = """
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, livello TEXT, messaggio TEXT);
CREATE TABLE IF NOT EXISTS meta (chiave TEXT PRIMARY KEY, valore TEXT);
"""

SCHEMA_CONTO = SCHEMA_SISTEMA + """
CREATE TABLE IF NOT EXISTS conto (
    id INTEGER PRIMARY KEY CHECK (id = 1), cash REAL NOT NULL,
    capitale_iniziale REAL NOT NULL, creato TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS posizioni (
    simbolo TEXT PRIMARY KEY, mercato TEXT, direzione INTEGER, quantita REAL, prezzo_medio REAL,
    prezzo_ingresso REAL, margine REAL, aperta_il TEXT, ultimo_prezzo REAL, stop_loss REAL, take_profit REAL);
CREATE TABLE IF NOT EXISTS operazioni (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, simbolo TEXT, mercato TEXT, azione TEXT,
    quantita REAL, prezzo REAL, commissione REAL, pnl REAL, motivo TEXT);
CREATE TABLE IF NOT EXISTS equity (ts TEXT, valore REAL, cash REAL);
CREATE TABLE IF NOT EXISTS ordini (
    id TEXT PRIMARY KEY, ts TEXT, simbolo TEXT, azione TEXT, importo REAL, esito TEXT);
CREATE TABLE IF NOT EXISTS stato (
    simbolo TEXT PRIMARY KEY, mercato TEXT, segnale INTEGER, prezzo REAL,
    blocco INTEGER, aperto INTEGER, aggiornato TEXT, nota TEXT, punteggio REAL);
"""

SCHEMA_NOTIZIE = """
CREATE TABLE IF NOT EXISTS sentiment (
    simbolo TEXT PRIMARY KEY, mercato TEXT, ts TEXT, punteggio REAL, notizie REAL, social REAL,
    n_notizie INTEGER, n_social INTEGER, social_rialzo INTEGER, social_ribasso INTEGER);
CREATE TABLE IF NOT EXISTS notizie (
    simbolo TEXT, titolo TEXT, fonte TEXT, link TEXT, pubblicata TEXT, punteggio REAL,
    PRIMARY KEY (simbolo, titolo));
"""

NOME_DIREZIONE = {1: "LONG", -1: "SHORT"}


def ora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def valore_posizione(p: dict) -> float:
    return p["margine"] + p["direzione"] * p["quantita"] * (p["ultimo_prezzo"] - p["prezzo_medio"])


class Sistema:
    """Database con registro, impostazioni condivise (es. stato del bot), notizie e sentiment."""

    schema = SCHEMA_SISTEMA + SCHEMA_NOTIZIE

    def __init__(self, db_path: Path, nome: str = ""):
        self.db_path, self.nome = Path(db_path), nome
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as c:
            c.executescript(self.schema)

    @contextmanager
    def _db(self):
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def log(self, messaggio: str, livello: str = "INFO") -> None:
        prefisso = f"[{self.nome}] " if self.nome else ""
        riga = f"[{ora()}] {livello} {prefisso}{messaggio}"
        try:
            print(riga, flush=True)
        except (UnicodeEncodeError, OSError):  # console di Windows senza emoji: scriviamo senza
            try:
                print(riga.encode("ascii", "replace").decode(), flush=True)
            except OSError:
                pass
        with self._db() as c:
            c.execute("INSERT INTO log (ts, livello, messaggio) VALUES (?,?,?)", (ora(), livello, messaggio))

    def manutenzione(self, max_log: int = 3000) -> None:
        """Tiene il database piccolo: cancella i log vecchi e riporta tutto nel file .db."""
        with self._db() as c:
            c.execute("DELETE FROM log WHERE id <= (SELECT MAX(id) FROM log) - ?", (max_log,))
            if c.execute("SELECT 1 FROM sqlite_master WHERE name = 'notizie'").fetchone():
                c.execute("DELETE FROM notizie WHERE pubblicata < datetime('now', '-3 days')")
        c = sqlite3.connect(self.db_path, timeout=30)
        try:
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            c.close()

    def logs(self, limite: int = 200) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM log ORDER BY id DESC LIMIT ?", (limite,))]

    def get_meta(self, chiave: str, default=None):
        with self._db() as c:
            r = c.execute("SELECT valore FROM meta WHERE chiave = ?", (chiave,)).fetchone()
            return r[0] if r else default

    def set_meta(self, chiave: str, valore) -> None:
        with self._db() as c:
            c.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (chiave, str(valore)))

    # ------------------------------------------------------------------ notizie e sentiment
    def salva_sentiment(self, a: dict) -> None:
        with self._db() as c:
            c.execute("INSERT OR REPLACE INTO sentiment VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (a["simbolo"], a["mercato"], ora(), a["punteggio"], a["notizie"], a["social"],
                       a["n_notizie"], a["n_social"], a["social_rialzo"], a["social_ribasso"]))
            c.executemany("INSERT OR REPLACE INTO notizie VALUES (?,?,?,?,?,?)",
                          [(a["simbolo"], n["titolo"], n["fonte"], n["link"],
                            n["ts"].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), n["punteggio"])
                           for n in a["titoli"][:15]])

    def sentimenti(self) -> dict[str, dict]:
        with self._db() as c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'sentiment'").fetchone():
                return {}
            return {r["simbolo"]: dict(r) for r in c.execute("SELECT * FROM sentiment")}

    def ultime_notizie(self, limite: int = 200, simbolo: str | None = None) -> list[dict]:
        with self._db() as c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'notizie'").fetchone():
                return []
            if simbolo:
                q = c.execute("SELECT * FROM notizie WHERE simbolo = ? ORDER BY pubblicata DESC LIMIT ?",
                              (simbolo, limite))
            else:
                q = c.execute("SELECT * FROM notizie ORDER BY pubblicata DESC LIMIT ?", (limite,))
            return [dict(r) for r in q]


class Broker(Sistema):
    """Un portafoglio demo."""

    schema = SCHEMA_CONTO

    def __init__(self, db_path: Path, capitale_iniziale: float = 10000.0, nome: str = ""):
        super().__init__(db_path, nome)
        with self._db() as c:
            if "punteggio" not in {r[1] for r in c.execute("PRAGMA table_info(stato)")}:
                c.execute("ALTER TABLE stato ADD COLUMN punteggio REAL")  # database creati prima degli agenti
            if c.execute("SELECT COUNT(*) FROM conto").fetchone()[0] == 0:
                c.execute("INSERT INTO conto VALUES (1, ?, ?, ?)", (capitale_iniziale, capitale_iniziale, ora()))

    # ------------------------------------------------------------------ conto
    def conto(self) -> dict:
        with self._db() as c:
            return dict(c.execute("SELECT * FROM conto").fetchone())

    def cash(self) -> float:
        return self.conto()["cash"]

    def posizioni(self) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM posizioni ORDER BY simbolo")]

    def posizione(self, simbolo: str) -> dict | None:
        with self._db() as c:
            r = c.execute("SELECT * FROM posizioni WHERE simbolo = ?", (simbolo,)).fetchone()
            return dict(r) if r else None

    def equity(self) -> float:
        return self.cash() + sum(valore_posizione(p) for p in self.posizioni())

    def aggiorna_stop(self, simbolo: str, stop_loss: float) -> None:
        """Sposta lo stop loss (stop mobile che segue il prezzo)."""
        with self._db() as c:
            c.execute("UPDATE posizioni SET stop_loss = ? WHERE simbolo = ?", (stop_loss, simbolo))

    def aggiorna_prezzi(self, prezzi: dict[str, float]) -> None:
        with self._db() as c:
            c.executemany("UPDATE posizioni SET ultimo_prezzo = ? WHERE simbolo = ?",
                          [(p, s) for s, p in prezzi.items()])

    # ------------------------------------------------------------------ ordini (finti)
    def apri(self, simbolo, mercato, direzione, importo, prezzo, commissione_pct=0.1, slippage_pct=0.05,
             stop_loss_pct=0.0, take_profit_pct=0.0, motivo="manuale") -> dict:
        """Apre (o aumenta) una posizione long (direzione=1) o short (direzione=-1) usando `importo` dollari."""
        if direzione not in (1, -1) or prezzo <= 0:
            raise ValueError("Ordine non valido")
        esistente = self.posizione(simbolo)
        if esistente and esistente["direzione"] != direzione:
            self.chiudi(simbolo, prezzo, commissione_pct, slippage_pct, "inversione di posizione")
        with self._db() as c:
            cash = c.execute("SELECT cash FROM conto").fetchone()[0]
            importo = min(float(importo), cash)
            if importo < 1:
                raise ValueError("Liquidità insufficiente")
            tasso = commissione_pct / 100
            p_eff = prezzo * (1 + direzione * slippage_pct / 100)  # lo slippage è sempre a nostro sfavore
            qta = importo / (p_eff * (1 + tasso))
            comm = qta * p_eff * tasso
            pm = p_eff * (1 + direzione * tasso)

            pos = c.execute("SELECT * FROM posizioni WHERE simbolo = ?", (simbolo,)).fetchone()
            if pos:
                q_tot = pos["quantita"] + qta
                pm = (pos["quantita"] * pos["prezzo_medio"] + qta * pm) / q_tot
                ingresso = (pos["quantita"] * pos["prezzo_ingresso"] + qta * p_eff) / q_tot
                margine = pos["margine"] + importo
            else:
                q_tot, ingresso, margine = qta, p_eff, importo
            sl = ingresso * (1 - direzione * stop_loss_pct / 100) if stop_loss_pct > 0 else None
            tp = ingresso * (1 + direzione * take_profit_pct / 100) if take_profit_pct > 0 else None
            c.execute("INSERT OR REPLACE INTO posizioni VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (simbolo, mercato, direzione, q_tot, pm, ingresso, margine,
                       pos["aperta_il"] if pos else ora(), prezzo, sl, tp))
            c.execute("UPDATE conto SET cash = cash - ?", (importo,))
            azione = f"APRI {NOME_DIREZIONE[direzione]}"
            c.execute("INSERT INTO operazioni (ts, simbolo, mercato, azione, quantita, prezzo, commissione, pnl, motivo) "
                      "VALUES (?,?,?,?,?,?,?,?,?)", (ora(), simbolo, mercato, azione, qta, p_eff, comm, None, motivo))
        self.log(f"{azione} {simbolo}: {qta:.6g} @ {p_eff:,.4f} ({importo:,.2f} $) - {motivo}")
        return {"quantita": qta, "prezzo": p_eff, "importo": importo}

    def chiudi(self, simbolo, prezzo, commissione_pct=0.1, slippage_pct=0.05, motivo="manuale") -> dict:
        with self._db() as c:
            pos = c.execute("SELECT * FROM posizioni WHERE simbolo = ?", (simbolo,)).fetchone()
            if not pos:
                raise ValueError(f"Nessuna posizione aperta su {simbolo}")
            d, q = pos["direzione"], pos["quantita"]
            p_eff = prezzo * (1 - d * slippage_pct / 100)
            comm = q * p_eff * commissione_pct / 100
            pnl = d * q * (p_eff - pos["prezzo_medio"]) - comm
            rientro = max(pos["margine"] + pnl, 0.0)  # non si può perdere più del margine
            pnl = rientro - pos["margine"]
            c.execute("DELETE FROM posizioni WHERE simbolo = ?", (simbolo,))
            c.execute("UPDATE conto SET cash = cash + ?", (rientro,))
            azione = f"CHIUDI {NOME_DIREZIONE[d]}"
            c.execute("INSERT INTO operazioni (ts, simbolo, mercato, azione, quantita, prezzo, commissione, pnl, motivo) "
                      "VALUES (?,?,?,?,?,?,?,?,?)", (ora(), simbolo, pos["mercato"], azione, q, p_eff, comm, pnl, motivo))
        self.log(f"{azione} {simbolo}: {q:.6g} @ {p_eff:,.4f} -> P&L {pnl:+,.2f} $ - {motivo}")
        return {"quantita": q, "prezzo": p_eff, "pnl": pnl}

    # ------------------------------------------------------------------ storico
    def operazioni(self, limite: int = 500) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM operazioni ORDER BY id DESC LIMIT ?", (limite,))]

    def chiusure(self) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM operazioni WHERE pnl IS NOT NULL ORDER BY id")]

    def registra_equity(self) -> None:
        val, cash = self.equity(), self.cash()
        with self._db() as c:
            c.execute("INSERT INTO equity VALUES (?,?,?)", (ora(), val, cash))

    def storico_equity(self) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM equity ORDER BY ts")]

    # ------------------------------------------------------------------ ordini arrivati dal sito
    def id_ordini(self) -> set[str]:
        with self._db() as c:
            return {r[0] for r in c.execute("SELECT id FROM ordini")}

    def registra_ordine(self, id_ordine, simbolo, azione, importo, esito) -> None:
        with self._db() as c:
            c.execute("INSERT OR REPLACE INTO ordini VALUES (?,?,?,?,?,?)",
                      (id_ordine, ora(), simbolo, azione, importo, esito))

    def ordini(self, limite: int = 50) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM ordini ORDER BY id DESC LIMIT ?", (limite,))]

    # ------------------------------------------------------------------ segnali osservati dal bot
    def stati(self) -> dict[str, dict]:
        with self._db() as c:
            return {r["simbolo"]: dict(r) for r in c.execute("SELECT * FROM stato")}

    def salva_stati(self, righe: list[tuple]) -> None:
        """righe: (simbolo, mercato, segnale, prezzo, blocco, aperto, nota[, punteggio])"""
        t = ora()
        with self._db() as c:
            c.executemany("INSERT OR REPLACE INTO stato VALUES (?,?,?,?,?,?,?,?,?)",
                          [(r[0], r[1], int(r[2]), r[3], int(r[4]), int(r[5]), t, r[6], r[7] if len(r) > 7 else None)
                           for r in righe])

    # ------------------------------------------------------------------ reset
    def reset(self, capitale: float) -> None:
        with self._db() as c:
            for t in ("posizioni", "operazioni", "equity", "stato", "log", "ordini"):
                c.execute(f"DELETE FROM {t}")
            c.execute("UPDATE conto SET cash = ?, capitale_iniziale = ?, creato = ?", (capitale, capitale, ora()))
        self.log(f"Portafoglio azzerato con {capitale:,.2f} $")
