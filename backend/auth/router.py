"""Authentification : création du premier admin, connexion, sessions, révocation."""
import hashlib
import sqlite3
import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import config
from ..database import get_db
from ..services.notify import notify
from .security import DUMMY_HASH, hash_password, new_token, token_digest, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

_failures: dict[str, list[float]] = defaultdict(list)


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=256)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _check_lock(key: str) -> None:
    now = time.time()
    _failures[key] = [t for t in _failures[key] if now - t < config.LOGIN_LOCK_SECONDS]
    if len(_failures[key]) >= config.MAX_LOGIN_ATTEMPTS:
        raise HTTPException(429, "Trop de tentatives. Réessaie dans quelques minutes.")


def _create_session(db: sqlite3.Connection, user_id: int, request: Request, response: Response) -> None:
    token = new_token()
    now = int(time.time())
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, ip, user_agent) VALUES (?,?,?,?,?,?)",
        (token_digest(token), user_id, now, now + config.SESSION_TTL_SECONDS,
         _client_ip(request), (request.headers.get("user-agent") or "")[:200]),
    )
    response.set_cookie(
        config.SESSION_COOKIE, token, max_age=config.SESSION_TTL_SECONDS,
        httponly=True, samesite="strict", secure=config.COOKIE_SECURE, path="/",
    )


def user_from_token(db: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    return db.execute(
        "SELECT s.id AS session_id, u.id, u.username, u.role FROM sessions s "
        "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
        (token_digest(token), int(time.time())),
    ).fetchone()


def current_session(request: Request, db: sqlite3.Connection = Depends(get_db)) -> sqlite3.Row:
    token = request.cookies.get(config.SESSION_COOKIE)
    if not token:
        raise HTTPException(401, "Non connecté")
    row = user_from_token(db, token)
    if not row:
        raise HTTPException(401, "Session invalide ou expirée")
    return row


def current_user(session: sqlite3.Row = Depends(current_session)) -> sqlite3.Row:
    return session


def require_admin(user: sqlite3.Row = Depends(current_user)) -> sqlite3.Row:
    if user["role"] != "admin":
        raise HTTPException(403, "Droits administrateur requis")
    return user


@router.get("/status")
def status(db: sqlite3.Connection = Depends(get_db)):
    count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return {"setup_required": count == 0}


@router.post("/setup")
def setup(creds: Credentials, request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)):
    """Crée le premier administrateur. Refusé dès qu'un utilisateur existe."""
    if len(creds.password) < config.MIN_PASSWORD_LENGTH:
        raise HTTPException(400, f"Mot de passe : {config.MIN_PASSWORD_LENGTH} caractères minimum")
    db.execute("BEGIN IMMEDIATE")
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        raise HTTPException(403, "Déjà configuré")
    cur = db.execute(
        "INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?, 'admin', ?)",
        (creds.username, hash_password(creds.password), int(time.time())),
    )
    fp = hashlib.sha256(f"{_client_ip(request)}|{request.headers.get('user-agent', '')}".encode()).hexdigest()
    db.execute("INSERT INTO known_devices VALUES (?,?,?)", (cur.lastrowid, fp, int(time.time())))
    _create_session(db, cur.lastrowid, request, response)
    return {"username": creds.username, "role": "admin"}


@router.post("/login")
def login(creds: Credentials, request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)):
    ip = _client_ip(request)
    _check_lock(ip)
    user = db.execute("SELECT * FROM users WHERE username = ?", (creds.username,)).fetchone()
    ok = verify_password(creds.password, user["password_hash"] if user else DUMMY_HASH)
    if not (user and ok):
        _failures[ip].append(time.time())
        raise HTTPException(401, "Identifiants incorrects")
    _failures.pop(ip, None)
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))
    fingerprint = hashlib.sha256(f"{ip}|{request.headers.get('user-agent', '')}".encode()).hexdigest()
    is_new = db.execute("SELECT 1 FROM known_devices WHERE user_id = ? AND fingerprint = ?",
                        (user["id"], fingerprint)).fetchone() is None
    if is_new:
        db.execute("INSERT INTO known_devices VALUES (?,?,?)", (user["id"], fingerprint, int(time.time())))
    _create_session(db, user["id"], request, response)
    if is_new:
        db.commit()
        notify("device", f"Nouvel appareil connecté : {user['username']}",
               f"IP {ip} · {(request.headers.get('user-agent') or '')[:120]}", "warn")
    return {"username": user["username"], "role": user["role"]}


@router.post("/logout")
def logout(request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)):
    token = request.cookies.get(config.SESSION_COOKIE)
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))
    response.delete_cookie(config.SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: sqlite3.Row = Depends(current_user)):
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


@router.get("/sessions")
def list_sessions(user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute(
        "SELECT id, created_at, expires_at, ip, user_agent FROM sessions WHERE user_id = ? ORDER BY created_at DESC",
        (user["id"],),
    ).fetchall()
    return [{**dict(r), "current": r["id"] == user["session_id"]} for r in rows]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: int, user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    """Révocation immédiate d'une session de l'utilisateur courant."""
    cur = db.execute("DELETE FROM sessions WHERE id = ? AND user_id = ?", (session_id, user["id"]))
    if cur.rowcount == 0:
        raise HTTPException(404, "Session introuvable")
    return {"ok": True}
