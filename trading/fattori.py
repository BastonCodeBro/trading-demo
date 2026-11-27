"""Motore di analisi: trasforma le candele di un mercato in "fattori" chiari, tutti tra -1 e +1.

+1 = spinge fortemente al rialzo, -1 = spinge fortemente al ribasso, 0 = neutro.
Ogni fattore è normalizzato per la volatilità del mercato, così Bitcoin, l'euro e il grano sono confrontabili.

Fattori (calcolati sulle candele da 15 minuti, più orizzonti ricostruiti da queste):
  trend_breve    prezzo rispetto alla media esponenziale a 50 candele (~12 ore)
  trend_medio    prezzo rispetto alla media a 50 ore (orizzonte di qualche giorno)
  trend_lungo    prezzo rispetto alla media a 30 candele da 4 ore (~5 giorni)
  momentum       quanto è salito o sceso nell'ultimo giorno
  accelerazione  il MACD sta aumentando o diminuendo?
  ipervenduto    quanto il prezzo è lontano "verso il basso" dalla sua media (positivo = occasione di rimbalzo)
  breakout       posizione nel canale massimo/minimo dell'ultimo giorno (+1 = sui massimi)
  volume         volume attuale rispetto al solito (conferma dei movimenti)
  turbolenza     volatilità di adesso rispetto al solito (alta = mercato nervoso)
  atr_pct        ampiezza media delle candele in % (serve per stop e dimensione delle posizioni)
"""
import numpy as np
import pandas as pd

NOMI_FATTORI = ["trend_breve", "trend_medio", "trend_lungo", "momentum", "accelerazione", "ipervenduto",
                "breakout", "volume", "turbolenza"]


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=max(2, n // 2)).mean()


def _rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    su = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    giu = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + su / giu.replace(0, np.nan))).fillna(50)


def _su_orizzonte(c: pd.Series, regola: str, n_ema: int) -> pd.Series:
    """EMA calcolata su candele più lunghe (es. 1 ora) e riportata sulle candele da 15 minuti, senza guardare avanti."""
    grandi = c.resample(regola, label="right", closed="right").last().dropna()
    ema = _ema(grandi, n_ema)
    return ema.reindex(c.index, method="ffill")


def calcola_fattori(df: pd.DataFrame) -> pd.DataFrame:
    """Serie storiche di tutti i fattori (una riga per candela)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return _calcola(df)


def _calcola(df: pd.DataFrame) -> pd.DataFrame:
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    lr = np.log(c).diff()
    vol = lr.rolling(96, min_periods=30).std().replace(0, np.nan)  # volatilità di una candela (~1 giorno)
    f = pd.DataFrame(index=df.index)

    def norm(x, barre):  # rende confrontabili mercati diversi: quante "deviazioni tipiche" vale il movimento
        return np.tanh(x / (vol * np.sqrt(barre)))

    f["trend_breve"] = norm(np.log(c / _ema(c, 50)), 50)
    f["trend_medio"] = norm(np.log(c / _su_orizzonte(c, "1h", 50)), 200)
    f["trend_lungo"] = norm(np.log(c / _su_orizzonte(c, "4h", 30)), 480)
    f["momentum"] = norm(np.log(c / c.shift(96)), 96)
    macd = _ema(c, 12) - _ema(c, 26)
    isto = macd - _ema(macd, 9)
    f["accelerazione"] = np.tanh((isto - isto.shift(3)) / (c * vol * 0.5))
    media, dev = c.rolling(20).mean(), c.rolling(20).std()
    z = (c - media) / dev.replace(0, np.nan)
    f["ipervenduto"] = -np.tanh(z / 2) * 0.6 + (50 - _rsi(c)) / 50 * 0.4
    massimo, minimo = h.rolling(96, min_periods=30).max().shift(1), l.rolling(96, min_periods=30).min().shift(1)
    f["breakout"] = (2 * (c - minimo) / (massimo - minimo).replace(0, np.nan) - 1).clip(-1.5, 1.5) / 1.5
    vm = v.rolling(96, min_periods=30).median()
    f["volume"] = np.tanh(np.log((v.rolling(4).mean() + 1) / (vm + 1))) if v.sum() > 0 else 0.0
    vol_ora = lr.rolling(16, min_periods=8).std()
    vol_lunga = lr.rolling(480, min_periods=100).std()
    f["turbolenza"] = np.tanh(np.log(vol_ora / vol_lunga.replace(0, np.nan)))
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    f["atr_pct"] = tr.rolling(14).mean() / c
    return f.replace([np.inf, -np.inf], np.nan)


def ultimi_fattori(df: pd.DataFrame) -> dict | None:
    """I fattori dell'ultima candela chiusa, o None se lo storico è troppo corto."""
    f = calcola_fattori(df).iloc[-1]
    if f[["trend_breve", "trend_medio", "momentum", "atr_pct"]].isna().any():
        return None
    return {k: (0.0 if pd.isna(x) else float(x)) for k, x in f.items()}
