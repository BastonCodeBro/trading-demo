# 📈 Trading Demo

Una gara di **trading automatico simulato** (paper trading) su ~230 mercati di tutto il mondo:
criptovalute, indici, azioni di USA, Europa, Asia e resto del mondo, ETF e obbligazioni, valute e materie prime.
I **prezzi sono reali** (presi gratis da Internet), i **soldi sono finti**: nessun broker, nessun account,
nessun ordine inviato ai mercati, nessun costo.

## Avvio

Doppio clic su **`avvia.bat`** → si apre il browser su <http://localhost:8501>.
Premi **▶ Avvia bot** nella barra laterale: la gara comincia. Il primo ciclo richiede circa un minuto
(scarica i prezzi di tutti i mercati), poi il bot ricontrolla tutto ogni 3 minuti.

## ☁️ Online, anche a PC spento

**Dashboard:** <https://trading-demo-bastoncodebro.streamlit.app> ·
**Bot:** <https://github.com/BastonCodeBro/trading-demo/actions>

- **Il bot** gira gratis su GitHub Actions ([.github/workflows/bot.yml](.github/workflows/bot.yml)).
  Per evitare i salti dello scheduler gratuito di GitHub, un **Cloudflare Worker** (`worker/`, piano gratuito)
  lancia puntualmente il bot **ogni 15 minuti** (`*/15 * * * *`), con backup orario su GitHub.
  I portafogli vengono salvati nel ramo `dati` del repository.
  Lo trovi in GitHub → scheda **Actions** → "Bot trading demo": da lì puoi anche farlo girare subito
  (**Run workflow**) o azzerare tutti i portafogli (spunta "azzera").
- **La dashboard** è pubblicata gratis su Streamlit Community Cloud e si apre da qualsiasi browser,
  anche dal telefono. Sul sito si può solo guardare; le impostazioni si cambiano dalla dashboard sul PC
  (`avvia.bat`), che le invia a GitHub.
- Con `"dati_remoti"` impostato in `config.json` anche la dashboard sul PC mostra i portafogli del cloud.
  Per tornare al bot sul PC basta svuotare quel valore (`"dati_remoti": ""`).
- GitHub a volte ritarda i giri programmati di qualche minuto: è normale.

### 🎮 Giocatori registrati e ordini manuali dal sito
- Nella pagina **🎮 Gioca** chiunque può registrarsi gratis scegliendo solo un nome giocatore, un avatar e una password: riceve subito **10.000 $ virtuali**, può comprare, vendere allo scoperto e chiudere posizioni ed entra nella **🏆 Classifica** insieme ai 5 agenti.
- Nella pagina Portafogli → "🎮 Tu" puoi operare con il portafoglio dell'amministratore dopo aver inserito `PASSWORD_ORDINI`.
- Sia le registrazioni (`giocatori/`) sia gli ordini (`ordini/`) vengono salvati nel ramo `ordini` del repository: per gli ordini il bot parte subito e li esegue in 1-3 minuti al prezzo di quel momento (solo se il mercato è aperto). Gli ordini rimasti in attesa più di un'ora vengono scartati.

Per attivarli (una volta sola):
1. **Token GitHub** – <https://github.com/settings/personal-access-tokens/new>: nome `trading-demo-ordini`,
   *Repository access* → *Only select repositories* → `trading-demo`,
   *Permissions* → *Contents* → **Read and write**. Genera e copia il token.
2. **Segreti su Streamlit** – <https://share.streamlit.io> → app `trading-demo-bastoncodebro` → ⋮ → *Settings* →
   *Secrets*, incolla (con il tuo token e una password a scelta) e salva:
   ```toml
   GITHUB_TOKEN = "github_pat_..."
   PASSWORD_ORDINI = "la-tua-password"
   ```
Il token resta nei Secrets di Streamlit (cifrati), mai nel codice. Sulla dashboard del PC la password non serve.

## I portafogli in gara

Ognuno parte con 10.000 $ finti e una personalità diversa. Tutti possono scommettere **al rialzo (long)**
e **al ribasso (short)**.

| Portafoglio | Ruolo | Strategia |
|---|---|---|
| 🚀 **Leonardo** | Il cacciatore di trend | Entra solo se il trend va nella stessa direzione su ore, giorni e settimana, meglio con conferma dei volumi e rottura dei massimi |
| ⚡ **Giulia** | La velocista | Compra i mercati più forti del mondo rispetto agli altri e scommette contro i più deboli; sostituisce le posizioni stanche se trova di meglio |
| 🔄 **Marco** | Il bastian contrario | Compra i ribassi esagerati ma solo nei mercati che salgono nel lungo periodo, evitando i mercati troppo nervosi |
| 🌍 **Sofia** | La stratega | Guarda l'umore dei mercati mondiali, le notizie e i social, e cosa fanno gli altri 4 agenti e il tuo portafoglio, dando più peso a chi sta guadagnando |
| 🤖 **Alessandro** | L'ingegnere IA | Modello di machine learning che impara su ogni mercato da tutti questi fattori e scommette solo se il guadagno previsto supera le commissioni |
| 🎮 **Tu** | Manuale | Il tuo portafoglio manuale per sfidare i 5 agenti, dalla pagina Portafogli |

