"""Lulyo Cloud : fichiers, aperçu, partage par lien, corbeille, historique, quotas."""
import json
import mimetypes
import shutil
import sqlite3
import time
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import config
from ..auth.router import current_user
from ..auth.security import new_token, token_digest
from ..database import get_db
from ..services import cloudfs as fs

router = APIRouter(prefix="/api/cloud", tags=["cloud"])
public = APIRouter(tags=["cloud-public"])

INLINE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".md", ".json", ".csv", ".log",
          ".mp3", ".flac", ".wav", ".ogg", ".mp4", ".webm"}


def _ensure_home(user) -> None:
    (config.CLOUD_DIR / user["username"]).mkdir(parents=True, exist_ok=True)


def _entry(p) -> dict:
    st = p.stat()
    return {"name": p.name, "type": "dir" if p.is_dir() else "file", "size": 0 if p.is_dir() else st.st_size, "mtime": int(st.st_mtime)}


@router.get("/list")
def list_dir(path: str = "/", user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _ensure_home(user)
    if fs.norm(path) == "/":
        roots = {user["username"], "shared"}
        if user["role"] == "admin":
            roots |= {p.name for p in config.CLOUD_DIR.iterdir() if p.is_dir()}
        for g in db.execute("SELECT path FROM folder_grants WHERE user_id = ?", (user["id"],)):
            roots.add(g["path"].strip("/").split("/")[0])
        items = [{"name": r, "type": "dir", "size": 0, "mtime": 0, "root": True} for r in sorted(roots)]
        return {"path": "/", "access": "r", "items": items}
    p = fs.need(user, db, path)
    if not p.is_dir():
        raise HTTPException(404, "Dossier introuvable")
    items = sorted((_entry(c) for c in p.iterdir() if c.name != config.TRASH_DIRNAME),
                   key=lambda e: (e["type"] != "dir", e["name"].lower()))
    return {"path": fs.norm(path), "access": fs.access(user, db, path), "items": items}


@router.get("/usage")
def usage(user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _ensure_home(user)
    d = shutil.disk_usage(config.CLOUD_DIR)
    return {"used": fs.dir_size(config.CLOUD_DIR / user["username"]), "quota": fs.quota_for(user, db),
            "disk_free": d.free, "disk_total": d.total}


@router.get("/download")
def download(path: str, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    p = fs.need(user, db, path)
    if not p.is_file():
        raise HTTPException(404, "Fichier introuvable")
    return FileResponse(p, filename=p.name)


@router.get("/preview")
def preview(path: str, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    p = fs.need(user, db, path)
    if not p.is_file():
        raise HTTPException(404, "Fichier introuvable")
    if p.suffix.lower() not in INLINE:  # svg/html & co : jamais servis en ligne (XSS)
        return FileResponse(p, filename=p.name)
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    if mime.startswith("text/") or p.suffix.lower() in (".json", ".log"):
        mime = "text/plain; charset=utf-8"
    return FileResponse(p, media_type=mime, headers={"Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; media-src 'self'"})


@router.post("/upload")
def upload(path: str, file: UploadFile = File(...), user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    name = fs.clean_name(file.filename or "")
    folder = fs.need(user, db, path, write=True)
    folder.mkdir(parents=True, exist_ok=True)
    target = fs.unique(folder / name)
    root, _ = fs.split(path)
    tmp = folder / f".upload-{uuid.uuid4().hex}"
    written = 0
    free_quota = None
    if root == user["username"]:
        free_quota = fs.quota_for(user, db) - fs.dir_size(config.CLOUD_DIR / root)
    try:
        with open(tmp, "wb") as out:
            while chunk := file.file.read(1024 * 1024):
                written += len(chunk)
                if free_quota is not None and written > free_quota:
                    raise HTTPException(413, "Quota dépassé")
                if written > shutil.disk_usage(folder).free - 256 * 1024 * 1024:
                    raise HTTPException(507, "Espace disque insuffisant")
                out.write(chunk)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    fs.log(db, user, "upload", fs.norm(path) + "/" + target.name, f"{written} o")
    return {"name": target.name, "size": written}


class PathBody(BaseModel):
    path: str = Field(max_length=1000)


@router.post("/mkdir")
def mkdir(body: PathBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    root, rest = fs.split(body.path)
    if not rest:
        raise HTTPException(400, "Chemin invalide")
    fs.clean_name(rest[-1])
    p = fs.need(user, db, body.path, write=True)
    p.mkdir(parents=True, exist_ok=False)
    fs.log(db, user, "mkdir", fs.norm(body.path))
    return {"ok": True}


class MoveBody(BaseModel):
    src: str = Field(max_length=1000)
    dst: str = Field(max_length=1000)


@router.post("/move")
def move(body: MoveBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    src = fs.need(user, db, body.src, write=True)
    dst = fs.need(user, db, body.dst, write=True)
    _, rest = fs.split(body.dst)
    if not rest:
        raise HTTPException(400, "Destination invalide")
    fs.clean_name(rest[-1])
    if not src.exists():
        raise HTTPException(404, "Source introuvable")
    if dst.exists():
        raise HTTPException(409, "La destination existe déjà")
    if src.is_dir() and (dst == src or src in dst.parents):
        raise HTTPException(400, "Impossible de déplacer un dossier dans lui-même")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    fs.log(db, user, "move", fs.norm(body.src), "→ " + fs.norm(body.dst))
    return {"ok": True}


@router.post("/delete")
def delete(body: PathBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    """Envoie à la corbeille de la racine concernée."""
    root, rest = fs.split(body.path)
    if not rest:
        raise HTTPException(400, "Impossible de supprimer une racine")
    p = fs.need(user, db, body.path, write=True)
    if not p.exists():
        raise HTTPException(404, "Introuvable")
    trash = config.CLOUD_DIR / root / config.TRASH_DIRNAME
    trash.mkdir(parents=True, exist_ok=True)
    tid = uuid.uuid4().hex[:12]
    shutil.move(str(p), str(trash / tid))
    (trash / f"{tid}.json").write_text(json.dumps({"path": fs.norm(body.path), "name": p.name, "ts": int(time.time()), "by": user["username"]}))
    fs.log(db, user, "delete", fs.norm(body.path))
    return {"ok": True}


@router.get("/trash")
def trash_list(root: str, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    fs.need(user, db, "/" + root, write=True)
    t = config.CLOUD_DIR / root / config.TRASH_DIRNAME
    items = []
    if t.exists():
        for meta in t.glob("*.json"):
            try:
                d = json.loads(meta.read_text())
                tid = meta.stem
                items.append({"id": tid, **d, "size": fs.dir_size(t / tid) if (t / tid).is_dir() else (t / tid).stat().st_size})
            except Exception:
                continue
    return sorted(items, key=lambda x: -x["ts"])


class TrashBody(BaseModel):
    root: str = Field(max_length=200)
    id: str = Field(pattern=r"^[a-f0-9]{12}$")


@router.post("/trash/restore")
def trash_restore(body: TrashBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    fs.need(user, db, "/" + body.root, write=True)
    t = config.CLOUD_DIR / body.root / config.TRASH_DIRNAME
    meta = json.loads((t / f"{body.id}.json").read_text())
    dst = fs.unique(fs.physical(meta["path"]))
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(t / body.id), str(dst))
    (t / f"{body.id}.json").unlink()
    fs.log(db, user, "restore", meta["path"])
    return {"ok": True}


@router.post("/trash/purge")
def trash_purge(body: TrashBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    fs.need(user, db, "/" + body.root, write=True)
    t = config.CLOUD_DIR / body.root / config.TRASH_DIRNAME
    target = t / body.id
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
    else:
        target.unlink(missing_ok=True)
    (t / f"{body.id}.json").unlink(missing_ok=True)
    fs.log(db, user, "purge", body.root + "/" + body.id)
    return {"ok": True}


@router.get("/history")
def history(path: str = "", limit: int = Query(100, le=500), user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    if path:
        fs.need(user, db, path)
        rows = db.execute("SELECT * FROM file_events WHERE path = ? OR path LIKE ? ORDER BY id DESC LIMIT ?",
                          (fs.norm(path), fs.norm(path).rstrip("/") + "/%", limit)).fetchall()
    elif user["role"] == "admin":
        rows = db.execute("SELECT * FROM file_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = db.execute("SELECT * FROM file_events WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user["id"], limit)).fetchall()
    return [dict(r) for r in rows]


# ---------- partage par lien ----------
class ShareBody(BaseModel):
    path: str = Field(max_length=1000)
    expires_hours: int | None = Field(default=72, ge=1, le=24 * 365)
    max_downloads: int | None = Field(default=None, ge=1, le=100000)


@router.post("/share")
def share(body: ShareBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    p = fs.need(user, db, body.path)
    if not p.is_file():
        raise HTTPException(400, "Seuls les fichiers peuvent être partagés")
    token = new_token()
    now = int(time.time())
    db.execute("INSERT INTO shares (token_hash, user_id, path, created_at, expires_at, max_downloads) VALUES (?,?,?,?,?,?)",
               (token_digest(token), user["id"], fs.norm(body.path), now,
                now + body.expires_hours * 3600 if body.expires_hours else None, body.max_downloads))
    fs.log(db, user, "share", fs.norm(body.path))
    return {"url": f"/s/{token}"}  # le jeton n'est affiché qu'à la création


@router.get("/shares")
def shares(user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute(
        "SELECT id, path, created_at, expires_at, downloads, max_downloads FROM shares WHERE user_id = ? ORDER BY id DESC", (user["id"],))]


@router.delete("/shares/{sid}")
def unshare(sid: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM shares WHERE id = ? AND user_id = ?", (sid, user["id"]))
    return {"ok": True}


@public.get("/s/{token}")
def public_download(token: str, db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT * FROM shares WHERE token_hash = ?", (token_digest(token),)).fetchone()
    if not row:
        raise HTTPException(404, "Lien invalide")
    if (row["expires_at"] and row["expires_at"] < time.time()) or (row["max_downloads"] and row["downloads"] >= row["max_downloads"]):
        raise HTTPException(410, "Lien expiré")
    p = fs.physical(row["path"])
    if not p.is_file():
        raise HTTPException(404, "Fichier supprimé")
    db.execute("UPDATE shares SET downloads = downloads + 1 WHERE id = ?", (row["id"],))
    return FileResponse(p, filename=p.name)
