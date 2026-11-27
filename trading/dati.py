"""Dati di mercato gratuiti, senza chiavi API.

- crypto        -> API pubblica Binance (fallback: Yahoo Finance)
- azioni, indici, forex, materie_prime -> Yahoo Finance (yfinance)
- simulato      -> prezzi sintetici generati in locale (funziona anche offline)
"""
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

INTERVALLI = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}

# Limite massimo di storico intraday che Yahoo concede, in giorni
_YAHOO_MAX_GIORNI = {"1m": 7, "5m": 59, "15m": 59, "1h": 729, "4h": 729, "1d": 100000}

COLONNE = ["open", "high", "low", "close", "volume"]


def scarica_candele(simbolo: str, mercato: str, intervallo: str = "1h", limite: int = 300) -> pd.DataFrame:
    """Restituisce un DataFrame OHLCV indicizzato per data (UTC), dalla più vecchia alla più recente.

    L'ultima candela può essere ancora "in corso".
    """
    if intervallo not in INTERVALLI:
        raise ValueError(f"Intervallo non supportato: {intervallo}")
    if mercato == "simulato":
        df = _simulato(simbolo, intervallo, limite)
    elif mercato == "crypto":
        try:
            df = _binance(simbolo, intervallo, limite)
        except Exception:
            df = _yahoo(_crypto_su_yahoo(simbolo), intervallo, limite)
    else:
        df = _yahoo(simbolo, intervallo, limite)
    df = df.dropna(subset=["close"])
    if df.empty:
        raise RuntimeError(f"Nessun dato per {simbolo}")
    return df.tail(limite)


def scarica_molti(voci: list[tuple[str, str]], intervallo: str = "1h", limite: int = 300):
    """Scarica tanti mercati in una volta. Restituisce (dati, errori): simbolo -> DataFrame / messaggio."""
    dati, errori = {}, {}
    crypto = [s for s, m in voci if m == "crypto"]
    simulati = [s for s, m in voci if m == "simulato"]
    yahoo = [s for s, m in voci if m not in ("crypto", "simulato")]

    for s in simulati:
        dati[s] = _simulato(s, intervallo, limite)

    with ThreadPoolExecutor(max_workers=8) as ex:
        futuri = {ex.submit(scarica_candele, s, "crypto", intervallo, limite): s for s in crypto}
        for f in futuri:
            try:
                dati[futuri[f]] = f.result()
            except Exception as e:
                errori[futuri[f]] = str(e)

    for i in range(0, len(yahoo), 40):
        blocco = yahoo[i:i + 40]
        try:
            d, e = _yahoo_blocco(blocco, intervallo, limite)
            dati.update(d)
            errori.update(e)
        except Exception as e:
            for s in blocco:
                errori[s] = str(e)

    # secondo tentativo, uno alla volta, per gli errori di rete temporanei
    for s in [s for s in errori if s in yahoo][:20]:
        try:
            dati[s] = _yahoo(s, intervallo, limite).tail(limite)
            del errori[s]
        except Exception:
            pass
    return dati, errori


def mercato_aperto(df: pd.DataFrame, intervallo: str, mercato: str) -> bool:
    """Un mercato è considerato chiuso se l'ultima candela è troppo vecchia (weekend, notte, festivi)."""
    if mercato in ("crypto", "simulato"):
        return True
    passo = INTERVALLI[intervallo]
    eta = (datetime.now(timezone.utc) - df.index[-1].to_pydatetime()).total_seconds()
    soglia = 4 * 86400 if passo >= 86400 else max(3 * passo, 3600)
    return eta <= soglia


# --------------------------------------------------------------------------- Binance

# data-api.binance.vision è il server pubblico di Binance per i soli prezzi: funziona anche dai server
# cloud americani (es. GitHub Actions), dove api.binance.com è bloccato.
BINANCE_URL = ["https://data-api.binance.vision/api/v3/klines", "https://api.binance.com/api/v3/klines"]


def _binance(simbolo: str, intervallo: str, limite: int) -> pd.DataFrame:
    errore = None
    for url in BINANCE_URL:
        try:
            return _binance_da(url, simbolo, intervallo, limite)
        except Exception as e:
            errore = e
    raise errore


