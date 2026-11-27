"""Dashboard web di Trading Demo.  Avvio:  streamlit run dashboard.py

Le pagine stanno nella cartella interfaccia/:
  base.py            dati, collegamento con GitHub, stile grafico
  pagine_conto.py    Classifica, Portafogli (con ordini manuali), Storico
  pagine_mercati.py  Notizie, Backtest, Impostazioni
"""
import streamlit as st

from interfaccia.base import (applica_stile, avvia_bot, cfg, n_mercati, remoto, repo_github, scarica_remoti,
                              sistema, stato_bot)
from interfaccia.pagine_conto import pagina_classifica, pagina_gioca, pagina_portafogli, pagina_storico
from interfaccia.pagine_mercati import pagina_backtest, pagina_impostazioni, pagina_notizie

st.set_page_config(page_title="Trading Demo", page_icon="📈", layout="wide",
                   initial_sidebar_state="collapsed" if remoto() else "expanded")
applica_stile()

pg_gioca = st.Page(pagina_gioca, title="Gioca", icon="🎮", url_path="gioca")
st.session_state["_page_gioca"] = pg_gioca

pagina = st.navigation([
    st.Page(pagina_classifica, title="Classifica", icon="🏆", url_path="classifica", default=True),
    pg_gioca,
    st.Page(pagina_portafogli, title="Portafogli", icon="💼", url_path="portafogli"),
    st.Page(pagina_storico, title="Storico", icon="📜", url_path="storico"),
    st.Page(pagina_notizie, title="Notizie", icon="📰", url_path="notizie"),
    st.Page(pagina_backtest, title="Backtest", icon="🧪", url_path="backtest"),
    st.Page(pagina_impostazioni, title="Impostazioni", icon="⚙️", url_path="impostazioni"),
], position="top")


@st.fragment(run_every=15)
def pannello_bot() -> None:
    testo, colore = stato_bot()
    {"green": st.success, "orange": st.warning, "red": st.error}[colore](f"🤖 {testo}")
    if remoto():
        st.caption(f"Il bot gira su GitHub ogni 15 minuti, anche a PC spento. Segue {n_mercati()} mercati. "
                   "Le pagine si aggiornano da sole.")
        if st.button("🔄 Aggiorna adesso", width="stretch"):
            scarica_remoti.clear()
            st.rerun()
        if repo_github():
            st.link_button("Apri il bot su GitHub ↗", f"https://github.com/{repo_github()}/actions", width="stretch")
    elif colore == "green":
        if st.button("⏹ Ferma il bot", width="stretch"):
            sistema().set_meta("bot_stop", 1)
            st.toast("Arresto richiesto: il bot si ferma entro pochi secondi")
    else:
        if st.button("▶ Avvia il bot", type="primary", width="stretch"):
            avvia_bot()
            st.toast("Bot avviato! Il primo giro richiede circa un minuto.")
            st.rerun(scope="fragment")


with st.sidebar:
    st.markdown("### 📈 Trading Demo")
    st.caption("Conti virtuali · **nessun soldo reale** · nessun ordine inviato ai mercati")
    if g := st.session_state.get("giocatore"):
        st.info(f"👤 Accesso: **{g['emoji']} {g['nome']}**")
        if st.button("🚪 Esci", key="sb_logout", width="stretch"):
            st.session_state.pop("giocatore", None)
            st.rerun()
    pannello_bot()
    st.caption(f"Candele da {cfg()['intervallo']} · stop mobili dinamici per gli agenti · "
               f"ordini manuali: SL {cfg()['stop_loss_pct']}% / TP {cfg()['take_profit_pct']}%")

pagina.run()
st.markdown('<div class="td-nota" style="text-align:center;margin-top:2rem">Trading Demo · un gioco con soldi '
            'finti · prezzi da Binance e Yahoo Finance · notizie da Google News, Yahoo e StockTwits</div>',
            unsafe_allow_html=True)
