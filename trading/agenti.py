"""I 5 agenti di trading: ognuno combina TUTTI i fattori del mercato, ma con una sua personalità.

Ogni agente dà a ogni mercato un PUNTEGGIO tra -1 e +1:
  +1 = "compro con convinzione", -1 = "vendo allo scoperto con convinzione", 0 = "non mi interessa".

Informazioni usate (oltre ai fattori tecnici di fattori.py):
  forza_relativa  quanto quel mercato va meglio o peggio degli altri della sua categoria e del mondo
  regime          l'umore generale: quanti mercati della categoria e del mondo sono in salita
  sentiment       notizie e social (vedi notizie.py)
  consenso        cosa stanno facendo gli ALTRI portafogli, pesati da quanto stanno guadagnando

Poi un gestore del rischio comune decide quanto investire (in base alla volatilità), mette stop che seguono
il prezzo, limita le posizioni per categoria e sostituisce le posizioni deboli con occasioni migliori.
"""
import numpy as np
import pandas as pd

from .fattori import NOMI_FATTORI, calcola_fattori

COSTO_GIRO = 0.003  # commissioni + slippage per aprire e chiudere una posizione

PERSONE = {
    "leonardo": {
        "nome": "Leonardo", "emoji": "🚀", "titolo": "Il cacciatore di trend",
        "descrizione": "Entra solo quando il trend è d'accordo su tre orizzonti (ore, giorni, settimana), meglio se "
                       "con volumi in aumento e dopo una rottura dei massimi. Non va contro l'umore del mercato, lascia "
                       "correre i guadagni con uno stop che segue il prezzo.",
        "rischio": dict(soglia_entrata=0.45, soglia_uscita=-0.20, max_posizioni=12, max_per_categoria=4,
                        rischio_pct=0.4, max_peso_pct=10, stop_atr=5.0, tp_r=3.5, trailing=True, rotazione=False),
    },
    "giulia": {
        "nome": "Giulia", "emoji": "⚡", "titolo": "La velocista",
        "descrizione": "Cerca i mercati più forti del mondo rispetto agli altri e scommette contro i più deboli. "
                       "Guarda accelerazione e notizie, evita chi è già salito troppo e sostituisce subito una "
                       "posizione stanca con una più forte.",
        "rischio": dict(soglia_entrata=0.55, soglia_uscita=-0.15, max_posizioni=10, max_per_categoria=4,
                        rischio_pct=0.4, max_peso_pct=10, stop_atr=4.5, tp_r=3.0, trailing=True, rotazione=True),
    },
    "marco": {
        "nome": "Marco", "emoji": "🔄", "titolo": "Il bastian contrario",
        "descrizione": "Compra i ribassi esagerati, ma solo nei mercati che nel lungo periodo salgono (e vende i "
                       "rimbalzi esagerati in quelli che scendono). Sta lontano dai mercati troppo nervosi e incassa "
                       "in fretta quando il prezzo torna alla normalità.",
        "rischio": dict(soglia_entrata=0.50, soglia_uscita=-0.05, max_posizioni=10, max_per_categoria=4,
                        rischio_pct=0.4, max_peso_pct=10, stop_atr=4.0, tp_r=2.0, trailing=False, rotazione=False),
    },
    "sofia": {
        "nome": "Sofia", "emoji": "🌍", "titolo": "La stratega",
        "descrizione": "Guarda il quadro generale: l'umore dei mercati mondiali, le notizie e i social, e soprattutto "
                       "cosa fanno gli altri quattro agenti, dando più peso a chi sta guadagnando. Entra quando tutto "
                       "punta nella stessa direzione.",
        "rischio": dict(soglia_entrata=0.35, soglia_uscita=-0.20, max_posizioni=10, max_per_categoria=4,
                        rischio_pct=0.4, max_peso_pct=10, stop_atr=5.0, tp_r=3.0, trailing=True, rotazione=True),
    },
    "alessandro": {
        "nome": "Alessandro", "emoji": "🤖", "titolo": "L'ingegnere IA",
        "descrizione": "Un modello di intelligenza artificiale per ogni mercato: impara dalle ultime 400 candele come "
                       "tutti i fattori (trend su tre orizzonti, momentum, volumi, volatilità…) hanno anticipato i "
                       "movimenti, e scommette solo se il guadagno previsto supera ampiamente le commissioni. Poi "
                       "controlla notizie e umore del mercato.",
        "rischio": dict(soglia_entrata=0.40, soglia_uscita=-0.20, max_posizioni=12, max_per_categoria=4,
                        rischio_pct=0.4, max_peso_pct=10, stop_atr=4.5, tp_r=3.0, trailing=True, rotazione=False),
    },
}


