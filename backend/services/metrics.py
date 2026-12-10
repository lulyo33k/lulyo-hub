"""Échantillonneur système : mesures temps réel, historique (RAM + SQLite) et alertes."""
import collections
import os
import platform
import socket
import threading
import time
from pathlib import Path

import psutil

from .. import config
from ..database import db_ctx
from . import notify, systemd

_ring: collections.deque = collections.deque(maxlen=config.RING_SIZE)
_lock = threading.Lock()
_latest: dict = {}
_stop = threading.Event()
_thread: threading.Thread | None = None
_procs: dict[int, psutil.Process] = {}


# ---------- lectures ponctuelles ----------

def read_temperature() -> float | None:
    try:
        temps = psutil.sensors_temperatures()
        for name in ("cpu_thermal", "cpu-thermal", "coretemp", "k10temp"):
            if temps.get(name):
                return round(temps[name][0].current, 1)
    except Exception:
        pass
    try:  # Raspberry Pi OS
        return round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1)
    except Exception:
        return None


def read_disks() -> list[dict]:
    disks, seen = [], set()
    for p in psutil.disk_partitions(all=False):
        if p.mountpoint in seen or p.fstype in ("squashfs", "tmpfs", "devtmpfs", "") or "cdrom" in p.opts:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except Exception:
            continue
        seen.add(p.mountpoint)
        kind = "microSD" if "mmcblk" in p.device else "Disque"
        disks.append({"mount": p.mountpoint, "device": p.device, "kind": kind, "fstype": p.fstype,
                      "total": u.total, "used": u.used, "percent": u.percent})
    return disks


# ---------- alertes ----------

_active: set[str] = set()
_svc_state: dict[str, str] = {}
_last_svc_check = 0.0


def _edge(key: str, condition: bool) -> bool:
    """Vrai uniquement au passage faux -> vrai."""
    if condition:
        if key in _active:
            return False
        _active.add(key)
        return True
    _active.discard(key)
    return False


def check_alerts(s: dict) -> None:
    global _last_svc_check
    cd = config.ALERT_COOLDOWN
    t = s.get("temp")
    if t is not None:
        if _edge("temp:crit", t >= config.TEMP_CRIT):
            notify.notify("temperature", f"Température critique : {t} °C", "Le Raspberry Pi surchauffe.", "error", "temp:crit", cd)
        elif _edge("temp:warn", config.TEMP_WARN <= t < config.TEMP_CRIT):
            notify.notify("temperature", f"Température élevée : {t} °C", f"Seuil d'alerte : {config.TEMP_WARN:.0f} °C.", "warn", "temp:warn", cd)
    for d in s.get("disks", []):
        m, pc = d["mount"], d["percent"]
        if _edge(f"disk:crit:{m}", pc >= config.DISK_CRIT):
            notify.notify("disk", f"Disque presque plein : {m} ({pc:.0f} %)", "Libère de l'espace rapidement.", "error", f"disk:crit:{m}", cd)
        elif _edge(f"disk:warn:{m}", config.DISK_WARN <= pc < config.DISK_CRIT):
            notify.notify("disk", f"Espace disque faible : {m} ({pc:.0f} %)", f"Seuil d'alerte : {config.DISK_WARN:.0f} %.", "warn", f"disk:warn:{m}", cd)

    if systemd.available() and time.time() - _last_svc_check > 30:
        _last_svc_check = time.time()
        with db_ctx() as db:
            watched = [r["unit"] for r in db.execute("SELECT unit FROM service_prefs WHERE watch = 1")]
        for unit in watched:
            if not systemd.is_allowed(unit):
                continue
            try:
                state = systemd.status(unit)["active"]
            except Exception:
                continue
            prev = _svc_state.get(unit)
            _svc_state[unit] = state
            if state in ("failed", "inactive") and prev not in (None, state) and prev == "active":
                notify.notify("service", f"Service arrêté : {unit}", f"État : {state}", "error", f"svc:{unit}", 300)
            elif state == "active" and prev in ("failed", "inactive"):
                notify.notify("service", f"Service rétabli : {unit}", "", "info")


# ---------- boucle d'échantillonnage ----------

