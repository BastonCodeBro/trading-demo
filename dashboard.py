"""Dashboard web della piattaforma DEMO.  Avvio:  streamlit run dashboard.py"""
import base64
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

from trading.backtest import esegui_backtest
from trading.broker import Broker, Sistema, valore_posizione
from trading.config import BASE, BOT_LOG, DATI_DIR, carica_config, db_portafoglio, salva_config
from trading.dati import INTERVALLI, mercato_aperto, scarica_candele
from trading.strategie import STRATEGIE, parametri_completi
from trading.universo import CATEGORIE, MERCATI, nome_simbolo, universo_attivo

st.set_page_config(page_title="Trading Demo", page_icon="📈", layout="wide")

VERDE, ROSSO, BLU, GRIGIO = "#22c55e", "#ef4444", "#3b82f6", "#9ca3af"
PALETTE = ["#3b82f6", "#f59e0b", "#a855f7", "#ef4444", "#22c55e", "#ec4899", "#14b8a6", "#eab308"]
FRECCIA = {1: "🟢 LONG", -1: "🔴 SHORT"}
SEGNALE = {1: "🟢 rialzo", -1: "🔴 ribasso", 0: "⚪ neutro"}

cfg = carica_config()

# Modalità cloud: il bot gira su GitHub Actions e i dati dei portafogli si leggono da GitHub.
#  - sul sito (Streamlit Cloud) l'indirizzo arriva dal segreto DATI_REMOTI: sola lettura
#  - sul PC arriva da config.json ("dati_remoti"): le impostazioni salvate vengono inviate a GitHub
REMOTO = (os.environ.get("DATI_REMOTI") or cfg.get("dati_remoti") or "").rstrip("/")
SUL_WEB = bool(os.environ.get("DATI_REMOTI")) or str(BASE).startswith("/mount/src")  # Streamlit Cloud


def segreto(nome: str) -> str | None:
    """Legge un segreto: variabile d'ambiente oppure Secrets di Streamlit (sul sito)."""
    if os.environ.get(nome):
        return os.environ[nome]
    try:
        return st.secrets.get(nome)
    except Exception:
        return None


def parti_remoto() -> list[str]:
    """https://raw.githubusercontent.com/UTENTE/REPO/RAMO/CARTELLA -> [UTENTE, REPO, RAMO, CARTELLA]"""
    p = REMOTO.split("/")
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
    if not REMOTO:
        return DATI_DIR
    try:
        return Path(scarica_remoti(REMOTO, tuple(p["id"] for p in cfg["portafogli"])))
    except Exception as e:
        st.error(f"Non riesco a leggere i dati dal cloud ({e}). Riprova tra poco.")
        st.stop()


def sistema() -> Sistema:
    return Sistema(cartella_dati() / "sistema.db", nome="bot")


def pagina_github() -> str:
    """https://raw.githubusercontent.com/UTENTE/REPO/... -> https://github.com/UTENTE/REPO"""
    parti = REMOTO.split("/")
    return f"https://github.com/{parti[3]}/{parti[4]}" if len(parti) > 4 else ""


def pubblica_config() -> str | None:
    """Invia config.json a GitHub, così il bot nel cloud usa le nuove impostazioni. None = tutto ok."""
    passi = [["git", "add", "config.json"], ["git", "commit", "-m", "Aggiorna impostazioni dalla dashboard"],
             ["git", "pull", "--rebase"], ["git", "push"]]
    for passo in passi:
        r = subprocess.run(passo, cwd=BASE, capture_output=True, text=True, timeout=90)
        if r.returncode != 0 and not (passo[1] == "commit" and "nothing to commit" in r.stdout):
            return (r.stderr or r.stdout).strip()
    return None


def dollari(x: float) -> str:
    return f"{x:,.2f} $".replace(",", "X").replace(".", ",").replace("X", ".")


def nome_strategia(k: str) -> str:
    if k == "manuale":
        return "🎮 Manuale (giochi tu)"
    return STRATEGIE[k]["nome"] if k in STRATEGIE else k


def nome_mercato(k: str) -> str:
    return CATEGORIE[k]["nome"] if k in CATEGORIE else k


def broker_di(p: dict) -> Broker:
    return Broker(db_portafoglio(p["id"], cartella_dati()), p["capitale"], nome=p["nome"])


@st.cache_data(ttl=300, show_spinner="Scarico i dati di mercato…")
def candele(simbolo: str, mercato: str, intervallo: str, n: int) -> pd.DataFrame:
    return scarica_candele(simbolo, mercato, intervallo, n)


# --------------------------------------------------------------------------- bot

def bot_attivo() -> bool:
    hb = sistema().get_meta("bot_heartbeat", "")
    if not hb:
        return False
    eta = (datetime.now(timezone.utc) - datetime.fromisoformat(hb)).total_seconds()
    return eta < max(300, 2 * cfg["ciclo_secondi"])


