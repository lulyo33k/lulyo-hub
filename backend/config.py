"""Configuration centrale de Lulyo Hub (surchargeable par variables d'environnement)."""
import os
from pathlib import Path

VERSION = "0.9.0"
ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = Path(os.getenv("LULYO_DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.getenv("LULYO_DB", DATA_DIR / "lulyo.db"))
FRONTEND_DIR = ROOT / "frontend"

# Sur le Pi : LULYO_STORAGE=/storage
STORAGE_DIR = Path(os.getenv("LULYO_STORAGE", ROOT / "storage"))

HOST = os.getenv("LULYO_HOST", "127.0.0.1")
PORT = int(os.getenv("LULYO_PORT", "8000"))

SESSION_COOKIE = "lulyo_session"
SESSION_TTL_SECONDS = int(os.getenv("LULYO_SESSION_TTL", str(7 * 24 * 3600)))
# Mettre à 1 derrière HTTPS (Caddy) pour marquer le cookie Secure.
COOKIE_SECURE = os.getenv("LULYO_COOKIE_SECURE", "0") == "1"

MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCK_SECONDS = 300
MIN_PASSWORD_LENGTH = 10

# --- Monitoring (v0.2) ---
SAMPLE_INTERVAL = 2.0          # secondes entre deux mesures
RING_SIZE = 1800               # 1 h à 2 s
HISTORY_RETENTION_DAYS = 7
TEMP_WARN = float(os.getenv("LULYO_TEMP_WARN", "75"))
TEMP_CRIT = float(os.getenv("LULYO_TEMP_CRIT", "85"))
DISK_WARN = float(os.getenv("LULYO_DISK_WARN", "90"))
DISK_CRIT = float(os.getenv("LULYO_DISK_CRIT", "95"))
ALERT_COOLDOWN = 3600          # une même alerte n'est renvoyée qu'une fois par heure

# Services systemd pilotables depuis le dashboard (liste blanche).
MANAGED_SERVICES = [
    s.strip() for s in os.getenv(
        "LULYO_SERVICES",
        "lulyo-hub,caddy,wg-quick@wg0,bluetooth,navidrome,ttyd,tailscaled",
    ).split(",") if s.strip()
]
SELF_SERVICE = "lulyo-hub"     # ne peut être ni arrêté ni désactivé depuis le dashboard

# --- Cloud / apps / musique (v0.3+) ---
CLOUD_DIR = STORAGE_DIR / "cloud"
MUSIC_DIR = STORAGE_DIR / "music"
APPS_DIR = STORAGE_DIR / "applications"
BACKUPS_DIR = STORAGE_DIR / "backups"
TRASH_DIRNAME = ".trash"
DEFAULT_QUOTA_BYTES = int(os.getenv("LULYO_QUOTA_GB", "50")) * 1024**3
WG_INTERFACE = os.getenv("LULYO_WG_IFACE", "wg0")
WG_CONF_DIR = DATA_DIR / "wireguard"
AGENT_MAX_FRAME = 4 * 1024 * 1024

for _d in (CLOUD_DIR / "shared", MUSIC_DIR, APPS_DIR, BACKUPS_DIR, WG_CONF_DIR):
    _d.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)
