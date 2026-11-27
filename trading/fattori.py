"""Motore di analisi: trasforma le candele di un mercato in "fattori" chiari, tutti tra -1 e +1.

+1 = spinge fortemente al rialzo, -1 = spinge fortemente al ribasso, 0 = neutro.
Ogni fattore è normalizzato per la volatilità del mercato, così Bitcoin, l'euro e il grano sono confrontabili.
Si adatta automaticamente al timeframe delle candele (15m, 1h, 4h/1d).

Fattori (es. su candele da 1 ora):
  trend_breve    prezzo rispetto alla media esponenziale a 24 ore (~1 giorno)
  trend_medio    prezzo rispetto alla media a 25 candele da 4 ore (~4 giorni)
  trend_lungo    prezzo rispetto alla media a 20 giorni (~1 mese)
  momentum       quanto è salito o sceso negli ultimi 2 giorni (48 ore)
  accelerazione  il MACD sta aumentando o diminuendo?
  ipervenduto    quanto il prezzo è lontano "verso il basso" dalla sua media (positivo = occasione di rimbalzo)
  breakout       posizione nel canale massimo/minimo delle ultime 48 candele (+1 = sui massimi)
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


def _passo_minuti(idx: pd.Index) -> float:
    if len(idx) < 3 or not isinstance(idx, pd.DatetimeIndex):
        return 60.0
    diffs = pd.Series(idx).diff().dropna().dt.total_seconds() / 60.0
    pos = diffs[diffs > 0]
    return float(pos.median()) if not pos.empty else 60.0


def _calcola(df: pd.DataFrame) -> pd.DataFrame:
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    dt_min = _passo_minuti(df.index)
    lr = np.log(c).diff()
    f = pd.DataFrame(index=df.index)

    if dt_min <= 20:
        n_vol, min_vol = 96, 30
        n_tb = 50
        ema_tm = _su_orizzonte(c, "1h", 50)
        b_tm = 200
        ema_tl = _su_orizzonte(c, "4h", 30)
        b_tl = 480
        n_mom, n_bb, shift_acc, n_vavg, n_vlunga = 96, 20, 3, 4, 480
        n_vora, min_vora, min_vlunga = 16, 8, 100
    elif dt_min <= 120:
        n_vol, min_vol = 48, 20
        n_tb = 24
        ema_tm = _su_orizzonte(c, "4h", 25)
        b_tm = 100
        ema_tl = _su_orizzonte(c, "1D", 20)
        b_tl = 240
        n_mom, n_bb, shift_acc, n_vavg, n_vlunga = 48, 24, 2, 3, 240
        n_vora, min_vora, min_vlunga = 12, 6, 60
    else:
        n_vol, min_vol = 30, 12
        n_tb = 10
        ema_tm = _ema(c, 30)
        b_tm = 30
        ema_tl = _ema(c, 60)
        b_tl = 60
        n_mom, n_bb, shift_acc, n_vavg, n_vlunga = 20, 20, 2, 2, 60
        n_vora, min_vora, min_vlunga = 10, 5, 20

    vol = lr.rolling(n_vol, min_periods=min_vol).std().replace(0, np.nan)

    def norm(x, barre):  # rende confrontabili mercati diversi: quante "deviazioni tipiche" vale il movimento
        return np.tanh(x / (vol * np.sqrt(barre)))

    f["trend_breve"] = norm(np.log(c / _ema(c, n_tb)), n_tb)
    f["trend_medio"] = norm(np.log(c / ema_tm), b_tm)
    f["trend_lungo"] = norm(np.log(c / ema_tl), b_tl)
    f["momentum"] = norm(np.log(c / c.shift(n_mom)), n_mom)
    macd = _ema(c, 12) - _ema(c, 26)
    isto = macd - _ema(macd, 9)
    f["accelerazione"] = np.tanh((isto - isto.shift(shift_acc)) / (c * vol * 0.5))
    media, dev = c.rolling(n_bb).mean(), c.rolling(n_bb).std()
    z = (c - media) / dev.replace(0, np.nan)
    f["ipervenduto"] = -np.tanh(z / 2) * 0.6 + (50 - _rsi(c)) / 50 * 0.4
    massimo = h.rolling(n_mom, min_periods=min_vol).max().shift(1)
    minimo = l.rolling(n_mom, min_periods=min_vol).min().shift(1)
    f["breakout"] = (2 * (c - minimo) / (massimo - minimo).replace(0, np.nan) - 1).clip(-1.5, 1.5) / 1.5
    vm = v.rolling(n_mom, min_periods=min_vol).median()
    f["volume"] = np.tanh(np.log((v.rolling(n_vavg).mean() + 1) / (vm + 1))) if v.sum() > 0 else 0.0
    vol_ora = lr.rolling(n_vora, min_periods=min_vora).std()
    vol_lunga = lr.rolling(n_vlunga, min_periods=min_vlunga).std()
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