def _loop() -> None:
    psutil.cpu_percent(None)
    last = psutil.net_io_counters()
    last_t = time.time()
    disks, disks_t = read_disks(), time.time()
    minute_acc: list[tuple] = []
    last_flush, last_prune = int(time.time()) // 60, 0.0
    host = socket.gethostname()
    plat = f"{platform.system()} {platform.machine()}"

    while not _stop.wait(config.SAMPLE_INTERVAL if _latest else 0.5):
        now = time.time()
        net = psutil.net_io_counters()
        dt = max(now - last_t, 0.001)
        rx, tx = (net.bytes_recv - last.bytes_recv) / dt, (net.bytes_sent - last.bytes_sent) / dt
        last, last_t = net, now
        if now - disks_t > 30:
            disks, disks_t = read_disks(), now

        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        try:
            load = [round(x, 2) for x in psutil.getloadavg()]
        except Exception:
            load = [0, 0, 0]
        snap = {
            "ts": int(now), "hostname": host, "platform": plat,
            "uptime": int(now - psutil.boot_time()),
            "cpu": {"percent": psutil.cpu_percent(None), "cores": psutil.cpu_percent(None, percpu=True),
                    "count": psutil.cpu_count(), "load": load},
            "ram": {"percent": vm.percent, "used": vm.total - vm.available, "total": vm.total,
                    "available": vm.available, "swap_percent": sw.percent},
            "temp": read_temperature(),
            "net": {"rx": rx, "tx": tx, "rx_total": net.bytes_recv, "tx_total": net.bytes_sent},
            "disks": disks, "processes": len(psutil.pids()),
        }
        point = (snap["ts"], snap["cpu"]["percent"], vm.percent, snap["temp"], rx, tx)
        with _lock:
            _latest.clear()
            _latest.update(snap)
            _ring.append(point)

        minute_acc.append(point)
        minute = int(now) // 60
        if minute != last_flush and minute_acc:
            cols = list(zip(*minute_acc))
            avg = lambda c: (sum(v for v in c if v is not None) / max(1, sum(v is not None for v in c))) if any(v is not None for v in c) else None
            try:
                with db_ctx() as db:
                    db.execute("INSERT OR REPLACE INTO metric_samples VALUES (?,?,?,?,?,?)",
                               (minute * 60, avg(cols[1]), avg(cols[2]), avg(cols[3]), avg(cols[4]), avg(cols[5])))
                    if now - last_prune > 3600:
                        db.execute("DELETE FROM metric_samples WHERE ts < ?",
                                   (int(now) - config.HISTORY_RETENTION_DAYS * 86400,))
                        last_prune = now
            except Exception:
                pass
            minute_acc, last_flush = [], minute
        try:
            check_alerts(snap)
        except Exception:
            pass


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="lulyo-sampler", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()


def latest() -> dict:
    with _lock:
        return dict(_latest)


def history(range_: str) -> list[dict]:
    """Points {ts,cpu,ram,temp,rx,tx}, au plus ~400."""
    if range_ == "1h":
        with _lock:
            rows = list(_ring)
    else:
        span = {"24h": 86400, "7d": 7 * 86400}.get(range_, 86400)
        with db_ctx() as db:
            rows = [tuple(r) for r in db.execute(
                "SELECT ts,cpu,ram,temp,rx,tx FROM metric_samples WHERE ts > ? ORDER BY ts", (int(time.time()) - span,))]
    step = max(1, len(rows) // 400)
    return [dict(zip(("ts", "cpu", "ram", "temp", "rx", "tx"), r)) for r in rows[::step]]


def processes(limit: int = 20) -> list[dict]:
    """Top processus par CPU puis RAM. Le CPU est exprimé en % de la machine entière."""
    ncpu = psutil.cpu_count() or 1
    out, alive = [], set()
    for p in psutil.process_iter(["pid", "name", "username", "memory_info", "status"]):
        pid = p.info["pid"]
        alive.add(pid)
        proc = _procs.setdefault(pid, p)
        try:
            cpu = proc.cpu_percent(None) / ncpu
            mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0)
        except Exception:
            continue
        out.append({"pid": pid, "name": p.info["name"] or "?", "user": p.info["username"] or "",
                    "cpu": round(cpu, 1), "mem": mem, "status": p.info["status"]})
    for pid in list(_procs):
        if pid not in alive:
            _procs.pop(pid, None)
    out.sort(key=lambda x: (x["cpu"], x["mem"]), reverse=True)
    return out[:limit]
