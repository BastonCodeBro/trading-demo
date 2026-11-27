"""Bot di trading automatico DEMO con più portafogli in gara.

Ad ogni ciclo:
  1. scarica le candele di tutti i mercati attivi (una sola volta per tutti i portafogli)
  2. analizza ogni mercato (trend su tre orizzonti, momentum, volumi, volatilità...) e lo confronta con tutti
     gli altri: forza relativa, umore della sua categoria e dei mercati mondiali
  3. legge notizie e social dei mercati più interessanti
  4. ogni agente (Leonardo, Giulia, Marco, Sofia, Alessandro) dà un punteggio a ogni mercato col suo stile;
     Sofia guarda anche cosa fanno gli altri portafogli
  5. il gestore del rischio chiude, apre e dimensiona le posizioni, e sposta gli stop che seguono il prezzo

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

import pandas as pd

from trading.agenti import PERSONE, consenso, contesto, decidi, previsione_ia, punteggio
from trading.broker import Broker, Sistema, valore_posizione
from trading.fattori import calcola_fattori
from trading.config import BASE, DATI_DIR, SISTEMA_DB, carica_config, db_portafoglio
from trading.dati import mercato_aperto, scarica_candele, scarica_molti
from trading.notizie import analizza_molti, paura_avidita_crypto
from trading.strategie import STRATEGIE, calcola_segnale, parametri_completi
from trading.universo import universo_attivo
from trading.utenti import carica_giocatori_locali, come_portafoglio

CANDELE = 700  # storico usato per i segnali (l'agente IA ne ha bisogno di parecchio)
SEGNALE_FRESCO = 3  # si entra solo su segnali nati da al massimo 3 candele: niente treni già partiti
CARTELLA_ORDINI = BASE / "ordini"  # ordini manuali inviati dal sito
CARTELLA_GIOCATORI = BASE / "giocatori"  # profili dei giocatori registrati dal sito
MAX_NOTIZIE_PER_GIRO = 80  # mercati di cui leggere notizie e social in un giro
CANDIDATI_NOTIZIE = 15  # per ogni agente si leggono le notizie dei suoi 15 mercati più promettenti
ORDINE_AGENTI = ["leonardo", "giulia", "marco", "alessandro", "sofia"]  # Sofia per ultima: guarda gli altri
NOTIZIE_PREDEFINITE = {
    "attive": True,          # i bot tengono conto di notizie e social
    "soglia_entrata": 0.15,  # non compra se le notizie sono sotto -0,15 (e non va short se sopra +0,15)
    "soglia_uscita": 0.45,   # chiude in anticipo se le notizie diventano molto contrarie
    "minuti_cache": 60,      # ogni quanto rileggere le notizie di un mercato
}


def apri_portafogli(cfg: dict) -> dict[str, tuple[dict, Broker]]:
    voci_pf = list(cfg["portafogli"])
    esistenti = {p["id"] for p in voci_pf}
    for g in carica_giocatori_locali(CARTELLA_GIOCATORI, solo_pubblici=True):
        if g["id"] not in esistenti:
            voci_pf.append(come_portafoglio(g))
            esistenti.add(g["id"])
    return {p["id"]: (p, Broker(db_portafoglio(p["id"]), p["capitale"], nome=p["nome"])) for p in voci_pf}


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


def aggiorna_notizie(sistema, cfg_notizie, interessanti: set, voci: dict) -> None:
    """Analizza notizie e social dei mercati che contano in questo giro (risultati validi per un'ora)."""
    gia = sistema.sentimenti()
    adesso = datetime.now(timezone.utc)

    def minuti(s):
        return (adesso - datetime.fromisoformat(gia[s]["ts"])).total_seconds() / 60 if s in gia else 1e9

    da_fare = sorted((s for s in interessanti if minuti(s) > cfg_notizie["minuti_cache"]), key=minuti, reverse=True)
    da_fare = da_fare[:MAX_NOTIZIE_PER_GIRO]
    if da_fare:
        t0 = time.time()
        for a in analizza_molti([(s, voci[s]) for s in da_fare]):
            sistema.salva_sentiment(a)
        sistema.log(f"Notizie e social analizzati per {len(da_fare)} mercati in {time.time() - t0:.0f}s")
    fg = paura_avidita_crypto()
    if fg:
        sistema.set_meta("paura_avidita_crypto", f"{fg[0]}|{fg[1]}")


def analizza_mercati(sistema: Sistema, dati: dict, voci: dict, con_ia: bool) -> pd.DataFrame:
    """Una riga per mercato con tutti i fattori dell'ultima candela chiusa + il confronto con gli altri mercati."""
    t0 = time.time()
    ultimi, previsioni = {}, {}
    for s, df in dati.items():
        chiuse = df.iloc[:-1]  # l'ultima candela è ancora in formazione
        if len(chiuse) < 160:
            continue
        try:
            f = calcola_fattori(chiuse)
            riga = f.iloc[-1]
            if riga[["trend_breve", "trend_medio", "trend_lungo", "momentum", "atr_pct"]].isna().any():
                continue
            ultimi[s] = {k: (0.0 if pd.isna(x) else float(x)) for k, x in riga.items()}
            if con_ia:
                previsioni[s] = float(np.nan_to_num(previsione_ia(f, chiuse["close"]).iloc[-1]))
        except Exception as e:
            sistema.log(f"{s}: errore nell'analisi ({e})", "ERRORE")
    if not ultimi:
        return pd.DataFrame()
    tab = pd.DataFrame(ultimi).T
    ctx = pd.DataFrame(contesto(ultimi, voci)).T.astype(float)
    tab = tab.join(ctx)
    tab["previsione"] = pd.Series(previsioni).reindex(tab.index).fillna(0.0) if previsioni else 0.0
    umore = float(tab["umore_mondo"].iloc[0])
    sistema.set_meta("umore_mondo", f"{umore:.3f}")
    sistema.log(f"Analizzati {len(tab)} mercati in {time.time() - t0:.0f}s (umore dei mercati mondiali {umore:+.2f})")
    return tab


def valore_sentiment(a: dict | None) -> float:
    """Punteggio di notizie e social, ma solo se basato su abbastanza fonti."""
    if not a or (a["n_notizie"] or 0) + (a["n_social"] or 0) < 3:
        return 0.0
    return float(a["punteggio"])


def consenso_altri(portafogli: dict, punteggi: dict[str, pd.Series]) -> dict[str, float]:
    """Per Sofia: posizioni di tutti gli altri portafogli (anche il tuo) e punteggi degli altri agenti,
    pesati da quanto sta guadagnando ciascuno."""
    posizioni, rendimenti, sc = {}, {}, {}
    for pid, (pcfg, b) in portafogli.items():
        if pcfg["strategia"] == "sofia" or not pcfg.get("attivo", True):
            continue
        posizioni[pid] = {p["simbolo"]: p["direzione"] for p in b.posizioni()}
        iniziale = b.conto()["capitale_iniziale"]
        rendimenti[pid] = b.equity() / iniziale - 1 if iniziale else 0.0
        if pcfg["strategia"] in punteggi:
            sc[pid] = punteggi[pcfg["strategia"]].to_dict()
    return consenso(posizioni, sc, rendimenti)


def turno_agente(cfg, cfg_notizie, pcfg, broker, punteggi: pd.Series, tabella: pd.DataFrame, voci, prezzi, aperti,
                 sentimenti) -> None:
    """Un agente con nome decide su tutti i mercati insieme e il broker demo esegue."""
    persona = pcfg["strategia"]
    rischio = dict(PERSONE[persona]["rischio"])
    for k, v in cfg.get("parametri_strategie", {}).get(persona, {}).items():
        if k in rischio:
            rischio[k] = type(rischio[k])(v)
    comm, slip = cfg["commissione_pct"], cfg["slippage_pct"]

    righe = {}
    for s, sc in punteggi.items():
        n = valore_sentiment(sentimenti.get(s))
        righe[s] = {"punteggio": float(sc), "prezzo": prezzi[s], "atr_pct": float(tabella.at[s, "atr_pct"]),
                    "categoria": voci.get(s, "altro"), "aperto": bool(aperti.get(s)), "notizie": n if n else None}
    adesso = datetime.now(timezone.utc)
    posizioni = {}
    for p in broker.posizioni():
        prezzo = prezzi.get(p["simbolo"], p["ultimo_prezzo"])
        try:
            eta_ore = (adesso - datetime.fromisoformat(p["aperta_il"])).total_seconds() / 3600.0
        except Exception:
            eta_ore = 999.0
        posizioni[p["simbolo"]] = {**p, "valore": valore_posizione({**p, "ultimo_prezzo": prezzo}), "eta_ore": eta_ore}
    blocchi = {s: (st.get("blocco") or 0) for s, st in broker.stati().items()}
    soglie = (cfg_notizie["soglia_entrata"], cfg_notizie["soglia_uscita"]) if cfg_notizie["attive"] else (9, 9)
    costo_giro = 2.0 * (comm + slip) / 100.0

    scelte = decidi(rischio, broker.equity(), broker.cash(), posizioni, righe, blocchi, soglie,
                    pcfg.get("short", True), costo_giro=costo_giro)

    for s, motivo in scelte["chiudi"]:
        broker.chiudi(s, prezzi.get(s, posizioni[s]["ultimo_prezzo"]), comm, slip, motivo)
    for s, stop in scelte["stop"].items():
        broker.aggiorna_stop(s, stop)
    for s, verso, importo, sl_pct, tp_pct, motivo in scelte["apri"]:
        d = tabella.loc[s]
        perche = (f"{motivo} · trend {d['trend_medio']:+.2f}/{d['trend_lungo']:+.2f} · forza {d['forza_relativa']:+.2f}"
                  f" · umore mercati {d['regime']:+.2f}")
        if righe[s]["notizie"] is not None:
            perche += f" · notizie {righe[s]['notizie']:+.2f}"
        try:
            broker.apri(s, voci.get(s, "altro"), verso, importo, prezzi[s], comm, slip, sl_pct, tp_pct, perche)
        except ValueError as e:
            scelte["note"][s] = str(e)

    stato_righe = []
    for s, r in righe.items():
        sc = r["punteggio"]
        segnale = (1 if sc > 0 else -1) if abs(sc) >= rischio["soglia_entrata"] else 0
        nota = scelte["note"].get(s, "" if r["aperto"] else "mercato chiuso")
        stato_righe.append((s, r["categoria"], segnale, r["prezzo"], scelte["blocchi"].get(s, 0), r["aperto"],
                            nota, round(sc, 3)))
    broker.salva_stati(stato_righe)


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

    cfg_notizie = {**NOTIZIE_PREDEFINITE, **cfg.get("notizie", {})}
    sentimenti = sistema.sentimenti() if cfg_notizie["attive"] else {}

    # analisi di tutti i mercati per gli agenti con nome (una volta sola, condivisa)
    agenti = {pid: (pcfg, b) for pid, (pcfg, b) in portafogli.items()
              if pcfg["strategia"] in PERSONE and pcfg.get("attivo", True)}
    tabella = analizza_mercati(sistema, dati, voci, any(p["strategia"] == "alessandro" for p, _ in agenti.values())) \
        if agenti else pd.DataFrame()

    def punteggi_agenti(sent: dict) -> dict[str, pd.Series]:
        if tabella.empty:
            return {}
        tab = tabella.copy()
        tab["sentiment"] = [valore_sentiment(sent.get(s)) for s in tab.index]
        out = {}
        for persona in ORDINE_AGENTI:
            if persona == "sofia":
                tab["consenso"] = pd.Series(consenso_altri(portafogli, out)).reindex(tab.index).fillna(0.0)
            out[persona] = punteggio(persona, tab)
        return out

    # notizie e social: per i segnali appena nati, i mercati preferiti dagli agenti e le posizioni aperte
    if cfg_notizie["attive"]:
        interessanti = set()
        for pcfg, broker in portafogli.values():
            if pcfg["strategia"] in STRATEGIE and pcfg["strategia"] not in PERSONE and pcfg.get("attivo", True):
                for s in voci:
                    if s in dati and len(dati[s]) >= 60 and aperti[s]:
                        verso, eta = segnale(pcfg["strategia"], s)
                        if verso != 0 and eta <= SEGNALE_FRESCO:
                            interessanti.add(s)
            interessanti.update(p["simbolo"] for p in broker.posizioni() if aperti.get(p["simbolo"]))
        for persona, sc in punteggi_agenti(sentimenti).items():
            if any(p["strategia"] == persona for p, _ in agenti.values()):
                migliori = sc[[bool(aperti.get(s)) for s in sc.index]].abs().sort_values(ascending=False)
                interessanti.update(migliori.index[:CANDIDATI_NOTIZIE])
        aggiorna_notizie(sistema, cfg_notizie, interessanti, voci)
        sentimenti = sistema.sentimenti()
    punteggi = punteggi_agenti(sentimenti)

    def notizie_contro(simbolo: str, verso: int, soglia: float) -> float | None:
        """Il punteggio delle notizie se va contro la scommessa (verso 1 = rialzo, -1 = ribasso), altrimenti None."""
        a = sentimenti.get(simbolo)
        if not a or (a["n_notizie"] or 0) + (a["n_social"] or 0) < 3:
            return None
        return a["punteggio"] if verso * a["punteggio"] < -soglia else None

    def testo_notizie(simbolo: str) -> str:
        a = sentimenti.get(simbolo)
        return f" · notizie {a['punteggio']:+.2f}" if a else ""

    comm, slip = cfg["commissione_pct"], cfg["slippage_pct"]
    sl_pct, tp_pct = cfg["stop_loss_pct"], cfg["take_profit_pct"]

    for pid, (pcfg, broker) in portafogli.items():
        if pcfg["strategia"] in ("manuale", "giocatore"):
            esegui_ordini(sistema, cfg, pid, broker, prezzi, aperti)
        broker.aggiorna_prezzi({s: prezzi[s] for s in (p["simbolo"] for p in broker.posizioni()) if s in prezzi})
        strategia = pcfg["strategia"]
        if not pcfg.get("attivo", True) or strategia not in STRATEGIE:  # "manuale", "giocatore" o disattivato
            if strategia in ("manuale", "giocatore") and pcfg.get("attivo", True):
                for pos in broker.posizioni():
                    sym = pos["simbolo"]
                    if not aperti.get(sym) or sym not in prezzi:
                        continue
                    pr, d = prezzi[sym], pos["direzione"]
                    if pos["stop_loss"] and d * (pr - pos["stop_loss"]) <= 0:
                        broker.chiudi(sym, pr, comm, slip, "stop loss")
                    elif pos["take_profit"] and d * (pr - pos["take_profit"]) >= 0:
                        broker.chiudi(sym, pr, comm, slip, "take profit")
                    elif valore_posizione({**pos, "ultimo_prezzo": pr}) <= 0:
                        broker.chiudi(sym, pr, comm, slip, "liquidazione")
            broker.registra_equity()
            continue
        if strategia in PERSONE:
            if strategia in punteggi:
                turno_agente(cfg, cfg_notizie, pcfg, broker, punteggi[strategia], tabella, voci, prezzi, aperti,
                             sentimenti)
            broker.registra_equity()
            sistema.set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())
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
                        broker.chiudi(simbolo, prezzo, comm, slip, "segnale di uscita" + testo_notizie(simbolo))
                        pos = None
                    elif (p := notizie_contro(simbolo, d, cfg_notizie["soglia_uscita"])) is not None:
                        tipo = "negative" if p < 0 else "positive"
                        broker.chiudi(simbolo, prezzo, comm, slip, f"📰 notizie molto {tipo} ({p:+.2f})")
                        blocco, pos = d, None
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
            p = notizie_contro(simbolo, voglio, cfg_notizie["soglia_entrata"])
            if p is not None:  # le notizie dicono il contrario del grafico: meglio non entrare
                righe[simbolo][6] = f"📰 notizie {'negative' if p < 0 else 'positive'} ({p:+.2f}): entrata bloccata"
                continue
            importo = min(equity_iniziale * cfg["allocazione_pct"] / 100, broker.cash())
            if importo >= 10:
                broker.apri(simbolo, mercato, voglio, importo, prezzo, comm, slip, sl_pct, tp_pct,
                            f"segnale di entrata (nato {eta + 1} candele fa){testo_notizie(simbolo)}")
            else:
                righe[simbolo][6] = "liquidità esaurita"

        broker.salva_stati([tuple(r) for r in righe.values()])
        broker.registra_equity()
        sistema.set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())

    riepilogo = ", ".join(f"{p['nome']} {b.equity():,.0f}$" for p, b in portafogli.values())
    sistema.log(f"Ciclo completato. {riepilogo}")
    sistema.set_meta("ultimo_ciclo", datetime.now(timezone.utc).isoformat())
    giocatori_pub = carica_giocatori_locali(CARTELLA_GIOCATORI, solo_pubblici=True)
    DATI_DIR.mkdir(parents=True, exist_ok=True)
    (DATI_DIR / "giocatori.json").write_text(json.dumps(giocatori_pub, ensure_ascii=False, indent=1), encoding="utf-8")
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
