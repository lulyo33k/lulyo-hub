"""System Monitor : mesures temps réel (REST + WebSocket), historique, processus."""
import asyncio
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket

from .. import config
from ..auth.router import current_user, user_from_token
from ..database import db_ctx
from ..services import metrics

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/overview")
def overview(_user=Depends(current_user)):
    return metrics.latest()


@router.get("/history")
def history(range: str = Query("1h", pattern="^(1h|24h|7d)$"), _user=Depends(current_user)):
    return metrics.history(range)


@router.get("/processes")
def processes(limit: int = Query(20, ge=1, le=100), _user=Depends(current_user)):
    return metrics.processes(limit)


def _session_ok(token: str | None):
    with db_ctx() as db:
        return user_from_token(db, token)


def _unread() -> int:
    with db_ctx() as db:
        return db.execute("SELECT COUNT(*) FROM notifications WHERE is_read = 0").fetchone()[0]


@router.websocket("/ws")
async def live(ws: WebSocket):
    # Anti cross-site WebSocket hijacking : l'origine doit être le Hub lui-même.
    origin = ws.headers.get("origin")
    if origin and urlparse(origin).netloc != ws.headers.get("host"):
        await ws.close(code=4403)
        return
    token = ws.cookies.get(config.SESSION_COOKIE)
    if not await asyncio.to_thread(_session_ok, token):
        await ws.close(code=4401)
        return
    await ws.accept()
    try:
        while True:
            # Revalidation à chaque tick : une session révoquée coupe le flux immédiatement.
            if not await asyncio.to_thread(_session_ok, token):
                await ws.close(code=4401)
                return
            await ws.send_json({"m": metrics.latest(), "unread": await asyncio.to_thread(_unread)})
            await asyncio.sleep(config.SAMPLE_INTERVAL)
    except Exception:
        pass
