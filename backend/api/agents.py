"""Appareils (PC/téléphone) : appairage, WebSocket agent, PC Storage, transferts, synchronisation, Remote Control."""
import asyncio
import base64
import hashlib
import os
import secrets
import sqlite3
import time
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import config
from ..auth.router import current_user, user_from_token
from ..auth.security import new_token, token_digest
from ..database import db_ctx, get_db
from ..services import agenthub as hub
from ..services import cloudfs as fs
from ..services.notify import notify

router = APIRouter(tags=["devices"])
CHUNK = 768 * 1024
_progress: dict[int, int] = {}
_pair_fail: dict[str, list[float]] = {}
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _own_device(db, user, did: int) -> sqlite3.Row:
    d = db.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()
    if not d or (d["owner_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, "Appareil introuvable")
    return d


# ---------- appairage ----------
class PairKind(BaseModel):
    kind: str = Field(default="pc", pattern="^(pc|phone)$")


@router.post("/api/devices/pair-code")
def pair_code(body: PairKind, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    db.execute("DELETE FROM pairing_codes WHERE expires_at < ?", (int(time.time()),))
    db.execute("INSERT INTO pairing_codes VALUES (?,?,?,?)",
               (token_digest(code), user["id"], body.kind, int(time.time()) + 600))
    return {"code": code, "expires_in": 600}


class PairBody(BaseModel):
    code: str = Field(min_length=8, max_length=8)
    name: str = Field(min_length=1, max_length=60)
    platform: str = Field(default="", max_length=60)


@router.post("/api/agent/pair")
def pair(body: PairBody, request: Request, db: sqlite3.Connection = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    now = time.time()
    fails = [t for t in _pair_fail.get(ip, []) if now - t < 600]
    if len(fails) >= 8:
        raise HTTPException(429, "Trop de tentatives")
    row = db.execute("SELECT * FROM pairing_codes WHERE code_hash = ? AND expires_at > ?",
                     (token_digest(body.code.upper()), int(now))).fetchone()
    if not row:
        _pair_fail[ip] = fails + [now]
        raise HTTPException(400, "Code invalide ou expiré")
    db.execute("DELETE FROM pairing_codes WHERE code_hash = ?", (row["code_hash"],))
    token = "lh_" + new_token()
    cur = db.execute("INSERT INTO devices (owner_id, name, kind, token_hash, platform, created_at) VALUES (?,?,?,?,?,?)",
                     (row["owner_id"], body.name, row["kind"], token_digest(token), body.platform, int(now)))
    db.commit()
    notify("device", f"Nouvel appareil appairé : {body.name}", f"{row['kind']} · {body.platform} · IP {ip}", "warn")
    return {"device_id": cur.lastrowid, "token": token}  # le jeton n'est montré qu'ici


@router.get("/api/devices")
def devices(user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    q = "SELECT d.*, u.username AS owner FROM devices d JOIN users u ON u.id = d.owner_id"
    rows = db.execute(q + ("" if user["role"] == "admin" else " WHERE d.owner_id = ?"),
                      () if user["role"] == "admin" else (user["id"],)).fetchall()
    out = []
    for r in rows:
        c = hub.agents.get(r["id"])
        out.append({"id": r["id"], "name": r["name"], "kind": r["kind"], "platform": r["platform"], "owner": r["owner"],
                    "last_seen": r["last_seen"], "online": c is not None, "caps": c.caps if c else {}})
    return out


@router.delete("/api/devices/{did}")
async def revoke_device(did: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _own_device(db, user, did)
    db.execute("DELETE FROM devices WHERE id = ?", (did,))
    db.commit()
    c = hub.agents.get(did)
    if c:
        await c.ws.close(code=4401)
    return {"ok": True}


# ---------- WebSocket agent ----------
def _device_for_token(token: str):
    with db_ctx() as db:
        d = db.execute("SELECT * FROM devices WHERE token_hash = ?", (token_digest(token),)).fetchone()
        if d:
            db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (int(time.time()), d["id"]))
        return d


@router.websocket("/api/agent/ws")
async def agent_ws(ws: WebSocket):
    auth = ws.headers.get("authorization", "")
    dev = await asyncio.to_thread(_device_for_token, auth[7:]) if auth.startswith("Bearer ") else None
    if not dev:
        await ws.close(code=4401)
        return
    await ws.accept()
    old = hub.agents.get(dev["id"])
    if old:
        await old.ws.close(code=4000)
    conn = hub.Conn(dev["id"], dev["owner_id"], dev["name"], ws)
    hub.agents[dev["id"]] = conn
    await asyncio.to_thread(notify, "device", f"Appareil connecté : {dev['name']}", "", "info", f"dev-on:{dev['id']}", 600)
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await hub.broadcast_bytes(conn, msg["bytes"])
                continue
            import json
            try:
                data = json.loads(msg.get("text") or "")
            except ValueError:
                continue
            t = data.get("t")
            if t == "res":
                hub.resolve(conn, data)
            elif t == "hello":
                caps = data.get("caps") or {}
                conn.caps = {k: caps[k] for k in ("remote", "screen", "virtual_display", "monitors", "roots", "version") if k in caps}
            elif t in ("signal", "status"):
                await hub.broadcast_json(conn, data)
    except Exception:
        pass
    finally:
        hub.drop(conn)
        for v in list(conn.viewers):
            try:
                await v.send_json({"t": "status", "online": False})
            except Exception:
                pass


# ---------- Remote Control / second écran : relais côté client ----------
_FROM_CLIENT = {"stream", "input", "signal", "lock", "ping"}


@router.websocket("/api/remote/{did}/ws")
async def remote_ws(ws: WebSocket, did: int):
    origin = ws.headers.get("origin")
    if origin and urlparse(origin).netloc != ws.headers.get("host"):
        await ws.close(code=4403)
        return

    def check():
        with db_ctx() as db:
            u = user_from_token(db, ws.cookies.get(config.SESSION_COOKIE))
            if not u:
                return None
            d = db.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()
            return u if d and (d["owner_id"] == u["id"] or u["role"] == "admin") else None
    if not await asyncio.to_thread(check):
        await ws.close(code=4401)
        return
    await ws.accept()
    conn = hub.agents.get(did)
    await ws.send_json({"t": "status", "online": conn is not None, "caps": conn.caps if conn else {}})
    if not conn:
        await ws.close()
        return
    conn.viewers.add(ws)
    try:
        while True:
            data = await ws.receive_json()
            if data.get("t") not in _FROM_CLIENT or did not in hub.agents:
                continue
            if data["t"] in ("input", "lock") and not conn.caps.get("remote"):
                await ws.send_json({"t": "error", "error": "Contrôle à distance désactivé sur ce PC"})
                continue
            await conn.ws.send_json(data)
    except Exception:
        pass
    finally:
        conn.viewers.discard(ws)
        if not conn.viewers and did in hub.agents:
            try:
                await conn.ws.send_json({"t": "stream", "on": False})
            except Exception:
                pass


# ---------- PC Storage ----------
pc = APIRouter(prefix="/api/pcstorage", tags=["pcstorage"])


async def _rpc(did, op, args=None, timeout=30):
    try:
        return await hub.rpc(did, op, args, timeout)
    except hub.AgentError as e:
        raise HTTPException(502, str(e))


async def _dev(user, did):
    def f():
        with db_ctx() as db:
            return dict(_own_device(db, user, did))
    return await asyncio.to_thread(f)


@pc.get("/{did}/list")
async def pc_list(did: int, path: str = "", user=Depends(current_user)):
    await _dev(user, did)
    return await _rpc(did, "list", {"path": path})


@pc.get("/{did}/download")
async def pc_download(did: int, path: str, user=Depends(current_user)):
    await _dev(user, did)
    st = await _rpc(did, "stat", {"path": path})
    if st.get("type") != "file":
        raise HTTPException(400, "Ce n'est pas un fichier")

    async def gen():
        off = 0
        while off < st["size"]:
            r = await hub.rpc(did, "read", {"path": path, "offset": off, "length": CHUNK})
            data = base64.b64decode(r.get("data", ""))
            if not data:
                break
            off += len(data)
            yield data
    name = os.path.basename(path.replace("\\", "/")) or "fichier"
    return StreamingResponse(gen(), media_type="application/octet-stream", headers={
        "Content-Length": str(st["size"]), "Content-Disposition": f"attachment; filename*=UTF-8''{name}"})


async def _pull_file(did: int, remote: str, dest, tid: int | None = None) -> int:
    """Copie un fichier du PC vers `dest` (Path) en chunks ; renvoie la taille."""
    tmp = dest.with_name(f".incoming-{secrets.token_hex(6)}")
    off = 0
    try:
        with open(tmp, "wb") as out:
            while True:
                r = await hub.rpc(did, "read", {"path": remote, "offset": off, "length": CHUNK})
                data = base64.b64decode(r.get("data", ""))
                if not data:
                    break
                await asyncio.to_thread(out.write, data)
                off += len(data)
                if tid:
                    _progress[tid] = off
                if r.get("eof"):
                    break
        tmp.replace(dest)
        return off
    finally:
        tmp.unlink(missing_ok=True)


def _set_transfer(tid, status, detail=""):
    with db_ctx() as db:
        db.execute("UPDATE transfers SET status = ?, detail = ? WHERE id = ?", (status, detail, tid))
    _progress.pop(tid, None)


class PullBody(BaseModel):
    path: str = Field(max_length=1000)       # chemin sur le PC
    dest: str = Field(max_length=1000)       # dossier cloud


@pc.post("/{did}/pull")
async def pc_pull(did: int, body: PullBody, user=Depends(current_user)):
    await _dev(user, did)
    st = await _rpc(did, "stat", {"path": body.path})
    if st.get("type") != "file":
        raise HTTPException(400, "Seuls les fichiers sont transférables (utilise une synchronisation pour un dossier)")

    def prep():
        with db_ctx() as db:
            folder = fs.need(user, db, body.dest, write=True)
            fs.check_space(user, db, body.dest, int(st["size"]))
            folder.mkdir(parents=True, exist_ok=True)
            target = fs.unique(folder / fs.clean_name(os.path.basename(body.path.replace("\\", "/"))))
            cur = db.execute("INSERT INTO transfers (ts, device_id, direction, path, size) VALUES (?,?,?,?,?)",
                             (int(time.time()), did, "pc→pi", body.path, st["size"]))
            return target, cur.lastrowid
    target, tid = await asyncio.to_thread(prep)

    async def run():
        try:
            n = await _pull_file(did, body.path, target, tid)
            await asyncio.to_thread(_set_transfer, tid, "done", f"{n} o")
            await asyncio.to_thread(_log_cloud, user, "pc-import", fs.norm(body.dest) + "/" + target.name)
        except Exception as e:
            await asyncio.to_thread(_set_transfer, tid, "error", str(e)[:200])
    asyncio.create_task(run())
    return {"transfer_id": tid}


def _log_cloud(user, action, path):
    with db_ctx() as db:
        fs.log(db, user, action, path)


class PushBody(BaseModel):
    src: str = Field(max_length=1000)        # fichier cloud
    dest: str = Field(max_length=1000)       # chemin complet sur le PC


@pc.post("/{did}/push")
async def pc_push(did: int, body: PushBody, user=Depends(current_user)):
    await _dev(user, did)

    def prep():
        with db_ctx() as db:
            p = fs.need(user, db, body.src)
            if not p.is_file():
                raise HTTPException(400, "Fichier introuvable")
            cur = db.execute("INSERT INTO transfers (ts, device_id, direction, path, size) VALUES (?,?,?,?,?)",
                             (int(time.time()), did, "pi→pc", body.dest, p.stat().st_size))
            return p, cur.lastrowid
    p, tid = await asyncio.to_thread(prep)

    async def run():
        try:
            off, size = 0, p.stat().st_size
            with open(p, "rb") as f:
                while True:
                    data = await asyncio.to_thread(f.read, CHUNK)
                    last = off + len(data) >= size
                    await hub.rpc(did, "write", {"path": body.dest, "offset": off, "data": base64.b64encode(data).decode(), "final": last})
                    off += len(data)
                    _progress[tid] = off
                    if last:
                        break
            await asyncio.to_thread(_set_transfer, tid, "done", f"{off} o")
        except Exception as e:
            await asyncio.to_thread(_set_transfer, tid, "error", str(e)[:200])
    asyncio.create_task(run())
    return {"transfer_id": tid}


@pc.get("/transfers")
def transfers(user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    q = "SELECT t.*, d.name AS device FROM transfers t JOIN devices d ON d.id = t.device_id"
    rows = db.execute(q + ("" if user["role"] == "admin" else " WHERE d.owner_id = ?") + " ORDER BY t.id DESC LIMIT 50",
                      () if user["role"] == "admin" else (user["id"],)).fetchall()
    return [{**dict(r), "done": _progress.get(r["id"], r["size"] if r["status"] == "done" else 0)} for r in rows]


# ---------- synchronisation (PC -> cloud, sens unique) ----------
class SyncBody(BaseModel):
    device_id: int
    device_path: str = Field(max_length=1000)
    cloud_path: str = Field(max_length=1000)
    interval_min: int = Field(default=30, ge=5, le=1440)


@pc.get("/sync")
def sync_list(user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    q = "SELECT s.*, d.name AS device FROM sync_jobs s JOIN devices d ON d.id = s.device_id"
    return [dict(r) for r in db.execute(q + ("" if user["role"] == "admin" else " WHERE d.owner_id = ?"),
                                        () if user["role"] == "admin" else (user["id"],))]


@pc.post("/sync")
def sync_add(body: SyncBody, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _own_device(db, user, body.device_id)
    fs.need(user, db, body.cloud_path, write=True)
    cur = db.execute("INSERT INTO sync_jobs (device_id, device_path, cloud_path, interval_min) VALUES (?,?,?,?)",
                     (body.device_id, body.device_path, fs.norm(body.cloud_path), body.interval_min))
    return {"id": cur.lastrowid}


@pc.delete("/sync/{jid}")
def sync_del(jid: int, user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    job = db.execute("SELECT device_id FROM sync_jobs WHERE id = ?", (jid,)).fetchone()
    if job:
        _own_device(db, user, job["device_id"])
        db.execute("DELETE FROM sync_jobs WHERE id = ?", (jid,))
    return {"ok": True}


@pc.post("/sync/{jid}/run")
async def sync_run_now(jid: int, user=Depends(current_user)):
    def get():
        with db_ctx() as db:
            j = db.execute("SELECT * FROM sync_jobs WHERE id = ?", (jid,)).fetchone()
            if j:
                _own_device(db, user, j["device_id"])
            return dict(j) if j else None
    job = await asyncio.to_thread(get)
    if not job:
        raise HTTPException(404, "Introuvable")
    return {"result": await run_sync_job(job)}


async def run_sync_job(job: dict) -> str:
    did = job["device_id"]
    result = "ok"
    try:
        walk = await hub.rpc(did, "walk", {"path": job["device_path"]}, timeout=120)
        copied = 0

        def owner():
            with db_ctx() as db:
                return db.execute("SELECT u.* FROM users u JOIN devices d ON d.owner_id = u.id WHERE d.id = ?", (did,)).fetchone()
        user = await asyncio.to_thread(owner)
        for f in walk.get("files", []):
            rel = [fs.clean_name(x) for x in f["p"].replace("\\", "/").split("/") if x]
            if not rel:
                continue
            vdest = fs.norm(job["cloud_path"]) + "/" + "/".join(rel)

            def prep():
                with db_ctx() as db:
                    dest = fs.need(user, db, vdest, write=True)
                    if dest.exists() and dest.stat().st_size == f["size"] and dest.stat().st_mtime >= f["mtime"] - 2:
                        return None
                    fs.check_space(user, db, vdest, int(f["size"]))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    return dest
            dest = await asyncio.to_thread(prep)
            if dest is None:
                continue
            remote = job["device_path"].rstrip("/\\") + "/" + "/".join(rel)
            await _pull_file(did, remote, dest)
            os.utime(dest, (f["mtime"], f["mtime"]))
            copied += 1
        result = f"{copied} fichier(s) copié(s)" + (" (liste tronquée)" if walk.get("truncated") else "")
    except Exception as e:
        result = "erreur : " + str(e)[:150]
    with db_ctx() as db:
        db.execute("UPDATE sync_jobs SET last_run = ?, last_result = ? WHERE id = ?", (int(time.time()), result, job["id"]))
    return result


async def sync_loop():
    while True:
        await asyncio.sleep(60)
        try:
            def due():
                with db_ctx() as db:
                    return [dict(r) for r in db.execute("SELECT * FROM sync_jobs WHERE enabled = 1")]
            for job in await asyncio.to_thread(due):
                if hub.online(job["device_id"]) and time.time() - (job["last_run"] or 0) >= job["interval_min"] * 60:
                    await run_sync_job(job)
        except Exception:
            pass


router.include_router(pc)
