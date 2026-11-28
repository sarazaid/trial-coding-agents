#!/usr/bin/env bash
# amorce.sh — UNE FOIS, sur la machine de calcul neuve (Ubuntu 24.04), en root. Rejouable sans dégât : le service
# n'est redémarré que si un fichier installé a changé (aucune tâche interrompue pour rien).
# Avant : /root/.ssh/voilaclip-depot (clé de déploiement du dépôt, lecture seule) et /etc/voilaclip/calcul.env
# (réglages et secrets, posés par l'opérateur sans jamais les afficher). Ce script arrive sur la machine par scp
# (rebond par le serveur de l'application). Voir infra/calcul/README.md.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
BRANCHE="${CALCUL_BRANCHE:-main}"
apt-get update -qq
apt-get install -y -qq docker.io docker-buildx git ca-certificates >/dev/null
install -d -m 700 /etc/voilaclip /root/.ssh
install -d /srv/voilaclip /srv/voilaclip/data
[ -s /root/.ssh/voilaclip-depot ] || { echo "amorce : clé de déploiement absente (/root/.ssh/voilaclip-depot)" >&2; exit 2; }
[ -s /etc/voilaclip/calcul.env ] || { echo "amorce : /etc/voilaclip/calcul.env absent" >&2; exit 2; }
chmod 600 /root/.ssh/voilaclip-depot /etc/voilaclip/calcul.env
# Le tunnel vers la base est une connexion SSH ENTRANTE de l'utilisateur `tunnel` (ouverte depuis le serveur de
# l'application). Sans session logind, elle reste dans le groupe de ssh.service (KillMode=process) jusqu'à la toute
# fin de l'extinction : les workers ont encore la base pour rendre leurs tâches. Essai réel du 17/11/2026 : avec une
# session, systemd la fermait au premier instant de l'extinction (« tâche non rendue (OperationalError) »), et les
# tâches n'étaient reprises que 3 min 30 plus tard, au verrou expiré. Vaut pour les connexions ouvertes ensuite.
regle='session [success=1 default=ignore] pam_succeed_if.so quiet user = tunnel'
if ! grep -qxF "$regle" /etc/pam.d/common-session; then
  sed -i "0,/^session[[:space:]]\+optional[[:space:]]\+pam_systemd\.so/s//${regle}\n&/" /etc/pam.d/common-session
fi
grep -qxF "$regle" /etc/pam.d/common-session || { echo "amorce : règle PAM du tunnel non posée" >&2; exit 3; }
# Clés d'hôte de GitHub épinglées (ed25519 et ECDSA, publiées dans la documentation de GitHub, « GitHub's SSH key
# fingerprints », et sur https://api.github.com/meta) : jamais de confiance au premier contact pour le dépôt dont
# la machine construit et exécute le code. À recomparer avant l'amorce (README) ; une clé changée : la connexion
# échoue, rien n'est construit.
cat > /root/.ssh/known_hosts_github <<'CLES'
github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl
github.com ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjNuG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg=
CLES
chmod 600 /root/.ssh/known_hosts_github
# Options passées en ligne de commande : elles priment sur /root/.ssh/config (où une amorce d'avant avait pu écrire
# une confiance au premier contact). Le superviseur fait de même.
export GIT_SSH_COMMAND="ssh -i /root/.ssh/voilaclip-depot -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts_github -o StrictHostKeyChecking=yes"
if [ ! -d /srv/voilaclip/depot/.git ]; then
  git clone -q --branch "$BRANCHE" git@github.com:ASpheres/voilaclip.git /srv/voilaclip/depot
fi
git -C /srv/voilaclip/depot fetch -q origin "$BRANCHE"
git -C /srv/voilaclip/depot -c advice.detachedHead=false checkout -q --force --detach "origin/$BRANCHE"
# La branche de repli, pour le service (le superviseur suit sinon le commit publié par le site).
printf 'CALCUL_BRANCHE=%s\n' "$BRANCHE" > /etc/voilaclip/superviseur.env.neuf
change=0
installer() {      # installer SOURCE CIBLE MODE : rien si la cible est déjà identique
  if ! cmp -s "$1" "$2"; then install -m "$3" "$1" "$2"; change=1; fi
}
# Le superviseur est COPIÉ hors du dépôt (un script ne se réécrit pas en marche) ; il se tient ensuite à jour seul.
installer /srv/voilaclip/depot/infra/calcul/superviseur.sh /usr/local/bin/voilaclip-superviseur 755
installer /srv/voilaclip/depot/infra/calcul/voilaclip-calcul.service /etc/systemd/system/voilaclip-calcul.service 644
installer /etc/voilaclip/superviseur.env.neuf /etc/voilaclip/superviseur.env 600
rm -f /etc/voilaclip/superviseur.env.neuf
systemctl daemon-reload
systemctl enable -q voilaclip-calcul
if [ "$change" = 1 ] || ! systemctl is-active -q voilaclip-calcul; then
  systemctl restart voilaclip-calcul
  echo "amorce : service voilaclip-calcul (re)lancé sur $(git -C /srv/voilaclip/depot rev-parse --short=12 HEAD)"
else
  echo "amorce : rien n'a changé, le service continue"
fi
