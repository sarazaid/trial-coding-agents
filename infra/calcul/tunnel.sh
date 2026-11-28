#!/bin/sh
# tunnel.sh — tourne sur le SERVEUR DE L'APPLICATION, dans un petit conteneur relié au réseau Docker de la base
# (voir infra/calcul/README.md). Il ouvre, VERS la machine de calcul, un tunnel SSH inverse : sur la machine, le
# port 127.0.0.1:5432 mène à la base de VoilaClip. La connexion part d'ici : aucun port n'est ouvert vers la base
# ni vers ce serveur, et le réseau du serveur (partagé avec les autres produits) n'est pas touché.
#
# Machine éteinte : la connexion échoue, on réessaie toutes les 20 s (rien d'autre). Machine allumée : le tunnel
# s'ouvre en moins d'une minute après son démarrage ; il est surveillé (ServerAlive) et rouvert s'il tombe.
#
# Réglages (variables d'environnement du conteneur) : CALCUL_HOTE (nom DNS ou adresse de la machine de calcul),
# BASE_HOTE et BASE_PORT (la base, telle que le réseau Docker la nomme). Fichiers montés en lecture seule dans
# /tunnel : cle (clé privée, propre à ce tunnel), hotes_connus (empreinte de la machine de calcul, épinglée).
set -u
: "${CALCUL_HOTE:?CALCUL_HOTE manquant}" "${BASE_HOTE:?BASE_HOTE manquant}"
BASE_PORT="${BASE_PORT:-5432}"
while true; do
  ssh -N -T \
    -i /tunnel/cle -o IdentitiesOnly=yes \
    -o UserKnownHostsFile=/tunnel/hotes_connus -o StrictHostKeyChecking=yes \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
    -o ConnectTimeout=10 -o BatchMode=yes \
    -R "127.0.0.1:5432:${BASE_HOTE}:${BASE_PORT}" \
    "tunnel@${CALCUL_HOTE}"
  # Journal borné par Docker (--log-opt max-size) : une ligne par essai manqué, machine éteinte.
  sleep 20
done
