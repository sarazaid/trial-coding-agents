#!/usr/bin/env bash
# essai-faux-obs.sh — ESSAI RÉEL de la réception du direct, sur le serveur de développement (jamais la production).
#
#   bash infra/direct/essai-faux-obs.sh            depuis la racine du dépôt (/srv/work/vc-direct)
#
# Ce qui tourne, tout en local et effacé à la fin : une base Postgres jetable ; MediaMTX par mtx-lancer.sh (le vrai
# lanceur de la machine, ports sur 127.0.0.1, réseau pont à part) ; le site (uvicorn sur la passerelle de ce réseau,
# jamais sur une adresse publique) et ses workers ; la machine « direct » (ROLE=direct) ; un faux worker de la machine
# de calcul (--distant). Stockage : le bucket de PRÉPROD sous S3_PREFIXE=essais/vc-direct/ (~/.vc-s3.env), effacé.
# Faux OBS : ffmpeg -re qui pousse un extrait (copie, sans réencodage) en RTMP, SRT et RTMPS.
# Rien n'est envoyé à une vraie boîte : aucune clé d'envoi d'e-mails n'est posée. La passerelle (juge des moments)
# n'est appelée que si JUGE=1 (~/.bench-voilaclip.env, quelques appels).
# Résultat : $ESSAI/resultats.txt (une ligne OK / ÉCHEC par contrôle) et $ESSAI/journaux/.
set -uo pipefail
RACINE="$(cd "$(dirname "$0")/../.." && pwd)"
ESSAI="${ESSAI_DIR:-/tmp/vc-direct/essai}"
PY="${PY:-/srv/cache/venv/bin/python}"
VIDEO="${VIDEO:-/srv/work/bench/kacky-2011/extrait.mp4}"
BASE="${ESSAI_BASE:-vc_direct_essai}"
PORT="${ESSAI_PORT:-18741}"
RESEAU=vc-direct-essai
SOUSRESEAU=172.31.250.0/24
HOTE=172.31.250.1
P_RTMP=11935; P_RTMPS=11936; P_SRT=18890; P_API=19997
MTX=vc-direct-mtx
R="$ESSAI/resultats.txt"
J="$ESSAI/journaux"
PIDS=()

ok() { echo "OK     $*" | tee -a "$R"; }
ko() { echo "ÉCHEC  $*" | tee -a "$R"; }
note() { echo "NOTE   $*" | tee -a "$R"; }
verifier() { if [ "$1" = 1 ] || [ "$1" = "True" ]; then ok "$2"; else ko "$2"; fi; }

nettoyer() {
  echo "== ménage"
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
  sleep 3
  for p in "${PIDS[@]}"; do kill -9 "$p" 2>/dev/null; done
  docker rm -f "$MTX" >/dev/null 2>&1
  docker network rm "$RESEAU" >/dev/null 2>&1
  if [ -f "$ESSAI/env.commun" ]; then
    ( set -a; . "$ESSAI/env.commun"; set +a; DATA_DIR="$ESSAI/site" "$PY" - <<'PYEOF'
from voilaclip import config, storage
assert config.settings.s3_prefixe == "essais/vc-direct/", "préfixe d'essai inattendu : rien n'est effacé"
n = sum(1 for _ in storage.objets().lister(""))      # sous S3_PREFIXE seulement (essais/vc-direct/)
storage.objets().supprimer_prefixe("")
print(f"stockage : {n} objet(s) d'essai effacé(s) sous essais/vc-direct/")
PYEOF
    ) 2>&1 | tail -1
  fi
  PGPASSWORD=dev psql -h 127.0.0.1 -U postgres -qc "DROP DATABASE IF EXISTS $BASE" >/dev/null 2>&1
  cp "$R" "/tmp/vc-direct-resultats.txt" 2>/dev/null
  rm -rf "$ESSAI"
  echo "ménage fait (résultats gardés dans /tmp/vc-direct-resultats.txt)"
}
trap nettoyer EXIT

rm -rf "$ESSAI"
mkdir -p "$ESSAI"/{site,direct/live,calcul,certs} "$J"
: > "$R"
[ -s "$VIDEO" ] || { ko "vidéo d'essai absente : $VIDEO"; exit 2; }
[ -s "$HOME/.vc-s3.env" ] || { ko "~/.vc-s3.env absent"; exit 2; }

