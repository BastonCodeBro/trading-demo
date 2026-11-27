"""Bot di trading automatico DEMO con più portafogli in gara.

Ad ogni ciclo:
  1. scarica le candele di tutti i mercati attivi (una sola volta per tutti i portafogli)
  2. per ogni portafoglio calcola il segnale della sua strategia: long, short o fuori
  3. gestisce stop loss / take profit
  4. apre, chiude o gira le posizioni sul conto virtuale del portafoglio

Uso:
    python bot.py              # gira all'infinito
    python bot.py --una-volta  # esegue un solo ciclo (utile per provare)
"""
import argparse
import json
import os
import time
from datetime import datetime, timezone

import numpy as np

from trading.broker import Broker, Sistema, valore_posizione
from trading.config import BASE, SISTEMA_DB, carica_config, db_portafoglio
from trading.dati import mercato_aperto, scarica_candele, scarica_molti
from trading.strategie import STRATEGIE, calcola_segnale, parametri_completi
from trading.universo import universo_attivo

CANDELE = 700  # storico usato per i segnali (l'agente IA ne ha bisogno di parecchio)
SEGNALE_FRESCO = 3  # si entra solo su segnali nati da al massimo 3 candele: niente treni già partiti
CARTELLA_ORDINI = BASE / "ordini"  # ordini manuali inviati dal sito


def apri_portafogli(cfg: dict) -> dict[str, tuple[dict, Broker]]:
    return {p["id"]: (p, Broker(db_portafoglio(p["id"]), p["capitale"], nome=p["nome"]))
            for p in cfg["portafogli"]}


def esegui_ordini(sistema: Sistema, cfg: dict, pid: str, broker: Broker, prezzi: dict, aperti: dict) -> None:
    """Esegue gli ordini manuali arrivati dal sito (file JSON nella cartella ordini/, ramo "ordini" su GitHub)."""
    if not CARTELLA_ORDINI.exists():
        return
    fatti = broker.id_ordini()
    creato = datetime.fromisoformat(broker.conto()["creato"])
    adesso = datetime.now(timezone.utc)
    for f in sorted(CARTELLA_ORDINI.glob("*.json")):
        if f.stem in fatti:
            continue
        try:
            o = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if o.get("portafoglio") != pid:
            continue
        simbolo, mercato = str(o.get("simbolo", "")), str(o.get("mercato", ""))
        azione, importo = o.get("azione"), float(o.get("importo") or 0)
        try:
            inviato = datetime.fromisoformat(o["ts"])
            if inviato < creato:
                continue  # ordine di prima di un azzeramento del portafoglio
            if (adesso - inviato).total_seconds() > 3600:
                raise ValueError("scaduto: è rimasto in attesa più di un'ora")
            if azione not in ("long", "short", "chiudi") or not simbolo or not 0 <= importo <= 1e7:
                raise ValueError("ordine non valido")
            if simbolo in prezzi:
                prezzo, aperto = prezzi[simbolo], aperti[simbolo]
            else:
                df = scarica_candele(simbolo, mercato, cfg["intervallo"], 5)
                prezzo, aperto = float(df.close.iloc[-1]), mercato_aperto(df, cfg["intervallo"], mercato)
            if not aperto:
                raise ValueError("il mercato è chiuso")
            comm, slip = cfg["commissione_pct"], cfg["slippage_pct"]
            if azione == "chiudi":
                r = broker.chiudi(simbolo, prezzo, comm, slip, "ordine dal sito")
                esito = f"✅ chiuso a {r['prezzo']:,.4f}, P&L {r['pnl']:+,.2f} $"
            else:
                verso = 1 if azione == "long" else -1
                r = broker.apri(simbolo, mercato, verso, importo, prezzo, comm, slip,
                                cfg["stop_loss_pct"], cfg["take_profit_pct"], "ordine dal sito")
                esito = f"✅ eseguito a {r['prezzo']:,.4f} ({r['importo']:,.2f} $)"
        except Exception as e:
            esito = f"❌ rifiutato: {e}"
        broker.registra_ordine(f.stem, simbolo, azione, importo, esito)
        sistema.log(f"Ordine dal sito {azione} {simbolo}: {esito}")


