#!/usr/bin/env bash
# superviseur.sh — tourne sur la MACHINE DE CALCUL (service systemd voilaclip-calcul), du démarrage à l'extinction.
# Mode d'emploi : infra/calcul/README.md.
#
# Boucle : mettre le dépôt sur le commit que le SITE fait tourner, construire l'image si elle n'existe pas, lancer
# les workers distants (ROLE=calcul). Le commit voulu est celui que le dernier worker distant a lu en base et écrit
# dans DONNEES/attendu (le site le publie au démarrage, avec l'empreinte de son code : voilaclip/calcul.py) ; à
# défaut (premier démarrage, site d'avant ce réglage), la tête de la branche CALCUL_BRANCHE (main par défaut, lue
# dans /etc/voilaclip/superviseur.env). Les workers sortent avec le code 75 quand le site a un autre code : on
# recommence sur le commit attendu. Le même 75 sur le même commit, de suite : pause doublée (jusqu'à 30 min), dit
# au journal. Code 78 : la machine est mal réglée (calcul.env), on ne reconstruit rien. Rien ici ne parle au
# fournisseur : l'allumage et l'extinction sont l'affaire de la garde (infra/calcul/garde.py).
set -u
DEPOT="${CALCUL_DEPOT:-/srv/voilaclip/depot}"
ENVIRONNEMENT="${CALCUL_ENV:-/etc/voilaclip/calcul.env}"   # secrets et réglages (root, 600) : jamais affichés
BRANCHE="${CALCUL_BRANCHE:-main}"
DONNEES="${CALCUL_DONNEES:-/srv/voilaclip/data}"
INSTALLE="${CALCUL_INSTALLE:-/usr/local/bin/voilaclip-superviseur}"
TOURS="${CALCUL_TOURS:-0}"                                  # essais : nombre de tours de boucle (0 : sans fin)
# Le même superviseur sert la machine « direct » (infra/direct/README.md) : rôle, nom du conteneur et options de
# construction se règlent par l'unité systemd ; les défauts sont ceux de la machine de calcul.
ROLE="${VOILACLIP_ROLE:-calcul}"
NOM="${VOILACLIP_NOM:-voilaclip-calcul}"
# TRANSCRIPTION_LOCALE=1 : les paquets de la transcription locale (requirements-calcul.txt), absents de l'image du site.
# Vide (machine « direct ») : l'image du site, telle quelle.
OPTIONS_IMAGE="${VOILACLIP_BUILD_ARGS---build-arg TRANSCRIPTION_LOCALE=1}"
# Le dépôt, par la clé de déploiement, contre les seules clés d'hôte de GitHub épinglées par amorce.sh.
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -i /root/.ssh/voilaclip-depot -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts_github -o StrictHostKeyChecking=yes}"
dire() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) superviseur : $*"; }
dormir() { sleep "$1" & wait $!; }
tour_fini() {      # essais (tests/test_calcul_infra.py) : sortir après CALCUL_TOURS tours
  if [ "$TOURS" -gt 0 ]; then TOURS=$((TOURS - 1)); [ "$TOURS" -eq 0 ] && exit "${1:-0}"; fi
  return 0
}

arreter() {
  dire "arrêt demandé : les workers rendent leurs tâches"
  docker stop --time 25 "$NOM" >/dev/null 2>&1
  exit 0
}
trap arreter TERM INT

# Le superviseur se tient à jour lui-même : une correction de ce script dans le dépôt est installée et reprise au
# tour suivant, sans relancer amorce.sh ni interrompre de tâche (aucun worker ne tourne à cet instant).
se_tenir_a_jour() {
  local neuf="$DEPOT/infra/calcul/superviseur.sh"
  if [ -f "$neuf" ] && [ -f "$INSTALLE" ] && ! cmp -s "$neuf" "$INSTALLE"; then
    if install -m 755 "$neuf" "$INSTALLE"; then
      dire "nouvelle version du superviseur installée : reprise"
      exec "$INSTALLE"
    fi
  fi
}

commit_attendu() {
  local valeur=""
  [ -f "$DONNEES/attendu" ] && valeur="$(tr -d '[:space:]' < "$DONNEES/attendu")"
  [[ "$valeur" =~ ^[0-9a-f]{7,40}$ ]] && echo "$valeur"
}

