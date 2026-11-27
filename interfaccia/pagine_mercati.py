"""Pagine sui mercati: notizie e social, backtest, impostazioni."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from trading.backtest import esegui_backtest
from trading.config import salva_config
from trading.dati import INTERVALLI
from trading.notizie import etichetta
from trading.strategie import STRATEGIE, parametri_completi
from trading.universo import CATEGORIE, MERCATI, nome_simbolo

from .base import (GRIGIO, PALETTE, ROSSO, VERDE, broker_di, candele, cfg, chip, dollari, intestazione,
                   nome_mercato, nome_strategia, portafogli, pubblica_config, remoto, sezione, sistema,
                   stile_grafico, sul_web)
from .pagine_conto import scheda_notizie


# =========================================================================== NOTIZIE

def pagina_notizie() -> None:
    intestazione("📰", "Notizie e social",
                 "Cosa dicono il mondo e i social sui mercati. I bot lo usano prima di comprare o vendere.")
    s = sistema()
    sent = pd.DataFrame(s.sentimenti().values())
    fg = s.get_meta("paura_avidita_crypto", "")

    c = st.columns(3)
    with c[0].container(border=True):
        if fg:
            valore, classe = fg.split("|")
            traduzione = {"Extreme Fear": "paura estrema 😱", "Fear": "paura 😟", "Neutral": "neutrale 😐",
                          "Greed": "avidità 🤑", "Extreme Greed": "avidità estrema 🚀"}.get(classe, classe)
            st.metric("🪙 Umore del mercato crypto", f"{valore}/100", traduzione, delta_color="off")
            st.progress(int(valore) / 100)
        else:
            st.metric("🪙 Umore del mercato crypto", "—")
    with c[1].container(border=True):
        media = sent["punteggio"].mean() if not sent.empty else None
        st.metric("🌍 Umore medio delle notizie", f"{media:+.2f}" if media is not None else "—",
                  etichetta(media) if media is not None else None, delta_color="off",
                  help="Media dei punteggi di tutti i mercati analizzati: da -1 (pessimo) a +1 (ottimo).")
    with c[2].container(border=True):
        n = int(sent["n_notizie"].sum()) if not sent.empty else 0
        st.metric("🗞️ Notizie lette nell'ultimo giro", f"{n:,}".replace(",", "."),
                  f"{len(sent)} mercati analizzati", delta_color="off")

    with st.expander("ℹ️ Come usano le notizie i bot"):
        soglie = {**{"soglia_entrata": 0.15, "soglia_uscita": 0.45}, **cfg().get("notizie", {})}
        st.markdown(
            "- Il bot legge i titoli di **Google News** e **Yahoo Finance** delle ultime 48 ore e i messaggi del social "
            "**StockTwits** (dove chi investe segna se è 🐂 rialzista o 🐻 ribassista).\n"
            "- Un programma di analisi del testo dà a ogni titolo un voto da -1 a +1; le notizie recenti pesano di più.\n"
            "- Il punteggio delle notizie entra direttamente nella valutazione di tutti i 5 agenti (in particolare "
            "**🌍 Sofia** lo combina con l'umore generale dei mercati).\n"
            f"- Se il grafico dice *compra* ma le notizie sono sotto **{-soglie['soglia_entrata']:+.2f}**, il bot "
            "**rinuncia** (e viceversa per le scommesse al ribasso).\n"
            f"- Se le notizie diventano molto contrarie (oltre **{soglie['soglia_uscita']:.2f}**), il bot **chiude in "
            "anticipo** la posizione.\n"
            "- Tutto gratis, senza abbonamenti: il voto viene calcolato sul tuo computer o nel cloud.")

    if not sent.empty:
        sent["nome"] = sent["simbolo"].map(nome_simbolo)
        sent = sent[(sent["n_notizie"] + sent["n_social"]) >= 3]
        col = st.columns(2)
        for colonna, titolo, crescente, colore in ((col[0], "😀 Notizie più positive", False, VERDE),
                                                   (col[1], "😟 Notizie più negative", True, ROSSO)):
            with colonna.container(border=True):
                sezione(titolo)
                top = sent.sort_values("punteggio", ascending=crescente).head(8)
                fig = go.Figure(go.Bar(x=top["punteggio"], y=top["nome"], orientation="h", marker_color=colore,
                                       marker_cornerradius=8, text=[f"{v:+.2f}" for v in top["punteggio"]],
                                       textposition="outside"))
                fig.update_yaxes(autorange="reversed")
                fig.update_xaxes(range=[-1, 1])
                st.plotly_chart(stile_grafico(fig, 300).update_layout(showlegend=False, hovermode=False),
                                width="stretch")

    with st.container(border=True):
        sezione("🔎 Analizza un mercato adesso", "Legge subito notizie e social sul mercato che scegli.")
        c = st.columns([2, 3])
        cat = c[0].selectbox("Categoria", [m for m in MERCATI if m != "simulato"], format_func=nome_mercato,
                             key="nz_cat")
        simboli = CATEGORIE[cat]["simboli"]
        simbolo = c[1].selectbox("Mercato", list(simboli), format_func=lambda x: f"{simboli[x]} · {x}", key="nz_sim")
        scheda_notizie(simbolo, cat)

    notizie = s.ultime_notizie(150)
    with st.container(border=True):
        sezione("🗞️ Ultimi titoli letti dal bot")
        if notizie:
            t = pd.DataFrame(notizie)
            t["voto"] = t["punteggio"].map(lambda v: "🟢" if v > 0.05 else "🔴" if v < -0.05 else "⚪")
            t["mercato"] = t["simbolo"].map(nome_simbolo)
            t["pubblicata"] = pd.to_datetime(t["pubblicata"])
            st.dataframe(t[["voto", "pubblicata", "mercato", "titolo", "fonte", "link"]], hide_index=True,
                         width="stretch", height=480,
                         column_config={"voto": "", "pubblicata": st.column_config.DatetimeColumn(
                             "Uscita (UTC)", format="DD/MM HH:mm"), "mercato": "Mercato", "titolo": "Titolo",
                             "fonte": "Fonte", "link": st.column_config.LinkColumn("Apri", display_text="leggi ↗")})
        else:
            st.info("I titoli compaiono dopo il prossimo giro del bot.")


# =========================================================================== BACKTEST

def grafico_backtest(df: pd.DataFrame, ris: dict) -> go.Figure:
    osc = {k: v for k, (v, tipo) in ris["indicatori"].items() if tipo == "oscillatore"}
    righe = 3 if osc else 2
    fig = make_subplots(rows=righe, cols=1, shared_xaxes=True, vertical_spacing=0.04,
                        row_heights=[0.55, 0.18, 0.27] if osc else [0.65, 0.35])
    fig.add_trace(go.Candlestick(x=df.index, open=df.open, high=df.high, low=df.low, close=df.close, name="Prezzo",
                                 increasing_line_color=VERDE, decreasing_line_color=ROSSO), 1, 1)
    for i, (nome, (serie, tipo)) in enumerate(ris["indicatori"].items()):
        if tipo == "prezzo":
            fig.add_trace(go.Scatter(x=serie.index, y=serie, name=nome, line=dict(width=1.4, color=PALETTE[i + 1])), 1, 1)
    op = ris["operazioni"]
    if not op.empty:
        for azione, simbolo, colore, etichetta_ in (("APRI LONG", "triangle-up", VERDE, "Compra"),
                                                    ("APRI SHORT", "triangle-down", ROSSO, "Vende allo scoperto")):
            o = op[op["azione"] == azione]
            fig.add_trace(go.Scatter(x=o["ts"], y=o["prezzo"], mode="markers", name=etichetta_, text=o["motivo"],
                                     marker=dict(symbol=simbolo, size=12, color=colore,
                                                 line=dict(width=1, color="white"))), 1, 1)
        o = op[op["azione"].str.startswith("CHIUDI")]
        fig.add_trace(go.Scatter(x=o["ts"], y=o["prezzo"], mode="markers", name="Chiude",
                                 text=[f"{m}: {p:+.2f} $" for m, p in zip(o["motivo"], o["pnl"])],
                                 marker=dict(symbol="x", size=9, color=GRIGIO)), 1, 1)
    for i, (nome, serie) in enumerate(osc.items()):
        fig.add_trace(go.Scatter(x=serie.index, y=serie, name=nome, line=dict(width=1.4, color=PALETTE[i + 1])), 2, 1)
    fig.add_trace(go.Scatter(x=ris["equity"].index, y=ris["equity"], name="Strategia", fill="tozeroy",
                             fillcolor="rgba(124,108,255,.10)", line=dict(color=PALETTE[0], width=2.5)), righe, 1)
    fig.add_trace(go.Scatter(x=ris["buy_hold"].index, y=ris["buy_hold"], name="Compra e tieni",
                             line=dict(color=GRIGIO, width=1.5, dash="dot")), righe, 1)
    stile_grafico(fig, 780).update_layout(xaxis_rangeslider_visible=False)
    return fig


def pagina_backtest() -> None:
    intestazione("🧪", "Backtest", "Prova una strategia sul passato di qualsiasi mercato: avrebbe guadagnato?")
    conf = cfg()
    with st.container(border=True):
        c = st.columns([2, 3, 1, 1])
        cat = c[0].selectbox("Categoria", MERCATI + ["altro"],
                             format_func=lambda k: "✏️ Altro simbolo…" if k == "altro" else nome_mercato(k))
        if cat == "altro":
            simbolo = c[1].text_input("Simbolo Yahoo Finance o Binance (es. ADAUSDT, ^GDAXI, ENI.MI)", "ENI.MI")
            mercato = "crypto" if simbolo.upper().endswith("USDT") else "azioni_altre"
        else:
            simboli = CATEGORIE[cat]["simboli"]
            simbolo = c[1].selectbox("Mercato", list(simboli), format_func=lambda s: f"{simboli[s]} · {s}")
            mercato = cat
        intervallo = c[2].selectbox("Candele", list(INTERVALLI), index=list(INTERVALLI).index("1h"))
        n = c[3].number_input("Quante", 100, 5000, 1000, step=100)

        c = st.columns([2, 1, 1, 1, 1])
        ordine_strat = [k for k, v in STRATEGIE.items() if v.get("persona")] + [
            k for k, v in STRATEGIE.items() if not v.get("persona")
        ]
        strategia = c[0].selectbox("Strategia", ordine_strat, format_func=nome_strategia)
        sl = c[1].number_input("Stop loss %", 0.0, 50.0, float(conf["stop_loss_pct"]), 0.5, help="0 = nessuno")
        tp = c[2].number_input("Take profit %", 0.0, 200.0, float(conf["take_profit_pct"]), 0.5, help="0 = nessuno")
        comm = c[3].number_input("Commissione %", 0.0, 2.0, float(conf["commissione_pct"]), 0.01)
        short = c[4].toggle("Short", True, help="Permetti anche vendite allo scoperto (ribasso)")
        st.caption(STRATEGIE[strategia]["descrizione"])
        if STRATEGIE[strategia].get("persona"):
            st.caption("Nota: nel backtest su un solo mercato forza relativa, umore globale e consenso sono "
                       "approssimati sul mercato scelto e senza notizie storiche.")

        base = parametri_completi(strategia, conf.get("parametri_strategie", {}).get(strategia))
        cols = st.columns(max(len(base), 1))
        params = {k: col.number_input(k.capitalize(), value=v, step=0.01 if isinstance(v, float) else 1,
                                      key=f"bt_{strategia}_{k}") for col, (k, v) in zip(cols, base.items())}
        b = st.columns([1.4, 1.4, 2.2])
        esegui = b[0].button("▶ Prova", type="primary", width="stretch")
        confronta = b[1].button("⚖️ Confronta tutte", width="stretch")

    opzioni = dict(capitale=10000.0, commissione_pct=comm, slippage_pct=conf["slippage_pct"], stop_loss_pct=sl,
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
                    p = parametri_completi(k, conf.get("parametri_strategie", {}).get(k))
                    righe.append({"Strategia": nome_strategia(k), **esegui_backtest(df, k, p, **opzioni)["statistiche"]})
            st.session_state["confronto"] = (simbolo, len(df), pd.DataFrame(righe).sort_values(
                "Rendimento strategia %", ascending=False))

    if "confronto" in st.session_state:
        simb, n_c, t = st.session_state["confronto"]
        with st.container(border=True):
            sezione(f"⚖️ Tutte le strategie su {nome_simbolo(simb)} ({n_c} candele)")
            st.dataframe(t, hide_index=True, width="stretch",
                         column_config={k: st.column_config.NumberColumn(format="%.2f") for k in t.columns[1:]})
    elif "bt" in st.session_state:
        simb, df, ris = st.session_state["bt"]
        s = ris["statistiche"]
        sezione(f"Risultato su {nome_simbolo(simb)}",
                f"{len(df)} candele dal {df.index[0]:%d/%m/%Y} al {df.index[-1]:%d/%m/%Y}, partendo da 10.000 $")
        c = st.columns(4)
        c[0].metric("Rendimento della strategia", f"{s['Rendimento strategia %']:+.2f}%",
                    f"{s['Rendimento strategia %'] - s['Buy & hold %']:+.2f}% rispetto a comprare e tenere", border=True)
        c[1].metric("Comprare e tenere", f"{s['Buy & hold %']:+.2f}%", border=True,
                    help="Quanto avresti fatto comprando all'inizio e vendendo alla fine.")
        c[2].metric("Peggior discesa", f"{s['Max drawdown %']:.2f}%", border=True,
                    help="La perdita più grande dal punto più alto (max drawdown).")
        c[3].metric("Operazioni vinte", f"{s['Win rate %']:.0f}%",
                    f"{s['Operazioni chiuse']} operazioni, {s['Di cui short']} al ribasso", delta_color="off", border=True)
        with st.container(border=True):
            st.plotly_chart(grafico_backtest(df, ris), width="stretch")
        if not ris["operazioni"].empty:
            with st.expander(f"Elenco operazioni ({len(ris['operazioni'])})"):
                st.dataframe(ris["operazioni"], hide_index=True, width="stretch")


# =========================================================================== IMPOSTAZIONI

def pagina_impostazioni() -> None:
    intestazione("⚙️", "Impostazioni", "Le regole del gioco: strategie, rischio, notizie e mercati da seguire.")
    conf = cfg()
    if sul_web():
        st.info("Dal sito le impostazioni si possono solo guardare: per cambiarle apri la dashboard sul PC "
                "(avvia.bat) e salva, verranno inviate al bot nel cloud.")
    elif remoto():
        st.caption("Salvando, le impostazioni vengono inviate a GitHub e il bot nel cloud le usa dal giro successivo.")

    with st.form("impostazioni"):
        nuovo = dict(conf)
        with st.container(border=True):
            sezione("🎯 Regole di trading", "Valgono per tutti i portafogli.")
            c = st.columns(4)
            nuovo["intervallo"] = c[0].selectbox("Candele", list(INTERVALLI),
                                                 index=list(INTERVALLI).index(conf["intervallo"]))
            nuovo["ciclo_secondi"] = c[1].number_input("Giro ogni (secondi, solo sul PC)", 60, 3600,
                                                       int(conf["ciclo_secondi"]))
            nuovo["allocazione_pct"] = c[2].number_input("% del portafoglio per operazione", 0.5, 100.0,
                                                         float(conf["allocazione_pct"]), 0.5)
            nuovo["stop_loss_pct"] = c[3].number_input("Stop loss %", 0.0, 50.0, float(conf["stop_loss_pct"]), 0.5)
            c = st.columns(4)
            nuovo["take_profit_pct"] = c[0].number_input("Take profit %", 0.0, 200.0,
                                                         float(conf["take_profit_pct"]), 0.5)
            nuovo["commissione_pct"] = c[1].number_input("Commissione %", 0.0, 2.0, float(conf["commissione_pct"]), 0.01)
            nuovo["slippage_pct"] = c[2].number_input("Slippage %", 0.0, 2.0, float(conf["slippage_pct"]), 0.01)

        with st.container(border=True):
            sezione("📰 Notizie e social")
            nz = {**{"attive": True, "soglia_entrata": 0.15, "soglia_uscita": 0.45, "minuti_cache": 60},
                  **conf.get("notizie", {})}
            c = st.columns(4)
            nz["attive"] = c[0].toggle("I bot leggono le notizie", nz["attive"])
            nz["soglia_entrata"] = c[1].number_input("Blocca l'entrata se contrarie oltre", 0.0, 1.0,
                                                     float(nz["soglia_entrata"]), 0.05)
            nz["soglia_uscita"] = c[2].number_input("Chiude in anticipo se contrarie oltre", 0.0, 1.0,
                                                    float(nz["soglia_uscita"]), 0.05)
            nz["minuti_cache"] = c[3].number_input("Rilegge le notizie ogni (minuti)", 15, 720,
                                                   int(nz["minuti_cache"]), 15)
            nuovo["notizie"] = nz

        with st.container(border=True):
            sezione("🏁 Portafogli in gara", "Il capitale nuovo si applica quando azzeri il portafoglio.")
            port = st.data_editor(
                pd.DataFrame(conf["portafogli"]), num_rows="fixed", width="stretch", hide_index=True,
                column_config={
                    "id": st.column_config.TextColumn("ID", disabled=True),
                    "nome": st.column_config.TextColumn("Nome", required=True),
                    "strategia": st.column_config.SelectboxColumn("Strategia", options=list(STRATEGIE) + ["manuale"],
                                                                  required=True),
                    "short": st.column_config.CheckboxColumn("Anche ribasso"),
                    "capitale": st.column_config.NumberColumn("Capitale $", min_value=100, format="%.0f"),
                    "attivo": st.column_config.CheckboxColumn("Attivo"),
                })

        with st.container(border=True):
            sezione("🌍 Mercati da seguire")
            cols = st.columns(3)
            cat_attive = {}
            for i, (k, info) in enumerate(CATEGORIE.items()):
                cat_attive[k] = cols[i % 3].toggle(f"{info['nome']} ({len(info['simboli'])})",
                                                   conf.get("categorie_attive", {}).get(k, False), key=f"cat_{k}")
            nuovo["categorie_attive"] = cat_attive
            esclusi = st.text_input("Simboli da escludere (separati da virgola)",
                                    ", ".join(conf.get("simboli_esclusi", [])))
            st.caption("Aggiungi altri mercati: simboli Binance per le crypto (es. `WIFUSDT`), Yahoo Finance per il "
                       "resto (es. `ISP.MI`, `^OSEAX`, `SI=F`).")
            extra = st.data_editor(
                pd.DataFrame(conf.get("simboli_extra", []), columns=["simbolo", "mercato"]),
                num_rows="dynamic", width="stretch", hide_index=True, key="extra",
                column_config={"simbolo": st.column_config.TextColumn("Simbolo extra"),
                               "mercato": st.column_config.SelectboxColumn("Categoria", options=MERCATI)})

        with st.container(border=True):
            sezione("🧠 Parametri delle strategie")
            par = {}
            gruppi = [
                ("Agenti in gara", [(k, info) for k, info in STRATEGIE.items() if info.get("persona")]),
                ("Strategie classiche (opzionali)", [(k, info) for k, info in STRATEGIE.items() if not info.get("persona")]),
            ]
            for titolo_gruppo, elementi in gruppi:
                if not elementi:
                    continue
                st.markdown(f"**{titolo_gruppo}**")
                for inizio in range(0, len(elementi), 3):
                    blocco = elementi[inizio:inizio + 3]
                    cols = st.columns(3)
                    for col, (k, info) in zip(cols, blocco):
                        with col:
                            st.caption(info["nome"])
                            attuali = parametri_completi(k, conf.get("parametri_strategie", {}).get(k))
                            par[k] = {p: st.number_input(p, value=v, step=0.01 if isinstance(v, float) else 1,
                                                         key=f"cfg_{k}_{p}") for p, v in attuali.items()}
            nuovo["parametri_strategie"] = par

        if st.form_submit_button("💾 Salva impostazioni", type="primary", disabled=sul_web()):
            nuovo["portafogli"] = [
                {"id": r["id"], "nome": str(r["nome"]), "strategia": r["strategia"], "short": bool(r["short"]),
                 "capitale": float(r["capitale"]), "attivo": bool(r["attivo"])} for r in port.to_dict("records")]
            nuovo["simboli_esclusi"] = [s.strip() for s in esclusi.split(",") if s.strip()]
            nuovo["simboli_extra"] = [
                {"simbolo": str(r["simbolo"]).strip(), "mercato": r.get("mercato") or "azioni_altre"}
                for r in extra.to_dict("records") if isinstance(r.get("simbolo"), str) and r["simbolo"].strip()]
            salva_config(nuovo)
            if remoto():
                with st.spinner("Invio le impostazioni al bot nel cloud…"):
                    errore = pubblica_config()
                if errore:
                    st.error(f"Salvate sul PC ma non inviate a GitHub: {errore}")
                    return
            st.success("Impostazioni salvate!")
            st.rerun()

    with st.expander(f"🌍 Elenco completo dei mercati ({sum(len(c['simboli']) for c in CATEGORIE.values())})"):
        st.dataframe(pd.DataFrame([{"Categoria": info["nome"], "Simbolo": s, "Nome": n}
                                   for info in CATEGORIE.values() for s, n in info["simboli"].items()]),
                     hide_index=True, width="stretch", height=400)

    with st.container(border=True):
        sezione("🔄 Ricomincia da zero")
        if remoto():
            st.caption("Con il bot nel cloud i portafogli si azzerano da GitHub: Actions → \"Bot trading demo\" → "
                       "Run workflow → spunta \"azzera\".")
            return
        nomi = {p["nome"]: p for p in portafogli()}
        c = st.columns([2, 2, 1])
        scelti = c[0].multiselect("Portafogli da azzerare", list(nomi), default=list(nomi))
        conferma = c[1].checkbox("Sì, cancella posizioni, operazioni e storico dei portafogli scelti")
        if c[2].button("Azzera", disabled=not (conferma and scelti)):
            for n in scelti:
                broker_di(nomi[n]).reset(float(nomi[n]["capitale"]))
            st.success(f"Azzerati: {', '.join(scelti)}")