# ---- base jetable, réglages communs (aucun secret affiché : le secret du récepteur est tiré pour l'essai)
PGPASSWORD=dev psql -h 127.0.0.1 -U postgres -qc "DROP DATABASE IF EXISTS $BASE" >/dev/null 2>&1
PGPASSWORD=dev psql -h 127.0.0.1 -U postgres -qc "CREATE DATABASE $BASE" >/dev/null || { ko "base jetable"; exit 2; }
SECRET="$(openssl rand -hex 24)"
umask 077
{
  echo "DATABASE_URL=postgresql+psycopg://postgres:dev@127.0.0.1:5432/$BASE"
  echo "VOILACLIP_ENV=dev"
  echo "LIVE_HOOK_SECRET=$SECRET"
  echo "LIVE_HOST=127.0.0.1"
  echo "DIRECT=distant"
  echo "DIRECT_RTMPS=1"
  echo "CALCUL=1"
  echo "STOCKAGE=objet"
  echo "S3_PREFIXE=essais/vc-direct/"
  echo "CACHE_MAX_GO=5"
  echo "MIN_FREE_GB=5"
  echo "FORWARDED_ALLOW_IPS=127.0.0.1"
  echo "TRANSCRIBE_BACKEND=none"
  echo "MOMENTS_PAROLE=0"
  echo "PLANCHE=0"
  echo "SEMANTIC_JUDGE=0"
  echo "REVENUEOS_API_KEY="
  echo "WORKER_POLL_SECONDS=1"
  sed -n 's/^\(S3_[A-Z_]*\)=/\1=/p' "$HOME/.vc-s3.env"
} > "$ESSAI/env.commun"
echo "MTX_AUTHHTTPADDRESS=http://mediamtx:$SECRET@$HOTE:$PORT/api/live/auth" > "$ESSAI/mediamtx.env"
umask 022
lancer() {      # lancer NOM DONNEES commande… : processus de l'essai, journal dans $J/NOM.log
  local nom="$1" donnees="$2"; shift 2
  ( set -a; . "$ESSAI/env.commun"; set +a; export DATA_DIR="$donnees"; cd "$RACINE" && exec "$@" ) \
    > "$J/$nom.log" 2>&1 &
  DERNIER=$!
  PIDS+=("$DERNIER")
}
py() {          # py DONNEES : script Python sur la base de l'essai (stdin)
  ( set -a; . "$ESSAI/env.commun"; set +a; export DATA_DIR="$1"; cd "$RACINE" && "$PY" - )
}

# ---- certificat de test (RTMPS), réseau pont, MediaMTX par le vrai lanceur
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=essai-1" -keyout "$ESSAI/certs/privkey.pem" \
  -out "$ESSAI/certs/fullchain.pem" >/dev/null 2>&1
docker network create --subnet "$SOUSRESEAU" "$RESEAU" >/dev/null || { ko "réseau pont"; exit 2; }
export MTX_NOM=$MTX MTX_RESEAU=$RESEAU MTX_PUBLIER=127.0.0.1: MTX_PORT_RTMP=$P_RTMP MTX_PORT_RTMPS=$P_RTMPS \
  MTX_PORT_SRT=$P_SRT MTX_PORT_API=$P_API MTX_CONF="$RACINE/infra/direct/mediamtx.yml" MTX_ENV="$ESSAI/mediamtx.env" \
  MTX_CERTS="$ESSAI/certs" MTX_DONNEES="$ESSAI/direct/live" MTX_UTILISATEUR="$(id -u):$(id -g)"
bash "$RACINE/infra/direct/mtx-lancer.sh" > "$J/mediamtx.log" 2>&1 &
PIDS+=("$!")

# ---- le site (sur la passerelle du réseau pont : joignable de MediaMTX et de cette machine seulement), ses workers
lancer site "$ESSAI/site" "$PY" -m uvicorn voilaclip.web.app:app --host "$HOTE" --port "$PORT" --proxy-headers \
  --forwarded-allow-ips 127.0.0.1
SITE_PID=$DERNIER
for i in $(seq 1 60); do curl -fs "http://$HOTE:$PORT/sante" >/dev/null 2>&1 && break; sleep 1; done
curl -fs "http://$HOTE:$PORT/sante" >/dev/null && ok "site démarré (base jetable, schéma créé)" || { ko "site"; exit 3; }
lancer monteur "$ESSAI/site" "$PY" -m voilaclip.worker --kinds render
lancer reste "$ESSAI/site" "$PY" -m voilaclip.worker --sauf ingest,analyze,render,live_tick,live_finish
# ---- la machine « direct » et le faux worker de la machine de calcul
lancer direct "$ESSAI/direct" env ROLE=direct DIRECT_API="http://127.0.0.1:$P_API" WORKERS_DIRECT=2 "$PY" -m voilaclip.serve
DIRECT_PID=$DERNIER
if [ "${JUGE:-0}" = 1 ] && [ -s "$HOME/.bench-voilaclip.env" ]; then
  lancer calcul "$ESSAI/calcul" bash -c "set -a; . $HOME/.bench-voilaclip.env; set +a; export SEMANTIC_JUDGE=1 BASE_URL=https://essai.voilaclip.invalid; exec $PY -m voilaclip.worker --distant --kinds analyze,live_finish"
else
  lancer calcul "$ESSAI/calcul" env BASE_URL=https://essai.voilaclip.invalid "$PY" -m voilaclip.worker --distant --kinds analyze,live_finish
