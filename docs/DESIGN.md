# VoilaClip — design « RÉGIE »

**Parti pris.** Une régie vidéo et un banc de montage : fond sombre profond, filets fins, frises et formes d'onde.
UN accent, l'ambre : il marque ce qui attend la personne (le bouton principal, « à valider », l'élément actif).
Le rouge est réservé au voyant « en direct » et aux erreurs. Titres en grotesque serrée (Archivo, `font-stretch`
70-78 %), repères en chasse fixe, capitales espacées (Chivo Mono, classe `.k`). Thème sombre seulement, un seul
rayon (6 px), aucune ombre décorative, aucune image externe.

**Fichiers.** `static/css/voilaclip.css` (sommaire commenté : polices, jetons, base, composants, site, accueil,
coque, écrans) · `static/fonts/` (woff2 hébergés, licence OFL) · `static/js/` : `site.js` (menu, consentement,
partout), `ondes.js` (décors `svg[data-wave]`), `app.js` et `upload.js` (application) · gabarits `base.html`,
`app/_base.html`, `_macros.html`, `_icones.html`.

## Jetons (`:root`)

| Rôle | Variables |
| --- | --- |
| Fonds, du plus profond au plus proche | `--bg` `--bg2` `--s1` (panneaux) `--s2` (survol) `--s3` |
| Filets | `--line` `--line2` `--line3` |
| Textes : principal, secondaire, repères | `--tx` `--tx2` `--tx3` |
| Accent et encre posée dessus | `--amber` `--amber2` `--amber-a` (voile), `--ink` |
| Direct, erreur | `--live`, `--err` `--err-a` |
| Polices, rayon, gouttière | `--sans` `--mono` · `--r` · `--gut` (site) · `--side` `--insp` `--top` (application) |

## Composants (`{% import "_macros.html" as ui %}`)

| Composant | Macro | Balisage et classes |
| --- | --- | --- |
| Bouton | `ui.bouton("Texte", href="", genre="pri\|sec\|out\|danger", petit, bloc, picto="i-check")` | `<a\|button class="btn btn--pri">` + `btn--sm`, `btn--block` |
| Carte (panneau) | `{% call ui.carte("Titre", repere="Repère", note="", id="") %}…{% endcall %}` | `section.pan > .pan__h (p.k) + .pan__b` (+ `.pan__f`) |
| Badge d'état | `ui.etat(statut, objet="short"\|"source")`, `ui.badge("texte", "ok\|todo\|run\|err\|score")` | `span.st.st--ok` |
| Étiquettes de moment | `ui.etiquettes(m.labels)` | `ul.tg > li` |
| État vide | `ui.vide("Titre", "Phrase.", repere="")` ou `{% call ui.vide("Titre") %}…{% endcall %}` | `div.empty` |
| Champ | `ui.champ(nom, libellé, type="text"\|"textarea"…, valeur, id, aide, attrs={})`, `ui.liste(nom, libellé, options, choisi)`, `ui.case(nom, libellé, coche=)` | `div.fld > label + input.in \| textarea.ta \| select.sel` ; case : `label.net` ; côte à côte : `div.frow` |
| Tableau | `{% call ui.tableau(["Col. 1", "Col. 2"]) %}<tr><td>…</td></tr>{% endcall %}` | `div.tbl-wrap > table.tbl` ; nombre : `td.n` ; ligne vide : `td.vide` |
| Carte de short 9:16 | `<ul class="cards">{{ ui.carte_short(sh, m, numero) }}</ul>` | `li.sc > .sc__scr (img + span.osd.osd--tl\|tr\|bl\|br) + .sc__b` |
| Chiffre clé | `<div class="kpis">{{ ui.chiffre("1 240", "vues") }}</div>` | `div.kpi > b + span` (`kpi--a` : ambre) |
| Têtes de page | site : `ui.tete(repère, titre, chapô)` · application : `ui.entete(titre, chapô, fil=[(texte, href)])` | `header.pgh` · `div.ph` (`.crumb`, `h1`, `.ph__m`) |
| Pictogramme | `ui.icone("i-check")` (liste : `_icones.html`) | `<svg aria-hidden="true"><use href="#i-check"/></svg>` |
| Graphique en barres | `ui.barres(stats.bars(…), "id-du-titre", "phrase si vide")` | `svg.barchart` |

Sans macro : message `div.flash.flash--ok|--erreur` · progression `div.bar > i[style="width:40%"]` · onglets
`nav.tabs > a[aria-current]` · texte long `div.prose` · code à copier `p.token` · citation `p.said` · repère `p.k`
(`<b>` = clair, `.a` = ambre) · aide `p.hint` · lien `a.lnk` · grilles `div.cols2`, `div.cols3`, `div.stack`,
`div.row` · frise `section.fr` (voir `app/source.html`) · panneau de validation `form.pp` (voir `app/short.html`).

