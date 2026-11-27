"""Catalogo dei mercati mondiali disponibili gratis.

- crypto: simboli Binance (coppie in USDT)
- tutto il resto: simboli Yahoo Finance
I prezzi sono nella valuta locale di ogni mercato (il cambio non viene convertito).
"""

CATEGORIE = {
    "crypto": {
        "nome": "🪙 Criptovalute",
        "simboli": {
            "BTCUSDT": "Bitcoin", "ETHUSDT": "Ethereum", "BNBUSDT": "BNB", "SOLUSDT": "Solana",
            "XRPUSDT": "XRP", "ADAUSDT": "Cardano", "DOGEUSDT": "Dogecoin", "TRXUSDT": "Tron",
            "AVAXUSDT": "Avalanche", "DOTUSDT": "Polkadot", "LINKUSDT": "Chainlink", "POLUSDT": "Polygon",
            "LTCUSDT": "Litecoin", "BCHUSDT": "Bitcoin Cash", "ATOMUSDT": "Cosmos", "XLMUSDT": "Stellar",
            "NEARUSDT": "Near", "APTUSDT": "Aptos", "ARBUSDT": "Arbitrum", "OPUSDT": "Optimism",
            "SUIUSDT": "Sui", "ICPUSDT": "Internet Computer", "FILUSDT": "Filecoin", "ETCUSDT": "Ethereum Classic",
            "HBARUSDT": "Hedera", "INJUSDT": "Injective", "AAVEUSDT": "Aave", "UNIUSDT": "Uniswap",
            "SHIBUSDT": "Shiba Inu", "PEPEUSDT": "Pepe", "TONUSDT": "Toncoin",
        },
    },
    "indici": {
        "nome": "📊 Indici mondiali",
        "simboli": {
            # Americhe
            "^GSPC": "S&P 500 (USA)", "^DJI": "Dow Jones (USA)", "^IXIC": "Nasdaq (USA)",
            "^RUT": "Russell 2000 (USA)", "^GSPTSE": "TSX (Canada)", "^MXX": "IPC (Messico)",
            "^BVSP": "Bovespa (Brasile)", "^MERV": "Merval (Argentina)",
            # Europa
            "^STOXX50E": "Euro Stoxx 50", "FTSEMIB.MI": "FTSE MIB (Italia)", "^GDAXI": "DAX (Germania)",
            "^FCHI": "CAC 40 (Francia)", "^FTSE": "FTSE 100 (Regno Unito)", "^IBEX": "IBEX 35 (Spagna)",
            "^AEX": "AEX (Olanda)", "^SSMI": "SMI (Svizzera)", "^BFX": "BEL 20 (Belgio)",
            "^ATX": "ATX (Austria)", "^OMX": "OMX 30 (Svezia)", "PSI20.LS": "PSI (Portogallo)",
            "XU100.IS": "BIST 100 (Turchia)",
            # Asia-Pacifico
            "^N225": "Nikkei 225 (Giappone)", "^HSI": "Hang Seng (Hong Kong)", "000001.SS": "Shanghai (Cina)",
            "399001.SZ": "Shenzhen (Cina)", "^KS11": "KOSPI (Corea del Sud)", "^TWII": "TAIEX (Taiwan)",
            "^BSESN": "Sensex (India)", "^NSEI": "Nifty 50 (India)", "^AXJO": "ASX 200 (Australia)",
            "^NZ50": "NZX 50 (Nuova Zelanda)", "^STI": "STI (Singapore)", "^JKSE": "IDX (Indonesia)",
            "^KLSE": "KLCI (Malesia)", "^SET.BK": "SET (Thailandia)", "PSEI.PS": "PSEi (Filippine)",
            # Medio Oriente e Africa
            "^TA125.TA": "TA-125 (Israele)", "^TASI.SR": "Tadawul (Arabia Saudita)", "^CASE30": "EGX 30 (Egitto)",
        },
    },
    "azioni_usa": {
        "nome": "🇺🇸 Azioni USA",
        "simboli": {
            "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia", "GOOGL": "Alphabet (Google)",
            "AMZN": "Amazon", "META": "Meta", "TSLA": "Tesla", "BRK-B": "Berkshire Hathaway",
            "JPM": "JPMorgan", "V": "Visa", "MA": "Mastercard", "UNH": "UnitedHealth", "XOM": "Exxon Mobil",
            "JNJ": "Johnson & Johnson", "WMT": "Walmart", "PG": "Procter & Gamble", "HD": "Home Depot",
            "KO": "Coca-Cola", "PEP": "PepsiCo", "COST": "Costco", "NFLX": "Netflix", "AMD": "AMD",
            "INTC": "Intel", "DIS": "Disney", "BA": "Boeing", "NKE": "Nike", "MCD": "McDonald's",
            "CRM": "Salesforce", "ORCL": "Oracle", "PLTR": "Palantir", "COIN": "Coinbase",
        },
    },
    "azioni_europa": {
        "nome": "🇪🇺 Azioni Europa",
        "simboli": {
            "ENI.MI": "Eni", "ISP.MI": "Intesa Sanpaolo", "UCG.MI": "UniCredit", "ENEL.MI": "Enel",
            "RACE.MI": "Ferrari", "STLAM.MI": "Stellantis", "G.MI": "Generali", "LDO.MI": "Leonardo",
            "PST.MI": "Poste Italiane", "TIT.MI": "Telecom Italia",
            "SAP.DE": "SAP", "SIE.DE": "Siemens", "ALV.DE": "Allianz", "DTE.DE": "Deutsche Telekom",
            "MBG.DE": "Mercedes-Benz", "BMW.DE": "BMW",
            "MC.PA": "LVMH", "OR.PA": "L'Oréal", "TTE.PA": "TotalEnergies", "AIR.PA": "Airbus",
            "BNP.PA": "BNP Paribas", "SAN.PA": "Sanofi",
            "SHEL.L": "Shell", "AZN.L": "AstraZeneca", "HSBA.L": "HSBC", "ULVR.L": "Unilever", "BP.L": "BP",
            "NESN.SW": "Nestlé", "NOVN.SW": "Novartis", "ZURN.SW": "Zurich Insurance", "UBSG.SW": "UBS",
            "ASML.AS": "ASML", "SAN.MC": "Banco Santander", "ITX.MC": "Inditex (Zara)", "IBE.MC": "Iberdrola",
            "NOVO-B.CO": "Novo Nordisk", "VOLV-B.ST": "Volvo", "EQNR.OL": "Equinor",
        },
    },
    "azioni_asia": {
        "nome": "🌏 Azioni Asia-Pacifico",
        "simboli": {
            "7203.T": "Toyota", "6758.T": "Sony", "9984.T": "SoftBank", "7974.T": "Nintendo",
            "8306.T": "Mitsubishi UFJ", "0700.HK": "Tencent", "9988.HK": "Alibaba", "1810.HK": "Xiaomi",
            "1211.HK": "BYD", "3690.HK": "Meituan", "005930.KS": "Samsung", "000660.KS": "SK Hynix",
            "2330.TW": "TSMC", "RELIANCE.NS": "Reliance", "TCS.NS": "Tata Consultancy", "INFY.NS": "Infosys",
            "HDFCBANK.NS": "HDFC Bank", "BHP.AX": "BHP", "CBA.AX": "Commonwealth Bank", "CSL.AX": "CSL",
            "D05.SI": "DBS Bank",
        },
    },
    "azioni_altre": {
        "nome": "🌎 Azioni Americhe, Africa, Medio Oriente",
        "simboli": {
            "SHOP.TO": "Shopify", "RY.TO": "Royal Bank of Canada", "ENB.TO": "Enbridge",
            "PETR4.SA": "Petrobras", "VALE3.SA": "Vale", "ITUB4.SA": "Itaú Unibanco",
            "WALMEX.MX": "Walmart de México", "NPN.JO": "Naspers", "2222.SR": "Saudi Aramco",
            "MELI": "MercadoLibre", "YPF": "YPF (Argentina)", "TEVA": "Teva (Israele)",
        },
    },
    "etf": {
        "nome": "🧺 ETF e obbligazioni",
        "simboli": {
            "SPY": "ETF S&P 500", "QQQ": "ETF Nasdaq 100", "IWM": "ETF Russell 2000",
            "EEM": "ETF mercati emergenti", "VGK": "ETF Europa", "EWJ": "ETF Giappone", "FXI": "ETF Cina",
            "TLT": "Titoli di Stato USA 20+ anni", "IEF": "Titoli di Stato USA 7-10 anni",
            "HYG": "Obbligazioni high yield", "LQD": "Obbligazioni societarie", "VNQ": "ETF immobiliare USA",
            "ARKK": "ETF innovazione (ARK)",
        },
    },
    "forex": {
        "nome": "💱 Valute (forex)",
        "simboli": {
            "EURUSD=X": "Euro / Dollaro", "GBPUSD=X": "Sterlina / Dollaro", "JPY=X": "Dollaro / Yen",
            "AUDUSD=X": "Dollaro australiano / Dollaro", "NZDUSD=X": "Dollaro neozelandese / Dollaro",
            "CAD=X": "Dollaro / Dollaro canadese", "CHF=X": "Dollaro / Franco svizzero",
            "EURGBP=X": "Euro / Sterlina", "EURJPY=X": "Euro / Yen", "EURCHF=X": "Euro / Franco svizzero",
            "GBPJPY=X": "Sterlina / Yen", "AUDJPY=X": "Dollaro australiano / Yen", "EURAUD=X": "Euro / Dollaro australiano",
            "CNY=X": "Dollaro / Yuan cinese", "HKD=X": "Dollaro / Dollaro HK", "SGD=X": "Dollaro / Dollaro Singapore",
            "INR=X": "Dollaro / Rupia indiana", "KRW=X": "Dollaro / Won coreano", "BRL=X": "Dollaro / Real brasiliano",
            "MXN=X": "Dollaro / Peso messicano", "ZAR=X": "Dollaro / Rand sudafricano", "TRY=X": "Dollaro / Lira turca",
            "SEK=X": "Dollaro / Corona svedese", "NOK=X": "Dollaro / Corona norvegese", "PLN=X": "Dollaro / Zloty polacco",
        },
    },
    "materie_prime": {
        "nome": "🛢️ Materie prime",
        "simboli": {
            "GC=F": "Oro", "SI=F": "Argento", "PL=F": "Platino", "PA=F": "Palladio", "HG=F": "Rame",
            "ALI=F": "Alluminio", "CL=F": "Petrolio WTI", "BZ=F": "Petrolio Brent", "NG=F": "Gas naturale",
            "RB=F": "Benzina", "HO=F": "Gasolio", "ZC=F": "Mais", "ZW=F": "Grano", "ZS=F": "Soia",
            "KC=F": "Caffè", "SB=F": "Zucchero", "CC=F": "Cacao", "CT=F": "Cotone", "OJ=F": "Succo d'arancia",
            "LE=F": "Bovini", "HE=F": "Suini",
        },
    },
    "simulato": {
        "nome": "🎲 Mercati simulati (sempre aperti)",
        "simboli": {"SIM-1": "Simulato 1", "SIM-2": "Simulato 2", "SIM-3": "Simulato 3"},
    },
}

MERCATI = list(CATEGORIE)


def nome_simbolo(simbolo: str) -> str:
    for cat in CATEGORIE.values():
        if simbolo in cat["simboli"]:
            return cat["simboli"][simbolo]
    return simbolo


def universo_attivo(cfg: dict) -> list[dict]:
    """Elenco dei mercati che il bot deve seguire, in base alle impostazioni."""
    esclusi = {s.strip().upper() for s in cfg.get("simboli_esclusi", [])}
    visti, out = set(), []
    for cat, attiva in cfg.get("categorie_attive", {}).items():
        if not attiva or cat not in CATEGORIE:
            continue
        for simbolo, nome in CATEGORIE[cat]["simboli"].items():
            if simbolo.upper() not in esclusi and simbolo not in visti:
                visti.add(simbolo)
                out.append({"simbolo": simbolo, "mercato": cat, "nome": nome})
    for extra in cfg.get("simboli_extra", []):
        s = str(extra.get("simbolo", "")).strip()
        if s and s not in visti and s.upper() not in esclusi:
            visti.add(s)
            out.append({"simbolo": s, "mercato": extra.get("mercato") or "azioni_altre", "nome": s})
    return out