def _binance_da(url: str, simbolo: str, intervallo: str, limite: int) -> pd.DataFrame:
    righe, fine = [], None
    while len(righe) < limite:
        n = min(1000, limite - len(righe))
        params = {"symbol": simbolo.upper(), "interval": intervallo, "limit": n}
        if fine is not None:
            params["endTime"] = fine
        r = requests.get(url, params=params, timeout=10)
        r.raise_for_status()
        blocco = r.json()
        if not blocco:
            break
        righe = blocco + righe
        fine = blocco[0][0] - 1
        if len(blocco) < n:
            break
    df = pd.DataFrame([r[:6] for r in righe], columns=["t"] + COLONNE)
    df.index = pd.to_datetime(df.pop("t"), unit="ms", utc=True)
    return df.astype(float)


def _crypto_su_yahoo(simbolo: str) -> str:
    s = simbolo.upper()
    for q in ("USDT", "USDC", "BUSD", "USD"):
        if s.endswith(q):
            return s[: -len(q)] + "-USD"
    return s


# --------------------------------------------------------------------------- Yahoo

def _periodo_yahoo(intervallo: str, limite: int) -> tuple[str, str]:
    passo = INTERVALLI[intervallo]
    yf_int = "1h" if intervallo == "4h" else intervallo
    if passo >= 86400:
        giorni = int(limite * 1.6) + 10
    else:
        # le borse sono aperte ~7h al giorno, 5 giorni su 7: chiediamo più storico del necessario
        giorni = int(limite * passo / 86400 * 5) + 5
    return f"{min(giorni, _YAHOO_MAX_GIORNI[intervallo])}d", yf_int


def _pulisci_yahoo(df: pd.DataFrame, intervallo: str) -> pd.DataFrame:
    df = df.rename(columns=str.lower)[COLONNE].dropna(subset=["close"])
    df.index = pd.to_datetime(df.index, utc=True)
    if intervallo == "4h":
        df = df.resample("4h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna(subset=["close"])
    return df.fillna({"volume": 0}).astype(float)


def _yahoo(simbolo: str, intervallo: str, limite: int) -> pd.DataFrame:
    import yfinance as yf  # import lento, lo carichiamo solo se serve

    periodo, yf_int = _periodo_yahoo(intervallo, limite)
    df = yf.Ticker(simbolo).history(period=periodo, interval=yf_int, auto_adjust=True)
    if df is None or df.empty:
        raise RuntimeError(f"Yahoo non ha restituito dati per {simbolo}")
    return _pulisci_yahoo(df, intervallo)


def _yahoo_blocco(simboli: list[str], intervallo: str, limite: int):
    import yfinance as yf

    periodo, yf_int = _periodo_yahoo(intervallo, limite)
    grezzo = yf.download(simboli, period=periodo, interval=yf_int, group_by="ticker", auto_adjust=True,
                         threads=True, progress=False)
    dati, errori = {}, {}
    for s in simboli:
        try:
            sub = grezzo[s] if isinstance(grezzo.columns, pd.MultiIndex) else grezzo
            sub = _pulisci_yahoo(sub, intervallo)
            if sub.empty:
                raise RuntimeError("nessun dato")
            dati[s] = sub.tail(limite)
        except Exception as e:
            errori[s] = f"Yahoo: {e}"
    return dati, errori


# --------------------------------------------------------------------------- Simulato

def _simulato(simbolo: str, intervallo: str, limite: int) -> pd.DataFrame:
    """Prezzi sintetici deterministici: lo stesso simbolo dà sempre la stessa storia e si muove nel tempo."""
    passo = INTERVALLI[intervallo]
    seme = zlib.crc32(simbolo.encode())
    k_ora = int(time.time() // passo)
    k = np.arange(k_ora - limite + 1, k_ora + 1)
    fase = (seme % 1000) / 100
    base = 50 + seme % 200
    onde = 0.18 * np.sin(k / 97 + fase) + 0.07 * np.sin(k / 23 + 2 * fase) + 0.025 * np.sin(k / 5.3 + 3 * fase)
    rumore = np.array([np.random.default_rng([seme, int(x)]).normal(0, 0.004, 2) for x in k])
    close = base * np.exp(onde + rumore[:, 0])
    open_ = np.concatenate([[close[0]], close[:-1]])
    ampiezza = np.abs(rumore[:, 1]) + 0.001
    df = pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) * (1 + ampiezza),
            "low": np.minimum(open_, close) * (1 - ampiezza),
            "close": close,
            "volume": 1000 + (seme % 500) * np.abs(rumore[:, 1]) * 1000,
        },
        index=pd.to_datetime(k * passo, unit="s", utc=True),
    )
    return df
