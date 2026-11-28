# VoilaClip — mesure et indicateurs

Ce document est l'interface entre le socle de la mesure et les écrans d'administration. Il dit
ce qui est mesuré, où, avec quelle formule, et ce que rend chaque fonction. Les définitions
affichées à l'écran ne se recopient pas : elles se lisent dans le code, par
`indicateurs.definitions()`.

| Quoi | Où |
| --- | --- |
| Classement d'un moment (définitions, règles) | `voilaclip/media/expressions.py`, section « classement » |
| Tables `events`, `usages`, `page_hits` | `voilaclip/models_mesure.py` |
| Table `annotations` | `voilaclip/models_admin.py` |
| Écriture de la mesure | `voilaclip/mesure.py` |
| Calculs purs (taux, appariement, F1…) | `voilaclip/qualite.py` |
| Requêtes prêtes pour les écrans | `voilaclip/indicateurs.py` |
| Tests | `tests/test_classement.py`, `tests/test_mesure.py`, `tests/test_qualite.py` |

Trois règles valent pour tout ce qui suit :

1. **Un taux n'est jamais seul.** Il est rendu comme `{"valeur", "k", "n", "ic95", "etat"}` :
   `k` cas sur `n`, intervalle de confiance à 95 % (Wilson). Sous le seuil d'effectif (20 par
   défaut, paramètre `seuil`), `valeur` et `ic95` sont `None` et `etat` vaut
   `"pas assez d'étiquettes"` ; sinon `etat` vaut `"ok"`. L'écran affiche alors ce texte, pas un chiffre.
2. **`None` veut dire « non mesuré »**, jamais zéro ni faux. Une colonne NULL, un champ absent
   d'un avis, un potentiel sans juge : tout cela reste `None` jusqu'à l'écran.
3. **La mesure ne casse rien.** Elle s'écrit à part, après coup ; une panne finit au journal.

## 1. Classement d'un moment

Cinq colonnes de `Moment` (toutes NULL possibles), remplies à l'analyse par
`expressions.classer` et, pour les moments déjà en base, par la reprise
`models_mesure.reprendre_classement` (lancée à chaque démarrage, idempotente).

| Colonne | Type | Valeurs |
| --- | --- | --- |
| `emotion` | texte | `expressions.EMOTIONS_MOMENT` : `joie, drole, surprise, rage, peur, triste, epique, aucune` |
| `classe` | texte | `expressions.CLASSES` : `mort, victoire, echec, exploit, rires, rage, peur, surprise, discussion, autre` |
| `potentiel` | entier | 0 à 100 |
| `important` | booléen | |
| `vendeur` | booléen | |

Libellés français : `expressions.CLASSES_FR` pour les classes, `scoring.LABELS_FR` pour les
émotions (« aucune » n'y est pas). Texte de chaque définition : `expressions.DEFINITIONS`
(clés `emotion`, `classe`, `potentiel`, `produit`, `important`, `vendeur`).

**Émotion** — une seule valeur, choisie dans cet ordre : le juge s'il rend une émotion
d'intensité ≥ 0,4 (`SEUIL_EMOTION`) ; sinon le visage (émotion marquée à ± 3 s du pic) ; sinon
la voix si elle ressort des autres moments de la vidéo (`relative` ≥ 0,6, `SEUIL_VOIX_RELATIVE`) ;
sinon le lexique du texte (intensité ≥ 0,4). `aucune` : au moins une lecture a eu lieu sans rien
trouver. NULL : aucune lecture (compilation, moment du direct, moment ajouté à la main).
Correspondances : visage `colère` → `rage` ; voix `colère` → `rage`, `tristesse` → `triste` ;
`calme` et `dégoût` de la voix ne sont pas repris.

**Classe** — la réponse du juge. Sans juge : l'événement de jeu le plus net du moment (signal
≥ 0,35 : victoire → `victoire`, record ou kill → `exploit`, mort → `mort`, défaite ou échec →
`echec`), sinon les rires (signal ≥ 0,35), sinon l'émotion retenue (`drole` → `rires`, `rage`,
`peur`, `surprise`, `epique` → `exploit`). NULL si aucune règle ne s'applique.

**Potentiel** — rendu par le juge, avec quatre critères de 0 à 1 (`accroche`, `chute`,
`clarte`, `emotion` ; libellés dans `CRITERES_FR`) et une `raison` d'une phrase. Sans juge : NULL.

**Produit** — le juge dit vrai ou faux ; s'y ajoute, sans modèle, une recherche de mots entiers
dans ce que dit le streamer pendant le moment : libellés et noms de domaine des liens suivis du
compte (hors plateformes : `DOMAINES_COMMUNS`), liste `produits` des réglages du compte
(`Account.settings["produits"]`, liste de textes — aucun écran ne la remplit encore), tournures
de `MOTS_PRODUIT` (« code promo », « lien en description »…).

