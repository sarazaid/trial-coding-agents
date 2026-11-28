# Effets de montage : la recette d'un short

Lot « créatif » (novembre 2026). Code : `voilaclip/media/effets.py` (recette, dosage, ligne de temps, graphe),
`voilaclip/bibliotheque.py` (médias importés par le streamer), `voilaclip/web/creatif.py` (écrans),
`pipeline.render_short` (branchement). Recherche qui fixe ce qu'on a le droit d'embarquer : `voilaclip-dev/notes/effets-memes.md`
et `voilaclip-dev/notes/musique-memes-suite.md`.

## Règle d'or

**Tout ce que VoilaClip pose dans un short est fabriqué ici** (calcul d'image, dessins ASS, carton dessiné par nous,
police Anton déjà embarquée), ou vient d'une licence consignée : les sept émojis Noto Emoji (Apache 2.0) de
`voilaclip/assets/emojis/` (fiche : `LICENCES.md`, notice et texte de la licence à côté). Aucun extrait, image, son,
musique ou habillage d'une œuvre de tiers : ni Bob l'éponge, ni mèmes vidéo, ni GIF de GIPHY ou KLIPY, ni émotes
mondiales de Twitch, ni banques de vidéos (accord écrit nécessaire), ni police ou dessin « à la manière de ».
Ce qu'un streamer veut citer, **il l'importe lui-même** dans « Ta bibliothèque », après avoir coché la garantie.

## La recette

Gardée avec le short : `Short.variants["montage"]`.

```json
{"v": 1, "style": "dynamique" | "sobre" | "dejante" | null, "modifie": false, "attente": false,
 "applique": "dynamique", "net": true, "rendu_s": 28.0,
 "effets": [{"id": "a3", "nom": "gel", "repere": "pic", "t": 26.0, "ts": 16.6, "auto": true,
             "reglages": {"duree": 0.7}, "son": ""}]}
```

