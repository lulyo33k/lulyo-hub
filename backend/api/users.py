"""Gestion des utilisateurs, quotas et accès par dossier (admin)."""
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import config
from ..auth.router import current_user, require_admin
from ..auth.security import hash_password
from ..database import get_db

router = APIRouter(prefix="/api/users", tags=["users"])


def _dir_size(path) -> int:
    total = 0
    if path.exists():
        for p in path.rglob("*"):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                pass
    return total


@router.get("")
def list_users(_a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    out = []
    for u in db.execute("SELECT id, username, role, created_at, quota_bytes FROM users ORDER BY id"):
        out.append({**dict(u), "quota_effective": u["quota_bytes"] or config.DEFAULT_QUOTA_BYTES,
                    "used": _dir_size(config.CLOUD_DIR / u["username"])})
    return out


class NewUser(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=config.MIN_PASSWORD_LENGTH, max_length=256)
    role: str = Field(default="user", pattern="^(admin|user)$")


@router.post("")
def create_user(body: NewUser, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    if db.execute("SELECT 1 FROM users WHERE username = ?", (body.username,)).fetchone():
        raise HTTPException(409, "Nom déjà pris")
    cur = db.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)",
                     (body.username, hash_password(body.password), body.role, int(time.time())))
    (config.CLOUD_DIR / body.username).mkdir(parents=True, exist_ok=True)
    return {"id": cur.lastrowid}


class Patch(BaseModel):
    quota_gb: float | None = Field(default=None, ge=0, le=100000)
    role: str | None = Field(default=None, pattern="^(admin|user)$")


@router.patch("/{uid}")
def patch_user(uid: int, body: Patch, admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    if body.role and uid == admin["id"]:
        raise HTTPException(400, "Tu ne peux pas changer ton propre rôle")
    if body.quota_gb is not None:
        db.execute("UPDATE users SET quota_bytes = ? WHERE id = ?", (int(body.quota_gb * 1024**3) or None, uid))
    if body.role:
        db.execute("UPDATE users SET role = ? WHERE id = ?", (body.role, uid))
    return {"ok": True}


@router.delete("/{uid}")
def delete_user(uid: int, admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    if uid == admin["id"]:
        raise HTTPException(400, "Tu ne peux pas te supprimer toi-même")
    db.execute("DELETE FROM users WHERE id = ?", (uid,))  # sessions, appareils, accès : suppression en cascade
    return {"ok": True}


class Grant(BaseModel):
    user_id: int
    path: str = Field(max_length=500)
    access: str = Field(pattern="^(r|rw)$")


@router.get("/grants/all")
def grants(_a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute(
        "SELECT g.user_id, u.username, g.path, g.access FROM folder_grants g JOIN users u ON u.id = g.user_id")]


@router.post("/grants")
def add_grant(g: Grant, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    path = "/" + g.path.strip("/")
    db.execute("INSERT INTO folder_grants VALUES (?,?,?) ON CONFLICT(user_id, path) DO UPDATE SET access = excluded.access",
               (g.user_id, path, g.access))
    return {"ok": True}


@router.delete("/grants/{uid}")
def del_grant(uid: int, path: str, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM folder_grants WHERE user_id = ? AND path = ?", (uid, "/" + path.strip("/")))
    return {"ok": True}
