"""SQLite : configuration, utilisateurs, sessions."""
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin','user')),
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    ip TEXT,
    user_agent TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    kind TEXT NOT NULL,
    key TEXT,
    title TEXT NOT NULL,
    body TEXT,
    is_read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notif_key ON notifications(key, ts);
CREATE TABLE IF NOT EXISTS metric_samples (
    ts INTEGER PRIMARY KEY, cpu REAL, ram REAL, temp REAL, rx REAL, tx REAL
);
CREATE TABLE IF NOT EXISTS service_prefs (
    unit TEXT PRIMARY KEY,
    priority INTEGER NOT NULL DEFAULT 100,
    watch INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS known_devices (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    first_seen INTEGER NOT NULL,
    PRIMARY KEY (user_id, fingerprint)
);

-- v0.3 Cloud
CREATE TABLE IF NOT EXISTS file_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, user_id INTEGER,
    username TEXT, action TEXT NOT NULL, path TEXT NOT NULL, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_fe_path ON file_events(path);
CREATE TABLE IF NOT EXISTS shares (
    id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL, path TEXT NOT NULL, created_at INTEGER NOT NULL,
    expires_at INTEGER, downloads INTEGER NOT NULL DEFAULT 0, max_downloads INTEGER
);
CREATE TABLE IF NOT EXISTS folder_grants (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    path TEXT NOT NULL, access TEXT NOT NULL CHECK (access IN ('r','rw')),
    PRIMARY KEY (user_id, path)
);

-- v0.3 PC Storage / agents
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'pc', token_hash TEXT NOT NULL UNIQUE,
    platform TEXT, created_at INTEGER NOT NULL, last_seen INTEGER
);
CREATE TABLE IF NOT EXISTS pairing_codes (
    code_hash TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, kind TEXT NOT NULL, expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, device_id INTEGER NOT NULL,
    direction TEXT NOT NULL, path TEXT NOT NULL, size INTEGER, status TEXT NOT NULL DEFAULT 'running', detail TEXT
);

CREATE TABLE IF NOT EXISTS sync_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    device_path TEXT NOT NULL, cloud_path TEXT NOT NULL, interval_min INTEGER NOT NULL DEFAULT 30,
    enabled INTEGER NOT NULL DEFAULT 1, last_run INTEGER, last_result TEXT
);

-- v0.4 Applications
CREATE TABLE IF NOT EXISTS apps (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
    runtime TEXT NOT NULL CHECK (runtime IN ('python','node')),
    entry TEXT NOT NULL, autostart INTEGER NOT NULL DEFAULT 0, autorestart INTEGER NOT NULL DEFAULT 0,
    mem_limit_mb INTEGER NOT NULL DEFAULT 256, created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS app_env (
    app_id INTEGER NOT NULL REFERENCES apps(id) ON DELETE CASCADE, key TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (app_id, key)
);

-- v0.5 Réseau / terminal / VPN
CREATE TABLE IF NOT EXISTS net_devices (
    mac TEXT PRIMARY KEY, ip TEXT, name TEXT, known INTEGER NOT NULL DEFAULT 0,
    first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, online INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS scan_targets (host TEXT PRIMARY KEY, note TEXT);
CREATE TABLE IF NOT EXISTS ssh_hosts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 22, username TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS term_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, user_id INTEGER, cmd TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vpn_clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, public_key TEXT NOT NULL UNIQUE,
    private_key TEXT NOT NULL, preshared_key TEXT NOT NULL, address TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
);

-- v0.6 Musique
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL UNIQUE, title TEXT, artist TEXT, album TEXT,
    track_no INTEGER, year TEXT, genre TEXT, duration REAL, size INTEGER, mtime REAL, has_cover INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist, album);
CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE, pos INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, pos)
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER NOT NULL, track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, track_id)
);
"""


def get_setting(db: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def connect() -> sqlite3.Connection:
    # Une connexion par requête, jamais partagée entre requêtes ; FastAPI peut toutefois
    # résoudre la dépendance et la fermer sur deux threads du pool.
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if "quota_bytes" not in cols:  # migration v0.3 ; NULL = quota par défaut
            conn.execute("ALTER TABLE users ADD COLUMN quota_bytes INTEGER")


def get_db():
    """Dépendance FastAPI : une connexion par requête."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def db_ctx():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
