"""Cyber Terminal : PTY dans le navigateur (Linux), SSH vers des hôtes enregistrés.

Sécurité : admin uniquement, ressaisie du mot de passe (ticket à usage unique de 30 s),
contrôle de l'origine, jamais lancé en root, environnement minimal, délai d'inactivité.
"""
import asyncio
import json
import os
import re
import secrets
import sqlite3
import time
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, WebSocket
from pydantic import BaseModel, Field

from .. import config
from ..auth.router import require_admin, user_from_token
from ..auth.security import verify_password
from ..database import db_ctx, get_db
from ..services.notify import notify

router = APIRouter(prefix="/api/terminal", tags=["terminal"])
_tickets: dict[str, tuple[int, int | None, float]] = {}
IDLE_SECONDS = 1800


def supported() -> bool:
    return os.name == "posix"


class TicketBody(BaseModel):
    password: str = Field(max_length=256)
    ssh_host: int | None = None


@router.get("/status")
def status(_a=Depends(require_admin)):
    return {"supported": supported(), "root": supported() and os.geteuid() == 0}


@router.post("/ticket")
def ticket(body: TicketBody, admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    if not supported():
        raise HTTPException(501, "Le terminal est disponible uniquement sur le serveur Linux")
    if os.geteuid() == 0 and not os.getenv("LULYO_ALLOW_ROOT_TERMINAL"):
        raise HTTPException(403, "Le Hub tourne en root : terminal refusé (lance-le avec un utilisateur dédié)")
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (admin["id"],)).fetchone()
    if not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Mot de passe incorrect")
    if body.ssh_host is not None and not db.execute("SELECT 1 FROM ssh_hosts WHERE id = ?", (body.ssh_host,)).fetchone():
        raise HTTPException(404, "Hôte SSH inconnu")
    now = time.time()
    for k in [k for k, v in _tickets.items() if v[2] < now]:
        del _tickets[k]
    t = secrets.token_urlsafe(24)
    _tickets[t] = (admin["id"], body.ssh_host, now + 30)
    return {"ticket": t}


@router.websocket("/ws")
async def terminal_ws(ws: WebSocket, ticket: str):
    import fcntl, pty, signal, struct, termios  # noqa: E401  (Linux uniquement)
    origin = ws.headers.get("origin")
    if origin and urlparse(origin).netloc != ws.headers.get("host"):
        await ws.close(code=4403)
        return
    entry = _tickets.pop(ticket, None)

    def who():
        with db_ctx() as db:
            u = user_from_token(db, ws.cookies.get(config.SESSION_COOKIE))
            return u if u and u["role"] == "admin" else None
    user = await asyncio.to_thread(who)
    if not entry or entry[2] < time.time() or not user or user["id"] != entry[0]:
        await ws.close(code=4401)
        return

    argv = ["/bin/bash", "-l"]
    label = "shell local"
    if entry[1] is not None:
        with db_ctx() as db:
            h = db.execute("SELECT * FROM ssh_hosts WHERE id = ?", (entry[1],)).fetchone()
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,253}", h["host"]) or not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", h["username"]):
            await ws.close(code=4400)
            return
        argv = ["ssh", "-tt", "-p", str(int(h["port"])), "-o", "StrictHostKeyChecking=accept-new", f"{h['username']}@{h['host']}"]
        label = f"ssh {h['username']}@{h['host']}"
    await ws.accept()
    await asyncio.to_thread(notify, "terminal", f"Terminal ouvert : {label}", f"par {user['username']}", "info")

    env = {"TERM": "xterm-256color", "LANG": "C.UTF-8", "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": os.environ.get("HOME", "/tmp")}
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(argv[0], argv, env)
        finally:
            os._exit(1)
    last = [time.time()]
    loop = asyncio.get_running_loop()

    async def pump_out():
        while True:
            data = await loop.run_in_executor(None, _read, fd)
            if not data:
                break
            await ws.send_text(data.decode("utf-8", errors="replace"))

    def _read(f):
        try:
            return os.read(f, 4096)
        except OSError:
            return b""
    out_task = asyncio.create_task(pump_out())
    try:
        while not out_task.done():
            try:
                raw = await asyncio.wait_for(ws.receive_text(), 5)
            except asyncio.TimeoutError:
                if time.time() - last[0] > IDLE_SECONDS:
                    break
                continue
            last[0] = time.time()
            m = json.loads(raw)
            if m.get("t") == "in":
                os.write(fd, str(m.get("d", ""))[:8192].encode())
            elif m.get("t") == "resize":
                fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", int(m["rows"]), int(m["cols"]), 0, 0))
    except Exception:
        pass
    finally:
        out_task.cancel()
        try:
            os.kill(pid, signal.SIGHUP)
            os.waitpid(pid, 0)
        except Exception:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


# ---------- hôtes SSH & historique ----------
class SshHost(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    host: str = Field(pattern=r"^[A-Za-z0-9._-]{1,253}$")
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{1,32}$")


@router.get("/hosts")
def hosts(_a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute("SELECT * FROM ssh_hosts ORDER BY name")]


@router.post("/hosts")
def add_host(b: SshHost, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    db.execute("INSERT INTO ssh_hosts (name, host, port, username) VALUES (?,?,?,?)", (b.name, b.host, b.port, b.username))
    return {"ok": True}


@router.delete("/hosts/{hid}")
def del_host(hid: int, _a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM ssh_hosts WHERE id = ?", (hid,))
    return {"ok": True}


class Cmd(BaseModel):
    cmd: str = Field(min_length=1, max_length=500)


@router.post("/history")
def add_history(b: Cmd, admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    db.execute("INSERT INTO term_history (ts, user_id, cmd) VALUES (?,?,?)", (int(time.time()), admin["id"], b.cmd))
    db.execute("DELETE FROM term_history WHERE id NOT IN (SELECT id FROM term_history ORDER BY id DESC LIMIT 1000)")
    return {"ok": True}


@router.get("/history")
def history(_a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute("SELECT * FROM term_history ORDER BY id DESC LIMIT 200")]


@router.delete("/history")
def clear_history(_a=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM term_history")
    return {"ok": True}
