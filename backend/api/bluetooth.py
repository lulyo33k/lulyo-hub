"""Bluetooth Manager (admin) : appareils, appairage, sortie audio, volume."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth.router import require_admin
from ..services import bluez

router = APIRouter(prefix="/api/bluetooth", tags=["bluetooth"], dependencies=[Depends(require_admin)])


def _need():
    if not bluez.available():
        raise HTTPException(501, "BlueZ (bluetoothctl) indisponible sur cette machine")


@router.get("/status")
async def status():
    return {"available": bluez.available(), "audio_available": bluez.audio_available(),
            "powered": await asyncio.to_thread(bluez.powered) if bluez.available() else False}


@router.get("/devices")
async def devices():
    _need()
    return await asyncio.to_thread(bluez.devices)


@router.post("/scan")
async def scan():
    _need()
    return await asyncio.to_thread(bluez.scan, 8)


class Power(BaseModel):
    on: bool


@router.post("/power")
async def power(b: Power):
    _need()
    return {"output": await asyncio.to_thread(bluez.power, b.on)}


class Act(BaseModel):
    mac: str = Field(max_length=17)


@router.post("/{verb}")
async def act(verb: str, b: Act):
    _need()
    if verb not in ("pair", "connect", "disconnect", "remove"):
        raise HTTPException(404, "Action inconnue")
    try:
        out = await asyncio.to_thread(bluez.action, verb, b.mac)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"output": out[-400:]}


@router.get("/audio/sinks")
async def sinks():
    if not bluez.audio_available():
        raise HTTPException(501, "PipeWire (wpctl) indisponible")
    return await asyncio.to_thread(bluez.sinks)


class Sink(BaseModel):
    id: int


@router.post("/audio/default")
async def default_sink(b: Sink):
    if not bluez.audio_available():
        raise HTTPException(501, "PipeWire (wpctl) indisponible")
    return {"output": await asyncio.to_thread(bluez.set_default_sink, b.id)}


class Vol(BaseModel):
    percent: int = Field(ge=0, le=100)


@router.post("/audio/volume")
async def volume(b: Vol):
    if not bluez.audio_available():
        raise HTTPException(501, "PipeWire (wpctl) indisponible")
    return {"output": await asyncio.to_thread(bluez.set_volume, b.percent)}
