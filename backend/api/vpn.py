"""VPN Manager (admin) : clients WireGuard, QR codes, révocation, statistiques."""
import io
import re
import sqlite3
import time

import segno
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..auth.router import require_admin
from ..database import get_db
from ..services import wg
from ..services.notify import notify

router = APIRouter(prefix="/api/vpn", tags=["vpn"], dependencies=[Depends(require_admin)])


def _srv(db) -> dict:
    s = wg.server_settings(db)
    if not s or not s["endpoint"]:
        raise HTTPException(409, "Initialise d'abord le serveur VPN")
    return s


@router.get("/server")
def server(db: sqlite3.Connection = Depends(get_db)):
    s = wg.server_settings(db)
    return {"initialized": bool(s), "wg_available": wg.available(),
            **({k: s[k] for k in ("public", "endpoint", "port", "subnet", "dns", "wan")} if s else {})}


class ServerBody(BaseModel):
    endpoint: str = Field(pattern=r"^[A-Za-z0-9.-]{1,253}$")
    port: int = Field(default=51820, ge=1, le=65535)
    subnet: str = Field(default="10.8.0.0/24", max_length=18)
    dns: str = Field(default="1.1.1.1", pattern=r"^[0-9a-fA-F.:,\s]{1,80}$")
    wan: str = Field(default="eth0", pattern=r"^[A-Za-z0-9_.-]{1,15}$")


@router.put("/server")
def set_server(b: ServerBody, db: sqlite3.Connection = Depends(get_db)):
    try:
        wg.init_server(db, b.endpoint, b.port, b.subnet, b.dns, b.wan)
    except ValueError:
        raise HTTPException(400, "Sous-réseau invalide")
    return {"apply": wg.apply(db)}


@router.get("/clients")
def clients(db: sqlite3.Connection = Depends(get_db)):
    stats = wg.peer_stats()
    return [{**{k: r[k] for k in ("id", "name", "public_key", "address", "created_at", "revoked")},
             **stats.get(r["public_key"], {})} for r in db.execute("SELECT * FROM vpn_clients ORDER BY id")]


class NewClient(BaseModel):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 _.-]+$")


@router.post("/clients")
def create(b: NewClient, db: sqlite3.Connection = Depends(get_db)):
    srv = _srv(db)
    priv, pub = wg.genkey()
    try:
        addr = wg.next_address(db, srv["subnet"])
    except ValueError as e:
        raise HTTPException(409, str(e))
    cur = db.execute("INSERT INTO vpn_clients (name, public_key, private_key, preshared_key, address, created_at) VALUES (?,?,?,?,?,?)",
                     (b.name, pub, priv, wg.genpsk(), addr, int(time.time())))
    return {"id": cur.lastrowid, "apply": wg.apply(db)}


def _client(db, cid):
    c = db.execute("SELECT * FROM vpn_clients WHERE id = ?", (cid,)).fetchone()
    if not c:
        raise HTTPException(404, "Client introuvable")
    return c


@router.get("/clients/{cid}/config")
def config_file(cid: int, db: sqlite3.Connection = Depends(get_db)):
    c = _client(db, cid)
    if c["revoked"]:
        raise HTTPException(410, "Client révoqué")
    name = re.sub(r"[^A-Za-z0-9_-]", "_", c["name"])
    return Response(wg.client_config(_srv(db), c), media_type="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="lulyo-{name}.conf"'})


@router.get("/clients/{cid}/qr")
def qr(cid: int, db: sqlite3.Connection = Depends(get_db)):
    c = _client(db, cid)
    if c["revoked"]:
        raise HTTPException(410, "Client révoqué")
    buf = io.BytesIO()
    segno.make(wg.client_config(_srv(db), c), error="m").save(buf, kind="svg", scale=5, border=2, dark="#000", light="#fff")
    return Response(buf.getvalue(), media_type="image/svg+xml",
                    headers={"Content-Security-Policy": "sandbox", "Cache-Control": "no-store"})


@router.post("/clients/{cid}/revoke")
def revoke(cid: int, db: sqlite3.Connection = Depends(get_db)):
    c = _client(db, cid)
    db.execute("UPDATE vpn_clients SET revoked = 1 WHERE id = ?", (cid,))
    msg = wg.apply(db)
    db.commit()  # notify() ouvre sa propre connexion : libérer le verrou d'écriture avant
    notify("vpn", f"Client VPN révoqué : {c['name']}", "", "warn")
    return {"apply": msg}


@router.post("/clients/{cid}/rotate")
def rotate(cid: int, db: sqlite3.Connection = Depends(get_db)):
    """Nouvelle paire de clés : l'ancienne configuration cesse immédiatement de fonctionner."""
    _client(db, cid)
    priv, pub = wg.genkey()
    db.execute("UPDATE vpn_clients SET private_key = ?, public_key = ?, preshared_key = ?, revoked = 0 WHERE id = ?",
               (priv, pub, wg.genpsk(), cid))
    return {"apply": wg.apply(db)}


@router.delete("/clients/{cid}")
def delete(cid: int, db: sqlite3.Connection = Depends(get_db)):
    _client(db, cid)
    db.execute("DELETE FROM vpn_clients WHERE id = ?", (cid,))
    return {"apply": wg.apply(db)}
