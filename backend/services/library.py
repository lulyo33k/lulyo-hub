"""Bibliothèque musicale : scan, métadonnées (mutagen), couvertures, organisation."""
import re
import threading
import time
from pathlib import Path

import mutagen

from .. import config
from ..database import db_ctx

EXTS = {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".opus", ".aac", ".wma"}
scan_state = {"running": False, "scanned": 0, "added": 0, "removed": 0, "finished": None}
_lock = threading.Lock()


def _first(tags, key):
    v = tags.get(key) if tags else None
    return str(v[0]).strip() if v else None


def read_tags(path: Path) -> dict:
    audio = None
    try:
        audio = mutagen.File(path, easy=True)
    except Exception:
        pass
    tags = audio.tags if audio is not None else None
    trk = _first(tags, "tracknumber")
    return {
        "title": _first(tags, "title") or path.stem, "artist": _first(tags, "artist") or _first(tags, "albumartist") or "Artiste inconnu",
        "album": _first(tags, "album") or "Album inconnu", "genre": _first(tags, "genre"), "year": (_first(tags, "date") or "")[:4] or None,
        "track_no": int(re.match(r"\d+", trk).group()) if trk and re.match(r"\d+", trk) else None,
        "duration": float(audio.info.length) if audio is not None and getattr(audio, "info", None) else None,
    }


def scan() -> None:
    if not _lock.acquire(blocking=False):
        return
    scan_state.update(running=True, scanned=0, added=0, removed=0)
    try:
        root = config.MUSIC_DIR.resolve()
        seen = set()
        with db_ctx() as db:
            known = {r["path"]: r["mtime"] for r in db.execute("SELECT path, mtime FROM tracks")}
            for p in root.rglob("*"):
                if p.suffix.lower() not in EXTS or not p.is_file():
                    continue
                rel = p.relative_to(root).as_posix()
                seen.add(rel)
                scan_state["scanned"] += 1
                st = p.stat()
                if known.get(rel) == st.st_mtime:
                    continue
                t = read_tags(p)
                db.execute("INSERT INTO tracks (path, title, artist, album, track_no, year, genre, duration, size, mtime) VALUES (?,?,?,?,?,?,?,?,?,?) "
                           "ON CONFLICT(path) DO UPDATE SET title=excluded.title, artist=excluded.artist, album=excluded.album, "
                           "track_no=excluded.track_no, year=excluded.year, genre=excluded.genre, duration=excluded.duration, size=excluded.size, mtime=excluded.mtime",
                           (rel, t["title"], t["artist"], t["album"], t["track_no"], t["year"], t["genre"], t["duration"], st.st_size, st.st_mtime))
                scan_state["added"] += rel not in known
            for rel in set(known) - seen:
                db.execute("DELETE FROM tracks WHERE path = ?", (rel,))
                scan_state["removed"] += 1
    finally:
        scan_state.update(running=False, finished=int(time.time()))
        _lock.release()


def start_scan() -> None:
    if not scan_state["running"]:
        threading.Thread(target=scan, name="lulyo-music-scan", daemon=True).start()


def track_path(rel: str) -> Path:
    base = config.MUSIC_DIR.resolve()
    p = (base / rel).resolve()
    if base not in p.parents:
        raise ValueError("Chemin invalide")
    return p


def cover_bytes(path: Path) -> tuple[bytes, str] | None:
    try:
        f = mutagen.File(path)
        if f is None:
            return None
        if hasattr(f, "pictures") and f.pictures:                       # FLAC / OGG
            return f.pictures[0].data, f.pictures[0].mime
        if f.tags is not None:
            for k in f.tags.keys():
                if k.startswith("APIC"):                                 # MP3
                    return f.tags[k].data, f.tags[k].mime
            if "covr" in f.tags:                                         # M4A
                c = f.tags["covr"][0]
                return bytes(c), "image/png" if c.imageformat == 14 else "image/jpeg"
    except Exception:
        pass
    for name in ("cover.jpg", "cover.png", "folder.jpg", "front.jpg"):
        c = path.parent / name
        if c.exists():
            return c.read_bytes(), "image/png" if name.endswith("png") else "image/jpeg"
    return None


def safe_part(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .") or "Inconnu"
    return s[:80]


def organize() -> int:
    """Range les fichiers en Artiste/Album/NN - Titre.ext d'après leurs métadonnées."""
    moved = 0
    base = config.MUSIC_DIR.resolve()
    for p in list(base.rglob("*")):
        if p.suffix.lower() not in EXTS or not p.is_file():
            continue
        t = read_tags(p)
        num = f"{t['track_no']:02d} - " if t["track_no"] else ""
        dest = base / safe_part(t["artist"]) / safe_part(t["album"]) / f"{num}{safe_part(t['title'])}{p.suffix.lower()}"
        if dest != p and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            p.replace(dest)
            moved += 1
    for d in sorted((x for x in base.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
        try:
            d.rmdir()   # supprime les dossiers vides uniquement
        except OSError:
            pass
    return moved


def write_tags(path: Path, title=None, artist=None, album=None) -> None:
    audio = mutagen.File(path, easy=True)
    if audio is None:
        raise ValueError("Format non modifiable")
    if audio.tags is None:
        audio.add_tags()
    for k, v in (("title", title), ("artist", artist), ("album", album)):
        if v is not None:
            audio[k] = v
    audio.save()
