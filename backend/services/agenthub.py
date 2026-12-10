"""Registre des agents connectés (PC Windows, téléphones) : RPC, flux d'écran, signalisation.

Le Hub ne fait que coordonner : authentification, découverte, commandes. La vidéo passe
directement PC <-> téléphone (WebRTC) quand c'est possible ; le relais JPEG ci-dessous n'est
qu'un mode de secours, limité en débit côté agent.
"""
import asyncio
import itertools
from dataclasses import dataclass, field

from fastapi import WebSocket

_ids = itertools.count(1)


class AgentError(Exception):
    pass


@dataclass
class Conn:
    device_id: int
    owner_id: int
    name: str
    ws: WebSocket
    caps: dict = field(default_factory=dict)
    pending: dict[int, asyncio.Future] = field(default_factory=dict)
    viewers: set = field(default_factory=set)


agents: dict[int, Conn] = {}


def online(device_id: int) -> bool:
    return device_id in agents


async def rpc(device_id: int, op: str, args: dict | None = None, timeout: float = 30):
    conn = agents.get(device_id)
    if not conn:
        raise AgentError("Appareil hors ligne")
    rid = next(_ids)
    fut = asyncio.get_running_loop().create_future()
    conn.pending[rid] = fut
    try:
        await conn.ws.send_json({"t": "rpc", "id": rid, "op": op, "args": args or {}})
        return await asyncio.wait_for(fut, timeout)
    except asyncio.TimeoutError:
        raise AgentError("L'appareil n'a pas répondu")
    finally:
        conn.pending.pop(rid, None)


def resolve(conn: Conn, msg: dict) -> None:
    fut = conn.pending.get(msg.get("id"))
    if fut and not fut.done():
        if msg.get("ok"):
            fut.set_result(msg.get("data") or {})
        else:
            fut.set_exception(AgentError(str(msg.get("error", "Erreur agent"))[:300]))


def drop(conn: Conn) -> None:
    for fut in conn.pending.values():
        if not fut.done():
            fut.set_exception(AgentError("Appareil déconnecté"))
    if agents.get(conn.device_id) is conn:
        del agents[conn.device_id]


async def broadcast_json(conn: Conn, payload: dict) -> None:
    for v in list(conn.viewers):
        try:
            await v.send_json(payload)
        except Exception:
            conn.viewers.discard(v)


async def broadcast_bytes(conn: Conn, data: bytes) -> None:
    for v in list(conn.viewers):
        try:
            await v.send_bytes(data)
        except Exception:
            conn.viewers.discard(v)