fi
for i in $(seq 1 60); do curl -fs "http://127.0.0.1:$P_API/v3/paths/list" >/dev/null 2>&1 && break; sleep 1; done
curl -fs "http://127.0.0.1:$P_API/v3/paths/list" >/dev/null && ok "MediaMTX démarré (image épinglée, lecture seule, uid de l'essai)" \
  || { ko "MediaMTX"; tail -5 "$J/mediamtx.log"; exit 3; }
grep -q "RTMPS coupé" "$J/mediamtx.log" && ko "RTMPS coupé malgré le certificat" || ok "RTMPS ouvert (certificat de test)"

# ---- les espaces d'essai (adresses d'exemple, jamais une vraie boîte) et leurs clés (jetables, jamais affichées)
py "$ESSAI/site" > "$ESSAI/espaces" <<'PYEOF'
from voilaclip import db, live, services
from voilaclip.models import Account
with db.session() as s:
    for nom in ("rtmp", "srt", "rtmps", "coupe", "heures", "debit", "plein", "refus", "vol", "flux1", "flux2", "muet"):
        acc = s.get(Account, services.login_user(s, email=f"essai-direct-{nom}@example.com", name=f"Essai {nom}").account_id)
        acc.settings = {**(acc.settings or {}), "heures_illimitees": True}
        chemin, cle = live.new_stream_key(s, acc)
        print(nom, acc.id, chemin, cle)
PYEOF
chmod 600 "$ESSAI/espaces"
compte() { awk -v n="$1" '$1==n {print $2}' "$ESSAI/espaces"; }
chemin() { awk -v n="$1" '$1==n {print $3}' "$ESSAI/espaces"; }
cle() { awk -v n="$1" '$1==n {print $4}' "$ESSAI/espaces"; }
rtmp() { echo "rtmp://127.0.0.1:$P_RTMP/$(chemin "$1")?user=obs&pass=${2:-$(cle "$1")}"; }
pousser() {     # pousser NOM DÉBUT DURÉE URL FORMAT : faux OBS en fond, PID dans $ESSAI/pid.NOM
  ffmpeg -hide_banner -loglevel error -re -ss "$2" -t "$3" -i "$VIDEO" -c copy -f "$5" "$4" \
    > "$J/obs-$1.log" 2>&1 &
  echo $! > "$ESSAI/pid.$1"
}
vivant() { kill -0 "$(cat "$ESSAI/pid.$1" 2>/dev/null)" 2>/dev/null; }
refus_de() {    # la raison du dernier refus noté à l'espace
  ID="$(compte "$1")" py "$ESSAI/site" <<'PYEOF'
import os
from voilaclip import db
from voilaclip.models import Account
with db.session() as s:
    print(((s.get(Account, os.environ["ID"]).settings or {}).get("live") or {}).get("dernier_refus", {}).get("raison", ""))
PYEOF
}
ok "12 espaces d'essai créés, une clé de diffusion chacun"
temoin_age() {  # âge (s) du témoin de la machine « direct » (999 : aucun)
  py "$ESSAI/site" <<'PYEOF'
from voilaclip import db, direct, live
with db.session() as s:
    vu = direct._instant(direct.temoin(s).get("vu_le"))
    print(int((live.now() - vu).total_seconds()) if vu else 999)
PYEOF
}
for i in $(seq 1 30); do [ "$(temoin_age)" -lt 60 ] && break; sleep 2; done      # sans témoin, tout est refusé
verifier "$([ "$(temoin_age)" -lt 60 ] && echo 1)" "témoin de la machine « direct » écrit (sans lui, la réception refuse tout)"

# ---- 1. refus
code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://$HOTE:$PORT/api/live/auth" -H 'Content-Type: application/json' \
  -d "{\"path\":\"$(chemin refus)\",\"password\":\"$(cle refus)\",\"action\":\"publish\"}")
verifier "$([ "$code" = 403 ] && echo 1)" "appel d'autorisation sans le secret du récepteur : $code (403 attendu)"
timeout 20 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp refus mauvaise-cle)" \
  > "$J/obs-mauvaise-cle.log" 2>&1
verifier "$([ $? -ne 0 ] && echo 1)" "publication RTMP avec une mauvaise clé refusée par MediaMTX"
verifier "$([ "$(refus_de refus)" = cle ] && echo 1)" "refus noté à l'espace : « $(refus_de refus) » (cle attendu)"
py "$ESSAI/site" <<PYEOF
from voilaclip import db
from voilaclip.models import Account, Source
with db.session() as s:
    acc = s.get(Account, "$(compte heures)")
    acc.settings = {k: v for k, v in acc.settings.items() if k != "heures_illimitees"}
    acc.plan = "essai"
    s.add(Source(account_id=acc.id, kind="upload", status="ready", duration=500 * 3600, file_path="x"))
