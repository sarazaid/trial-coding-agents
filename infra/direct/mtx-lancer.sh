#!/usr/bin/env bash
# mtx-lancer.sh — lance MediaMTX sur la machine « direct » (service voilaclip-direct-mtx, infra/direct/README.md).
#
# Image minimale ÉPINGLÉE PAR EMPREINTE (une étiquette se republie, l'empreinte non), reprise sous un nom local pour
# que le ménage des images (`docker image prune` du superviseur) ne la retire jamais. Conteneur durci : utilisateur
# 10001, système de fichiers en lecture seule, aucune capacité, réseau pont à part (il ne voit pas le 127.0.0.1:5432
# du tunnel de la base), API publiée sur 127.0.0.1 seulement. Seul secret : MTX_AUTHHTTPADDRESS (fichier root 600).
#
# Réglages (défauts de la production ; l'essai du serveur de développement les change, essai-faux-obs.sh) :
# MTX_NOM, MTX_RESEAU, MTX_PUBLIER (« » : toutes les adresses ; « 127.0.0.1: » en essai), MTX_PORT_RTMP,
# MTX_PORT_RTMPS, MTX_PORT_SRT, MTX_PORT_API, MTX_CONF, MTX_ENV, MTX_CERTS, MTX_DONNEES, MTX_AC (certificats racine),
# MTX_UTILISATEUR (défaut 10001:10001, l'utilisateur de l'image de VoilaClip, qui lit et efface les segments).
set -euo pipefail
IMAGE="bluenviron/mediamtx@sha256:c730bccdbc8739f8f0c13cefe9bea8b61926f599b88fa4d0d229baa91846c7bc"   # 1.21.4
LOCALE="voilaclip-mediamtx:1.21.4"
NOM="${MTX_NOM:-voilaclip-mediamtx}"
RESEAU="${MTX_RESEAU:-voilaclip-mtx}"
PUBLIER="${MTX_PUBLIER:-}"
CONF="${MTX_CONF:-/etc/voilaclip/mediamtx.yml}"
ENV="${MTX_ENV:-/etc/voilaclip/mediamtx.env}"
CERTS="${MTX_CERTS:-/srv/voilaclip/mediamtx/certs}"
DONNEES="${MTX_DONNEES:-/srv/voilaclip/data/live}"
AC="${MTX_AC:-/etc/ssl/certs/ca-certificates.crt}"     # l'image n'a pas de certificats racine : appel HTTPS impossible sans

[ -s "$ENV" ] || { echo "mtx-lancer : $ENV absent (MTX_AUTHHTTPADDRESS)" >&2; exit 2; }
[ -s "$AC" ] || { echo "mtx-lancer : certificats racine absents ($AC)" >&2; exit 2; }
if ! docker image inspect "$LOCALE" >/dev/null 2>&1; then
  docker pull -q "$IMAGE" >/dev/null
  docker tag "$IMAGE" "$LOCALE"
fi
# L'empreinte du nom local est revérifiée à chaque lancement : jamais une autre image sous ce nom.
if [ "$(docker image inspect --format '{{index .RepoDigests 0}}' "$LOCALE" 2>/dev/null)" != "$IMAGE" ]; then
  echo "mtx-lancer : $LOCALE n'est pas l'image épinglée" >&2; exit 3
fi
mkdir -p "$CERTS" "$DONNEES"
chiffrement=optional
if [ ! -s "$CERTS/fullchain.pem" ] || [ ! -s "$CERTS/privkey.pem" ]; then
  chiffrement=no      # pas encore de certificat (certbot) : RTMP et SRT seulement
  echo "mtx-lancer : aucun certificat dans $CERTS, RTMPS coupé"
fi
docker network inspect "$RESEAU" >/dev/null 2>&1 || docker network create "$RESEAU" >/dev/null
docker rm -f "$NOM" >/dev/null 2>&1 || true
exec docker run --name "$NOM" --rm --network "$RESEAU" \
  --user "${MTX_UTILISATEUR:-10001:10001}" --read-only --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 128 --memory 768m --cpus 1 \
  -p "${PUBLIER}${MTX_PORT_RTMP:-1935}:1935" -p "${PUBLIER}${MTX_PORT_RTMPS:-1936}:1936" \
  -p "${PUBLIER}${MTX_PORT_SRT:-8890}:8890/udp" -p "127.0.0.1:${MTX_PORT_API:-9997}:9997" \
  -v "$CONF":/mediamtx.yml:ro -v "$CERTS":/certs:ro -v "$AC":/etc/ssl/certs/ca-certificates.crt:ro \
  -v "$DONNEES":/data/live \
  --env-file "$ENV" -e "MTX_RTMPENCRYPTION=$chiffrement" -e TZ=UTC \
  --log-driver local --log-opt max-size=20m --log-opt max-file=3 \
  --stop-timeout 20 "$LOCALE"
