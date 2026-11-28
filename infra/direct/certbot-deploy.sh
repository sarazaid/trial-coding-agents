#!/usr/bin/env bash
# certbot-deploy.sh — crochet de certbot (« --deploy-hook »), sur la machine « direct », à chaque certificat obtenu ou
# renouvelé pour l'adresse de la réception (infra/direct/README.md). Copie la chaîne et la clé là où MediaMTX les lit
# (/srv/voilaclip/mediamtx/certs, propriétaire 10001, 640), en les REMPLAÇANT d'un coup (fichier écrit à côté puis
# renommé) : MediaMTX recharge un certificat changé sans couper les envois. Lancé sans certificat (premier
# certificat), MediaMTX tournait sans RTMPS : il est alors relancé (aucun envoi ne passe encore par lui).
set -euo pipefail
DOMAINE="${CERT_DOMAINE:-live.voilaclip.fr}"
SOURCE="${RENEWED_LINEAGE:-/etc/letsencrypt/live/$DOMAINE}"
CIBLE="${CERT_CIBLE:-/srv/voilaclip/mediamtx/certs}"
PROPRIETAIRE="${CERT_PROPRIETAIRE:-10001:10001}"
[ -s "$SOURCE/fullchain.pem" ] && [ -s "$SOURCE/privkey.pem" ] || { echo "certificat absent : $SOURCE" >&2; exit 2; }
install -d -m 750 -o "${PROPRIETAIRE%%:*}" -g "${PROPRIETAIRE##*:}" "$CIBLE"
for f in fullchain.pem privkey.pem; do
  install -m 640 -o "${PROPRIETAIRE%%:*}" -g "${PROPRIETAIRE##*:}" "$SOURCE/$f" "$CIBLE/.$f.neuf"
  mv -f "$CIBLE/.$f.neuf" "$CIBLE/$f"
done
if docker inspect voilaclip-mediamtx --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null \
    | grep -qx 'MTX_RTMPENCRYPTION=no'; then
  systemctl restart voilaclip-direct-mtx
  echo "certificat posé : MediaMTX relancé avec RTMPS"
else
  echo "certificat remplacé : MediaMTX le recharge sans couper les envois"
fi
