"""Strategie di trading (long e short).

Ogni strategia riceve le candele e restituisce:
  - una serie "posizione desiderata":  1 = rialzo (long),  -1 = ribasso (short),  0 = fuori dal mercato
  - un dizionario di indicatori da disegnare: nome -> (serie, "prezzo" | "oscillatore")

Il bot e il backtest usano esattamente la stessa funzione, quindi i risultati sono coerenti.
"""
import numpy as np
import pandas as pd


# --------------------------------------------------------------------------- indicatori

def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    delta = s.diff()
    su = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    giu = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    r = 100 - 100 / (1 + su / giu.replace(0, np.nan))
    return r.where(giu != 0, 100.0)


def _macchina_stati(entra_long, esci_long, entra_short=None, esci_short=None) -> pd.Series:
    """Gestisce entrate/uscite long e short. Da una posizione si può girare subito nel verso opposto."""
    n = len(entra_long)
    el, xl = entra_long.to_numpy(bool), esci_long.to_numpy(bool)
    es = entra_short.to_numpy(bool) if entra_short is not None else np.zeros(n, bool)
    xs = esci_short.to_numpy(bool) if esci_short is not None else np.zeros(n, bool)
    pos = np.zeros(n, dtype=int)
    s = 0
    for i in range(n):
        if (s == 1 and xl[i]) or (s == -1 and xs[i]):
            s = 0
        if s == 0:
            s = 1 if el[i] else (-1 if es[i] else 0)
        pos[i] = s
    return pd.Series(pos, index=entra_long.index)


# --------------------------------------------------------------------------- strategie classiche

def s_sma_cross(df, veloce=20, lenta=50):
    f, l = sma(df.close, veloce), sma(df.close, lenta)
    pos = np.sign((f - l).fillna(0)).astype(int)
    return pos, {f"SMA {veloce}": (f, "prezzo"), f"SMA {lenta}": (l, "prezzo")}


def s_rsi(df, periodo=14, ipervenduto=30, ipercomprato=70):
    r = rsi(df.close, periodo)
    pos = _macchina_stati(r < ipervenduto, r > 50, r > ipercomprato, r < 50)
    return pos, {f"RSI {periodo}": (r, "oscillatore")}


def s_bollinger(df, periodo=20, deviazioni=2.0):
    media = sma(df.close, periodo)
    dev = df.close.rolling(periodo).std()
    sup, inf = media + deviazioni * dev, media - deviazioni * dev
    pos = _macchina_stati(df.close < inf, df.close > media, df.close > sup, df.close < media)
    return pos, {"Banda sup.": (sup, "prezzo"), "Media": (media, "prezzo"), "Banda inf.": (inf, "prezzo")}


def s_macd(df, veloce=12, lenta=26, segnale=9):
    m = ema(df.close, veloce) - ema(df.close, lenta)
    sig = ema(m, segnale)
    pos = np.sign(m - sig).astype(int)
    pos.iloc[: lenta + segnale] = 0
    return pos, {"MACD": (m, "oscillatore"), "Segnale": (sig, "oscillatore")}


