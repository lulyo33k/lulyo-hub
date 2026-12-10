"""Application Manager : projets Python/Node en processus isolés, jamais via un shell."""
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import psutil

from .. import config
from ..database import db_ctx
from . import notify

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
IS_WIN = os.name == "nt"
HIDDEN = {".venv", "node_modules", ".lulyo", "__pycache__", ".git"}
MAX_LOG = 2 * 1024 * 1024

_procs: dict[str, subprocess.Popen] = {}
_manual_stop: set[str] = set()
_restarts: dict[str, list[float]] = {}
_jobs: dict[str, str] = {}      # name -> "install" en cours
_lock = threading.Lock()
_stop = threading.Event()


class AppError(Exception):
    pass


def app_dir(name: str) -> Path:
    if not NAME_RE.match(name):
        raise AppError("Nom invalide (a-z, 0-9, - et _, 2 à 41 caractères)")
    return config.APPS_DIR / name


def log_path(name: str) -> Path:
    p = app_dir(name) / ".lulyo"
    p.mkdir(exist_ok=True)
    return p / "app.log"


def safe_path(name: str, rel: str) -> Path:
    base = app_dir(name).resolve()
    target = (base / rel.lstrip("/\\")).resolve()
    if target != base and base not in target.parents:
        raise AppError("Chemin invalide")
    if any(part in (".lulyo",) for part in target.relative_to(base).parts):
        raise AppError("Chemin réservé")
    return target


def _write_log(name: str, text: str) -> None:
    lp = log_path(name)
    if lp.exists() and lp.stat().st_size > MAX_LOG:
        lp.replace(lp.with_suffix(".log.old"))
    with open(lp, "a", encoding="utf-8", errors="replace") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def venv_python(name: str) -> Path:
    d = app_dir(name) / ".venv"
    return d / ("Scripts/python.exe" if IS_WIN else "bin/python")


def build_command(name: str, runtime: str, entry: str) -> list[str]:
    if runtime == "node":
        if entry.startswith("npm:"):
            npm = shutil.which("npm")
            if not npm:
                raise AppError("npm introuvable sur ce serveur")
            return [npm, "run", entry[4:] or "start"]
        node = shutil.which("node")
        if not node:
            raise AppError("Node.js introuvable sur ce serveur")
        args = shlex.split(entry, posix=not IS_WIN)
        safe_path(name, args[0])
        return [node, *args]
    py = venv_python(name)
    if not py.exists():
        raise AppError("Environnement virtuel absent : lance « Installer »")
    args = shlex.split(entry, posix=not IS_WIN)
    safe_path(name, args[0])
    return [str(py), "-u", *args]


def _env(app_id: int) -> dict:
    keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "COMSPEC", "PATHEXT")
    env = {k: v for k, v in os.environ.items() if k in keep}   # jamais les secrets du Hub
    with db_ctx() as db:
        env.update({r["key"]: r["value"] for r in db.execute("SELECT key, value FROM app_env WHERE app_id = ?", (app_id,))})
    return env


def is_running(name: str) -> bool:
    p = _procs.get(name)
    return p is not None and p.poll() is None


def start(row) -> None:
    name = row["name"]
    with _lock:
        if is_running(name):
            raise AppError("Déjà démarrée")
        cmd = build_command(name, row["runtime"], row["entry"])
        _manual_stop.discard(name)
        _write_log(name, f"--- démarrage {time.strftime('%Y-%m-%d %H:%M:%S')} : {' '.join(cmd)}")
        logf = open(log_path(name), "a", buffering=1, encoding="utf-8", errors="replace")
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WIN else {"start_new_session": True}
        p = subprocess.Popen(cmd, cwd=app_dir(name), env=_env(row["id"]), stdin=subprocess.DEVNULL,
                             stdout=logf, stderr=subprocess.STDOUT, **kwargs)
        _procs[name] = p
        try:
            psutil.Process(p.pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if IS_WIN else 10)
        except Exception:
            pass