# --------------------------------------------------------------------------- previsione dell'IA

def previsione_ia(f: pd.DataFrame, close: pd.Series, finestra: int = 400, orizzonte: int = 24,
                  riaddestra: int = 24) -> pd.Series:
    """Regressione ridge "walk-forward": a ogni candela usa solo il passato per prevedere il rendimento futuro."""
    X = f[NOMI_FATTORI + ["atr_pct"]].to_numpy(dtype=float)
    futuro = np.log(close.shift(-orizzonte) / close).to_numpy()
    n = len(f)
    prev = np.full(n, np.nan)
    w = mu = sd = None
    for i in range(n):
        ultimo = i - orizzonte
        if ultimo < 120:
            continue
        if w is None or i % riaddestra == 0 or i == n - 1:
            a = max(0, ultimo - finestra + 1)
            Xt, yt = X[a:ultimo + 1], futuro[a:ultimo + 1]
            ok = ~np.isnan(Xt).any(axis=1) & ~np.isnan(yt)
            if ok.sum() < 80:
                continue
            mu, sd = Xt[ok].mean(axis=0), Xt[ok].std(axis=0) + 1e-9
            Xn = np.clip((Xt[ok] - mu) / sd, -3.0, 3.0)
            Z = np.c_[np.ones(ok.sum()), Xn]
            R = 25.0 * np.eye(Z.shape[1])
            R[0, 0] = 0
            w = np.linalg.solve(Z.T @ Z + R, Z.T @ yt[ok])
        if not np.isnan(X[i]).any():
            xi = np.clip((X[i] - mu) / sd, -3.0, 3.0)
            prev[i] = w[0] + xi @ w[1:]
    return pd.Series(prev, index=f.index)


# --------------------------------------------------------------------------- punteggi

def punteggio(persona: str, f: pd.DataFrame) -> pd.Series:
    """Punteggio dell'agente. `f` contiene i fattori più le colonne di contesto:
    forza_relativa, regime, sentiment, consenso (0 se non disponibili) e, per l'IA, previsione."""
    g = {k: f[k].fillna(0).to_numpy(dtype=float) if k in f else np.zeros(len(f))
         for k in NOMI_FATTORI + ["atr_pct", "forza_relativa", "regime", "sentiment", "consenso", "previsione"]}
    tb, tm, tl = g["trend_breve"], g["trend_medio"], g["trend_lungo"]
    mom, acc, iv, bo = g["momentum"], g["accelerazione"], g["ipervenduto"], g["breakout"]
    vol, turb = g["volume"], g["turbolenza"]
    rs, reg, sen, cons = g["forza_relativa"], g["regime"], g["sentiment"], g["consenso"]

    if persona == "leonardo":
        s = 0.35 * tm + 0.30 * tl + 0.15 * tb + 0.20 * bo
        s = np.where(np.sign(tm) == np.sign(tl), s, s * 0.3)          # i tre orizzonti devono essere d'accordo
        s = np.where(np.abs(tl) < 0.15, s * 0.5, s)
        s = s * (1 + 0.25 * np.clip(vol, 0, 1))                      # volumi in aumento = conferma
        s = s + 0.15 * sen
        s = np.where((s * reg < 0) & (np.abs(reg) > 0.25), s * 0.55,
                     np.where(s * reg < 0, s * 0.75, s))              # contro l'umore del mercato: meno convinto
        s = np.where(turb > 0.6, s * 0.7, s)
    elif persona == "giulia":
        s = 0.40 * rs + 0.30 * mom + 0.15 * acc + 0.15 * tm + 0.15 * sen
        esagerato = ((s > 0) & (iv < -0.7)) | ((s < 0) & (iv > 0.7))  # già salito/sceso troppo
        s = np.where(esagerato, s * 0.6, s)
        s = np.where((s * reg < 0) & (np.abs(reg) > 0.30), s * 0.75, s)
    elif persona == "marco":
        lungo_su, lungo_giu = tl > 0.20, tl < -0.20
        base = 0.65 * iv + 0.20 * tl + 0.15 * np.where(lungo_su, np.clip(acc, 0, 1), np.clip(acc, -1, 0))
        s = np.where((lungo_su & (iv > 0)) | (lungo_giu & (iv < 0)), base, 0.0)
        s = s + np.where(s != 0, 0.15 * sen, 0.0)
        s = np.where(turb > 0.7, s * 0.5, s)
    elif persona == "sofia":
        s = 0.35 * cons + 0.25 * reg + 0.20 * sen + 0.20 * tm
        concordi = (np.sign(cons) == np.sign(tm)) & (np.sign(reg) == np.sign(tm))  # tutto punta nella stessa direzione
        s = np.where(concordi, s * 1.25, s * 0.6)
        s = np.where(turb > 0.7, s * 0.7, s)
    elif persona == "alessandro":
        # guadagno previsto ben oltre i costi, misurato in "movimenti tipici" delle prossime 24 candele
        prev = g["previsione"]
        tipico = np.maximum(g["atr_pct"] * np.sqrt(24), 1e-4)
        s = np.sign(prev) * np.tanh(np.maximum(np.abs(prev) - 2.0 * COSTO_GIRO, 0) / tipico)
        s = s + 0.15 * sen
        s = np.where(s * reg < 0, s * 0.8, s)
    else:
        raise ValueError(f"Agente sconosciuto: {persona}")
    return pd.Series(np.clip(s, -1, 1), index=f.index)