**Important** — score ≥ seuil de publication automatique du compte
(`settings["autopublish"]["threshold"]`, que la règle soit active ou non ; 1,2 sinon,
`SEUIL_IMPORTANT_DEFAUT`), OU événement de jeu majeur (`EVENEMENTS_MAJEURS` : victoire, record),
OU marqueur du streamer (origine `marker` ou `manual`, ou signal `marker` ≥ 0,35). Toujours
mesuré : c'est aussi la marque « déjà classé » de la reprise.

**Vendeur** — potentiel ≥ 70 (`SEUIL_VENDEUR`) OU produit. NULL quand ni l'un ni l'autre n'a pu
être lu (sans juge et sans produit cité, on ne sait pas).

Le détail de la décision est gardé dans `Moment.avis` :

```
avis["sens"]        # avis du juge. Champs nouveaux quand source == "modele" :
                    #   "classe": str | None, "potentiel": int | None, "raison": str,
                    #   "criteres": {"accroche", "chute", "clarte", "emotion"} (0 à 1 ou None),
                    #   "produit": bool | None
                    # Le lexique de repli ne rend toujours que emotion, intensite, source.
avis["classement"]  # {"emotion_source": "juge" | "visage" | "voix" | "lexique" | None,
                    #  "classe_source": "juge" | "regles" | None,
                    #  "produit": bool | None, "produit_termes": [str],
                    #  "important_motifs": ["score", "evenement", "marqueur"], "seuil_important": float,
                    #  "vendeur_motifs": ["potentiel", "produit"]}
```

Limites : le classement est posé à l'analyse et ne suit pas un changement de seuil du compte ;
un moment du direct ou ajouté à la main n'est classé qu'au démarrage suivant (reprise) ; le juge
ne voit que deux images et le texte, pas la vidéo ; aucune vue réelle ne nourrit le potentiel.

