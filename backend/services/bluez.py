"""Bluetooth (BlueZ via bluetoothctl) et sortie audio (PipeWire via wpctl). Linux uniquement."""
import os
import re
import shutil
import subprocess

MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", re.I)


def available() -> bool:
    return os.name == "posix" and shutil.which("bluetoothctl") is not None


def audio_available() -> bool:
    return os.name == "posix" and shutil.which("wpctl") is not None


def _run(cmd: list[str], timeout: int = 15) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        return "timeout"


def check_mac(mac: str) -> str:
    if not MAC_RE.match(mac):
        raise ValueError("Adresse Bluetooth invalide")
    return mac.upper()


def _parse_devices(out: str) -> list[dict]:
    return [{"mac": m.group(1), "name": m.group(2)} for m in re.finditer(r"Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (.+)", out)]


def info(mac: str) -> dict:
    out = _run(["bluetoothctl", "info", mac])
    g = lambda k: (re.search(rf"{k}: (.+)", out) or [None, None])[1]
    return {"paired": g("Paired") == "yes", "connected": g("Connected") == "yes", "trusted": g("Trusted") == "yes",
            "icon": g("Icon"), "battery": (re.search(r"Battery Percentage: 0x[0-9a-f]+ \((\d+)\)", out) or [None, None])[1]}


def devices() -> list[dict]:
    out = _parse_devices(_run(["bluetoothctl", "devices"]))
    paired = {d["mac"] for d in _parse_devices(_run(["bluetoothctl", "devices", "Paired"]))}
    return [{**d, **info(d["mac"]), "paired": d["mac"] in paired} for d in out]


def scan(seconds: int = 8) -> list[dict]:
    _run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 5)
    return devices()


def action(verb: str, mac: str) -> str:
    mac = check_mac(mac)
    if verb == "pair":
        out = _run(["bluetoothctl", "pair", mac], 40)
        _run(["bluetoothctl", "trust", mac])
        return out
    if verb in ("connect", "disconnect", "remove", "trust"):
        return _run(["bluetoothctl", verb, mac], 30)
    raise ValueError("Action inconnue")


def power(on: bool) -> str:
    return _run(["bluetoothctl", "power", "on" if on else "off"])


def powered() -> bool:
    return "Powered: yes" in _run(["bluetoothctl", "show"])


# ---------- audio ----------
def sinks() -> list[dict]:
    out = _run(["wpctl", "status"])
    sec = re.search(r"Sinks:(.*?)(?:\n\s*\S+:|\n\n|\Z)", out, re.S)
    res = []
    for line in (sec.group(1) if sec else "").splitlines():
        m = re.search(r"(\*)?\s*(\d+)\.\s+(.+?)\s+\[vol: ([\d.]+)( MUTED)?\]", line)
        if m:
            res.append({"id": int(m.group(2)), "name": m.group(3).strip(), "default": bool(m.group(1)),
                        "volume": round(float(m.group(4)) * 100), "muted": bool(m.group(5))})
    return res


def set_default_sink(sink_id: int) -> str:
    return _run(["wpctl", "set-default", str(int(sink_id))])


def set_volume(percent: int) -> str:
    return _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{max(0, min(percent, 100)) / 100:.2f}"])