- `style` : celui du short ; `null` = le style de l'espace (`Account.settings["montage_style"]`, défaut « dynamique »).
- `applique` : le style réellement monté ; `net` : le moment a-t-il un pic net (sinon il reste sobre).
- `t` : instant dans la **source** ; `ts` : instant dans le **short monté** (écrit au montage, affiché sur la page).
- `repere` : `debut`, `avant_pic`, `pic`, `apres_pic`, `fin` (ajouts du streamer, résolus au montage), `instant`
  (posé par le calcul), `compilation` (carton d'une compilation).
- `auto` : posé par le calcul (`true`) ou ajouté par le streamer (`false`).
- `modifie` : le streamer a retiré un effet automatique ; la liste automatique est alors figée (le prochain montage ne
  le repose pas). Changer de style la libère : effets automatiques recalculés, ajouts du streamer gardés.
- `attente` : un changement est noté et sera appliqué au prochain remontage.
- `ignore` : l'effet n'a pas pu être monté (`conflit` avec un autre effet de temps, `media` supprimé…).
- `son` : nom de l'effet sonore de `media.sfx` posé sur l'effet (`sfx.poser_sons`, voir « Le son »).
- La recette garde aussi `son` (le son du short) : `musique` (une ambiance, « aucune », ou absent = selon l'espace),
  `volume`, `effets` (effets sonores), et ce que le dernier montage a trouvé et fait (`trouvee`, `posee`, `raison`,
  `fond`, `rendu_s`).

**Un short sans recette** (tous les shorts montés avant ce lot) se remonte EXACTEMENT comme avant : aucune fonction
de `effets` n'est appelée (empreintes figées : `tests/test_creatif.py`). Un short jamais monté reçoit sa recette au
premier montage. Le style « Sobre » produit le graphe d'origine à l'identique (`composer` rend `None`).

## Les effets et leurs déclencheurs

| Effet (`nom`) | Déclencheur automatique | Réglage | Fort ? | Ajout à la main |
| --- | --- | --- | --- | --- |
| `zoom_lent` | toujours, au pic (le montage de toujours) ; en dynamique/déjanté : montée 2,5 s avant le pic | 100 → 106-110 % | non | non |
| `zoom_appui` | pic d'un cri, d'un rire, d'un pic net sans nature ; victoire où l'on parle ; événement lu à l'écran ; mot fort dit hors du pic | +14 % en 0,12 s, tenu 0,8 s, sur le visage ou l'action | oui | oui |
| `gel` | mort lue à l'écran (calé sur l'instant de l'action si connu, jamais au milieu d'un mot) | 0,7 s (0,9 en déjanté), désaturé, resserré | oui | oui |
| `ralenti` | victoire lue à l'écran, **seulement si personne ne parle** (jamais de ralenti sur la voix) | 50 %, 0,5 s avant et 0,7 s après le pic | oui | oui |
| `accelere` | moment de 30 s ou plus avec un passage de 4 s sans un mot avant le pic (jamais dans les 3 premières s ni les 3 s avant le pic) | ×2,5 (×3 en déjanté), son baissé, double chevron | non | non |
| `secousse` | cri ; en déjanté aussi une mort lue à l'écran hors du pic | 0,3 s, ±12 px | oui | oui |
| `flash` | déjanté : au pic (mort, victoire, cri, pic net) | 3 images, blanc dégressif ; un par seconde au plus | oui | oui |
| `carton` | compilation : « 3 essais plus tard… » ; déjanté : ellipse sur un creux de 6 s ou plus (« Quelques instants plus tard… ») | 1,3 s, notre fond, Anton | oui | oui (« Quelques instants plus tard… », « Pendant ce temps… », « N essais plus tard… ») |
| `mot` | le mot **réellement dit** autour du pic (« QUOI ?! », « LET'S GO ! »…), sinon ce que l'écran a montré (« RIP », « GG ») ; jamais inventé | 0,9 s, jaune des sous-titres, hors sous-titres | non | oui (16 caractères) |
| `emoji` | rire, victoire, cri, mort (déjanté) ; dynamique 3 au plus, déjanté 6 au plus | 0,9-1 s, rebond, hors visage et sous-titres | non | oui |
| `cercle` / `fleche` | seulement quand le point d'action est connu (lecture de l'écran) et dans le cadre du jeu | 0,7-0,9 s | non | non |
| `rejouer` | sobre : le moment rejoué au ralenti à la fin, comme avant (réglage « ralenti » + étiquettes) ; déjanté : idem, jamais après un ralenti au pic | morceau `montage.replay_piece` | oui | non |
| `insert` | jamais automatique : posé par le streamer depuis sa bibliothèque | plein écran (pause), incrustation dans un coin (1 à 5 s), son seul | oui | oui |

Les cartons et mots incrustés dans la vidéo sont dans la langue des posts de l'espace (six langues pour les cartons).

## Dosage

- **Un moment sans pic net reste sobre** dans tous les styles (`effets.genre` rend « »).
- **Budget d'effets forts** (`effets.budget`) : sobre 0 (le montage d'origine seul), dynamique 3 (moins de 30 s) ou
  4, déjanté 6 ou 8 ; +1 par tranche de 15 s au-delà de 45 s.
