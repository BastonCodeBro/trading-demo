"""Pagine sui soldi: classifica, portafogli (con ordini manuali) e storico di tutte le operazioni."""
import base64
import hmac
import json
import uuid
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from trading.agenti import PERSONE
from trading.broker import valore_posizione
from trading.dati import mercato_aperto, scarica_candele
from trading.notizie import etichetta
from trading.strategie import STRATEGIE
from trading.universo import CATEGORIE, MERCATI, nome_simbolo
from trading.utenti import AVATAR_GIOCATORI, come_portafoglio

from .base import (FRECCIA, GRIGIO, PALETTE, SEGNALE, accedi_giocatore, analisi_notizie, broker_di, cfg, chip,
                   dollari, github_api, intestazione, nome_mercato, nome_strategia, portafogli, registra_giocatore,
                   remoto, repo_github, scrittura_remota_attiva, segreto, sezione, sistema, stile_grafico, sul_web)


def medaglia(i: int) -> str:
    return ["🥇", "🥈", "🥉"][i] if i < 3 else f"{i + 1}°"


def riepilogo(p: dict) -> dict:
    b = broker_di(p)
    conto, pos, ch = b.conto(), b.posizioni(), b.chiusure()
    ops = b.operazioni(100000)
    cap = conto["capitale_iniziale"]
    valore = conto["cash"] + sum(valore_posizione(x) for x in pos)
    vinte = sum(1 for o in ch if o["pnl"] > 0)
    storico = pd.DataFrame(b.storico_equity())
    return {
        "p": p, "broker": b, "conto": conto, "posizioni": pos, "chiusure": ch, "capitale": cap, "valore": valore,
        "rendimento": (valore / cap - 1) * 100, "pnl_chiuso": sum(o["pnl"] for o in ch),
        "pnl_aperto": sum(valore_posizione(x) - x["margine"] for x in pos),
        "commissioni": sum(o["commissione"] or 0.0 for o in ops), "n_operazioni": len(ops),
        "long": sum(1 for x in pos if x["direzione"] == 1), "short": sum(1 for x in pos if x["direzione"] == -1),
        "vinte": vinte, "win_rate": vinte / len(ch) * 100 if ch else None, "storico": storico,
    }


# =========================================================================== CLASSIFICA

def pagina_classifica() -> None:
    intestazione("🏆", "Classifica",
                 "Cinque agenti IA/quant e i giocatori registrati partono con 10.000 $ finti. Chi guadagna di più?")
    giocatore = st.session_state.get("giocatore")
    if not giocatore:
        c_msg, c_btn = st.columns([4, 1.3])
        c_msg.info("🎮 Vuoi sfidare gli agenti con **10.000 $ finti** ed entrare in classifica? "
                   "Registrati gratis con un nickname e una password.")
        if "_page_gioca" in st.session_state and c_btn.button("🎮 Gioca anche tu", type="primary", width="stretch"):
            st.switch_page(st.session_state["_page_gioca"])
    classifica()


