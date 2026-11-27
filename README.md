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

- **Il bot** gira gratis su GitHub Actions ogni 15 minuti (file `.github/workflows/bot.yml`).
  I portafogli vengono salvati nel ramo `dati` del repository.
  Lo trovi in GitHub → scheda **Actions** → "Bot trading demo": da lì puoi anche farlo girare subito
  (**Run workflow**) o azzerare tutti i portafogli (spunta "azzera").
- **La dashboard** è pubblicata gratis su Streamlit Community Cloud e si apre da qualsiasi browser,
  anche dal telefono. Sul sito si può solo guardare; le impostazioni si cambiano dalla dashboard sul PC
  (`avvia.bat`), che le invia a GitHub.
- Con `"dati_remoti"` impostato in `config.json` anche la dashboard sul PC mostra i portafogli del cloud.
  Per tornare al bot sul PC basta svuotare quel valore (`"dati_remoti": ""`).
- GitHub a volte ritarda i giri programmati di qualche minuto: è normale.

### 🎮 Ordini manuali dal sito
Nella pagina Portafogli → "🎮 Il tuo portafoglio" puoi comprare, vendere allo scoperto e chiudere
anche dal sito, dopo aver inserito la password. L'ordine viene salvato nel ramo `ordini` del repository,
il bot parte subito e lo esegue in 1-3 minuti al prezzo di quel momento (solo se il mercato è aperto).
Gli ordini rimasti in attesa più di un'ora vengono scartati.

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

Ognuno parte con 10.000 $ finti e una strategia diversa. Tutti possono scommettere **al rialzo (long)**
e **al ribasso (short)**.

| Portafoglio | Strategia | Idea |
|---|---|---|
| 🚀 Trend | Incrocio medie mobili | segue la tendenza |
| ⚡ Momentum | MACD | cavalca l'accelerazione dei prezzi |
| 🔄 Contrarian | RSI | va contro gli eccessi (ipercomprato → short, ipervenduto → long) |
| 💥 Breakout | Canale di Donchian | entra quando il prezzo rompe massimi o minimi |
| 🤖 Agente IA | Machine learning | impara dai prezzi passati e scommette solo quando il guadagno previsto supera le commissioni |
| 🎮 Il tuo portafoglio | Manuale | giochi tu contro i bot, dalla pagina Portafogli |

Strategie, nomi, capitale e short sì/no si cambiano in **⚙️ Impostazioni**. Esiste anche la strategia
"Bande di Bollinger", da assegnare a un portafoglio se vuoi.

### L'agente IA
Gira **interamente sul tuo PC**, gratis, senza servizi esterni né chiavi API. Per ogni mercato osserva 13
indicatori (rendimenti recenti, volatilità, distanza dalle medie, RSI, MACD, Bollinger, volumi…), impara da
le ultime 500 candele quanto si è mosso il prezzo dopo situazioni simili, e si ri-addestra continuamente.
Non è magia: nei test sullo storico non batte sistematicamente le altre strategie. Il bello della gara è
scoprire chi va meglio nel tempo.

## Le pagine

| Pagina | Cosa c'è |
|---|---|
| 🏆 **Classifica** | podio, grafico del rendimento di tutti i portafogli, tabella di confronto |
| 📁 **Portafogli** | posizioni long/short, cosa "vede" ogni strategia su ogni mercato, operazioni; per il tuo portafoglio i pulsanti per comprare, vendere allo scoperto e chiudere |
| 🧪 **Backtest** | prova qualsiasi strategia sullo storico di qualsiasi mercato, con grafico e confronto tra tutte |
| ⚙️ **Impostazioni** | regole, portafogli, categorie di mercati attive, simboli extra, azzeramento |

## Regole della simulazione
- Commissione 0,1% + slippage 0,05% a ogni operazione; ogni posizione usa il 3% del portafoglio.
- Stop loss 3% e take profit 6% (per lo short al contrario: stop se il prezzo sale, take se scende).
- Short senza leva: si blocca come garanzia l'importo investito; non si può perdere più di quello.
- Il bot entra solo su segnali "freschi" (nati da al massimo 3 candele), prima i più recenti.
- Quando una borsa è chiusa il bot non opera su quel mercato.
- Dopo uno stop loss / take profit si rientra nello stesso verso solo con un nuovo segnale.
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
trading/           mercati, dati, strategie, agente IA, broker demo, backtest
dati/              un database per portafoglio + registro del bot (si crea da solo)
```

> ⚠️ Programma a scopo di gioco e studio. I risultati simulati non garantiscono nulla sui mercati reali.
