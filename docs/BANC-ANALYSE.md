# Banc d'essai de l'analyse — 20/11/2026

Question de Benjamin : quels modèles, quelles analyses, et que vaut chaque possibilité (transcription, émotion de
la voix, événements sonores, chat, lecture de la parole, une modalité à la fois ou toutes ensemble) ?

Corpus : un live Trackmania de SuKoPlay (20/11/2026, 2 h 25, webcam, 86 messages de chat), son espace, avec son
accord de partenaire. Tout a tourné sur le serveur de développement (4 vCPU), avec la passerelle de la PRÉPROD.
Scripts : `scripts/banc_transcription.py`, `scripts/banc_detection.py`, `scripts/banc_detecteurs.py`.

## 1. Transcription (10 min du live)

| Moteur | Calcul | Qualité lue | Coût d'une heure de live |
| --- | --- | --- | --- |
| Passerelle (modèle de transcription en ligne) | 32 à 44 s | la meilleure sans aide : ponctuée, juste | ≈ 0,36 $ |
| Local `small` (CPU) | 144 s | sans ponctuation, erreurs fréquentes | calcul seul |
| Local `large-v3-turbo` (CPU), seul | 185 s | sans ponctuation, mots inventés (« maïbad », « mâles blanches ») | calcul seul |
| **Local `large-v3-turbo` + vocabulaire** | 223 s | **au niveau de la passerelle** : ponctuée, juste | ≈ 0,04 € sur la machine de calcul (estimé : 12 min de calcul par heure de live) |

- Le **vocabulaire** (« Live de SuKoPlay sur Trackmania. Mots : … ») change tout pour le moteur local ; pour la
  passerelle, l'effet est faible et pas toujours dans le bon sens. Il part désormais avec chaque transcription
  (`transcribe.vocabulaire_du_live`, `transcribe.contexte`).
- Le moteur local ne marchait plus (`metadata_errors` : PyAV récent) : corrigé, le son lui passe décodé.
- Le modèle de transcription invente parfois un générique de sous-titrage sur un silence (« Sous-titres réalisés
  par la communauté d'Amara.org », une fois dans ce live) : retiré (`transcribe.sans_fantomes`).

## 2. Détecteurs : chacun propose ses 15 meilleurs moments, le même juge note tout

Juge : le modèle de la passerelle, texte seul (transcription + chat, sans images), note de « potentiel » de 0 à 100.
« Seul » : moments qu'aucun autre détecteur n'a proposés.

| Détecteur | Potentiel moyen | Médian | ≥ 60 | Top 5 | Trouvés seul (moyenne) | Calcul pour 2 h 25 |
| --- | --- | --- | --- | --- | --- | --- |
| **Parole** (transcription entière lue par le modèle) | **42,6** | **48** | 20 % | 61,2 | **8** (36,8) | 84 s de transcription + 20 s de modèle, ≈ 0,89 $ |
| Production (signaux + juge avec images) | 39,7 | 35 | 27 % | **62,4** | 4 (39,8) | ≈ 7 min |
| Nos signaux du son seuls (volume, cri, rire) | 36,1 | 32 | 27 % | 61,4 | 4 (21,8) | 5 s |
| YAMNet (événements sonores, Apache 2.0) | 34,5 | 38 | 13 % | 56,0 | 6 (26,8) | 29 s |
| Émotion de la voix, emotion2vec+ (multilingue) | 29,1 | 25 | 13 % | 49,2 | 6 (28,3) | 28 min |
| Émotion de la voix, modèle actuel (anglais joué) | 28,1 | 25 | 7 % | 52,2 | 6 (34,2) | 19 min |
| Chat (86 messages) | 25,5 | 15 | 7 % | 50,2 | 10 (14,8) | — |

Lecture :
- **La parole est le meilleur ajout** : le meilleur potentiel moyen, et 8 moments que rien d'autre ne trouve. Sur
  la même VOD, la production en ratait 12 sur 15 (« Le mari cocu de l'Olympe », « En fait c'est suko qui joue »,
  « Même sa femme en a marre des voitures »).
- **Nos signaux du son, gratuits, font presque jeu égal avec la production sur le haut du classement** : le juge
  avec images sert surtout à ORDONNER, pas à trouver.
- **L'émotion de la voix ne détecte pas les moments** : dernière avec le chat, et 20 à 30 fois plus lente que tout
  le reste. Le modèle actuel est entraîné sur de l'anglais joué (licence des données non commerciale, voir
  `voilaclip/assets/models/LICENCES.md`). À n'utiliser, au mieux, que comme indice sur les candidats.
