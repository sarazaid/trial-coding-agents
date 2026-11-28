# Sons et musiques de VoilaClip : registre des licences

Lot « son » (novembre 2026). **Tout ce que VoilaClip fait entendre de lui-même est calculé dans ce dépôt** :
aucun enregistrement, aucun échantillon, aucune banque de sons, aucune boucle achetée, aucune musique générée par un
service d'IA, aucun fichier CC0 téléchargé. Il n'y a donc aucun droit de tiers à vérifier et aucune société d'auteurs
à déclarer pour ces sons. Les fichiers WAV sont fabriqués au premier usage dans le dossier des données (ils ne sont
pas dans le dépôt) ; un test (`tests/test_creatif_son.py`) vérifie qu'aucun fichier audio n'entre dans le paquet
`voilaclip/`.

Ce que la recherche sur les droits (`voilaclip-dev/notes/musique-droits.md`, § 7) permettait en plus — des sons CC0
consignés (Kenney, Freesound CC0 choisis à la main) — n'a pas été nécessaire. Si un jour un fichier de tiers entre
dans le produit, il lui faut une ligne ici avec : nom du fichier, empreinte SHA-256, adresse de la page d'origine,
auteur, licence, date du téléchargement, copie de la page de licence, nom de qui a vérifié (§ 4.5 de la note). Un
fichier sans ligne n'entre pas.

