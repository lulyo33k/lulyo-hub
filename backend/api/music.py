"""Lulyo Music + Media Manager : bibliothèque, playlists, favoris, streaming, lecture sur le Pi."""
import asyncio
import shutil
import sqlite3

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import config
from ..auth.router import current_user, require_admin
from ..database import get_db
from ..services import library, player
from ..services.cloudfs import clean_name

router = APIRouter(prefix="/api/music", tags=["music"])

_SEL = ("SELECT t.id, t.title, t.artist, t.album, t.track_no, t.year, t.genre, t.duration, "
        "(f.track_id IS NOT NULL) AS fav FROM tracks t LEFT JOIN favorites f ON f.track_id = t.id AND f.user_id = ?")


@router.get("/tracks")
def tracks(q: str = "", artist: str = "", album: str = "", fav: bool = False, limit: int = Query(300, le=1000), offset: int = 0,
           user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    where, args = [], [user["id"]]
    if q:
        like = "%" + q.replace("%", r"\%").replace("_", r"\_") + "%"
        where.append(r"(t.title LIKE ? ESCAPE '\' OR t.artist LIKE ? ESCAPE '\' OR t.album LIKE ? ESCAPE '\')")
        args += [like] * 3
    if artist:
        where.append("t.artist = ?"); args.append(artist)
    if album:
        where.append("t.album = ?"); args.append(album)
    if fav:
        where.append("f.track_id IS NOT NULL")
    sql = _SEL + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY t.artist, t.album, t.track_no, t.title LIMIT ? OFFSET ?"
    total = db.execute("SELECT COUNT(*) FROM tracks t LEFT JOIN favorites f ON f.track_id = t.id AND f.user_id = ?"
                       + (" WHERE " + " AND ".join(where) if where else ""), args).fetchone()[0]
    return {"total": total, "items": [dict(r) for r in db.execute(sql, [*args, limit, offset])]}


@router.get("/artists")
def artists(_u=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute("SELECT artist, COUNT(DISTINCT album) AS albums, COUNT(*) AS tracks FROM tracks GROUP BY artist ORDER BY artist")]


@router.get("/albums")
def albums(artist: str = "", _u=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    sql = "SELECT album, artist, MIN(id) AS cover_id, COUNT(*) AS tracks, MAX(year) AS year FROM tracks"
    rows = db.execute(sql + (" WHERE artist = ?" if artist else "") + " GROUP BY album, artist ORDER BY album", (artist,) if artist else ())
    return [dict(r) for r in rows]


def _track(db, tid):
    t = db.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone()
    if not t:
        raise HTTPException(404, "Piste introuvable")
    return t


@router.get("/stream/{tid}")
def stream(tid: int, _u=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    p = library.track_path(_track(db, tid)["path"])
    if not p.is_file():
        raise HTTPException(404, "Fichier absent")
    return FileResponse(p)          # Range géré par Starlette : lecture et déplacement dans la piste


@router.get("/cover/{tid}")
def cover(tid: int, _u=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    c = library.cover_bytes(library.track_path(_track(db, tid)["path"]))
    if not c or c[1] not in ("image/jpeg", "image/png"):
        raise HTTPException(404, "Pas de pochette")
    return Response(c[0], media_type=c[1], headers={"Cache-Control": "private, max-age=86400"})


@router.post("/favorites/{tid}")
def fav_add(tid: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _track(db, tid)
    db.execute("INSERT OR IGNORE INTO favorites VALUES (?,?)", (user["id"], tid))
    return {"ok": True}


@router.delete("/favorites/{tid}")
def fav_del(tid: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM favorites WHERE user_id = ? AND track_id = ?", (user["id"], tid))
    return {"ok": True}


# ---------- playlists ----------
class Name(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def _pl(db, user, pid):
    p = db.execute("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (pid, user["id"])).fetchone()
    if not p:
        raise HTTPException(404, "Playlist introuvable")
    return p


@router.get("/playlists")
def playlists(user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute(
        "SELECT p.id, p.name, COUNT(pt.track_id) AS tracks FROM playlists p LEFT JOIN playlist_tracks pt ON pt.playlist_id = p.id "
        "WHERE p.user_id = ? GROUP BY p.id ORDER BY p.name", (user["id"],))]


@router.post("/playlists")
def pl_create(b: Name, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    return {"id": db.execute("INSERT INTO playlists (user_id, name) VALUES (?,?)", (user["id"], b.name)).lastrowid}


@router.delete("/playlists/{pid}")
def pl_delete(pid: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _pl(db, user, pid)
    db.execute("DELETE FROM playlists WHERE id = ?", (pid,))
    return {"ok": True}


@router.get("/playlists/{pid}")
def pl_get(pid: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    p = _pl(db, user, pid)
    rows = db.execute("SELECT pt.pos, t.id, t.title, t.artist, t.album, t.duration, (f.track_id IS NOT NULL) AS fav "
                      "FROM playlist_tracks pt JOIN tracks t ON t.id = pt.track_id "
                      "LEFT JOIN favorites f ON f.track_id = t.id AND f.user_id = ? WHERE pt.playlist_id = ? ORDER BY pt.pos",
                      (user["id"], pid)).fetchall()
    return {"id": pid, "name": p["name"], "items": [dict(r) for r in rows]}


class TrackIds(BaseModel):
    track_ids: list[int] = Field(max_length=500)


@router.post("/playlists/{pid}/tracks")
def pl_add(pid: int, b: TrackIds, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _pl(db, user, pid)
    pos = db.execute("SELECT COALESCE(MAX(pos), -1) FROM playlist_tracks WHERE playlist_id = ?", (pid,)).fetchone()[0]
    for tid in b.track_ids:
        if db.execute("SELECT 1 FROM tracks WHERE id = ?", (tid,)).fetchone():
            pos += 1
            db.execute("INSERT INTO playlist_tracks VALUES (?,?,?)", (pid, tid, pos))
    return {"ok": True}


@router.delete("/playlists/{pid}/tracks/{pos}")
def pl_remove(pid: int, pos: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _pl(db, user, pid)
    db.execute("DELETE FROM playlist_tracks WHERE playlist_id = ? AND pos = ?", (pid, pos))
    return {"ok": True}


# ---------- Media Manager (admin) ----------
@router.post("/scan")
def scan(_a=Depends(require_admin)):
    library.start_scan()
    return library.scan_state


@router.get("/scan")
def scan_status(_u=Depends(current_user)):
    return library.scan_state


@router.post("/import")
def import_files(files: list[UploadFile] = File(...), _a=Depends(require_admin)):
    inbox = config.MUSIC_DIR / "_inbox"
    inbox.mkdir(exist_ok=True)
    n = 0
    for f in files:
        name = clean_name(f.filename or "")
        if not any(name.lower().endswith(e) for e in library.EXTS):
            continue
        with open(inbox / name, "wb") as out:
            shutil.copyfileobj(f.file, out)
        n += 1
    library.start_scan()
    return {"imported": n}


@router.post("/organize")
async def organize(_a=Depends(require_admin)):
    moved = await asyncio.to_thread(library.organize)
    library.start_scan()
    return {"moved": moved}


class TagPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    artist: str | None = Field(default=None, max_length=200)
    album: str | None = Field(default=None, max_length=200)


@router.patch("/tracks/{tid}")
def edit_track(tid: int, b: TagPatch, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    p = library.track_path(_track(db, tid)["path"])
    try:
        library.write_tags(p, b.title, b.artist, b.album)
    except Exception as e:
        raise HTTPException(400, f"Métadonnées non modifiables : {e}")
    library.start_scan()
    return {"ok": True}


@router.delete("/tracks/{tid}")
def delete_track(tid: int, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    t = _track(db, tid)
    library.track_path(t["path"]).unlink(missing_ok=True)
    db.execute("DELETE FROM tracks WHERE id = ?", (tid,))
    return {"ok": True}


# ---------- lecture sur le Raspberry Pi ----------
def _need():
    if not player.available():
        raise HTTPException(501, "mpv indisponible : lecture serveur désactivée")


class PlayBody(BaseModel):
    track_ids: list[int] = Field(min_length=1, max_length=500)
    index: int = Field(default=0, ge=0)


@router.get("/player")
def player_status(_a=Depends(require_admin)):
    return {"available": player.available(), **(player.status() if player.available() else {})}


@router.post("/player/play")
async def player_play(b: PlayBody, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    _need()
    items = []
    for tid in b.track_ids:
        t = db.execute("SELECT id, path, title, artist FROM tracks WHERE id = ?", (tid,)).fetchone()
        if t:
            items.append({"id": t["id"], "path": str(library.track_path(t["path"])), "title": t["title"], "artist": t["artist"]})
    if not items:
        raise HTTPException(404, "Aucune piste")
    await asyncio.to_thread(player.play, items, min(b.index, len(items) - 1))
    return {"ok": True}


@router.post("/player/{verb}")
async def player_ctl(verb: str, _a=Depends(require_admin)):
    _need()
    cmds = {"pause": ("cycle", "pause"), "next": ("playlist-next",), "prev": ("playlist-prev",)}
    if verb == "stop":
        await asyncio.to_thread(player.stop)
    elif verb in cmds:
        await asyncio.to_thread(player.command, *cmds[verb])
    else:
        raise HTTPException(404, "Commande inconnue")
    return {"ok": True}


class Volume(BaseModel):
    percent: int = Field(ge=0, le=130)


@router.post("/player/volume/set")
async def player_volume(b: Volume, _a=Depends(require_admin)):
    _need()
    await asyncio.to_thread(player.command, "set_property", "volume", b.percent)
    return {"ok": True}
