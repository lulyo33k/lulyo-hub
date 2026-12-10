"""Network Manager + outils de diagnostic (admin)."""
import asyncio
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth.router import require_admin
from ..database import get_db
from ..services import netscan

router = APIRouter(prefix="/api/network", tags=["network"], dependencies=[Depends(require_admin)])


@router.get("/devices")
def devices(db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute("SELECT * FROM net_devices ORDER BY online DESC, known, ip")]


class DevPatch(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    known: bool | None = None


@router.patch("/devices/{mac}")
def patch_device(mac: str, body: DevPatch, db: sqlite3.Connection = Depends(get_db)):
    if body.name is not None:
        db.execute("UPDATE net_devices SET name = ? WHERE mac = ?", (body.name, mac))
    if body.known is not None:
        db.execute("UPDATE net_devices SET known = ? WHERE mac = ?", (int(body.known), mac))
    return {"ok": True}


@router.delete("/devices/{mac}")
def del_device(mac: str, db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM net_devices WHERE mac = ?", (mac,))
    return {"ok": True}


@router.post("/scan")
async def scan():
    return {"found": await asyncio.to_thread(netscan.scan_once, True)}


@router.get("/info")
def info():
    return {"resolvers": netscan.resolvers(), "networks": [str(n) for n in netscan.local_networks()]}


class Host(BaseModel):
    host: str = Field(max_length=253)


def _guard(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/ping")
async def ping(b: Host):
    return {"output": await asyncio.to_thread(_guard, netscan.ping, b.host)}


@router.post("/traceroute")
async def traceroute(b: Host):
    return {"output": await asyncio.to_thread(_guard, netscan.traceroute, b.host)}


@router.post("/dns")
async def dns(b: Host):
    return await asyncio.to_thread(_guard, netscan.dns, b.host)


class TcpBody(Host):
    port: int = Field(ge=1, le=65535)


@router.post("/tcp")
async def tcp(b: TcpBody):
    return await asyncio.to_thread(_guard, netscan.tcp_check, b.host, b.port)


# ---------- scan de ports : uniquement sur les machines autorisées ----------
@router.get("/targets")
def targets(db: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in db.execute("SELECT * FROM scan_targets ORDER BY host")]


class Target(Host):
    note: str = Field(default="", max_length=100)


@router.post("/targets")
def add_target(b: Target, db: sqlite3.Connection = Depends(get_db)):
    host = _guard(netscan.valid_host, b.host)
    db.execute("INSERT OR REPLACE INTO scan_targets VALUES (?,?)", (host, b.note))
    return {"ok": True}


@router.delete("/targets/{host}")
def del_target(host: str, db: sqlite3.Connection = Depends(get_db)):
    db.execute("DELETE FROM scan_targets WHERE host = ?", (host,))
    return {"ok": True}


class ScanBody(Host):
    ports: list[int] | None = Field(default=None, max_length=1024)


@router.post("/portscan")
async def portscan(b: ScanBody, db: sqlite3.Connection = Depends(get_db)):
    host = _guard(netscan.valid_host, b.host)
    allowed = db.execute("SELECT 1 FROM scan_targets WHERE host = ?", (host,)).fetchone() or \
        db.execute("SELECT 1 FROM net_devices WHERE ip = ? AND known = 1", (host,)).fetchone()
    if not allowed:
        raise HTTPException(403, "Cette machine n'est pas dans la liste des cibles autorisées")
    ports = [p for p in (b.ports or netscan.COMMON_PORTS) if 1 <= p <= 65535]
    return {"host": host, "open": await asyncio.to_thread(netscan.portscan, host, ports), "scanned": len(ports)}