def avvia_bot() -> None:
    BOT_LOG.parent.mkdir(exist_ok=True)
    log = open(BOT_LOG, "a", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    subprocess.Popen([sys.executable, "-u", str(BASE / "bot.py")], cwd=BASE, stdout=log,
                     stderr=subprocess.STDOUT, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    sistema().set_meta("bot_stop", 0)
    sistema().set_meta("bot_heartbeat", datetime.now(timezone.utc).isoformat())


@st.fragment(run_every=30)
def pannello_cloud() -> None:
    ultimo = sistema().get_meta("ultimo_ciclo", "")
    if ultimo:
        minuti = (datetime.now(timezone.utc) - datetime.fromisoformat(ultimo)).total_seconds() / 60
        if minuti < 45:
            st.success(f"☁️ Bot **attivo nel cloud**\n\nultimo giro {minuti:.0f} min fa")
        else:
            st.warning(f"☁️ Bot nel cloud **in ritardo**\n\nultimo giro {minuti / 60:.1f} ore fa")
    else:
        st.info("☁️ Bot nel cloud: in attesa del primo giro")
    st.caption(f"Gira su GitHub Actions ogni 15 minuti, anche a PC spento. {len(universo_attivo(cfg))} mercati · "
               f"candele {cfg['intervallo']}. La pagina si aggiorna da sola.")
    if st.button("🔄 Aggiorna ora", width="stretch"):
        scarica_remoti.clear()
        st.rerun()
    if pagina_github():
        st.link_button("Apri il bot su GitHub", pagina_github() + "/actions", width="stretch")


@st.fragment(run_every=5)
def pannello_bot() -> None:
    if bot_attivo():
        st.success("🤖 Bot **attivo**")
        if st.button("⏹ Ferma bot", width="stretch"):
            sistema().set_meta("bot_stop", 1)
            st.toast("Arresto richiesto: il bot si ferma entro pochi secondi")
    else:
        st.warning("🤖 Bot **fermo**")
        if st.button("▶ Avvia bot", type="primary", width="stretch"):
            avvia_bot()
            st.toast("Bot avviato! Il primo ciclo richiede circa un minuto.")
            st.rerun(scope="fragment")
    n = len(universo_attivo(cfg))
    st.caption(f"{n} mercati · candele {cfg['intervallo']} · ciclo ogni {cfg['ciclo_secondi']}s")


with st.sidebar:
    st.title("📈 Trading Demo")
    st.caption("Conti virtuali · **nessun soldo reale** · nessun ordine inviato ai mercati")
    pagina = st.radio("Sezione", ["🏆 Classifica", "📁 Portafogli", "🧪 Backtest", "⚙️ Impostazioni"],
                      label_visibility="collapsed")
    st.divider()
    pannello_cloud() if REMOTO else pannello_bot()


# --------------------------------------------------------------------------- classifica

@st.fragment(run_every=15)
def classifica() -> None:
    righe, fig = [], go.Figure()
    for i, p in enumerate(cfg["portafogli"]):
        b = broker_di(p)
        conto, pos, ch = b.conto(), b.posizioni(), b.chiusure()
        cap = conto["capitale_iniziale"]
        val = conto["cash"] + sum(valore_posizione(x) for x in pos)
        vinte = sum(1 for o in ch if o["pnl"] > 0)
        righe.append({
            "Portafoglio": p["nome"], "Strategia": nome_strategia(p["strategia"]),
            "Valore $": val, "Rendimento %": (val / cap - 1) * 100,
            "P&L chiuso $": sum(o["pnl"] for o in ch),
            "P&L aperto $": sum(valore_posizione(x) - x["margine"] for x in pos),
            "Long": sum(1 for x in pos if x["direzione"] == 1),
            "Short": sum(1 for x in pos if x["direzione"] == -1),
            "Chiuse": len(ch), "Win rate %": vinte / len(ch) * 100 if ch else None,
        })
        storico = pd.DataFrame(b.storico_equity())
        if len(storico) > 1:
            fig.add_trace(go.Scatter(x=pd.to_datetime(storico["ts"]), y=(storico["valore"] / cap - 1) * 100,
                                     mode="lines", name=p["nome"], line=dict(width=2, color=PALETTE[i % len(PALETTE)])))

    t = pd.DataFrame(righe).sort_values("Rendimento %", ascending=False).reset_index(drop=True)
    medaglie = ["🥇", "🥈", "🥉"] + [f"{i}°" for i in range(4, len(t) + 1)]
    t.insert(0, "", medaglie[: len(t)])

    cols = st.columns(len(t))
    for col, (_, r) in zip(cols, t.iterrows()):
        col.metric(f"{r['']} {r['Portafoglio']}", dollari(r["Valore $"])[:-5] + " $", f"{r['Rendimento %']:+.2f}%")

    if fig.data:
        fig.add_hline(y=0, line_dash="dot", line_color=GRIGIO)
        fig.update_layout(height=340, margin=dict(l=0, r=0, t=10, b=0), yaxis_title="Rendimento %",
                          legend=dict(orientation="h", y=1.08, x=0))
        st.plotly_chart(fig, width="stretch")
    else:
        st.info("Avvia il bot dalla barra laterale: la gara comincia e il grafico apparirà dopo un paio di cicli.")

    st.dataframe(t, hide_index=True, width="stretch", column_config={
        "Valore $": st.column_config.NumberColumn(format="%.2f"),
        "Rendimento %": st.column_config.NumberColumn(format="%+.2f%%"),
        "P&L chiuso $": st.column_config.NumberColumn(format="%+.2f"),
        "P&L aperto $": st.column_config.NumberColumn(format="%+.2f"),
        "Win rate %": st.column_config.NumberColumn(format="%.0f%%"),
    })

    with st.expander("📜 Registro del bot"):
        for r in sistema().logs(60):
            icona = "🔴" if r["livello"] == "ERRORE" else "·"
            st.text(f"{r['ts'][11:19]} {icona} {r['messaggio']}")


# --------------------------------------------------------------------------- portafoglio

@st.fragment(run_every=10)
def dettaglio_portafoglio(p: dict) -> None:
    b = broker_di(p)
    conto, pos, ch = b.conto(), b.posizioni(), b.chiusure()
    cap = conto["capitale_iniziale"]
    valore = conto["cash"] + sum(valore_posizione(x) for x in pos)
    vinte = sum(1 for o in ch if o["pnl"] > 0)

    c = st.columns(5)
    c[0].metric("Valore portafoglio", dollari(valore), f"{(valore / cap - 1) * 100:+.2f}%")
    c[1].metric("Liquidità libera", dollari(conto["cash"]))
    c[2].metric("P&L chiuso", dollari(sum(o["pnl"] for o in ch)))
    c[3].metric("P&L aperto", dollari(sum(valore_posizione(x) - x["margine"] for x in pos)))
    c[4].metric("Operazioni vinte", f"{vinte}/{len(ch)}",
                f"{vinte / len(ch) * 100:.0f}% win rate" if ch else None, delta_color="off")

    storico = pd.DataFrame(b.storico_equity())
    if len(storico) > 1:
        storico["ts"] = pd.to_datetime(storico["ts"])
        fig = go.Figure(go.Scatter(x=storico["ts"], y=storico["valore"], mode="lines", line=dict(color=BLU, width=2),
                                   fill="tozeroy", fillcolor="rgba(59,130,246,0.08)"))
        fig.add_hline(y=cap, line_dash="dot", line_color=GRIGIO, annotation_text="capitale iniziale")
        lo, hi = storico["valore"].min(), storico["valore"].max()
        margine = max((hi - lo) * 0.2, cap * 0.005)
        fig.update_layout(height=240, margin=dict(l=0, r=0, t=10, b=0), yaxis_range=[lo - margine, hi + margine])
        st.plotly_chart(fig, width="stretch")

    n_long = sum(1 for x in pos if x["direzione"] == 1)
    st.subheader(f"Posizioni aperte: {n_long} long · {len(pos) - n_long} short")
    if pos:
        t = pd.DataFrame(pos)
        t["nome"] = t["simbolo"].map(nome_simbolo)
        t["verso"] = t["direzione"].map(FRECCIA)
        t["valore"] = [valore_posizione(x) for x in pos]
        t["pnl"] = t["valore"] - t["margine"]
        t["pnl_pct"] = t["pnl"] / t["margine"] * 100
        st.dataframe(
            t.sort_values("pnl", ascending=False)[
                ["simbolo", "nome", "verso", "prezzo_ingresso", "ultimo_prezzo", "margine", "pnl", "pnl_pct",
                 "stop_loss", "take_profit"]],
            hide_index=True, width="stretch",
            column_config={
                "simbolo": "Simbolo", "nome": "Nome", "verso": "Verso",
                "prezzo_ingresso": st.column_config.NumberColumn("Ingresso", format="%.4f"),
                "ultimo_prezzo": st.column_config.NumberColumn("Prezzo attuale", format="%.4f"),
                "margine": st.column_config.NumberColumn("Investito $", format="%.2f"),
                "pnl": st.column_config.NumberColumn("P&L $", format="%+.2f"),
                "pnl_pct": st.column_config.NumberColumn("P&L %", format="%+.2f%%"),
                "stop_loss": st.column_config.NumberColumn("Stop loss", format="%.4f"),
                "take_profit": st.column_config.NumberColumn("Take profit", format="%.4f"),
            })
    else:
        st.caption("Nessuna posizione aperta.")

    if p["strategia"] in STRATEGIE:
        stati = b.stati()
        if stati:
            t = pd.DataFrame(stati.values())
            conteggio = t["segnale"].value_counts()
            st.subheader(f"Cosa vede la strategia ora: {conteggio.get(1, 0)} 🟢 rialzo · "
                         f"{conteggio.get(-1, 0)} 🔴 ribasso · {conteggio.get(0, 0)} ⚪ neutro")
            f1, f2 = st.columns([1, 2])
            solo_attivi = f1.toggle("Solo segnali attivi", True, key=f"attivi_{p['id']}")
            cerca = f2.text_input("Cerca", "", key=f"cerca_{p['id']}", placeholder="es. BTC, Eni, oro…")
            t["nome"] = t["simbolo"].map(nome_simbolo)
            if solo_attivi:
                t = t[t["segnale"] != 0]
            if cerca:
                m = t["simbolo"].str.contains(cerca, case=False) | t["nome"].str.contains(cerca, case=False)
                t = t[m]
            t["segnale"] = t["segnale"].map(SEGNALE)
            t["mercato"] = t["mercato"].map(nome_mercato)
            t["aperto"] = t["aperto"].map({1: "aperto", 0: "chiuso"})
            st.dataframe(t[["simbolo", "nome", "mercato", "segnale", "prezzo", "aperto", "nota"]],
                         hide_index=True, width="stretch", height=300,
                         column_config={"prezzo": st.column_config.NumberColumn("Prezzo", format="%.4f")})

    st.subheader("Ultime operazioni")
    ops = b.operazioni(300)
    if ops:
        t = pd.DataFrame(ops)
        t["ts"] = pd.to_datetime(t["ts"]).dt.tz_convert(None)
        t["nome"] = t["simbolo"].map(nome_simbolo)
        st.dataframe(t[["ts", "simbolo", "nome", "azione", "quantita", "prezzo", "commissione", "pnl", "motivo"]],
                     hide_index=True, width="stretch",
                     column_config={
                         "ts": st.column_config.DatetimeColumn("Data (UTC)", format="DD/MM HH:mm:ss"),
                         "quantita": st.column_config.NumberColumn("Quantità", format="%.6g"),
                         "prezzo": st.column_config.NumberColumn("Prezzo", format="%.4f"),
                         "commissione": st.column_config.NumberColumn("Commissione $", format="%.2f"),
                         "pnl": st.column_config.NumberColumn("P&L $", format="%+.2f"),
                     })
    else:
        st.caption("Nessuna operazione ancora.")


def accesso_ordini() -> bool:
    """Sul sito gli ordini richiedono la password (segreto PASSWORD_ORDINI) e il token GitHub (GITHUB_TOKEN)."""
    if not SUL_WEB:
        return True  # sul tuo PC non serve
    password, token = segreto("PASSWORD_ORDINI"), segreto("GITHUB_TOKEN")
    if not (password and token):
        st.info("Gli ordini dal sito non sono ancora attivi: vanno impostati la password e il token GitHub "
                "nei Secrets dell'app su Streamlit (vedi il README del progetto).")
        return False
    if st.session_state.get("ordini_ok"):
        return True
    with st.form("accesso"):
        tentativo = st.text_input("Password per fare ordini", type="password")
        if st.form_submit_button("Entra"):
            if hmac.compare_digest(tentativo.encode(), password.encode()):
                st.session_state["ordini_ok"] = True
                st.rerun()
            st.error("Password sbagliata")
    return False


def invia_ordine(portafoglio: str, simbolo: str, mercato: str, azione: str, importo: float) -> str:
    """Salva l'ordine come file nel ramo "ordini" su GitHub: il bot parte subito e lo esegue."""
    adesso = datetime.now(timezone.utc)
    id_ordine = f"{adesso:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    ordine = {"id": id_ordine, "ts": adesso.isoformat(timespec="seconds"), "portafoglio": portafoglio,
              "simbolo": simbolo, "mercato": mercato, "azione": azione, "importo": round(float(importo), 2)}
    contenuto = base64.b64encode(json.dumps(ordine, ensure_ascii=False, indent=1).encode()).decode()
    github_api("PUT", f"repos/{repo_github()}/contents/ordini/{id_ordine}.json",
               {"message": f"Ordine {azione} {simbolo}", "content": contenuto, "branch": "ordini"})
    return id_ordine


@st.cache_data(ttl=20, show_spinner=False)
def ordini_inviati() -> list[str]:
    try:
        file = github_api("GET", f"repos/{repo_github()}/contents/ordini?ref=ordini")
        return sorted(f["name"][:-5] for f in file if f["name"].endswith(".json"))
    except Exception:
        return []


@st.fragment(run_every=15)
def stato_ordini(p: dict) -> None:
    eseguiti = broker_di(p).ordini(20)
    fatti = {o["id"] for o in eseguiti}
    # in attesa: inviati nell'ultima ora e non ancora passati dal bot
    un_ora_fa = datetime.now(timezone.utc).timestamp() - 3600
    attesa = [o for o in ordini_inviati() if o not in fatti
              and datetime.strptime(o[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp() > un_ora_fa]
    if attesa:
        st.info(f"⏳ {len(attesa)} ordine/i in viaggio verso il bot: di solito arrivano in 1-3 minuti.")
    if eseguiti:
        t = pd.DataFrame(eseguiti)
        t["ts"] = pd.to_datetime(t["ts"]).dt.tz_convert(None)
        t["azione"] = t["azione"].map({"long": "🟢 compra", "short": "🔴 vendi allo scoperto", "chiudi": "✖ chiudi"})
        st.dataframe(t[["ts", "simbolo", "azione", "importo", "esito"]], hide_index=True, width="stretch",
                     column_config={"ts": st.column_config.DatetimeColumn("Eseguito (UTC)", format="DD/MM HH:mm"),
                                    "importo": st.column_config.NumberColumn("Importo $", format="%.0f")})


def ordine_manuale(p: dict) -> None:
    st.subheader("🎮 Fai la tua mossa")
    if not accesso_ordini():
        return
    b = broker_di(p)
    c = st.columns([2, 3, 1])
    cat = c[0].selectbox("Mercato", MERCATI, format_func=nome_mercato, key="man_cat")
    simboli = CATEGORIE[cat]["simboli"]
    simbolo = c[1].selectbox("Titolo", list(simboli), format_func=lambda s: f"{s} — {simboli[s]}", key="man_sim")
    importo = c[2].number_input("Importo $", min_value=10.0, value=500.0, step=100.0)
    b1, b2, b3, _ = st.columns([1, 1, 1, 2])
    compra = b1.button("🟢 Compra (long)", width="stretch")
    short = b2.button("🔴 Vendi allo scoperto", width="stretch")
    chiudi = b3.button("✖ Chiudi posizione", width="stretch")

    if REMOTO:  # il bot è nel cloud: l'ordine viaggia via GitHub
        if compra or short or chiudi:
            azione = "long" if compra else ("short" if short else "chiudi")
            try:
                with st.spinner("Invio l'ordine al bot…"):
                    invia_ordine(p["id"], simbolo, cat, azione, importo)
                ordini_inviati.clear()
                st.success("📨 Ordine inviato! Il bot lo esegue tra 1-3 minuti al prezzo di quel momento "
                           "(se il mercato è aperto). L'esito compare qui sotto.")
            except Exception as e:
                st.error(f"Ordine non inviato: {e}")
        stato_ordini(p)
        return

    if compra or short or chiudi:
        try:
            df = scarica_candele(simbolo, cat, cfg["intervallo"], 5)
            prezzo = float(df.close.iloc[-1])
            if not mercato_aperto(df, cfg["intervallo"], cat):
                st.error(f"Il mercato di {simboli[simbolo]} è chiuso in questo momento. Riprova quando apre.")
                return
            if chiudi:
                r = b.chiudi(simbolo, prezzo, cfg["commissione_pct"], cfg["slippage_pct"], "manuale")
                st.success(f"Posizione su {simbolo} chiusa: P&L {r['pnl']:+,.2f} $")
            else:
                verso = 1 if compra else -1
                r = b.apri(simbolo, cat, verso, importo, prezzo, cfg["commissione_pct"], cfg["slippage_pct"],
                           cfg["stop_loss_pct"], cfg["take_profit_pct"], "manuale")
                st.success(f"{FRECCIA[verso]} {r['quantita']:.6g} {simbolo} a {r['prezzo']:,.4f}")
        except Exception as e:
            st.error(str(e))
    st.caption("Stop loss e take profit delle tue posizioni vengono controllati dal bot quando è attivo.")


def pagina_portafogli() -> None:
    nomi = {p["nome"]: p for p in cfg["portafogli"]}
    scelta = st.radio("Portafoglio", list(nomi), horizontal=True, label_visibility="collapsed")
    p = nomi[scelta]
    st.header(scelta)
    if p["strategia"] in STRATEGIE:
        st.caption(f"**{nome_strategia(p['strategia'])}** — {STRATEGIE[p['strategia']]['descrizione']} "
                   f"{'Long e short.' if p.get('short', True) else 'Solo long.'}")
    else:
        ordine_manuale(p)
        st.divider()
    dettaglio_portafoglio(p)


# --------------------------------------------------------------------------- backtest

def grafico_backtest(df: pd.DataFrame, ris: dict) -> go.Figure:
    osc = {k: v for k, (v, tipo) in ris["indicatori"].items() if tipo == "oscillatore"}
    righe = 3 if osc else 2
    fig = make_subplots(rows=righe, cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        row_heights=[0.55, 0.18, 0.27] if osc else [0.65, 0.35])
    fig.add_trace(go.Candlestick(x=df.index, open=df.open, high=df.high, low=df.low, close=df.close,
                                 name="Prezzo", increasing_line_color=VERDE, decreasing_line_color=ROSSO), 1, 1)
    for nome, (serie, tipo) in ris["indicatori"].items():
        if tipo == "prezzo":
            fig.add_trace(go.Scatter(x=serie.index, y=serie, name=nome, line=dict(width=1.2)), 1, 1)
    op = ris["operazioni"]
    if not op.empty:
        stili = (("APRI LONG", "triangle-up", VERDE, "Apri long"), ("APRI SHORT", "triangle-down", ROSSO, "Apri short"))
        for azione, simbolo, colore, etichetta in stili:
            o = op[op["azione"] == azione]
            fig.add_trace(go.Scatter(x=o["ts"], y=o["prezzo"], mode="markers", name=etichetta, text=o["motivo"],
                                     marker=dict(symbol=simbolo, size=11, color=colore,
                                                 line=dict(width=1, color="white"))), 1, 1)
        o = op[op["azione"].str.startswith("CHIUDI")]
        fig.add_trace(go.Scatter(x=o["ts"], y=o["prezzo"], mode="markers", name="Chiudi",
                                 text=[f"{m}: {p:+.2f} $" for m, p in zip(o["motivo"], o["pnl"])],
                                 marker=dict(symbol="x", size=8, color=GRIGIO)), 1, 1)
    for nome, serie in osc.items():
        fig.add_trace(go.Scatter(x=serie.index, y=serie, name=nome, line=dict(width=1.2)), 2, 1)
    fig.add_trace(go.Scatter(x=ris["equity"].index, y=ris["equity"], name="Strategia", line=dict(color=BLU, width=2)),
                  righe, 1)
    fig.add_trace(go.Scatter(x=ris["buy_hold"].index, y=ris["buy_hold"], name="Compra e tieni",
                             line=dict(color=GRIGIO, width=1.5, dash="dot")), righe, 1)
    fig.update_layout(height=780, xaxis_rangeslider_visible=False, margin=dict(l=0, r=0, t=10, b=0),
                      legend=dict(orientation="h", y=1.02, x=0))
    return fig


def mostra_statistiche(stat: dict) -> None:
    c = st.columns(4)
    c[0].metric("Rendimento strategia", f"{stat['Rendimento strategia %']:+.2f}%",
                f"{stat['Rendimento strategia %'] - stat['Buy & hold %']:+.2f}% vs compra e tieni")
    c[1].metric("Compra e tieni", f"{stat['Buy & hold %']:+.2f}%")
    c[2].metric("Max drawdown", f"{stat['Max drawdown %']:.2f}%")
    c[3].metric("Capitale finale", dollari(stat["Capitale finale $"]))
    c = st.columns(4)
    c[0].metric("Operazioni chiuse", f"{stat['Operazioni chiuse']} ({stat['Di cui short']} short)")
    c[1].metric("Win rate", f"{stat['Win rate %']:.0f}%")
    pf = stat["Profit factor"]
    c[2].metric("Profit factor", "∞" if pf == float("inf") else f"{pf:.2f}")
    c[3].metric("Sharpe (annuo)", f"{stat['Sharpe']:.2f}")


def pagina_backtest() -> None:
    st.header("🧪 Backtest")
    st.caption("Prova una strategia sui dati storici di qualsiasi mercato del mondo.")

    c = st.columns([2, 3, 1, 1])
    cat = c[0].selectbox("Mercato", MERCATI + ["altro"], format_func=lambda k: "✏️ Altro simbolo…" if k == "altro"
                         else nome_mercato(k))
    if cat == "altro":
        simbolo = c[1].text_input("Simbolo Yahoo Finance o Binance (es. ADAUSDT, ^GDAXI, ENI.MI)", "ENI.MI")
        mercato = "crypto" if simbolo.upper().endswith("USDT") else "azioni_altre"
    else:
        simboli = CATEGORIE[cat]["simboli"]
        simbolo = c[1].selectbox("Titolo", list(simboli), format_func=lambda s: f"{s} — {simboli[s]}")
        mercato = cat
    intervallo = c[2].selectbox("Candele", list(INTERVALLI), index=list(INTERVALLI).index("1h"))
    n = c[3].number_input("N. candele", 100, 5000, 1000, step=100)

    c = st.columns([2, 1, 1, 1, 1])
    strategia = c[0].selectbox("Strategia", list(STRATEGIE), format_func=nome_strategia)
    sl = c[1].number_input("Stop loss %", 0.0, 50.0, float(cfg["stop_loss_pct"]), 0.5, help="0 = nessuno")
    tp = c[2].number_input("Take profit %", 0.0, 200.0, float(cfg["take_profit_pct"]), 0.5, help="0 = nessuno")
    comm = c[3].number_input("Commissione %", 0.0, 2.0, float(cfg["commissione_pct"]), 0.01)
    short = c[4].checkbox("Anche short", True)
    st.caption(STRATEGIE[strategia]["descrizione"])

    base = parametri_completi(strategia, cfg.get("parametri_strategie", {}).get(strategia))
    cols = st.columns(max(len(base), 1))
    params = {k: col.number_input(k.capitalize(), value=v, step=0.01 if isinstance(v, float) else 1,
                                  key=f"bt_{strategia}_{k}") for col, (k, v) in zip(cols, base.items())}

    b1, b2, _ = st.columns([1, 1, 3])
    esegui = b1.button("▶ Esegui backtest", type="primary", width="stretch")
    confronta = b2.button("⚖️ Confronta tutte", width="stretch")

    opzioni = dict(capitale=10000.0, commissione_pct=comm, slippage_pct=cfg["slippage_pct"], stop_loss_pct=sl,
                   take_profit_pct=tp, intervallo=intervallo, mercato=mercato, short=short)
    if esegui or confronta:
        try:
            df = candele(simbolo, mercato, intervallo, int(n))
        except Exception as e:
            st.error(f"Impossibile scaricare {simbolo}: {e}")
            return
        st.session_state.pop("bt", None)
        st.session_state.pop("confronto", None)
        if esegui:
            with st.spinner("Calcolo…"):
                st.session_state["bt"] = (simbolo, df, esegui_backtest(df, strategia, params, **opzioni))
        else:
            righe = []
            with st.spinner("Provo tutte le strategie…"):
                for k in STRATEGIE:
                    p = parametri_completi(k, cfg.get("parametri_strategie", {}).get(k))
                    righe.append({"Strategia": nome_strategia(k), **esegui_backtest(df, k, p, **opzioni)["statistiche"]})
            st.session_state["confronto"] = (simbolo, len(df), pd.DataFrame(righe).sort_values(
                "Rendimento strategia %", ascending=False))

    if "confronto" in st.session_state:
        simb, n_c, t = st.session_state["confronto"]
        st.subheader(f"Confronto strategie su {simb} ({n_c} candele)")
        st.dataframe(t, hide_index=True, width="stretch",
                     column_config={k: st.column_config.NumberColumn(format="%.2f") for k in t.columns[1:]})
    elif "bt" in st.session_state:
        simb, df, ris = st.session_state["bt"]
        st.subheader(f"{simb} · {len(df)} candele dal {df.index[0]:%d/%m/%Y} al {df.index[-1]:%d/%m/%Y}")
        mostra_statistiche(ris["statistiche"])
        st.plotly_chart(grafico_backtest(df, ris), width="stretch")
        if not ris["operazioni"].empty:
            with st.expander(f"Elenco operazioni ({len(ris['operazioni'])})"):
                st.dataframe(ris["operazioni"], hide_index=True, width="stretch")


# --------------------------------------------------------------------------- impostazioni

def pagina_impostazioni() -> None:
    st.header("⚙️ Impostazioni")
    if SUL_WEB:
        st.info("Dal sito le impostazioni si possono solo guardare: per cambiarle apri la dashboard sul PC "
                "(avvia.bat) e salva, verranno inviate al bot nel cloud.")
    elif REMOTO:
        st.caption("Salvando, le impostazioni vengono inviate a GitHub e il bot nel cloud le usa dal giro successivo.")
    else:
        st.caption("Le modifiche vengono lette dal bot all'inizio del ciclo successivo.")
    with st.form("impostazioni"):
        nuovo = dict(cfg)
        st.markdown("**Regole di trading (valgono per tutti i portafogli)**")
        c = st.columns(4)
        nuovo["intervallo"] = c[0].selectbox("Candele", list(INTERVALLI), index=list(INTERVALLI).index(cfg["intervallo"]))
        nuovo["ciclo_secondi"] = c[1].number_input("Ciclo ogni (secondi)", 60, 3600, int(cfg["ciclo_secondi"]))
        nuovo["allocazione_pct"] = c[2].number_input("% del portafoglio per operazione", 0.5, 100.0,
                                                     float(cfg["allocazione_pct"]), 0.5)
        nuovo["stop_loss_pct"] = c[3].number_input("Stop loss %", 0.0, 50.0, float(cfg["stop_loss_pct"]), 0.5)
        c = st.columns(4)
        nuovo["take_profit_pct"] = c[0].number_input("Take profit %", 0.0, 200.0, float(cfg["take_profit_pct"]), 0.5)
        nuovo["commissione_pct"] = c[1].number_input("Commissione %", 0.0, 2.0, float(cfg["commissione_pct"]), 0.01)
        nuovo["slippage_pct"] = c[2].number_input("Slippage %", 0.0, 2.0, float(cfg["slippage_pct"]), 0.01)

        st.markdown("**Portafogli in gara** · il capitale nuovo si applica quando azzeri il portafoglio")
        port = st.data_editor(
            pd.DataFrame(cfg["portafogli"]), num_rows="fixed", width="stretch", hide_index=True,
            column_config={
                "id": st.column_config.TextColumn("ID", disabled=True),
                "nome": st.column_config.TextColumn("Nome", required=True),
                "strategia": st.column_config.SelectboxColumn("Strategia", options=list(STRATEGIE) + ["manuale"],
                                                              required=True),
                "short": st.column_config.CheckboxColumn("Short"),
                "capitale": st.column_config.NumberColumn("Capitale $", min_value=100, format="%.0f"),
                "attivo": st.column_config.CheckboxColumn("Attivo"),
            })

        st.markdown("**Mercati da seguire**")
        cols = st.columns(5)
        cat_attive = {}
        for i, (k, info) in enumerate(CATEGORIE.items()):
            cat_attive[k] = cols[i % 5].checkbox(f"{info['nome']} ({len(info['simboli'])})",
                                                 cfg.get("categorie_attive", {}).get(k, False), key=f"cat_{k}")
        nuovo["categorie_attive"] = cat_attive
        esclusi = st.text_input("Simboli da escludere (separati da virgola)", ", ".join(cfg.get("simboli_esclusi", [])))
        st.caption("Aggiungi altri mercati: simboli Binance per le crypto (es. `WIFUSDT`), Yahoo Finance per il resto "
                   "(es. `ISP.MI`, `^OSEAX`, `SI=F`). Cerca i simboli su finance.yahoo.com.")
        extra = st.data_editor(
            pd.DataFrame(cfg.get("simboli_extra", []), columns=["simbolo", "mercato"]),
            num_rows="dynamic", width="stretch", hide_index=True, key="extra",
            column_config={"simbolo": st.column_config.TextColumn("Simbolo extra"),
                           "mercato": st.column_config.SelectboxColumn("Mercato", options=MERCATI)})

        st.markdown("**Parametri delle strategie**")
        par = {}
        cols = st.columns(len(STRATEGIE))
        for col, (k, info) in zip(cols, STRATEGIE.items()):
            with col:
                st.caption(info["nome"])
                attuali = parametri_completi(k, cfg.get("parametri_strategie", {}).get(k))
                par[k] = {p: st.number_input(p, value=v, step=0.01 if isinstance(v, float) else 1, key=f"cfg_{k}_{p}")
                          for p, v in attuali.items()}
        nuovo["parametri_strategie"] = par

        if st.form_submit_button("💾 Salva impostazioni", type="primary", disabled=SUL_WEB):
            nuovo["portafogli"] = [
                {"id": r["id"], "nome": str(r["nome"]), "strategia": r["strategia"], "short": bool(r["short"]),
                 "capitale": float(r["capitale"]), "attivo": bool(r["attivo"])} for r in port.to_dict("records")]
            nuovo["simboli_esclusi"] = [s.strip() for s in esclusi.split(",") if s.strip()]
            nuovo["simboli_extra"] = [
                {"simbolo": str(r["simbolo"]).strip(), "mercato": r.get("mercato") or "azioni_altre"}
                for r in extra.to_dict("records") if isinstance(r.get("simbolo"), str) and r["simbolo"].strip()]
            salva_config(nuovo)
            if REMOTO:
                with st.spinner("Invio le impostazioni al bot nel cloud…"):
                    errore = pubblica_config()
                if errore:
                    st.error(f"Salvate sul PC ma non inviate a GitHub: {errore}")
                    return
            st.success("Impostazioni salvate!")
            st.rerun()

    with st.expander(f"🌍 Elenco completo dei mercati ({sum(len(c['simboli']) for c in CATEGORIE.values())})"):
        st.dataframe(pd.DataFrame([{"Mercato": info["nome"], "Simbolo": s, "Nome": n}
                                   for info in CATEGORIE.values() for s, n in info["simboli"].items()]),
                     hide_index=True, width="stretch", height=400)

    st.divider()
    st.subheader("🔄 Ricomincia da zero")
    if REMOTO:
        st.caption("Con il bot nel cloud i portafogli si azzerano da GitHub: Actions → \"Bot trading demo\" → "
                   "Run workflow → spunta \"azzera\".")
        return
    nomi = {p["nome"]: p for p in cfg["portafogli"]}
    c = st.columns([2, 2, 1])
    scelti = c[0].multiselect("Portafogli da azzerare", list(nomi), default=list(nomi))
    conferma = c[1].checkbox("Sì, cancella posizioni, operazioni e storico dei portafogli scelti")
    if c[2].button("Azzera", disabled=not (conferma and scelti)):
        for n in scelti:
            broker_di(nomi[n]).reset(float(nomi[n]["capitale"]))
        st.success(f"Azzerati: {', '.join(scelti)}")


# --------------------------------------------------------------------------- router

if pagina.startswith("🏆"):
    st.header("🏆 Classifica dei portafogli")
    st.caption("Ogni portafoglio parte con gli stessi soldi finti e usa una strategia diversa. Chi vince?")
    classifica()
elif pagina.startswith("📁"):
    pagina_portafogli()
elif pagina.startswith("🧪"):
    pagina_backtest()
else:
    pagina_impostazioni()
