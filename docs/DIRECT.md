# Des shorts pendant le live depuis OBS — note de conception

Question du fondateur (18/11/2026) : « peut-on faire des shorts pendant un live avec OBS ? Sinon, le concevoir. »
Puis (21/11/2026) : « La sortie OBS n'est pas configurée ? Il faut le faire. » Ce lot le fait : la **sortie OBS**
(option A de la note du 18/11). L'option B (VoilaClip lit le live Twitch, rien à régler dans OBS) reste possible
plus tard, sur la même machine.

## La décision (21/11/2026)

Une **petite machine « direct » à part, toujours allumée** (PLAY2-NANO, ≈ 34 € HT par mois avec son IP et un volume
de 40 Go), plutôt que MediaMTX sur le serveur de l'application : un redémarrage de cet hôte (Docker, Coolify) aurait
coupé tous les directs, la détection y aurait tourné en priorité basse sur un hôte chargé à 32 pour 8 cœurs, et ses
ports publics se seraient ajoutés à ceux des 71 applications qu'il porte. Trois idées de l'autre proposition sont
gardées : les segments partent **au fil de l'eau** dans le stockage objet (la machine ne garde qu'une fenêtre de
quelques minutes), la fin du live est **recollée sur la machine de calcul**, et MediaMTX tourne en **image minimale,
sans crochets** (l'API locale remplace les appels `runOnReady`). Mode d'emploi, réglages et mise en service :
`infra/direct/README.md`.

```
OBS (2e sortie) --RTMPS 1936 / RTMP 1935 / SRT 8890--> machine « direct »
   MediaMTX (pont, lecture seule, aucun accès à la base) : POST https://mediamtx:<secret>@voilaclip.fr/api/live/auth
   VoilaClip ROLE=direct : veilleur (API locale, 5 s) + live_tick (30 s) → segments rangés sous comptes/…/live/
stockage objet → montage des shorts (site ou machine de calcul) ; live_finish + analyse sur la machine de calcul
```

## Ce que voit le streamer (Réglages → Direct, six langues)

- À la création, **une seule fois** : `rtmps://live.voilaclip.fr:1936` (conseillé, chiffré), la clé
  `<chemin>?user=obs&pass=<clé>`, le repli `rtmp://live.voilaclip.fr`, l'adresse SRT, « Copie-les maintenant ».
- L'état : « En direct depuis 21 h 04 · reçu 1080p60, 6,1 Mb/s », « Plus rien reçu depuis… » (une reprise d'OBS dans
  les 5 minutes continue la même vidéo), « Dernière réception », « Dernier envoi refusé le … : <raison> » (clé fausse
  ou coupée, heures du mois épuisées, réception complète, débit, durée, taille d'une vidéo).
- Les réglages OBS conseillés : module « Multiple RTMP outputs », cible « VoilaClip », **« Utiliser l'encodeur du
  stream »** (rien de plus à calculer, même qualité que le live) ; connexion montante juste : encodeur à part en
  1080p30 à 4 000 kb/s, image clé toutes les 2 s ; départ avec le stream et reconnexion automatique.
- « Couper la clé » ou « Nouvelle clé » : un envoi en cours est **arrêté dans la minute** (le veilleur) — même si
  quelqu'un d'autre envoyait avec l'ancienne clé et que le streamer relance OBS aussitôt : chaque autorisation est
  liée à SA connexion de MediaMTX et à la clé qui l'a ouverte.

## Ce qui se passe pendant le live (voilaclip/live.py)

- **Temps enregistré** : tout se compte en position dans `source.mp4` (segments bout à bout). Une coupure d'OBS laisse
  un trou dans l'horloge, pas dans la vidéo ; le chat et les marqueurs, datés à l'horloge, y sont ramenés
  (`vers_enregistre`). Sans cela, après une reconnexion, les moments étaient décalés et la fin du live créait des
  doublons.
- Toutes les 30 s, dès 45 s nouvelles : détection sur la zone nouvelle (seuil plus haut qu'à la fin, marqueurs
  `!clip` toujours pris), extrait copié sans réencodage et rangé, montage mis en file (2 à 12 min).
- Chaque segment fini est d'abord **déplacé hors de la vue de MediaMTX** (`live-recu/<vidéo>/` ; aucun lien symbolique
  n'est suivi dans le dossier qu'il écrit), puis part dans le stockage ; il quitte le disque de la machine dès qu'il
  sort de la fenêtre relue. La table des segments ne garde que la fenêtre, le reste est résumé en plages.
  Un dernier passage range tout, vérifie, efface, puis lance le recollage. Il ne prend que les segments de CE live :
  ni ceux d'après sa fin (OBS relancé avant ce passage), que le live suivant garde, ni ceux d'avant.
