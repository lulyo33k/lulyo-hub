"""Outils réseau (ping, traceroute, DNS, ports) et découverte des appareils du LAN."""
import ipaddress
import os
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psutil

from ..database import db_ctx
from . import notify

IS_WIN = os.name == "nt"
HOST_RE = re.compile(r"^(?!-)[A-Za-z0-9.-]{1,253}$")
COMMON_PORTS = [21, 22, 23, 25, 53, 80, 110, 139, 143, 443, 445, 993, 995, 1883, 3000, 3306, 5432, 5900, 8000, 8080, 8443, 9000]
_stop = threading.Event()


def valid_host(host: str) -> str:
    host = host.strip()
    if not HOST_RE.match(host):
        raise ValueError("Hôte invalide")
    return host


def run(cmd: list[str], timeout: int) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        return (r.stdout + r.stderr).strip()
    except FileNotFoundError:
        return f"Commande introuvable : {cmd[0]}"
    except subprocess.TimeoutExpired:
        return "Délai dépassé"


def ping(host: str, count: int = 4) -> str:
    host = valid_host(host)
    return run(["ping", "-n", str(count), "-w", "2000", host] if IS_WIN else ["ping", "-c", str(count), "-W", "2", host], 30)


def traceroute(host: str) -> str:
    host = valid_host(host)
    if IS_WIN:
        return run(["tracert", "-d", "-h", "20", "-w", "1500", host], 90)
    return run(["traceroute", "-n", "-m", "20", "-w", "2", host], 90)


def dns(host: str) -> dict:
    host = valid_host(host)
    out = {"host": host, "addresses": [], "reverse": None, "error": None}
    try:
        out["addresses"] = sorted({a[4][0] for a in socket.getaddrinfo(host, None)})
        try:
            out["reverse"] = socket.gethostbyaddr(out["addresses"][0])[0]
        except Exception:
            pass
    except socket.gaierror as e:
        out["error"] = str(e)
    return out


def resolvers() -> list[str]:
    try:
        return [l.split()[1] for l in open("/etc/resolv.conf") if l.startswith("nameserver")]
    except Exception:
        return []


def tcp_check(host: str, port: int, timeout: float = 2.0) -> dict:
    host = valid_host(host)
    t = time.time()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"ok": True, "ms": round((time.time() - t) * 1000)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def portscan(host: str, ports: list[int]) -> list[int]:
    host = valid_host(host)
    ip = socket.gethostbyname(host)

    def probe(p):
        try:
            with socket.create_connection((ip, p), timeout=0.6):
                return p
        except Exception:
            return None
    with ThreadPoolExecutor(32) as ex:
        return sorted(p for p in ex.map(probe, ports) if p)


# ---------- découverte du LAN ----------
def local_networks() -> list[ipaddress.IPv4Network]:
    nets = []
    for addrs in psutil.net_if_addrs().values():
        for a in addrs:
            if a.family == socket.AF_INET and a.netmask and not a.address.startswith(("127.", "169.254.")):
                ip = ipaddress.ip_address(a.address)
                if ip.is_private:
                    net = ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False)
                    if net.prefixlen < 24:   # on ne balaie jamais plus grand qu'un /24
                        net = ipaddress.ip_network(f"{a.address}/24", strict=False)
                    nets.append(net)
    return nets


def _ping_once(ip: str) -> None:
    cmd = ["ping", "-n", "1", "-w", "500", ip] if IS_WIN else ["ping", "-c", "1", "-W", "1", ip]
    subprocess.run(cmd, capture_output=True, timeout=5)


def sweep() -> None:
    with ThreadPoolExecutor(48) as ex:
        for net in local_networks():
            list(ex.map(lambda h: _safe(_ping_once, str(h)), net.hosts()))


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception:
        pass


def read_neighbors() -> dict[str, str]:
    """mac -> ip depuis la table ARP du système."""
    found = {}
    if IS_WIN:
        for line in run(["arp", "-a"], 15).splitlines():
            m = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-f]{2}(?:-[0-9a-f]{2}){5})\s+dynamic", line, re.I)
            if m:
                found[m.group(2).replace("-", ":").lower()] = m.group(1)
    else:
        for line in run(["ip", "neigh", "show"], 15).splitlines():
            m = re.match(r"(\d+\.\d+\.\d+\.\d+) .*lladdr ([0-9a-f:]{17}) (\w+)", line, re.I)
            if m and m.group(3) not in ("FAILED", "INCOMPLETE"):
                found[m.group(2).lower()] = m.group(1)
    return found


def scan_once(do_sweep: bool = True) -> int:
    if do_sweep:
        sweep()
    seen = read_neighbors()
    now = int(time.time())
    with db_ctx() as db:
        first_run = db.execute("SELECT COUNT(*) FROM net_devices").fetchone()[0] == 0
        for mac, ip in seen.items():
            row = db.execute("SELECT * FROM net_devices WHERE mac = ?", (mac,)).fetchone()
            if row:
                db.execute("UPDATE net_devices SET ip = ?, last_seen = ?, online = 1 WHERE mac = ?", (ip, now, mac))
            else:
                db.execute("INSERT INTO net_devices (mac, ip, known, first_seen, last_seen) VALUES (?,?,?,?,?)",
                           (mac, ip, 1 if first_run else 0, now, now))
                if not first_run:
                    notify.notify("network", f"Appareil inconnu sur le réseau : {ip}", f"MAC {mac}", "warn", f"netdev:{mac}", 86400)
        db.execute("UPDATE net_devices SET online = 0 WHERE last_seen < ?", (now - 600,))
    return len(seen)


def _loop() -> None:
    while not _stop.wait(300):
        try:
            scan_once()
        except Exception:
            pass


def start() -> None:
    threading.Thread(target=lambda: (_safe(scan_once, False), _loop()), name="lulyo-netscan", daemon=True).start()


def stop() -> None:
    _stop.set()