@st.fragment(run_every=30)
def classifica() -> None:
    tutti = sorted((riepilogo(p) for p in portafogli()), key=lambda r: r["rendimento"], reverse=True)
    pos_globale = {r["p"]["id"]: i for i, r in enumerate(tutti)}
    ha_giocatori = any(r["p"].get("giocatore") for r in tutti)
    dati = tutti
    if ha_giocatori:
        filtro = st.pills("Mostra", ["Tutti", "Solo agenti", "Solo giocatori"], default="Tutti",
                          label_visibility="collapsed", key="cls_filtro") or "Tutti"
        if filtro == "Solo agenti":
            dati = [r for r in tutti if r["p"]["strategia"] in STRATEGIE]
        elif filtro == "Solo giocatori":
            dati = [r for r in tutti if r["p"].get("giocatore") or r["p"]["strategia"] == "manuale"]

    loggato = (st.session_state.get("giocatore") or {}).get("id")
    for riga in range(0, len(dati), 3):
        colonne = st.columns(3)
        for col, r in zip(colonne, dati[riga:riga + 3]):
            with col.container(border=True):
                p = r["p"]
                pos_idx = pos_globale[p["id"]]
                tu_tag = " · ⭐ Tu" if loggato and p["id"] == loggato else ""
                st.markdown(f"**{medaglia(pos_idx)} {p['nome']}{tu_tag}**")
                st.caption(nome_strategia(p["strategia"]))
                serie = (r["storico"]["valore"].tail(200).tolist() if len(r["storico"]) > 1 else None)
                st.metric("Valore", dollari(r["valore"], 0), f"{r['rendimento']:+.2f}%", label_visibility="collapsed",
                          chart_data=serie, chart_type="area", border=False)
                wr = f"{r['win_rate']:.0f}%" if r["win_rate"] is not None else "—"
                st.markdown(
                    f'<div class="td-chips">{chip(f"{r["long"]} rialzo", "green")}'
                    f'{chip(f"{r["short"]} ribasso", "red")}'
                    f'{chip(f"vinte {wr}", "violet")}</div>',
                    unsafe_allow_html=True,
                )

    if len(tutti) > 6:
        with st.container(border=True):
            sezione("🏅 Tabella classifica completa")
            tab = pd.DataFrame([{
                "Pos.": medaglia(i),
                "Partecipante": r["p"]["nome"],
                "Tipo": "Giocatore" if r["p"].get("giocatore") else ("Manuale" if r["p"]["strategia"] == "manuale" else "Agente"),
                "Valore $": r["valore"],
                "Rendimento %": r["rendimento"],
                "Posizioni": r["long"] + r["short"],
                "Vinte %": r["win_rate"],
            } for i, r in enumerate(tutti)])
            st.dataframe(tab, hide_index=True, width="stretch", column_config={
                "Valore $": st.column_config.NumberColumn(format="%.2f $"),
                "Rendimento %": st.column_config.NumberColumn(format="%+.2f%%"),
                "Vinte %": st.column_config.NumberColumn(format="%.0f%%"),
            })

    with st.container(border=True):
        sezione("📈 La gara nel tempo", "Rendimento di ogni portafoglio dall'inizio, in percentuale.")
        fig = go.Figure()
        for i, r in enumerate(dati[:12]):
            s = r["storico"]
            if len(s) > 1:
                fig.add_trace(go.Scatter(x=pd.to_datetime(s["ts"]), y=(s["valore"] / r["capitale"] - 1) * 100,
                                         mode="lines", name=r["p"]["nome"],
                                         line=dict(width=2.5, color=PALETTE[i % len(PALETTE)], shape="spline")))
        if fig.data:
            fig.add_hline(y=0, line_dash="dot", line_color=GRIGIO)
            fig.update_yaxes(ticksuffix="%")
            st.plotly_chart(stile_grafico(fig, 360), width="stretch")
        else:
            st.info("La gara è appena cominciata: il grafico compare dopo un paio di giri del bot.")

    with st.expander("ℹ️ Come funziona la gara"):
        righe_agenti = "\n".join(
            f"- **{info['emoji']} {info['nome']} ({info['titolo']}):** {info['descrizione']}"
            for info in PERSONE.values()
        )
        st.markdown(
            f"**I protagonisti**\n{righe_agenti}\n"
            "- **🎮 Tu (Manuale):** il tuo portafoglio manuale, per sfidare i 5 agenti.\n\n"
            "**Cosa hanno in comune i 5 agenti**\n"
            "- Ogni **15 minuti** il bot controlla i prezzi e decide su candele da **1 ora** confrontando tutti i ~231 "
            "mercati mondiali; può aprire **più posizioni insieme** al **rialzo** (long) o al **ribasso** (short).\n"
            "- Investono **di più nei mercati calmi** e **di meno in quelli volatili**, evitando i mercati troppo "
            "piatti rispetto alle commissioni e tenendo al massimo **4 posizioni per categoria**.\n"
            "- Usano **stop mobili** che seguono il prezzo per proteggere i guadagni.\n"
            "- Controllano **notizie e social**: se sono molto contrari bloccano un acquisto o fanno uscire prima.\n"
            "- Commissioni (0,1%) e slippage (0,05%) sono simulati, come in una vera banca. I soldi sono finti."
        )