def ciclo(sistema: Sistema, cfg: dict) -> None:
    intervallo = cfg["intervallo"]
    portafogli = apri_portafogli(cfg)

    # 1. mercati da scaricare: quelli attivi + quelli in cui qualche portafoglio ha una posizione aperta
    voci = {v["simbolo"]: v["mercato"] for v in universo_attivo(cfg)}
    for _, broker in portafogli.values():
        for p in broker.posizioni():
            voci.setdefault(p["simbolo"], p["mercato"])
    t0 = time.time()
    dati, errori = scarica_molti(list(voci.items()), intervallo, CANDELE)
    sistema.set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())
    sistema.log(f"Scaricati {len(dati)} mercati in {time.time() - t0:.0f}s"
                + (f" ({len(errori)} non disponibili: {', '.join(list(errori)[:8])}…)" if errori else ""))

    prezzi = {s: float(df.close.iloc[-1]) for s, df in dati.items()}
    aperti = {s: mercato_aperto(df, intervallo, voci[s]) for s, df in dati.items()}
    segnali: dict[tuple[str, str], tuple[int, int]] = {}

    def segnale(strategia: str, simbolo: str) -> tuple[int, int]:
        """(segnale attuale, da quante candele il segnale è questo)"""
        chiave = (strategia, simbolo)
        if chiave not in segnali:
            params = parametri_completi(strategia, cfg.get("parametri_strategie", {}).get(strategia))
            chiuse = dati[simbolo].iloc[:-1]  # l'ultima candela è ancora in formazione
            try:
                serie = calcola_segnale(chiuse, strategia, params)[0].to_numpy()
                diversi = np.flatnonzero(serie != serie[-1])
                eta = len(serie) - 1 - diversi[-1] if len(diversi) else len(serie)
                segnali[chiave] = (int(serie[-1]), int(eta))
            except Exception as e:
                sistema.log(f"{simbolo}: errore nella strategia {strategia} ({e})", "ERRORE")
                segnali[chiave] = (0, 0)
        return segnali[chiave]

    comm, slip = cfg["commissione_pct"], cfg["slippage_pct"]
    sl_pct, tp_pct = cfg["stop_loss_pct"], cfg["take_profit_pct"]

    for pid, (pcfg, broker) in portafogli.items():
        if pcfg["strategia"] == "manuale":
            esegui_ordini(sistema, cfg, pid, broker, prezzi, aperti)
        broker.aggiorna_prezzi({s: prezzi[s] for s in (p["simbolo"] for p in broker.posizioni()) if s in prezzi})
        strategia = pcfg["strategia"]
        if not pcfg.get("attivo", True) or strategia not in STRATEGIE:  # "manuale" o disattivato
            broker.registra_equity()
            continue

        stati_prec = broker.stati()
        posizioni = {p["simbolo"]: p for p in broker.posizioni()}
        equity_iniziale = broker.equity()
        righe, candidati = {}, []

        # fase 1: uscite (stop, take, segnali opposti) e raccolta dei nuovi segnali
        for simbolo, mercato in voci.items():
            if simbolo not in dati or len(dati[simbolo]) < 60:
                continue
            prezzo = prezzi[simbolo]
            voglio, eta = segnale(strategia, simbolo)
            if not pcfg.get("short", True):
                voglio = max(voglio, 0)
            blocco = stati_prec.get(simbolo, {}).get("blocco", 0) or 0
            if voglio != blocco:
                blocco = 0  # dopo uno stop si rientra nello stesso verso solo con un nuovo segnale
            nota = ""
            pos = posizioni.get(simbolo)

            if not aperti[simbolo]:
                nota = "mercato chiuso"
            else:
                if pos:
                    d = pos["direzione"]
                    if pos["stop_loss"] and d * (prezzo - pos["stop_loss"]) <= 0:
                        broker.chiudi(simbolo, prezzo, comm, slip, "stop loss")
                        blocco, pos = d, None
                    elif pos["take_profit"] and d * (prezzo - pos["take_profit"]) >= 0:
                        broker.chiudi(simbolo, prezzo, comm, slip, "take profit")
                        blocco, pos = d, None
                    elif valore_posizione({**pos, "ultimo_prezzo": prezzo}) <= 0:
                        broker.chiudi(simbolo, prezzo, comm, slip, "liquidazione")
                        pos = None
                    elif voglio != d:
                        broker.chiudi(simbolo, prezzo, comm, slip, "segnale di uscita")
                        pos = None
                if pos is None and voglio != 0:
                    if voglio == blocco:
                        nota = "attende un nuovo segnale dopo stop/take"
                    elif eta > SEGNALE_FRESCO:
                        nota = f"segnale vecchio di {eta} candele: attende il prossimo"
                    else:
                        candidati.append((eta, simbolo, mercato, voglio, prezzo))
            righe[simbolo] = [simbolo, mercato, voglio, prezzo, blocco, aperti[simbolo], nota]

        # fase 2: nuove entrate, prima i segnali più freschi
        for eta, simbolo, mercato, voglio, prezzo in sorted(candidati):
            importo = min(equity_iniziale * cfg["allocazione_pct"] / 100, broker.cash())
            if importo >= 10:
                broker.apri(simbolo, mercato, voglio, importo, prezzo, comm, slip, sl_pct, tp_pct,
                            f"segnale di entrata (nato {eta + 1} candele fa)")
            else:
                righe[simbolo][6] = "liquidità esaurita"

        broker.salva_stati([tuple(r) for r in righe.values()])
        broker.registra_equity()
        sistema.set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())

    riepilogo = ", ".join(f"{p['nome']} {b.equity():,.0f}$" for p, b in portafogli.values())
    sistema.log(f"Ciclo completato. {riepilogo}")
    sistema.set_meta("ultimo_ciclo", datetime.now(timezone.utc).isoformat())
    for _, b in portafogli.values():
        b.manutenzione()
    sistema.manutenzione()


