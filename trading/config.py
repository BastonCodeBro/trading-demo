"""Percorsi del progetto e lettura/scrittura di config.json."""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE / "config.json"
DATI_DIR = BASE / "dati"
DB_PATH = DATI_DIR / "trading.db"
BOT_LOG = DATI_DIR / "bot.log"
SISTEMA_DB = DATI_DIR / "sistema.db"


def db_portafoglio(id_portafoglio: str, cartella: Path = DATI_DIR) -> Path:
    return Path(cartella) / f"portafoglio_{id_portafoglio}.db"


def carica_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def salva_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    tmp.replace(CONFIG_PATH)