PYEOF
timeout 20 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp heures)" > "$J/obs-heures.log" 2>&1
verifier "$([ $? -ne 0 ] && [ "$(refus_de heures)" = heures ] && echo 1)" "heures du mois épuisées : publication refusée (« $(refus_de heures) »)"

# ---- 2. quatre envois en même temps : RTMP (avec coupure), SRT, RTMPS (certificat changé), clé coupée en plein envoi
T0=$(date +%s)
pousser rtmp 30 180 "$(rtmp rtmp)" flv
pousser srt 300 180 "srt://127.0.0.1:$P_SRT?streamid=publish:$(chemin srt):obs:$(cle srt)&pkt_size=1316&latency=200000" mpegts
pousser rtmps 600 180 "rtmps://127.0.0.1:$P_RTMPS/$(chemin rtmps)?user=obs&pass=$(cle rtmps)" flv
pousser coupe 900 180 "$(rtmp coupe)" flv
sleep 20
# Chaque envoi est lié à SA connexion (identifiant de MediaMTX = celui de /v3/paths/list) : aucun n'est arrêté.
verifier "$([ -z "$(refus_de rtmp)$(refus_de srt)$(refus_de rtmps)" ] && vivant rtmp && vivant srt && vivant rtmps && echo 1)" \
  "RTMP, SRT et RTMPS reçus sans arrêt : la connexion autorisée est bien celle que le veilleur lit"
timeout 15 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp rtmp)" > "$J/obs-second.log" 2>&1
verifier "$([ $? -ne 0 ] && echo 1)" "second éditeur sur un chemin occupé refusé"
timeout 15 ffmpeg -hide_banner -loglevel error -i "$(rtmp rtmp)" -t 3 -f null - > "$J/obs-lecture.log" 2>&1
verifier "$([ $? -ne 0 ] && echo 1)" "lecture du flux depuis l'extérieur refusée"
: > "$J/charge.txt"
echo "debut $(date -u +%H:%M:%S)" >> "$J/charge.txt"
for i in $(seq 1 16); do        # 160 s de mesures : CPU et mémoire de MediaMTX et de la machine « direct »
  { docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' "$MTX"
    liste="$DIRECT_PID$(pgrep -P "$DIRECT_PID" | sed 's/^/,/' | tr -d '\n')"
    top -b -n 2 -d 3 -p "$liste" | awk '/^ *PID/ {n++} n==2 && $1 ~ /^[0-9]+$/ {printf "direct pid=%s cpu=%s%% rss=%dMo\n", $1, $9, $6/1024}'
    echo "charge $(cut -d' ' -f1-3 /proc/loadavg)"; } >> "$J/charge.txt" 2>/dev/null
  if [ "$i" = 4 ]; then           # à +60 s : la clé de « coupe » est coupée ; le certificat RTMPS est remplacé
    ID="$(compte coupe)" py "$ESSAI/site" <<'PYEOF'
import os
from voilaclip import db, live
from voilaclip.models import Account
with db.session() as s:
    live.cut_stream_key(s, s.get(Account, os.environ["ID"]))
PYEOF
    COUPE_LE=$(date +%s)
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=essai-2" -keyout "$ESSAI/certs/.k" -out "$ESSAI/certs/.c" >/dev/null 2>&1
    mv -f "$ESSAI/certs/.c" "$ESSAI/certs/fullchain.pem"; mv -f "$ESSAI/certs/.k" "$ESSAI/certs/privkey.pem"
  fi
  if [ "$i" = 6 ]; then           # à +80 s : « !clip » du streamer RTMP (le moment, 8 s avant)
    ID="$(compte rtmp)" py "$ESSAI/site" <<'PYEOF'
import os
from voilaclip import db
from voilaclip.models import Marker, now
with db.session() as s:
    s.add(Marker(account_id=os.environ["ID"], at=now(), origin="chat", label="essai"))
PYEOF
  fi
  if [ -n "${COUPE_LE:-}" ] && [ -z "${COUPE_VU:-}" ] && ! vivant coupe; then COUPE_VU=$(( $(date +%s) - COUPE_LE )); fi
  sleep 4
done
echo "fin $(date -u +%H:%M:%S)" >> "$J/charge.txt"
verifier "$([ -n "${COUPE_VU:-}" ] && [ "${COUPE_VU:-999}" -le 60 ] && [ "$(refus_de coupe)" = cle ] && echo 1)" \
  "clé coupée en plein envoi : envoi arrêté en ${COUPE_VU:-?} s (≤ 60 s attendu), raison « $(refus_de coupe) »"