def main() -> None:
    ap = argparse.ArgumentParser(description="Bot di trading DEMO (soldi finti)")
    ap.add_argument("--una-volta", action="store_true", help="esegue un solo ciclo e termina")
    args = ap.parse_args()

    sistema = Sistema(SISTEMA_DB, nome="bot")
    sistema.set_meta("bot_pid", os.getpid())
    sistema.set_meta("bot_stop", 0)
    cfg = carica_config()
    dove = "nel cloud (GitHub Actions)" if os.environ.get("GITHUB_ACTIONS") else "sul PC"
    sistema.log(f"Bot avviato {dove}: {len(cfg['portafogli'])} portafogli, candele {cfg['intervallo']} - MODALITÀ DEMO")

    try:
        while True:
            sistema.set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())
            cfg = carica_config()  # rilegge la config: le modifiche dalla dashboard valgono subito
            try:
                ciclo(sistema, cfg)
            except Exception as e:
                sistema.log(f"Errore nel ciclo: {e!r}", "ERRORE")
            if args.una_volta:
                break
            # attesa a piccoli passi, così il bot risponde subito al pulsante "Ferma"
            fine = time.time() + cfg["ciclo_secondi"]
            while time.time() < fine:
                if sistema.get_meta("bot_stop") == "1":
                    raise KeyboardInterrupt
                sistema.set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())
                time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        sistema.set_meta("bot_heartbeat", "")
        sistema.log("Bot fermato")


if __name__ == "__main__":
    main()
