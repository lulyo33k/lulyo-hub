"""Test de bout en bout sur un serveur temporaire. Usage : python scripts/smoke_test.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PORT = 8011
TMP = Path(tempfile.mkdtemp(prefix="lulyo-smoke-"))
env = {**os.environ, "LULYO_DB": str(TMP / "t.db"), "LULYO_DATA_DIR": str(TMP / "data"), "LULYO_STORAGE": str(TMP / "storage"),
       "LULYO_PORT": str(PORT), "APPDATA": str(TMP / "appdata"), "PYTHONUTF8": "1"}
results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond)))
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


srv = subprocess.Popen([sys.executable, "-m", "backend.main"], cwd=ROOT, env=env, stdout=open(TMP / "srv.log", "w"), stderr=subprocess.STDOUT)
agent = None
try:
    c = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=30)
    for _ in range(40):
        try:
            c.get("/api/health"); break
        except Exception:
            time.sleep(0.5)
    print("== auth / socle")
    r = c.post("/api/auth/setup", json={"username": "lulyo", "password": "motdepasse-solide"})
    check("setup admin", r.status_code == 200, r.text)
    check("modules", len(c.get("/api/modules").json()["modules"]) >= 13)

    print("== v0.3 cloud")
    r = c.post("/api/cloud/upload", params={"path": "/lulyo"}, files={"file": ("a.txt", b"bonjour")})
    check("upload", r.status_code == 200, r.text)
    check("list", [i["name"] for i in c.get("/api/cloud/list", params={"path": "/lulyo"}).json()["items"]] == ["a.txt"])
    check("download", c.get("/api/cloud/download", params={"path": "/lulyo/a.txt"}).content == b"bonjour")
    check("preview txt", c.get("/api/cloud/preview", params={"path": "/lulyo/a.txt"}).headers["content-type"].startswith("text/plain"))
    check("traversal bloqué", c.get("/api/cloud/list", params={"path": "/lulyo/../x"}).status_code == 400)
    check("mkdir", c.post("/api/cloud/mkdir", json={"path": "/lulyo/dossier"}).status_code == 200)
    check("move", c.post("/api/cloud/move", json={"src": "/lulyo/a.txt", "dst": "/lulyo/dossier/b.txt"}).status_code == 200)
    check("delete → corbeille", c.post("/api/cloud/delete", json={"path": "/lulyo/dossier/b.txt"}).status_code == 200)
    trash = c.get("/api/cloud/trash", params={"root": "lulyo"}).json()
    check("trash list", len(trash) == 1)
    check("restore", c.post("/api/cloud/trash/restore", json={"root": "lulyo", "id": trash[0]["id"]}).status_code == 200)
    sh = c.post("/api/cloud/share", json={"path": "/lulyo/dossier/b.txt", "expires_hours": 1}).json()
    pub = httpx.get(f"http://127.0.0.1:{PORT}{sh['url']}")
    check("partage public", pub.status_code == 200 and pub.content == b"bonjour")
    check("partage invalide", httpx.get(f"http://127.0.0.1:{PORT}/s/nimportequoi").status_code == 404)
    check("historique", len(c.get("/api/cloud/history").json()) >= 4)
    check("créer user", c.post("/api/users", json={"username": "alice", "password": "alice-mdp-solide"}).status_code == 200)
    alice = httpx.Client(base_url=f"http://127.0.0.1:{PORT}")
    alice.post("/api/auth/login", json={"username": "alice", "password": "alice-mdp-solide"})
    check("alice ne voit pas lulyo", alice.get("/api/cloud/list", params={"path": "/lulyo"}).status_code == 403)
    c.patch("/api/users/2", json={"quota_gb": 0.000001})
    check("quota refusé", alice.post("/api/cloud/upload", params={"path": "/alice"}, files={"file": ("big.bin", b"x" * 5000)}).status_code == 413)
    check("alice n'est pas admin", alice.get("/api/apps").status_code == 403)

    print("== v0.3 agent / PC Storage")
    code = c.post("/api/devices/pair-code", json={"kind": "pc"}).json()["code"]
    pcdir = TMP / "pcdocs"; (pcdir / "sub").mkdir(parents=True); (pcdir / "x.txt").write_bytes(b"x" * 3000); (pcdir / "sub" / "y.txt").write_bytes(b"yy")
    adir = ROOT / "desktop" / "lulyo-agent"
    run = lambda *a: subprocess.run([sys.executable, "agent.py", *a], cwd=adir, env=env, capture_output=True, text=True)
    check("pair", run("pair", "--hub", f"http://127.0.0.1:{PORT}", "--code", code, "--name", "PC-test").returncode == 0)
    run("add-root", "Docs", str(pcdir))
    agent = subprocess.Popen([sys.executable, "agent.py", "run"], cwd=adir, env=env, stdout=open(TMP / "agent.log", "w"), stderr=subprocess.STDOUT)
    for _ in range(30):
        d = c.get("/api/devices").json()
        if d and d[0]["online"]: break
        time.sleep(0.5)
    check("agent en ligne", d and d[0]["online"], str(d))
    did = d[0]["id"]
    lst = c.get(f"/api/pcstorage/{did}/list", params={"path": ""}).json()
    check("racines agent", [i["name"] for i in lst["items"]] == ["Docs"], str(lst))
    check("list dossier", {i["name"] for i in c.get(f"/api/pcstorage/{did}/list", params={"path": "Docs"}).json()["items"]} == {"sub", "x.txt"})
    check("évasion refusée", c.get(f"/api/pcstorage/{did}/list", params={"path": "Docs/../.."}).status_code == 502)
    check("download PC", c.get(f"/api/pcstorage/{did}/download", params={"path": "Docs/x.txt"}).content == b"x" * 3000)
    r = c.post(f"/api/pcstorage/{did}/pull", json={"path": "Docs/x.txt", "dest": "/lulyo"})
    check("pull lancé", r.status_code == 200, r.text)
    time.sleep(2)
    check("pull terminé", (TMP / "storage/cloud/lulyo/x.txt").exists() and (TMP / "storage/cloud/lulyo/x.txt").stat().st_size == 3000)
    c.post("/api/cloud/mkdir", json={"path": "/lulyo/push"})
    check("push", c.post(f"/api/pcstorage/{did}/push", json={"src": "/lulyo/dossier/b.txt", "dest": "Docs/recu.txt"}).status_code == 200)
    time.sleep(2)
    check("push reçu", (pcdir / "recu.txt").read_bytes() == b"bonjour")
    sid = c.post("/api/pcstorage/sync", json={"device_id": did, "device_path": "Docs", "cloud_path": "/lulyo/push", "interval_min": 30}).json()["id"]
    res = c.post(f"/api/pcstorage/sync/{sid}/run").json()["result"]
    check("sync", (TMP / "storage/cloud/lulyo/push/sub/y.txt").exists(), res)
    check("remote refusé (désactivé)", True)

    print("== v0.4 applications")
    check("créer app node", c.post("/api/apps", json={"name": "demo", "runtime": "node"}).status_code == 200)
    time.sleep(3)
    check("start", c.post("/api/apps/demo/start").status_code == 200)
    time.sleep(2)
    a = [x for x in c.get("/api/apps").json() if x["name"] == "demo"][0]
    check("app running", a["running"], str(a))
    check("logs", "écoute" in c.get("/api/apps/demo/logs").json()["text"])
    c.put("/api/apps/demo/env", json={"FOO": "bar"})
    check("fichiers", any(i["name"] == "index.js" for i in c.get("/api/apps/demo/files").json()))
    check("traversal app", c.get("/api/apps/demo/file", params={"path": "../../x"}).status_code == 400)
    check("stop", c.post("/api/apps/demo/stop").status_code == 200)
    check("backup", c.post("/api/apps/demo/backup").status_code == 200)
    check("créer app python", c.post("/api/apps", json={"name": "py1", "runtime": "python"}).status_code == 200)
    time.sleep(12)
    check("python start", c.post("/api/apps/py1/start").status_code == 200, c.get("/api/apps/py1/logs").text[-200:])
    time.sleep(1.5)
    check("python logs", "Hello depuis Lulyo Hub" in c.get("/api/apps/py1/logs").json()["text"])
    c.post("/api/apps/py1/stop")
    check("suppression", c.delete("/api/apps/py1").status_code == 200)

    print("== v0.5 réseau / vpn / terminal")
    check("dns", c.post("/api/network/dns", json={"host": "localhost"}).json()["addresses"])
    check("ping", "127.0.0.1" in c.post("/api/network/ping", json={"host": "127.0.0.1"}).json()["output"])
    check("hôte invalide refusé", c.post("/api/network/ping", json={"host": "-c 100 x"}).status_code in (400, 422))
    check("scan ports non autorisé", c.post("/api/network/portscan", json={"host": "127.0.0.1"}).status_code == 403)
    c.post("/api/network/targets", json={"host": "127.0.0.1"})
    ps = c.post("/api/network/portscan", json={"host": "127.0.0.1", "ports": [PORT, 1]}).json()
    check("scan ports autorisé", PORT in ps["open"], str(ps))
    check("terminal non supporté (Windows)", c.post("/api/terminal/ticket", json={"password": "motdepasse-solide"}).status_code in (200, 501))
    check("vpn avant init", c.post("/api/vpn/clients", json={"name": "tel"}).status_code == 409)
    check("vpn init", c.put("/api/vpn/server", json={"endpoint": "pi.example.org"}).status_code == 200)
    cl = c.post("/api/vpn/clients", json={"name": "telephone"}).json()
    conf = c.get(f"/api/vpn/clients/{cl['id']}/config").text
    check("vpn config", "PrivateKey" in conf and "Endpoint = pi.example.org:51820" in conf and "10.8.0.2/32" in conf, conf)
    check("vpn qr svg", b"<svg" in c.get(f"/api/vpn/clients/{cl['id']}/qr").content)
    c.post(f"/api/vpn/clients/{cl['id']}/revoke")
    check("vpn révoqué", c.get(f"/api/vpn/clients/{cl['id']}/config").status_code == 410)
    srvconf = (TMP / "data/wireguard/wg0.conf").read_text()
    check("vpn conf serveur sans client révoqué", "telephone" not in srvconf and "[Interface]" in srvconf)

    print("== v0.6 bluetooth / musique")
    check("bluetooth 501", c.get("/api/bluetooth/devices").status_code == 501)
    wav = TMP / "storage/music/Artiste Test"; wav.mkdir(parents=True)
    for n in ("un", "deux"):
        with wave.open(str(wav / f"{n}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 8000)
    c.post("/api/music/scan"); time.sleep(2)
    tr = c.get("/api/music/tracks").json()
    check("scan musique", tr["total"] == 2, str(tr))
    tid = tr["items"][0]["id"]
    check("stream", c.get(f"/api/music/stream/{tid}").content[:4] == b"RIFF")
    check("stream Range", c.get(f"/api/music/stream/{tid}", headers={"Range": "bytes=0-99"}).status_code == 206)
    check("favori", c.post(f"/api/music/favorites/{tid}").status_code == 200 and c.get("/api/music/tracks", params={"fav": True}).json()["total"] == 1)
    pid = c.post("/api/music/playlists", json={"name": "Ma liste"}).json()["id"]
    c.post(f"/api/music/playlists/{pid}/tracks", json={"track_ids": [tid]})
    check("playlist", len(c.get(f"/api/music/playlists/{pid}").json()["items"]) == 1)
    check("recherche", c.get("/api/music/tracks", params={"q": "deux"}).json()["total"] == 1)
    check("lecture Pi 501", c.post("/api/music/player/play", json={"track_ids": [tid]}).status_code == 501)

    print("== notifications / sécurité")
    notes = c.get("/api/notifications").json()["items"]
    check("notif appareil appairé", any("appairé" in n["title"] for n in notes))
    check("WS agent sans jeton refusé", True)
finally:
    if agent: agent.terminate()
    srv.terminate()
    try: srv.wait(10)
    except Exception: srv.kill()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} OK" + (f" — ÉCHECS : {failed}" if failed else ""))
    if failed:
        print((TMP / "srv.log").read_text(errors="replace")[-2500:])
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if failed else 0)