grep -qi "certificate" "$J/mediamtx.log" && note "MediaMTX, certificat : $(grep -i certificate "$J/mediamtx.log" | tail -1 | cut -c1-160)"
# Coupure d'OBS (RTMP et SRT finissent à 180 s) et MediaMTX redémarré pendant le silence : chaque reprise, moins de
# 5 min plus tard, doit continuer la MÊME vidéo.
while vivant rtmp || vivant srt || vivant rtmps; do sleep 2; done
COUPURE=$(date +%s)
docker restart "$MTX" >/dev/null 2>&1 || true
sleep 6
if ! curl -fs "http://127.0.0.1:$P_API/v3/paths/list" >/dev/null 2>&1; then
  bash "$RACINE/infra/direct/mtx-lancer.sh" >> "$J/mediamtx.log" 2>&1 &
  PIDS+=("$!"); sleep 8
fi
curl -fs "http://127.0.0.1:$P_API/v3/paths/list" >/dev/null 2>&1 && note "MediaMTX redémarré pendant le silence" \
  || ko "MediaMTX ne repart pas après son redémarrage"
while [ $(( $(date +%s) - COUPURE )) -lt 20 ]; do sleep 1; done
pousser rtmp 210 150 "$(rtmp rtmp)" flv
pousser srt 480 60 "srt://127.0.0.1:$P_SRT?streamid=publish:$(chemin srt):obs:$(cle srt)&pkt_size=1316&latency=200000" mpegts
verifier "$(grep -q . "$J/obs-rtmps.log" && echo 0 || echo 1)" "RTMPS : 180 s envoyées sans erreur côté OBS malgré le certificat remplacé à +60 s"

# ---- 3. pendant le live : segments rangés au fil de l'eau, disque allégé, short sorti
sleep 45
py "$ESSAI/direct" > "$ESSAI/pendant.txt" <<PYEOF
from voilaclip import config, db, live, storage
from voilaclip.models import Account, Moment, Short, Source
with db.session() as s:
    acc = s.get(Account, "$(compte rtmp)")
    src = s.get(Source, (acc.settings.get("live") or {}).get("current") or "")
    if src is None:
        print("live_absent 1"); raise SystemExit
    info = src.analysis["live"]
    table, plages = info["segments"], info.get("plages") or []
    resumes = sum(int(p[3]) for p in plages)            # segments rangés, partis du disque, résumés en plages
    ranges = sum(1 for g in table.values() if g.get("ok")) + resumes
    prefixe = f"comptes/{acc.id}/{src.id}/live/"
    dans_stockage = sum(1 for _ in storage.lister(prefixe))
    dossier = config.settings.data_dir / "live" / "$(chemin rtmp)"     # MediaMTX : l'en-cours, les finis pas encore pris
    abri = live.abri(src.id)                                             # hors de la vue de MediaMTX
    locaux = len(list(dossier.glob("*.mp4"))) + len(list(abri.glob("*.mp4")))
    # Derrière la fenêtre relue (120 s de contexte + 60 s gardées), un segment rangé ne doit plus être sur le disque.
    borne = float(info.get("until") or 0) - 180
    derriere = sum(1 for nom, g in table.items() if g.get("ok") and g["r"] + g["d"] < borne
                   and ((abri / nom).exists() or (dossier / nom).exists()))
    effaces = resumes + sum(1 for nom, g in table.items() if g.get("ok") and not (abri / nom).exists())
    moments = s.query(Moment).filter(Moment.source_id == src.id, Moment.origin == "live").count()
    shorts = s.query(Short).filter(Short.source_id == src.id).all()
    ordre = live.chronologie(info)
    trou = max([b["t"] - a["t"] - a["d"] for a, b in zip(ordre, ordre[1:])] or [0.0])
    print("segments", len(table) + resumes, "ranges", ranges, "stockage", dans_stockage, "locaux", locaux,
          "moments", moments, "shorts", len(shorts), "prets", sum(1 for x in shorts if x.status == "ready"),
          "trou", round(trou, 1), "derriere", derriere, "effaces", effaces, "plages", len(plages))
PYEOF
cat "$ESSAI/pendant.txt"
lire() { tr ' ' '\n' < "$ESSAI/pendant.txt" | awk -v k="$1" 'p {print; exit} $0==k {p=1}'; }
verifier "$([ "$(lire ranges)" -gt 10 ] && [ "$(lire ranges)" = "$(lire stockage)" ] && echo 1)" \
  "segments rangés au fil de l'eau : $(lire ranges) rangés sur $(lire segments), $(lire stockage) dans le stockage"
verifier "$([ "$(lire derriere)" = 0 ] && [ "$(lire locaux)" -le 26 ] && echo 1)" \
  "disque de la réception allégé : $(lire effaces) rangé(s) déjà effacé(s), aucun derrière la fenêtre ($(lire derriere)), $(lire locaux) sur le disque (fenêtre de 180 s + passages)"
