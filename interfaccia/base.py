"""Dati, collegamento con GitHub e stile grafico condivisi da tutte le pagine della dashboard."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from trading.broker import Broker, Sistema
from trading.config import BASE, BOT_LOG, DATI_DIR, carica_config, db_portafoglio
from trading.dati import scarica_candele
from trading.notizie import analizza
from trading.strategie import STRATEGIE
from trading.universo import CATEGORIE, universo_attivo
from trading.utenti import (carica_giocatori_locali, come_portafoglio, crea_profilo, profilo_pubblico,
                            slug_giocatore, verifica_password)

GIOCATORI_DIR = BASE / "giocatori"

VERDE, ROSSO, VIOLA, AZZURRO, GRIGIO = "#22c55e", "#f43f5e", "#7c6cff", "#22d3ee", "#8b93a7"
PALETTE = ["#7c6cff", "#22d3ee", "#f59e0b", "#f43f5e", "#22c55e", "#ec4899", "#a3e635", "#60a5fa"]
FRECCIA = {1: "🟢 Rialzo (long)", -1: "🔴 Ribasso (short)"}
SEGNALE = {1: "🟢 rialzo", -1: "🔴 ribasso", 0: "⚪ neutro"}


def cfg() -> dict:
    return carica_config()


def remoto() -> str:
    """Indirizzo dei dati nel cloud (vuoto = bot sul PC)."""
    return (os.environ.get("DATI_REMOTI") or cfg().get("dati_remoti") or "").rstrip("/")


def sul_web() -> bool:
    """True quando la dashboard gira sul sito (Streamlit Cloud): lì si può solo guardare, tranne gli ordini."""
    return bool(os.environ.get("DATI_REMOTI")) or str(BASE).startswith("/mount/src")


# --------------------------------------------------------------------------- GitHub

def segreto(nome: str) -> str | None:
    if os.environ.get(nome):
        return os.environ[nome]
    try:
        return st.secrets.get(nome)
    except Exception:
        return None


def parti_remoto() -> list[str]:
    """https://raw.githubusercontent.com/UTENTE/REPO/RAMO/CARTELLA -> [UTENTE, REPO, RAMO, CARTELLA]"""
    p = remoto().split("/")
    return [p[3], p[4], p[5], "/".join(p[6:])] if len(p) > 6 else []


def repo_github() -> str:
    p = parti_remoto()
    return f"{p[0]}/{p[1]}" if p else ""


def github_api(metodo: str, percorso: str, corpo: dict | None = None):
    """API di GitHub: con il token dei Secrets (sul sito) oppure con il comando gh già collegato (sul PC)."""
    token = segreto("GITHUB_TOKEN")
    if token:
        r = requests.request(metodo, f"https://api.github.com/{percorso}", json=corpo, timeout=30,
                             headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        if r.status_code >= 400:
            raise RuntimeError(f"GitHub ha risposto {r.status_code}: {r.json().get('message', r.text)[:200]}")
        return r.json()
    r = subprocess.run(["gh", "api", "-X", metodo, percorso, "--input", "-"], input=json.dumps(corpo or {}),
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300])
    return json.loads(r.stdout or "null")


def pubblica_config() -> str | None:
    """Invia config.json a GitHub, così il bot nel cloud usa le nuove impostazioni. None = tutto ok."""
    passi = [["git", "add", "config.json"], ["git", "commit", "-m", "Aggiorna impostazioni dalla dashboard"],
             ["git", "pull", "--rebase"], ["git", "push"]]
    for passo in passi:
        r = subprocess.run(passo, cwd=BASE, capture_output=True, text=True, timeout=90)
        if r.returncode != 0 and not (passo[1] == "commit" and "nothing to commit" in r.stdout):
            return (r.stderr or r.stdout).strip()
    return None


# --------------------------------------------------------------------------- dati dei portafogli