Partage (lot « partage », styles « 5.12 » et « 8.4 b ») : pouces `button.vote` (`aria-pressed`, `vote--non` pour le
pouce bas) · commentaires `ul.cm > li` (`span.av`, `p.cm__h`, `p.cm__t`) · adresse à copier `div.lk > input.in +
button[data-copier]` (`static/js/partage.js`) · choix de shorts `div.picks > label.pick` (case + `span.th` +
`span.pick__t`) · pied d'une carte de short `ui.carte_short(..., pied=partage_resume(sh, lang))` → `p.sc__av` ·
pictogrammes du lot `{{ partage_icone("haut" | "bas" | "bulle" | "copier") }}` · tableau qui devient des fiches sous
620 px `ui.tableau([...], classe="tbl--pg")` · page publique d'un lien `section.shp` (`.shp__in`, `.shp__v`, `.shp__t`,
`.shp__hook`, `.shp__d`, appel discret `aside.shp__cta`). Les avis, les commentaires et « Partager » d'un short
s'incluent par `{% include "app/_short_partage.html" %}` (variables `sh` et `user`).
Accès et compte (lot « comptes », styles « 5.10 » et « 8.5 b ») : coque des pages d'accès `comptes/_page.html`
(la page pose `acces_titre`, `acces_chapo`, `acces_atouts` et remplit le bloc `acces`) → tête basse `ui.tete(…,
classe="pgh--court")`, grille `div.acces` (colonne du formulaire `div.auth.stack` + repères `aside.acces__plus`),
séparateur `p.auth__alt.k`, bascule connexion/inscription `p.auth__sw`, leurre des robots `div.pot` · un seul
`btn--pri` (l'envoi du formulaire), les fournisseurs en `btn--sec`, nom en toutes lettres, sans logo · application :
bandeau `div.flash.flash--ok.bandeau` (texte + action, `comptes/_bandeau.html`), valeur `p.cpt__v`, champ + bouton
`form.cpt__f`, panneau `section.pan.pan--a` (à noter une fois) et `section.pan.pan--danger` (suppression).
Posts et score (lot « montage », styles « 8.4 c » et « 8.5 b ») : bloc repliable `details.why` (« Pourquoi ce
moment ? », gabarit `app/_pourquoi.html`, variables `lecture` et `pourquoi`) avec critères `dl.crit` · score en
clair d'une carte `ui.carte_short(..., lecture=scores.get(sh.id), pourquoi=…)` (le score brut ne s'affiche jamais) ·
panneau du post : onglets `nav.tabs.pp__tabs`, écarts `div.gaps`, variantes `label.opt.opt--v`, texte final
`details.pp__txt`, groupe `fieldset.pp__g`, oui / non `div.seg`, miniatures `div.ths.ths--g` + aperçu `div.fil`
(`static/js/post.js`) · première image `div.acc` · pourcentage `span.pct` · calendrier : plan `ul.pl`, cases en
pastilles `fieldset.togs > label.tog`, carte d'une série `section.pan.se`.
Textes prêts à copier (`static/js/copier.js`) : bouton `[data-copier-de="<id du champ>"]` (+ `data-copie-ok`), rappel
avant chaque copie `[data-regles="<id> [<id>…]"]` (chaque case nommée doit être cochée, elles se décochent après ;
onglet « Ambassadeur » : la case des règles, et au repos celle de la confirmation), page qui attend le worker
`[data-recharger="<s>"]` ; publication assistée d'un short : bloc `section.pp__as` (`app/_assiste.html`). Onglet
« Ambassadeur » (`templates/ambassadeur/`, feuille `static/css/ambassadeur.css`, chargée par ces seules pages) : rappel
des règles `section.pan.pan--a.amb-rappel[data-rappel]`, messages `div.cols3.amb-lot > article.pan.amb-msg`, tableau
en fiches sous 620 px `ui.tableau(…, classe="tbl--amb")` (libellé lu dans `data-col`), pictogramme `n-amb`.
Page « comparatif » (`public/comparatif.html`, feuille `static/css/comparatif.css`, chargée par cette seule page) :
tableau des deux voies `div.cmp > table.cmp__t` (questions en `th[scope=row]`, colonne VoilaClip `.cmp__vc`), qui devient
une fiche par question sous 720 px (libellé de colonne lu dans `data-col`) ; mention de marque `p.cmp__note`.
Site public, en plus : atout cliquable vers une autre page d'offre `a.feat.feat--lien` (dans `div.feats`) · lien sous
une section `p.sec__plus` · boutons sous la tête de page `div.pgh__cta` · langues au pied de page `nav.foot__lg` ·
accueil : conducteur des posts `div.post` (`ul.post__list` + tableau `div.cdr > .cdr__r`), publication et mesure
`div.pub` (deux `div.pan` d'exemple, `div.ms`, `div.heat`, `div.bars`, `div.ab`, atouts `div.pub__f`).

## Écrire une page

**Publique** : `{% extends "base.html" %}`, blocs `title`, `og_type`, `head` (balises en plus), `content`, `scripts`.
Une page d'offre ne demande aucun gabarit : une `Fiche` dans `voilaclip/web/site.py` et ses textes dans les
dictionnaires (gabarit commun `public/offre.html`, fin commune `public/_suite.html` : questions, « À voir aussi »,
appel à l'action) ; voir `docs/CONVENTIONS.md`, « Pages du site public ». Un bouton d'essai porte
`data-track="clic_cta" data-offre="essai" data-emplacement="…"` et mène à `{{ L.url_essai }}`.

```jinja
{% extends "base.html" %}{% import "_macros.html" as ui %}
{% block content %}
{{ ui.tete("Repère", "Titre de la page", "Chapô d'une ou deux phrases.") }}
<section class="sec"><div class="w">
  <div class="sh"><p class="k sh__tag"><b>01</b><span>Repère</span><i></i></p><h2>Titre</h2><p class="sh__lede">…</p></div>
  <div class="sec__body">…</div>
</div></section>   {# une section sur deux : class="sec sec--alt" #}
{% endblock %}
```

**Accès** (connexion, inscription, lien reçu par e-mail) : `{% extends "comptes/_page.html" %}`, puis
`{% set acces_titre = t("…") %}` (et `acces_chapo`, `acces_atouts`) avant le bloc `acces` ; voir `public/connexion.html`.

**Application** : `{% extends "app/_base.html" %}` avec `user` dans le contexte ; blocs `title`, `content`
(dans `<main class="main">`, enfants espacés de 16 px), `aside` (panneau de droite : `<aside class="aside">`),
`main_class` (`main--etroit`), `scripts`. La rubrique active du menu suit le chemin (`/app/equipe` → « Équipe »,
`/admin…` → « Administration ») ; pour l'imposer : `{% set rubrique = "liens" %}` avant le bloc. Une rubrique
nouvelle s'ajoute dans la liste `menu` de `app/_base.html`.

```jinja
{% extends "app/_base.html" %}{% import "_macros.html" as ui %}
{% block title %}Équipe — {{ brand() }}{% endblock %}
{% block content %}
{{ ui.entete("Équipe", "Qui peut valider et publier dans cet espace.") }}
{% call ui.carte(repere="Inviter") %}<form method="post" class="frow">{{ ui.champ("email", "Adresse", type="email") }}
  <div>{{ ui.bouton("Inviter", genre="pri") }}</div></form>{% endcall %}
{% if not membres %}{{ ui.vide("Personne d'autre pour l'instant.", repere="Membres") }}{% endif %}
{% endblock %}
```

## Les dix règles

1. Étendre `base.html` (public) ou `app/_base.html` (connecté) ; ne jamais copier un en-tête ou un pied de page.
2. Aucun `<script>` ni `<style>` en ligne, aucun `onclick` : la politique de sécurité du contenu les bloque. Un
   script va dans `static/js/` (`<script src="/static/js/x.js">` dans le bloc `scripts`), un style dans `voilaclip.css`.
3. Aucune ressource tierce (police, image, script, vignette d'un autre site) : tout est servi par nous.
4. L'attribut `style` ne sert qu'aux valeurs calculées (position, largeur en %) ; jamais aux couleurs ni aux marges.
5. Couleurs par les jetons seulement ; pas de nouvelle teinte. Un seul `btn--pri` par écran.
6. JSON-LD par `{{ donnees | jsonld }}`, jamais `| safe` ; un titre saisi par quelqu'un ne passe jamais par `| safe`.
7. Composer avec les macros et les classes ci-dessus avant d'écrire du CSS ; un composant nouveau s'ajoute à la
   section 4 ou 8 de `voilaclip.css`, avec son commentaire, et à ce document.
8. Tout texte long ou saisi doit pouvoir se couper (`overflow-wrap:anywhere` est posé sur les messages, cellules
   et titres) ; un tableau vit dans `.tbl-wrap`. Vérifier à 390 px : aucun défilement horizontal de la page.
9. Chaque liste a son état vide (`ui.vide`) ; chaque état a son badge (`ui.etat`) ; les libellés d'état passent par
   le filtre `statut`.
10. Garder les crochets du JavaScript (`#drop`, `#file`, `#game`, `#up`, `#import`, `[data-source]` + `data-etat`,
    `[data-status]`, `[data-progress]`, `[data-short-pending]`, `[data-title]`, `[data-nudge]`, `[data-menu]`,
    `#cookie`) et incrémenter `?v=` d'un fichier statique modifié. Aucun logo de plateforme : les noms en toutes lettres.

## Administration (`/admin`)

Les écrans d'administration étendent `admin/_base.html` (coque de l'application, sous-menu `nav.tabs`, filtres
`form.adm-f`) et se composent avec `{% import "admin/_graphiques.html" as g with context %}`. Leurs styles sont
dans `static/css/admin.css`, chargée par ces seules pages (mêmes jetons, aucune teinte nouvelle) ; leur script
est `static/js/admin.js` (filtres, annotation).

| Composant | Macro | Balisage |
| --- | --- | --- |
| Bloc | `{% call g.bloc("Titre", repere="", note="n = 12", aide=définition) %}…{% endcall %}` | `section.pan.adm-b` |
| Définition d'un clic | `g.definition(texte, titre="")` | `details.adm-def` |
| Chiffre et effectif | `g.chiffre(valeur, libellé, note=, aide=, accent=, texte=)`, `g.chiffre_taux(taux, libellé)` | `div.kpis.adm-k > .kpi` (`kpi--txt` : la valeur est une phrase ; `adm-k--4` : quatre par rangée) |
| Barres | `g.barres(lignes, maximum=, series=(nom 1, nom 2))` | `ul.gb > li.gb__r` (SVG par ligne) |
| Barres empilées à 100 % | `g.empilees(lignes)` | `ul.ge` |
| Courbes | `g.courbe(admin_outils.courbe(séries), x_gauche=, x_droite=, x_titre=, pourcent=)` | `div.gc` |
| Matrice | `g.matrice({"lignes", "colonnes", "notes", "cellules"})` | `div.gm` |
| Tableau et CSV | `g.tableau(admin_outils.Tableau(…), replie=, sans_titre=, fiches=, serre=)` | `div.adm-tb > .tbl-wrap` (`tbl--fiches` : une fiche par ligne sous 620 px ; `tbl--serre` : colonnes au plus juste) |

Règles des graphiques : SVG rendu par le serveur, sans `viewBox` (positions en %, traits et textes en pixels :
rien ne rapetisse sur un téléphone) ; un seul axe ; une légende dès deux séries ; le texte dans les couleurs de
texte, jamais dans celles des séries ; un tableau de valeurs replié sous chaque graphique. Teintes des séries :
ambre (ce qu'on regarde), clair, gris, gris sombre, rouge pour l'échec seulement ; les HACHURES veulent
toujours dire « non mesuré ». Une courbe se reconnaît aussi à son tiret (plein, tirets, pointillés). Une valeur
None s'écrit « non mesuré », un taux sous le seuil « pas assez d'étiquettes (n = …) » : jamais zéro.

Tableaux : une liste large qu'on lit ligne à ligne prend `fiches=True` (sur un téléphone, chaque ligne devient
une fiche, chaque valeur sous le nom de sa colonne). Quand l'écran regroupe des valeurs dans une cellule (une
note sous la valeur : `C(valeur, note=…)`), le CSV garde une valeur par colonne : `Tableau(…, export=Tableau(…))`.
`C(texte, ecran=…)` montre un texte coupé à l'écran et l'exporte en entier. Rien de ce qu'a saisi un visiteur
(demandes de contact) n'est rendu comme un lien.

## Le film de l'accueil

Vingt-deux secondes d'animation muette qui reprennent le haut de l'accueil. Le film est **codé**, puis capturé image par image.

- **Scène** : `scripts/film/scene.html` (`?format=16x9|9x16&lang=fr|en`), mise en page dans `scene.css`, déroulé dans `scene.js` :
  chaque mouvement est une animation déclarée par ses instants (constantes en tête de fichier), sans minuteur.
- **Refaire le film** (machine de développement : Chromium et ffmpeg) : `vc py -m scripts.film.capturer --controle` — les
  quatre rendus dans `static/film/` (`voilaclip-16x9-<langue>.mp4|.webm|.jpg` pour le site, moins de 1,5 Mo ;
  `voilaclip-9x16-<langue>.mp4|.jpg` en 1080 × 1920 pour les réseaux), puis les planches de contrôle dans `.cache/film/planches/`.
- **Régler sans tout refaire** : `--planche 12` (images de la scène, sans encodage), `--instants 7.4,10.9`, `--formats 16x9`.
- **Textes du film** : `scripts/film/textes.js`. Textes du bloc de la page : `site.film.*` dans `locales/<langue>.film.json`.
- **Une autre langue** : ajouter son bloc à `textes.js`, lancer `--langues <code>`, puis ajouter le code à `film_langues`
  dans `public/_film.html` (les langues sans rendu reçoivent l'anglais) et aux `LANGUES` de `capturer.py`.
- **Dans une page** : `{% include "public/_film.html" %}` (lecture à l'écran seulement : `static/js/film.js`). Après un
  nouveau rendu, incrémenter `film_v` dans le partiel. Le bloc seul, hors production : `/dev/film?langue=en`.
