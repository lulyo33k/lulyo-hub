"""Application Manager (admin) : projets Python / Node hébergés par le Hub."""
import shutil
import sqlite3
import tempfile
import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..auth.router import require_admin
from ..database import get_db
from ..services import appmgr

router = APIRouter(prefix="/api/apps", tags=["applications"], dependencies=[Depends(require_admin)])


def _row(db, name):
    r = db.execute("SELECT * FROM apps WHERE name = ?", (name,)).fetchone()
    if not r:
        raise HTTPException(404, "Application inconnue")
    return r


def _wrap(fn, *a):
    try:
        return fn(*a)
    except appmgr.AppError as e:
        raise HTTPException(400, str(e))


def _view(r):
    return {**dict(r), **appmgr.stats(r["name"])}


@router.get("")
def list_apps(db: sqlite3.Connection = Depends(get_db)):
    return [_view(r) for r in db.execute("SELECT * FROM apps ORDER BY name")]


class NewApp(BaseModel):
    name: str
    runtime: str = Field(pattern="^(python|node)$")


@router.post("")
def create(body: NewApp, db: sqlite3.Connection = Depends(get_db)):
    if db.execute("SELECT 1 FROM apps WHERE name = ?", (body.name,)).fetchone():
        raise HTTPException(409, "Ce projet existe déjà")
    entry = _wrap(appmgr.create_project, body.name, body.runtime)
    db.execute("INSERT INTO apps (name, runtime, entry, created_at) VALUES (?,?,?,?)", (body.name, body.runtime, entry, int(time.time())))
    row = _row(db, body.name)
    db.commit()
    _wrap(appmgr.install, row)    # crée le venv / installe les dépendances
    return _view(row)


@router.post("/import")
def import_app(name: str = Form(...), runtime: str = Form(...), entry: str = Form(...),
               file: UploadFile = File(...), db: sqlite3.Connection = Depends(get_db)):
    if runtime not in ("python", "node"):
        raise HTTPException(400, "Runtime invalide")
    if db.execute("SELECT 1 FROM apps WHERE name = ?", (name,)).fetchone():
        raise HTTPException(409, "Ce projet existe déjà")
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
    try:
        _wrap(appmgr.import_zip, name, __import__("pathlib").Path(tmp.name))
    except Exception as e:
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(400, "Archive invalide")
    finally:
        __import__("os").unlink(tmp.name)
    db.execute("INSERT INTO apps (name, runtime, entry, created_at) VALUES (?,?,?,?)", (name, runtime, entry, int(time.time())))
    row = _row(db, name)
    db.commit()
    _wrap(appmgr.install, row)
    return _view(row)


class Patch(BaseModel):
    entry: str | None = Field(default=None, max_length=200)
    autostart: bool | None = None
    autorestart: bool | None = None
    mem_limit_mb: int | None = Field(default=None, ge=32, le=2048)


@router.patch("/{name}")
def patch(name: str, body: Patch, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    for col, val in body.model_dump(exclude_none=True).items():
        db.execute(f"UPDATE apps SET {col} = ? WHERE name = ?", (int(val) if isinstance(val, bool) else val, name))
    return _view(_row(db, name))


@router.delete("/{name}")
def delete(name: str, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    _wrap(appmgr.delete_project, name)
    db.execute("DELETE FROM apps WHERE name = ?", (name,))
    return {"ok": True}


@router.post("/{name}/start")
def start(name: str, db: sqlite3.Connection = Depends(get_db)):
    _wrap(appmgr.start, _row(db, name))
    return {"ok": True}


@router.post("/{name}/stop")
def stop(name: str, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    appmgr.stop(name)
    return {"ok": True}


@router.post("/{name}/restart")
def restart(name: str, db: sqlite3.Connection = Depends(get_db)):
    row = _row(db, name)
    appmgr.stop(name)
    _wrap(appmgr.start, row)
    return {"ok": True}


@router.post("/{name}/install")
def install(name: str, db: sqlite3.Connection = Depends(get_db)):
    _wrap(appmgr.install, _row(db, name))
    return {"ok": True}


@router.post("/{name}/backup")
def backup(name: str, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    return {"file": appmgr.backup(name).name}


@router.get("/{name}/logs")
def logs(name: str, offset: int = -1, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    text, new = appmgr.read_logs(name, offset)
    return {"text": text, "offset": new}


@router.get("/{name}/env")
def get_env(name: str, db: sqlite3.Connection = Depends(get_db)):
    r = _row(db, name)
    return {x["key"]: x["value"] for x in db.execute("SELECT key, value FROM app_env WHERE app_id = ?", (r["id"],))}


@router.put("/{name}/env")
def put_env(name: str, env: dict[str, str], db: sqlite3.Connection = Depends(get_db)):
    r = _row(db, name)
    import re
    if len(env) > 100 or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", k) or len(v) > 2000 for k, v in env.items()):
        raise HTTPException(400, "Variables invalides")
    db.execute("DELETE FROM app_env WHERE app_id = ?", (r["id"],))
    db.executemany("INSERT INTO app_env VALUES (?,?,?)", [(r["id"], k, v) for k, v in env.items()])
    return {"ok": True}


# ---------- fichiers du projet ----------
@router.get("/{name}/files")
def files(name: str, path: str = "", db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    return _wrap(appmgr.list_dir, name, path)


@router.get("/{name}/file")
def read_file(name: str, path: str, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    p = _wrap(appmgr.safe_path, name, path)
    if not p.is_file():
        raise HTTPException(404, "Fichier introuvable")
    if p.stat().st_size > 1024 * 1024:
        return FileResponse(p, filename=p.name)
    return {"content": p.read_text(encoding="utf-8", errors="replace")}


class WriteBody(BaseModel):
    path: str = Field(max_length=500)
    content: str = Field(max_length=2_000_000)


@router.put("/{name}/file")
def write_file(name: str, body: WriteBody, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    p = _wrap(appmgr.safe_path, name, body.path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body.content, encoding="utf-8")
    return {"ok": True}


@router.delete("/{name}/file")
def delete_file(name: str, path: str, db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    p = _wrap(appmgr.safe_path, name, path)
    if p == appmgr.app_dir(name).resolve():
        raise HTTPException(400, "Impossible")
    shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    return {"ok": True}


@router.post("/{name}/upload")
def upload(name: str, path: str = "", file: UploadFile = File(...), db: sqlite3.Connection = Depends(get_db)):
    _row(db, name)
    folder = _wrap(appmgr.safe_path, name, path)
    target = _wrap(appmgr.safe_path, name, (path.rstrip("/") + "/" + (file.filename or "")).lstrip("/"))
    folder.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as out:
        shutil.copyfileobj(file.file, out)
    return {"ok": True}