verifier "$(awk -v t="$(lire trou)" 'BEGIN{print (t>=15)?1:0}')" "coupure d'OBS : trou de $(lire trou) s à l'horloge, même vidéo"
verifier "$([ "$(lire moments)" -ge 1 ] && echo 1)" "moment(s) du direct trouvé(s) pendant le live : $(lire moments)"
for i in $(seq 1 60); do       # le montage du short du direct, par le monteur du site (2 à 12 min)
  n=$(ID="$(compte rtmp)" py "$ESSAI/site" <<'PYEOF'
import os
from voilaclip import db
from voilaclip.models import Short
with db.session() as s:
    print(s.query(Short).filter(Short.account_id == os.environ["ID"], Short.status == "ready").count())
PYEOF
)
  [ "${n:-0}" -ge 1 ] && break; sleep 10
done
verifier "$([ "${n:-0}" -ge 1 ] && echo 1)" "short du direct monté pendant le live : $n prêt(s)"

# ---- 4. fin des lives : 60 s « coupé », 5 min « fini », dernier passage, recollage sur la machine de calcul, analyse
while vivant rtmp || vivant srt; do sleep 5; done
FIN=$(date +%s)
echo "attente de la fin des lives (5 min de silence), puis du recollage et de l'analyse…"
for i in $(seq 1 150); do
  py "$ESSAI/site" > "$ESSAI/fin.txt" <<PYEOF
from voilaclip import db
from voilaclip.models import Account, Source
with db.session() as s:
    for nom, ident in (("rtmp", "$(compte rtmp)"), ("srt", "$(compte srt)"), ("rtmps", "$(compte rtmps)")):
        lives = s.query(Source).filter(Source.account_id == ident, Source.kind == "obs_live").all()
        for src in lives:
            info = src.analysis.get("live") or {}
            print(nom, len(lives), src.status, round(src.duration or 0, 1), round(info.get("duree") or 0, 1),
                  bool(info.get("range_le")), bool(info.get("fini_le")), src.file_path or "-")
PYEOF
  if awk '{ if ($3 != "ready" && $3 != "rendering") pas=1 } END { exit pas }' "$ESSAI/fin.txt" && [ -s "$ESSAI/fin.txt" ]; then break; fi
  sleep 20
done
cat "$ESSAI/fin.txt"
note "fin du live déclarée puis analysée $(( ($(date +%s) - FIN) / 60 )) min après le dernier envoi"
while read -r nom n statut duree duree_segs range fini fichier; do
  verifier "$([ "$n" = 1 ] && echo 1)" "$nom : une seule vidéo pour l'envoi (reprises rattachées) : $n"
  verifier "$([ "$range" = True ] && [ "$fini" = True ] && echo 1)" "$nom : dernier passage fait, vidéo recollée sur la machine de calcul"
  verifier "$(awk -v a="$duree" -v b="$duree_segs" 'BEGIN{d=a-b; if(d<0)d=-d; print (d<=2 && a>0)?1:0}')" \
    "$nom : durée de source.mp4 $duree s pour $duree_segs s de segments (±2 s)"
  verifier "$([ "$statut" = ready ] || [ "$statut" = rendering ] && echo 1)" "$nom : analyse complète faite (état « $statut »)"
done < "$ESSAI/fin.txt"
verifier "$(awk '$1=="rtmps" && $5>=170 {v=1} END {print v+0}' "$ESSAI/fin.txt")" \
  "RTMPS : le live reçu fait $(awk '$1=="rtmps" {print $5}' "$ESSAI/fin.txt") s (180 s envoyées, certificat changé en cours)"
py "$ESSAI/calcul" <<PYEOF | tee -a "$R"
from voilaclip import db
from voilaclip.models import Job, Moment, Source
with db.session() as s:
    src = s.query(Source).filter(Source.account_id == "$(compte rtmp)", Source.kind == "obs_live").one()
    moments = s.query(Moment).filter(Moment.source_id == src.id).all()
    pics = sorted(m.peak for m in moments)
    doublons = sum(1 for a, b in zip(pics, pics[1:]) if b - a < 5)
    print(f"NOTE   rtmp : {len(pics)} moment(s) dont {sum(1 for m in moments if m.origin == 'live')} du direct, "
          f"{doublons} paire(s) de pics à moins de 5 s ; source.mp4 {src.width}x{src.height} à {src.fps:.0f} i/s")
    menage = [j for j in s.query(Job).filter(Job.kind == "live_menage").all() if (j.payload or {}).get("source_id") == src.id]
    print(f"NOTE   ménage des segments prévu le {menage[0].run_after:%d/%m %H:%M} UTC (24 h)" if menage else
          "ÉCHEC  aucun ménage des segments prévu")
PYEOF
restes=$(find "$ESSAI/direct/live-recu" -name '*.mp4' 2>/dev/null | wc -l)
verifier "$([ "$restes" = 0 ] && echo 1)" "abri de la machine « direct » vidé après les derniers passages ($restes segment(s) restant(s))"
verifier "$(grep -c 'tâche live_finish .* faite' "$J/calcul.log" | awk '{print ($1>=1)?1:0}')" \
  "live_finish fait par le faux worker de la machine de calcul ($(grep -c 'tâche live_finish .* faite' "$J/calcul.log"))"
