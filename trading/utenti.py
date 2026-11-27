"""Gestione giocatori registrati: profili, password con hash PBKDF2-HMAC-SHA256 e integrazione portafogli."""
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets

AVATAR_GIOCATORI = ["🦊", "🦁", "🦅", "🐉", "🎯", "🌟", "💎", "🔥", "🦈", "🧠"]
CAPITALE_GIOCATORE = 10000.0
ID_RISERVATI = {
    "leonardo", "giulia", "marco", "sofia", "alessandro", "manuale",
    "trend", "momentum", "contrarian", "breakout", "ia", "admin", "bot",
}


def slug_giocatore(nome: str) -> str:
    """Normalizza e valida il nome scelto dal giocatore, restituendo l'ID univoco 'u_<slug>'."""
    pulito = str(nome or "").strip()
    if not 3 <= len(pulito) <= 20:
        raise ValueError("Il nome giocatore deve avere tra 3 e 20 caratteri.")
    slug = re.sub(r"[^a-z0-9]+", "_", pulito.lower()).strip("_")
    if sum(c.isalnum() for c in slug) < 2:
        raise ValueError("Usa almeno 2 lettere o numeri nel nome giocatore.")
    if slug in ID_RISERVATI:
        raise ValueError("Questo nome è riservato: scegline un altro.")
    return f"u_{slug}"


def crea_hash_password(password: str) -> tuple[str, str]:
    """Genera (salt_hex, hash_hex) usando PBKDF2-HMAC-SHA256."""
    pw = str(password or "")
    if len(pw) < 6:
        raise ValueError("La password deve avere almeno 6 caratteri.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 200_000)
    return salt.hex(), digest.hex()


def verifica_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    """Verifica una password rispetto al salt e all'hash salvati."""
    try:
        salt = bytes.fromhex(str(salt_hex))
        atteso = str(hash_hex)
        if not salt or not atteso:
            return False
        calcolato = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"), salt, 200_000).hex()
        return hmac.compare_digest(calcolato, atteso)
    except Exception:
        return False


def crea_profilo(nome: str, emoji: str, password: str, capitale: float = CAPITALE_GIOCATORE) -> dict:
    """Crea un nuovo profilo completo con hash della password."""
    nome_pulito = str(nome or "").strip()
    gid = slug_giocatore(nome_pulito)
    salt_hex, hash_hex = crea_hash_password(password)
    avatar = emoji if emoji in AVATAR_GIOCATORI else AVATAR_GIOCATORI[0]
    return {
        "id": gid,
        "nome": nome_pulito,
        "emoji": avatar,
        "capitale": float(capitale),
        "creato": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "salt": salt_hex,
        "password_hash": hash_hex,
    }


def profilo_pubblico(profilo: dict) -> dict:
    """Restituisce solo i campi pubblici (mai salt o password_hash)."""
    return {
        "id": str(profilo["id"]),
        "nome": str(profilo["nome"]),
        "emoji": str(profilo.get("emoji") or AVATAR_GIOCATORI[0]),
        "capitale": float(profilo.get("capitale", CAPITALE_GIOCATORE)),
        "creato": str(profilo.get("creato") or ""),
    }


def come_portafoglio(pubblico: dict) -> dict:
    """Converte un profilo pubblico nel formato usato da portafogli/Broker."""
    emoji = pubblico.get("emoji") or AVATAR_GIOCATORI[0]
    return {
        "id": str(pubblico["id"]),
        "nome": f"{emoji} {pubblico['nome']}",
        "strategia": "giocatore",
        "short": True,
        "capitale": float(pubblico.get("capitale", CAPITALE_GIOCATORE)),
        "attivo": True,
        "giocatore": True,
    }


def carica_giocatori_locali(cartella: Path, solo_pubblici: bool = True) -> list[dict]:
    """Legge i profili JSON nella cartella giocatori/ ordinati per data di creazione."""
    if not cartella.exists():
        return []
    out = []
    for f in sorted(cartella.glob("*.json")):
        try:
            dati = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(dati, dict) or not dati.get("id") or not dati.get("nome"):
            continue
        out.append(profilo_pubblico(dati) if solo_pubblici else dati)
    out.sort(key=lambda x: (x.get("creato") or "", x["id"]))
    return out
