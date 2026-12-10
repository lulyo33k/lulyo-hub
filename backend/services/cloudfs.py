"""Système de fichiers du cloud : résolution sûre des chemins virtuels, droits, quotas, journal."""
import re
import shutil
import sqlite3
import time
from pathlib import Path

from fastapi import HTTPException

from .. import config

_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def clean_name(name: str) -> str:
    name = name.strip()
    if not name or name in (".", "..") or _BAD_NAME.search(name) or len(name) > 200 or name == config.TRASH_DIRNAME:
        raise HTTPException(400, "Nom invalide")
    return name


def split(vpath: str) -> tuple[str, list[str]]:
    parts = [p for p in vpath.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or any(p == config.TRASH_DIRNAME for p in parts):
        raise HTTPException(400, "Chemin invalide")
    return (parts[0] if parts else ""), parts[1:]


def physical(vpath: str) -> Path:
    root, rest = split(vpath)
    if not root:
        raise HTTPException(400, "Chemin invalide")
    base = (config.CLOUD_DIR / root).resolve()
    target = base.joinpath(*rest).resolve()
    # resolve() suit les liens symboliques : impossible de sortir de la racine par un lien.
    if target != base and base not in target.parents:
        raise HTTPException(400, "Chemin invalide")
    if not str(base).startswith(str(config.CLOUD_DIR.resolve())):
        raise HTTPException(400, "Chemin invalide")
    return target


def norm(vpath: str) -> str:
    root, rest = split(vpath)
    return "/" + "/".join([root, *rest]) if root else "/"


def access(user: sqlite3.Row, db: sqlite3.Connection, vpath: str) -> str | None:
    """'rw', 'r' ou None."""
    root, _ = split(vpath)
    if user["role"] == "admin" or root == user["username"] or root == "shared":
        return "rw"
    best = None
    v = norm(vpath)
    for g in db.execute("SELECT path, access FROM folder_grants WHERE user_id = ?", (user["id"],)):
        if v == g["path"] or v.startswith(g["path"].rstrip("/") + "/"):
            best = "rw" if g["access"] == "rw" or best == "rw" else "r"
    return best


def need(user, db, vpath: str, write: bool = False) -> Path:
    a = access(user, db, vpath)
    if a is None or (write and a != "rw"):
        raise HTTPException(403, "Accès refusé")
    return physical(vpath)


def log(db: sqlite3.Connection, user, action: str, path: str, detail: str = "") -> None:
    db.execute("INSERT INTO file_events (ts, user_id, username, action, path, detail) VALUES (?,?,?,?,?,?)",
               (int(time.time()), user["id"] if user else None, user["username"] if user else "système", action, path, detail))
    db.execute("DELETE FROM file_events WHERE id NOT IN (SELECT id FROM file_events ORDER BY id DESC LIMIT 5000)")


def dir_size(path: Path) -> int:
    total = 0
    if path.exists():
        for p in path.rglob("*"):
            try:
                if p.is_file() and config.TRASH_DIRNAME not in p.parts:
                    total += p.stat().st_size
            except OSError:
                pass
    return total


def quota_for(user: sqlite3.Row, db: sqlite3.Connection) -> int:
    row = db.execute("SELECT quota_bytes FROM users WHERE id = ?", (user["id"],)).fetchone()
    return (row["quota_bytes"] if row and row["quota_bytes"] else config.DEFAULT_QUOTA_BYTES)


def check_space(user, db, vpath: str, incoming: int) -> None:
    root, _ = split(vpath)
    free = shutil.disk_usage(config.CLOUD_DIR).free
    if incoming > free - 256 * 1024 * 1024:
        raise HTTPException(507, "Espace disque insuffisant sur le serveur")
    if root == user["username"]:
        used = dir_size(config.CLOUD_DIR / root)
        if used + incoming > quota_for(user, db):
            raise HTTPException(413, "Quota dépassé")


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(1, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    raise HTTPException(409, "Trop de doublons")