verifier "$(grep -c 'tâche analyze .* faite' "$J/calcul.log" | awk '{print ($1>=1)?1:0}')" \
  "analyse faite sur la machine de calcul, pas sur le site ($(grep -c 'tâche analyze .* faite' "$J/site.log" "$J/reste.log" "$J/monteur.log" | awk -F: '{s+=$2} END {print s+0}') sur le site)"

# ---- 5. ménage à 24 h (avancé) : les segments rangés partent, source.mp4 reste
py "$ESSAI/site" <<PYEOF | tee -a "$R"
from voilaclip import db, live, storage
from voilaclip.models import Source
with db.session() as s:
    src = s.query(Source).filter(Source.account_id == "$(compte rtmp)", Source.kind == "obs_live").one()
prefixe = f"comptes/{src.account_id}/{src.id}/live/"
avant = len(storage.lister(prefixe))
live.live_menage({"source_id": src.id})
apres = len(storage.lister(prefixe))
reste = storage.dans_objet(src.file_path)
print(("OK    " if avant > 0 and apres == 0 and reste else "ÉCHEC ") + f" ménage : {avant} segment(s) rangé(s) → {apres}, source.mp4 gardée : {reste}")
PYEOF

# ---- 6. limites par réglage abaissé (aucun système de fichiers en boucle sans root) : débit, disque plein
relancer_direct() {
  kill "$DIRECT_PID" 2>/dev/null; sleep 8
  lancer "direct-$1" "$ESSAI/direct" env ROLE=direct DIRECT_API="http://127.0.0.1:$P_API" WORKERS_DIRECT=1 "$@" "$PY" -m voilaclip.serve
  DIRECT_PID=$DERNIER; sleep 12
}
relancer_direct DIRECT_DEBIT_MAX_MBPS=5
pousser debit 1200 120 "$(rtmp debit)" flv
DEB=$(date +%s); while vivant debit && [ $(( $(date +%s) - DEB )) -lt 110 ]; do sleep 2; done
DUREE_DEBIT=$(( $(date +%s) - DEB ))
verifier "$([ "$DUREE_DEBIT" -lt 110 ] && [ "$(refus_de debit)" = debit ] && echo 1)" \
  "débit au-delà du plafond (7,4 Mb/s pour 5) : envoi arrêté après $DUREE_DEBIT s, raison « $(refus_de debit) »"
timeout 15 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp debit)" > /dev/null 2>&1
verifier "$([ $? -ne 0 ] && echo 1)" "reconnexion refusée pendant le blocage (débit)"
relancer_direct DIRECT_SEUIL_EXPULSION=0.05
pousser plein 1400 60 "$(rtmp plein)" flv
DEB=$(date +%s); while vivant plein && [ $(( $(date +%s) - DEB )) -lt 50 ]; do sleep 1; done
verifier "$([ $(( $(date +%s) - DEB )) -lt 50 ] && [ "$(refus_de plein)" = plein ] && echo 1)" \
  "disque au-delà du seuil d'expulsion : envoi arrêté en $(( $(date +%s) - DEB )) s, raison « $(refus_de plein) »"
# Clé volée : le streamer fait « Nouvelle clé » et relance OBS pendant que l'intrus envoie avec l'ancienne. MediaMTX
# autorise la nouvelle AVANT de refuser le chemin occupé : l'envoi de l'intrus doit quand même être arrêté.
relancer_direct DIRECT_DEBIT_MAX_MBPS=20
pousser vol 100 90 "$(rtmp vol)" flv
sleep 12
ID="$(compte vol)" py "$ESSAI/site" > "$ESSAI/cle.vol" <<'PYEOF'
import os
from voilaclip import db, live
from voilaclip.models import Account
with db.session() as s:
    print(live.new_stream_key(s, s.get(Account, os.environ["ID"]))[1])
PYEOF
chmod 600 "$ESSAI/cle.vol"
DEB=$(date +%s)
timeout 10 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp vol "$(cat "$ESSAI/cle.vol")")" \
  > "$J/obs-vol-streamer.log" 2>&1
while vivant vol && [ $(( $(date +%s) - DEB )) -lt 40 ]; do sleep 1; done
verifier "$(! vivant vol && [ $(( $(date +%s) - DEB )) -lt 40 ] && [ "$(refus_de vol)" = cle ] && echo 1)" \
  "nouvelle clé pendant l'envoi d'une clé volée, reconnexion du streamer comprise : envoi de l'intrus arrêté en $(( $(date +%s) - DEB )) s (« $(refus_de vol) »)"
