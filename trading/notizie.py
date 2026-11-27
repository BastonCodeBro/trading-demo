"""Notizie e social: quanto sono positive o negative le notizie su un mercato (tutto gratis, senza chiavi).

Fonti:
  - Google News (RSS)            titoli delle ultime 48 ore da migliaia di testate di tutto il mondo
  - Yahoo Finance News           notizie finanziarie per azioni, indici, valute, materie prime, crypto
  - StockTwits                   social network della borsa: i messaggi sono marcati "Bullish" o "Bearish"
  - Crypto Fear & Greed Index    l'umore generale del mercato crypto (0 = paura estrema, 100 = avidità estrema)

Il punteggio va da -1 (notizie molto negative) a +1 (molto positive). I titoli vengono valutati con VADER,
un analizzatore di sentiment che gira in locale, arricchito con il vocabolario della finanza.
"""
import math
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from .universo import nome_simbolo

INTESTAZIONI = {"User-Agent": "Mozilla/5.0 (trading-demo, progetto educativo)"}
ORE_NOTIZIE = 48        # notizie considerate
MEZZA_VITA_ORE = 12     # una notizia di 12 ore fa pesa la metà di una appena uscita

# Parole della finanza che VADER da solo non conosce (scala da -4 a +4)
VOCABOLARIO_FINANZA = {
    "surge": 2.2, "surges": 2.2, "surged": 2.2, "soar": 2.4, "soars": 2.4, "soared": 2.4, "rally": 1.9,
    "rallies": 1.9, "rallied": 1.9, "jump": 1.4, "jumps": 1.4, "jumped": 1.4, "climb": 1.2, "climbs": 1.2,
    "gain": 1.3, "gains": 1.3, "rise": 1.1, "rises": 1.1, "beat": 1.3, "beats": 1.6, "record": 1.0,
    "bullish": 2.3, "upgrade": 1.9, "upgrades": 1.9, "upgraded": 1.9, "outperform": 1.7, "rebound": 1.5,
    "rebounds": 1.5, "recovery": 1.3, "breakout": 1.2, "boom": 1.8, "inflows": 1.2, "approval": 1.5,
    "plunge": -2.6, "plunges": -2.6, "plunged": -2.6, "plummet": -2.8, "plummets": -2.8, "crash": -3.0,
    "crashes": -3.0, "crashed": -3.0, "tumble": -2.2, "tumbles": -2.2, "tumbled": -2.2, "slump": -2.1,
    "slumps": -2.1, "drop": -1.3, "drops": -1.3, "dropped": -1.3, "fall": -1.2, "falls": -1.3, "fell": -1.3,
    "slide": -1.3, "slides": -1.3, "sink": -1.6, "sinks": -1.6, "sank": -1.6, "decline": -1.3,
    "declines": -1.3, "miss": -1.5, "misses": -1.6, "bearish": -2.3, "downgrade": -1.9, "downgrades": -1.9,
    "downgraded": -1.9, "underperform": -1.7, "lawsuit": -1.7, "probe": -1.3, "fraud": -2.8,
    "bankruptcy": -3.2, "layoffs": -1.7, "recession": -2.2, "selloff": -2.2, "sell-off": -2.2, "hack": -2.5,
    "hacked": -2.7, "exploit": -2.0, "outflows": -1.2, "default": -2.1, "tariffs": -0.9, "war": -1.9,
    "sanctions": -1.5, "crackdown": -1.8, "volatile": -0.6, "fears": -1.4, "warning": -1.3, "cut": -0.8,
}

QUERY_MATERIE_PRIME = {
    "GC=F": "gold price", "SI=F": "silver price", "PL=F": "platinum price", "PA=F": "palladium price",
    "HG=F": "copper price", "ALI=F": "aluminum price", "CL=F": "oil price WTI", "BZ=F": "Brent oil price",
    "NG=F": "natural gas price", "RB=F": "gasoline prices", "HO=F": "heating oil diesel prices",
    "ZC=F": "corn prices", "ZW=F": "wheat prices", "ZS=F": "soybean prices", "KC=F": "coffee prices",
    "SB=F": "sugar prices", "CC=F": "cocoa prices", "CT=F": "cotton prices", "OJ=F": "orange juice prices",
    "LE=F": "cattle prices", "HE=F": "hog prices",
}

_analizzatore = None


def analizzatore() -> SentimentIntensityAnalyzer:
    global _analizzatore
    if _analizzatore is None:
        _analizzatore = SentimentIntensityAnalyzer()
        _analizzatore.lexicon.update(VOCABOLARIO_FINANZA)
    return _analizzatore


def punteggio_titolo(titolo: str) -> float:
    return analizzatore().polarity_scores(titolo)["compound"]


# --------------------------------------------------------------------------- cosa cercare