@st.cache_data(ttl=60, show_spinner=False)
def scarica_remoti(url: str, ids: tuple) -> str:
    radice = Path(tempfile.gettempdir()) / "trading_demo_remoto"
    adesso = int(time.time())
    for vecchia in radice.glob("*"):  # pulizia delle copie precedenti
        if vecchia.name.isdigit() and int(vecchia.name) < adesso - 600:
            shutil.rmtree(vecchia, ignore_errors=True)
    cartella = radice / str(adesso)
    cartella.mkdir(parents=True, exist_ok=True)
    token, p = segreto("GITHUB_TOKEN"), parti_remoto()
    for nome in ["sistema.db"] + [f"portafoglio_{i}.db" for i in ids]:
        r = None
        if token and p:  # API di GitHub: dati freschi, senza la cache di qualche minuto di raw.githubusercontent
            r = requests.get(f"https://api.github.com/repos/{p[0]}/{p[1]}/contents/{p[3]}/{nome}?ref={p[2]}",
                             headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw"},
                             timeout=30)
        if r is None or r.status_code not in (200, 404):  # senza token, o token non valido: indirizzo pubblico
            r = requests.get(f"{url}/{nome}", timeout=30)
        if r.status_code == 404:
            continue  # portafoglio non ancora creato dal bot
        r.raise_for_status()
        (cartella / nome).write_bytes(r.content)
    return str(cartella)


def cartella_dati() -> Path:
    if not remoto():
        return DATI_DIR
    try:
        return Path(scarica_remoti(remoto(), tuple(p["id"] for p in portafogli())))
    except Exception as e:
        st.error(f"Non riesco a leggere i dati dal cloud ({e}). Riprova tra poco.")
        st.stop()


def sistema() -> Sistema:
    return Sistema(cartella_dati() / "sistema.db", nome="bot")


def broker_di(p: dict) -> Broker:
    return Broker(db_portafoglio(p["id"], cartella_dati()), p["capitale"], nome=p["nome"])


def scrittura_remota_attiva() -> bool:
    """True se è possibile registrare giocatori e inviare ordini (in locale sempre, sul sito serve GITHUB_TOKEN)."""
    return (not sul_web()) or bool(segreto("GITHUB_TOKEN"))


@st.cache_data(ttl=20, show_spinner=False)
def elenco_giocatori_remoto(url: str) -> list[dict]:
    """Legge il roster pubblico dei giocatori dal ramo dati e gli eventuali nuovi iscritti sul ramo ordini."""
    token, p = segreto("GITHUB_TOKEN"), parti_remoto()
    mappa: dict[str, dict] = {}
    r = None
    try:
        if token and p:
            r = requests.get(f"https://api.github.com/repos/{p[0]}/{p[1]}/contents/{p[3]}/giocatori.json?ref={p[2]}",
                             headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw"},
                             timeout=15)
        if r is None or r.status_code not in (200, 404):
            r = requests.get(f"{url}/giocatori.json", timeout=15)
        if r.status_code == 200:
            for g in r.json():
                if isinstance(g, dict) and g.get("id"):
                    mappa[g["id"]] = profilo_pubblico(g)
    except Exception:
        pass

    if token and p:
        try:
            r_dir = requests.get(f"https://api.github.com/repos/{p[0]}/{p[1]}/contents/giocatori?ref=ordini",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                                 timeout=15)
            if r_dir.status_code == 200:
                for item in r_dir.json():
                    nome_f = item.get("name", "")
                    if not nome_f.endswith(".json"):
                        continue
                    gid = nome_f[:-5]
                    if gid in mappa:
                        continue
                    r_u = requests.get(
                        f"https://api.github.com/repos/{p[0]}/{p[1]}/contents/giocatori/{nome_f}?ref=ordini",
                        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw"},
                        timeout=15,
                    )
                    if r_u.status_code == 200:
                        g = r_u.json()
                        if isinstance(g, dict) and g.get("id"):
                            mappa[g["id"]] = profilo_pubblico(g)
        except Exception:
            pass
    out = list(mappa.values())
    out.sort(key=lambda x: (x.get("creato") or "", x["id"]))
    return out


