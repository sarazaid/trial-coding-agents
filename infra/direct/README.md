# Machine « direct » — exploitation

Demande du fondateur (21/11/2026) : « La sortie OBS n'est pas configurée ? Il faut le faire. » Décision (docs/DIRECT.md) :
une **petite machine à part, toujours allumée**, reçoit les envois d'OBS, les range **au fil de l'eau** dans le
stockage objet et fait les shorts du live ; la fin du live est recollée et analysée sur la **machine de calcul**.
Le serveur de l'application (disque plein à 84 %, charge forte) ne reçoit aucun flux.

Le code est dans l'application (`voilaclip/live.py`, `voilaclip/direct.py`) et se teste avec elle
(`tests/test_direct*.py`). Ce dossier ne contient que ce qui tourne autour. **Aucune valeur secrète n'est écrite ici
ni dans le dépôt.**

```
OBS (2e sortie) --RTMPS 1936 / RTMP 1935 / SRT 8890/udp-->  machine voilaclip-direct (PLAY2-NANO, fr-par)
   conteneur voilaclip-mediamtx (réseau pont voilaclip-mtx, lecture seule, uid 10001, AUCUN accès à la base)
      |  POST https://mediamtx:<LIVE_HOOK_SECRET>@voilaclip.fr/api/live/auth   (clé, formule, place, flux)
      |  écrit /srv/voilaclip/data/live/<chemin>/*.mp4   (volume bloc de 40 Go)
   conteneur voilaclip-direct, ROLE=direct (réseau de l'hôte, base par tunnel SSH inverse, image du commit du site)
      - veilleur toutes les 5 s : API locale de MediaMTX (127.0.0.1:9997) → début, fin, arrêts, témoin
      - WORKERS_DIRECT (2) workers live_tick : chaque segment fini est DÉPLACÉ dans /srv/voilaclip/data/live-recu/<vidéo>/
        (MediaMTX ne le voit plus, aucun lien n'est suivi), puis détection, extraits, rangement sous
        comptes/<compte>/<vidéo>/live/, effacement local derrière la fenêtre relue
stockage objet → montage des shorts : workers du site ou machine de calcul (inchangé)
               → live_finish SUR LA MACHINE DE CALCUL : téléchargement, recollage, source.mp4 rangée, analyse
```

## Les pièces, et qui tient quoi