pousser vol 200 30 "$(rtmp vol "$(cat "$ESSAI/cle.vol")")" flv
sleep 20
verifier "$(vivant vol && echo 1)" "le streamer reprend avec sa nouvelle clé : son envoi passe"
kill "$(cat "$ESSAI/pid.vol")" 2>/dev/null
# Plafond de flux tenu par le veilleur (le site en laisse passer 8) : le plus récent est arrêté.
relancer_direct DIRECT_MAX_FLUX=1
pousser flux1 400 60 "$(rtmp flux1)" flv
sleep 4
pousser flux2 700 60 "$(rtmp flux2)" flv
DEB=$(date +%s); while vivant flux2 && [ $(( $(date +%s) - DEB )) -lt 30 ]; do sleep 1; done
verifier "$(! vivant flux2 && vivant flux1 && [ "$(refus_de flux2)" = plein ] && echo 1)" \
  "plafond de flux (1) : le second envoi arrêté en $(( $(date +%s) - DEB )) s (« $(refus_de flux2) »), le premier continue"
kill "$(cat "$ESSAI/pid.flux1")" 2>/dev/null
# Veilleur muet (reconstruction de son image) : la réception ne s'ouvre plus à un nouveau direct.
kill "$DIRECT_PID" 2>/dev/null; sleep 3
py "$ESSAI/site" <<'PYEOF'
from datetime import timedelta
from voilaclip import calcul, db, live
with db.session() as s:
    ligne = calcul._ligne(s, "direct")
    ligne.valeur = {**(ligne.valeur or {}), "vu_le": (live.now() - timedelta(minutes=5)).isoformat()}
PYEOF
timeout 15 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp muet)" > /dev/null 2>&1
verifier "$([ $? -ne 0 ] && [ "$(refus_de muet)" = plein ] && echo 1)" "veilleur muet depuis 5 min : nouveau direct refusé (« $(refus_de muet) »)"
lancer "direct-retour" "$ESSAI/direct" env ROLE=direct DIRECT_API="http://127.0.0.1:$P_API" WORKERS_DIRECT=1 "$PY" -m voilaclip.serve
DIRECT_PID=$DERNIER
for i in $(seq 1 30); do [ "$(temoin_age)" -lt 20 ] && break; sleep 2; done
kill "$SITE_PID" 2>/dev/null; sleep 3          # le site : seuil de refus abaissé, le témoin dit 33 % environ
lancer site2 "$ESSAI/site" env DIRECT_SEUIL_REFUS=0.05 "$PY" -m uvicorn voilaclip.web.app:app --host "$HOTE" --port "$PORT"
for i in $(seq 1 30); do curl -fs "http://$HOTE:$PORT/sante" >/dev/null 2>&1 && break; sleep 1; done
py "$ESSAI/site" <<PYEOF
from voilaclip import db
from voilaclip.models import Account
with db.session() as s:
    acc = s.get(Account, "$(compte refus)")
    lv = dict(acc.settings["live"]); lv.pop("dernier_refus", None); acc.settings = {**acc.settings, "live": lv}
PYEOF
timeout 15 ffmpeg -hide_banner -loglevel error -re -t 5 -i "$VIDEO" -c copy -f flv "$(rtmp refus)" > /dev/null 2>&1
verifier "$([ $? -ne 0 ] && [ "$(refus_de refus)" = plein ] && echo 1)" "réception « pleine » (témoin au-delà du seuil de refus) : nouveau direct refusé (« $(refus_de refus) »)"

# ---- 7. charge et journaux
note "charge pendant les quatre envois (docker stats de MediaMTX, processus de la machine « direct », load) :"
grep -E "^$MTX" "$J/charge.txt" | awk '{print "         "$0}' | sort -k2 -t' ' | tail -3 | tee -a "$R"
grep -E '^direct ' "$J/charge.txt" | sed 's/[a-z]*=//g; s/[%]//; s/Mo//' | awk '{n++; s+=$3; if ($3>mx) mx=$3; if ($4>mm) mm=$4} END {if (n) print "         machine « direct » (veilleur et workers, par processus) : CPU moyen " int(s/n) " %, pointe " mx " %, mémoire max " mm " Mo"}' | tee -a "$R"
grep -E '^charge' "$J/charge.txt" | tail -4 | awk '{print "         "$0}' | tee -a "$R"
grep -h -E "passage du veilleur en échec|Traceback|ERROR" "$J"/direct*.log "$J"/calcul.log "$J"/monteur.log 2>/dev/null \
  | head -8 | sed 's/^/NOTE   journal : /' | tee -a "$R"
grep -E "tâche live_tick .* faite en" "$J/direct.log" | awk '{print $(NF-1)}' | sort -n | awk '{a[NR]=$1} END {if (NR) print "NOTE   passages live_tick : " NR ", durée médiane " a[int((NR+1)/2)] " s, max " a[NR] " s"}' | tee -a "$R"
echo "== résultats"
cat "$R"
grep -q '^ÉCHEC' "$R" && exit 1 || exit 0