- **YAMNet** est très bon marché mais n'apporte presque rien de plus que nos signaux du son ici ; à revoir sur un
  jeu bruyant (tirs, explosions : FPS, GTA).
- **Le chat** ne vaut rien pour une petite chaîne ; il comptera pour les grosses.

Limites : un seul live, un seul streamer, un jeu calme ; le juge texte seul favorise les moments de parole. La
vraie vérité, ce sont les shorts que les streamers gardent, publient, et les vues qu'ils font (`/admin`,
indicateurs de détection) : aucune décision humaine n'existe encore en base (0 annotation, 0 short validé).

## 3. Essai réel de bout en bout (25 min du live, toute la chaîne de production)

| | Moments | Durée de l'analyse | Moments de parole |
| --- | --- | --- | --- |
| Sans | 7 | 154 s | — |
| Avec | 9 | 214 s | 3 proposés : 2 nouveaux (« Enfin la solution… puis son fils se réveille », potentiel 58, 2e du live), 1 qui confirme le record (idée de titre « La cathédrale finit enfin par céder ») |

Coût en plus : la transcription de toute la vidéo au lieu des fenêtres, ≈ 0,26 $ par heure de live avec la
passerelle. Plus de transcription par fenêtre (déjà faite).

## 4. Décisions

- **En service** : moments de parole (`MOMENTS_PAROLE=1`, coupable par espace : `settings["moments_parole"]`),
  vocabulaire du live, vrai nom du jeu (chapitres Twitch) donné au juge, génériques fantômes retirés.
- **À faire quand le volume monte** : transcription entière par `large-v3-turbo` + vocabulaire sur la machine de
  calcul (≈ 10 fois moins cher que la passerelle, qualité égale sur ce banc ; ≈ 12 min de calcul par heure de live).
- **Émotion de la voix** : ne pas l'étendre. La garder sur les seuls candidats, ou la couper (licence) ; un modèle
  affiné sur des lives français (les décisions des streamers, avec leur accord) est la seule voie qui vaille.
  Retirée le 21/11/2026, remplacée par l'intensité de la voix sans modèle : section 6.
- **Une modalité à la fois, puis toutes ensemble** : des détecteurs simples et bon marché sur tout le live (son,
  parole, chat, écran), puis UN avis multimodal (texte + images) sur les seuls candidats, et des poids appris par
  streamer. Un modèle vidéo qui lirait des heures de live coûterait des dizaines de fois plus, sans gain démontré.

## 5. Transcription locale en service (21/11/2026)

Décision de Benjamin : la machine de calcul transcrit elle-même, pour garder la marge. Réglages retenus par le banc
du 20/11 au soir (turbo en lot, 4 familles de moteurs comparées) : `large-v3-turbo` au format CTranslate2, révision
figée, en mode « lot » (8 morceaux de 30 s décodés ensemble, faisceau de 1), vocabulaire du live sur chaque morceau,
tous les cœurs. Réglage de la machine : `infra/calcul/README.md`, « Transcription locale ».

- Le modèle n'est pas dans l'image : téléchargé au premier usage, chaque fichier vérifié par son sha256
  (`transcribe.modele_epingle`). Un morceau trop pauvre ou qui recopie le vocabulaire est retranscrit sans lui (une
  recopie : une marque du vocabulaire ET un morceau fait presque que de ses mots ; « bienvenue sur le live de
  SuKoPlay » n'en est pas une) ; « Est -ce » redevient « Est-ce », jamais un tiret de dialogue (« -Non »). La
  transcription entière part avec le son, pendant le balayage de l'image ; une analyse en échec, à n'importe quelle
  étape, l'arrête (et la planche avec elle). Un modèle introuvable ou illisible : le morceau passe par la passerelle
  (`WHISPER_REPLI_PASSERELLE`, allumé par défaut).
- Image Docker de la machine de calcul seulement (`requirements-calcul.txt`, `--build-arg TRANSCRIPTION_LOCALE=1`
  passé par le superviseur) : + 310 Mo sur le disque (≈ 84 Mo compressés : bibliothèques `av` et `ctranslate2`),
  aucun modèle. L'image du site ne grossit pas.

Essai réel du 21/11 (mêmes 25 min du live, toute l'analyse, base jetable, serveur de développement à 4 vCPU, passerelle
de la préproduction pour le juge et la lecture des moments) :

| | Analyse entière | Transcription entière | Moments (dont parole nouveaux) | Coût estimé |
| --- | --- | --- | --- | --- |
| Passerelle, 20/11 (ancien ordre, serveur chargé par d'autres bancs) | 214 s | phase « parole » de 47 s après l'image (transcription et lecture) | 9 (2) | — |
| Passerelle, 21/11, nouveau code | 75 s | 34 s, entièrement pendant l'image (0 s d'attente) | 8 (1) | 0,18 € |
| Locale, 21/11, ordre d'avant (après l'image) | 443 s | 353 s seule | 9 (2) | 0,03 € |
| **Locale, 21/11, nouveau code** | **427 s** | 388 s, pendant l'image (qui passe de 39 à 65 s) | 7 (0) | **0,03 €** |

