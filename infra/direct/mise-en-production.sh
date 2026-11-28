#!/usr/bin/env bash
# mise-en-production.sh — la machine « direct » chez Scaleway, pas à pas (infra/direct/README.md).
#
#   bash infra/direct/mise-en-production.sh               affiche le plan et les commandes, n'appelle RIEN
#   bash infra/direct/mise-en-production.sh --appliquer   crée chez Scaleway (CLI « scw » configurée sur le projet de
#                                                         VoilaClip) : groupe de sécurité, IP, instance, volume
#
# Tout le reste (DNS chez OVH, clés du stockage, fichiers de réglages, amorce, tunnel, certificat, Coolify, recette)
# se fait à la main, dans l'ordre affiché : chaque étape demande un secret ou un contrôle qu'un script ne doit pas
# faire seul. Réglages : SCW_ZONE (fr-par-1), APP_IPV4 et APP_IPV6 (le serveur de l'application, seul autorisé en SSH),
# DIRECT_TYPE (PLAY2-NANO), DIRECT_VOLUME_GO (40).
set -euo pipefail
APPLIQUER=0
[ "${1:-}" = "--appliquer" ] && APPLIQUER=1
ZONE="${SCW_ZONE:-fr-par-1}"
TYPE="${DIRECT_TYPE:-PLAY2-NANO}"
VOLUME_GO="${DIRECT_VOLUME_GO:-40}"
APP_IPV4="${APP_IPV4:-51.158.74.108}"
APP_IPV6="${APP_IPV6:-}"
NOM=voilaclip-direct
GROUPE=voilaclip-direct

etape() { printf '\n== %s\n' "$*"; }
cmd() {      # affiche la commande ; ne l'exécute qu'avec --appliquer
  printf '   $ %s\n' "$*"
  if [ "$APPLIQUER" = 1 ]; then "$@"; fi
}

if [ "$APPLIQUER" = 1 ]; then
  command -v scw >/dev/null || { echo "scw (CLI Scaleway) absente" >&2; exit 2; }
  scw instance server list zone="$ZONE" name="$NOM" -o json | grep -q '"name": *"'"$NOM"'"' \
    && { echo "une instance $NOM existe déjà dans $ZONE : rien n'est créé" >&2; exit 3; }
else
  echo "Plan seulement (rien n'est appelé). Avec --appliquer : création chez Scaleway (étape 1)."
fi

etape "0. Code publié avec DIRECT=0 (inerte) ; coût à dire au fondateur : environ 34 € HT par mois ($TYPE, IP, ${VOLUME_GO} Go)"

etape "1. Scaleway, projet VoilaClip, zone $ZONE"
cmd scw instance security-group create zone="$ZONE" name="$GROUPE" inbound-default-policy=drop \
  outbound-default-policy=accept stateful=true description="VoilaClip - reception du direct"
if [ "$APPLIQUER" = 1 ]; then
  GID="$(scw instance security-group list zone="$ZONE" name="$GROUPE" -o json | sed -n 's/.*"id": *"\([0-9a-f-]\{36\}\)".*/\1/p' | head -1)"
else
  GID="<id du groupe>"
fi
for regle in "TCP 1935" "TCP 1936" "UDP 8890" "TCP 80"; do
  set -- $regle
  for plage in 0.0.0.0/0 ::/0; do
    cmd scw instance security-group create-rule zone="$ZONE" security-group-id="$GID" direction=inbound action=accept \
      protocol="$1" dest-port-from="$2" ip-range="$plage"
  done
done
cmd scw instance security-group create-rule zone="$ZONE" security-group-id="$GID" direction=inbound action=accept \
  protocol=TCP dest-port-from=22 ip-range="$APP_IPV4/32"
if [ -n "$APP_IPV6" ]; then
  cmd scw instance security-group create-rule zone="$ZONE" security-group-id="$GID" direction=inbound action=accept \
    protocol=TCP dest-port-from=22 ip-range="$APP_IPV6/128"
else
  echo "   (APP_IPV6 non donné : la règle SSH en IPv6 du serveur de l'application est à ajouter)"
fi
cmd scw instance server create zone="$ZONE" type="$TYPE" image=ubuntu_noble name="$NOM" ip=new \
  security-group-id="$GID" root-volume=sbs:30GB additional-volumes.0="sbs:${VOLUME_GO}GB" tags.0=voilaclip tags.1=direct
echo "   Puis : alerte de facturation sur le projet (console Scaleway)."

etape "2. Stockage objet : application IAM « $NOM », clé API propre, politique du bucket SANS effacement"
echo "   Actions permises au principal : s3:ListBucket, s3:GetObject, s3:PutObject, s3:AbortMultipartUpload,"
echo "   s3:ListMultipartUploadParts (aucun s3:DeleteObject) — à ajouter à la politique du bucket de production."

etape "3. DNS chez OVH : live.voilaclip.fr A <IP de l'instance> (AAAA si IPv6), TTL 300"

etape "4. Serveur de l'application, AVANT l'amorce (elle exige /root/tunnel.pub) : clé du tunnel et empreinte de la machine"
echo "   install -d -m 700 /etc/voilaclip/tunnel-direct"
echo "   ssh-keygen -q -t ed25519 -N '' -C voilaclip-direct-tunnel -f /etc/voilaclip/tunnel-direct/cle"
echo "   ssh-keyscan -t ed25519 <IP> > /etc/voilaclip/tunnel-direct/hotes_connus   (empreinte comparée à la console série)"
echo "   scp /etc/voilaclip/tunnel-direct/cle.pub root@<IP>:/root/tunnel.pub"

etape "5. Machine (rebond par le serveur de l'application)"
echo "   scp -J root@$APP_IPV4 infra/direct/amorce.sh root@<IP>:/root/"
echo "   Poser SANS AFFICHER : /root/.ssh/voilaclip-depot, /etc/voilaclip/direct.env, /etc/voilaclip/mediamtx.env"
echo "   (README) ; puis : DIRECT_VOLUME=/dev/disk/by-id/<volume de ${VOLUME_GO} Go> bash /root/amorce.sh"

etape "6. Serveur de l'application : conteneur voilaclip-direct-tunnel (tunnel.sh, CALCUL_HOTE=<IP>, /etc/voilaclip/tunnel-direct en lecture seule dans /tunnel), puis select 1"
etape "7. Certificat : certbot certonly --standalone -d live.voilaclip.fr --deploy-hook /usr/local/bin/voilaclip-direct-certificat --register-unsafely-without-email --agree-tos -n"
etape "8. Coolify : LIVE_HOST=live.voilaclip.fr, LIVE_HOOK_SECRET (nouveau, coffre), DIRECT=distant, DIRECT_ESSAI=<espace interne>, DIRECT_RTMPS=1, DIRECT_TAILLE_MAX_GO=20 ; CALCUL=1 ; redéployer"
etape "9. /admin/couts : bloc « Réception du direct », témoin de moins d'une minute"
etape "10. Recette : essai-faux-obs.sh vers rtmps://live.voilaclip.fr:1936 (espace interne, jamais l'adresse du fondateur), puis DIRECT_ESSAI retiré"
etape "Retour arrière : DIRECT=0 dans Coolify, puis systemctl stop voilaclip-direct-mtx voilaclip-direct"
if [ "$APPLIQUER" = 0 ]; then
  printf '\nRien n'"'"'a été fait. Relancer avec --appliquer pour l'"'"'étape 1.\n'
fi
