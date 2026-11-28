# VoilaClip — conventions de code

Les lots se développent en parallèle : chaque chose a une place, pour que deux lots ne
modifient pas le même fichier, et les mécanismes communs ont une interface stable.

## Où ranger quoi

| Quoi | Où | Règle |
| --- | --- | --- |
| Un modèle | `voilaclip/models_<lot>.py` (`equipe`, `partage`, `posts`, `mesure`, `admin`, `croissance`, `courriel`, `blog`, `ambassadeur`) | Importé à la fin de `voilaclip/models.py` : `create_all` le voit. `from voilaclip.db import Base` et `from voilaclip.models import TZDateTime, new_id, now`. Chaque ligne métier porte `account_id`. |
| Une colonne d'une table existante | `voilaclip/models.py`, par ajout | Évolutions additives seulement (`db.ensure_columns`) : la colonne accepte NULL, ou a un défaut Python. |
| Une reprise de données | `@db.backfill` dans `models_<lot>.py` | Relancée à chaque démarrage (site et worker), sous le même verrou que la création des tables : idempotente, et gratuite quand il ne reste rien à faire. |
| Une route | `voilaclip/web/<lot>.py` (`inscription`, `equipe`, `partage`, `posts`, `admin`, `createur`) | `router = APIRouter()` sans préfixe (les chemins s'écrivent en entier), déjà inclus dans `voilaclip/web/app.py`, dans cet ordre : le créateur en dernier. Un appel machine (webhook…) vit sous un préfixe de `ORIGIN_EXEMPT`. |
| Un gabarit | `voilaclip/web/templates/<lot>/…html` | Hérite de `base.html` ; un partiel commence par `_`. Une page se rend par `render(request, …)` : la variable `lang` vient avec la requête. |
| Un texte | `voilaclip/web/locales/<langue>.<lot>.json` | Voir « Textes ». `<langue>.json` reste le fichier commun (`commun.*`). Une clé n'existe que dans un fichier par langue. |
| Un test | `tests/test_<lot>.py` | Fixtures `env` et `client`, fonction `login` de `tests/conftest.py` ; aucun appel réseau. |
| Un réglage | `voilaclip/config.py` et `.env.example`, par ajout | Jamais de secret par défaut. |

## Textes

Six langues : `LANGS = ("fr", "en", "es", "de", "it", "pt")`. Le français est la langue par
défaut. L'application connectée se choisit dans les six (menu `_langue_app.html`) ; `APP_LANGS`
liste les langues où elle doit être complète : ailleurs, un texte pas encore traduit retombe sur
l'anglais, clé par clé. Depuis le 15/11/2026, `APP_LANGS = LANGS` : les six sont obligatoires.

Un dictionnaire JSON imbriqué par langue, rangé par espace de noms. Une clé s'écrit en
minuscules, chiffres et `_` : `site.tarifs.titre`.

| Espace | Contenu | Langues obligatoires |
| --- | --- | --- |
| `commun.*` | navigation, pied de page, boutons, bandeau de consentement | les six |
| `site.*` | pages publiques | les six |
| `courriel.*` | e-mails | les six |
| `app.*` | application connectée | les six (`APP_LANGS = LANGS`) |
| `admin.*` | administration | fr |

```python
from voilaclip import i18n

i18n.t("site.tarifs.titre", lang, marque="VoilaClip")   # repli : langue → en → fr → la clé
i18n.tn("app.shorts.compte", n, lang)                   # {"zero": …, "un": "{n} short", "autres": "{n} shorts"}
i18n.lang_of(request)                                    # langue de la page servie
```

```jinja
<h1>{{ t("site.tarifs.h1") }}</h1>            {# langue de la requête ; t("cle", "de") pour une autre #}
<p>{{ tn("app.shorts.compte", shorts | length) }}</p>
<a href="{{ page_url("tarifs") }}">…</a>      {# /tarifs, /en/pricing… selon la langue #}
```

- Paramètres : `{nom}` seulement (ni `{0}`, ni `{a.b}`), les mêmes dans chaque langue ; `{{` pour
  une accolade ; `key`, `lang` (et `n` pour `tn`) sont réservés. Un paramètre oublié reste
  affiché tel quel, sans casser la page.
- Un texte est échappé par Jinja. S'il contient des balises, sa clé finit par `_html` : il est
  alors rendu comme du HTML, et ses paramètres sont échappés.
- Pluriel : `un` pour 1 (et, en français, pour tout nombre en dessous de 2), `autres` sinon,
  `zero` si la forme existe. `zero`, `un` et `autres` ne servent pas à nommer autre chose.
- Hors requête (e-mail, worker) : `t(cle, user.lang)`, ou rendre le gabarit avec `lang=…`.
- Globales Jinja : `t`, `tn`, `page_url`, `alternates`, `lang`, `LANGS`, `APP_LANGS`,
  `LANG_NAMES`, `OG_LOCALES`. Ne pas nommer une variable de gabarit `t`, `tn` ou `lang`.

`python -m scripts.i18n verifier` (un test de la suite le lance) échoue s'il manque quelque
chose : clé utilisée mais absente du français, clé absente d'une langue obligatoire, valeur vide,
paramètres différents d'une langue à l'autre. Il signale aussi les clés jamais utilisées. Une clé
calculée (`t("app.statut." ~ statut)`) vaut pour tout son préfixe ; sinon, écrire le commentaire
`{# i18n: app.statut.* #}` (gabarit) ou `# i18n: app.statut.*` (Python).

Aucun texte visible ne s'écrit en dur. `python -m scripts.textes_en_dur` en fait l'inventaire, fichier par
fichier (gabarits, messages flash, refus, scripts) ; un fichier dont le dernier texte est passé dans les
dictionnaires s'ajoute à sa liste `TRADUITS`, et un test de la suite refuse qu'il en reprenne.

- Message montré à la personne par une exception (refus, quota, lien invalide) :
  `raise services.Refused.dit("app.espace.refus.trop_gros", go=20)`. `str(exc)` reste le texte français
  (journaux, tests) ; à l'affichage, `exc.message(lang)` ou `i18n.message(exc, i18n.lang_of(request))`.
- Dans une macro importée (`{% import "_macros.html" as ui %}`), `t()` suit la langue de la page en cours.
- États, étiquettes et noms de formule : filtres `statut`, `etiquette`, `formule` (traduits).

## Langue d'une page

- **Page publique déclarée** : la langue de son URL — le français sans préfixe, les autres sous
  `/en`, `/es`, `/de`, `/it`, `/pt`. Ni le cookie ni le navigateur n'y changent rien.
- **Tout le reste** (application, connexion, pages d'erreur) : la langue de la personne — celle
  qu'elle a choisie (`User.lang`, sinon le cookie `vc_lang`), l'une des six ; sans choix,
  `Accept-Language` borné à `APP_LANGS`. `POST /langue` (champs `langue` et `suite`) la change
  et revient sur la page d'origine ; le partiel `_langue_app.html` en est le formulaire (les six
  langues, comme le menu du site public).
- Pour imposer la langue d'un rendu : `request.state.lang = "de"` avant `render`.

## Déclarer une page publique traduite

```python
# voilaclip/web/<lot>.py
from voilaclip.web.langue import public_page

@public_page(router, "createur", paths={"fr": "/createurs/{slug}", "en": "/creators/{slug}"})
def createur(request: Request, slug: str):
    return render(request, "createur/page.html", …)
```

- Les chemins s'écrivent sans préfixe de langue, slugs traduits, mêmes `{paramètres}` partout.
  Une page peut n'exister que dans certaines langues (pages légales, blog). Les pages du site de
  base sont déclarées dans `voilaclip/i18n.py` ; leurs slugs traduits s'y ajoutent.
- Chaque route pose `request.state.lang` et `request.state.page` (le nom de la page).
- `{% include "_hreflang.html" %}` dans `<head>` : adresse canonique et balises `hreflang`
  (`x-default` = le français). `{% include "_langues.html" %}` : menu de langues de la page.
- Le plan du site liste chaque langue de chaque page déclarée, avec ses versions. Une page à
  paramètres n'y est pas d'office : son lot y ajoute ses URL par
  `site.sitemap_rows(page, lastmod, **params)`. `sitemap=False` en retire une autre.
- Liens : `page_url("tarifs")` dans un gabarit, `i18n.absolute("tarifs", lang)` dans un e-mail.
  Si la page n'existe pas dans la langue demandée, c'est sa version anglaise, puis française.

## Pages du site public

- **Textes** : `voilaclip/web/locales/<langue>.site.json` (`site.<clé de la page>.*`) ; en-tête, pied de page,
  bandeau, boutons communs : `<langue>.json` (`commun.*`). Plus aucun texte en dur dans `base.html` ni dans
  `templates/public/`, sauf les pages légales et les articles (français seulement).
- **Structure** : `site.FICHES` (`voilaclip/web/site.py`) dit, pour chaque page, sa clé de textes, son gabarit, ses
  sections (`("cartes" | "etapes", nombre d'éléments)`), son nombre de questions et les pages d'offre liées en bas.
  Clés d'une page d'offre : `titre` (avec `{marque}`, 62 caractères au plus une fois la marque posée), `description`
  (140 à 160 caractères), `repere`, `h1`, `chapo`, `carte.titre`, `carte.texte`, puis `s<i>.repere`, `s<i>.titre`,
  `s<i>.chapo_html`, `s<i>.e<j>.repere|titre|texte_html`, `faq.q<j>.q|r_html`. Un test vérifie les longueurs.
- **Liens dans un texte** : clé en `_html`, `<a href="{url_tarifs}">…</a>` ; `site.liens(lang)` fournit `{marque}`,
  `{url_essai}`, `{url_conditions}` et `{url_<clé>}` pour chaque page (`accueil`, `twitch`, `youtube`, `tiktok`,
  `detection`, `montage`, `publication`, `jeux`, `tarifs`, `contact`, `blog`, `mentions`, `confidentialite`). Dans un
  gabarit : `{{ t("site.x.y_html", **L) }}` (`L` est posé dans tout rendu fait pour une requête).
- **Langues écrites** : `i18n.LANGUES_ECRITES` vaut `LANGS` (les six langues sont traduites, tutoiement partout :
  tú, du, tu, tu ; le portugais est celui du Portugal). `python -m scripts.i18n verifier` rend 0 erreur sans option,
  et `tests/test_site.py` contrôle chaque langue (200, `lang`, `hreflang` réciproques, longueurs, texte propre à la
  langue). Une langue nouvelle se retire du drapeau le temps de l'écrire : elle retombe alors sur l'anglais.
- **Traduire** : mêmes clés et mêmes `{paramètres}` que le français, mêmes balises dans les clés `_html` ; ne rien
  promettre de plus que le français ; garder la phrase qui dit que les sous-titres sont réglés pour les lives en
  français (`site.accueil.hero.note`, `site.accueil.faq.q6`) et la mention « (en français) » des pages légales.
- **Page nouvelle** : son chemin dans les six langues (`i18n.register_page`, `voilaclip/i18n.py`), sa `Fiche`, ses
  textes en fr et en, son chemin dans `scripts/captures.py`. La route est déclarée d'office (`public.py`).
- **Page « comparatif »** (le faire soi-même avec Claude Code, ou avec VoilaClip ; lot du 21/11/2026) : gabarit à part
  `public/comparatif.html` (forme de section `tableau` en plus des cartes), styles `static/css/comparatif.css`, lien au
  pied de page (`commun.pied.comparatif`, `locales/<langue>.comparatif.json`), lien depuis les articles qui parlent de
  GTA (`public/article.html`). Claude Code n'y est nommé que comme l'outil du lecteur ; ni fournisseur de l'outil, ni
  concurrent, ni superlatif, ni aucun chiffre (les « 16 Go conseillés » du premier jet n'avaient pas de source
  montrable : retirés le 21/11/2026) : `tests/test_comparatif.py` le vérifie. Elle dit, comme les autres pages,
  l'exception à la validation (règle « publier seul au-dessus d'un score », formules `billing.Plan.autopublish`).
  Elle n'est pas dans `blog.pages_offre()` (`blog.PAGES_HORS_BLOG`) : le rédacteur ne la lie jamais lui-même, son
  titre nomme Claude Code, que `blog.FOURNISSEURS` refuse dans un article.
