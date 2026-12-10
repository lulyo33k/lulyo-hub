"""Notifications : stockage en base + relais Discord (webhook) pour warn/error."""
import json
import threading
import time
import urllib.request

from ..database import db_ctx, get_setting

DISCORD_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")
_COLORS = {"info": 0x8A8A80, "warn": 0xFFBE2E, "error": 0xFF3D54}


def valid_webhook(url: str) -> bool:
    return url.startswith(DISCORD_PREFIXES) and len(url) < 400


def _post_discord(url: str, title: str, body: str, level: str) -> bool:
    payload = {"embeds": [{
        "title": f"Lulyo Hub · {title}"[:250], "description": (body or "")[:1800],
        "color": _COLORS.get(level, _COLORS["info"]),
    }]}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "LulyoHub/0.2"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8):
            return True
    except Exception:
        return False


def send_discord_test() -> bool:
    with db_ctx() as db:
        url = get_setting(db, "discord_webhook")
    return bool(url) and _post_discord(url, "Test", "Les notifications Discord fonctionnent.", "info")


def notify(kind: str, title: str, body: str = "", level: str = "info",
           key: str | None = None, cooldown: int = 0) -> bool:
    """Enregistre une notification. Avec `key` + `cooldown`, évite les doublons."""
    now = int(time.time())
    with db_ctx() as db:
        if key and cooldown and db.execute(
            "SELECT 1 FROM notifications WHERE key = ? AND ts > ?", (key, now - cooldown)
        ).fetchone():
            return False
        db.execute(
            "INSERT INTO notifications (ts, level, kind, key, title, body) VALUES (?,?,?,?,?,?)",
            (now, level, kind, key, title, body),
        )
        db.execute("DELETE FROM notifications WHERE id NOT IN (SELECT id FROM notifications ORDER BY id DESC LIMIT 500)")
        webhook = get_setting(db, "discord_webhook")
    if webhook and level in ("warn", "error"):
        threading.Thread(target=_post_discord, args=(webhook, title, body, level), daemon=True).start()
    return True