def giocatori_registrati() -> list[dict]:
    if not remoto():
        return carica_giocatori_locali(GIOCATORI_DIR, solo_pubblici=True)
    mappa = {g["id"]: g for g in elenco_giocatori_remoto(remoto())}
    for g in st.session_state.get("giocatori_sessione", []):
        if isinstance(g, dict) and g.get("id") and g["id"] not in mappa:
            mappa[g["id"]] = profilo_pubblico(g)
    out = list(mappa.values())
    out.sort(key=lambda x: (x.get("creato") or "", x["id"]))
    return out


def carica_profilo_completo(gid: str) -> dict | None:
    if not remoto():
        f = GIOCATORI_DIR / f"{gid}.json"
        if not f.exists():
            return None
        return json.loads(f.read_text(encoding="utf-8"))
    token, p = segreto("GITHUB_TOKEN"), parti_remoto()
    r = None
    if token and p:
        r = requests.get(f"https://api.github.com/repos/{p[0]}/{p[1]}/contents/giocatori/{gid}.json?ref=ordini",
                         headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw"},
                         timeout=15)
    elif p:
        r = requests.get(f"https://raw.githubusercontent.com/{p[0]}/{p[1]}/ordini/giocatori/{gid}.json", timeout=15)
    if r is None or r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def registra_giocatore(nome: str, emoji: str, password: str) -> dict:
    profilo = crea_profilo(nome, emoji, password)
    gid = profilo["id"]
    if not remoto():
        GIOCATORI_DIR.mkdir(parents=True, exist_ok=True)
        dest = GIOCATORI_DIR / f"{gid}.json"
        if dest.exists():
            raise ValueError("Questo nome giocatore è già stato preso: scegline un altro.")
        dest.write_text(json.dumps(profilo, ensure_ascii=False, indent=1), encoding="utf-8")
        Broker(db_portafoglio(gid), profilo["capitale"], nome=f"{profilo['emoji']} {profilo['nome']}")
        return profilo_pubblico(profilo)

    if not scrittura_remota_attiva():
        raise RuntimeError("Le registrazioni dal sito richiedono GITHUB_TOKEN nei Secrets di Streamlit.")
    if carica_profilo_completo(gid) is not None:
        raise ValueError("Questo nome giocatore è già stato preso: scegline un altro.")
    contenuto = base64.b64encode(json.dumps(profilo, ensure_ascii=False, indent=1).encode()).decode()
    github_api("PUT", f"repos/{repo_github()}/contents/giocatori/{gid}.json",
               {"message": f"Nuovo giocatore: {profilo['nome']}", "content": contenuto, "branch": "ordini"})
    pub = profilo_pubblico(profilo)
    st.session_state.setdefault("giocatori_sessione", []).append(pub)
    elenco_giocatori_remoto.clear()
    scarica_remoti.clear()
    return pub


def accedi_giocatore(nome: str, password: str) -> dict:
    try:
        gid = slug_giocatore(nome)
    except ValueError as e:
        raise ValueError("Nome giocatore o password sbagliati.") from e
    profilo = carica_profilo_completo(gid)
    if not profilo or not verifica_password(password, profilo.get("salt", ""), profilo.get("password_hash", "")):
        raise ValueError("Nome giocatore o password sbagliati.")
    pub = profilo_pubblico(profilo)
    if remoto():
        esistenti = {g["id"] for g in st.session_state.get("giocatori_sessione", [])}
        if pub["id"] not in esistenti:
            st.session_state.setdefault("giocatori_sessione", []).append(pub)
    return pub


