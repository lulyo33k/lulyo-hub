# Déployer Lulyo Hub sur le Raspberry Pi

## 1. Préparer le Pi (une fois)
1. Flasher **Raspberry Pi OS Lite 64 bits** (Raspberry Pi Imager). Dans les réglages avancés : nom d'hôte `lulyo`, SSH activé,
   **authentification par clé**, ton utilisateur (ex. `pi`).
2. Brancher le HDD externe et le monter sur `/storage` :
   ```bash
   lsblk -f                      # repérer la partition (ex. /dev/sda1, ext4)
   sudo mkdir -p /storage
   echo 'UUID=<uuid-du-disque>  /storage  ext4  defaults,noatime,nofail  0  2' | sudo tee -a /etc/fstab
   sudo mount -a && df -h /storage
   ```
   (Sans HDD, `/storage` sera créé sur la microSD : ça marche, mais l'espace est limité.)
3. Depuis Windows, vérifier que `ssh pi@lulyo.local` fonctionne.

## 2. Installer
```powershell
.\deploy\push.ps1 -Target pi@lulyo.local
```
Le script envoie le code, installe les paquets, crée l'utilisateur système `lulyo`, installe le service `lulyo-hub`,
Caddy (HTTPS) et les droits `sudo` restreints, puis vérifie `/api/health`. **Relance la même commande pour mettre à jour**
(la base et les fichiers sont conservés).

## 3. Premier démarrage
- Ouvre `http://lulyo.local` (ou l'IP du Pi), port 80 et **crée immédiatement le compte administrateur** : tant qu'il n'existe pas,
  n'importe qui sur ton réseau peut le créer.
- Le Hub est servi en **HTTP clair sur le port 80** (pas de certificat). Ne l'expose pas sur Internet : reste sur le réseau local
  ou passe par Tailscale/WireGuard, qui chiffrent le trafic.

## 4. Ce qu'il faut activer ensuite
| Fonction | À faire |
|---|---|
| Accès distant | Installer **Tailscale** (`curl -fsSL https://tailscale.com/install.sh \| sh && sudo tailscale up`), puis utiliser l'adresse Tailscale du Pi. Ne pas ouvrir le port 80 sur la box. |
| VPN WireGuard | Page **VPN Manager** → Initialiser (adresse publique + interface réseau du Pi, `eth0` ou `wlan0`), puis activer le forward : `echo 'net.ipv4.ip_forward=1' \| sudo tee /etc/sysctl.d/99-wg.conf && sudo sysctl --system`. Ouvrir le port UDP 51820 sur la box si usage hors Tailscale. |
| Bluetooth / audio | `sudo bluetoothctl` pour vérifier l'adaptateur ; PipeWire doit tourner pour l'utilisateur `lulyo` (linger activé par le script). Sortie à choisir dans **Bluetooth Manager**. |
| Alertes Discord | **Notifications** → coller l'URL de webhook. |
| Surveillance des services | **Service Manager** → cocher « surveiller » sur ceux qui comptent. |
| PC Windows | Page **Appareils & Remote** → Appairer un PC, puis suivre les commandes affichées (agent Python). |

## 5. Vérifier / dépanner
```bash
systemctl status lulyo-hub --no-pager
journalctl -u lulyo-hub -n 80 --no-pager
curl -s http://127.0.0.1:8000/api/health
sudo -u lulyo sudo -n -l          # liste exacte des droits root du Hub
free -h && vcgencmd measure_temp
```

## Sécurité : ce que le déploiement met en place
- Le Hub tourne sous l'utilisateur **`lulyo`, jamais root**, et écoute uniquement sur `127.0.0.1` ; seul Caddy est exposé (HTTPS).
- Droits root limités à une liste blanche dans `/etc/sudoers.d/lulyo-hub` : `systemctl start/stop/restart/enable/disable`
  de 7 services précis, et les commandes WireGuard nécessaires. Le terminal web refuse de démarrer si le Hub est root.
- Limite mémoire du service : 1 Go (alerte) / 1,4 Go (arrêt), pour que le Pi ne s'écroule pas avec 2 Go de RAM.
- Cookie de session non `Secure` (`LULYO_COOKIE_SECURE=0`), nécessaire car le trafic est en HTTP. Repasse à `1` si tu remets du HTTPS.

## Limites connues
- Je n'ai pas pu exécuter `install.sh` (pas de Pi ni de shell Linux ici) : le premier passage est le vrai test.
  Si une étape échoue, le script s'arrête (`set -e`) ; envoie-moi la sortie.
- La sortie audio Bluetooth et l'application WireGuard à chaud n'ont jamais tourné sur un vrai Pi.
- Navidrome et ttyd (cités dans la liste des services) ne sont pas installés par le script : ils n'apparaissent « non installé » tant que tu ne les ajoutes pas.