| Pièce | Où | Ce qu'elle fait | Ce qu'elle tient |
|---|---|---|---|
| MediaMTX | machine direct, service `voilaclip-direct-mtx` (`/usr/local/bin/voilaclip-direct-mtx` = `mtx-lancer.sh`) | reçoit RTMPS/RTMP/SRT, demande l'autorisation au site, enregistre des segments fMP4 de 10 s ; image épinglée par empreinte, durcie (lecture seule, aucune capacité, uid 10001, 768 Mo, 1 cœur) ; API sur 127.0.0.1 seulement | `/etc/voilaclip/mediamtx.env` (root, 600) : `MTX_AUTHHTTPADDRESS` seul |
| Veilleur et passages | machine direct, service `voilaclip-direct` : le superviseur de la machine de calcul (`infra/calcul/superviseur.sh`) en `VOILACLIP_ROLE=direct` | construit **le commit que le site fait tourner**, lance `ROLE=direct` : veilleur + `live_tick` ; sortie 75 à chaque mise en production du site (5 à 10 min de reconstruction : MediaMTX continue d'enregistrer les envois en cours, le veilleur rattrape ; pendant ce temps le site **refuse tout nouveau direct**, seule la reprise d'un live en cours passe, 20 min au plus) | `/etc/voilaclip/direct.env` (root, 600) ; clé de déploiement du dépôt |
| Tunnel de la base | serveur de l'application, conteneur `voilaclip-direct-tunnel` (`infra/calcul/tunnel.sh`, `CALCUL_HOTE` = la machine direct) | sur la machine, `127.0.0.1:5432` mène à la base ; connexion sortante du serveur, vers l'utilisateur `tunnel` dont la clé n'autorise que `restrict,port-forwarding,permitlisten="127.0.0.1:5432"` (posée par `amorce.sh`, qui exige donc la clé publique AVANT) | sa clé privée et l'empreinte épinglée de la machine (`/etc/voilaclip/tunnel-direct/`, root, 600) |
| Certificat | machine direct, `certbot` (paquet, minuterie de renouvellement) + crochet `voilaclip-direct-certificat` (`certbot-deploy.sh`) | certificat de `live.voilaclip.fr` en HTTP-01 (`--standalone`, port 80 ouvert, rien n'y écoute hors renouvellement) ; copié dans `/srv/voilaclip/mediamtx/certs`, rechargé par MediaMTX sans couper | — |
| Autorisation | le site, `POST /api/live/auth` | 403 sans le secret du récepteur (une adresse du réseau interne ne suffit qu'en `DIRECT=local`) ; plafond de 60/min **par éditeur** ; chaque autorisation est liée à **sa connexion** (`id` de MediaMTX) et à la clé qui l'a ouverte ; plafond de flux compté sous verrou, autorisations de la dernière minute comprises ; refus noté à l'espace (clé, heures, réception pleine, débit, durée, taille, direct fermé) | `LIVE_HOOK_SECRET` (Coolify) |
| Veille | le site, tâche `direct_veille` (10 min) | réception muette (témoin de plus de 10 min), disque au-delà de `DIRECT_SEUIL_REFUS`, segments pas rangés depuis 10 min, vidéo d'un live pas reconstituée (échec définitif du dernier passage ou du recollage, 24 h), live fini depuis plus de 12 h et pas analysé : **un e-mail par incident et par jour** aux administrateurs | rien |

La machine n'accepte SSH que depuis le serveur de l'application ; on l'administre par rebond :
`ssh -J root@<serveur de l'application> root@<adresse de la machine>`.

## Limites (réglages du site, Coolify)

| Variable | Défaut | Sens |
|---|---|---|
| `DIRECT` | `0` en production | `0` : fermé (la page ne donne ni adresse ni clé, l'autorisation refuse) ; `distant` : la machine direct ; `local` : MediaMTX à côté du site (développement) |
| `DIRECT_ESSAI` | — | recette : identifiants d'espaces seuls ouverts (vide : tous) |
| `LIVE_HOST` | — | `live.voilaclip.fr` (adresse donnée aux streamers) |
| `LIVE_HOOK_SECRET` | — | 32 caractères au moins, au coffre ; le même dans `MTX_AUTHHTTPADDRESS` |
| `DIRECT_RTMPS` | `0` | `1` une fois le certificat posé : la page conseille `rtmps://live.voilaclip.fr:1936` |
| `DIRECT_MAX_FLUX` | 8 | directs reçus en même temps (12,6 Mb/s chacun, la moitié des 200 Mb/s de la NANO) ; tenu à l'autorisation ET par le veilleur (les envois en trop, les plus récents, sont arrêtés ; reconnexion refusée 2 min) |
| `DIRECT_DUREE_MAX_H` | 12 | au-delà, l'envoi est arrêté et le live fini sur-le-champ : la reconnexion d'OBS ouvre aussitôt une nouvelle vidéo |
| `DIRECT_TAILLE_MAX_GO` | 20 | taille d'une vidéo, au plus (même suite qu'au bout de la durée). La machine de calcul recolle : il lui faut 2,2 × la vidéo + `MIN_FREE_GB` libres. Ses 80 Go (74,5 Gio) portent aussi le système, deux images (2,65 Go chacune, mesurés le 21/11/2026 sur le serveur de développement) et le modèle (1,6 Go) : ≈ 63 Gio libres au repos (estimé). 24 Go en voulaient 60,8, sans aucune marge ; 20 Go en veulent 52. La machine **mesure sa place au repos à chaque démarrage** (cache vidé) et la taille est ramenée à (place au repos − `MIN_FREE_GB` − 4) / 2,2 si c'est moins (lu dans /admin/couts, bloc « Réception du direct »). Un recollage qui manque de place attend 24 h au plus (tout de suite s'il dépasse la place au repos), puis la vidéo passe en échec (message au streamer, alerte) ; sa fin se relance depuis /admin/couts |
| `DIRECT_DEBIT_MAX_MBPS` | 20 | débit moyen sur 60 s (ou un segment de plus de 30 Mo) : envoi arrêté, reconnexion refusée 10 min |
| `DIRECT_SEUIL_REFUS` | 0,80 | disque de la réception : plus de nouveau direct |
| `DIRECT_SEUIL_EXPULSION` | 0,92 | … le direct le plus récent est arrêté (un par passage du veilleur) |

Heures de la formule : vérifiées à l'autorisation et toutes les 30 s pendant le live (envoi arrêté quand elles sont
épuisées) — même règle que l'import. Réserver le direct aux formules payantes reste une décision du fondateur.