**Vie privée** — quand le streamer a coupé « lecture des expressions »
(`settings["expressions"] = False`), `expressions.images_du_juge` noircit la zone de la webcam
(celle trouvée par l'analyse et celle réglée à la main) dans les images envoyées au juge ; si
cette zone n'est pas connue, ou si la webcam occupe tout l'écran, aucune image ne part : le juge
travaille sur le texte seul.

## 2. Tables

### `events` (`models_mesure.Event`)

`id`, `name`, `account_id` (NULL possible), `user_id` (NULL possible), `props` (JSON),
`created_at`. Index `(name, created_at)` et `(account_id, created_at)`. Pas de clé étrangère : la
mesure survit à un compte supprimé.

Liste fermée `mesure.EVENTS`. Les cinq premiers ci-dessous sont tracés tout seuls
(`mesure.AUTOMATIQUES`) ; les autres sont réservés : aucun code ne les trace encore.

| Nom | Quand | `props` |
| --- | --- | --- |
| `source_importee` | une source est créée (envoi, VOD, direct) | `source_id`, `kind` |
| `source_prete` | `Source.status` passe à `ready` (peut se répéter après un moment ajouté à la main) | `source_id` |
| `short_pret` | `Short.status` passe à `ready` | `short_id`, `source_id`, `premier` (faux pour un remontage) |
| `short_valide` | `Short.status` passe à `approved` depuis `ready` ou `rejected` — ou dès la fin du montage, par la règle de publication automatique du compte | `short_id`, `source_id`, `automatique` (vrai : par la règle) |
| `short_refuse` | `Short.status` passe à `rejected` | `short_id`, `source_id` |
| `inscription`, `connexion` | à brancher | |
| `publication_programmee`, `publication_faite`, `publication_echouee` | à brancher ; `publication_faite` l'est pour une publication faite à la main (publication assistée, `voilaclip/assiste.py`) | `short_id`, `reseau`, `manuelle` |
| `partage_cree`, `partage_vu` | à brancher | |
| `abonnement_demarre`, `abonnement_arrete` | à brancher | |

### `usages` (`models_mesure.Usage`)

`id`, `kind`, `quantity`, `unit`, `cost_eur` (NULL possible), `account_id` (NULL pour les tâches
d'entretien), `source_id`, `short_id`, `job_id` (NULL possibles), `meta` (JSON), `created_at`.

| `kind` | `unit` | Écrit par | `meta` | Tarif (réglage) |
| --- | --- | --- | --- | --- |
| `calcul` | `s` | le worker, une ligne par tâche exécutée (échecs compris) | `tache` (type de tâche), `echec` | `TARIF_CALCUL_EUR_SECONDE` (0,00004) |
| `transcription` | `min` | `media/transcribe.py`, une ligne par appel réussi | `moteur` | `TARIF_TRANSCRIPTION_EUR_MINUTE` (0,006) ; 0 € pour un moteur local |
| `jetons_entree` | `jeton` | juge et textes, quand la passerelle rend `usage` | `appel` (`juge`, `textes`), `modele` | `TARIF_JETONS_ENTREE_EUR_MILLION` (1,0) |
| `jetons_sortie` | `jeton` | idem | idem | `TARIF_JETONS_SORTIE_EUR_MILLION` (4,0) |
| `stockage` | `go_mois` | personne encore : le stockage est estimé (§ 4, coûts) | | `TARIF_STOCKAGE_EUR_GO_MOIS` (0,02) |

`cost_eur` = quantité × tarif du jour de l'écriture : changer un tarif ne réécrit pas le passé.
Les défauts sont prudents et repris de docs/PLAN.md § 2 ; ceux des jetons sont à régler sur la
grille de la passerelle. Les consommations d'une tâche sont écrites à sa fin : une tâche tuée en
cours de route (conteneur arrêté) ne laisse aucune ligne. Les rédactions du blog notent leurs jetons
(appel « blog »), sans compte ; la relecture des faits avant une publication d'office (« blog_relecture ») et la
proposition de mots-clés quand la file est vide (« blog_mots_cles ») aussi.

### `page_hits` (`models_mesure.PageHit`)

`id`, `day` (UTC), `path`, `lang`, `referer_host`, `hits`. Unique sur
`(day, path, lang, referer_host)`. Compteur anonyme : ni adresse IP, ni cookie, ni identifiant,
ni chaîne de requête. `referer_host` : nom d'hôte du site d'origine, `interne` pour le nôtre,
vide s'il manque. Comptées : les réponses HTML 200 des GET dont le chemin passe
`mesure.page_comptable` (hors `/app`, `/api`, `/static`, `/admin`, `/media`, `/invitation`,
`/auth`, `/p`, `/l`, `/webhooks`, `/sante`, avec ou sans préfixe de langue, et hors tout chemin
dont un segment ressemble à un identifiant ou à un jeton), robots écartés (`mesure.est_robot`).
Ce sont des pages vues, pas des visiteurs : rien ne permet de reconnaître une même personne.

### `annotations` (`models_admin.Annotation`)

`id`, `source_id` (clé étrangère, supprimée avec la source), `account_id`, `start`, `end`
(secondes de la source), `kind`, `emotion`, `important`, `vendeur`, `note`, `author_id`,
`created_at`. `kind` : une classe de `expressions.CLASSES`, ou `models_admin.AUCUN_MOMENT`
(`"aucun"`) pour dire « j'ai regardé, il n'y a pas de bon moment ici ». `emotion` : une valeur
de `expressions.EMOTIONS_MOMENT`. `important`, `vendeur` : NULL = la personne ne s'est pas
prononcée (lus par aucun indicateur pour l'instant).

Convention : **une vidéo qui porte au moins une annotation est tenue pour annotée en entier.**
Un moment proposé qui n'y recouvre aucune annotation est une fausse alerte. L'écran d'annotation
doit donc faire annoter toute la vidéo, ou poser un `aucun`.

## 3. Écrire la mesure (`voilaclip/mesure.py`)

```python
mesure.track(s, name, *, account_id=None, user_id=None, **props) -> bool
mesure.record_usage(kind, quantity, *, unit=None, cost_eur=None, account_id=None, source_id=None,
                    short_id=None, job_id=None, **meta) -> None
mesure.record_tokens(appel, usage, *, modele="") -> None      # `usage` : champ de la réponse de la passerelle
mesure.cout(kind, quantity) -> float | None                    # quantité × tarif unitaire
mesure.debut_tache(job) -> dict | None ; mesure.fin_tache(suivi, *, echec=False) -> None   # le worker
mesure.PageHits                                                # intergiciel ASGI, déjà branché
mesure.page_comptable(path) -> bool ; mesure.est_robot(user_agent) -> bool
mesure.compter_page(path, lang, referer_host, day=None) -> None
```

- `track` : voir docs/CONVENTIONS.md, « Tracer un événement ».
- `record_usage` ne lève jamais. Dans une tâche du worker, la ligne prend le compte, la source,
  le short et la tâche en cours, et s'écrit à la fin de la tâche ; ailleurs elle s'écrit tout de
  suite. Un genre hors de `mesure.USAGES` est ignoré (journal).
- `record_tokens` lit `prompt_tokens` / `completion_tokens` (ou `input_tokens` /
  `output_tokens`). Sans ce détail, rien n'est noté.

## 4. Lire les indicateurs (`voilaclip/indicateurs.py`)

Toutes les fonctions prennent une session et rendent un dictionnaire qui passe tel quel dans
`json.dumps`. Période : `debut` inclus, `fin` exclu, dates avec fuseau ; par défaut les 30
derniers jours. `account_id` restreint à un compte. `seuil` : effectif minimal d'un taux (20).
Chaque résultat daté porte `"periode": {"debut", "fin", "jours"}`.

### `definitions() -> dict`

`{"classement": {...}, "qualite": {...}, "activite": {...}, "seuils": {"effectif", "recouvrement",
"vendeur", "important_defaut", "comparaison"}, "classes": CLASSES_FR, "emotions": [...],
"evenements": [...], "consommations": {genre: unité}}`. Les trois premiers sont des textes à
afficher tels quels à côté des chiffres.

### `detection(s, *, debut=None, fin=None, account_id=None, verite="auto", seuil=20) -> dict`

Les moments sont ceux créés dans la période.

**Vérité** (`verite`) :
- `annotations` : seules les vidéos annotées comptent. Proposés = moments d'origine `auto` ou
  `live`, quel que soit leur état ; vrais = annotations dont `kind` ≠ `aucun`.
- `decisions` : moment `auto` ou `live` gardé (`status == "kept"`) = bonne détection ; refusé =
  fausse alerte ; moment d'origine `manual` ou `marker` non refusé = moment manqué ; un moment ni
  gardé ni refusé ne compte pas (une publication automatique ne vaut pas décision).
- `auto` (défaut) : les annotations s'il y en a sur les vidéos de la période, sinon les décisions.

**Appariement** (annotations) : un moment proposé et une annotation se correspondent quand leur
partie commune couvre au moins 50 % de la plus courte des deux fenêtres
(`qualite.RECOUVREMENT_MIN`). Un à un, par recouvrement décroissant, le mieux noté d'abord à
égalité ; une seconde proposition sur la même annotation est une fausse alerte. Pourquoi pas
intersection ÷ union : un short dure 15 à 60 s, une annotation peut ne marquer que la chute ou
toute la séquence ; on mesure si le moment a été trouvé, pas si la coupe est la bonne (c'est le
rôle de `bornes`).

Formules : précision = VP ÷ (VP + FP) ; rappel = VP ÷ (VP + FN) ; F1 = 2 VP ÷ (2 VP + FP + FN).

```
{"periode", "verite": "annotations" | "decisions", "etiquettes": int, "videos": int,
 "global":      {"vp", "fp", "fn", "precision": taux, "rappel": taux,
                 "f1": {"valeur", "n", "ic95": None, "etat"}},
 "par_video":   [{"cle": source_id, ...comme global}],     # triés par effectif décroissant
 "par_jeu":     [{"cle": clé du jeu, ...}],
 "par_classe":  [{"cle": classe | "non classé", ...}],
 "precision_k": [{"premiers": 1 | 3 | 5, ...taux}],        # k mieux notés de chaque vidéo, mis en commun
 "courbe":      {"n", "etat", "points": [{"seuil", "precision", "rappel", "f1", "vp", "fp", "fn"}]},
 "calibration": [{"de", "a" (None : tranche ouverte), "gardes": taux}],
 "bornes":      {"n", "corriges": taux,
                 "debut": {"n", "ecart_moyen", "ecart_median", "sens_moyen"}, "fin": {...}},
 "signaux":     {"gardes": int, "refuses": int,
                 "signaux": [{"signal", "gardes": taux, "refuses": taux, "ecart"}]}}
```

- `courbe` : à chaque seuil de score, seuls les moments notés au moins autant restent proposés ;
  une bonne détection passée sous le seuil devient un moment manqué. Valeurs brutes des points
  (25 au plus), `etat` pour l'ensemble.
- `calibration` : tranches de `qualite.TRANCHES_SCORE` (0 ; 0,25 ; … ; 1,5 ; 2,0 et plus).
- `bornes` : moments gardés hors ajout à la main ; écart en secondes entre `auto_start` /
  `auto_end` et `start` / `end`, sur les bornes déplacées de plus de 0,06 s ; `sens_moyen` > 0 :
  le streamer coupe plus tard que la proposition.
- `signaux` : moments `auto` ou `live` gardés et refusés ; un signal est présent à 0,35 ou plus ;
  triés du plus lié aux gardés au plus lié aux refusés.

Limites. Avec les décisions, le rappel est surestimé : un bon moment que ni l'outil ni le
streamer n'ont relevé n'existe nulle part. Le score dépend des poids appris par chaque compte :
courbe et calibration mêlent des échelles différentes dès qu'il y a plusieurs comptes (filtrer
par `account_id`). Une nouvelle analyse supprime les moments encore proposés : leur trace
disparaît. Le F1 n'a pas d'intervalle de confiance. Par classe, le rappel n'a de sens qu'avec
des annotations (un moment manqué par décision n'a pas de classe).

`elements_detection(s, *, debut, fin, account_id, verite) -> (vérité, éléments)` rend les
éléments étiquetés (`{"verdict": "vp" | "fp" | "fn", "source_id", "jeu", "classe", "score"}`) pour
qui veut appeler lui-même les fonctions de `qualite`.

### `humeurs(s, *, debut=None, fin=None, account_id=None, seuil=20) -> dict`

```
{"periode", "moments": int,
 "retenue":    repartition,                    # Moment.emotion
 "aucune":     taux,                           # part de « aucune » parmi les émotions mesurées
 "detectee":   taux,                           # part des moments lus où une émotion est détectée (≠ « aucune »)
 "par_source": {"juge": repartition, "lexique": repartition, "voix": repartition, "visage": repartition},
 "accord":     {"juge_voix": taux, "juge_visage": taux, "voix_visage": taux},
 "confusion":  {"categories": [...], "matrice": [[int]], "n", "non_mesure",
                "exactitude": taux, "f1_macro": {"valeur", "n", "classes", "etat"},
                "par_classe": [{"classe", "support", "lus", "precision", "rappel", "f1"}]}}
repartition = {"n", "mesures", "non_mesure", "parts": [{"cle", "k", "n", "valeur"}]}
```

- Chaque source est ramenée au vocabulaire commun. `juge` : avis de source `modele` ; `lexique` :
  avis de source `lexique` ; `voix` : `avis["voix"]` (`calme`, `dégoût` → `aucune`) ; `visage` :
  `avis["visage"]`, présent seulement quand une émotion y est marquée — le visage n'a donc jamais
  de « aucune », et sa part de non mesuré mêle « pas de webcam » et « visage neutre ».
- `accord` : parmi les moments lus par les deux sources, part où elles disent la même chose.
- `confusion` : couples (émotion retenue du moment, émotion de l'annotation appariée) ;
  `matrice[i][j]` = annotés `categories[i]`, lus `categories[j]` ; exactitude = diagonale ÷ `n` ;
  F1 macro = moyenne des F1 des émotions annotées au moins une fois (`classes`). Vide sans
  annotation portant une émotion.

### `classes(s, *, debut=None, fin=None, account_id=None, seuil=20) -> dict`

```
{"periode", "moments": int,
 "classe":    repartition,
 "important": {...taux, "non_mesure": int},    # k importants sur n moments mesurés
 "vendeur":   {...taux, "non_mesure": int},
 "potentiel": {"n", "non_mesure", "moyenne", "mediane", "tranches": [{"de", "a", "k"}]},   # de 10 en 10
 "vendeurs_resultat": {"vendeurs": {"n", "mediane", "moyenne"}, "autres": {...},
                       "rapport_medianes", "etat"}}
```

`vendeurs_resultat` : vues par publication (`stats.views_of`) des publications parties et déjà
relevées, selon que le moment du short est vendeur ou non ; le rapport des médianes n'est donné
qu'à partir de 5 publications par groupe (`qualite.SEUIL_COMPARAISON`). Limite : les vues
dépendent du réseau et de l'âge de la publication, qui ne sont pas neutralisés.

### `entonnoir(s, *, debut=None, fin=None, seuil=20) -> dict`

```
{"periode", "pages_vues": int, "inscriptions_pour_100_pages_vues": float | None,
 "etapes": [{"cle", "n", "depuis_inscription": taux, "depuis_precedente": taux}]}
```

Cohorte : les comptes créés dans la période (`Account.created_at`). Étapes, lues dans les
tables métier : `inscription` (sans taux) ; `premiere_video` (une source au moins) ;
`premier_short_pret` (un short monté) ; `premier_short_valide` (un short validé, programmé ou
publié, ou un moment gardé hors ajout à la main) ; `premiere_publication` (une publication
partie) ; `abonnement` (formule payante en cours). `depuis_precedente` : part des comptes de
l'étape d'avant qui ont aussi atteint celle-ci. `pages_vues` : somme de `page_hits` sur la
période. Limites : les pages vues ne sont pas des visiteurs, d'où un rapport et non un taux de
conversion. Les espaces marqués « internes » sont écartés (voir « Espaces internes »).

### `inscriptions.decompte(s) -> dict` (`voilaclip/inscriptions.py`, lot « comparatif », 21/11/2026)

```
{"comptes": int, "question_posee": int,
 "avant": [{"cle": "rien" | "twitch" | "ia" | "monteur" | "outil" | "autre" | "", "n"}],
 "origines": [{"cle": depuis | "utm:<source>" | "" | "…", "n"}]}
```

Bloc « Les inscriptions » de `/admin/croissance` (CSV : tableaux `avant` et `origines_inscriptions`). `avant` : réponse
facultative à « Qu'utilisais-tu avant pour tes shorts ? » (`Account.settings["avant"]`, liste fermée, `""` = question
vue et laissée sans choix, grâce au champ caché `avant_posee` du formulaire), sur les seuls espaces qui portent la clé :
ceux à qui la question a été posée (`question_posee`). Un espace qui ne l'a jamais vue (Google, Twitch, créé avant la
question) n'y compte pas, au lieu de grossir « Sans réponse » (relecture du 21/11/2026). `origines` :
`Account.settings["origine"]` de tous les espaces — le `depuis` du bouton (`comparatif`, `blog-<slug>`), sinon la page
du site d'où vient le clic vers /inscription ou /connexion (`site.page_de`, Referer de même origine), sinon
`utm:<utm_source>` ; `""` = non notée ; vingt lignes au plus, le reste dans `…`. Des nombres d'espaces, hors espaces
internes : ni nom, ni adresse. Limites : la question n'est posée qu'à l'inscription par adresse et mot de passe (ni
Google, ni Twitch, ni liste d'attente) ; un navigateur qui n'envoie pas Referer laisse l'origine non notée.

### `activite(s, *, semaines=12, fin=None, account_id=None, seuil=20) -> dict`

```
{"semaines": [{"semaine": "2026-11-09",          # lundi 00:00 UTC ; de la plus ancienne à la semaine en cours
               "comptes_actifs", "videos", "heures_traitees", "shorts_proposes",
               "shorts_valides", "shorts_valides_auto", "shorts_refuses",   # None avant la mise en service
               "shorts_publies", "publications", "taux_validation": taux | None}],
 "mesure_depuis": date du premier événement | None,
 "etoile_polaire": {"cle": "shorts_publies", "semaine_en_cours": int, "semaine_precedente": int | None}}
```

- `comptes_actifs` : comptes ayant importé une vidéo, validé ou refusé un short, ou publié.
- `heures_traitees` : durée des sources créées dans la semaine, hors sources en échec.
- `shorts_proposes` : shorts créés. `shorts_valides`, `shorts_refuses` : événements
  `short_valide` (hors automatiques) et `short_refuse`, shorts distincts.
- `shorts_publies` : shorts distincts ayant une publication partie dans la semaine — **l'étoile
  polaire du produit**. `publications` : nombre de publications parties.
- `taux_validation` = validés ÷ (validés + refusés).

### `couts(s, *, debut=None, fin=None, account_id=None) -> dict`

```
{"periode", "total_eur", "lignes": int, "sans_tarif": int,
 "par_genre": {genre: {"quantite", "unite", "cout_eur", "lignes"}},      # les cinq genres, même vides
 "passerelle_eur",                                                        # transcription + jetons
 "par_source": {"valeur", "n"}, "par_short": {"valeur", "n"}, "par_heure_video": {"valeur", "n"},
 "sources_les_plus_cheres": [{"source_id", "cout_eur", "heures"}],        # 10 au plus
 "stockage_estime_eur"}
```

Les trois ratios divisent le coût rattaché à une source par le nombre de sources, de shorts et
d'heures de vidéo (durée des sources encore en base) qui apparaissent dans les consommations de
la période ; `valeur` None quand `n` vaut 0. `stockage_estime_eur` : taille des sources créées
dans la période × durée de conservation (`SOURCE_RETENTION_DAYS`) × tarif — une estimation, hors
`total_eur`. Limites : rien n'est mesuré avant la mise en service ; le coût par short compte
aussi l'analyse de la vidéo ; les jetons du blog ne sont rattachés à aucun espace.

### `revenus(s) -> dict` et `roi(s, *, debut=None, fin=None) -> dict`

```
revenus : {"comptes", "payants", "revenu_mensuel_eur", "revenu_moyen_par_payant_eur",
           "par_formule": [{"formule", "nom", "prix_eur", "comptes", "payants", "revenu_eur"}]}
roi :     {"periode", "revenu_mensuel_eur", "payants", "cout_variable_eur",
           "cout_variable_mensualise_eur", "passerelle_mensualisee_eur", "cout_fixe_eur_mois",
           "marge_variable_eur", "taux_marge_variable", "marge_apres_fixe_eur", "taux_marge_apres_fixe",
           "cout_total_eur_mois", "roi"}
```

Revenu mensuel = prix de `billing.PLANS` × comptes payants aujourd'hui (formule payante dont
l'abonnement n'est ni résilié ni impayé, `billing.plan_of`) ; ce n'est pas l'encaissé de Stripe.
Marge variable = revenu − coût variable ramené à 30 jours. Marge après frais fixes = revenu −
passerelle ramenée à 30 jours − `COUT_FIXE_EUR_MOIS` (100 € par défaut : les serveurs, dont le
calcul est déjà une part). Les taux sont None sans revenu. Retour sur investissement (`roi`) =
marge après frais fixes ÷ coûts du mois (`cout_total_eur_mois` = passerelle ramenée à 30 jours +
frais fixes) ; None sans coût, −1 quand rien ne rentre.

### `sante(s, *, jours=7) -> dict`

```
{"jours",
 "file":     {"en_attente", "en_cours", "echecs", "faites", "attente_la_plus_longue_s": float | None},
 "par_type": [{"type", "en_attente", "en_cours", "echecs", "faites", "duree_mediane_s", "durees": int}],
 "sources":  {"en_echec": int, "motifs": [{"motif", "n"}],
              "recentes": [{"source_id", "account_id", "motif", "quand"}]}}
```

En attente et en cours : toute la file ; échecs, tâches faites et durées : les `jours` derniers
jours. Durée médiane : consommations `calcul` par type de tâche. Sources en échec : celles
modifiées dans la période, motif = `Source.error` (120 caractères).

### Espaces internes, filtre par jeu

`Account.settings["interne"] = True` (posé depuis `/admin/espaces/<id>`) sort un espace de TOUS les
indicateurs : `indicateurs.comptes_internes(s)` en rend les identifiants, et chaque fonction les écarte,
sauf quand on lui demande cet espace précis (`account_id`). `detection`, `humeurs`, `classes`,
`elements_detection` et les fonctions ci-dessous acceptent aussi `jeu` (clé de `media.games.GAMES`,
lue sur la vidéo du moment).

### Agrégats des écrans d'administration

Mêmes paramètres (`debut`, `fin`, `account_id`, `jeu` quand il a un sens), mêmes règles.

- `videos(s, …)` → `{"periode", "videos", "duree": {"n", "non_mesure", "min_s", "max_s", "moyenne_s",
  "mediane_s", "total_heures"}, "par_origine": [{"cle", "n", "heures"}], "par_jeu": […], "par_etat":
  {"pretes", "en_cours", "en_echec", "motifs": [{"motif", "n"}]}, "moments_par_video" et
  "shorts_par_video": {"n", "moyenne", "mediane", "min", "max"}, "recentes": [20 au plus]}`. Durées :
  vidéos de durée connue, hors échecs. Moments et shorts par vidéo : sur les vidéos prêtes.
- `signaux(s, …, seuil=20)` → `{"periode", "moments", "mesures", "non_mesure", "seuil_signal", "effets":
  [{"cle", **taux}], "actions": [{"cle", **taux}], "sans_effet": taux, "sans_action": taux}`. Effets
  (`EFFETS`) : `laugh, scream, loud, chat, react, motion` ; actions (`ACTIONS`) : `death, kill, victory,
  defeat, record, fail, marker`. Présent : signal ≥ 0,35 (`qualite.SIGNAL_PRESENT`) ; `marker` vaut aussi
  pour un moment d'origine `marker` ou `manual`. Un moment sans signaux relevés est « non mesuré ».
- `audience(s, …, seuil=5)` → `{"periode", "publications", "mesurees", "non_mesurees",
  "seuil_comparaison", "ensemble": groupe, "par_action": [groupe], "par_emotion": [groupe], "par_classe":
  [groupe], "vendeurs" et "importants": {"oui": {"n", "mediane", "moyenne"}, "non": {…},
  "rapport_medianes", "etat", "non_mesure"}, "meilleurs": [10 shorts au plus]}` avec `groupe = {"cle",
  "n", "shorts", "vues", "moyenne", "mediane", "rapport_mediane", "etat"}`. Population : publications
  parties dans la période et déjà relevées (`stats.updated`) ; une publication compte dans chaque
  action de son moment. `rapport_mediane` (groupe ÷ ensemble) est None sous `seuil` publications, avec
  `etat` = « pas assez de publications ».
- `ensemble(s, …)` → comptes, comptes actifs, vidéos (importées, traitées), heures, shorts proposés,
  validés, refusés (état d'aujourd'hui des shorts créés dans la période), shorts publiés, taux de
  validation (événements, comme `activite`), publications, publications sans relevé, vues.
- `etoiles(s, *, fin=None)` → `{"shorts_publies": {"semaine_en_cours", "semaine_precedente"},
  "streamers_actifs": {"valeur", "en_essai", "payants", "comptes", "seuil": 3, "jours": 7, "presque"},
  "heures_live": {"valeur": None, "etat": "non mesuré"}}`. Streamer actif : au moins 3 shorts distincts
  avec une publication partie sur 7 jours glissants. Les heures regardées en live restent None tant que
  le nombre de spectateurs d'un live n'est pas relevé.
- `espaces(s)` → `{"espaces": [{"account_id", "nom", "formule", "formule_effective", "payant",
  "interne", "essai_fin", "membres", "prenoms", "videos", "shorts", "derniere_activite",
  "cout_mois_eur", "cree_le"}], "internes"}` — aucune adresse, les prénoms seulement.
- `marges(s, *, debut, fin)` → marge variable par espace (prix de la formule si l'espace paie, moins le
  coût de la période ramené à 30 jours).
- `postes(s, …)` → `{"periode", "n": {"videos", "shorts", "heures"}, "postes": [{"cle", "cout_eur",
  "estime", "par_video", "par_short", "par_heure", "estimation_par_heure"}], "total": {…}}`. Postes :
  `calcul`, `transcription`, `redaction` (jetons du juge et des textes), `stockage` (ESTIMÉ, jamais
  mesuré). `ESTIMATION_PLAN` reprend docs/PLAN.md § 2, en euros par heure de vidéo.
- `traitement(s, *, debut, fin, account_id=None, limite=30)` → temps de traitement des vidéos importées dans
  la période, d'après les consommations `calcul` (une ligne par tâche du worker) : `{"periode", "videos",
  "mesurees", "non_mesurees", "rapport": {"n", "moyenne", "mediane", "min", "max"},
  "plus_longues_que_la_video", "delai": {…}, "etapes": {"recuperation_s", "analyse_s", "montage_s",
  "total_s"}, "recentes": [{"source_id", "account_id", "espace", "etat", "cree_le", "duree_s",
  "recuperation_s", "analyse_s", "montage_s", "montages", "echecs", "total_s", "rapport", "delai_s"}]}`.
  Étapes (`ETAPES_TRAITEMENT`) : `ingest` → récupération ; `analyze`, `recaler` → analyse ; `render` →
  montage ; les autres tâches (publication…) ne sont pas du traitement. `rapport` = temps de traitement ÷
  durée de la vidéo (au-dessus de 1 : traiter dure plus que la vidéo) ; `delai_s` = de l'import à la fin de
  la dernière tâche finie dans les 24 heures, attente dans la file comprise. Une étape sans ligne vaut
  None ; `rapport` et `delai_s` ne sont donnés que pour une vidéo prête. Population : vidéos de durée
  connue, espaces internes COMPRIS (on mesure la machine). Limite : une tâche tuée en route n'écrit rien,
  le temps réel est alors plus long que le temps mesuré.
- `demandes(s, *, debut, fin, limite=200)` → demandes du formulaire de contact (`contact_requests`), la
  plus récente d'abord : `{"periode", "demandes", "ordinaires", "transmises", "en_attente", "robots",
  "transmission", "par_page": [{"cle", "n"}], "par_provenance": […], "lignes": [{"id", "quand", "nom",
  "chaine", "message", "langue", "page", "entree", "provenance", "referent", "utm", "motif", "transmise",
  "transmise_le", "erreur"}]}`. `robots` : envois gardés avec un motif (`piege`, `trop_rapide`), jamais
  transmis ; les répartitions portent sur les demandes ordinaires. L'adresse e-mail n'est rendue nulle
  part ; en JSON (`/api/admin/indicateurs/demandes`) les `lignes` ne sortent pas.
- `tarifs()` → les tarifs unitaires en vigueur ; `taches(s, *, jours)` → derniers échecs de la file (le
  seul NOM de l'exception et le message neutre montré au streamer) et dernier passage de chaque tâche
  périodique ; `disque()` → espace du disque qui porte `DATA_DIR` (None partout s'il n'est pas lisible) ;
  `filtres(s)` → espaces et jeux proposés par les filtres.

Écrans : `voilaclip/web/admin.py` (pages sous `/admin`, CSV par `?format=csv&tableau=<clé>`, JSON sous
`/api/admin/indicateurs/<nom>` avec le jeton d'administration ; `GET /api/admin/indicateurs` en donne
la liste).

## 5. Calculs purs (`voilaclip/qualite.py`)

Sans base ni réseau, pour un écran ou un script qui a déjà ses données.

```python
wilson(k, n, z=Z95) -> [bas, haut] | None
taux(k, n, *, seuil=20) -> {"valeur", "k", "n", "ic95", "etat"}
recouvrement((a0, a1), (b0, b1)) -> float
apparier(proposes, verites, *, minimum=0.5) -> {"paires": [(i, j, r)], "fp": [i], "fn": [j]}
mesures(vp, fp, fn, *, seuil=20) -> {"vp", "fp", "fn", "precision", "rappel", "f1"}
detection(elements, *, seuil=20) ; precision_k(elements, ks=(1, 3, 5), *, seuil=20)
courbe_precision_rappel(elements, *, points=25, seuil=20) ; calibration(elements, tranches, *, seuil=20)
ecart_bornes(moments, *, seuil=20) ; presence_signaux(moments, *, seuil=20)
repartition(valeurs, categories=()) ; accord(paires, *, seuil=20)
confusion(paires, categories=(), *, seuil=20) ; comparer_vues(vendeurs, autres, *, seuil=5)
mediane(valeurs) ; moyenne(valeurs)
```

Constantes : `SEUIL_EFFECTIF` (20), `SEUIL_COMPARAISON` (5), `RECOUVREMENT_MIN` (0,5),
`BORNE_CORRIGEE` (0,06 s), `SIGNAL_PRESENT` (0,35), `TRANCHES_SCORE`, `PAS_ASSEZ`, et les textes
`DEFINITIONS` (`verite`, `appariement`, `precision`, `rappel`, `f1`, `precision_k`, `intervalle`,
`calibration`, `bornes`, `signaux`, `confusion`).