def fattori_completi(persona: str, df: pd.DataFrame) -> pd.DataFrame:
    """Fattori del mercato + previsione dell'IA (solo per l'agente che la usa)."""
    f = calcola_fattori(df)
    if persona == "alessandro":
        f["previsione"] = previsione_ia(f, df["close"])
    return f


# --------------------------------------------------------------------------- contesto: tutti i mercati insieme

BENCHMARK = ["^GSPC", "^IXIC", "^STOXX50E", "^N225", "BTCUSDT"]  # i termometri dei mercati mondiali


def contesto(ultimi: dict[str, dict], categorie: dict[str, str]) -> dict[str, dict]:
    """Confronta ogni mercato con tutti gli altri.

    ultimi:    simbolo -> fattori dell'ultima candela chiusa
    categorie: simbolo -> categoria (crypto, azioni_usa, forex, ...)
    Restituisce per ogni simbolo: forza_relativa, regime, umore_categoria, umore_mondo (tutti tra -1 e +1)."""
    if not ultimi:
        return {}
    t = pd.DataFrame(ultimi).T.astype(float)
    cat = pd.Series([categorie.get(s, "altro") for s in t.index], index=t.index)
    forza = 0.6 * t["momentum"] + 0.4 * t["trend_medio"]
    rank_mondo = forza.rank(pct=True) * 2 - 1
    n_cat = cat.map(cat.value_counts())
    rank_cat = (forza.groupby(cat).rank(pct=True) * 2 - 1).where(n_cat >= 4, rank_mondo)
    rs = (0.6 * rank_cat + 0.4 * rank_mondo).clip(-1, 1)

    tl = t["trend_lungo"]
    umore_cat = (tl.groupby(cat).transform("mean") * 1.5).clip(-1, 1)
    bench = [tl[b] for b in BENCHMARK if b in tl.index]
    umore_mondo = float(np.clip(0.5 * (np.mean(bench) if bench else 0) + 0.5 * tl.mean() * 1.5, -1, 1))
    regime = (0.6 * umore_cat + 0.4 * umore_mondo).clip(-1, 1)
    return {s: {"forza_relativa": float(rs[s]), "regime": float(regime[s]), "umore_categoria": float(umore_cat[s]),
                "umore_mondo": umore_mondo} for s in t.index}


def consenso(posizioni: dict[str, dict[str, int]], punteggi: dict[str, dict[str, float]],
             rendimenti: dict[str, float]) -> dict[str, float]:
    """Cosa pensano gli altri portafogli di ogni mercato, pesati da quanto stanno guadagnando.

    posizioni:  portafoglio -> {simbolo: direzione}   (conta anche il tuo portafoglio manuale!)
    punteggi:   agente -> {simbolo: punteggio}
    rendimenti: portafoglio -> rendimento da inizio gara (0.05 = +5%)"""
    def peso(pid):  # chi guadagna conta di più, chi perde conta meno (ma non zero)
        return float(np.clip(1 + 15 * rendimenti.get(pid, 0.0), 0.25, 3.0))

    simboli = set()
    for v in list(posizioni.values()) + list(punteggi.values()):
        simboli.update(v)
    den_p = sum(peso(pid) for pid in posizioni) or 1
    den_s = sum(peso(pid) for pid in punteggi) or 1
    out = {}
    for s in simboli:
        da_posizioni = sum(peso(pid) * pos.get(s, 0) for pid, pos in posizioni.items()) / den_p
        da_punteggi = sum(peso(pid) * sc.get(s, 0.0) for pid, sc in punteggi.items()) / den_s
        out[s] = float(np.clip(da_posizioni + 0.75 * da_punteggi, -1, 1))
    return out