def stop(name: str, timeout: float = 8) -> None:
    _manual_stop.add(name)
    p = _procs.get(name)
    if not p or p.poll() is not None:
        return
    try:
        tree = psutil.Process(p.pid).children(recursive=True)
    except psutil.Error:
        tree = []
    p.terminate()
    try:
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        for c in tree:
            try:
                c.kill()
            except psutil.Error:
                pass
        p.kill()
    for c in tree:
        try:
            c.terminate()
        except psutil.Error:
            pass
    _write_log(name, "--- arrêté")


def stats(name: str) -> dict:
    p = _procs.get(name)
    if not p or p.poll() is not None:
        return {"running": False, "installing": name in _jobs}
    try:
        root = psutil.Process(p.pid)
        procs = [root, *root.children(recursive=True)]
        rss = sum(x.memory_info().rss for x in procs)
        cpu = sum(x.cpu_percent(None) for x in procs) / (psutil.cpu_count() or 1)
        return {"running": True, "pid": p.pid, "rss": rss, "cpu": round(cpu, 1),
                "uptime": int(time.time() - root.create_time()), "installing": name in _jobs}
    except psutil.Error:
        return {"running": False, "installing": name in _jobs}


def create_project(name: str, runtime: str) -> str:
    d = app_dir(name)
    if d.exists():
        raise AppError("Ce projet existe déjà")
    d.mkdir(parents=True)
    (d / ".lulyo").mkdir()
    if runtime == "python":
        (d / "main.py").write_text('import time\n\nprint("Hello depuis Lulyo Hub", flush=True)\nwhile True:\n    time.sleep(30)\n')
        (d / "requirements.txt").write_text("")
        return "main.py"
    (d / "index.js").write_text('const http = require("http");\nconst port = process.env.PORT || 3000;\n'
                                'http.createServer((req, res) => res.end("Hello depuis Lulyo Hub")).listen(port, () => console.log("écoute sur", port));\n')
    (d / "package.json").write_text('{\n  "name": "%s",\n  "version": "1.0.0",\n  "main": "index.js",\n  "scripts": {"start": "node index.js"}\n}\n' % name)
    return "index.js"


def install(row) -> None:
    """Crée le venv / installe les dépendances en arrière-plan ; la sortie va dans les logs."""
    name, runtime = row["name"], row["runtime"]
    if name in _jobs:
        raise AppError("Installation déjà en cours")
    _jobs[name] = "install"

    def run():
        try:
            d = app_dir(name)
            if runtime == "python":
                if not venv_python(name).exists():
                    _write_log(name, "--- création du venv")
                    subprocess.run([sys.executable, "-m", "venv", str(d / ".venv")], check=True, capture_output=True, timeout=300)
                req = d / "requirements.txt"
                if req.exists() and req.read_text().strip():
                    cmd = [str(venv_python(name)), "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt"]
                else:
                    cmd = None
            else:
                cmd = [shutil.which("npm") or "npm", "install", "--no-audit", "--no-fund"] if (d / "package.json").exists() else None
            if cmd:
                _write_log(name, "--- installation : " + " ".join(cmd))
                r = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=1800, env=_env(row["id"]))
                _write_log(name, (r.stdout + r.stderr)[-6000:])
                _write_log(name, "--- installation " + ("terminée" if r.returncode == 0 else f"ÉCHEC (code {r.returncode})"))
            else:
                _write_log(name, "--- rien à installer")
        except Exception as e:
            _write_log(name, f"--- installation impossible : {e}")
        finally:
            _jobs.pop(name, None)
    threading.Thread(target=run, daemon=True).start()