- **Jamais deux gestes forts à moins de 3 s** (`ECART_FORTS`) ; un geste peut réunir plusieurs effets au même instant
  (secousse + zoom d'un cri).
- **Un éclair par seconde au plus** (WCAG 2.3.1 : jamais plus de trois par seconde).
- **Rien sur les sous-titres ni sur la webcam** : emplacements par mise en page (`effets.zones`) ; tant que
  l'accroche occupe le haut de l'image (3,3 premières s), mots et émojis descendent sous le jeu.
- **Lisible sans le son** : les effets sont visuels ; le son (lot « son ») ne fait que les souligner.
- Deux effets de temps qui se chevauchent : le premier posé reste, l'autre est `ignore: "conflit"` (affiché).

## Ligne de temps et rendu

Ralenti, accéléré, gel, carton de coupe et insert plein écran passent par UNE ligne de temps (`effets.Temps` :
segments à vitesse variable, pauses, passages coupés) traduite en `select` + `setpts` + `tpad` dans un seul graphe
ffmpeg : pas de morceau en plus, pas de second encodage. Les sous-titres suivent (`Temps.mots`), les miniatures
aussi (`effets.instant_short`). Le dossier de travail est celui du short (`w/r-<short>`) : deux workers peuvent
monter deux shorts en même temps sans rien partager.

Mesure (`python -m scripts.essai_effets mesure --tours 2`, machine de dev 4 vCPU, short de 30 s, mort lue à
l'écran, webcam + jeu ; secondes d'horloge de `pipeline.render_short`, meilleur de 2 tours) :

| Montage | Secondes | Rapport | Durée du short |
| --- | --- | --- | --- |
| d'avant (sans recette) | 30,7 | ×1,00 | 35,4 s |
| Sobre | 31,0 | ×1,01 | 35,4 s |
| Dynamique (défaut) | 28,0 | ×0,91 | 26,8 s (passage creux accéléré, pas de moment rejoué) |
| Déjanté | 30,1 | ×0,98 | 30,0 s |

## « Ta bibliothèque » (inserts du streamer)

- Page `/app/bibliotheque`, liée depuis le panneau « Montage » et les réglages. Import : image (PNG, JPEG, WebP),
  GIF, vidéo (MP4, MOV, WebM) et son (MP3, WAV, OGG, M4A) ; **type lu dans le contenu** (signature, puis décodage
  réel : Pillow pour les images, le décodeur vidéo pour le reste), jamais dans l'extension ; image fixe réécrite
  (métadonnées perdues) ; vidéo, GIF et son de 10 s au plus ; 8 Mo (image, GIF), 25 Mo (vidéo), 5 Mo (son) ;
  40 médias et 250 Mo par espace.
- **Case obligatoire à chaque import** (texte et preuve : « Garde-fous » ci-dessous), et une phrase claire sur la
  page : VoilaClip ne fournit pas d'extraits d'émissions, de films ou de dessins animés.
- Rangés dans `comptes/<compte>/bibliotheque/` par la porte de la bibliothèque (ci-dessous), chemin **relatif** au
  dossier des données en base (`MediaPerso.path`), écrits d'un coup ; servis par `/app/bibliotheque/<id>/fichier` au
  seul espace ; jamais partagés, proposés, analysés ni étiquetés.
- Supprimer un média efface le fichier et la ligne ; les recettes qui le posaient le perdent au prochain montage
  (`effets.preparer`), la page du short le dit (« média supprimé »).
- `INSERTS_PERSO=0` ferme l'import et les inserts sans rien casser (les shorts gardent leurs autres effets).

### Garde-fous de la bibliothèque ouverte (fusion du 16/11, décision du fondateur : « Ouvre »)

Livrés avec l'ouverture ; les textes juridiques sont des **projets à montrer à l'avocat** (statut d'hébergeur,
clause de garantie : `voilaclip-dev/notes/effets-memes.md`, § 1.6). Tests : `tests/test_creatif_garde_fous.py`.

- **Garantie à chaque import**, contrôlée par le serveur (`bibliotheque.importer` : seule la valeur `True` passe ;
  la route exige `garantie=oui`) : « Ce média est à moi, ou j'ai le droit de l'utiliser dans mes vidéos. Pas d'extrait
  de film, d'émission, de musique ni de mème dont je n'ai pas les droits. » Gardés avec le média (la preuve) :
  `garantie_at`, `garantie_par`, `garantie_version` (`bibliotheque.GARANTIE_VERSION`, à changer avec le texte),
  `garantie_lang`, `garantie_texte` (le texte lu, dans sa langue).
- **Clause des conditions** : article « 5 bis. Médias que tu importes » de `comptes/conditions.html` (page en
  français), textes `site.conditions.medias.*` dans les six langues, repris dans la langue de la personne par
  « Signaler un contenu » et par « Ta bibliothèque » (bloc « Ce que tu acceptes en important »).
- **Signalement** : page publique `/signaler-un-contenu` (six langues : `signalements.CHEMINS`, lien dans le pied de
  page), formulaire seulement, protections du formulaire de contact (champ piège, délai de 3 s, 5 envois par adresse
  et par 10 minutes, règle « signalement » de `web/limite.py`). Gardé dans `signalements_contenu` (un robot avec son
  motif), effacé à trois ans (tâche `purge`), jamais transmis ni envoyé par e-mail : il attend dans
  `/admin/signalements` (adresse e-mail de la personne montrée à la demande seulement).
- **Retrait** (`bibliotheque.retirer`, `/admin/espaces/<espace>/bibliotheque`) : fichier supprimé, média ôté des
  recettes ; shorts prêts, en échec, validés ou en file remontés sans lui ; programmés chez nous seulement : leurs
  publications annulées (« Annulée : média retiré par VoilaClip. ») et remontés ; programmés chez le réseau, publiés,
  refusés, ou dont la vidéo d'origine est purgée : marqués « à remonter » (`retraits[].a_remonter`) — ils ne partent
  sur aucun réseau tant qu'ils ne sont pas remontés (`services.request_publication`). Un montage en cours qui posait
  le média repart (`jobs.Later`) au lieu de remplacer le short. Trace : la ligne du média reste (`retire_at`,
  `retire_par`, `retire_raison`, `retire_note`, `signalement_id`) ; le streamer la voit dans « Médias retirés par
  VoilaClip », avec la date et le motif, et la page du short le dit.
- **Fermeture** de la bibliothèque d'un espace (`bibliotheque.fermer` / `rouvrir`, `Account.settings
  ["bibliotheque_fermee"]`) : plus d'import, plus d'insert monté ; le streamer voit la date et le motif.
- **Ni promotion ni partage** : un média n'est lu que par son espace (`/app/bibliotheque/<id>/fichier`, 404 ailleurs ;
  `bibliotheque.media_de`), jamais listé ailleurs, aucune galerie publique.

#### Retrait pendant un montage (relecture de la fusion, 16/11)

Un retrait peut tomber à tout instant d'un montage, et un montage peut être arrêté et repris à tout instant (arrêt
propre des workers). Règles tenues (tests : `tests/test_fusion_creatif_relecture.py` ; essai réel à deux processus :
`python -m scripts.essai_fusion retrait`) :

- `bibliotheque.retirer` verrouille la ligne du média (deux retraits simultanés n'en font qu'un) et les shorts de
  l'espace, dans l'ordre de leur identifiant ; un short EN montage est marqué « à remonter » et garde une tâche (celle
  en cours ou rendue à la file, sinon une neuve).
- `pipeline.render_short` contrôle les médias qu'il a posés DANS la transaction qui écrit le short (short verrouillé) :
  média retiré, supprimé, bibliothèque fermée, ou retrait noté pendant le montage → le short ne remplace pas l'ancien,
  la tâche repart (`jobs.Later`). Au moment de dire le short « prêt » (après la rédaction des posts, jusqu'à une
  minute), un short « à remonter » ne se dit pas prêt : la tâche repart et le remonte sans le média.
- `pipeline.publish` refuse un short « à remonter » (une tâche de publication déjà en file ou rejouée), comme
  `services.request_publication`.
- Le montage ne demande que les fichiers des médias que la recette pose (`bibliotheque.fichiers(seulement=…)`) :
  avec le stockage objet, rien d'autre n'est rapatrié.

### La porte des fichiers de la bibliothèque

Trois fonctions de `voilaclip/bibliotheque.py`, et elles seules, touchent aux fichiers : `chemin_local(compte,
chemin)` (lire), `ecrire(compte, nom, octets)` (écrire, rend le chemin relatif), `effacer(compte, chemin)`
(supprimer). Pour le stockage objet : `chemin_local` rend `storage.local(...)`, `ecrire` appelle
`storage.publier(...)` après l'écriture, `effacer` appelle `storage.supprimer(...)` (test :
`test_la_porte_des_fichiers_de_la_bibliotheque`).

## La page du short et les réglages

- Panneau « Montage » (`templates/creatif/_montage.html`) : style (« style de l'espace » ou l'un des trois), bouton
  « Remonter », les effets posés (instant dans le short, nom, détail, automatique ou ajouté, non monté et pourquoi,
  « Retirer »), « Ajouter un effet » (effet + repère + mot, carton ou émoji), « Poser un insert de ta bibliothèque »
  (média, plein écran / incrustation / son seul, repère, coin, durée), état pendant le remontage. Tout part vers
  `POST /app/shorts/<id>/montage` ; seul « Remonter » lance un montage. Un short programmé ou publié ne change plus.
- Réglages : « Style de montage » (`POST /app/reglages/montage`), le style des prochains shorts.
- Aucun script en ligne : `static/js/montage.js` n'affiche que les champs utiles à l'effet choisi (le formulaire
  marche sans).

## Le son (lot « son »)

Code : `voilaclip/media/sfx.py` (effets sonores, dosage), `voilaclip/media/musique.py` (boucles, ambiance,
décision, mélange, sources), `voilaclip/media/synthe.py` (atelier de synthèse), branché dans `pipeline.render_short`
(par ajout). **Registre des licences : `docs/SONS.md`** — tout est calculé dans ce dépôt, aucun son de tiers.

### Effets sonores

Chaque effet monté reçoit son son (`sfx.poser_sons`, juste après `effets.preparer`) : souffle sur un carton, impact
sur un zoom d'appui ou une secousse, montée pendant les 2 s avant le pic (elle finit AU pic), chute (trombone
calculé) sur le gel d'une mort, arrêt net sur un autre gel, ralenti à l'entrée du ralenti, tintement sur le trophée
d'une victoire, avance sur un passage accéléré ; en « Déjanté », étincelle sur l'éclair et « pops » sur les mots,
émojis, cercles et flèches. « Sobre » : aucun son. Jamais deux sons forts qui sonnent ensemble. Volumes 0,4 à 0,6
d'un son à -18 LUFS : sous la voix (mise à -14 LUFS). Un limiteur à -2,5 dBFS suit le mélange, seulement quand des
sons de la recette sont mêlés : sans eux, le graphe est celui du lot « effets » à l'identique (testé). Les sons du
montage d'origine (souffle de la première image, cartons et booms d'une compilation, souffle du moment rejoué)
restent ce qu'ils étaient.

### Musique de fond

- **Six ambiances** composées ici (drôle, épique, tension, détente, victoire, échec ; 24 à 33 s), qui bouclent sans
  clic (rendu circulaire). Choix automatique (`musique.ambiance`) : mort, défaite, raté → échec ; victoire, record,
  kill → victoire ; rire → drôle ; colère, épique → épique ; peur, surprise, cri → tension ; pic net sans nature →
  épique ; sinon détente.
- **Réglage de l'espace** (`Account.settings["musique_fond"]`, page Réglages, bloc « Son des shorts ») : « jamais »,
  **« proposée » (défaut)** — le short est monté sans ; sa page dit « Une musique « Échec » irait bien à ce moment »
  et un bouton la pose (le short se remonte) : c'est le semi-automatique —, « automatique ». Effets sonores : actifs
  par défaut (`effets_sonores`).
- **Sur le short** (panneau « Montage », bloc « Son ») : ambiance (« selon ton espace », « aucune » ou l'une des six,
  celle trouvée marquée), volume (bas, moyen, haut : -29, -25, -21 LUFS hors parole), effets sonores oui / non ;
  « Enregistrer et remonter ». Le choix du short l'emporte sur l'espace.
- **Le live a déjà de la musique** (`musique.fond_present`, mesuré sur le son de la source ENTRE les mots) : trames de
  100 ms au-dessus de -45 dBFS qui portent au moins deux pics tonals qui durent (10 dB au-dessus de la médiane du
  spectre, 6 dB au-dessus de leurs flancs à ±30 Hz, retrouvés dans la trame suivante) ; présent si la moitié des
  trames hors parole le sont, sur 2 s au moins. Alors la musique n'est jamais posée d'office (elle reste proposée ;
  un choix explicite du streamer l'emporte).
- **Mélange** (`musique.poser`, après la mise bout à bout ; l'image est copiée, pas réencodée) : la boucle répétée sur
  la durée du short, fondue au début (0,8 s) et à la fin (1,5 s), coupée net pendant un gel d'image (reprise en
  0,25 s), **baissée sous la voix** par un compresseur piloté par la bande de la parole du short (150 Hz – 4 kHz,
  seuil -40 dBFS, ratio 8, 60 ms d'avance), limiteur à -2,5 dBFS. Une erreur laisse le short sans musique, jamais
  perdu.
- **Sources** : `BibliothequeEmbarquee` (les six boucles) et `CataloguePartenaire`, emplacement vide (aucun appel
  réseau, aucune clé ; le choix du partenaire appartient au fondateur, voir `docs/SONS.md`).

### Mesures

`python -m scripts.essai_son ecoute` (spectre et enveloppe de chaque son et boucle, raccords) et
`python -m scripts.essai_son mesure` (trois shorts de démonstration fabriqués ici + un live qui a déjà sa musique ;
vrai `pipeline.render_short`, espace en « automatique », style dynamique, mort au pic ; voix calculée par formants,
jeu = explosions, tirs et moteur calculés). Sonie intégrée et crête vraie par ffmpeg (EBU R128) ; écart voix /
musique = son du short sans musique moins la musique baissée seule (seconde sortie du même graphe), là où l'on
parle, par fenêtres de 100 ms (K-pondérées). Machine de dev partagée ; meilleur de 2 montages.

| Short (30 s) | Avant : LUFS / dBTP | Après : LUFS / dBTP | Écrêtés | Musique | Écart parole : médiane / pire 5 % / minimum |
| --- | --- | --- | --- | --- | --- |
| voix seule | -14,1 / -4,3 | -14,4 / -3,1 | 0 | échec, auto | 36,0 / 26,0 / 16,7 dB |
| voix + jeu fort | -14,2 / -0,4 | -14,3 / -1,8 | 0 | échec, auto | 36,5 / 26,2 / 16,7 dB (son du short = voix + jeu) |
| sans voix | -16,6 / -1,2 | -18,1 / -0,4 | 0 | échec, auto | — (musique hors parole -34,9 LUFS) |
| live avec musique | -14,3 / -2,7 | -14,3 / -2,1 | 0 | **non posée** (« fond_present », 99 % des trames) | — |

- Effets sonores posés (dynamique, mort) : impact, montée, chute (gel), impact.
- La sonie intégrée du short « sans voix » BAISSE de 1,5 LU : la norme ignore les passages 10 LU sous la moyenne ;
  la musique remplit les silences entre les explosions, qui comptent alors. Rien n'est plus fort.
- Crête : ce tableau est mesuré avec le limiteur à -1,5 dBFS ; l'encodage AAC remontait la crête vraie à -0,4 dBTP
  (« sans voix »). Limiteur passé à -2,5 dBFS ; contrôle (`python -m scripts.essai_son_crete`, musique au volume
  HAUT) : -4,5 / -2,5 / -1,3 dBTP, 0 échantillon écrêté.
- Coût : l'étape musique seule prend 1,5 à 1,8 s par short (mélange, image copiée), plus 1 à 6,5 s la toute première
  fois qu'une ambiance sert (composition, puis gardée dans DATA_DIR). Montages complets, meilleur de 2 : voix seule
  42,3 → 48,9 s, voix + jeu 42,2 → 45,1 s, sans voix 41,4 → 43,3 s ; l'écart d'un tour à l'autre du même montage va
  jusqu'à 25 s sur cette machine partagée : seul le temps de l'étape musique est fiable.

## Ce qui reste à décider (voir le compte rendu du lot)

- Avis d'avocat : l'import est OUVERT (décision du fondateur, 16/11) avec ses garde-fous ; l'avis reste demandé sur
  les textes (garantie, article 5 bis des conditions, page « Signaler un contenu »), qui sont des projets.
- Une page « Licences » dans l'application (notice Noto Emoji) : pas faite.
- Son : un partenaire de musique sous licence (Epidemic Sound en premier selon la note de recherche) ; la mention
  TikTok « Music Usage Confirmation » à l'écran de publication (note, § 7.6) ; prévenir le streamer qu'un short de plus
  d'une minute avec une musique revendiquée est bloqué sur YouTube (§ 7.5).

## Relecture du 16/11 (lots « effets » et « son »)

Refait sur la machine de dev (sorties réelles dans `voilaclip-dev/notes/avancement-creatif.md`) :

- **Non-régression** : un short monté SANS recette donne la même empreinte décodée (`framemd5` des images et du
  son, `python -m scripts.essai_casse avant`) sur main 4e06752 et sur cette branche : `e2270e34cc8b96c3`, 2721 trames.
- **Temps de rendu** (`essai_effets mesure --tours 2`, machine partagée, meilleur de 2) : d'avant 38,7 s ; sobre 34,8 ;
  dynamique 27,2 (short de 26,8 s) ; déjanté 28,9 (short de 30,0 s). Les deux tours varient de 6 à 15 s : seul
  l'ordre de grandeur compte, aucun style ne double le temps.
- **Son** (`essai_son mesure --tours 1`, limiteur à -2,5 dB) : voix seule -14,4 LUFS / -3,1 dBTP ; voix + jeu fort
  -14,3 / -2,4 ; sans voix -18,4 / -2,0 ; 0 échantillon écrêté ; écart voix / musique pendant la parole (fenêtres de
  100 ms) médiane 36 dB, pire 5 % 26 dB, minimum 16,7 dB ; fenêtres de 400 ms : pire 5 % 11,5 dB (voix seule) ;
  live déjà en musique : non posée (`fond_present`, part 0,99).
- **Cas limites** (`essai_casse limites`, vrai `render_short`) : short de 6 s, de 90 s (déjanté : passage creux coupé
  derrière un carton, short de 83,9 s), sans son, sans webcam, sans pic net (reste sobre), compilation : tous montés.

Corrigé pendant la relecture (tests dans `tests/test_creatif_relecture.py`, chacun en échec avant) :

- une recette abîmée ou d'une ancienne forme (types faux) faisait une erreur 500 sur la page du short et cassait le
  montage : `effets.lire` la remet en forme ;
- l'import lisait tout le corps avant de contrôler la taille : la taille annoncée est lue d'abord (25 Mo + 1 Mo au
  plus, envoi sans taille refusé), le décodage se fait hors de la boucle du serveur ;
- un rendu à effets qui échoue (graphe refusé, média illisible) faisait échouer le short : le morceau repart en
  montage d'origine (`effets.monter_morceau`), ses effets sont dits « non montés : son rendu a échoué » ;
- un ffmpeg qui échouait pendant la mise bout à bout écrasait l'ancien fichier du short : le short est monté dans son
  dossier de travail puis mis à sa place d'un coup ;
- un short court dont la mort est lue à l'écran juste après sa fin perdait son gel : le gel se pose au pic.

Vu sur les planches et NON corrigé (à trancher) : le bandeau « RALENTI » du moment rejoué (montage d'avant, gardé à
l'identique) se pose sur les yeux du streamer en mise en page « webcam + jeu » ; les mots d'appui et émojis ont une
place fixe par mise en page et peuvent recouvrir un texte du jeu (« ÉLIMINÉ », « VICTOIRE »).
