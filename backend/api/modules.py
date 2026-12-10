"""Registre des modules : chaque fonctionnalité future s'y déclare."""
from fastapi import APIRouter, Depends

from ..auth.router import current_user
from ..config import VERSION

router = APIRouter(prefix="/api", tags=["core"])

# status: "active" = disponible, "planned" = prévu dans la feuille de route
MODULES = [
    {"id": "system",        "name": "System Monitor",      "icon": "activity",  "group": "Serveur",      "version": "0.2", "status": "active"},
    {"id": "services",      "name": "Service Manager",     "icon": "server",    "group": "Serveur",      "version": "0.2", "status": "active"},
    {"id": "notifications", "name": "Notifications",       "icon": "bell",      "group": "Serveur",      "version": "0.2", "status": "active"},
    {"id": "users",         "name": "Utilisateurs",        "icon": "users",     "group": "Serveur",      "version": "0.3", "status": "active", "admin": True},
    {"id": "cloud",         "name": "Lulyo Cloud",         "icon": "cloud",     "group": "Cloud",        "version": "0.3", "status": "active"},
    {"id": "pcstorage",     "name": "PC Storage",          "icon": "drive",     "group": "Cloud",        "version": "0.3", "status": "active"},
    {"id": "applications",  "name": "Application Manager", "icon": "boxes",     "group": "Applications", "version": "0.4", "status": "active", "admin": True},
    {"id": "terminal",      "name": "Cyber Terminal",      "icon": "terminal",  "group": "Réseau",       "version": "0.5", "status": "active", "admin": True},
    {"id": "network",       "name": "Network Manager",     "icon": "network",   "group": "Réseau",       "version": "0.5", "status": "active", "admin": True},
    {"id": "vpn",           "name": "VPN Manager",         "icon": "shield",    "group": "Réseau",       "version": "0.5", "status": "active", "admin": True},
    {"id": "bluetooth",     "name": "Bluetooth Manager",   "icon": "bluetooth", "group": "Multimédia",   "version": "0.6", "status": "active", "admin": True},
    {"id": "music",         "name": "Lulyo Music",         "icon": "music",     "group": "Multimédia",   "version": "0.6", "status": "active"},
    {"id": "remote",        "name": "Appareils & Remote",  "icon": "monitor",   "group": "Appareils",    "version": "0.8", "status": "active"},
    {"id": "vault",         "name": "Lulyo Vault",         "icon": "key",       "group": "Sécurité",     "version": "1.0", "status": "planned"},
]


@router.get("/health")
def health():
    return {"status": "ok", "version": VERSION}


@router.get("/modules")
def modules(_user=Depends(current_user)):
    return {"version": VERSION, "modules": MODULES}
