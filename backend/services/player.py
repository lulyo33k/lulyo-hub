"""Lecture depuis le Raspberry Pi via mpv (IPC), vers la sortie audio PipeWire (enceinte Bluetooth incluse)."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading

SOCK = os.path.join(tempfile.gettempdir(), "lulyo-mpv.sock")
_proc: subprocess.Popen | None = None
_lock = threading.Lock()
queue: list[dict] = []


def available() -> bool:
    return os.name == "posix" and shutil.which("mpv") is not None


def _ensure() -> None:
    global _proc
    if _proc and _proc.poll() is None and os.path.exists(SOCK):
        return
    if os.path.exists(SOCK):
        os.unlink(SOCK)
    _proc = subprocess.Popen(["mpv", "--no-video", "--idle=yes", "--no-terminal", "--force-window=no",
                              f"--input-ipc-server={SOCK}"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        if os.path.exists(SOCK):
            return
        threading.Event().wait(0.1)
    raise RuntimeError("mpv ne démarre pas")


def command(*args):
    with _lock:
        _ensure()
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(3)
        s.connect(SOCK)
        s.sendall(json.dumps({"command": list(args)}).encode() + b"\n")
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        s.close()
    for line in buf.splitlines():
        d = json.loads(line)
        if "error" in d:
            return d.get("data") if d["error"] == "success" else None


def play(tracks: list[dict], index: int = 0) -> None:
    """tracks : [{id, path (absolu), title, artist}]"""
    queue[:] = tracks
    command("loadfile", tracks[index]["path"], "replace")
    for t in tracks[index + 1:]:
        command("loadfile", t["path"], "append")
    for t in tracks[:index]:
        command("loadfile", t["path"], "append")
    queue[:] = tracks[index:] + tracks[:index]
    command("set_property", "pause", False)


def status() -> dict:
    if not (_proc and _proc.poll() is None):
        return {"active": False, "queue": queue}
    pos = command("get_property", "playlist-pos")
    return {"active": True, "queue": queue, "index": pos, "paused": command("get_property", "pause"),
            "time": command("get_property", "time-pos"), "duration": command("get_property", "duration"),
            "volume": command("get_property", "volume"),
            "current": queue[pos] if isinstance(pos, int) and 0 <= pos < len(queue) else None}


def stop() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
    _proc = None
    queue.clear()
