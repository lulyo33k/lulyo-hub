#!/usr/bin/env bash
# Installe / met à jour Lulyo Hub sur Raspberry Pi OS Lite 64 bits.
# Usage (sur le Pi) : sudo bash install.sh /chemin/vers/lulyo-hub-source.tar.gz
# Idempotent : relançable pour mettre à jour (données et base conservées).
set -euo pipefail

ARCHIVE="${1:-}"
APP_DIR=/opt/lulyo-hub
STORAGE=/storage
SVC_USER=lulyo
UNITS=(lulyo-hub caddy wg-quick@wg0 bluetooth navidrome ttyd tailscaled)   # = LULYO_SERVICES par défaut

[ "$(id -u)" -eq 0 ] || { echo "Lance ce script avec sudo."; exit 1; }
[ -n "$ARCHIVE" ] && [ -f "$ARCHIVE" ] || { echo "Usage : sudo bash install.sh archive.tar.gz"; exit 1; }
[ "$(uname -m)" = "aarch64" ] || echo "⚠ Architecture $(uname -m) : prévu pour ARM64 (Raspberry Pi OS 64 bits)."

echo "== Paquets"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip nodejs npm mpv bluez wireguard-tools \
  traceroute iproute2 iputils-ping openssh-client sudo curl debian-keyring debian-archive-keyring apt-transport-https gpg
apt-get install -y -qq pipewire pipewire-pulse wireplumber libspa-0.2-bluetooth || echo "⚠ PipeWire non installé : sortie audio indisponible"
if ! command -v caddy >/dev/null; then
  apt-get install -y -qq caddy || echo "⚠ Caddy absent des dépôts : installe-le depuis https://caddyserver.com/docs/install"
fi

echo "== Utilisateur système (sans mot de passe, non root)"
id "$SVC_USER" >/dev/null 2>&1 || useradd --system --create-home --home-dir "/home/$SVC_USER" --shell /usr/sbin/nologin "$SVC_USER"
usermod -aG systemd-journal,bluetooth,audio "$SVC_USER" || true
loginctl enable-linger "$SVC_USER" || true

echo "== Application"
mkdir -p "$APP_DIR"
# Met à jour le code sans toucher aux données (base, configuration WireGuard).
tar -xzf "$ARCHIVE" -C "$APP_DIR" --no-same-owner
mkdir -p "$APP_DIR/data" "$STORAGE"/{cloud/shared,music,applications,backups/apps}
[ -d "$APP_DIR/.venv" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
chown -R "$SVC_USER:$SVC_USER" "$APP_DIR" "$STORAGE"
chmod 700 "$APP_DIR/data"

echo "== Droits sudo restreints (liste blanche, rien d'autre)"
SUDOERS=/etc/sudoers.d/lulyo-hub
{
  echo "# Généré par install.sh : le Hub ne peut faire QUE ces actions en root."
  for u in "${UNITS[@]}"; do
    echo "$SVC_USER ALL=(root) NOPASSWD: /usr/bin/systemctl start $u, /usr/bin/systemctl stop $u, /usr/bin/systemctl restart $u, /usr/bin/systemctl enable $u, /usr/bin/systemctl disable $u"
  done
  echo "$SVC_USER ALL=(root) NOPASSWD: /usr/bin/install -m 600 $APP_DIR/data/wireguard/wg0.conf /etc/wireguard/wg0.conf"
  echo "$SVC_USER ALL=(root) NOPASSWD: /usr/bin/wg show wg0 dump, /usr/bin/wg-quick strip wg0, /usr/bin/wg syncconf wg0 /tmp/*"
} > "$SUDOERS.tmp"
chmod 440 "$SUDOERS.tmp"
visudo -cf "$SUDOERS.tmp" >/dev/null && mv "$SUDOERS.tmp" "$SUDOERS" || { rm -f "$SUDOERS.tmp"; echo "sudoers invalide, abandon"; exit 1; }
mkdir -p /etc/wireguard && chmod 700 /etc/wireguard

echo "== Service systemd"
install -m 644 "$APP_DIR/deploy/lulyo-hub.service" /etc/systemd/system/lulyo-hub.service
systemctl daemon-reload
systemctl enable lulyo-hub >/dev/null
systemctl restart lulyo-hub

echo "== Caddy (HTTPS)"
if command -v caddy >/dev/null; then
  install -m 644 "$APP_DIR/deploy/Caddyfile" /etc/caddy/Caddyfile
  systemctl enable caddy >/dev/null
  systemctl restart caddy
fi

echo "== Pare-feu (si ufw est présent)"
if command -v ufw >/dev/null; then
  ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 51820/udp >/dev/null
  echo "Règles ajoutées (22, 80, 51820/udp). Active-le toi-même avec : sudo ufw enable"
fi

sleep 2
if systemctl is-active --quiet lulyo-hub && curl -fs http://127.0.0.1:8000/api/health >/dev/null; then
  IP=$(hostname -I | awk '{print $1}')
  echo; echo "✔ Lulyo Hub tourne. Ouvre http://$IP et CRÉE TOUT DE SUITE le compte administrateur."
else
  echo "✘ Le service ne répond pas. Diagnostic : journalctl -u lulyo-hub -n 50 --no-pager"; exit 1
fi
