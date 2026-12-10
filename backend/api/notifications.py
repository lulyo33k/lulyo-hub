"""Notifications du dashboard + configuration du relais Discord."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..auth.router import current_user, require_admin
from ..database import get_db, get_setting, set_setting
from ..services import notify

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def list_notifications(unread: bool = False, limit: int = Query(100, ge=1, le=500),
                       _user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    where = "WHERE is_read = 0" if unread else ""
    rows = db.execute(f"SELECT * FROM notifications {where} ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    unread_count = db.execute("SELECT COUNT(*) FROM notifications WHERE is_read = 0").fetchone()[0]
    return {"unread": unread_count, "items": [dict(r) for r in rows]}


class ReadBody(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=500)  # None = tout marquer


@router.post("/read")
def mark_read(body: ReadBody, _user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    if body.ids is None:
        db.execute("UPDATE notifications SET is_read = 1")
    else:
        db.executemany("UPDATE notifications SET is_read = 1 WHERE id = ?", [(i,) for i in body.ids])
    return {"ok": True}


@router.delete("")
def clear_all(_admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM notifications")
    return {"ok": True}


@router.delete("/{notif_id}")
def delete_one(notif_id: int, _user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM notifications WHERE id = ?", (notif_id,))
    return {"ok": True}


@router.get("/settings")
def get_settings(_admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    # Le webhook est un secret : on n'indique que sa présence.
    return {"discord_configured": bool(get_setting(db, "discord_webhook"))}


class SettingsBody(BaseModel):
    discord_webhook: str = Field(max_length=400)  # "" = désactiver


@router.put("/settings")
def put_settings(body: SettingsBody, _admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    url = body.discord_webhook.strip()
    if url and not notify.valid_webhook(url):
        raise HTTPException(400, "URL de webhook Discord invalide")
    set_setting(db, "discord_webhook", url)
    return {"discord_configured": bool(url)}


@router.post("/test")
def test_discord(_admin=Depends(require_admin)):
    if not notify.send_discord_test():
        raise HTTPException(502, "Envoi Discord impossible (webhook absent ou refusé)")
    return {"ok": True}