# --------------------------------------------------------------------------- gestore del rischio

def distanza_stop(rischio: dict, atr_pct: float) -> float:
    """Distanza dello stop dal prezzo (frazione): tanti "ATR" quanti dice l'agente, tra 1,2% e 15%."""
    return float(np.clip(rischio["stop_atr"] * (atr_pct or 0.01), 0.012, 0.15))


def decidi(rischio: dict, equity: float, cash: float, posizioni: dict[str, dict], righe: dict[str, dict],
           blocchi: dict[str, int], soglie_notizie: tuple[float, float] = (0.15, 0.45), short: bool = True,
           costo_giro: float = COSTO_GIRO) -> dict:
    """Il cervello comune degli agenti: dato il punteggio di ogni mercato decide cosa chiudere, cosa aprire e quanto.

    posizioni: simbolo -> posizione aperta (direzione, prezzo_ingresso, stop_loss, take_profit, valore, mercato[, eta_ore])
    righe:     simbolo -> {punteggio, prezzo, atr_pct, categoria, aperto, notizie (punteggio o None)}
    blocchi:   simbolo -> verso in cui non rientrare finché il punteggio non si "raffredda"
    Restituisce {"chiudi": [(simbolo, motivo)], "stop": {simbolo: nuovo_stop},
                 "apri": [(simbolo, verso, importo, stop_pct, take_pct, motivo)], "note": {...}, "blocchi": {...}}"""
    entrata, uscita = rischio["soglia_entrata"], rischio["soglia_uscita"]
    s_entra, s_esci = soglie_notizie
    chiudi, nuovi_stop, apri, note = [], {}, [], {}
    blocchi = dict(blocchi)
    tenute = {}

    # 1. posizioni aperte: stop, take, punteggio che si spegne, notizie molto contrarie, stop che segue il prezzo
    for s, pos in posizioni.items():
        r = righe.get(s)
        if not r or not r["aperto"]:
            tenute[s] = pos
            continue
        d, prezzo, sc = pos["direzione"], r["prezzo"], r["punteggio"]
        notizie = r.get("notizie")
        motivo = None
        if pos.get("valore", 1) <= 0:
            motivo = "liquidazione"
        elif pos.get("stop_loss") and d * (prezzo - pos["stop_loss"]) <= 0:
            protetto = d * (pos["stop_loss"] - pos["prezzo_ingresso"]) > 0
            motivo = "stop mobile (guadagno protetto)" if protetto else "stop loss"
        elif pos.get("take_profit") and d * (prezzo - pos["take_profit"]) >= 0:
            motivo = "take profit"
        elif sc * d < uscita:
            motivo = f"il punteggio è sceso a {sc:+.2f}"
        elif notizie is not None and notizie * d < -s_esci:
            motivo = f"📰 notizie molto {'negative' if notizie < 0 else 'positive'} ({notizie:+.2f})"
        if motivo:
            chiudi.append((s, motivo))
            blocchi[s] = d
            cash += max(pos.get("valore", 0), 0)
            continue
        tenute[s] = pos
        if rischio["trailing"] and pos.get("stop_loss"):
            nuovo = prezzo * (1 - d * 0.85 * distanza_stop(rischio, r["atr_pct"]))
            soglia_utile = pos["prezzo_ingresso"] * (1 + d * costo_giro)
            if d * (nuovo - pos["stop_loss"]) > 0 and d * (nuovo - soglia_utile) > 0:
                nuovi_stop[s] = nuovo  # lo stop si sposta solo a favore e solo oltre i costi di giro

    # 2. sblocca i mercati il cui punteggio si è raffreddato dopo un'uscita
    for s, b in list(blocchi.items()):
        r = righe.get(s)
        if b and r and r["punteggio"] * b < max(entrata / 2, 0.1):
            blocchi[s] = 0

    # 3. candidati: i punteggi più forti di tutto il mondo, dal migliore in giù
    candidati = []
    for s, r in righe.items():
        sc = r["punteggio"]
        verso = 1 if sc > 0 else -1
        if s in tenute or abs(sc) < entrata or not r["aperto"] or (verso < 0 and not short):
            continue
        if blocchi.get(s) == verso:
            note[s] = "aspetta che il punteggio si raffreddi dopo l'ultima uscita"
            continue
        n = r.get("notizie")
        if n is not None and n * verso < -s_entra:
            note[s] = f"📰 notizie {'negative' if n < 0 else 'positive'} ({n:+.2f}): entrata bloccata"
            continue
        dist_grezza = rischio["stop_atr"] * (r["atr_pct"] or 0.0)
        if costo_giro > 0 and dist_grezza < 5.0 * costo_giro:
            note[s] = "mercato troppo piatto rispetto alle commissioni"
            continue
        candidati.append((abs(sc), s, verso))
    candidati.sort(reverse=True)

    per_cat: dict[str, int] = {}
    for s, pos in tenute.items():
        c = righe.get(s, {}).get("categoria") or pos.get("mercato")
        per_cat[c] = per_cat.get(c, 0) + 1

    def forza_tenuta(s):
        r = righe.get(s)
        return r["punteggio"] * tenute[s]["direzione"] if r else 0.0

    rotazioni = 0
    for forza, s, verso in candidati:
        r = righe[s]
        cat = r["categoria"]
        if per_cat.get(cat, 0) >= rischio["max_per_categoria"]:
            note[s] = f"già {rischio['max_per_categoria']} posizioni in questa categoria"
            continue
        if len(tenute) >= rischio["max_posizioni"]:
            debole = min(tenute, key=forza_tenuta) if tenute else None
            eta_ok = (tenute[debole].get("eta_ore", 999) >= 12) if debole else False
            if (rischio["rotazione"] and rotazioni < 1 and debole and righe.get(debole, {}).get("aperto")
                    and eta_ok and forza_tenuta(debole) < 0.15 and forza > forza_tenuta(debole) + 0.45):
                chiudi.append((debole, f"sostituita da {s}, più promettente"))
                blocchi[debole] = tenute[debole]["direzione"]
                cash += max(tenute[debole].get("valore", 0), 0)
                c_deb = righe[debole]["categoria"]
                per_cat[c_deb] = per_cat.get(c_deb, 1) - 1
                del tenute[debole]
                rotazioni += 1
            else:
                note[s] = f"portafoglio pieno ({rischio['max_posizioni']} posizioni)"
                continue
        dist = distanza_stop(rischio, r["atr_pct"])
        convinzione = 0.5 + 0.5 * min(1.0, (forza - entrata) / max(1e-9, 1 - entrata))
        importo = equity * rischio["rischio_pct"] / 100 / dist * convinzione  # se scatta lo stop perde ~rischio_pct
        importo = min(importo, equity * rischio["max_peso_pct"] / 100, cash * 0.98)
        if importo < 10:
            note[s] = "liquidità esaurita"
            break
        apri.append((s, verso, importo, dist * 100, dist * rischio["tp_r"] * 100, f"punteggio {r['punteggio']:+.2f}"))
        cash -= importo
        tenute[s] = {"direzione": verso}
        per_cat[cat] = per_cat.get(cat, 0) + 1
    return {"chiudi": chiudi, "stop": nuovi_stop, "apri": apri, "note": note, "blocchi": blocchi}