def _pulisci(nome: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", nome).strip()


def query_notizie(simbolo: str, mercato: str) -> str | None:
    nome = _pulisci(nome_simbolo(simbolo))
    if mercato == "simulato":
        return None
    if mercato == "crypto":
        return f'"{nome}" crypto'
    if mercato == "materie_prime":
        return QUERY_MATERIE_PRIME.get(simbolo, nome)
    if mercato == "forex":
        s = simbolo.replace("=X", "")
        coppia = f"{s[:3]}/{s[3:]}" if len(s) == 6 else f"USD/{s}"
        return f'"{coppia}"'
    if mercato == "etf":
        return f'"{simbolo}" ETF'
    if mercato == "indici":
        return f'"{nome}"'
    return f'"{nome}" stock'


def simbolo_yahoo(simbolo: str, mercato: str) -> str | None:
    if mercato == "simulato":
        return None
    if mercato == "crypto":
        return simbolo.upper().replace("USDT", "-USD")
    return simbolo


def simbolo_stocktwits(simbolo: str, mercato: str) -> str | None:
    if mercato == "crypto":
        return simbolo.upper().replace("USDT", "") + ".X"
    if mercato in ("azioni_usa", "etf") or (mercato == "azioni_altre" and "." not in simbolo):
        return simbolo.replace("-", ".")
    return None


# --------------------------------------------------------------------------- fonti

def _google_news(query: str) -> list[dict]:
    r = requests.get("https://news.google.com/rss/search", headers=INTESTAZIONI, timeout=15,
                     params={"q": f"{query} when:2d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
    r.raise_for_status()
    out = []
    for item in ET.fromstring(r.content).iter("item"):
        titolo = item.findtext("title") or ""
        fonte = item.findtext("source") or ""
        if fonte and titolo.endswith(" - " + fonte):
            titolo = titolo[: -len(fonte) - 3]
        try:
            ts = parsedate_to_datetime(item.findtext("pubDate"))
        except Exception:
            continue
        out.append({"titolo": titolo.strip(), "fonte": fonte or "Google News", "link": item.findtext("link"), "ts": ts})
    return out[:40]


def _yahoo_news(simbolo: str) -> list[dict]:
    import yfinance as yf

    out = []
    for n in (yf.Ticker(simbolo).news or [])[:20]:
        c = n.get("content", n)
        try:
            ts = datetime.fromisoformat(c["pubDate"].replace("Z", "+00:00"))
        except Exception:
            continue
        out.append({"titolo": c.get("title", ""), "fonte": (c.get("provider") or {}).get("displayName", "Yahoo Finance"),
                    "link": (c.get("canonicalUrl") or {}).get("url"), "ts": ts})
    return out


def _stocktwits(simbolo: str) -> tuple[int, int]:
    r = requests.get(f"https://api.stocktwits.com/api/2/streams/symbol/{simbolo}.json", headers=INTESTAZIONI,
                     timeout=15)
    if r.status_code != 200:
        return 0, 0
    rialzo = ribasso = 0
    for m in r.json().get("messages", []):
        s = ((m.get("entities") or {}).get("sentiment") or {}).get("basic")
        rialzo += s == "Bullish"
        ribasso += s == "Bearish"
    return rialzo, ribasso


def paura_avidita_crypto() -> tuple[int, str] | None:
    try:
        d = requests.get("https://api.alternative.me/fng/?limit=1", timeout=10).json()["data"][0]
        return int(d["value"]), d["value_classification"]
    except Exception:
        return None


# --------------------------------------------------------------------------- punteggio

def analizza(simbolo: str, mercato: str) -> dict:
    """Raccoglie notizie e social su un mercato e calcola il punteggio di sentiment."""
    adesso = datetime.now(timezone.utc)
    titoli, visti = [], set()
    fonti = []
    q, ys = query_notizie(simbolo, mercato), simbolo_yahoo(simbolo, mercato)
    if q:
        fonti.append(lambda: _google_news(q))
    if ys:
        fonti.append(lambda: _yahoo_news(ys))
    for fonte in fonti:
        try:
            for n in fonte():
                chiave = n["titolo"].lower()[:80]
                eta = (adesso - n["ts"]).total_seconds() / 3600
                if n["titolo"] and chiave not in visti and 0 <= eta <= ORE_NOTIZIE:
                    visti.add(chiave)
                    titoli.append({**n, "punteggio": punteggio_titolo(n["titolo"]), "eta_ore": eta})
        except Exception:
            pass

    pesi = [0.5 ** (n["eta_ore"] / MEZZA_VITA_ORE) for n in titoli]
    notizie = sum(p * n["punteggio"] for p, n in zip(pesi, titoli)) / sum(pesi) if titoli else 0.0
    notizie *= len(titoli) / (len(titoli) + 4)  # poche notizie = meno fiducia

    rialzo = ribasso = 0
    st_simbolo = simbolo_stocktwits(simbolo, mercato)
    if st_simbolo:
        try:
            rialzo, ribasso = _stocktwits(st_simbolo)
        except Exception:
            pass
    n_social = rialzo + ribasso
    social = (rialzo - ribasso) / n_social * min(1.0, n_social / 15) if n_social >= 3 else None

    totale = 0.7 * notizie + 0.3 * social if social is not None else notizie
    return {
        "simbolo": simbolo, "mercato": mercato, "punteggio": max(-1.0, min(1.0, totale)),
        "notizie": notizie, "social": social, "n_notizie": len(titoli), "n_social": n_social,
        "social_rialzo": rialzo, "social_ribasso": ribasso,
        "titoli": sorted(titoli, key=lambda n: n["ts"], reverse=True),
    }


def analizza_molti(voci: list[tuple[str, str]], paralleli: int = 6) -> list[dict]:
    with ThreadPoolExecutor(max_workers=paralleli) as ex:
        return list(ex.map(lambda v: analizza(*v), voci))


def etichetta(punteggio: float | None) -> str:
    if punteggio is None or math.isnan(punteggio):
        return "—"
    if punteggio >= 0.25:
        return "😀 molto positive"
    if punteggio >= 0.08:
        return "🙂 positive"
    if punteggio > -0.08:
        return "😐 neutre"
    if punteggio > -0.25:
        return "🙁 negative"
    return "😟 molto negative"