def s_breakout(df, periodo=20):
    meta = max(2, periodo // 2)
    massimo = df.high.rolling(periodo).max().shift(1)
    minimo = df.low.rolling(periodo).min().shift(1)
    max_breve = df.high.rolling(meta).max().shift(1)
    min_breve = df.low.rolling(meta).min().shift(1)
    pos = _macchina_stati(df.close > massimo, df.close < min_breve, df.close < minimo, df.close > max_breve)
    return pos, {f"Massimo {periodo}": (massimo, "prezzo"), f"Minimo {periodo}": (minimo, "prezzo")}


# --------------------------------------------------------------------------- agente IA

def _feature_ia(df: pd.DataFrame) -> pd.DataFrame:
    """Le "osservazioni" dell'agente: tutte calcolate solo con dati passati."""
    c = df.close
    lr = np.log(c).diff()
    f = pd.DataFrame(index=df.index)
    for n in (1, 3, 6, 12, 24):
        f[f"rend_{n}"] = np.log(c / c.shift(n))
    f["volatilita"] = lr.rolling(12).std()
    f["dist_sma20"] = c / sma(c, 20) - 1
    f["dist_sma50"] = c / sma(c, 50) - 1
    f["rsi"] = rsi(c, 14) / 100 - 0.5
    m = ema(c, 12) - ema(c, 26)
    f["macd"] = (m - ema(m, 9)) / c
    f["bollinger"] = (c - sma(c, 20)) / (2 * c.rolling(20).std())
    f["escursione"] = (df.high - df.low) / c
    v = df.volume
    f["volume"] = ((v - v.rolling(20).mean()) / v.rolling(20).std()).clip(-5, 5)
    f = f.replace([np.inf, -np.inf], np.nan)
    f["volume"] = f["volume"].fillna(0)  # forex e indici spesso non hanno volume
    return f


COSTO_GIRO = 0.003  # commissioni + slippage per aprire e chiudere una posizione (circa 0,3%)


def s_agente_ia(df, finestra=500, orizzonte=12, margine=2.0, riaddestra=20):
    """Agente di machine learning (regressione ridge).

    Impara dalle ultime `finestra` candele quanto si muove il prezzo nelle `orizzonte` candele successive,
    in base a 13 indicatori. Entra solo se il movimento previsto supera di `margine` volte il costo
    dell'operazione, esce quando la previsione cambia segno. Si ri-addestra ogni `riaddestra` candele
    usando esclusivamente dati del passato (nessuna sbirciata nel futuro).
    """
    X = _feature_ia(df).to_numpy()
    futuro = np.log(df.close.shift(-orizzonte) / df.close).to_numpy()
    n, riscaldamento = len(df), 55
    previsione = np.full(n, np.nan)
    w = mu = sd = None
    for i in range(n):
        ultimo_noto = i - orizzonte  # l'ultimo esempio di cui conosciamo già il risultato
        if ultimo_noto - riscaldamento < 60:
            continue
        if w is None or i % riaddestra == 0:
            a = max(riscaldamento, ultimo_noto - finestra + 1)
            Xt, ft = X[a:ultimo_noto + 1], futuro[a:ultimo_noto + 1]
            ok = ~np.isnan(Xt).any(axis=1) & ~np.isnan(ft)
            if ok.sum() < 60:
                continue
            mu, sd = Xt[ok].mean(axis=0), Xt[ok].std(axis=0) + 1e-9
            Z = np.c_[np.ones(ok.sum()), (Xt[ok] - mu) / sd]
            R = 10.0 * np.eye(Z.shape[1])
            R[0, 0] = 0
            w = np.linalg.solve(Z.T @ Z + R, Z.T @ ft[ok])
        if np.isnan(X[i]).any():
            continue
        previsione[i] = w[0] + ((X[i] - mu) / sd) @ w[1:]
    p = pd.Series(previsione, index=df.index)
    soglia = margine * COSTO_GIRO
    pos = _macchina_stati(p > soglia, p < 0, p < -soglia, p > 0)
    return pos, {"Movimento previsto %": (p * 100, "oscillatore")}


# --------------------------------------------------------------------------- catalogo

STRATEGIE = {
    "sma_cross": {
        "nome": "Incrocio medie mobili",
        "descrizione": "Long quando la media veloce è sopra la lenta, short quando è sotto. Segue il trend.",
        "parametri": {"veloce": 20, "lenta": 50},
        "funzione": s_sma_cross,
    },
    "rsi": {
        "nome": "RSI (ipervenduto/ipercomprato)",
        "descrizione": "Long quando l'RSI è in ipervenduto, short quando è in ipercomprato; chiude quando torna a 50.",
        "parametri": {"periodo": 14, "ipervenduto": 30, "ipercomprato": 70},
        "funzione": s_rsi,
    },
    "bollinger": {
        "nome": "Bande di Bollinger",
        "descrizione": "Long sotto la banda inferiore, short sopra la superiore; chiude quando il prezzo torna sulla media.",
        "parametri": {"periodo": 20, "deviazioni": 2.0},
        "funzione": s_bollinger,
    },
    "macd": {
        "nome": "MACD",
        "descrizione": "Long quando il MACD è sopra la sua linea di segnale, short quando è sotto.",
        "parametri": {"veloce": 12, "lenta": 26, "segnale": 9},
        "funzione": s_macd,
    },
    "breakout": {
        "nome": "Breakout (canale di Donchian)",
        "descrizione": "Long sulla rottura del massimo di N periodi, short sulla rottura del minimo.",
        "parametri": {"periodo": 20},
        "funzione": s_breakout,
    },
    "agente_ia": {
        "nome": "🤖 Agente IA (machine learning)",
        "descrizione": "Un modello di intelligenza artificiale che gira sul tuo PC: studia 13 indicatori sulle ultime "
                       "500 candele, impara quanto si è mosso il prezzo dopo situazioni simili e scommette al rialzo "
                       "o al ribasso solo se il guadagno previsto supera le commissioni. Si ri-addestra di continuo. "
                       "Gratis, nessun servizio esterno.",
        "parametri": {"finestra": 500, "orizzonte": 12, "margine": 2.0, "riaddestra": 20},
        "funzione": s_agente_ia,
    },
}


def parametri_completi(strategia: str, parametri: dict | None = None) -> dict:
    predefiniti = STRATEGIE[strategia]["parametri"]
    p = dict(predefiniti)
    for k, v in (parametri or {}).items():
        if k in predefiniti:
            p[k] = type(predefiniti[k])(v)
    return p


def calcola_segnale(df: pd.DataFrame, strategia: str, parametri: dict | None = None):
    if strategia not in STRATEGIE:
        raise ValueError(f"Strategia sconosciuta: {strategia}")
    return STRATEGIE[strategia]["funzione"](df, **parametri_completi(strategia, parametri))


# --------------------------------------------------------------------------- i 5 agenti con nome
# Nel bot vero ragionano su TUTTI i mercati insieme (vedi agenti.py). Qui c'è la loro versione "un mercato alla
# volta", usata dal Backtest.
from .agenti import PERSONE, segnale_singolo  # noqa: E402


def _strategia_persona(persona: str):
    def funzione(df, soglia_entrata, soglia_uscita):
        return segnale_singolo(df, persona, soglia_entrata, soglia_uscita)
    return funzione


for _pid, _info in PERSONE.items():
    STRATEGIE[_pid] = {
        "nome": f"{_info['emoji']} {_info['nome']} · {_info['titolo']}",
        "descrizione": _info["descrizione"],
        "parametri": {"soglia_entrata": _info["rischio"]["soglia_entrata"],
                      "soglia_uscita": _info["rischio"]["soglia_uscita"]},
        "funzione": _strategia_persona(_pid),
        "persona": True,
    }
