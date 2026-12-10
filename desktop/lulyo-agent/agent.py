"""Lulyo Agent : connecte un PC Windows au Hub (PC Storage, transferts, synchronisation, Remote Control).

Usage :
  python agent.py pair --hub http://IP:8000 --code ABCD1234 --name "Mon PC"
  python agent.py add-root Documents "C:\\Users\\moi\\Documents"
  python agent.py config --screen on --remote on        (désactivés par défaut)
  python agent.py run

Principe de sécurité : le PC n'expose QUE les dossiers ajoutés avec add-root, et la vue de
l'écran / le contrôle à distance restent désactivés tant que tu ne les actives pas ici.
"""
import argparse
import asyncio
import base64
import io
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

CONF_DIR = Path(os.getenv("APPDATA") or Path.home() / ".config") / "LulyoAgent"
CONF = CONF_DIR / "config.json"
VERSION = "0.9.0"
MAX_READ = 2 * 1024 * 1024


def load() -> dict:
    return json.loads(CONF.read_text("utf-8")) if CONF.exists() else {}


def save(c: dict) -> None:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    CONF.write_text(json.dumps(c, indent=2), "utf-8")
    try:
        os.chmod(CONF, 0o600)
    except OSError:
        pass


# ---------- accès fichiers (limité aux racines autorisées) ----------
def resolve(conf: dict, path: str) -> tuple[Path, Path]:
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    roots = {r["name"]: Path(r["path"]).resolve() for r in conf.get("roots", [])}
    if not parts or parts[0] not in roots:
        raise PermissionError("Dossier non autorisé")
    base = roots[parts[0]]
    target = base.joinpath(*parts[1:]).resolve()
    if target != base and base not in target.parents:
        raise PermissionError("Chemin hors du dossier autorisé")
    return target, base


def op_list(conf, a):
    path = a.get("path", "")
    if not path.strip("/\\"):
        return {"items": [{"name": r["name"], "type": "dir", "size": 0, "mtime": 0} for r in conf.get("roots", [])]}
    p, _ = resolve(conf, path)
    items = []
    for c in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
        try:
            st = c.stat()
            items.append({"name": c.name, "type": "dir" if c.is_dir() else "file", "size": 0 if c.is_dir() else st.st_size, "mtime": int(st.st_mtime)})
        except OSError:
            continue
    return {"items": items[:5000]}


def op_stat(conf, a):
    p, _ = resolve(conf, a["path"])
    st = p.stat()
    return {"type": "dir" if p.is_dir() else "file", "size": st.st_size, "mtime": int(st.st_mtime)}


def op_read(conf, a):
    p, _ = resolve(conf, a["path"])
    length = min(int(a.get("length", MAX_READ)), MAX_READ)
    with open(p, "rb") as f:
        f.seek(int(a.get("offset", 0)))
        data = f.read(length)
        eof = f.tell() >= p.stat().st_size
    return {"data": base64.b64encode(data).decode(), "eof": eof}


def op_write(conf, a):
    p, _ = resolve(conf, a["path"])
    part = p.with_name(p.name + ".lulyo-part")
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(part, "r+b" if int(a["offset"]) and part.exists() else "wb") as f:
        f.seek(int(a["offset"]))
        f.write(base64.b64decode(a["data"]))
    if a.get("final"):
        part.replace(p)
    return {}


def op_walk(conf, a):
    base, _ = resolve(conf, a["path"])
    files, limit = [], 5000
    for p in base.rglob("*"):
        try:
            if p.is_file() and not p.name.endswith(".lulyo-part"):
                st = p.stat()
                files.append({"p": p.relative_to(base).as_posix(), "size": st.st_size, "mtime": int(st.st_mtime)})
                if len(files) >= limit:
                    return {"files": files, "truncated": True}
        except OSError:
            continue
    return {"files": files, "truncated": False}


OPS = {"list": op_list, "stat": op_stat, "read": op_read, "write": op_write, "walk": op_walk}


# ---------- écran & entrées (Windows) ----------
class Screen:
    def __init__(self):
        self.task = None

    def monitors(self):
        try:
            import mss
            with mss.mss() as s:
                return [{"w": m["width"], "h": m["height"]} for m in s.monitors[1:]]
        except Exception:
            return []

    async def stream(self, ws, fps, quality, scale, monitor):
        import mss
        from PIL import Image
        fps, quality, scale = max(1, min(fps, 15)), max(20, min(quality, 85)), max(0.2, min(scale, 1.0))
        loop = asyncio.get_running_loop()

        def grab(sct):
            m = sct.monitors[min(max(monitor, 1), len(sct.monitors) - 1)]
            img = sct.grab(m)
            im = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
            if scale < 1:
                im = im.resize((int(im.width * scale), int(im.height * scale)))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=quality)
            return buf.getvalue()
        with mss.mss() as sct:
            while True:
                t = time.time()
                await ws.send(await loop.run_in_executor(None, grab, sct))
                await asyncio.sleep(max(0, 1 / fps - (time.time() - t)))

    def stop(self):
        if self.task:
            self.task.cancel()
            self.task = None


VK = {"enter": 0x0D, "esc": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "space": 0x20, "left": 0x25, "up": 0x26,
      "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "ctrl": 0x11, "alt": 0x12,
      "shift": 0x10, "win": 0x5B, "playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "volup": 0xAF, "voldown": 0xAE, "mute": 0xAD,
      **{f"f{i}": 0x6F + i for i in range(1, 13)}}