Les mêmes lignes sont dans le code : `voilaclip.media.sfx.REGISTRE` et `voilaclip.media.musique.REGISTRE` (le test
vérifie que chaque son et chaque boucle y figure avec fichier, auteur, source et licence, et qu'il est cité ici).

## Effets sonores (`voilaclip/media/sfx.py`, outils de `voilaclip/media/synthe.py`)

Auteur : VoilaClip (calcul, aucun enregistrement). Source : ce dépôt. Licence : propriété de VoilaClip, aucun droit
de tiers. Date : 15/11/2026. Fichier : `DATA_DIR/sfx/<nom>.wav` pour les quatre sons d'origine (inchangés), et
`DATA_DIR/sfx/<nom>-v1.wav` pour ceux du lot « son ».

| Son | Ce que c'est | Posé sur | Volume sous la voix |
| --- | --- | --- | --- |
| `whoosh` | souffle (son d'origine, inchangé) | première image, cartons de compilation, moment rejoué (montage d'origine) | 0,3-0,8 (montage d'origine) |
| `boom` | coup grave (son d'origine, inchangé) | morts d'une compilation (montage d'origine) | 0,9 (montage d'origine) |
| `ding` | cloche (son d'origine, inchangé) | réussite d'une compilation (montage d'origine) | 0,7 (montage d'origine) |
| `tick` | tic bref (son d'origine, inchangé) | rien d'automatique | 0,35 |
| `souffle` | bruit dont la bande monte (500 Hz → 3 kHz) puis retombe | carton de temps maison | 0,5 |
| `impact` | corps grave, « pan » dans le médium, claque de bruit, éclat | zoom d'appui, secousse | 0,6 |
| `montee` | souffle et son qui montent pendant 2 s, coupés net au pic | zoom lent qui monte avant le pic | 0,45 |
| `tintement` | trois notes de cloche qui montent (mi, sol dièse, si) | émoji trophée d'une victoire | 0,5 |
| `chute` | trombone calculé qui descend d'un demi-ton (sol, fa dièse, fa, mi vibré) | gel d'image d'une mort | 0,55 |
| `ralenti` | « vwoum » qui descend (300 → 70 Hz) sous un souffle qui s'assombrit | entrée dans le ralenti | 0,5 |
| `gel` | déclic, puis un son qui freine (440 → 40 Hz) | gel d'image qui n'est pas une mort | 0,55 |
| `eclair` | étincelle brève qui descend (2,4 kHz → 300 Hz) | éclair (style « Déjanté ») | 0,4 |
| `pop` | bulle ronde (350 → 900 Hz) | mot, émoji, cercle, flèche (style « Déjanté ») | 0,45 |
| `avance` | trois petits glissements qui montent | passage accéléré | 0,4 |

« Sobre » : aucun son ajouté. « Dynamique » : les gestes forts (montée, chute ou arrêt net, ralenti, tintement,
impact, souffle, avance). « Déjanté » : en plus, l'étincelle de l'éclair et les « pops ». Sons « de mèmes » connus
(vine boom, bruh, sad trombone enregistré…) : jamais copiés ; `chute` est un trombone **joué par notre calcul**, un
son du même genre (note de recherche, § 6.2).

**Dosage** (`sfx.poser_sons`) : jamais deux sons forts qui sonnent ensemble (leur partie audible, 70 % de leur
durée, ne se chevauche pas) ni à moins de 0,6 s ; le plus important reste (chute, ralenti, tintement, arrêt net,
impact…) ; un son léger ne se pose que si rien ne commence à 0,3 s et qu'aucun son fort ne sonne ; la montée ne se
pose que si rien ne sonne pendant qu'elle monte. Chaque son est fabriqué à la même sonie (-18 LUFS en mono, crête
0,9), puis mêlé à son volume ; un limiteur à -2,5 dBFS suit le mélange (jamais d'écrêtage).

## Boucles de musique de fond (`voilaclip/media/musique.py`)

Auteur : VoilaClip (composition et calcul ici : partition écrite dans le code, instruments et batterie calculés,
aucun échantillon). Source : ce dépôt. Licence : propriété de VoilaClip ; aucun droit de tiers ; aucune société
d'auteurs. Date : 15/11/2026. Fichier : `DATA_DIR/musique/<ambiance>-v1.wav` (fabriqué au premier usage).

| Ambiance | Tempo | Grille | Instruments | Durée |
| --- | --- | --- | --- | --- |
| `drole` | 116 | fa, ré mineur, si bémol, do… (16 mesures) | marimba (mélodie), basse pincée « poum-tchac », piano sur 2 et 4, grosse caisse, bord de caisse, charleston | 33,1 s |
| `epique` | 92 | ré mineur, si bémol, fa, do, sol mineur, la (12 mesures) | ostinato de cordes, basse, nappe de cordes, cuivre (mélodie), toms, caisse, roulement final | 31,3 s |
| `tension` | 100 | la mineur, si bémol, fa, mi (12 mesures) | basse martelée, nappe sombre, aigu tenu qui frotte, cloche, pulsation légère | 28,8 s |
| `detente` | 80, swing | fa maj7, mi m7, ré m7, do maj7 (8 mesures) | piano électrique, basse ronde, cloche douce, batterie légère (grosse caisse, bord, charleston) | 24,0 s |
| `victoire` | 126 | sol, ré, mi mineur, do (16 mesures) | accords plaqués, arpège, basse, mélodie lead, grosse caisse, clap, charleston | 30,5 s |
| `echec` | 76 | do mineur, la bémol, fa mineur, sol 7 (8 mesures) | tuba, orgue, clarinette chromatique qui descend, balai | 25,3 s |

Chaque boucle est rendue dans un tampon **circulaire** (les notes et la réverbération qui dépassent la fin retombent
au début) : elle est exactement périodique et tourne sans clic. Sonie -20 LUFS, crête ≤ 0,7 avant le mélange.

## L'interface pour un partenaire de musique sous licence

`musique.SourceMusique` : `disponible()`, `ambiances()`, `boucle(ambiance)`, `licence(ambiance)`. Deux sources :
`BibliothequeEmbarquee` (les six boucles ci-dessus, aucun réseau) et `CataloguePartenaire`, **emplacement vide** :
aucun appel réseau, aucune clé, `disponible()` rend faux et le montage retombe sur la bibliothèque embarquée. Le
choix du partenaire appartient au fondateur (questions préparées dans la note de recherche, § 7 « ENSUITE »). Pour le
brancher : chercher une piste par ambiance et durée, la télécharger seulement si le contrat permet le stockage et le
mixage chez nous, garder avec le short la référence de licence rendue par le partenaire (et inscrire la chaîne du
streamer sur sa liste blanche s'il en a une), déclarer chaque usage, ajouter une ligne à ce registre.
