"""Point d'entrée : python -m backend.main"""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .api import (agents, applications, bluetooth, cloud, modules, music, network, notifications,
                  services, system, terminal, users, vpn)
from .auth import router as auth_router
from .database import init_db
from .services import appmgr, library, metrics, netscan


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    metrics.start()
    netscan.start()
    appmgr.boot()
    library.start_scan()
    sync_task = asyncio.create_task(agents.sync_loop())
    yield
    sync_task.cancel()
    appmgr.shutdown()
    netscan.stop()
    metrics.stop()


app = FastAPI(title="Lulyo Hub", version=config.VERSION, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)

for r in (auth_router.router, modules.router, system.router, services.router, notifications.router,
          users.router, cloud.router, cloud.public, agents.router, applications.router, network.router,
          terminal.router, vpn.router, bluetooth.router, music.router):
    app.include_router(r)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers.setdefault("Content-Security-Policy", (
        "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self' ws: wss:; frame-ancestors 'none'"))
    return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(config.FRONTEND_DIR / "index.html")


app.mount("/", StaticFiles(directory=config.FRONTEND_DIR), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host=config.HOST, port=config.PORT)