**Disque** : MediaMTX garde 24 h au plus (filet) ; VoilaClip déplace chaque segment fini dans `live-recu/<vidéo>/`,
l'efface dès qu'il est rangé et sorti de la fenêtre relue (≈ 5 min par flux), puis tout au dernier passage (un dossier
`live-recu` resté là part 24 h après, une heure s'il n'a plus de vidéo). La table des segments de la vidéo ne garde
que la fenêtre ; le reste est résumé en plages (la ligne en base reste petite, même après 12 h). Stockage objet en panne : 40 Go tiennent ≈ 1,4 h pour 10 flux,
≈ 14 h pour un seul. **Stockage** : les segments partent 24 h après la vérification de `source.mp4` (`live_menage`, sur
le site) ; `source.mp4` suit la purge à 7 jours. Un dossier de réception dont l'espace a été supprimé est effacé par
le veilleur (droit à l'effacement).

## Les fichiers de réglages

Format (lus par `docker --env-file`) : une ligne `CLÉ=valeur`, **ni guillemets ni `export`**, aucun espace autour du
`=`. Root, `chmod 600`. Remplis sans jamais afficher une valeur (pas de `cat`) ; une valeur se recopie du coffre.

### `/etc/voilaclip/mediamtx.env`

Une seule ligne : `MTX_AUTHHTTPADDRESS=https://mediamtx:<LIVE_HOOK_SECRET>@voilaclip.fr/api/live/auth`. MediaMTX
l'envoie en « Authorization: Basic » ; il ne connaît rien d'autre (ni la base, ni le stockage). Ce secret ne permet que
de faire croire au site le champ `ip` du plafond : les clés de diffusion font 144 bits.

### `/etc/voilaclip/direct.env` — liste MINIMALE

- `DATABASE_URL` — la base, par le tunnel : hôte `127.0.0.1`, port `5432` ;
- `STOCKAGE=objet`, `S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET` (et `S3_PREFIXE` s'il est posé sur le site), `S3_ACCESS_KEY`,
  `S3_SECRET_KEY` — la clé **propre à la machine** (application IAM `voilaclip-direct`) : lister, lire, écrire, envois
  en plusieurs parties, **sans effacement** ; une machine en rangement « local » refuse de travailler (code 78) ;
- `DIRECT=distant`, `DIRECT_API=http://127.0.0.1:9997`, `WORKERS_DIRECT=2`, et les mêmes `DIRECT_*` que le site
  (`DIRECT_MAX_FLUX`, `DIRECT_DUREE_MAX_H`, `DIRECT_TAILLE_MAX_GO`, `DIRECT_DEBIT_MAX_MBPS`, `DIRECT_SEUIL_*`) ;
- `BASE_URL` — l'adresse publique du site ;
- `SECRET_KEY`, `TOKENS_KEY` — valeurs **propres à la machine** (tirées au hasard), jamais celles du site : la
  détection ne déchiffre rien ;
- `CACHE_MAX_GO=5`, `MIN_FREE_GB=5` ;
- `SEMANTIC_JUDGE=0`, `TRANSCRIBE_BACKEND=none` — rien ne part vers la passerelle pendant le live.

Rien d'autre (ni Stripe, ni Twitch, ni Google, ni Revenue OS, ni `ADMIN_API_TOKEN`, ni `LIVE_HOOK_SECRET`).

## Installation (une fois), dans cet ordre

Le pas à pas complet, avec les commandes, est dans `mise-en-production.sh` (qui ne fait rien sans `--appliquer`) et
dans le compte rendu du lot ; en bref :

0. Code publié avec `DIRECT=0` (inerte).
1. Scaleway, projet VoilaClip : groupe de sécurité `voilaclip-direct` (entrées 1935/tcp, 1936/tcp, 8890/udp, 80/tcp
   ouvertes ; 22/tcp depuis l'IPv4 et l'IPv6 du serveur de l'application ; le reste refusé), IP flexible,
   instance PLAY2-NANO Ubuntu 24.04 `voilaclip-direct` (étiquettes `voilaclip`, `direct`, volume système 30 Go),
   volume bloc de 40 Go ; alerte de facturation.
2. Stockage : application IAM `voilaclip-direct`, politique du bucket **sans effacement** pour elle.
3. DNS : `live.voilaclip.fr` (A, et AAAA si IPv6), TTL 300.
4. Serveur de l'application, **avant l'amorce** (elle exige `/root/tunnel.pub`) : la clé du tunnel et l'empreinte
   de la machine. `install -d -m 700 /etc/voilaclip/tunnel-direct`, `ssh-keygen -q -t ed25519 -N '' -C
   voilaclip-direct-tunnel -f /etc/voilaclip/tunnel-direct/cle`, `ssh-keyscan -t ed25519 <IP> >
   /etc/voilaclip/tunnel-direct/hotes_connus` (empreinte comparée à celle que donne la console série de la machine),
   puis `scp /etc/voilaclip/tunnel-direct/cle.pub root@<IP>:/root/tunnel.pub`.
5. Machine : `/root/.ssh/voilaclip-depot`, `/etc/voilaclip/direct.env`, `/etc/voilaclip/mediamtx.env` (le
   `/root/tunnel.pub` de l'étape 4), puis `DIRECT_VOLUME=/dev/disk/by-id/<volume> CALCUL_BRANCHE=main bash
   /root/amorce.sh`. Vérifier avant les deux clés d'hôte de GitHub écrites dans `amorce.sh` (comme pour la machine
   de calcul). Le veilleur attend la base sans rien faire tant que le tunnel n'est pas ouvert.
6. Serveur de l'application : conteneur `voilaclip-direct-tunnel` (même image et même `tunnel.sh` que
   `voilaclip-calcul-tunnel`, `CALCUL_HOTE` = l'IP de la machine direct, `/etc/voilaclip/tunnel-direct` monté en
   lecture seule dans `/tunnel`). Essai : `select 1` depuis la machine par `127.0.0.1:5432`.
7. Certificat : `certbot certonly --standalone -d live.voilaclip.fr --deploy-hook /usr/local/bin/voilaclip-direct-certificat
   --register-unsafely-without-email --agree-tos -n` (le crochet relance MediaMTX avec RTMPS la première fois).
8. Coolify (site) : `LIVE_HOST=live.voilaclip.fr`, `LIVE_HOOK_SECRET` (nouvelle valeur, au coffre),
   `DIRECT=distant`, `DIRECT_ESSAI=<espace interne>`, `DIRECT_RTMPS=1`, `DIRECT_TAILLE_MAX_GO=20`, vérifier
   `CALCUL=1` ; redéployer.
9. Contrôle : `/admin/couts`, bloc « Réception du direct » (témoin de moins d'une minute).
10. Recette avec un faux OBS (`essai-faux-obs.sh`, depuis le serveur de développement, vers
   `rtmps://live.voilaclip.fr:1936`) sur un espace interne dont l'adresse n'est **pas** celle du fondateur ; puis
   retirer `DIRECT_ESSAI` (ouvert à tous) et essayer avec un vrai OBS.

## Retour arrière

`DIRECT=0` dans Coolify (la page cache l'adresse et la clé, l'autorisation refuse, le veilleur arrête les envois en
cours), puis `systemctl stop voilaclip-direct-mtx voilaclip-direct` ; la machine peut être éteinte ou supprimée (rien
sur son disque n'est la seule copie d'un fichier rangé ; un live en cours perd au plus sa dernière minute).

## Essai d'un faux OBS (serveur de développement)

`essai-faux-obs.sh` : base jetable, stockage de préprod sous `S3_PREFIXE=essais/vc-direct/` (effacé à la fin),
MediaMTX lancé par `mtx-lancer.sh` (ports sur 127.0.0.1), site, machine « direct » et faux worker de la machine de
calcul en local ; envois RTMP, SRT puis RTMPS par `ffmpeg -re`, refus, coupure, fin, recollage, analyse, ménage ;
nouvelle clé pendant l'envoi d'une clé volée (reconnexion du streamer comprise), plafond de flux tenu par le veilleur,
veilleur muet (nouveau direct refusé).
