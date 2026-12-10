# Envoie Lulyo Hub vers le Raspberry Pi et lance l'installation (depuis Windows, OpenSSH requis).
# Usage : .\deploy\push.ps1 -Target pi@raspberrypi.local
param([Parameter(Mandatory = $true)][string]$Target)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$archive = Join-Path $env:TEMP "lulyo-hub-src.tar.gz"
if (Test-Path $archive) { Remove-Item $archive }

Push-Location $root
# On exclut tout ce qui est local : venv, base de données, stockage, caches, builds natifs.
tar -czf $archive --exclude=.venv --exclude=data --exclude=storage --exclude=__pycache__ --exclude=.claude --exclude=logs `
    --exclude=node_modules --exclude=target --exclude=build --exclude=.git backend frontend deploy requirements.txt
Pop-Location

Write-Host "Envoi vers $Target ..."
scp $archive "${Target}:/tmp/lulyo-hub-src.tar.gz"
# install.sh est dans l'archive ; on l'extrait d'abord dans /tmp pour le lancer.
ssh -t $Target "mkdir -p /tmp/lulyo-deploy && tar -xzf /tmp/lulyo-hub-src.tar.gz -C /tmp/lulyo-deploy deploy/install.sh && sudo bash /tmp/lulyo-deploy/deploy/install.sh /tmp/lulyo-hub-src.tar.gz; rm -rf /tmp/lulyo-deploy /tmp/lulyo-hub-src.tar.gz"