# --------------------------------------------------------------------------- versione "un mercato alla volta"

def segnale_singolo(df: pd.DataFrame, persona: str, soglia_entrata: float, soglia_uscita: float):
    """Approssimazione per il Backtest su un solo mercato: senza gli altri mercati non ci sono forza relativa né
    consenso veri, quindi si usano il trend lungo del mercato stesso come "regime", il suo momentum come forza e
    (per Sofia) i punteggi degli altri quattro agenti sullo stesso mercato. Le notizie del passato non ci sono."""
    f = calcola_fattori(df)
    f["regime"] = f["trend_lungo"]
    f["forza_relativa"] = f["momentum"]
    if persona in ("alessandro", "sofia"):
        f["previsione"] = previsione_ia(f, df["close"])
    if persona == "sofia":
        f["consenso"] = (sum(punteggio(p, f) for p in ("leonardo", "giulia", "marco", "alessandro")) / 4 * 1.5).clip(-1, 1)
    sc = punteggio(persona, f).to_numpy()
    pos, stato = np.zeros(len(sc), dtype=int), 0
    for i, x in enumerate(sc):
        if stato and x * stato < soglia_uscita:
            stato = 0
        if not stato and abs(x) >= soglia_entrata:
            stato = 1 if x > 0 else -1
        pos[i] = stato
    return pd.Series(pos, index=df.index), {"Punteggio dell'agente": (pd.Series(sc, index=df.index), "oscillatore")}