def import_zip(name: str, zip_path: Path) -> None:
    d = app_dir(name)
    if d.exists():
        raise AppError("Ce projet existe déjà")
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if len(infos) > 20000 or sum(i.file_size for i in infos) > 500 * 1024**2:
            raise AppError("Archive trop volumineuse")
        d.mkdir(parents=True)
        base = d.resolve()
        for i in infos:
            t = (base / i.filename).resolve()
            if t != base and base not in t.parents:   # zip-slip
                shutil.rmtree(d, ignore_errors=True)
                raise AppError("Archive invalide")
        z.extractall(d)
    entries = [p for p in d.iterdir() if p.name != ".lulyo"]
    if len(entries) == 1 and entries[0].is_dir():       # archive avec un dossier racine unique
        sub = entries[0]
        for c in sub.iterdir():
            shutil.move(str(c), str(d / c.name))
        sub.rmdir()
    (d / ".lulyo").mkdir(exist_ok=True)


def backup(name: str) -> Path:
    out_dir = config.BACKUPS_DIR / "apps"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    d = app_dir(name)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in d.rglob("*"):
            if p.is_file() and not (HIDDEN & set(p.relative_to(d).parts)):
                z.write(p, p.relative_to(d))
    return out


def delete_project(name: str) -> None:
    stop(name)
    shutil.rmtree(app_dir(name), ignore_errors=True)
    _procs.pop(name, None)


def read_logs(name: str, offset: int) -> tuple[str, int]:
    lp = log_path(name)
    if not lp.exists():
        return "", 0
    size = lp.stat().st_size
    if offset < 0 or offset > size:
        offset = max(0, size - 65536)
    with open(lp, "rb") as f:
        f.seek(offset)
        data = f.read(262144)
    return data.decode("utf-8", errors="replace"), offset + len(data)


def list_dir(name: str, rel: str) -> list[dict]:
    p = safe_path(name, rel)
    if not p.is_dir():
        raise AppError("Dossier introuvable")
    items = [{"name": c.name, "type": "dir" if c.is_dir() else "file", "size": 0 if c.is_dir() else c.stat().st_size}
             for c in p.iterdir() if c.name not in HIDDEN]
    return sorted(items, key=lambda e: (e["type"] != "dir", e["name"].lower()))


# ---------- supervision ----------
def _supervise() -> None:
    while not _stop.wait(2):
        try:
            with db_ctx() as db:
                rows = {r["name"]: dict(r) for r in db.execute("SELECT * FROM apps")}
            for name, row in rows.items():
                p = _procs.get(name)
                if p is None:
                    continue
                if p.poll() is None:
                    s = stats(name)
                    if s.get("running") and s["rss"] > row["mem_limit_mb"] * 1024 * 1024:
                        _write_log(name, f"--- limite mémoire dépassée ({s['rss'] // 1048576} Mo > {row['mem_limit_mb']} Mo) : arrêt")
                        notify.notify("app", f"Application arrêtée : {name}", "Limite mémoire dépassée.", "warn", f"appmem:{name}", 600)
                        stop(name)
                    continue
                if name in _manual_stop or not row["autorestart"]:
                    continue
                recent = [t for t in _restarts.get(name, []) if time.time() - t < 60]
                if len(recent) >= 5:
                    _manual_stop.add(name)
                    _write_log(name, "--- trop de redémarrages : abandon")
                    notify.notify("app", f"Application en échec : {name}", "5 redémarrages en 1 minute.", "error", f"appcrash:{name}", 600)
                    continue
                _restarts[name] = recent + [time.time()]
                _write_log(name, f"--- terminé (code {p.returncode}), redémarrage automatique")
                time.sleep(1)
                try:
                    start(row)
                except AppError as e:
                    _write_log(name, f"--- redémarrage impossible : {e}")
        except Exception:
            pass


def boot() -> None:
    with db_ctx() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM apps WHERE autostart = 1")]
    for row in rows:
        try:
            start(row)
        except Exception:
            pass
    threading.Thread(target=_supervise, name="lulyo-apps", daemon=True).start()


def shutdown() -> None:
    _stop.set()
    for name in list(_procs):
        stop(name, timeout=3)