def inject(ev: dict) -> None:
    import ctypes
    u = ctypes.windll.user32
    k = ev.get("k")
    if k == "move":
        w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        u.SetCursorPos(int(max(0, min(1, ev["x"])) * (w - 1)), int(max(0, min(1, ev["y"])) * (h - 1)))
    elif k in ("down", "up", "click"):
        b = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}[ev.get("b", "left")]
        if k in ("down", "click"):
            u.mouse_event(b[0], 0, 0, 0, 0)
        if k in ("up", "click"):
            u.mouse_event(b[1], 0, 0, 0, 0)
    elif k == "scroll":
        u.mouse_event(0x800, 0, 0, int(max(-20, min(20, ev.get("dy", 0))) * 120), 0)
    elif k == "key":
        vk = VK.get(str(ev["key"]).lower()) or (ord(str(ev["key"]).upper()) if len(str(ev["key"])) == 1 else None)
        if vk:
            u.keybd_event(vk, 0, 0, 0)
            u.keybd_event(vk, 0, 2, 0)
    elif k == "hotkey":
        vks = [VK.get(x.lower()) or ord(x.upper()) for x in ev["keys"][:4]]
        for v in vks:
            u.keybd_event(v, 0, 0, 0)
        for v in reversed(vks):
            u.keybd_event(v, 0, 2, 0)
    elif k == "text":
        for ch in str(ev["text"])[:200]:
            u.keybd_event(0, ord(ch), 0x4, 0)
            u.keybd_event(0, ord(ch), 0x6, 0)


# ---------- boucle principale ----------
async def run(conf: dict):
    import websockets
    url = conf["hub"].replace("http", "ws", 1).rstrip("/") + "/api/agent/ws"
    screen, backoff = Screen(), 1
    while True:
        try:
            async with websockets.connect(url, additional_headers={"Authorization": "Bearer " + conf["token"]},
                                          max_size=8 * 1024 * 1024, ping_interval=20) as ws:
                backoff = 1
                conf = load()
                await ws.send(json.dumps({"t": "hello", "caps": {
                    "remote": bool(conf.get("remote")), "screen": bool(conf.get("screen")), "virtual_display": False,
                    "monitors": screen.monitors() if conf.get("screen") else [], "roots": [r["name"] for r in conf.get("roots", [])],
                    "version": VERSION}}))
                print("Connecté au Hub.", flush=True)
                async for raw in ws:
                    m = json.loads(raw)
                    t = m.get("t")
                    if t == "rpc":
                        try:
                            data = await asyncio.to_thread(OPS[m["op"]], load(), m.get("args", {}))
                            await ws.send(json.dumps({"t": "res", "id": m["id"], "ok": True, "data": data}))
                        except Exception as e:
                            await ws.send(json.dumps({"t": "res", "id": m["id"], "ok": False, "error": f"{type(e).__name__}: {e}"}))
                    elif t == "stream":
                        screen.stop()
                        if m.get("on") and load().get("screen"):
                            screen.task = asyncio.create_task(screen.stream(
                                ws, int(m.get("fps", 8)), int(m.get("quality", 50)), float(m.get("scale", 0.6)), int(m.get("monitor", 1))))
                    elif t == "input" and load().get("remote"):
                        try:
                            await asyncio.to_thread(inject, m.get("e", {}))
                        except Exception as e:
                            print("entrée ignorée :", e, flush=True)
                    elif t == "lock" and load().get("remote") and sys.platform == "win32":
                        import ctypes
                        ctypes.windll.user32.LockWorkStation()
                screen.stop()
        except Exception as e:
            screen.stop()
            print(f"Déconnecté ({type(e).__name__}) — nouvelle tentative dans {backoff}s", flush=True)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 30)


def main():
    ap = argparse.ArgumentParser(prog="lulyo-agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pair"); p.add_argument("--hub", required=True); p.add_argument("--code", required=True); p.add_argument("--name", default=os.getenv("COMPUTERNAME", "PC"))
    r = sub.add_parser("add-root"); r.add_argument("name"); r.add_argument("path")
    c = sub.add_parser("config"); c.add_argument("--screen", choices=["on", "off"]); c.add_argument("--remote", choices=["on", "off"])
    sub.add_parser("run"); sub.add_parser("status")
    a = ap.parse_args()
    conf = load()
    if a.cmd == "pair":
        body = json.dumps({"code": a.code.upper(), "name": a.name, "platform": sys.platform}).encode()
        req = urllib.request.Request(a.hub.rstrip("/") + "/api/agent/pair", body, {"Content-Type": "application/json"})
        res = json.load(urllib.request.urlopen(req, timeout=15))
        conf.update(hub=a.hub.rstrip("/"), token=res["token"], device_id=res["device_id"])
        conf.setdefault("roots", []); conf.setdefault("screen", False); conf.setdefault("remote", False)
        save(conf)
        print(f"Appairé (appareil #{res['device_id']}). Ajoute un dossier : add-root NOM CHEMIN")
    elif a.cmd == "add-root":
        path = Path(a.path).resolve()
        if not path.is_dir():
            sys.exit("Dossier introuvable")
        conf["roots"] = [x for x in conf.get("roots", []) if x["name"] != a.name] + [{"name": a.name, "path": str(path)}]
        save(conf); print(f"« {a.name} » → {path} est maintenant accessible depuis le Hub.")
    elif a.cmd == "config":
        if a.screen: conf["screen"] = a.screen == "on"
        if a.remote: conf["remote"] = a.remote == "on"
        save(conf); print("Écran :", conf.get("screen"), "| Contrôle :", conf.get("remote"))
    elif a.cmd == "status":
        print(json.dumps({k: v for k, v in conf.items() if k != "token"}, indent=2))
    else:
        if not conf.get("token"):
            sys.exit("Pas appairé : lance d'abord « pair »")
        asyncio.run(run(conf))


if __name__ == "__main__":
    main()
