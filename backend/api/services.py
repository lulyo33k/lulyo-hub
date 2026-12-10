"""Service Manager : état, actions, priorités, surveillance et logs des services systemd."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import config
from ..auth.router import current_user, require_admin
from ..database import get_db
from ..services import systemd
from ..services.notify import notify

router = APIRouter(prefix="/api/services", tags=["services"])


def _unit(unit: str) -> str:
    if not systemd.is_allowed(unit):
        raise HTTPException(404, "Service inconnu")
    if not systemd.available():
        raise HTTPException(501, "systemd indisponible sur cette machine")
    return unit


@router.get("")
def list_services(_user=Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    prefs = {r["unit"]: r for r in db.execute("SELECT * FROM service_prefs")}
    avail = systemd.available()
    items = []
    for i, unit in enumerate(config.MANAGED_SERVICES):
        p = prefs.get(unit)
        base = systemd.status(unit) if avail else {
            "unit": unit, "description": unit, "installed": False, "active": "unknown",
            "sub": "", "enabled": False, "pid": None, "memory": None}
        base["priority"] = p["priority"] if p else 100 + i
        base["watch"] = bool(p["watch"]) if p else False
        base["protected"] = unit == config.SELF_SERVICE
        items.append(base)
    items.sort(key=lambda x: x["priority"])
    return {"available": avail, "services": items}


@router.post("/start-all")
def start_all(admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    """Démarre les services installés dans l'ordre de priorité (1 = en premier)."""
    if not systemd.available():
        raise HTTPException(501, "systemd indisponible sur cette machine")
    result = []
    for s in list_services(admin, db)["services"]:
        if s["installed"] and s["active"] != "active":
            ok, msg = systemd.act(s["unit"], "start")
            result.append({"unit": s["unit"], "ok": ok, "message": msg})
    return result


@router.post("/{unit}/{action}")
def service_action(unit: str, action: str, admin=Depends(require_admin)):
    _unit(unit)
    if action not in systemd.ACTIONS:
        raise HTTPException(400, "Action invalide")
    if unit == config.SELF_SERVICE and action in ("stop", "disable"):
        raise HTTPException(400, "Le Hub ne peut pas s'arrêter lui-même depuis le dashboard")
    ok, msg = systemd.act(unit, action)
    if not ok:
        raise HTTPException(500, msg or "Échec de la commande")
    notify("service", f"{unit} : {action}", f"Demandé par {admin['username']}")
    return systemd.status(unit)


class Prefs(BaseModel):
    priority: int = Field(ge=1, le=999)
    watch: bool


@router.put("/{unit}/prefs")
def set_prefs(unit: str, prefs: Prefs, _admin=Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    if not systemd.is_allowed(unit):
        raise HTTPException(404, "Service inconnu")
    db.execute(
        "INSERT INTO service_prefs (unit, priority, watch) VALUES (?,?,?) "
        "ON CONFLICT(unit) DO UPDATE SET priority = excluded.priority, watch = excluded.watch",
        (unit, prefs.priority, int(prefs.watch)),
    )
    return {"ok": True}


@router.get("/{unit}/logs")
def service_logs(unit: str, lines: int = Query(200, ge=10, le=1000), errors: bool = False,
                 _admin=Depends(require_admin)):
    _unit(unit)
    return {"unit": unit, "logs": systemd.logs(unit, lines, errors)}