- **Données structurées** : `site.json_ld(page, lang)` (éditeur et ses deux établissements, application, fil
  d'Ariane, questions, page, site) ; les offres ne sortent que sur les fiches `offres=True`.
- **Appel à l'action** : `site.essai_url(lang)` mène à `/inscription`, `site.connexion_url(lang)` à `/connexion`
  (une seule adresse chacune : ces pages suivent la langue de la personne, pas celle d'une URL) ;
  `site.conditions_url(lang)` mène à la page `conditions` (français seulement). Dans un gabarit : `L.url_essai`,
  `L.url_connexion`, `L.url_conditions`.

## Fichiers des moteurs, indexation, blog

- **Tout est calculé** (`voilaclip/web/site.py`) : `robots.txt` (fermé tant que `INDEXATION` est coupée ; ouvert, il
  ferme les préfixes de `site.FERMES` — un préfixe se lit tel quel : `/p/`, jamais `/p`, qui fermerait `/pt`),
  `sitemap.xml` (les routes RÉELLES de l'application, chaque langue de chaque page avec ses versions, les articles
  publiés ; ni `priority` ni `changefreq` ; une panne répond 500, jamais un plan amputé), `llms.txt` (le produit,
  les pages d'offre, les tarifs, l'entreprise et ses deux établissements, puis chaque autre langue).
- **`lastmod` vrai** : date du dernier changement de CONTENU d'une page (son gabarit, les partiels `public/…` qu'il
  inclut, ses textes dans la langue), lue dans `voilaclip/web/lastmod.json`. **Après avoir changé une page ou ses
  textes : `vc py -m scripts.lastmod`, puis commiter le manifeste** (l'image n'a pas git) ; sinon
  `tests/test_referencement.py` échoue, et la page ne publie plus de date.
- **IndexNow** (`voilaclip/indexation.py`) : rien ne part tant que l'indexation est fermée ou que `INDEXNOW_KEY`
  manque (la clé commune de la maison, servie à `/<clé>.txt`). La tâche `indexnow` du worker annonce les adresses
  nouvelles, changées ou disparues (table `indexnow_annonces`) : à chaque article publié ou retiré, et une fois par
  jour (`jobs.PERIODIC`). Annonce initiale : `python -m scripts.indexnow --tout` (`--lister` n'envoie rien).
- **Blog** (`voilaclip/blog.py`, français seulement) : une file de mots-clés de longue traîne (`blog_mots_cles`,
  semée par `blog.MOTS_CLES_DEPART` ; un mot-clé ne sert qu'à un article), un rédacteur par la passerelle (modèle de
  la configuration, jamais de `temperature`) et des garde-fous DANS LE CODE : `blog.check` pour tout article à
  publier (titre ≤ 62, description 140 à 160, 1 200 mots au moins, deux liens vers les dix pages publiques,
  aucun chiffre sans source nommée et datée, aucun témoignage, superlatif creux ni nom de fournisseur, liens
  externes des seules sources admises ; depuis le 20/11/2026, aucun prix, montant, nombre de crédits ni durée
  d'essai en chiffres — motif « renvoie vers /tarifs » —, aucun récit à la première personne ni résultat client :
  « j'ai testé », « nous avons testé », « nos clients ont… », sur le modèle de `GLOBAL_BANS` d'asphere-backend, `src/seo-blog/seo-guard.ts`),
  `blog.controler` pour une rédaction (1 600 à 2 200 mots demandés, 1 500 à 3 000 acceptés, TL;DR, intertitres
  en questions, FAQ, 2 à 3 pages d'offre, 1 à 2 articles connexes, mot-clé dans le titre, zone citée). Deux
  reprises avec le motif exact, puis refus ; un lien externe qui ne répond pas 200 est retiré. L'appel à l'action
  de fin d'article est dans `public/article.html` : aucun article ne sort sans lui.
- **Faits du produit** : `blog.FAITS_PRODUIT` dit ce que VoilaClip fait et ne fait pas (pas de shorts pendant le live,
  réseaux, jeux lus à l'image et jeux reconnus — listes lues dans le code —, aucun prix ni nom de formule dans un
  article). Les moments de parole (`blog.FAIT_PAROLE`) ne s'y ajoutent que si `MOMENTS_PAROLE` est allumé et qu'une
  transcription est réglée (`TRANSCRIBE_BACKEND` autre que `none`). GTA VI lu à l'écran par le profil GTA (« WASTED »,
  « BUSTED » : `blog.FAIT_GTA6_ECRAN`) n'est affirmé que tant que `media/games.py` le couvre ; `blog.FAITS_JEUX` porte
  les faits datés sur des jeux, vérifiés à la source (sortie de GTA VI le 19/11/2026), qu'un modèle ignore s'ils
  suivent son apprentissage. Donnés au rédacteur et à la relecture des faits, qui les admet.
  **À tenir à jour** à chaque fonction mise en service ou retirée : un article ne peut rien affirmer d'autre.
- **Témoignages, personnes, mots-clés** (relecture indépendante du 20/11/2026) : une citation attribuée (« … »,
  explique Lucas ; Inès explique : « … » ; confie-t-elle ; un streamer raconte : « … »), une personne nommée comme
  streamer ou par son pseudo, Jérémy « sukoplay », un résultat vécu à la première personne même entre guillemets
  (« mes vues ont doublé ») sont refusés par `blog.interdit` ; la relecture des faits les relève aussi. Les mots-clés
  de l'article (JSON-LD « keywords ») passent par `blog.mots_cles_publiables` (aucun interdit, aucun chiffre hors du
  nom d'un jeu connu) à l'écriture, au contrôle (`check`), à la publication et au rendu de la page. Depuis le
  21/11/2026, un chiffre qui fait partie du nom d'un jeu de `jeux_connus` (nom, écritures, catégories Twitch, relevé
  compris : « gta 6 », « counter-strike 2 », « cs2 ») est admis (`jeux_connus.chiffre_hors_jeu`) ; un prix, une
  statistique, une durée ou un « top 5 » restent écartés.
- **Publication** : un article écrit est un BROUILLON. `python -m scripts.blog ecrire|lister|montrer|publier|retirer|
  file|mot-cle`, ou `/admin/blog` (`voilaclip/web/admin_blog.py`, textes `locales/fr.blog.json`). La tâche `blog`
  du worker (toutes les 6 h) écrit `BLOG_PAR_SEMAINE` articles par semaine (3 ; 0 : aucun ; elle attend au-delà de
  six brouillons). Une panne du rédacteur ne touche jamais un article en ligne.
- **Publication d'office** (décision de Benjamin du 20/11/2026 : le blog s'automatise comme ceux des autres SaaS et
  sites d'ASphere) : avec `BLOG_AUTOPUBLISH=1`, un article qui passe les contrôles sort sans relecture humaine, mais
  seulement après la **relecture des faits** (`blog.relire`) : un appel JSON à la passerelle (modèle de la
  configuration, jamais de `temperature`) relève toute affirmation sur VoilaClip hors de `FAITS_PRODUIT` et toute
  affirmation vérifiable sur les plateformes ou les jeux (dates de sortie, règles, seuils, durées). **Échec fermé** :
  une panne, une réponse illisible, un doute ou une affirmation relevée laissent l'article en brouillon avec son
  motif (`blog_retenues`). Jamais d'office un article qui cite un chiffre sourcé (une personne le vérifie).
  Chaque passage **rattrape** au plus un brouillon resté en arrière (le plus ancien qui passe `check` et la
  relecture ; une seule relecture par passage ; une relecture sans verdict se retente trois fois, puis une personne).
  Au-delà de quatre brouillons retenus (`blog.RETENUS_MAX`), le rédacteur attend : on ne paie pas d'articles qui ne
  sortiront jamais. Publier à la main (`/admin/blog`, `scripts.blog publier`) ne passe pas par la relecture : la
  personne qui publie a relu.
- **File vide** : le modèle propose environ huit mots-clés de longue traîne (`blog.reapprovisionner`), chacun passé
  par `ajouter_mot_cle` (quatre mots au moins, aucun doublon — ni à l'identique, ni avec les mêmes mots dans un
  autre ordre —, aucun interdit, aucun chiffre hors du nom d'un jeu connu, au plus un par jeu et par mois). La zone se lit dans la requête
  (`blog.zone_de`, quelle que soit son écriture) ; une requête qui nomme un lieu hors des zones des deux établissements
  (`blog.HORS_ZONES`, ou la zone donnée par le modèle) est écartée.
- **Suivi et alerte** : chaque passage de la tâche est noté (`blog_passages`) ; `/admin/blog` montre le dernier (date,
  résultat, motif, rattrapage) et, sur chaque brouillon, pourquoi il n'est pas sorti. Les administrateurs reçoivent
  **au plus un e-mail par 24 h** (`blog.alerter`, sur le modèle de `alerte_signalements`) pour : article retenu, deux
  refus de suite, passerelle en panne, file vide sans réapprovisionnement — seulement là où `BLOG_ALERTE=1`
  (production), jamais en test ni en préproduction.
- **Contrôle d'un site en ligne** : `python -m scripts.controle_site https://voilaclip.fr` (lecture seule) joue les
  lignes vérifiables de la liste de contrôle et rend un tableau réussi / échoué.

## Comptes et limitation de débit

- **Pages d'accès** (connexion, inscription, mot de passe oublié, vérification, invitation, lien de connexion) :
  gabarits de `templates/comptes/` qui étendent `comptes/_page.html` ; textes sous `app.comptes.*` (fr, en) ; routes
  dans `voilaclip/web/auth.py` et `voilaclip/web/inscription.py` ; règles dans `voilaclip/comptes.py`.
- **Un lien reçu par e-mail ne fait rien à l'ouverture** : la page porte un bouton, seul le POST agit.
- **Origine d'une inscription** (`Account.settings["origine"]`) : `?depuis=` et `utm_*` de /inscription ou /connexion
  (« ambassadeur:<communauté> » pour un lien d'ambassadeur, porté depuis la page d'arrivée par `L.url_essai` :
  `docs/kit-campagnes.md` § 7) ;
  sans eux, la page publique de notre site d'où vient le clic (`site.page_de`, lue dans Referer : un nom de page,
  jamais une adresse). Un bouton qui doit se reconnaître porte `?depuis=<nom>` (`comparatif`, `blog-<slug>`).
- **« Qu'utilisais-tu avant pour tes shorts ? »** : question facultative du formulaire d'inscription, liste fermée
  `inscriptions.AVANT`, gardée sur l'espace créé (`Account.settings["avant"]`) ; décompte dans `/admin/croissance`.
  Le formulaire porte le champ caché `avant_posee` (`inscriptions.CHAMP_POSEE`) : laissée vide, la question est notée
  `""` (posée sans réponse) ; jamais vue (Google, Twitch, liste d'attente), la clé est absente et l'espace ne compte
  pas dans le décompte. La politique de confidentialité déclare l'origine et la réponse (ligne « Inscription »).
- **Une route qui écrit puis redirige** valide la base avant de répondre (`auth.saved(s)`).
- **Variables d'un gabarit de l'application** : `espace`, `chemin`, `rubrique`, `menu`, `messages` et `direct` sont
  posées par `app/_base.html` ; une route ne passe pas de variable de ce nom (le nom de l'espace : `espace_nom`).
- **Débit, deux étages, une requête comptée en volume à un seul** : l'intergiciel `voilaclip/web/limite.py`
  plafonne par client les familles de chemins (`/connexion` et `/auth/…`, `/invitation/…`, contact, liens, API) ;
  dans la route, `voilaclip/web/debit.py` ralentit après des échecs répétés (`failed`, `wait_for`, `succeeded`) et
  plafonne les formulaires que l'intergiciel ne couvre pas (`allow` : `/inscription`, `/mot-de-passe`, compte).

## Formulaire de contact et mesure d'audience

- `voilaclip/contact.py` : la demande est toujours écrite (`contact_requests`, attribution en colonnes), un envoi de
  robot est gardé avec son `motif`, la transmission au backend des sites est la tâche `contact_forward` (reprises),
  la purge à trois ans passe par la tâche `purge`. Réglage : `CONTACT_BACKEND_URL` (vide : copie locale seulement).
- `voilaclip/audience.py` et `POST /_op/track` : relais en même origine vers l'outil de mesure ; le script
  (`static/js/op1.js`) n'est chargé qu'après l'accord du bandeau (`static/js/site.js`). Réglages :
  `OPENPANEL_CLIENT_ID` et `OPENPANEL_API_URL` ; sans eux, ni bandeau, ni script, ni relais. `ANALYTICS_SRC` n'est
  plus lu. Seules les pages publiques déclarées (variable `page`) portent le bandeau.
- Image de partage : `python -m scripts.image_partage` écrit `static/img/partage.png` (1200 × 630).

## Hôte canonique

`BASE_URL` est la seule adresse du site. Un hôte de `ALT_HOSTS` renvoie en 301 (GET, HEAD) vers
la même page sur `BASE_URL`, ou répond 400 (autres méthodes). `/sante` et les appels machine
(`ORIGIN_EXEMPT`) répondent sur tout hôte. Une adresse complète se construit toujours sur
`config.settings.base_url`, jamais sur l'hôte de la requête.

## Données de démonstration

Convention prévue, qui reste à brancher dans `scripts/seed_demo.py` et `scripts/captures.py`
(écrits sur la branche principale pendant le socle) : un lot ajoute `scripts/seed_<lot>.py` avec
une fonction `seed(s, ctx)` et, pour ses écrans dans `captures.py --toutes`, une liste `PAGES`.

## Tracer un événement

```python
from voilaclip import mesure

mesure.track(s, "partage_cree", account_id=compte.id, user_id=user.id, short_id=short.id, reseau="tiktok")
```

- `s` est la session de la requête ou de la tâche. L'événement est écrit APRÈS la validation de
  sa transaction, dans une session à part : une transaction annulée ne laisse rien, et une panne
  de la mesure n'annule jamais ce que fait le code. Sans session : `mesure.track(None, …)`.
- Le nom vient de la liste FERMÉE `mesure.EVENTS`. Un événement nouveau : son nom s'ajoute à
  cette liste (une ligne dans `voilaclip/mesure.py`) et au tableau de `docs/INDICATEURS.md`.
  Minuscules sans accent, un fait accompli : `partage_cree`, pas `creer_partage`.
- `source_importee`, `source_prete`, `short_pret`, `short_valide` et `short_refuse` sont tracés
  tout seuls, à partir des changements d'état des sources et des shorts : ne pas les tracer à la
  main, ils seraient comptés deux fois. Les autres noms de la liste restent à brancher par leur lot.
- `props` : des identifiants internes et des valeurs simples (texte de 80 caractères au plus,
  nombre, booléen). **Jamais de donnée personnelle** : ni adresse, ni nom, ni pseudo, ni titre,
  ni texte libre, ni adresse IP, ni URL. Une clé qui en nomme une (`email`, `nom`, `ip`, `titre`…),
  une valeur qui ressemble à une adresse, une liste ou un objet sont refusés.
- Un nom inconnu ou une propriété refusée lève `ValueError` en développement et en test (le test
  du lot le voit) ; en production, c'est une ligne au journal et rien d'autre.

Une consommation (durée, minutes, jetons) se note par `mesure.record_usage(genre, quantité, …)`,
qui ne lève jamais ; dans une tâche du worker, elle est rattachée toute seule au compte, à la
source et au short. Tables, tarifs et indicateurs : `docs/INDICATEURS.md`.

## Avant de rendre un lot

`vc test -q` vert, `vc ruff check voilaclip tests scripts` sans nouvelle erreur,
`vc py -m scripts.i18n verifier` à 0.