mkdir -p "$DONNEES"
chown 10001 "$DONNEES" 2>/dev/null || true      # l'utilisateur de l'image (voir le Dockerfile)
pause=20
dernier=""            # commit du dernier 75
while true; do
  voulu="$(commit_attendu)"
  if [ -n "$voulu" ]; then
    # Le commit exact du site : jamais la tête d'une branche que le site ne fait pas tourner (retour arrière,
    # déploiement raté, poussée pas encore déployée).
    if ! git -C "$DEPOT" cat-file -e "$voulu^{commit}" 2>/dev/null \
        && ! git -C "$DEPOT" fetch -q origin "$voulu" && ! git -C "$DEPOT" fetch -q origin "$BRANCHE"; then
      dire "dépôt injoignable : nouvel essai dans 60 s"; dormir 60; tour_fini 1; continue
    fi
    cible="$voulu"
  else
    if ! git -C "$DEPOT" fetch -q origin "$BRANCHE"; then
      dire "dépôt injoignable : nouvel essai dans 60 s"; dormir 60; tour_fini 1; continue
    fi
    cible="origin/$BRANCHE"
  fi
  if ! git -C "$DEPOT" -c advice.detachedHead=false checkout -q --force --detach "$cible"; then
    dire "commit $cible introuvable ou dépôt verrouillé : nouvel essai dans 60 s"
    rm -f "$DEPOT/.git/index.lock"
    if [ -n "$voulu" ]; then
      # Commit du site absent du dépôt (poussée forcée, autre branche) : sans workers lancés, personne ne réécrirait
      # « attendu », même après une nouvelle mise en production — on retombe sur la branche pour en relancer.
      rm -f "$DONNEES/attendu"
      dire "repli sur la branche $BRANCHE : ses workers liront le commit du site"
    fi
    dormir 60; tour_fini 1; continue
  fi
  se_tenir_a_jour
  commit="$(git -C "$DEPOT" rev-parse --short=12 HEAD)"
  image="$NOM:$commit"
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    dire "construction de l'image $image"
    construit=0
    # shellcheck disable=SC2086  # OPTIONS_IMAGE : plusieurs mots voulus
    docker build -q --force-rm --build-arg "SOURCE_COMMIT=$(git -C "$DEPOT" rev-parse HEAD)" \
      $OPTIONS_IMAGE -t "$image" "$DEPOT" >/dev/null && construit=1
    # Ménage, réussite ou non : conteneurs intermédiaires et couches orphelines d'une construction ratée.
    docker container prune -f >/dev/null 2>&1
    docker image prune -f >/dev/null 2>&1
    if [ "$construit" != 1 ]; then
      dire "construction en échec : nouvel essai dans 120 s"; dormir 120; tour_fini 1; continue
    fi
    # les anciennes images ne servent plus : on garde celle-ci et la précédente
    docker images "$NOM" --format '{{.Tag}} {{.CreatedAt}}' | sort -k2 -r | awk 'NR>2 {print $1}' \
      | while read -r vieux; do docker rmi -f "$NOM:$vieux" >/dev/null 2>&1; done
  fi
  docker rm -f "$NOM" >/dev/null 2>&1
  dire "workers distants lancés sur $commit"
  # réseau de l'hôte : la base est jointe par le tunnel (127.0.0.1:5432) ; aucun port n'est publié.
  docker run --name "$NOM" --rm --network host --env-file "$ENVIRONNEMENT" -e "ROLE=$ROLE" -e DATA_DIR=/data \
    -v "$DONNEES":/data --stop-timeout 25 "$image" &
  wait $!
  code=$?
  if [ "$code" -eq 75 ]; then
    if [ "$commit" = "$dernier" ] && [ "$(commit_attendu | cut -c1-12)" = "$(echo "${voulu:-}" | cut -c1-12)" ]; then
      [ "$pause" -lt 1800 ] && pause=$((pause * 2))
      dire "le site n'a toujours pas le code de $commit (attendu : $(commit_attendu || echo inconnu)) : pause de $pause s"
    else
      pause=20
      dire "le site a changé de code (attendu : $(commit_attendu || echo "inconnu, branche $BRANCHE")) : on le construit"
    fi
    dernier="$commit"
  elif [ "$code" -eq 78 ]; then
    pause=300
    dire "workers mal réglés (code 78, voir le journal du conteneur et calcul.env) : nouvel essai dans $pause s"
  else
    dire "workers arrêtés (code $code) : relance dans $pause s"
    [ "$pause" -lt 300 ] && pause=$((pause * 2))
  fi
  dormir "$pause"
  tour_fini "$code"
done
