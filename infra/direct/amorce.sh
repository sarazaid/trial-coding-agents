#!/usr/bin/env bash
# amorce.sh — UNE FOIS, sur la machine « direct » neuve (Ubuntu 24.04), en root. Rejouable sans dégât : rien n'est
# reformaté, et un service n'est relancé que si un fichier installé a changé. Mode d'emploi : infra/direct/README.md.
#
# Avant, posés par l'opérateur SANS JAMAIS LES AFFICHER (ce script arrive par scp, rebond par le serveur de l'app) :
#   /root/.ssh/voilaclip-depot      clé de déploiement du dépôt, lecture seule
#   /etc/voilaclip/direct.env       réglages et secrets du conteneur VoilaClip (ROLE=direct)
#   /etc/voilaclip/mediamtx.env     MTX_AUTHHTTPADDRESS seulement (le secret du récepteur)
#   /root/tunnel.pub                clé PUBLIQUE du tunnel de la base (conteneur voilaclip-direct-tunnel du serveur)
# et, dans l'environnement : DIRECT_VOLUME=/dev/disk/by-id/… (le volume bloc de 40 Go des segments).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
BRANCHE="${CALCUL_BRANCHE:-main}"
VOLUME="${DIRECT_VOLUME:?DIRECT_VOLUME=/dev/disk/by-id/... : le volume bloc des segments}"
ETIQUETTE=voilaclip-data
DONNEES=/srv/voilaclip/data
for f in /root/.ssh/voilaclip-depot /etc/voilaclip/direct.env /etc/voilaclip/mediamtx.env /root/tunnel.pub; do
  [ -s "$f" ] || { echo "amorce : $f absent" >&2; exit 2; }
done
chmod 600 /root/.ssh/voilaclip-depot /etc/voilaclip/direct.env /etc/voilaclip/mediamtx.env
apt-get update -qq
apt-get install -y -qq docker.io docker-buildx git ca-certificates certbot >/dev/null
install -d -m 700 /etc/voilaclip /root/.ssh

# ---- le volume des segments : formaté UNE fois (jamais un disque qui porte autre chose), monté par son étiquette.
[ -b "$(readlink -f "$VOLUME")" ] || { echo "amorce : $VOLUME n'est pas un disque" >&2; exit 2; }
if [ -n "$(lsblk -nro MOUNTPOINT "$(readlink -f "$VOLUME")" | grep -v '^$' | grep -vx "$DONNEES" || true)" ] \
    || [ "$(lsblk -nro NAME "$(readlink -f "$VOLUME")" | wc -l)" -gt 1 ]; then
  echo "amorce : $VOLUME est monté ailleurs ou partitionné : refusé (ce n'est pas le volume des segments)" >&2; exit 2
fi
type_fs="$(blkid -s TYPE -o value "$VOLUME" || true)"
if [ -z "$type_fs" ]; then
  mkfs.ext4 -q -L "$ETIQUETTE" "$VOLUME"
elif [ "$type_fs" != ext4 ] || [ "$(blkid -s LABEL -o value "$VOLUME")" != "$ETIQUETTE" ]; then
  echo "amorce : $VOLUME porte déjà un système de fichiers ($type_fs) : refusé" >&2; exit 2
fi
install -d "$DONNEES"
grep -q "^LABEL=$ETIQUETTE " /etc/fstab || \
  echo "LABEL=$ETIQUETTE $DONNEES ext4 defaults,nofail,noatime,x-systemd.device-timeout=30s 0 2" >> /etc/fstab
systemctl daemon-reload
mountpoint -q "$DONNEES" || mount "$DONNEES"
mountpoint -q "$DONNEES" || { echo "amorce : $DONNEES non monté" >&2; exit 3; }
systemctl list-units --type=mount --all | grep -q 'srv-voilaclip-data.mount' || { echo "amorce : unité de montage absente" >&2; exit 3; }
# L'utilisateur des images (MediaMTX et VoilaClip) : 10001. Il écrit, lit et efface les segments.
chown 10001:10001 "$DONNEES"
install -d -o 10001 -g 10001 "$DONNEES/live"
install -d -m 750 -o 10001 -g 10001 /srv/voilaclip/mediamtx/certs