- Téléchargement réel du modèle (1,6 Go) : 14 s ; vérification des empreintes au premier usage d'un processus :
  1,3 s. Mémoire du processus d'analyse : 4,0 Go (0,9 Go avec la passerelle).
- Même transcription locale dans les deux essais locaux (2 339 mots, contre 2 429 et 2 395 pour la passerelle) ;
  écart de 16,7 % des mots avec la passerelle du 20/11 (la passerelle du 21/11 en a 12,4 % avec elle-même : c'est le
  bruit de la mesure). Aucun trait d'union détaché, aucun vocabulaire recopié, la garde n'a rien eu à refaire.
- Le nombre de moments de parole change d'un essai à l'autre à transcription égale (0 puis 2 nouveaux) : c'est la
  lecture par le modèle qui varie, pas la transcription.
- Sur 4 vCPU, lancer la transcription pendant l'image ne gagne que 4 % (la machine est déjà pleine) ; par la
  passerelle, elle disparaît dans la durée de l'image (≈ 30 % de gagné). Estimé sur 8 vCPU : 9 à 11 min de calcul par
  heure de live.
- « Kacky » n'est jamais écrit juste (« Kaki » ×4, comme la passerelle) : en production, le vocabulaire ne contient
  que le streamer et le jeu (« Live de SuKoPlay sur Trackmania. »), pas les mots du jeu que le banc lui donnait.

## 6. Voix : l'intensité sans modèle remplace l'émotion (21/11/2026)

Banc du 20/11 : 107 moments candidats de deux lives (Trackmania calme, 68 fenêtres ; God of War 2 bruyant, 39),
chacun noté par le juge texte (potentiel ≥ 50 : 22 fenêtres). Question : un score de la voix sur
[pic − 6, pic + 4] classe-t-il les candidats ?

| Score de la voix | Spearman ↔ potentiel | AUC (≥ 50) | Gain d'AUC en validation croisée | Calcul par moment | Usage commercial |
| --- | --- | --- | --- | --- | --- |
| Indice prosodique de référence (sonie avec VAD, F0 par pyin) | +0,36 | 0,72 | référence | 0,3 s | oui |
| **Indice prosodique en numpy (retenu)** | **+0,30** | **0,70** | −0,014 | **0,035 s** | **oui, sans modèle** |
| Ancien modèle d'émotion de la voix (wav2vec2 anglais joué, ONNX q4) | +0,33 | 0,62 | +0,000 | 2,0 s | non (RAVDESS, CC BY-NC-SA) |
| Meilleur modèle permis (wav2vec2 français, Apache-2.0), pas retenu | +0,39 | 0,72 | +0,009 | 4,6 s | oui |

L'ancien modèle sature (score médian 0,996), ne bat pas l'indice sans modèle et ses données d'entraînement sont non
commerciales : il est retiré. `VOICE_EMOTION=0` par défaut, plus téléchargé dans l'image (90 Mo de moins).

**En service** (`VOIX_PROSODIE=1`, `voilaclip/media/audio.py`) :
- sonie : la plus forte des 6 sous-fenêtres de 3 s (départs à pic − 6, − 4,5, − 3, − 1,5, 0 et + 1), en dB RMS ;
- hauteur (F0) par YIN : 65 à 600 Hz, trames de 1024 échantillons, pas de 320, seuil 0,15, interpolation
  parabolique, trames sous − 50 dBFS ignorées, absente sous 10 trames voisées ;