def portafogli() -> list[dict]:
    base = list(cfg()["portafogli"])
    esistenti = {p["id"] for p in base}
    extra = [come_portafoglio(g) for g in giocatori_registrati() if g["id"] not in esistenti]
    return base + extra


@st.cache_data(ttl=300, show_spinner="Scarico i prezzi…")
def candele(simbolo: str, mercato: str, intervallo: str, n: int) -> pd.DataFrame:
    return scarica_candele(simbolo, mercato, intervallo, n)


@st.cache_data(ttl=1800, show_spinner="Leggo notizie e social…")
def analisi_notizie(simbolo: str, mercato: str) -> dict:
    return analizza(simbolo, mercato)


# --------------------------------------------------------------------------- bot

def stato_bot() -> tuple[str, str]:
    """(testo, colore) da mostrare in alto in ogni pagina."""
    s = sistema()
    if remoto():
        ultimo = s.get_meta("ultimo_ciclo", "")
        if not ultimo:
            return "Bot nel cloud: in attesa del primo giro", "orange"
        minuti = (datetime.now(timezone.utc) - datetime.fromisoformat(ultimo)).total_seconds() / 60
        if minuti < 45:
            return f"Bot attivo nel cloud · ultimo giro {minuti:.0f} min fa", "green"
        return f"Bot nel cloud in ritardo · ultimo giro {minuti / 60:.1f} ore fa", "orange"
    hb = s.get_meta("bot_heartbeat", "")
    if hb and (datetime.now(timezone.utc) - datetime.fromisoformat(hb)).total_seconds() < max(300, 2 * cfg()["ciclo_secondi"]):
        return "Bot attivo sul PC", "green"
    return "Bot fermo", "red"