# ---- le tunnel de la base : connexion ENTRANTE de l'utilisateur `tunnel` (ouverte depuis le serveur de l'application),
# dont la clé n'autorise QUE le transfert inverse vers 127.0.0.1:5432. Sans session logind (règle PAM, comme la machine
# de calcul, essai réel du 17/11/2026) : la base reste joignable jusqu'à la fin d'une extinction.
id tunnel >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin tunnel
install -d -m 700 -o tunnel -g tunnel /home/tunnel/.ssh
cle_tunnel="$(tr -d '\r' < /root/tunnel.pub | head -1)"
case "$cle_tunnel" in ssh-ed25519\ *|ecdsa-sha2-*\ *) ;; *) echo "amorce : /root/tunnel.pub illisible" >&2; exit 2;; esac
printf 'restrict,port-forwarding,permitlisten="127.0.0.1:5432" %s\n' "$cle_tunnel" > /home/tunnel/.ssh/authorized_keys.neuf
install -m 600 -o tunnel -g tunnel /home/tunnel/.ssh/authorized_keys.neuf /home/tunnel/.ssh/authorized_keys
rm -f /home/tunnel/.ssh/authorized_keys.neuf
regle='session [success=1 default=ignore] pam_succeed_if.so quiet user = tunnel'
if ! grep -qxF "$regle" /etc/pam.d/common-session; then
  sed -i "0,/^session[[:space:]]\+optional[[:space:]]\+pam_systemd\.so/s//${regle}\n&/" /etc/pam.d/common-session
fi
grep -qxF "$regle" /etc/pam.d/common-session || { echo "amorce : règle PAM du tunnel non posée" >&2; exit 3; }

# ---- SRT : tampons UDP du noyau assez grands pour 8 envois à 12 Mb/s (sinon pertes de paquets à la réception).
printf 'net.core.rmem_max=8388608\nnet.core.wmem_max=8388608\n' > /etc/sysctl.d/60-voilaclip-direct.conf
sysctl -q --system >/dev/null

# ---- le dépôt : clés d'hôte de GitHub épinglées (mêmes que infra/calcul/amorce.sh, à recomparer avant l'amorce).
cat > /root/.ssh/known_hosts_github <<'CLES'
github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl
github.com ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjNuG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg=
CLES
chmod 600 /root/.ssh/known_hosts_github
export GIT_SSH_COMMAND="ssh -i /root/.ssh/voilaclip-depot -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts_github -o StrictHostKeyChecking=yes"
if [ ! -d /srv/voilaclip/depot/.git ]; then
  git clone -q --branch "$BRANCHE" git@github.com:ASpheres/voilaclip.git /srv/voilaclip/depot
fi
git -C /srv/voilaclip/depot fetch -q origin "$BRANCHE"
git -C /srv/voilaclip/depot -c advice.detachedHead=false checkout -q --force --detach "origin/$BRANCHE"
printf 'CALCUL_BRANCHE=%s\n' "$BRANCHE" > /etc/voilaclip/superviseur.env.neuf

change_mtx=0
change_direct=0
installer() {      # installer SOURCE CIBLE MODE VARIABLE : rien si la cible est déjà identique
  if ! cmp -s "$1" "$2"; then install -m "$3" "$1" "$2"; eval "$4=1"; fi
}
D=/srv/voilaclip/depot/infra
installer "$D/direct/mediamtx.yml" /etc/voilaclip/mediamtx.yml 644 change_mtx
installer "$D/direct/mtx-lancer.sh" /usr/local/bin/voilaclip-direct-mtx 755 change_mtx
installer "$D/direct/voilaclip-direct-mtx.service" /etc/systemd/system/voilaclip-direct-mtx.service 644 change_mtx
installer "$D/direct/certbot-deploy.sh" /usr/local/bin/voilaclip-direct-certificat 755 change_mtx
# Le superviseur est celui de la machine de calcul (il se tient ensuite à jour seul) ; seul le rôle change (unité).
installer "$D/calcul/superviseur.sh" /usr/local/bin/voilaclip-superviseur 755 change_direct
installer "$D/direct/voilaclip-direct.service" /etc/systemd/system/voilaclip-direct.service 644 change_direct
installer /etc/voilaclip/superviseur.env.neuf /etc/voilaclip/superviseur.env 600 change_direct
rm -f /etc/voilaclip/superviseur.env.neuf
systemctl daemon-reload
systemctl enable -q voilaclip-direct-mtx voilaclip-direct
if [ "$change_mtx" = 1 ] || ! systemctl is-active -q voilaclip-direct-mtx; then
  systemctl restart voilaclip-direct-mtx
  echo "amorce : MediaMTX (re)lancé"
fi
if [ "$change_direct" = 1 ] || ! systemctl is-active -q voilaclip-direct; then
  systemctl restart voilaclip-direct
  echo "amorce : service voilaclip-direct (re)lancé sur $(git -C /srv/voilaclip/depot rev-parse --short=12 HEAD)"
fi
echo "amorce : fini. Certificat : certbot certonly --standalone (README, « Certificat »)."
