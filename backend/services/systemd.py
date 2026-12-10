"""Pilotage des services via systemctl (Linux). Liste blanche stricte, jamais de shell."""
import os
import re
import shutil
import subprocess

from .. import config

_UNIT_RE = re.compile(r"^[A-Za-z0-9_.@:-]{1,64}$")
ACTIONS = {"start", "stop", "restart", "enable", "disable"}


def available() -> bool:
    return shutil.which("systemctl") is not None


def is_allowed(unit: str) -> bool:
    return bool(_UNIT_RE.match(unit)) and unit in config.MANAGED_SERVICES


def _run(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _sudo(args: list[str]) -> list[str]:
    return args if os.geteuid() == 0 else ["sudo", "-n", *args]


def status(unit: str) -> dict:
    props = "Description,LoadState,ActiveState,SubState,UnitFileState,MainPID,MemoryCurrent"
    out = _run(["systemctl", "show", unit, f"--property={props}"]).stdout
    d = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    mem = d.get("MemoryCurrent", "")
    return {
        "unit": unit,
        "description": d.get("Description", unit),
        "installed": d.get("LoadState") not in (None, "not-found"),
        "active": d.get("ActiveState", "unknown"),
        "sub": d.get("SubState", ""),
        "enabled": d.get("UnitFileState", "") in ("enabled", "enabled-runtime", "static"),
        "pid": int(d["MainPID"]) if d.get("MainPID", "0").isdigit() and d["MainPID"] != "0" else None,
        "memory": int(mem) if mem.isdigit() else None,
    }


def act(unit: str, action: str) -> tuple[bool, str]:
    r = _run(_sudo(["systemctl", action, unit]), timeout=60)
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def logs(unit: str, lines: int = 200, errors_only: bool = False) -> str:
    cmd = ["journalctl", "-u", unit, "-n", str(max(10, min(lines, 1000))), "--no-pager", "-o", "short-iso"]
    if errors_only:
        cmd += ["-p", "err"]
    r = _run(cmd)
    return r.stdout if r.returncode == 0 else (r.stderr.strip() or "Journal inaccessible")