- hauteur relative = 12·log2(p90 / médiane des p50 des candidats de la vidéo), étendue = 12·log2(p90 / p10), en
  demi-tons ; débit = mots de la transcription qui commencent dans la fenêtre, par seconde ;
- chaque mesure réduite (z) parmi les candidats de la vidéo (absente : la médiane), moyenne des quatre, sigmoïde →
  `avis["voix"]["intensite"]` ; puis, comme avant, min-max entre les moments de la vidéo, poids « voix » de 0,35 et
  étiquette « voix » (« voix intense ») à 0,6 ou plus. **Aucune émotion n'est tirée de la voix** : les textes
  publics, la politique de confidentialité et les réglages le disent dans les six langues.
- Une panne de ce calcul ne fait jamais échouer l'analyse : le moment reste, sans signal « voix ».

Contrôle du code de production sur les 107 fenêtres du banc : mêmes mesures que le banc (sonie à 0,000 dB près, F0 à
0,05 Hz près), Spearman +0,300 et AUC 0,705 ; 29 ms de calcul par moment (médiane).

Essai réel du 21/11 (25 min du live Trackmania, toute l'analyse, moments de parole compris, base jetable, passerelle
de la préproduction) :

| | Analyse entière | Lecture de la voix (tous les candidats) | Moments | Moments où la voix compte (relative > 0) | Étiquette « voix » | Coût estimé |
| --- | --- | --- | --- | --- | --- | --- |
| Ancien modèle d'émotion (`VOIX_PROSODIE=0`, `VOICE_EMOTION=1`) | 72,7 s | 18,4 s pour 7 (2,6 s chacun) | 7 | 0 : intensités de 0,986 à 0,999, écart sous 0,05 | 0 | 0,18 € |
| **Intensité sans modèle (défaut)** | **63,1 s** | **0,31 s pour 8** | 8 | 7 sur 8 (relative de 0 à 1) | 3 | 0,18 € |

- Le moment le mieux noté par le juge (potentiel 86) a la voix la plus intense (relative 1,0) ; le moment de parole
  au volume le plus bas (potentiel 29) la moins intense (0,0). Sur 8 moments, c'est un indice, pas une mesure.
- Avec l'ancien modèle, la voix ne départageait plus rien : il répond « joie 0,99 » partout, et la normalisation
  relative le met à 0 sur tous les moments.

## 7. Ce qui se passe à l'image : la planche en service (21/11/2026)

Banc du 20-21/11 (live Trackmania de 2 h 25 et 20 min de God of War II, même juge avec images, aveugle à la source) :
une planche 4×4 (une image toutes les 30 s) lue par le modèle de la passerelle fait jeu égal avec les meilleurs
détecteurs (potentiel moyen 46,9 contre 47,9 pour la production et 44,0 pour le son sur Trackmania ; 46,7, première,
sur God of War), pour ≈ 0,023 $ par heure de live (grille du banc). Ses propres notes sont gonflées (78 à 98) : elles ne
servent jamais de score. Écartés : planche 3×3 à 10 s (trois fois plus chère, pas meilleure), modèles image-texte locaux
en zéro-exemple (26,5 à 31,8 sur Trackmania, torch et 1,5 Go de plus), petit modèle vision-langage local (10,5 s par
image, nom du jeu faux 10 fois sur 10).