# =========================================================================== PORTAFOGLI

def pagina_portafogli() -> None:
    intestazione("💼", "Portafogli", "Entra in ogni portafoglio: cosa possiede, cosa ha fatto e cosa sta guardando.")
    nomi = {p["nome"]: p for p in portafogli()}
    scelta = st.pills("Portafoglio", list(nomi), default=list(nomi)[0], label_visibility="collapsed",
                      key="pf_scelto") or list(nomi)[0]
    p = nomi[scelta]
    if p["strategia"] in STRATEGIE:
        st.caption(f"**{nome_strategia(p['strategia'])}** · {STRATEGIE[p['strategia']]['descrizione']}")
    dettaglio(p)


@st.fragment(run_every=30)
def dettaglio(p: dict, gia_autenticato: bool = False) -> None:
    r = riepilogo(p)
    c = st.columns(4)
    c[0].metric("💰 Valore", dollari(r["valore"]), f"{r['rendimento']:+.2f}%", border=True)
    c[1].metric("💵 Liberi", dollari(r["conto"]["cash"]), border=True,
                help="La parte non investita, disponibile per nuove operazioni.")
    c[2].metric("✅ Chiuso", dollari(r["pnl_chiuso"]), border=True,
                help="Somma di guadagni e perdite delle operazioni già chiuse.")
    c[3].metric("⏳ In corso", dollari(r["pnl_aperto"]), border=True,
                help="Quanto guadagnerebbe (o perderebbe) chiudendo adesso tutte le posizioni aperte.")
    st.caption(f"💸 Commissioni simulate pagate: **{dollari(r['commissioni'])}** · "
               f"Operazioni registrate: **{r['n_operazioni']}**")

    manuale = p["strategia"] == "manuale"
    e_giocatore = p["strategia"] == "giocatore"
    loggato_id = (st.session_state.get("giocatore") or {}).get("id")
    puo_operare = manuale or (e_giocatore and (gia_autenticato or loggato_id == p["id"]))
    schede = (["🎮 Fai un ordine"] if puo_operare else []) + [
        "📌 Posizioni aperte", "📜 Operazioni", "📈 Andamento"] + \
        (["🔭 Cosa vede il bot"] if p["strategia"] in STRATEGIE else [])
    tabs = dict(zip(schede, st.tabs(schede)))
    if puo_operare:
        with tabs["🎮 Fai un ordine"]:
            ordine_manuale(p, gia_autenticato=gia_autenticato or (e_giocatore and loggato_id == p["id"]))
    with tabs["📌 Posizioni aperte"]:
        tabella_posizioni(r["posizioni"])
    with tabs["📜 Operazioni"]:
        tabella_operazioni(r["broker"].operazioni(500))
    with tabs["📈 Andamento"]:
        s = r["storico"]
        if len(s) > 1:
            fig = go.Figure(go.Scatter(x=pd.to_datetime(s["ts"]), y=s["valore"], mode="lines", fill="tozeroy",
                                       line=dict(color=PALETTE[0], width=2.5, shape="spline"),
                                       fillcolor="rgba(124,108,255,.12)", name="Valore"))
            fig.add_hline(y=r["capitale"], line_dash="dot", line_color=GRIGIO, annotation_text="soldi iniziali")
            lo, hi = s["valore"].min(), s["valore"].max()
            margine = max((hi - lo) * 0.25, r["capitale"] * 0.004)
            fig.update_yaxes(range=[lo - margine, hi + margine])
            st.plotly_chart(stile_grafico(fig, 320), width="stretch")
        else:
            st.info("Il grafico compare dopo un paio di giri del bot.")
    if p["strategia"] in STRATEGIE:
        with tabs["🔭 Cosa vede il bot"]:
            segnali_bot(r["broker"], p)


