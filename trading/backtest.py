"""Backtest: prova una strategia sullo storico, con le stesse regole del bot (long e short).

Regole: il segnale calcolato alla chiusura di una candela viene eseguito all'apertura della successiva
(niente "sbirciate" nel futuro). Stop loss e take profit vengono controllati dentro ogni candela.
"""
import math

import numpy as np
import pandas as pd

from .dati import INTERVALLI
from .strategie import calcola_segnale

NOME = {1: "LONG", -1: "SHORT"}


def esegui_backtest(df: pd.DataFrame, strategia: str, parametri: dict | None = None, capitale: float = 10000.0,
                    commissione_pct: float = 0.1, slippage_pct: float = 0.05, stop_loss_pct: float = 0.0,
                    take_profit_pct: float = 0.0, intervallo: str = "1h", mercato: str = "crypto",
                    short: bool = True) -> dict:
    segnale, indicatori = calcola_segnale(df, strategia, parametri)
    if not short:
        segnale = segnale.clip(lower=0)
    fee, slip = commissione_pct / 100, slippage_pct / 100
    sl, tp = stop_loss_pct / 100, take_profit_pct / 100

    st = {"cash": capitale, "d": 0, "q": 0.0, "pm": 0.0, "ing": 0.0, "marg": 0.0}
    operazioni, equity = [], [capitale]
    sig, tempi = segnale.to_numpy(), df.index
    blocco = 0

    def apri(i, d, prezzo, motivo):
        p = prezzo * (1 + d * slip)
        q = st["cash"] / (p * (1 + fee))
        st.update(d=d, q=q, pm=p * (1 + d * fee), ing=p, marg=st["cash"], cash=0.0)
        operazioni.append({"ts": tempi[i], "azione": f"APRI {NOME[d]}", "prezzo": p, "quantita": q,
                           "pnl": None, "motivo": motivo})

    def chiudi(i, prezzo, motivo):
        d, q = st["d"], st["q"]
        p = prezzo * (1 - d * slip)
        pnl = d * q * (p - st["pm"]) - q * p * fee
        rientro = max(st["marg"] + pnl, 0.0)
        operazioni.append({"ts": tempi[i], "azione": f"CHIUDI {NOME[d]}", "prezzo": p, "quantita": q,
                           "pnl": rientro - st["marg"], "motivo": motivo})
        st.update(cash=rientro, d=0, q=0.0)

    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    for i in range(1, len(df)):
        voglio = sig[i - 1]
        if voglio != blocco:
            blocco = 0  # dopo uno stop si rientra nello stesso verso solo con un nuovo segnale
        if st["d"] != 0 and voglio != st["d"]:
            chiudi(i, o[i], "segnale")
        if st["d"] == 0 and voglio != 0 and voglio != blocco and st["cash"] > 1:
            apri(i, int(voglio), o[i], "segnale")
        d = st["d"]
        if d != 0:
            ing = st["ing"]
            peggiore, migliore = (l[i], h[i]) if d == 1 else (h[i], l[i])
            stop = ing * (1 - d * sl) if sl > 0 else None
            target = ing * (1 + d * tp) if tp > 0 else None
            if stop is not None and d * (peggiore - stop) <= 0:
                chiudi(i, stop if d * (o[i] - stop) > 0 else o[i], "stop loss")
                blocco = d
            elif target is not None and d * (migliore - target) >= 0:
                chiudi(i, target if d * (target - o[i]) > 0 else o[i], "take profit")
                blocco = d
            elif st["marg"] + d * st["q"] * (c[i] - st["pm"]) <= 0:
                chiudi(i, c[i], "liquidazione")
        if st["d"] == 0:
            equity.append(st["cash"])
        else:
            equity.append(st["marg"] + st["d"] * st["q"] * (c[i] - st["pm"]))

    equity = pd.Series(equity, index=df.index)
    op = pd.DataFrame(operazioni, columns=["ts", "azione", "prezzo", "quantita", "pnl", "motivo"])
    return {
        "equity": equity,
        "buy_hold": capitale * df.close / df.close.iloc[0],
        "operazioni": op,
        "segnale": segnale,
        "indicatori": indicatori,
        "statistiche": statistiche(equity, op, df, capitale, intervallo, mercato),
    }


def statistiche(equity: pd.Series, op: pd.DataFrame, df: pd.DataFrame, capitale: float,
                intervallo: str, mercato: str) -> dict:
    pnl = op["pnl"].dropna().astype(float)
    vinte, perse = pnl[pnl > 0], pnl[pnl <= 0]
    picco = equity.cummax()
    drawdown = ((equity - picco) / picco).min() * 100

    passo = INTERVALLI[intervallo]
    if mercato in ("crypto", "simulato"):
        periodi_anno = 365 * 86400 / passo
    else:
        periodi_anno = 252 * (1 if passo >= 86400 else 6.5 * 3600 / passo)
    rend = equity.pct_change().dropna()
    sharpe = float(rend.mean() / rend.std() * math.sqrt(periodi_anno)) if rend.std() > 0 else 0.0
    short = int((op["azione"] == "APRI SHORT").sum()) if not op.empty else 0

    return {
        "Rendimento strategia %": (equity.iloc[-1] / capitale - 1) * 100,
        "Buy & hold %": (df.close.iloc[-1] / df.close.iloc[0] - 1) * 100,
        "Capitale finale $": equity.iloc[-1],
        "Max drawdown %": drawdown,
        "Operazioni chiuse": int(len(pnl)),
        "Di cui short": short,
        "Win rate %": (len(vinte) / len(pnl) * 100) if len(pnl) else 0.0,
        "Profit factor": (vinte.sum() / -perse.sum()) if len(perse) and perse.sum() < 0 else (np.inf if len(vinte) else 0.0),
        "Sharpe": sharpe,
    }