**En service** (`PLANCHE=1`, `voilaclip/media/planche.py`, coupable par espace par `settings["planche"]` à faux) :
- images : une toutes les `PLANCHE_PAS` = 30 s (`PLANCHE_PAS_ACTION` = 15 s quand le profil, un chapitre ou le titre
  du live nomme un jeu d'action de `planche.JEUX_D_ACTION`), prises au passage dans le décodage du balayage
  (`media/balayage.py`, 640 × 360, JPEG en mémoire) : aucun second décodage ;
- planche : 16 images, cases 512 × 288, heure du live incrustée (DejaVu Sans Bold 26 px, jaune sur noir ; la police
  vient avec ffmpeg dans l'image Docker, paquet `fonts-dejavu-core`, sinon la police de base de Pillow à 26 px),
  JPEG qualité 82 ; appel au modèle `VISION_MODEL`, detail « high », réponse JSON, jamais de `temperature`, six à la
  fois ; texte joint : les phrases de la transcription entière dans la période (4 000 caractères au plus) ; consigne
  du banc (`planche.SYSTEME`), phrases écrites dans la langue du live ;
- lecture : phases (jeu, menu, chargement, pause, discussion, attente, hors jeu), heures relues et bornées à la période
  et à la durée, 3 instants au plus par planche, **note jetée** ; une réponse illisible ou une panne donne une planche
  vide, jamais une analyse en échec ; jetons notés sous l'appel « planche » (`/admin/couts`) ;
- usages : un candidat dont le pic tombe en « attente » ou « hors jeu » est retiré, un « menu » voit son score divisé
  par deux ; jamais un « chargement » (l'écran de mort d'un jeu d'action) ni une « discussion », jamais un marqueur ni
  une compilation, jamais un moment que la parole a proposé ou confirmé ; le nom du jeu pour le juge quand ni le profil
  ni un chapitre ne le donnent (70 % des votes, deux votes au moins) ; la phrase de l'instant et l'action de la période
  vont au juge (`expressions.juge(contexte=…)`), la seule phrase de l'instant à l'écriture des accroches, des titres et
  des posts (`copywriter.generate(action=…)`, `Brief.action` : l'action résume 8 min, hors du short) ; les instants deviennent
  des candidats d'origine « planche » (étiquette « vu à l'image »), en mode « Shorts » seulement, 5 par heure (3 à 20),
  sans recouvrir un candidat gardé, ordonnés sans la note (ceux que l'image et la parole montrent, puis le premier
  instant de chaque planche…), avec le score de la vidéo à leur pic ;
- RGPD : lecture des expressions coupée, la webcam est noircie avant la planche (`expressions.images_masquees`) ; zone
  inconnue ou webcam plein écran : aucune image ne part. La zone n'est cherchée qu'une fois pour le live : une image
  où un visage reste visible après coup (la discussion du début du live Kacky : 24 images sur 870) ne part pas, ni à
  la planche ni au juge (bilan : `visages`). La politique de confidentialité le dit.
- Bilan dans `Source.analysis["planche"]` : planches, images, jetons, secondes par phase, votes, jeu voté, retirés,
  pénalisés, ajoutés, confirmés.

Essai réel du 21/11 (les 25 min du live Trackmania à partir de 45 min, toute l'analyse avec les moments de parole,
SANS chapitre Twitch, base jetable, passerelle de la préproduction ; coûts au tarif de la configuration, 1 € et 4 € par
million de jetons d'entrée et de sortie) :

| | Analyse entière | Planche | Jeu donné au juge | Candidats | Coût mesuré |
| --- | --- | --- | --- | --- | --- |
| Sans planche (`PLANCHE=0`) | 72,6 s | — | « Autre jeu (mode générique) » | 7 (7 réactions) | 0,18 € |
| **Avec planche** | **75,4 s** | 4 planches, 50 images, 13,6 s de lecture (4,6 s d'attente après la parole) ; 15 523 jetons d'entrée, 2 890 de sortie : **0,027 €** (≈ 0,010 $ à la grille du banc, soit 0,023 $ par heure) | **« Trackmania »** (4 votes sur 4) | 11 (7 réactions, 1 parole, **3 planche**) | 0,22 € |

- Phases trouvées : jeu 1 454 s, menu 30 s, pause 15 s ; aucune attente ni hors jeu au milieu du live : rien n'est
  retiré, rien n'est pénalisé. 10 instants : 3 tombent sur un candidat déjà là, 3 sont ajoutés (le plafond de 3 pour
  25 min), jugés 56, 35 et 27 ; le premier (« il franchit le deuxième ring », 0:46:17) a le 3e potentiel de la
  vidéo mais, sans réaction forte au son, le 7e score sur 11 : la planche propose, le score classe.
- Avec le nom du jeu et ce qui se voit, le juge relève le meilleur moment (0:51:37, la carte « Cathédrale » terminée) de
  68 à 82.
- Contrôle du même code sur le DÉBUT du live (16 min, images du banc, 2 planches, 9 200 et 2 063 jetons) : attente
  405 s (le compte à rebours), discussion 299 s (la manette dépannée), menu 130 s, chargement 51 s, jeu 75 s ; sur
  15 candidats d'essai posés toutes les minutes, 6 retirés (de 0:03:00 à 0:08:00, en attente), 2 pénalisés (menus) ;
  l'instant pris entre un chargement et une attente n'est pas touché (deux phases à égale distance) ; un seul vote
  « Trackmania » : pas de nom du jeu.
