"""WireGuard : clés (X25519), configurations serveur/clients, application et statistiques."""
import base64
import ipaddress
import os
import shutil
import subprocess
import tempfile
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from .. import config
from ..database import get_setting, set_setting

IFACE = config.WG_INTERFACE
SYSTEM_CONF = f"/etc/wireguard/{IFACE}.conf"


def available() -> bool:
    return shutil.which("wg") is not None and os.name == "posix"


def genkey() -> tuple[str, str]:
    priv = X25519PrivateKey.generate()
    raw = priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode(), base64.b64encode(pub).decode()


def genpsk() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def server_settings(db) -> dict | None:
    priv = get_setting(db, "wg_server_private")
    if not priv:
        return None
    return {"private": priv, "public": get_setting(db, "wg_server_public"),
            "endpoint": get_setting(db, "wg_endpoint", ""), "port": int(get_setting(db, "wg_port", "51820")),
            "subnet": get_setting(db, "wg_subnet", "10.8.0.0/24"), "dns": get_setting(db, "wg_dns", "1.1.1.1"),
            "wan": get_setting(db, "wg_wan", "eth0")}


def init_server(db, endpoint: str, port: int, subnet: str, dns: str, wan: str) -> None:
    ipaddress.ip_network(subnet)
    if not get_setting(db, "wg_server_private"):
        priv, pub = genkey()
        set_setting(db, "wg_server_private", priv)
        set_setting(db, "wg_server_public", pub)
    for k, v in (("wg_endpoint", endpoint), ("wg_port", str(port)), ("wg_subnet", subnet), ("wg_dns", dns), ("wg_wan", wan)):
        set_setting(db, k, v)


def next_address(db, subnet: str) -> str:
    net = ipaddress.ip_network(subnet)
    used = {r["address"] for r in db.execute("SELECT address FROM vpn_clients")}
    hosts = net.hosts()
    next(hosts)  # .1 = serveur
    for h in hosts:
        if str(h) not in used:
            return str(h)
    raise ValueError("Plus d'adresse disponible dans le sous-réseau")


def client_config(srv: dict, c) -> str:
    return (f"[Interface]\nPrivateKey = {c['private_key']}\nAddress = {c['address']}/32\nDNS = {srv['dns']}\n\n"
            f"[Peer]\nPublicKey = {srv['public']}\nPresharedKey = {c['preshared_key']}\n"
            f"Endpoint = {srv['endpoint']}:{srv['port']}\nAllowedIPs = 0.0.0.0/0, ::/0\nPersistentKeepalive = 25\n")


def server_config(srv: dict, clients) -> str:
    net = ipaddress.ip_network(srv["subnet"])
    gw = next(net.hosts())
    text = (f"[Interface]\nAddress = {gw}/{net.prefixlen}\nListenPort = {srv['port']}\nPrivateKey = {srv['private']}\n"
            f"PostUp = iptables -A FORWARD -i %i -j ACCEPT; iptables -t nat -A POSTROUTING -o {srv['wan']} -j MASQUERADE\n"
            f"PostDown = iptables -D FORWARD -i %i -j ACCEPT; iptables -t nat -D POSTROUTING -o {srv['wan']} -j MASQUERADE\n")
    for c in clients:
        if not c["revoked"]:
            text += (f"\n# {c['name']}\n[Peer]\nPublicKey = {c['public_key']}\nPresharedKey = {c['preshared_key']}\n"
                     f"AllowedIPs = {c['address']}/32\n")
    return text


def _sudo(cmd: list[str]) -> list[str]:
    return cmd if os.geteuid() == 0 else ["sudo", "-n", *cmd]


def apply(db) -> str:
    """Écrit la configuration puis l'applique à chaud si possible. Renvoie un message d'état."""
    srv = server_settings(db)
    if not srv:
        return "Serveur VPN non initialisé"
    conf = server_config(srv, db.execute("SELECT * FROM vpn_clients").fetchall())
    path = config.WG_CONF_DIR / f"{IFACE}.conf"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(conf)
    if not available():
        return f"Configuration écrite dans {path} (WireGuard n'est pas installé sur cette machine)"
    r = subprocess.run(_sudo(["install", "-m", "600", str(path), SYSTEM_CONF]), capture_output=True, text=True)
    if r.returncode:
        return "Écriture de /etc/wireguard impossible : " + r.stderr.strip()
    up = subprocess.run(["ip", "link", "show", IFACE], capture_output=True).returncode == 0
    if up:
        strip = subprocess.run(_sudo(["wg-quick", "strip", IFACE]), capture_output=True, text=True)
        if strip.returncode == 0:
            with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as t:
                t.write(strip.stdout)
            try:
                s = subprocess.run(_sudo(["wg", "syncconf", IFACE, t.name]), capture_output=True, text=True)
            finally:
                os.unlink(t.name)
            if s.returncode == 0:
                return "Configuration appliquée à chaud"
    r = subprocess.run(_sudo(["systemctl", "restart", f"wg-quick@{IFACE}"]), capture_output=True, text=True)
    return "Service WireGuard redémarré" if r.returncode == 0 else "Échec : " + r.stderr.strip()


def peer_stats() -> dict[str, dict]:
    if not available():
        return {}
    r = subprocess.run(_sudo(["wg", "show", IFACE, "dump"]), capture_output=True, text=True)
    out = {}
    for line in r.stdout.splitlines()[1:]:
        p = line.split("\t")
        if len(p) >= 7:
            hs = int(p[4])
            out[p[0]] = {"endpoint": p[2] if p[2] != "(none)" else None, "handshake": hs or None,
                         "rx": int(p[5]), "tx": int(p[6]), "connected": hs > 0 and time.time() - hs < 180}
    return out