def tabella_posizioni(pos: list[dict]) -> None:
    if not pos:
        st.info("Nessuna posizione aperta in questo momento.")
        return
    t = pd.DataFrame(pos)
    t["nome"] = t["simbolo"].map(nome_simbolo)
    t["verso"] = t["direzione"].map(FRECCIA)
    t["valore"] = [valore_posizione(x) for x in pos]
    t["pnl"] = t["valore"] - t["margine"]
    t["pnl_pct"] = t["pnl"] / t["margine"] * 100
    t["aperta_il"] = pd.to_datetime(t["aperta_il"]).dt.tz_convert(None)
    st.dataframe(
        t.sort_values("pnl", ascending=False)[["nome", "simbolo", "verso", "margine", "pnl", "pnl_pct",
                                               "prezzo_ingresso", "ultimo_prezzo", "stop_loss", "take_profit",
                                               "aperta_il"]],
        hide_index=True, width="stretch",
        column_config={
            "nome": "Mercato", "simbolo": "Simbolo", "verso": "Scommessa",
            "margine": st.column_config.NumberColumn("Investito", format="%.0f $"),
            "pnl": st.column_config.NumberColumn("Guadagno", format="%+.2f $"),
            "pnl_pct": st.column_config.ProgressColumn("Guadagno %", format="%+.2f%%", min_value=-6, max_value=6),
            "prezzo_ingresso": st.column_config.NumberColumn("Prezzo di entrata", format="%.4f"),
            "ultimo_prezzo": st.column_config.NumberColumn("Prezzo attuale", format="%.4f"),
            "stop_loss": st.column_config.NumberColumn("Stop loss", format="%.4f"),
            "take_profit": st.column_config.NumberColumn("Take profit", format="%.4f"),
            "aperta_il": st.column_config.DatetimeColumn("Aperta il (UTC)", format="DD/MM HH:mm"),
        })


AZIONI = {"APRI LONG": "🟢 Compra (rialzo)", "APRI SHORT": "🔴 Vende allo scoperto (ribasso)",
          "CHIUDI LONG": "✖ Chiude un rialzo", "CHIUDI SHORT": "✖ Chiude un ribasso"}


def tabella_operazioni(ops: list[dict], con_portafoglio: bool = False, altezza: int | str = "auto") -> None:
    if not ops:
        st.info("Nessuna operazione ancora.")
        return
    t = pd.DataFrame(ops)
    t["ts"] = pd.to_datetime(t["ts"]).dt.tz_convert(None)
    t["nome"] = t["simbolo"].map(nome_simbolo)
    t["cosa"] = t["azione"].map(AZIONI).fillna(t["azione"])
    t["importo"] = t["quantita"] * t["prezzo"]
    colonne = (["portafoglio"] if con_portafoglio else []) + \
        ["ts", "cosa", "nome", "simbolo", "importo", "prezzo", "pnl", "motivo"]
    st.dataframe(t[colonne], hide_index=True, width="stretch", height=altezza or "auto",
                 column_config={
                     "portafoglio": "Portafoglio",
                     "ts": st.column_config.DatetimeColumn("Quando (UTC)", format="DD/MM/YY HH:mm"),
                     "cosa": "Operazione", "nome": "Mercato", "simbolo": "Simbolo",
                     "importo": st.column_config.NumberColumn("Importo", format="%.0f $"),
                     "prezzo": st.column_config.NumberColumn("Prezzo", format="%.4f"),
                     "pnl": st.column_config.NumberColumn("Guadagno", format="%+.2f $"),
                     "motivo": "Perché",
                 })