**Cosa hanno in comune i 5 agenti:**
- Il bot controlla i mercati ogni 15 minuti e prende decisioni su **candele da 1 ora** confrontando tutti i 231 mercati tra loro (aprendo più posizioni insieme).
- Investono di più nei mercati calmi e di meno in quelli volatili, ma evitano i mercati troppo piatti rispetto alle commissioni (per non farsi erodere dai costi).
- Tengono al massimo 4 posizioni per categoria.
- Usano **stop mobili** che seguono il prezzo (al netto delle commissioni) per proteggere i guadagni.
- Le notizie molto contrarie bloccano un acquisto o fanno uscire prima.

Strategie, nomi, capitale e short sì/no si cambiano in **⚙️ Impostazioni** (dove restano disponibili anche
le strategie classiche come medie mobili, RSI, MACD, Bollinger e Donchian).

### Come funziona Alessandro (l'agente IA)
Gira **interamente sul tuo PC o su GitHub Actions**, gratis, senza servizi esterni né chiavi API. Per ogni mercato
studia i fattori multi-orizzonte (trend su ore/giorni/settimana, momentum, accelerazione, ipervenduto, breakout,
volumi, turbolenza e ATR), impara dalle ultime 400 candele orarie quanto si è mosso il prezzo nelle 24 ore successive,
scommette solo se il guadagno previsto supera ampiamente le commissioni e poi controlla notizie e umore generale del mercato.

## Le pagine

| Pagina | Cosa c'è |
|---|---|
| 🏆 **Classifica** | podio, rendimento dei 5 agenti e di tutti i giocatori iscritti, grafico comparativo nel tempo |
| 🎮 **Gioca** | registrazione gratis con nome e password per partire con 10.000 $ virtuali, fare ordini ed entrare in classifica |
| 💼 **Portafogli** | posizioni long/short, commissioni pagate, cosa "vede" ogni agente (con punteggi, notizie e note), operazioni; per il tuo portafoglio gli ordini manuali |
| 📜 **Storico** | riepilogo globale (con commissioni per portafoglio), grafico dei guadagni chiusi e registro completo di tutte le operazioni con le motivazioni di ogni scelta |
| 📰 **Notizie** | indice paura/avidità crypto, umore medio delle notizie, titoli letti dal bot e analisi immediata su qualsiasi mercato |
| 🧪 **Backtest** | prova qualsiasi agente o strategia classica sullo storico di qualsiasi mercato, con grafico e confronto |
| ⚙️ **Impostazioni** | regole, portafogli, parametri delle strategie, categorie di mercati attive, simboli extra, azzeramento |

## Regole della simulazione
- Commissione 0,1% + slippage 0,05% a ogni operazione.
- I 5 agenti decidono su candele da 1 ora, dimensionano ogni posizione sulla volatilità (ATR) con filtro anti-commissioni sui mercati piatti, stop mobili dinamici, limite di 4 posizioni per categoria e filtro su notizie/social.
- Per gli ordini manuali (e le eventuali strategie classiche opzionali) si usano i valori predefiniti in Impostazioni: stop loss 3%, take profit 6%, allocazione 3%.
- Short senza leva: si blocca come garanzia l'importo investito; non si può perdere più di quello.
- Quando una borsa è chiusa il bot non opera su quel mercato.
- I rendimenti sono nella valuta locale di ogni mercato: il cambio non viene convertito.
- I dati Yahoo per le borse possono avere ~15 minuti di ritardo.

## Mercati
- **crypto** → simboli Binance (`BTCUSDT`, `ETHUSDT`…)
- **tutto il resto** → simboli Yahoo Finance (`AAPL`, `ENI.MI`, `^N225`, `EURUSD=X`, `GC=F`…)
- **simulato** → prezzi inventati, sempre aperti (spento di default)

Altri simboli si aggiungono da Impostazioni → "Simbolo extra" (cercali su finance.yahoo.com).

## File
```
avvia.bat          avvia la dashboard (e installa tutto al primo avvio)
avvia_bot.bat      avvia solo il bot in una finestra
bot.py             bot automatico   (python bot.py --una-volta = un solo ciclo)
dashboard.py       interfaccia web (Streamlit)
config.json        impostazioni (modificabili anche dalla dashboard)
interfaccia/       pagine e stile grafico della dashboard (base, conti, mercati)
trading/           agenti, fattori, notizie, mercati, dati, strategie, broker demo, backtest
dati/              un database per portafoglio + registro del bot (si crea da solo)
```

> ⚠️ Programma a scopo di gioco e studio. I risultati simulati non garantiscono nulla sui mercati reali.
