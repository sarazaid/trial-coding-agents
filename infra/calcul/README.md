# Machine de calcul à la demande — exploitation

Décision du fondateur (16/11/2026) : « Ok pour machine de calcul ». Les montages (2 à 12 min par short) et les
analyses (15 à 50 min par longue vidéo) attendent sur les 3 cœurs du serveur de l'application, partagés avec les
autres produits. Une machine plus grosse, **allumée seulement quand la file attend**, prend les tâches `render` et
`analyze` dans la même file, sur la même base et le même stockage objet. Éteinte, elle ne coûte que son disque et
son adresse.

Le code est dans l'application (`voilaclip/calcul.py`) : il se teste comme le reste (`tests/test_calcul*.py`). Ce
dossier ne contient que ce qui tourne autour. **Aucune valeur secrète n'est écrite ici ni dans le dépôt.**

## Les pièces, et qui tient quoi

| Pièce | Où | Ce qu'elle fait | Ce qu'elle tient |
|---|---|---|---|
| Workers distants | machine de calcul, conteneur `voilaclip-calcul` (image du **commit du site**, `ROLE=calcul`) | prennent `render` et `analyze` ; jamais de changement de schéma ; ne travaillent qu'en rangement « objet » ; ne prennent rien pendant une vidange ; leur disque n'est qu'un cache, vidé au démarrage, entre deux tâches et à l'arrêt propre | `/etc/voilaclip/calcul.env` (root, 600) |
| Superviseur | machine de calcul, service `voilaclip-calcul` (`/usr/local/bin/voilaclip-superviseur`) | construit **le commit que le site fait tourner** (publié par le site, écrit par les workers dans `/srv/voilaclip/data/attendu`), relance les workers, recule si le même code 75 revient, se tient à jour lui-même | clé de déploiement du dépôt, lecture seule (`/root/.ssh/voilaclip-depot`) ; `/etc/voilaclip/superviseur.env` (`CALCUL_BRANCHE`) |
| Tunnel | serveur de l'application, conteneur `voilaclip-calcul-tunnel` (réseau Docker de la base, `tunnel.sh`) | ouvre VERS la machine un tunnel SSH inverse : sur elle, `127.0.0.1:5432` mène à la base | sa clé privée et l'empreinte épinglée de la machine (`/etc/voilaclip/tunnel/`, root, 600) |
| Garde | serveur de l'application, minuterie `voilaclip-calcul-garde.timer` (chaque minute) | lit l'état de la machine chez Scaleway, vérifie que c'est bien elle (nom **et** étiquette `calcul`), le rapporte à `POST /api/admin/calcul`, exécute l'ordre rendu ; un passage à la fois | la clé IAM `voilaclip-calcul-garde` et sa clé propre `CALCUL_GARDE_TOKEN` (`/etc/voilaclip/garde.env`, root, 600, passé à l'unité comme « credential ») |
| Décision | l'application (`calcul.ordre`) | voir plus bas | rien |
| Veille | l'application, tâche `calcul_veille` (toutes les 10 min, sur le site seulement) | incident « garde muette », alerte des administrateurs, ménage des versions de shorts remplacées sur le disque du site | rien |

Aucun port n'est ouvert vers la base ni vers le serveur de l'application ; le réseau du serveur (partagé avec les
autres produits) n'est pas modifié. La machine n'accepte SSH que depuis le serveur de l'application ; on
l'administre par rebond : `ssh -J root@<serveur de l'application> root@<adresse de la machine>`.

## Ce que décide l'application

- **Allumer** : au moins `CALCUL_SEUIL` tâches `render`/`analyze` prêtes (ou une seule depuis `CALCUL_ATTENTE_MIN`),
  plafond du jour pas atteint, et la machine pas « en panne » (voir plus bas).
- **Garder allumée** : tant que la machine elle-même tient une tâche (`sur_la_machine`) ou que la file attend. Une
  tâche qu'un worker **du site** monte ou analyse ne compte pas.
- **Éteindre, en deux temps** : après `CALCUL_REPOS_MIN` sans travail (jamais avant `CALCUL_DEMARRAGE_MIN` après
  l'allumage), la machine passe en **vidange** — ses workers ne prennent plus rien —, puis elle est éteinte au
  passage suivant de la garde (une minute plus tard). Une tâche arrivée entre-temps annule la vidange.
- **En panne** : allumée depuis plus de `CALCUL_DEMARRAGE_MIN` (délai relancé à chaque mise en production du site,
  le temps de reconstruire l'image), la file attend, et la machine n'a rien pris depuis `CALCUL_REPOS_MIN` : elle
  est éteinte, notée « en panne », et n'est pas rallumée avant une nouvelle version du site ou `CALCUL_PANNE_H`
  heures. Les administrateurs sont prévenus (avec la dernière raison de sortie d'un worker) ; passé ce délai, ou à
  une nouvelle version, la panne est close (plus d'alerte).
- **Plafond du jour** (`CALCUL_HEURES_MAX_JOUR` heures **facturées**, UTC) : atteint, rien ne s'allume ; une machine
  allumée passe en vidange et s'éteint dès qu'elle ne tient plus de tâche, au plus tard 30 min après le plafond.
- **Arrêtée de l'intérieur** (« stopped in place », facturée) : éteinte par le fournisseur.

### Réglages de l'application (Coolify, application de production)

| Variable | Défaut | Sens |
|---|---|---|
| `CALCUL` | `0` | `1` : le mécanisme est allumé ; `0` : rien ne s'allume, une machine trouvée allumée est éteinte ; `maintenance` : la décision ne touche plus à la machine (« rien »), les heures restent comptées |
| `CALCUL_SEUIL` | 2 | tâches prêtes qui justifient l'allumage (1 à 1000) |
| `CALCUL_ATTENTE_MIN` | 4 | ou une seule tâche qui attend depuis ce nombre de minutes |
| `CALCUL_REPOS_MIN` | 10 | minutes sans travail avant la vidange ; minutes sans rien prendre avant « en panne » |
| `CALCUL_DEMARRAGE_MIN` | 12 | minutes laissées pour démarrer (et reconstruire l'image après une mise en production) |
| `CALCUL_PANNE_H` | 6 | heures sans rallumer une machine en panne, à code du site inchangé |
| `CALCUL_HEURES_MAX_JOUR` | 6 | plafond d'heures facturées par jour ; `0` : aucune heure (rien ne s'allume, une machine allumée s'éteint) |
| `CALCUL_PRIX_HEURE` | — | euros HT de l'heure (première facture) ; absent : coût « non mesuré » dans `/admin/couts` |
| `CALCUL_GARDE_TOKEN` | — | clé de la garde, 32 caractères au moins ; elle n'ouvre que `/api/admin/calcul` (jamais le reste de `/api/admin`) |

Une valeur illisible, négative ou non finie garde la valeur par défaut. Les heures facturées, leur coût estimé, le
dernier rapport de la garde et les incidents en cours : `/admin/couts`, bloc « Machine de calcul à la demande ».
L'état complet (mémoire de la décision, témoins des workers) : `GET /api/admin/calcul` avec la clé de la garde.

**Le commit du site.** Coolify doit passer `SOURCE_COMMIT` à la construction (réglage « Include Source Commit in
Build » de l'application) : le Dockerfile le pose dans l'image, le site le publie avec l'empreinte de son code, et la
machine construit **exactement** ce commit — jamais la tête de `main` (retour arrière Coolify, déploiement raté,
poussée pas encore déployée). Sans `SOURCE_COMMIT`, le superviseur retombe sur la tête de `CALCUL_BRANCHE` ; si le
site n'y est pas, les workers sortent en 75, le superviseur recule (pause doublée jusqu'à 30 min) et la décision
éteint la machine « en panne ». Un commit du site introuvable dans le dépôt (poussée forcée, autre branche) : le
superviseur retombe sur `CALCUL_BRANCHE`, dont les workers liront de nouveau le commit du site — jamais d'impasse.

**Les alertes.** La veille du site écrit aux administrateurs de la plateforme (mêmes destinataires que l'alerte des
signalements, envoi par Revenue OS) **au plus un e-mail par incident et par jour** : garde muette (une période
facturée est ouverte et la garde ne rapporte plus rien depuis 10 min), garde aveugle (lecture refusée chez le
fournisseur depuis 10 min), serveur inattendu (la garde refuse d'agir), machine introuvable, allumage refusé depuis
une heure, machine en panne. Second filet, indépendant du serveur de l'application : poser une **alerte de
facturation Scaleway** sur le projet de la machine.

## Les fichiers de réglages

**Format des deux fichiers** (`calcul.env` est lu par `docker --env-file`, `garde.env` par la garde) : une ligne
`CLÉ=valeur` par réglage, **ni guillemets ni `export`** (Docker garderait les guillemets dans la valeur), aucun
espace autour du `=`. Root, `chmod 600`. On les remplit sans jamais afficher une valeur (pas de `cat`, pas de copie
dans un ticket) ; une valeur se recopie depuis le coffre.

### `/etc/voilaclip/calcul.env` (machine de calcul) — liste MINIMALE

Ne jamais y recopier tout l'environnement de production : la machine lit des vidéos non sûres avec ffmpeg et garde
son disque, éteinte. Seulement :

- `DATABASE_URL` — la base, par le tunnel : hôte `127.0.0.1`, port `5432` ;
- `STOCKAGE=objet`, `S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` (et `S3_PREFIXE` s'il
  est posé sur le site) — une machine en rangement « local » refuse de travailler (code 78) ;
- `BASE_URL` — l'adresse publique du site (`https://…`) : les e-mails « shorts prêts » partent de la machine, une
  adresse absente ou locale est refusée (code 78) ;
- `REVENUEOS_API_KEY`, `REVENUEOS_FROM` (et `REVENUEOS_BASE_URL` s'il est posé) — sans eux, l'e-mail « shorts
  prêts » d'une vidéo finie sur la machine ne part jamais ;
- `OPENAI_*` / passerelle de rédaction — les mêmes clés que le site (brouillons de posts, avis du modèle, moments
  de parole) ; la transcription, elle, se fait sur la machine : `TRANSCRIBE_BACKEND` et `WHISPER_*`, voir
  « Transcription locale » plus bas ;
- `SECRET_KEY`, `TOKENS_KEY` — exigés au démarrage de l'image en production. D'après le code, `render` et `analyze`
  ne déchiffrent rien (seuls les comptes reliés et les sessions du site s'en servent) : poser des valeurs **propres
  à la machine** (tirées au hasard), jamais celles du site — un déchiffrement imprévu échouerait alors franchement ;
- `CACHE_MAX_GO` et `MIN_FREE_GB` — à régler sur le disque de la machine (80 Go : `CACHE_MAX_GO=25`,
  `MIN_FREE_GB=8` ; deux images de plusieurs Go et le modèle de transcription, 1,6 Go, s'y ajoutent) ;
- `WORKERS_MONTAGE` (défaut 2) et `WORKERS_ANALYSE` (défaut 1).

Rien d'autre (ni Stripe, ni Twitch, ni Google, ni Zernio, ni `ADMIN_API_TOKEN`).

### Transcription locale (décision du fondateur, 21/11/2026)

La machine transcrit elle-même les lives (sous-titres et moments de parole), sans la passerelle : environ dix fois
moins cher, même qualité (banc du 20/11/2026, `docs/BANC-ANALYSE.md`). À ajouter dans `calcul.env`, puis
`systemctl restart voilaclip-calcul` :

```
TRANSCRIBE_BACKEND=faster_whisper
WHISPER_LOCAL_MODEL=large-v3-turbo
WHISPER_THREADS=8
```

- **Les paquets ne sont que dans l'image de la machine** (`requirements-calcul.txt`, ≈ 310 Mo) : le superviseur la
  construit avec `--build-arg TRANSCRIPTION_LOCALE=1`, l'image du site (Coolify) sans, et ne grossit donc pas. Une
  image construite sans eux (superviseur d'avant ce réglage) transcrit par la passerelle (repli, ci-dessous).
- **Le modèle n'est pas dans l'image** (1,6 Go ; le disque du serveur de l'application est plein). Le premier worker
  qui transcrit le télécharge, à une révision figée et chaque fichier vérifié par son empreinte
  (`voilaclip/media/transcribe.py`, `modele_epingle`), dans `/data/modeles` du conteneur, soit
  `/srv/voilaclip/data/modeles` sur la machine : un volume persistant, que le ménage du cache (`/data/comptes`) ne
  touche pas. Deux workers qui démarrent ensemble ne le téléchargent qu'une fois (verrou de fichier). Essai du
  21/11/2026 (serveur de développement) : 14 s de téléchargement, puis 1,3 s de vérification des empreintes au
  premier usage de chaque worker. Un fichier abîmé est supprimé puis retéléchargé ; un téléchargement impossible
  n'est retenté qu'au bout de 10 minutes, et d'ici là chaque morceau passe par la passerelle (« repli passerelle »
  au journal, coût de la passerelle dans `/admin/couts`), comme avant la transcription locale.
  `WHISPER_REPLI_PASSERELLE=0` coupe ce repli : la transcription est alors « indisponible » (l'analyse continue, sans
  sous-titres ni moments de parole).
- **`WHISPER_THREADS`** : le nombre de vCPU de la machine (8 sur la POP2-HC). Sans réglage (0), tous les cœurs que
  voit le processus ; jamais le 0 du paquet, qui n'en prend que 4.
- **Mémoire** : ≈ 3 Go par processus qui transcrit (4 Go mesurés pour une analyse entière, image comprise). Le worker
  d'analyse charge le modèle une fois et le garde ; un monteur ne le charge que s'il doit transcrire une fenêtre que
  l'analyse n'a pas couverte (bornes changées par le streamer), puis le garde aussi. Avec `WORKERS_MONTAGE=2` et
  `WORKERS_ANALYSE=1`, compter jusqu'à ≈ 10 Go sur 16 : ne pas monter `WORKERS_ANALYSE` sans regarder la mémoire.
- **Durée** : la transcription entière part avec le son, pendant le balayage de l'image. Mesuré sur 4 vCPU pour
  25 min de live : 353 s seule, 388 s en même temps que l'image ; analyse entière 427 s au lieu de 443 s dans l'ordre
  d'avant (la machine est déjà pleine pendant l'image : le gain ne vient que de ses creux). Estimé sur 8 vCPU : 9 à
  11 min de calcul par heure de live, donc ≈ 20 min d'attente pour un live de 2 h (1 à 2 min par la passerelle).
- **Coût** : `/admin/couts` note les minutes transcrites à 0 € (moteur local, jamais « sans tarif ») ; le calcul est
  dans les heures de la machine (bloc « Machine de calcul à la demande »).
- **Le site garde `TRANSCRIBE_BACKEND=gateway`** : une analyse prise par un worker du site passe par la passerelle,
  comme avant. Ne rien changer dans l'application de production pour ce réglage.
- **Retour arrière** : `TRANSCRIBE_BACKEND=gateway` dans `calcul.env`, puis `systemctl restart voilaclip-calcul` ; le
  modèle peut rester sur le disque (`rm -r /srv/voilaclip/data/modeles` pour reprendre sa place).
- Réglages fins, à laisser par défaut : `WHISPER_BATCH=8` (morceaux de 30 s décodés ensemble ; 0 : l'ancien mode
  séquentiel), `WHISPER_BEAM=1`, `WHISPER_MODELES_DIR` (défaut `<DATA_DIR>/modeles`).

### `/etc/voilaclip/garde.env` (serveur de l'application)

- `SCW_SECRET_KEY` — clé de l'application IAM `voilaclip-calcul-garde` ; sa politique est bornée au **projet Scaleway
  de VoilaClip**, où la machine de calcul est le seul serveur (une politique IAM se donne par projet, pas par
  serveur), et à l'adresse IPv4 **et** IPv6 de sortie du serveur de l'application ;
- `SCW_ZONE`, `SCW_SERVER_ID` — la machine ; `SCW_SERVER_NAME` (défaut `voilaclip-calcul`). La garde refuse d'agir
  sur un serveur qui n'a pas ce nom ET l'étiquette `calcul` ;
- `APP_URL` — `https://…` de l'application ;
- `CALCUL_GARDE_TOKEN` — la clé propre à la garde (même valeur que la variable du site). Jamais `ADMIN_API_TOKEN`.

### `/etc/voilaclip/superviseur.env` (machine de calcul)

`CALCUL_BRANCHE=main` — écrit par `amorce.sh` ; branche de repli tant que le commit du site n'est pas connu.

## Installation (une fois), dans cet ordre

0. **Code publié** avec `CALCUL=0` (et `CALCUL_GARDE_TOKEN` posé), Coolify passant `SOURCE_COMMIT`. **La bascule
   vers le stockage objet doit être finie** : une vidéo qui n'est encore que sur le disque du site est laissée au
   site par la machine (report), mais une file pleine de telles vidéos la ferait déclarer en panne.
1. Scaleway (projet de VoilaClip) : groupe de sécurité `voilaclip-calcul` (entrée refusée par défaut, SSH depuis
   l'adresse du serveur de l'application seulement), adresse IP flexible, instance `voilaclip-calcul` (Ubuntu 24.04,
   volume bloc de 80 Go, étiquettes `voilaclip`, `calcul`).
2. Machine : utilisateur `tunnel` sans interpréteur, dont la clé n'autorise QUE le transfert inverse vers
   `127.0.0.1:5432` (`restrict,port-forwarding,permitlisten="127.0.0.1:5432"`) ; clé de déploiement dans
   `/root/.ssh/voilaclip-depot` ; `/etc/voilaclip/calcul.env` (ci-dessus).
3. Serveur de l'application : conteneur du tunnel (`tunnel.sh` ; relance automatique, journal borné). Essai :
   `select 1` depuis la machine par `127.0.0.1:5432`.
4. Machine : vérifier les deux clés d'hôte de GitHub écrites dans `amorce.sh` contre les empreintes publiées par
   GitHub (« GitHub's SSH key fingerprints » : ED25519 `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`, ECDSA
   `SHA256:p2QAMXNIC1TJYWeIOttrVc98/R1BUFWu3/LiyKgUfQM`), puis copier `amorce.sh` sur la machine
   (`scp -J root@<serveur> infra/calcul/amorce.sh root@<machine>:/root/`) et le lancer en root
   (`CALCUL_BRANCHE=main bash /root/amorce.sh`). Il se rejoue sans dégât.
5. **Essai à la main**, garde PAS encore installée : sur le site, `CALCUL=maintenance` n'est pas nécessaire tant que la
   minuterie n'existe pas. Regarder le journal (`journalctl -u voilaclip-calcul -f`) : « workers distants lancés sur
   <commit du site> », puis une tâche « commencée par calcul-… » et « faite ». Vérifier aussi l'arrêt propre :
   pendant une tâche longue, éteindre la machine par la console (« Power off ») ; la tâche doit revenir dans la
   file avec « worker arrêté, tâche relancée » et non « verrou expiré, tâche relancée ».
   Essai réel du 17/11/2026 : échoué tant que la connexion du tunnel était une session logind (systemd la
   ferme au premier instant de l'extinction : « tâche non rendue (OperationalError) », verrou expiré 3 min 30
   plus tard) ; réussi (13 s) après la règle PAM de `amorce.sh` (pas de session pour l'utilisateur `tunnel`) et
   une reconnexion du tunnel (`loginctl terminate-user tunnel` : le conteneur du tunnel se reconnecte seul).
6. Serveur de l'application : la garde.
   ```sh
   install -d -m 755 /opt/voilaclip-calcul /etc/voilaclip-calcul
   install -m 644 infra/calcul/garde.py /opt/voilaclip-calcul/garde.py
   install -m 600 /dev/null /etc/voilaclip/garde.env      # puis le remplir (ci-dessus), sans rien afficher
   install -m 644 infra/calcul/voilaclip-calcul-garde.service infra/calcul/voilaclip-calcul-garde.timer \
     /etc/systemd/system/
   systemctl daemon-reload
   systemctl start voilaclip-calcul-garde.service           # UN passage, à la main
   journalctl -u voilaclip-calcul-garde -n 20               # « machine … ordre … » ; aucune erreur
   ```
   Puis, **en dernier** : `systemctl enable --now voilaclip-calcul-garde.timer`.
7. Coolify : `CALCUL=1`. Suivre `/admin/couts` (dernier rapport de la garde, périodes facturées) et le journal.

## Arrêt d'urgence, maintenance

- **Arrêt d'urgence**, sans redéploiement : sur le serveur de l'application, `touch /etc/voilaclip-calcul/arret`. Au
  passage suivant, la garde éteint la machine si elle est allumée, et ne la rallume plus tant que le fichier existe
  (elle continue de rapporter : les heures restent comptées ; le site sait l'arrêt voulu, ne demande aucun
  allumage et n'annonce donc aucun « allumage refusé »). Reprise : `rm /etc/voilaclip-calcul/arret`.
- **Maintenance** (amorce rejouée, dépannage sur la machine) : écrire une heure de fin, au plus 12 h plus tard,
  `date -u -d '+2 hours' +%Y-%m-%dT%H:%M:%S+00:00 > /etc/voilaclip-calcul/maintenance`. Jusque-là la garde ne touche
  pas à la machine (ni allumage, ni extinction, ni filet) et la décision le note ; ensuite elle reprend, et éteint la
  machine si rien n'attend. Sans garde ni minuterie : `CALCUL=maintenance` dans Coolify (redéploiement).
- Plus radical : `systemctl stop voilaclip-calcul-garde.timer` (retire aussi le filet : penser à le relancer), puis
  « Power off » dans la console Scaleway (pas « Stop in place » : une machine arrêtée sur place reste facturée).
- Les tâches que la machine tenait repartent dans la file (rendues à l'arrêt propre ; sinon verrou périmé au bout
  de 4 minutes).

## Rotation des clés

- `CALCUL_GARDE_TOKEN` : poser la nouvelle valeur dans Coolify ET dans `garde.env`, à quelques minutes d'écart. Entre
  les deux, la garde reçoit 403 (« clé de la garde refusée » au journal) ; au-delà de 15 min, son filet éteint la
  machine, et la veille du site prévient (garde muette).
- Clé IAM Scaleway : créer la nouvelle, la poser dans `garde.env`, faire un passage à la main, puis révoquer
  l'ancienne. Une clé refusée est rapportée « illisible » et prévient au bout de 10 min (garde aveugle).
- Clé de déploiement du dépôt : en ajouter une nouvelle sur GitHub, la poser dans `/root/.ssh/voilaclip-depot`, puis
  retirer l'ancienne.

## Fin du chantier

Supprimer, dans cet ordre : la minuterie et la garde (`/opt/voilaclip-calcul`, `/etc/voilaclip-calcul`), le
conteneur du tunnel et les fichiers de la machine de calcul dans `/etc/voilaclip/` du serveur de l'application,
l'instance, son volume et son adresse IP chez Scaleway, l'application IAM et sa clé, la clé de déploiement du
dépôt ; puis `CALCUL=0` et retirer `CALCUL_GARDE_TOKEN`.