def segnali_bot(broker, p: dict) -> None:
    stati = broker.stati()
    if not stati:
        st.info("Ancora nessun dato: compare dopo il primo giro del bot.")
        return
    t = pd.DataFrame(stati.values())
    sent = sistema().sentimenti()
    t["notizie"] = t["simbolo"].map(lambda s: sent.get(s, {}).get("punteggio"))
    conteggio = t["segnale"].value_counts()
    st.markdown(
        f'<div class="td-chips">{chip(f"{conteggio.get(1, 0)} in rialzo", "green")}'
        f'{chip(f"{conteggio.get(-1, 0)} in ribasso", "red")}'
        f'{chip(f"{conteggio.get(0, 0)} neutri", "violet")}</div>',
        unsafe_allow_html=True,
    )
    f1, f2 = st.columns([1, 2])
    solo_attivi = f1.toggle("Solo segnali attivi", True, key=f"attivi_{p['id']}")
    cerca = f2.text_input("Cerca", "", key=f"cerca_{p['id']}", placeholder="🔎 Cerca: BTC, Eni, oro…",
                          label_visibility="collapsed")
    t["nome"] = t["simbolo"].map(nome_simbolo)
    if solo_attivi:
        t = t[t["segnale"] != 0]
    if cerca:
        t = t[t["simbolo"].str.contains(cerca, case=False) | t["nome"].str.contains(cerca, case=False)]
    ha_punteggio = "punteggio" in t.columns and t["punteggio"].notna().any()
    if ha_punteggio:
        t = t.assign(_abs_p=t["punteggio"].abs()).sort_values("_abs_p", ascending=False).drop(columns="_abs_p")
    t["segnale"] = t["segnale"].map(SEGNALE)
    t["mercato"] = t["mercato"].map(nome_mercato)
    t["aperto"] = t["aperto"].map({1: "🟢 aperto", 0: "🌙 chiuso"})
    t["umore"] = t["notizie"].map(etichetta)
    colonne = ["nome", "simbolo", "mercato", "segnale"] + (["punteggio"] if ha_punteggio else []) + [
        "umore", "prezzo", "aperto", "nota"
    ]
    st.dataframe(t[colonne],
                 hide_index=True, width="stretch", height=380,
                 column_config={"nome": "Mercato", "simbolo": "Simbolo", "mercato": "Categoria",
                                "segnale": "Il grafico dice",
                                "punteggio": st.column_config.NumberColumn("Punteggio", format="%+.2f"),
                                "umore": "Le notizie dicono",
                                "prezzo": st.column_config.NumberColumn("Prezzo", format="%.4f"),
                                "aperto": "Borsa", "nota": "Note del bot"})


# --------------------------------------------------------------------------- ordini manuali

def accesso_ordini() -> bool:
    if not sul_web():
        return True  # sul tuo PC la password non serve
    password, token = segreto("PASSWORD_ORDINI"), segreto("GITHUB_TOKEN")
    if not (password and token):
        st.info("Gli ordini dal sito non sono ancora attivi: vanno impostati la password e il token GitHub "
                "nei Secrets dell'app su Streamlit (vedi il README del progetto).")
        return False
    if st.session_state.get("ordini_ok"):
        return True
    with st.form("accesso"):
        st.markdown("🔒 **Inserisci la password per fare ordini**")
        tentativo = st.text_input("Password", type="password", label_visibility="collapsed")
        if st.form_submit_button("Entra", type="primary"):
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