- Au bout de 12 h ou de 20 Go (ce que la machine de calcul sait recoller ; moins si sa place au repos, qu'elle mesure
  à chaque démarrage, ne le permet pas), le live est fini sur-le-champ et la reconnexion d'OBS ouvre une nouvelle vidéo.
- L'analyse de la fin lit le chat et les marqueurs en temps enregistré, comme pendant le live.
- Un échec définitif du dernier passage ou du recollage : la vidéo passe en échec avec un message au streamer (les
  shorts du live restent) et les administrateurs sont prévenus ; un live fini depuis 12 h sans analyse aussi. La
  cause réglée, l'administration relance la fin (/admin/couts, « Relancer la fin du direct ») ; « Relancer » du
  streamer, lui, n'y peut rien et le dit.
- Une mise en production du site fait reconstruire l'image de la machine (5 à 10 min) : MediaMTX continue
  d'enregistrer les envois en cours, les shorts de ce moment-là arrivent en retard, la détection rattrape. Pendant ce
  temps, personne ne surveille les envois : le site refuse tout NOUVEAU direct (« réception complète », OBS
  réessaie seul) ; seule la reprise d'un live en cours passe, 20 minutes au plus.
- Les **compilations** et le reste des moments viennent de l'analyse complète, à la fin. Rien ne se publie sans la
  validation du streamer.

## Limites

8 directs en même temps (comptés à l'autorisation, une à la fois, et tenus par le veilleur), 12 h et 20 Go par vidéo
(la suite part dans une nouvelle vidéo), 20 Mb/s en moyenne sur 60 s, heures de la formule (comme l'import), disque
de la réception (refus à 80 %, arrêt du plus récent à 92 %). Le serveur de l'application n'analyse ni ne recolle jamais un
direct de plus de 4 Go, même si la machine de calcul tarde, quel que soit `CALCUL` (1, 0 ou « maintenance »). Réserver le direct aux formules payantes reste une décision
du fondateur.

## Essai réel (21/11/2026, serveur de développement)

`infra/direct/essai-faux-obs.sh` : MediaMTX lancé par le vrai lanceur, site, machine « direct » et faux worker de la
machine de calcul en local, stockage de préprod sous `essais/vc-direct/` ; quatre envois simultanés (RTMP avec
coupure, SRT, RTMPS avec certificat changé en cours, clé coupée en cours), refus (mauvaise clé, lecture, second
éditeur, sans le secret, heures, débit, disque), MediaMTX redémarré, fin, recollage, analyse, ménage. Résultats dans
le compte rendu du lot.

## Risques restants

- À chaque mise en production du site, 5 à 10 minutes sans nouveau direct (veilleur en reconstruction). Pour
  l'éviter : construire l'image du nouveau commit pendant que l'ancien veilleur tourne encore (superviseur), à faire
  si le fondateur trouve la gêne réelle.

- La machine est exposée à Internet et tient l'accès à la base par le tunnel, comme la machine de calcul. Parades :
  MediaMTX sans accès au tunnel, clé du stockage sans effacement. Plus tard : un rôle Postgres limité aux tables utiles.
- Une seule machine de réception. Pour monter en charge : PLAY2-MICRO (≈ 54 €/mois avec les volumes) ; une deuxième
  machine demanderait de router chaque chemin vers la sienne.
- La gamme PLAY2 est une gamme d'entrée : vérifier son engagement de disponibilité (sinon PRO2-XXS).
- À 50 streamers, relever `CALCUL_HEURES_MAX_JOUR` (6 h facturées par jour) : le recollage et l'analyse des directs
  passent par la machine de calcul.
- La clé circule en clair seulement en RTMP (port 1935), laissé en repli.