def avvia_bot() -> None:
    BOT_LOG.parent.mkdir(exist_ok=True)
    log = open(BOT_LOG, "a", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    subprocess.Popen([sys.executable, "-u", str(BASE / "bot.py")], cwd=BASE, stdout=log,
                     stderr=subprocess.STDOUT, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    sistema().set_meta("bot_stop", 0)
    sistema().set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())


# --------------------------------------------------------------------------- testi e numeri

def dollari(x: float, decimali: int = 2) -> str:
    return f"{x:,.{decimali}f} $".replace(",", "X").replace(".", ",").replace("X", ".")


def nome_strategia(k: str) -> str:
    if k == "manuale":
        return "🎮 Manuale (giochi tu)"
    if k == "giocatore":
        return "👤 Giocatore"
    return STRATEGIE[k]["nome"] if k in STRATEGIE else k


def nome_mercato(k: str) -> str:
    return CATEGORIE[k]["nome"] if k in CATEGORIE else k


def n_mercati() -> int:
    return len(universo_attivo(cfg()))


# --------------------------------------------------------------------------- stile

CSS = """
<style>
/* spazi più ariosi e niente elementi tecnici di Streamlit */
.block-container {padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1360px;}
#MainMenu, footer, .stAppDeployButton {visibility: hidden;}

/* intestazione di pagina */
.td-hero {display:flex; flex-wrap:wrap; gap:1rem; align-items:center; padding:1.1rem 1.4rem; margin-bottom:1rem;
  border-radius:24px; border:1px solid #263048;
  background: radial-gradient(1200px 200px at 0% 0%, rgba(124,108,255,.22), transparent 60%),
              linear-gradient(135deg, #151b2c 0%, #10172a 100%);}
.td-hero .td-icona {font-size:2.2rem; width:3.6rem; height:3.6rem; display:flex; align-items:center;
  justify-content:center; border-radius:18px; background:rgba(124,108,255,.18); flex-shrink:0;}
.td-hero > div:nth-child(2) {flex:1 1 220px; min-width:0;}
.td-hero h1 {font-size:1.7rem !important; margin:0 !important; padding:0 !important; line-height:1.2;}
.td-hero p {margin:.25rem 0 0 0; color:#a9b1c6; font-size:.95rem;}
.td-hero .td-destra {margin-left:auto; text-align:right; max-width:100%;}

/* pillole di stato */
.td-chip {display:inline-flex; align-items:center; gap:.45rem; padding:.38rem .85rem; border-radius:999px;
  font-size:.85rem; font-weight:600; border:1px solid transparent; white-space:nowrap;}
.td-chip .td-punto {width:.55rem; height:.55rem; border-radius:50%; background:currentColor;
  box-shadow:0 0 0 4px rgba(255,255,255,.06);}
.td-green  {color:#4ade80; background:rgba(34,197,94,.12);  border-color:rgba(34,197,94,.3);}
.td-red    {color:#fb7185; background:rgba(244,63,94,.12);  border-color:rgba(244,63,94,.3);}
.td-orange {color:#fbbf24; background:rgba(245,158,11,.12); border-color:rgba(245,158,11,.3);}
.td-violet {color:#c4b5fd; background:rgba(124,108,255,.14); border-color:rgba(124,108,255,.35);}
.td-chips {display:flex; flex-wrap:wrap; gap:.35rem; margin-top:.35rem;}

/* schede con bordo: leggera ombra */
[data-testid="stVerticalBlockBorderWrapper"], .stVerticalBlock[data-border="true"]
  {box-shadow: 0 8px 24px rgba(0,0,0,.18);}
[data-testid="stMetric"] {background: linear-gradient(180deg, rgba(124,108,255,.06), transparent);}

/* titoletti di sezione */
.td-sezione {font-size:1.05rem; font-weight:700; margin:.4rem 0 .2rem 0;}
.td-nota {color:#8b93a7; font-size:.85rem;}

/* telefono / schermi stretti */
@media (max-width: 640px) {
  .block-container {padding-top: 3.5rem; padding-left: .8rem; padding-right: .8rem;}
  .td-hero {flex-wrap: wrap; padding: .9rem 1rem; gap: .65rem; border-radius: 18px;}
  .td-hero .td-icona {font-size: 1.6rem; width: 2.8rem; height: 2.8rem; border-radius: 14px;}
  .td-hero h1 {font-size: 1.35rem !important;}
  .td-hero .td-destra {margin-left: 0; text-align: left; width: 100%;}
  .td-chip {font-size: .78rem; padding: .3rem .68rem; white-space: normal;}
}
</style>
"""


def applica_stile() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def chip(testo: str, colore: str = "violet") -> str:
    return f'<span class="td-chip td-{colore}"><span class="td-punto"></span>{testo}</span>'


def intestazione(icona: str, titolo: str, sottotitolo: str) -> None:
    testo, colore = stato_bot()
    st.markdown(
        f'<div class="td-hero"><div class="td-icona">{icona}</div>'
        f'<div><h1>{titolo}</h1><p>{sottotitolo}</p></div>'
        f'<div class="td-destra">{chip(testo, colore)}</div></div>',
        unsafe_allow_html=True)


def sezione(testo: str, nota: str = "") -> None:
    st.markdown(f'<div class="td-sezione">{testo}</div>' + (f'<div class="td-nota">{nota}</div>' if nota else ""),
                unsafe_allow_html=True)


def stile_grafico(fig, altezza: int = 320):
    fig.update_layout(
        height=altezza, margin=dict(l=8, r=8, t=30, b=8), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(family="Inter, sans-serif", color="#c7cde0", size=12),
        legend=dict(orientation="h", y=1.08, x=0, bgcolor="rgba(0,0,0,0)"), hovermode="x unified",
        hoverlabel=dict(bgcolor="#151b2c", bordercolor="#263048", font=dict(family="Inter")),
    )
    fig.update_xaxes(gridcolor="rgba(255,255,255,.05)", zeroline=False, showline=False)
    fig.update_yaxes(gridcolor="rgba(255,255,255,.06)", zeroline=False, showline=False)
    return fig