def stato_ordini(p: dict) -> None:
    eseguiti = broker_di(p).ordini(20)
    fatti = {o["id"] for o in eseguiti}
    un_ora_fa = datetime.now(timezone.utc).timestamp() - 3600
    attesa = [o for o in ordini_inviati() if o not in fatti
              and datetime.strptime(o[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp() > un_ora_fa]
    if attesa:
        st.info(f"⏳ {len(attesa)} ordine/i in viaggio verso il bot: di solito arrivano in 1-3 minuti.")
    if eseguiti:
        sezione("📬 I tuoi ultimi ordini")
        t = pd.DataFrame(eseguiti)
        t["ts"] = pd.to_datetime(t["ts"]).dt.tz_convert(None)
        t["azione"] = t["azione"].map({"long": "🟢 compra", "short": "🔴 vendi allo scoperto", "chiudi": "✖ chiudi"})
        st.dataframe(t[["ts", "simbolo", "azione", "importo", "esito"]], hide_index=True, width="stretch",
                     column_config={"ts": st.column_config.DatetimeColumn("Eseguito (UTC)", format="DD/MM HH:mm"),
                                    "simbolo": "Simbolo", "azione": "Ordine", "esito": "Esito",
                                    "importo": st.column_config.NumberColumn("Importo", format="%.0f $")})


def scheda_notizie(simbolo: str, mercato: str) -> None:
    """Riquadro con l'umore di notizie e social su un mercato."""
    if mercato == "simulato":
        return
    try:
        a = analisi_notizie(simbolo, mercato)
    except Exception as e:
        st.caption(f"Notizie non disponibili ({e})")
        return
    social = (f" · social: {a['social_rialzo']} 🐂 rialzisti / {a['social_ribasso']} 🐻 ribassisti"
              if a["n_social"] else "")
    st.markdown(f"📰 **Le notizie dicono:** {etichetta(a['punteggio'])} ({a['punteggio']:+.2f}) "
                f"· {a['n_notizie']} notizie nelle ultime 48 ore{social}")
    if a["titoli"]:
        with st.expander("Leggi i titoli"):
            for n in a["titoli"][:10]:
                st.markdown(f"{'🟢' if n['punteggio'] > 0.05 else '🔴' if n['punteggio'] < -0.05 else '⚪'} "
                            f"[{n['titolo']}]({n['link']}) · *{n['fonte']}*")


def ordine_manuale(p: dict, gia_autenticato: bool = False) -> None:
    if gia_autenticato:
        if sul_web() and not segreto("GITHUB_TOKEN"):
            st.info("Gli ordini dal sito non sono ancora attivi: manca `GITHUB_TOKEN` nei Secrets di Streamlit.")
            return
    elif not accesso_ordini():
        return
    c = st.columns([2, 3, 1.3])
    cat = c[0].selectbox("Categoria", MERCATI, format_func=nome_mercato, key=f"man_cat_{p['id']}")
    simboli = CATEGORIE[cat]["simboli"]
    simbolo = c[1].selectbox("Mercato", list(simboli), format_func=lambda s: f"{simboli[s]} · {s}",
                             key=f"man_sim_{p['id']}")
    importo = c[2].number_input("Importo $", min_value=10.0, value=500.0, step=100.0, key=f"man_imp_{p['id']}")
    scheda_notizie(simbolo, cat)
    b = st.columns(3)
    compra = b[0].button("🟢 Compra (rialzo)", width="stretch", type="primary", key=f"man_buy_{p['id']}")
    short = b[1].button("🔴 Vendi allo scoperto (ribasso)", width="stretch", key=f"man_short_{p['id']}")
    chiudi = b[2].button("✖ Chiudi la posizione", width="stretch", key=f"man_close_{p['id']}")
    conf = cfg()

    if remoto():  # il bot è nel cloud: l'ordine viaggia via GitHub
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
        b = broker_di(p)
        try:
            df = scarica_candele(simbolo, cat, conf["intervallo"], 5)
            prezzo = float(df.close.iloc[-1])
            if not mercato_aperto(df, conf["intervallo"], cat):
                st.error(f"Il mercato di {simboli[simbolo]} è chiuso in questo momento. Riprova quando apre.")
                return
            if chiudi:
                r = b.chiudi(simbolo, prezzo, conf["commissione_pct"], conf["slippage_pct"], "manuale")
                st.success(f"Posizione su {simbolo} chiusa: guadagno {r['pnl']:+,.2f} $")
            else:
                verso = 1 if compra else -1
                r = b.apri(simbolo, cat, verso, importo, prezzo, conf["commissione_pct"], conf["slippage_pct"],
                           conf["stop_loss_pct"], conf["take_profit_pct"], "manuale")
                st.success(f"{FRECCIA[verso]}: {r['quantita']:.6g} {simbolo} a {r['prezzo']:,.4f}")
        except Exception as e:
            st.error(str(e))


# =========================================================================== STORICO

def pagina_storico() -> None:
    intestazione("📜", "Storico", "Tutti gli acquisti e le vendite dei 5 agenti e tuoi, dal primo giorno, con la motivazione di ogni scelta.")
    nomi = [p["nome"] for p in portafogli()]
    righe, riepiloghi = [], []
    for p in portafogli():
        b = broker_di(p)
        ops = b.operazioni(100000)
        for o in ops:
            o["portafoglio"] = p["nome"]
        righe += ops
        ch = [o for o in ops if o["pnl"] is not None]
        vinte = [o for o in ch if o["pnl"] > 0]
        riepiloghi.append({
            "Portafoglio": p["nome"], "Operazioni": len(ops),
            "Rialzi aperti": sum(o["azione"] == "APRI LONG" for o in ops),
            "Ribassi aperti": sum(o["azione"] == "APRI SHORT" for o in ops),
            "Chiuse": len(ch), "Vinte %": len(vinte) / len(ch) * 100 if ch else None,
            "Commissioni $": sum(o["commissione"] or 0.0 for o in ops),
            "Guadagno chiuso $": sum(o["pnl"] for o in ch),
            "Migliore $": max((o["pnl"] for o in ch), default=None),
            "Peggiore $": min((o["pnl"] for o in ch), default=None),
        })

    with st.container(border=True):
        sezione("📊 Riepilogo per portafoglio")
        st.dataframe(pd.DataFrame(riepiloghi), hide_index=True, width="stretch", column_config={
            "Vinte %": st.column_config.NumberColumn(format="%.0f%%"),
            "Commissioni $": st.column_config.NumberColumn(format="%.2f $"),
            "Guadagno chiuso $": st.column_config.NumberColumn(format="%+.2f $"),
            "Migliore $": st.column_config.NumberColumn(format="%+.2f $"),
            "Peggiore $": st.column_config.NumberColumn(format="%+.2f $")})

    if not righe:
        st.info("Ancora nessuna operazione: compaiono qui dopo i primi giri del bot.")
        return
    tutte = pd.DataFrame(righe)

    chiuse = tutte[tutte["pnl"].notna()].copy()
    if not chiuse.empty:
        with st.container(border=True):
            sezione("💹 Guadagno delle operazioni chiuse nel tempo", "Somma progressiva dei guadagni e delle perdite.")
            fig = go.Figure()
            for i, nome in enumerate(nomi):
                c = chiuse[chiuse["portafoglio"] == nome].sort_values("ts")
                if not c.empty:
                    fig.add_trace(go.Scatter(x=pd.to_datetime(c["ts"]), y=c["pnl"].cumsum(), mode="lines+markers",
                                             name=nome, line=dict(width=2.5, shape="hv",
                                                                  color=PALETTE[i % len(PALETTE)])))
            fig.add_hline(y=0, line_dash="dot", line_color=GRIGIO)
            fig.update_yaxes(ticksuffix=" $")
            st.plotly_chart(stile_grafico(fig, 300), width="stretch")

    with st.container(border=True):
        sezione("🔎 Tutte le operazioni")
        scelti = st.pills("Portafogli", nomi, selection_mode="multi", default=nomi, key="st_port")
        f = st.columns([3, 2])
        tipo = f[0].pills("Tipo", ["Tutte", "Rialzi", "Ribassi", "Chiusure"],
                          default="Tutte", key="st_tipo") or "Tutte"
        cerca = f[1].text_input("Cerca", placeholder="🔎 BTC, Apple, oro…", key="st_cerca")
        t = tutte[tutte["portafoglio"].isin(scelti or nomi)]
        filtro = {"Rialzi": "APRI LONG", "Ribassi": "APRI SHORT"}
        if tipo in filtro:
            t = t[t["azione"] == filtro[tipo]]
        elif tipo == "Chiusure":
            t = t[t["azione"].str.startswith("CHIUDI")]
        if cerca:
            nomi_s = t["simbolo"].map(nome_simbolo)
            t = t[t["simbolo"].str.contains(cerca, case=False) | nomi_s.str.contains(cerca, case=False)]
        t = t.sort_values("ts", ascending=False)
        st.caption(f"{len(t)} operazioni")
        tabella_operazioni(t.to_dict("records"), con_portafoglio=True, altezza=520)
        st.download_button("⬇️ Scarica lo storico (Excel/CSV)", t.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                           "storico_operazioni.csv", "text/csv")


# =========================================================================== GIOCA (REGISTRAZIONE E LOGIN)

def pagina_gioca() -> None:
    intestazione("🎮", "Gioca anche tu",
                 "Registrati gratis, ricevi 10.000 $ virtuali come i 5 agenti ed entra in classifica.")
    if g := st.session_state.get("giocatore"):
        tutti = sorted((riepilogo(x) for x in portafogli()), key=lambda r: r["rendimento"], reverse=True)
        pos_idx = next((i for i, r in enumerate(tutti) if r["p"]["id"] == g["id"]), None)
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"### {g['emoji']} {g['nome']}")
            c1.caption(f"Posizione attuale in classifica: **{medaglia(pos_idx)}** su {len(tutti)}"
                       if pos_idx is not None else "Portafoglio pronto in classifica!")
            if c2.button("🚪 Esci", width="stretch", key="gioca_logout"):
                st.session_state.pop("giocatore", None)
                st.rerun()
        dettaglio(come_portafoglio(g), gia_autenticato=True)
        return

    if sul_web() and not scrittura_remota_attiva():
        st.warning("Le registrazioni e gli ordini dal sito richiedono `GITHUB_TOKEN` nei Secrets dell'app su "
                   "Streamlit (vedi la sezione *Ordini e registrazioni dal sito* nel README).")

    tab_reg, tab_login = st.tabs(["✨ Registrati (10.000 $ gratis)", "🔑 Accedi"])
    with tab_reg:
        with st.form("form_reg"):
            nome_r = st.text_input("Nome giocatore", max_chars=20, placeholder="es. Luca")
            st.caption("Non serve email: scegli solo un nome per la classifica (3-20 caratteri) e una password.")
            avatar_r = st.pills("Scegli un avatar", AVATAR_GIOCATORI, default=AVATAR_GIOCATORI[0],
                                key="reg_avatar") or AVATAR_GIOCATORI[0]
            pw1 = st.text_input("Password (almeno 6 caratteri)", type="password")
            pw2 = st.text_input("Conferma password", type="password")
            if st.form_submit_button("🚀 Crea il mio portafoglio da 10.000 $", type="primary"):
                if pw1 != pw2:
                    st.error("Le due password non coincidono.")
                else:
                    try:
                        pub = registra_giocatore(nome_r, avatar_r, pw1)
                        st.session_state["giocatore"] = pub
                        st.success(f"Benvenuto {pub['emoji']} {pub['nome']}! Portafoglio da 10.000 $ creato.")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))

    with tab_login:
        with st.form("form_login"):
            nome_l = st.text_input("Nome giocatore", max_chars=20, placeholder="es. Luca")
            pw_l = st.text_input("Password", type="password")
            if st.form_submit_button("🔓 Entra nel tuo portafoglio", type="primary"):
                try:
                    pub = accedi_giocatore(nome_l, pw_l)
                    st.session_state["giocatore"] = pub
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
