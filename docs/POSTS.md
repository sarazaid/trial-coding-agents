# VoilaClip — posts prêts à publier, séries, miniatures

Pour chaque short, un **post par réseau** que le streamer n'a plus qu'à relire et valider, des
**créneaux récurrents** dans le fuseau de son compte, et des **miniatures très accrocheuses mais
honnêtes** : rien n'y promet ce que la vidéo ne tient pas.

Ce document est l'interface du lot. Le moteur ne publie rien et ne parle à aucun réseau : le montage
(`pipeline.py`), la publication (`integrations/zernio.py`, `integrations/google.py`) et l'écran du
short s'y branchent dans un second temps (§ 7).

| Fichier | Rôle |
| --- | --- |
| `voilaclip/models_posts.py` | tables `posts` et `series` |
| `voilaclip/copywriter.py` (seconde moitié) | règles par réseau, rédaction (passerelle ou gabarits), conformité — sans base |
| `voilaclip/posts.py` | moteur en base (`ensure`, `apply_edit`, `payload`…), séries et créneaux |
| `voilaclip/media/thumbnail.py` | choix de l'image, texte, composition des miniatures |
| `voilaclip/jeux_connus.py` | jeux reconnus dans le titre d'un live (mode générique) |
| `scripts/essai_miniatures.py` | essai visuel des miniatures sur une vidéo sans contenu de tiers |
| `scripts/planche_paysage.py` | planche de contrôle des miniatures paysage (taille réelle, 168×94, zones) |
| `scripts/essai_accroches.py` | mesure avant / après des titres (ancien rédacteur contre nouveau), § 3 b |
| `voilaclip/copywriter_langues.py` | le rédacteur en espagnol, allemand, italien, portugais (§ 1 b) |
| `voilaclip/langue_streamer.py`, `voilaclip/web/langues_streamer.py` | langue des lives et des posts, bloc « Langues » des Réglages (§ 1 b) |
| `voilaclip/media/lexique_oral.py` | mots dits à l'oral en es, de, it, pt (§ 1 b) |
| `scripts/essai_postlang.py`, `scripts/reference_postlang.py` | essai réel par langue ; sorties fr/en de référence (§ 1 b) |
| `tests/test_langue_streamer.py` | langues du streamer, non-régression fr/en, sans réseau |
| `tests/test_posts.py`, `tests/test_accroches.py`, `tests/test_miniatures.py` | 23 + 18 + 19 fonctions de test, sans réseau |

## 1. Tables

`posts` — un post par short et par réseau (`UNIQUE (short_id, network)`), supprimé avec le short.

| Colonne | Contenu |
| --- | --- |
| `network` | `youtube`, `tiktok`, `instagram`, `facebook`, `x` (`NETWORKS`, le défaut de `ensure`) ; depuis le 21/11/2026 aussi `threads`, `bluesky`, `pinterest`, `linkedin`, `discord`, `telegram`, `snapchat`, `reddit` (`NOUVEAUX`, `TOUS` = les deux), seulement quand le réseau est relié (§ 2 b) |
| `status` | `brouillon` (un écart aux règles) → `pret` (conforme) → `valide` (validé par le streamer) |
| `title` | titre (YouTube, Facebook) ; ailleurs l'accroche choisie, première ligne de la légende |
| `caption` | légende, SANS hashtags ni appel à l'action (ajoutés à l'envoi) ; vide sur YouTube |
| `description` | YouTube : 1 à 2 phrases ; vide ailleurs |
| `keywords` | mots-clés de recherche (tags YouTube) ; vides ailleurs |
| `hashtags` | `["#fortnite", …]` : minuscules, sans accents, sans doublon |
| `first_comment` | « Libellé : lien suivi » du premier lien du compte marqué `in_posts` ; vide sur TikTok |
| `cta` | appel à venir au live |
| `cover` | `{"thumb": 0, "t": 12.5, "landscape": "…jpg", "vertical": "…-v.jpg", "text": "…"}` — `t` en secondes **du short** |
| `options` | `{"lang", "keyword", "sponsored", "partner", "tiktok": {allow_comment, allow_duet, allow_stitch, content_preview_confirmed, express_consent_given}, "reecriture": {"etat": "demandee" \| "faite" \| "echec", "le": date}}` (`reecriture` : § 5 b) |
| `variants` | `{"titles": [{"key": "A", "formula": "enjeu", "text": "…"}, B, C], "choice": "A", "ranked": true}` (`""` si le titre est écrit à la main ; `ranked` absent d'un post écrit avant le classement) ; A est le mieux classé (§ 3) |
| `source` | `assistant` (rédigé par la passerelle) ou `regles` (gabarits) |
| `serie_id` | série du post, ou `NULL` |
| `edited` | champs corrigés par le streamer : ni `ensure` ni `regenerate` ne les réécrivent |
| `generated_at`, `edited_at`, `created_at` | dates |

`series` — un rendez-vous récurrent : `name`, `description`, `rule` =
`{"days": [0..6, 0 = lundi], "time": "18:30", "networks": ["youtube", …]}` (heure à la montre du
compte), `title_prefix` (« Le clutch du jeudi : »), `hashtags`, `active`.

Réglages du compte, tous facultatifs, sous `Account.settings["posts"]` :
`lang` (langue des posts, une des six langues du site ; vide : celle des lives, § 1 b), `tz` (défaut
`Europe/Paris`), `channel_url` (adresse de la chaîne, rangée sans « https:// » :
« twitch.tv/suko »), `next_live` (jours et heure des lives, texte libre court : « mardi et jeudi à 21 h »),
`max_per_day` (défaut 2), `min_gap_minutes` (défaut 180). `channel_url` et `next_live` se saisissent dans
le bloc « Tes lives » de `/app/reglages` (`POST /app/reglages/lives`, `posts.save_lives`).

## 1 b. Langue du streamer : celle des lives, celle des posts

Décision du fondateur (15/11/2026) : les posts s'écrivent dans la langue du streamer. Deux réglages de
l'espace, dans le bloc « Langues » de `/app/reglages` (`app/_langues_streamer.html`, `POST /app/reglages/langues`,
`voilaclip/web/langues_streamer.py`) ; les règles sont dans `voilaclip/langue_streamer.py` :

| Réglage | Rangé sous | Défaut | Ce qui le suit |
| --- | --- | --- | --- |
| Langue des lives (fr, en, es, de, it, pt) | `Account.settings["langue_live"]` | la langue de la personne qui a créé l'espace, sinon `LANGUAGE` | transcription (analyse, montage, recalage) donc sous-titres ; mots dits à l'oral (`scoring.keyword_score`) ; avis du modèle (`expressions.juge`) ; mots incrustés : accroches et titres de départ (`copywriter.generate`), première image et miniatures (`thumbnail.RESERVE`), cartons et ralenti d'une compilation (`langue_streamer.cartons`) |
| Langue des posts (les six, ou « comme mes lives ») | `Account.settings["posts"]["lang"]` | celle des lives | titres, légendes, description, hashtags, mots-clés, appel au live, mention de collaboration |

- **Espace existant** : un espace créé avant `langue_streamer.DEPUIS` (17/11/2026, à recaler sur la mise en
  production) qui n'a rien réglé garde exactement son comportement d'avant : lives en `LANGUAGE` (le français),
  posts dans la langue de la personne, ramenée au français ou à l'anglais ; le rédacteur et les miniatures y
  lisent la transcription comme écrite dans la langue des POSTS (`langue_streamer.langue_lue`), comme avant
  (un ancien espace anglophone garde sa citation, l'avis repris et ses miniatures en anglais). Dès qu'il
  enregistre le bloc « Langues », les règles ci-dessus s'appliquent. La relecture du lot a aussi comparé, sur
  632 phrases tirées des tests et du jeu de démonstration, toutes les sorties françaises et anglaises du
  rédacteur (posts, citation, classement, voix, troncature, résumé, miniatures, accroches, lexique oral) entre
  c752b00 et la branche : aucune différence. `tests/test_langue_streamer.py::test_francais_et_anglais_inchanges`
  compare les sorties françaises et anglaises du rédacteur, des accroches, du juge, du lexique oral et des
  miniatures à celles du code d'avant le lot (`tests/donnees/reference_postlang.json`, faites par
  `scripts/reference_postlang.py` sur c752b00) : identiques, corps envoyés à la passerelle compris.
- **Le rédacteur dans chaque langue** : le français et l'anglais restent dans `copywriter.py` ; l'espagnol,
  l'allemand, l'italien et le portugais sont dans `voilaclip/copywriter_langues.py`, fusionnés dans les tables
  du même nom : consigne du modèle (`POSTS_SYSTEM`, écrite pour un streamer de CETTE langue, mêmes règles :
  voix « je », honnêteté, longueurs, pas de superlatif creux), gabarits de titre sans modèle
  (`TITLE_TEMPLATES`, écrits dans la langue, pas traduits mot à mot), appel au live (`CTA`, `CTA_LIVE`,
  `CTA_PLACE`, et `CTA_MINE` quand la préposition se contracte : « sul mio canale », « no meu canal »),
  mention de collaboration (« Collaboration commerciale / Publicidad », « / Werbung », « / Pubblicità »,
  « / Publicidade »), jurons (`PROFANITY`), superlatifs creux (`EMPTY_SUPERLATIVES`), mots de remplissage
  (`FILLERS`), fournisseurs (`FORBIDDEN_BY_LANG` : « IA », « KI » ; pas « ia » en portugais, c'est un verbe),
  voix (`FIRST_PERSON`, `THIRD_NAMED`, `THIRD_SUBJECT`, `THIRD_CLAUSE`, `THIRD_ANY` ; ni « su », « sua »,
  ni « sein », « ihre » : ce sont le plus souvent ceux d'un adversaire, le verbe « être » ou le « leur »),
  fin racontée (`SPOILERS`),
  suspens (`TENSION`), deux temps (`TWO_BEATS`), nombres en lettres, mots-outils et mots vagues, mots du type de
  moment et hashtags (`LABEL_WORDS`, `LABEL_TAGS`, `NICHE_TAGS`, `LARGE_TAGS`, `KEYWORD_PADS`).
- **Typographie** : ¿ ¡ en espagnol ; guillemets « » en français (avec espaces), «…» en espagnol, italien et
  portugais, „…“ en allemand, “…” en anglais (`QUOTES`) ; « : » précédé d'une espace en français seulement
  (`youtube_title`). La troncature (`shorten`) ne coupe jamais un mot et referme la citation ouverte avec le
  guillemet de la langue. Les règles de longueur par réseau ne changent pas.
- **Hashtags d'une langue** : seuls ceux dont l'usage est établi (#twitchde, #twitchitalia, #parati, #perte) ;
  sinon les hashtags généraux (#twitchclips, #streamer, #gamer, #fyp). Jamais d'accent ni de « ü » (`clean_hashtag`
  les retire : « #fürdich » deviendrait un autre hashtag).
- **Portugais** : celui du Portugal, comme le site (« em direto », « ecrã ») ; la consigne demande au modèle de
  suivre la variante de la transcription (Portugal ou Brésil), de même pour l'espagnol (Espagne ou Amérique latine).
- **Posts dans une autre langue que le live** (un streamer espagnol qui publie en anglais) : rien de la
  transcription ni de l'avis du moment n'est recopié (ni citation, ni chiffre tiré de la transcription, ni
  description) ; le modèle apprend la langue parlée (« Language spoken on stream: Spanish… ») et ne traduit
  jamais une citation (`dishonest` refuse une citation qui n'est pas mot pour mot).
- **Avis du moment** : en espagnol, en italien et en portugais, le sujet se tait (« Elimina a dos ») ; rien ne
  dit qui parle : l'avis d'un observateur n'y est jamais repris comme description (`rule_summary`).
- **Écran** : les messages des règles d'un réseau (`MESSAGES`, « Titre ramené à … ») restent en français et en
  anglais ; toute autre langue d'écran les lit en anglais, comme avant le lot.
- **Essai réel** (16/11/2026, clé d'essai, 12 appels) : `scripts/essai_postlang.py`, un moment inventé par langue ;
  relecture (8 appels) : `scripts/essai_postlang.py --relecture --sans-juge`, autres jeux et espagnol d'Amérique
  latine. Limites vues : le modèle peut écrire une accroche qui dit la fin (« CAÍ DO PRÉDIO SOZINHO ») ou un
  hashtag mal orthographié (« #videjuegos ») ; rien ne les écarte, en français non plus.

## 2. Règles par réseau

Constantes `copywriter.RULES[réseau]` (`NetworkRules`), réglables. Elles sont **appliquées par le
code** (`conform`) et contrôlées (`check_fields`), pas seulement demandées au modèle.

| | YouTube Shorts | TikTok | Instagram Reels | Facebook Reels | X |
| --- | --- | --- | --- | --- | --- |
| Titre | 25 à 45 visés, 60 avec le jeu en tête, 100 au plus | — (accroche ≤ 100) | — (accroche ≤ 125) | titre ≤ 100 | — (accroche ≤ 120) |
| Texte | description de 1 à 2 phrases | 1re ligne = accroche, la suite sur la ligne suivante ; 150 visés | 1re ligne = accroche ≤ 125 ; 400 visés | comme Instagram | accroche, puis la suite à la ligne ; 280 au plus, tout compris |
| Hashtags | 3 au plus dont `#shorts` | 3 à 5 : 1–2 de niche, 1–2 du jeu, 1 large | 3 à 5, en fin de légende | 0 à 3 | 0 à 2 |
| Mots-clés | 5 à 8 (tags) | — | — | — | — |
| Lien dans le texte | oui (lien suivi après l'appel au live) | jamais | jamais | jamais | jamais |
| Premier commentaire | lien suivi | — (le réseau n'en a pas) | lien suivi | lien suivi | lien suivi, **en réponse** au post |
| Limite du réseau | 5 000 | 2 200 | 2 200 | 2 200 | 280 (un émoji compte 2) |

Partout :

- **trois variantes de titre A/B/C**, chacune sur une formule d'accroche nommée, classées de la
  meilleure à la moins bonne : A est le choix par défaut (§ 3) ;
- **la voix du streamer** : le post part de SA chaîne. Titres, description et légendes sont à la première
  personne ou sans sujet ; jamais « le streamer », « le joueur », son pseudo, ni « il » pour parler de lui
  (`voice`, `about_streamer`). Un texte rédigé qui parle de lui à la troisième personne est écarté ;
- **aucun gros mot proposé d'office** (§ 3 c) ;
- pas de majuscules partout (un titre crié repasse en phrase), **un émoji au plus**, pas de
  superlatif vide (`EMPTY_SUPERLATIVES`), aucun fournisseur, modèle ou outil cité (`FORBIDDEN_NAMES`) ;
- **aucune promesse que la vidéo ne tient pas** — `dishonest(texte, brief)` écarte un texte rédigé
  qui porte un chiffre absent de la transcription et de l'avis du moment, une citation que le
  streamer n'a pas dite mot pour mot, un superlatif vide ou un nom de fournisseur. Le texte écarté
  est remplacé par un gabarit ;
- **hashtags** sans accents, en minuscules, dédoublonnés, tirés du jeu (`games.GAMES[…].hashtags`),
  du type de moment (`LABEL_TAGS`), de la langue (`NICHE_TAGS`, `LARGE_TAGS`) et de la chaîne ; un
  hashtag proposé par le modèle n'est gardé que s'il vient de là ou de mots présents dans la vidéo
  (`on_topic`) ;
- **mots-clés** : le jeu, le jeu + le type de moment, le type de moment, la chaîne, puis des
  compléments (`KEYWORD_PADS`) ;
- **appel à l'action** (`cta_text(brief, réseau)`), dans la voix du streamer : « En live mardi et jeudi à
  21 h sur twitch.tv/suko. » quand `next_live` et `channel_url` sont réglés ; « Le live complet est sur
  twitch.tv/suko. » sans les jours ; « Le live complet est sur ma chaîne. » sans rien. Les règles de liens
  du réseau s'appliquent : l'adresse n'est écrite que là où un lien est accepté dans le texte (YouTube) ;
  ailleurs on lit la plateforme et le pseudo (« sur Twitch (suko) »), ou « ma chaîne » si la plateforme
  n'est pas connue (`LIVE_PLATFORMS`). Changer « Tes lives » met à jour l'appel des posts pas encore
  validés, sauf là où le streamer l'a écrit lui-même (`posts.refresh_cta`) ;
- **aucune phrase dite deux fois** dans une légende : la suite ne redit pas l'accroche
  (`unique_sentences`), y compris quand le streamer change de variante ;
- **collaboration commerciale** (loi du 9 juin 2023) : quand le streamer la coche, le texte publié
  COMMENCE par « Collaboration commerciale » (« … avec <partenaire> » si le nom est donné ; en
  anglais « Collaboration commerciale / Paid partnership » ; dans les autres langues, la mention de la
  langue suit, § 1 b). La mention est posée à l'assemblage du
  texte (`compose_text`) : le streamer ne peut pas l'effacer par mégarde, et elle compte dans les
  280 caractères de X. L'option est portée dans `payload(post)["options"]` pour chaque réseau.

Assemblage du texte publié (`compose_text`), dans l'ordre : mention de collaboration, légende (ou
description), appel au live, lien suivi (YouTube seulement), hashtags. Sur TikTok l'appel au live ne
part que si la légende et lui tiennent dans les 150 caractères visés ; sur X, que si tout tient en 280.
Sur TikTok et X, l'appel au live prend sa propre ligne : une accroche sans point final ne se colle jamais
à la phrase suivante.

**Mise en conformité** (`conform`) : reformulation par règles d'abord — parenthèses, émojis, mots de
remplissage, dernière incise, phrases entières —, puis coupe propre entre deux mots avec « … »,
jamais au milieu d'un mot (`shorten`, `shorten_block`). Un lien tapé dans une légende est retiré (sur
X : déplacé dans la réponse si elle est vide) ; des hashtags tapés dans le texte sont rangés avec les
autres. Pour un texte du streamer, seules les **limites du réseau** s'appliquent (on ne réécrit pas
ses mots) et rien n'est ajouté à sa place : un hashtag manquant est signalé par `check`, pas inventé.

## 2 b. Réseaux ajoutés le 21/11/2026

Threads, Bluesky, Pinterest, LinkedIn, Discord, Telegram sont ouverts ; Snapchat Spotlight (bêta fermée du service,
60 s au plus) et Reddit (publication organique coupée par Reddit) sont codés mais fermés par `RESEAUX_FERMES`
(défaut `snapchat,reddit` ; `aucun` les ouvre) : ni liaison ni publication, « Bientôt » à l'écran. Chaque réseau
compte dans le quota de réseaux de la formule (`billing.PUBLISHING`). Un post n'est préparé que pour un réseau
relié (`pipeline.post_networks` lit `TOUS`). La consigne du modèle et `POST_NETWORKS` ne changent pas : la légende
d'un nouveau réseau reprend la suite de légende d'un réseau proche (`NetworkRules.caption_from`), et les sorties
des cinq réseaux d'avant sont identiques.

| | Threads | Bluesky | Pinterest | LinkedIn | Discord | Telegram | Snapchat | Reddit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Liaison | OAuth, `expectedUsername` | page du service, sinon notre formulaire (mot de passe d'APPLICATION, jamais gardé) | OAuth, puis choix du tableau | OAuth, puis profil ou page | robot ajouté au serveur ; un salon = un compte ; le salon se change sur l'écran de choix | code de 15 min, robot administrateur du canal | profil public de créateur | OAuth, puis sous-forum choisi ET confirmé |
| Portées | les trois | aucune (refusées) | publier, chiffres | les trois | aucune | aucune | aucune | publier, chiffres |
| Texte (légende de) | court (X), 500 | court (X), 300 | long (Instagram), 500, titre à part (jeu en tête) | long (Facebook), 3 000 | long (Instagram), 2 000, lien et adresse de la chaîne DANS le texte, sans hashtag | long, 1 024, lien dans le texte, HTML échappé | court (TikTok), 160 | titre ≤ 300, corps tiré du résumé, ni hashtag, ni lien, ni appel au live |
| Lien suivi | premier commentaire | — | lien de l'épingle (`payload["link"]`) | premier commentaire | dans le texte | dans le texte | — | — |
| Champs envoyés | `topic_tag` (1er hashtag), `firstComment` | `langs` | `title`, `boardId`, `link`, `coverImageUrl` | `firstComment`, `organizationUrn` (page), miniature | `channelId`, `webhookUsername` (nom de streamer réglé, sinon nom de la chaîne Twitch, sinon la marque ; jamais le nom d'inscription ni l'adresse ; sans « discord » ni « clyde »), avatar Twitch, `forumThreadName` (forum : l'accroche, `payload["accroche"]`) | `parseMode: HTML`, `disableWebPagePreview` | `contentType: spotlight` | `subreddit`, `title`, `nativeVideo`, `flairId`, `videoPosterUrl` |
| Limites | 300 s | 180 s | 4 s au moins | 3 s au moins | 25 Mo : version allégée faite à l'envoi (`media/allegement.py`, 24 Mo visés, même image ; au-delà de 160 s, pas proposé, raison dite en taille de fichier) | — | 60 s | — |
| Chiffres | oui | oui | oui (clics compris) | oui | non (état du post seulement) | non | non | non |

**Choix après la liaison** (`voilaclip/reseaux_sociaux.py`, écran `/app/connexions/<id>/choix`) : la liste se lit
chez le service par une route de LECTURE de la liste fermée (`/accounts/<compte>/pinterest-boards`, `discord-channels`,
`linkedin-organizations`, `reddit-subreddits`, `reddit-flairs`), le compte relu dans le profil avant chaque lecture ;
seul un choix de la liste relue est gardé (`Connection.meta["reseau"]`). Au retour de la liaison, ce que le service a
déjà fait choisir est repris (salon Discord par `discord-settings`, profil LinkedIn sans page, tableau unique) ;
Reddit, jamais. Sans choix, rien ne part (`services.request_publication` et `pipeline.publish`) et l'onglet du short
dit pourquoi, avec le lien vers le choix. Changer de sous-forum fait revalider les posts Reddit.

**Un seul compte publie par réseau** : `services.connection` (le premier relié) sert à la publication ; la page
« Comptes reliés » dit, sous chaque compte suivant du même réseau, qu'il ne reçoit pas les shorts (aucun bouton ne
propose d'en relier un second). Sur Discord, Telegram, le lien suivi part dans le message : l'onglet du short le dit
(`app.post.lien_dans_le_texte_aide`), sans consigne de le poster à la main.

**Freins** (`voilaclip/web/reseaux.py`, `voilaclip/web/debit.py`, par personne) : chaque route de ces écrans appelle
le service, dont la clé est partagée (600 requêtes par minute pour toute la maison). Codes Telegram : 10 par heure ;
vérification d'un code : une toutes les 4 s, sinon « attente » sans appel ; listes de choix : 30 lectures par 10 min ;
formulaire Bluesky : 5 envois par 15 min (10 par client), attente qui double après 5 refus, et la liaison commencée
est retirée après 3 refus (à recommencer par `/auth/reseau/bluesky`). Un sous-forum hors de la liste relue ne part
jamais chez le service, même pour en lire les étiquettes.

## 2 c. Publication assistée de Snapchat et de Reddit (21/11/2026)

Décision de Benjamin : « il copie collera à la main, on prépare tout ». Tant qu'aucun compte Snapchat ou Reddit n'est
relié (fermés par `RESEAUX_FERMES`, ils ne peuvent pas l'être), le short porte un onglet « À la main » par réseau
(`voilaclip/assiste.py`, routes `voilaclip/web/assiste.py`, bloc `app/_assiste.html`, textes `app.assiste.*` dans
`locales/<langue>.assiste.json`). Le post du réseau ne se prépare qu'à l'ouverture de l'onglet (gabarits, puis la
réécriture unique), avec les règles de `copywriter.RULES` ; l'onglet n'apparaît pas dans `reseaux_du_short`.

1. **La vidéo** : Reddit la prend telle quelle. Spotlight prend 60 s au plus : un short plus long reçoit, à la
   demande, une version recoupée (tâche `assiste_couper` du worker) — la voix du short écoutée par
   `bornes.voice_activity`, coupe au DERNIER creux avant 59,7 s (`assiste.point_de_coupe` : fin de prise de parole
   d'abord, simple pause entre deux mots à défaut, posée comme une fin de short recalée), jamais avant la fin des 2 s
   qui suivent le moment fort ni plus de 25 s avant la limite ; fichier `<vidéo>-60s.mp4` à côté du short, rangé,
   noté dans `Post.options["coupe60"]` du post Snapchat (caduc dès que le short est remonté). Impossible, avec la
   raison à l'écran : une compilation (sa chute est à la fin), un moment fort qui finit après 59,7 s, une voix sans
   pause entre 35 et 60 s.
   - **Le moment fort dans le temps du short monté** (relecture du 21/11/2026) : le montage note
     `Short.variants["pic"]` = `{"t", "fin"}` (`assiste.pic_du_short`, appelé par `pipeline.render_short` :
     `effets.instant_short`, première image, passage creux accéléré ou coupé derrière un carton — toujours AVANT le
     pic —, ralentis et gels compris). Un short monté avant s'estime prudemment : du début du moment, plus ce que les
     gels, cartons, inserts plein écran et ralentis de sa recette ajoutent avant le pic (rien n'est déduit des passages
     accélérés : le moment fort n'y tombe jamais plus tôt qu'en vrai). Le remonter donne la valeur exacte.
   - **L'attente** : la tâche lit l'état ENREGISTRÉ (`assiste._brut`), jamais celui de l'écran, et note `en_cours` à son
     départ ; une demande dont la tâche est encore en file (ou en cours) attend à l'écran quel que soit son âge, et une
     tâche finie sans résultat se dit en échec tout de suite (le streamer redemande). `ATTENTE_MAX` (30 min) ne sert
     qu'à un affichage sans accès à la file.
   - **La fin du moment fort dans une pause** (seconde relecture du 21/11/2026) : une pause de la voix qui contient
     la fin des 2 s du moment fort se coupe à cette fin, à 0,10 s au moins du son qui reprend (`keep_end`) ; seule la
     fin de voix de chaque pause était essayée. Quand aucune pause ne tient après le moment fort mais qu'une aurait
     servi sans lui, la raison est « le moment fort tombe à … s », jamais « aucune pause entre 35 s et 60 s ».
   - **L'ancienne version effacée** : une nouvelle demande garde la précédente (`coupe60["ancien"]`) et la tâche
     l'efface une fois la nouvelle rangée ; le montage qui remplace le short efface les versions de 60 s notées pour
     lui (`assiste.versions_courtes`) ; la suppression du short les emporte (tout ce qui commence par
     `…/shorts/<short>`). Jamais un fichier hors du dossier du short.
2. **Le texte** : `posts.payload(post)["text"]` (et le titre pour Reddit), bouton « Copier » (`static/js/copier.js`).
3. **Le réseau** : Snapchat, la page de publication depuis un ordinateur (`assiste.SNAPCHAT_WEB`), ou l'application
   sur un téléphone ; Reddit, la page d'envoi du sous-forum que le streamer écrit dans le bloc
   (`Account.settings["assiste"]["reddit"]["sous_forum"]`, sinon celui d'un compte Reddit relié), titre prérempli par
   `?title=` (reconnu par la page d'envoi, sans garantie écrite de Reddit), rappel des règles d'autopromotion et lien
   vers les règles du sous-forum.
4. **« J'ai publié »** (adresse facultative, une adresse https du réseau seulement) : une `Publication` MANUELLE
   (`options["manuelle"]`, sans `connection_id` ni `external_id` : aucun relevé ne la lit), comptée dans l'historique
   et le tableau de bord ; le short passe « publié » ; événement `publication_faite` (`manuelle: true`). Une seconde
   déclaration met l'adresse à jour.

Aucun appel à Snapchat, à Reddit ni à l'agrégateur ; aucun identifiant, aucun mot de passe (règle permanente).
`tests/test_assiste.py`.

## 3. Formules d'accroche et classement des titres

`copywriter.FORMULAS` (liste blanche ; libellés `app.post.formule.*` en français et en anglais) :

| Formule | Ce que c'est | Condition vérifiée par le code |
| --- | --- | --- |
| `situation` | l'étiquette courte du moment : « Boss final, plus une potion » | — |
| `enjeu` | ce qui se joue : « 1 PV, et je tente quand même » | tout chiffre figure dans la vidéo |
| `question` | une question que la vidéo tranche | contient « ? » |
| `citation` | les mots exacts du streamer, entre « » | la citation figure mot pour mot dans la transcription |
| `chiffre` | un chiffre ou une durée réellement présents | porte un chiffre, présent dans la vidéo |
| `retournement` | l'instant où ça bascule, sans dire vers quoi | — |
| `reaction` | la réaction du streamer, sans dire ce qui la provoque | — |

Sans passerelle, les gabarits (`TITLE_TEMPLATES`, par type de moment, dans les six langues (§ 1 b), à la première
personne ou sans sujet) donnent `enjeu`, `question` et `retournement` ; la `citation` (`best_quote` : le
passage le plus parlant, 2 à 12 mots, sans juron quand il y en a un autre ; une transcription brute, sans
ponctuation, est coupée aux majuscules) et le `chiffre` ne sortent que si la transcription les porte.

**Classement** (`title_score`, `rank_titles`) — déterministe et explicable : mêmes entrées, même ordre.
Le modèle rend 6 candidats (`TITLE_CANDIDATES`) ; ils sont classés AVEC ceux des gabarits ; les trois
meilleurs restent, le premier est le choix par défaut. Chaque titre porte sa note et ses raisons
(`material(...)["titles"][i]["score"]`, `["why"]`, clés de `TITLE_POINTS`). Les variantes d'un post
ainsi classées portent `variants["ranked"] = True` : l'écran ne dit « la première est la mieux notée »
(`app.post.variantes_classees`) que pour elles ; un post écrit avant le classement garde l'ancien texte
d'aide (`app.post.variantes_aide`). Les critères :

| Critère | Points | Ce qu'il lit |
| --- | --- | --- |
| `longueur_cible` / `longueur_proche` | +3 / +1,5 | 25 à 45 caractères / 18 à 24 ou 46 à 60 (`TITLE_TARGET`, `TITLE_SOFT`) |
| `trop_court` / `trop_long` / `bien_trop_long` | −2 / −2 / −4 | moins de 12 / 61 à 80 / plus de 80 |
| `concret` / `tres_concret` / `moment_precis` | +2 / +3 / +4 | un, deux, trois mots pleins du moment : transcription, ce qu'on voit, titre du live, jeu |
| `citation_pleine` | +2 | titre fait des seuls mots du streamer, avec au moins deux mots pleins (sinon rien : une citation creuse ne vaut que sa longueur) |
| `deux_temps` | +1 | la situation, puis ce qui se joue (« Plus une potion, et le boss arrive ») |
| `question` / `suspens` | +0,5 | une question / « … » final ou mot qui laisse la suite ouverte (`TENSION`) |
| `chiffre` | +1 | un chiffre (déjà vérifié par `dishonest`) |
| `voix_je` | +0,5 | première personne |
| `voix_tiers` / `il_ambigu` | −4 / −1,5 | « le streamer », « le joueur », le pseudo, « Il… » en tête / « …, et il tente » |
| `fin_racontee` | −3 | le titre dit le résultat (`SPOILERS` : « je gagne », « ça finit en… », « enfin ») |
| `exclamation` / `exclamations` | −1 / −2 | un / plusieurs points d'exclamation |
| `emoji` | +0,5 | exactement un émoji |
| `gros_mot` | −50 | § 3 c |

Les poids suivent l'étude des Shorts de streamers (`voilaclip-dev/notes/veille-streamers.md` § 2.1) : c'est le
moment, compris en une seconde, qui compte — d'où le poids des mots concrets et de la longueur ; la question,
le suspens et la première personne, sans avantage mesuré, ne font que départager. À note égale, l'ordre
d'arrivée tranche (le modèle avant les gabarits). Pour offrir de vraies variantes, un titre d'une formule pas
encore prise passe devant un titre mieux noté de moins de `FORMULA_MARGIN` (1 point).

### 3 b. Mesure avant / après

`python -m scripts.essai_accroches` (machine de développement, clé d'essai, 150 appels au plus, jamais de
`temperature`) compare l'ancien rédacteur (le fichier du commit `--base`, lu par `git show`) et le nouveau,
par gabarits et avec le modèle, sur les vrais moments d'une copie de recette (hors dépôt) et les moments
fictifs de `scripts/seed_demo.py` : tableau des titres (défaut, longueur, voix, gros mots, fin racontée) et
duel à l'aveugle jugé par le modèle, ordre tiré au sort. Sorties dans `data/essai-accroches/` (ignoré).
Résultat du 15/11/2026 (10 moments : 4 réels, 6 fictifs) :

| Mesure | Ancien | Nouveau |
| --- | --- | --- |
| Avec le modèle : longueur médiane du titre par défaut | 50 | 36 |
| Avec le modèle : titre par défaut dans la cible 25–45 | 2 / 10 | 10 / 10 |
| Avec le modèle : description à la troisième personne | 10 / 10 | 0 / 10 |
| Avec le modèle : légende TikTok collée (accroche et suite sans ponctuation) | 10 / 10 | 0 / 10 |
| Par gabarits : gros mot dans le titre par défaut | 2 / 10 | 0 / 10 |
| Par gabarits : description à la troisième personne | 5 / 10 | 0 / 10 |
| Avec le modèle : duel « lequel donne envie de regarder ? » (20 jugements) | 14 | 6 |
| Par gabarits : même duel (10 moments, 2 titres identiques) | 4 | 4 |

Le duel reste en faveur de l'ancien rédacteur (6/14, puis 8/12 et 6/14 après deux retouches de la consigne) :
le juge — le modèle lui-même — préfère des titres plus longs et plus racontés. Avec une cible essayée à 40–55
caractères (`--cible 40,55`), le duel revient près de l'égalité (9/11). La cible du produit reste 25–45,
celle de l'étude (médiane 32 sur 9 222 titres réels) : un juge automatique n'est pas le public. À trancher
par une mesure sur de vraies publications dès qu'il y en a.

### 3 c. Gros mots

`copywriter.PROFANITY` (les six langues, § 1 b ; `PROFANITY_SHARED` pour les jurons anglais passés dans le français
des lives) ; `profane(texte, lang)` cherche des mots entiers, sans accents ni casse. Un titre qui en porte un
perd 50 points : il n'est **jamais le choix par défaut** et ne reste parmi les variantes que s'il n'y a pas
assez d'autres titres (les gabarits en donnent toujours trois). Le streamer reste libre d'écrire ou de garder
un tel titre : rien n'est bloqué, YouTube porte seulement un conseil (`conseil_gros_mot` dans
`check_fields(conseils=True)`, et une ligne sous le titre). La même garde vaut pour les mots choisis d'office
pour l'accroche incrustée et le nom du short (`merge`) et pour la première image et les miniatures
(`thumbnail.thumb_texts`) ; les mots que le streamer saisit lui-même (`intro_words`) sont les siens.

## 4. Rédaction

`copywriter.write_posts(brief, networks=POST_NETWORKS, *, gateway=True) -> {réseau: champs}`

- **un seul appel** à la passerelle pour tous les réseaux (`LLM_MODEL` de la configuration, réponse
  `json_object`, **jamais de `temperature`**), dans la langue des posts (`brief.lang`, une des six, § 1 b) ; la consigne
  (`POSTS_SYSTEM`) demande 6 titres : concrets d'abord (les mots du moment), dans la voix du streamer, en
  boucle ouverte (la situation, puis ce qui se joue, jamais la fin), 30 à 45 caractères, sobres ;
- la réponse passe par une **liste blanche** (`material`) : `titles`, `summary`, `captions`,
  `keywords`, `hashtags` ; toute autre clé est jetée, chaque texte passe par `dishonest` (rien d'inventé),
  et le résumé comme les légendes par `about_streamer` (jamais « le streamer », jamais « il ») ;
- le **titre du live** (`Source.title`, écrit par le streamer) entre dans le contexte et compte comme
  matière honnête : ses chiffres, ses mots, le jeu qu'il nomme ;
- sans passerelle, sur toute panne, ou sur une réponse inutilisable : posts complets par gabarits,
  `source = "regles"` ;
- chaque réseau est ensuite mis en conformité (`conform(..., generated=True)`).

`copywriter.Brief` : `game_key`, `labels`, `transcript`, `description` (avis du moment), `streamer`,
`lang`, `hooks` (accroches validées du short), `links` ({réseau: ligne du lien suivi}), `next_live`,
`channel`, `live_title`, `game_name`, `game_short`, `game_tags`, `serie_prefix`, `serie_tags`, `seed`.
`posts.brief_for(s, short, serie=None)` le remplit depuis la base.

**Jeu reconnu dans le titre du live.** Quand la vidéo est en mode générique, `brief_for` cherche le jeu dans
`Source.title` avec `jeux_connus.in_title` : seulement un jeu de la liste `jeux_connus.KNOWN` — un nom entier
partout dans le titre (« Elden Ring »), un nom court ou ambigu seulement s'il occupe seul un morceau du titre
(« … | ISAAC », « [LOL] … »), jamais quand deux jeux y figurent. « lol » et « wow », qui sont aussi des
exclamations, ne comptent que posés comme une étiquette (crochets, parenthèses, hashtag, « | », « / », « - ») :
« Je meurs encore ! LOL » ne nomme aucun jeu. Le jeu reconnu donne le nom à écrire, les
hashtags et les mots-clés ; sinon rien n'est inventé (hashtags généraux). Un jeu réglé à la main l'emporte.

**Le jeu dans le titre YouTube : le nom court du streamer.** `copywriter.youtube_title` met le jeu en tête du
titre YouTube quand il y manque et que le tout tient dans les 60 caractères visés. Quand le streamer a écrit
le jeu sous un nom court dans le titre de son live (« … | ISAAC », « [LOL] ranked », « Silksong, enfin »),
c'est CE nom qui s'écrit, dans l'écriture de la liste : « Isaac : 6ème coup, je cherche encore un item », et
non « The Binding of Isaac : … » (`jeux_connus.written_short(titre, jeu)` → `Brief.game_short` →
`Brief.title_game`). Il n'est ajouté que s'il manque : un titre qui dit déjà « Isaac », où que ce soit, ou le
nom entier dans ses premiers caractères, reste tel quel (`copywriter.names_game`). Le nom entier reste dans
la description, les mots-clés (le premier) et le hashtag ; le conseil « place le jeu au début du titre » suit
le nom court (`Post.options["keyword"]`). Quand le titre du live ne porte que le nom entier (« Soirée Baldur's
Gate 3 »), rien ne change : le nom entier, s'il tient. Longueur visée inchangée : 25 à 45 caractères, 60 au plus.

Autres fonctions utiles : `conform(network, fields, *, lang, generated, sponsored, partner) ->
(champs, corrections)`, `check_fields(network, fields, *, lang, sponsored, partner, keyword,
conseils) -> [écarts]`, `compose_text(network, fields, *, lang, sponsored, partner) -> str`,
`clean_hashtags`, `clean_keywords`, `weighted_len` (longueur comptée comme sur X).

## 5. Moteur — `voilaclip/posts.py`

```python
posts.ensure(s, short, networks=None, *, gateway=True) -> list[Post]
posts.regenerate(s, post, *, keep_edits=True, gateway=True) -> Post
posts.apply_edit(s, post, **champs) -> list[str]        # corrections faites, en phrases
posts.check(post, *, lang=None, conseils=False, publication=False) -> list[str]
posts.validate(s, post) -> list[str]                    # [] : le post passe à « valide »
posts.payload(post) -> dict
posts.set_sponsored(s, short, sponsored, partner="") -> list[Post]
posts.attach_serie(s, post, serie_ou_None) -> Post
posts.cover_for(short, moment, index=None) -> dict
posts.short_time(moment, t_source, duration=0.0) -> float
posts.save_lives(s, account, channel_url, next_live) -> list[str]   # champs refusés ([] : enregistré)
posts.live_call(account, network="youtube", lang="fr") -> str       # l'appel au live tel qu'il s'écrira
posts.refresh_cta(s, account) -> int                                # posts pas encore validés mis à jour
posts.request_rewrite(s, short, rows) -> bool                       # § 5 b
posts.rewrite_short(s, short, *, gateway=True) -> str               # § 5 b
```

- **`ensure`** crée les brouillons qui manquent (les cinq réseaux par défaut) et complète un champ
  resté vide, sans écraser ce que le streamer a modifié. Un seul appel de rédaction, et seulement
  s'il y a quelque chose à écrire. La passerelle peut prendre jusqu'à 90 s : depuis une page, passer
  `gateway=False` (gabarits, immédiat) ; l'appeler avec la passerelle depuis le worker.
- **`regenerate`** réécrit un post ; les champs corrigés par le streamer restent, sauf
  `keep_edits=False`. La couverture et les options restent toujours.
- **`apply_edit`** accepte `title`, `caption`, `description`, `keywords`, `hashtags` (liste, ou texte
  séparé par des espaces ou des virgules), `first_comment`, `cta`, `cover` (numéro de miniature),
  `title_choice` (« A », « B », « C » : le titre et le début de la légende suivent), `options`
  (fusionné : `sponsored`, `partner`, `tiktok`). Il revalide les règles du réseau et rend ce qu'il a
  corrigé. Un champ renvoyé tel quel par le formulaire n'est pas compté comme modifié. Un post
  validé qui change repasse à « prêt ». Un champ inconnu lève `ValueError`.
- **`check`** rend les écarts aux règles, en phrases (français ou anglais : la langue de l'écran ; une autre langue d'écran les lit en anglais).
  `conseils=True` ajoute les longueurs visées ; `publication=True` ajoute ce que seul le streamer
  peut donner : sur TikTok, l'aperçu confirmé, l'accord exprès, et le choix des commentaires, duos et
  collages (jamais décidés à sa place).
- **`payload`** rend ce qu'un publicateur doit envoyer, sans relire la base :

```python
{"network": "youtube",
 "title": "…",              # YouTube et Facebook ; "" ailleurs
 "text": "…",               # texte ENTIER, déjà assemblé : à envoyer tel quel
 "hashtags": ["#shorts", …],   # déjà dans `text` ; donnés à part pour information
 "keywords": ["Fortnite", …],  # YouTube ; [] ailleurs
 "first_comment": "Ma boutique : https://…/l/abc?s=youtube&c=<short>",   # "" sur TikTok
 "cover_time_s": 12.5,      # secondes DU SHORT ; None sans miniature
 "cover": {"landscape": "comptes/…/x-miniature-0.jpg", "vertical": "…-v.jpg"},
 "options": {"sponsored": False, "partner": "", "tiktok": {…}}}   # "tiktok" seulement pour TikTok
```

### 5 b. Shorts anciens : une réécriture, jamais de boucle

Un short ancien reçoit ses posts à l'ouverture de sa page, par gabarits (immédiat). Si la passerelle est
réglée, `posts.request_rewrite` demande alors UNE réécriture par le modèle en tâche de fond : tâche « posts »
de charge `{"short_id": …}`, dédoublonnée par `posts:short:<id>`, exécutée par `pipeline.rewrite_post` →
`posts.rewrite_short` (un seul appel de rédaction pour tous les réseaux du short). La tentative est notée sur
chaque post AVANT la mise en file (`options["reecriture"] = {"etat": "demandee", "le": …}`), puis « faite » ou
« echec » : un post qui porte cette note n'est plus jamais remis dans la file, même si la passerelle était en
panne. Ne sont concernés que les posts `source = "regles"`, jamais tentés, pas encore validés, et dont le
streamer n'a pas retenu lui-même une variante de titre (B ou C) ; ce que le streamer a corrigé reste ; un post
validé ou dont une variante a été retenue entre-temps ne bouge pas. Si la passerelle ne rend rien d'utilisable,
la note est « echec » et le brouillon vient des gabarits d'aujourd'hui : il remplace quand même le texte
d'anciens gabarits (juron choisi d'office, description à la troisième personne). La page le dit tant que la
demande a moins de dix minutes (`rewrite_pending`, `app.post.reecriture`). Si la demande elle-même échoue
(file de tâches, base), la page s'affiche avec les seuls posts déjà en base.

Ne sont PAS réécrits d'eux-mêmes : les posts d'avant ce lot déjà écrits par le modèle (`source =
"assistant"` : titres plats, description à la troisième personne) — « Régénérer » les refait un par un —, et
les posts par gabarits d'un espace sans passerelle réglée.

**Instant de couverture.** `Short.thumbs[i]["t"]` est un temps de la SOURCE. `cover_for` le convertit
en temps du short (`short_time` : `t − début du moment` ; pour un extrait du direct, depuis le début
de l'extrait ; pour une compilation, en suivant le plan de montage — morts à vitesse 1,3, carton de
1,8 s). Les miniatures faites par `thumbnail.make_variants` portent déjà `t_short`, qui est alors pris
tel quel.

## 6. Séries et créneaux

Fonctions pures (aucune base), instants rendus en UTC :

```python
posts.serie_slots(rule, after=None, count=5, tz="Europe/Paris") -> list[datetime]
posts.next_free_slot(network, taken=(), after=None, *, tz, hours=None,
                     max_per_day=2, min_gap_minutes=180) -> datetime | None
posts.week_plan(shorts, networks, start=None, *, taken=(), tz, days=7,
                max_per_day=2, min_gap_minutes=180, hours=None) -> list[dict]
```

- l'heure d'une série est celle **de la montre du compte**, été comme hiver (`zoneinfo`) ; une heure
  qui n'existe pas la nuit du passage à l'heure d'été tombe une heure plus tard ; sans base des
  fuseaux sur la machine (Windows), la règle européenne est codée pour les fuseaux d'Europe de
  l'Ouest (`_EuZone`, vérifiée contre `zoneinfo` sur trois ans) ;
- `taken` = `[(réseau, instant)]` déjà programmés ou partis. Le plafond se compte par **jour local**
  et par réseau ; l'espacement minimal vaut entre deux publications d'un même réseau ;
- `next_free_slot` prend la première des heures conseillées (`SLOT_HOURS`, par réseau) qui respecte
  les deux ;
- `week_plan` donne aux shorts au plus fort potentiel (`Short.score`, ou des couples
  `(identifiant, potentiel)`) les meilleurs créneaux de chaque réseau (`HOUR_WEIGHTS` × `DAY_WEIGHTS`)
  et rend `[{"short_id", "network", "at", "local", "quality"}]`. Un short qui ne trouve plus de place
  dans la semaine n'y figure pas. `SLOT_HOURS`, `HOUR_WEIGHTS` et `DAY_WEIGHTS` sont des valeurs de
  départ, pas une mesure : à remplacer par la meilleure heure apprise du compte quand elle existe.

Avec la base : `posts.taken_slots(s, account_id, since)`, `posts.next_slot(s, account, network,
after)`, `posts.serie_next(s, serie, count, after)`, `posts.plan_week(s, account, networks, start)`
(shorts `approved`, fuseau et plafonds du compte). Ce sont des **propositions** : rien n'est programmé.

## 7. Miniatures — `voilaclip/media/thumbnail.py`

```python
thumbnail.make_variants(src, out_dir, stem, *, peak, start, end, hooks, transcript="", description="",
                        cam_box=None, fullcam=False, action_x=0.5, count=3, lang="fr", expression=True,
                        size=(1280, 720), to_short=None, rel=None) -> list[dict]     # entrées de Short.thumbs
thumbnail.pick_shots(src, peak, start, end, *, cam_box=None, fullcam=False, count=3, expression=True) -> list[Shot]
thumbnail.thumb_texts(hooks, transcript="", description="", *, lang="fr", count=3) -> list[str]
thumbnail.thumb_words(hook, evidence=None) -> str          # un groupe de mots complet, ou « »
thumbnail.compose_variant(frame, text, style, *, face=None, cam_box=None, action=None, action_x=0.5,
                          fmt="landscape", game=None, game_action=None) -> (image, mise_en_page)
thumbnail.compose_vertical(frame, text, *, face=None, cam_box=None, action=None, action_x=0.5,
                           mode=None) -> (image, mise_en_page)   # « split », « face » ou « game »
thumbnail.compose_landscape(frame, text, *, face=None, cam_box=None, action=None, action_x=0.5, mode=None,
                            side="right", anchor="bottom", game=None, game_action=None) -> (image, mise_en_page)
thumbnail.find_face(image, cam_box=None, fullcam=False) -> dict | None
```

Recette (le vertical suit l'étude des Shorts de streamers, `voilaclip-dev/notes/veille-streamers.md` § 2.4) :

1. **L'image, choisie par l'émotion.** 13 images entre `pic − 1 s` et `pic + 3 s` (la réaction suit
   l'action). Le visage du streamer est cherché par YuNet (le détecteur du dépôt) **dans sa webcam
   seulement** (`cam_box`), ou dans l'image entière pour une source face caméra (`fullcam`) — jamais
   dans l'image du jeu, où un visage serait celui d'un tiers ou d'un personnage. Note d'une image :
   l'émotion lue sur le visage par le modèle du dépôt (`expressions.face_probs`, 70 %), puis la bouche
   ouverte (12 %), la netteté (13 %) et la taille (5 %), qui ne font que départager. Sans ce modèle :
   bouche ouverte 60 %, netteté 25 %, taille 15 %. `expression=False` (réglage « expressions » du
   compte coupé) ne lit ni l'émotion ni la bouche. Sans visage : l'image du pic d'action (mouvement
   60 %, netteté 40 %). Les images retenues sont espacées de 0,4 s. Avec un visage, chaque image retenue
   porte aussi **le jeu à l'instant de l'action** (`Shot.game`, `game_action`, `game_t`) : l'image de la même
   fenêtre où le jeu bouge le plus, webcam masquée — la règle des sources sans visage. Le paysage montre
   ainsi la réaction d'un côté et l'action de l'autre : deux instants du même moment, tous deux dans le short.
2. **Le texte : un groupe de mots complet.** Les mots viennent des accroches validées du short
   (`Short.variants["hooks"]`) ; celles dont tous les mots s'entendent ou se voient dans le short passent
   en tête. `thumb_words` en tire 2 à 4 mots qui se suffisent, pris tels quels (ses mots, dans l'ordre,
   d'un seul tenant) : le début de l'accroche, sinon le début d'une de ses propositions, sinon sa fin.
   Jamais une phrase tronquée : pas de fin sur un mot-outil, un auxiliaire ou « être » (« LE PATRON VA
   ÊTRE »), pas de négation coupée (« IL NE FALLAIT »), pas de coupe au milieu d'un groupe (« AU BOUT |
   DU SUSPENSE »). Une accroche dont aucun groupe ne se suffit est **refusée** ; de même si elle porte un
   chiffre absent de la transcription et de l'avis. S'il manque une accroche : le passage le plus parlant
   de la transcription, puis des mots neutres (`RESERVE` : « REGARDE ÇA »…).
3. **La composition verticale** (1080×1920, `compose_vertical`) — couvertures et première image :
   - le visage **gros et haut** : la caméra recadrée SUR LE VISAGE, 35 à 45 % de la largeur (40 % visés),
     centre entre 25 et 30 % de la hauteur, centré ; plus de vignette posée en bas. Là où la webcam ne
     remplit pas le cadre, son propre flou, fondu ;
   - les mots **à la jonction caméra / jeu** (38 à 50 % de la hauteur ; deux lignes débordent d'un rien),
     86 % de la largeur au plus, jamais sur les yeux ni la bouche ; en Anton, **blancs à contour noir**
     de 10 à 16 px, **un seul mot en jaune** (le dernier mot plein) ; lettres de 115 px au moins pour un
     texte court ; le corps est le plus grand qui tient, jamais coupé ;
   - le jeu à l'instant de l'action sous la jonction, cadré sur l'action, **éclairci plutôt que saturé**
     (un jeu sombre remonte vers une luminance de 92) ; ni flèche ni cercle ;
   - rien d'important dans les **8 % du haut ni dans le quart bas** (`SAFE_VERTICAL`).
4. **Trois variantes réellement différentes** (`V_MODES`) : A « split » — visage en haut, jeu en dessous,
   mots à la jonction ; B « face » — le visage partout (44 % de la largeur), le jeu en fond flou, les
   mots sous le menton (55 à 65 %) ; C « game » — le jeu seul, les mots au même endroit. Chacune prend
   une autre accroche et, quand il y en a, une autre image. Source face caméra : toujours « face ».
5. **Le paysage** (1280×720, la miniature envoyée à YouTube, `compose_landscape`) suit la même logique,
   couchée. Il s'affiche souvent en 168×94 : tout y est pensé pour cette taille.
   - A « split » — la caméra recadrée SUR LE VISAGE (plus de vignette dans un coin) sur **une moitié** de
     l'image (47 %, à droite) : le visage, du front au menton, prend 44 à 50 % de la hauteur, **tête
     entière, yeux dans le tiers haut** (30 à 33 %) ; de l'autre côté **le jeu à l'instant de l'action**,
     cadré sur l'action, éclairci plutôt que saturé ; les mots sur le jeu ;
   - B « face » — le visage encore plus gros (50 à 55 % de la hauteur) à gauche, le jeu flou et assombri en
     fond, les mots à droite ; source face caméra : toujours ce mode, l'image recadrée sur le visage (jamais
     plus petite que le cadre ; une source plus étroite que lui — verticale, 4:3 — n'en remplit la largeur
     que si le visage reste sous 70 % de la hauteur, `L_FACE_MAX` : sinon ses bords flous la prolongent, et
     la tête reste entière) ;
   - C « game » — le jeu plein cadre et les mots. Une webcam y reste à sa place, entière, comme dans le
     live : les mots vont à l'opposé, jamais dessus (devant une grande webcam, leur zone s'arrête avant
     elle ; sans aucune place lisible, pas de mots). Sans visage (pas de caméra) : ce mode pour les trois
     variantes, **sans vide**, avec trois images et trois places des mots (gauche, droite, gauche) ;
   - **les mots** : ceux du vertical (2 à 4, jamais tronqués, jamais un mot coupé, blancs à contour noir de
     10 à 22 px, un seul en jaune), le plus gros corps qui tient, sur une à trois lignes (la troisième
     seulement quand elle donne des lettres plus hautes) ; lettres de 86 px au moins pour un texte court
     (12 % de la hauteur, 11 px en 168×94 ; 150 à 200 px le plus souvent) ; un voile sombre et fondu derrière
     eux ; ils s'écartent de la zone d'action quand ils la couvriraient ;
   - **jamais de mots sur le visage, rien d'important dans le coin bas droit** où YouTube écrit la durée
     (`stamp_rect` : à partir de 66 % de la largeur et de 76 % de la hauteur) ; marge de 3 % sur les côtés
     et de 5 % en haut et en bas ;
   - là où la webcam ne remplit pas sa moitié, elle est prolongée par ses propres bords, flous (pas de
     bande étrangère sous les épaules) ; elle est prise sans son liseré (2,5 % par bord) ; un visage sombre
     est éclairci (luminance sous 100 → 112) ; ni flèche, ni cercle, ni bordure.
   Contrôle visuel : `vc py -m scripts.planche_paysage` → `data/essai-miniatures/paysage/` (treize cas : avec et
   sans visage, petite et grande webcam, face caméra (aussi en gros plan et verticale), mots courts et longs,
   jeu sombre et clair ; chaque image en
   1280×720, les planches à demi-taille, `vignettes.jpg` à 168×94 avec une pastille de durée, `zones.jpg`).

**Ce que YouTube reçoit.** Après l'envoi de la vidéo, `pipeline.publish` pose par `google.set_thumbnail`
(`thumbnails/set`, JPEG) le fichier paysage 1280×720 de la miniature CHOISIE du post (`cover.landscape`,
qualité 90) ; un refus de YouTube (chaîne non vérifiée) n'est pas bloquant, il est noté sur la publication.
Quand la couverture choisie est la première image du short (qui n'existe qu'en vertical), le paysage envoyé
est celui de la miniature choisie du short. Par l'agrégateur, YouTube reçoit le même fichier
(`COVER_FORMAT["youtube"] = "landscape"`) ; TikTok, Instagram et Facebook reçoivent la verticale. L'onglet
YouTube de la page du short montre ce paysage à sa taille de liste (168 × 94), et il suit le choix A/B/C.

La **première image** d'un short (`compose_intro`) est la composition verticale par défaut : « split » avec
une webcam, « face » pour une source face caméra, « game » sans visage. Les mots saisis par le streamer
(`intro_words`) sont les siens ; au-delà de quatre mots, le groupe complet qu'on y trouve.

Entrée de `Short.thumbs` : `landscape`, `vertical`, `t` (source), `text` — les clés lues aujourd'hui
par les gabarits et la publication — plus `key`, `t_short`, `face`, `side` (côté du visage en paysage, « »
quand il n'y est pas recadré), `t_jeu` (instant de l'image du jeu montrée en paysage), `mesures` (couverture
verticale, lue par les conseils), `paysage` (`landscape_measures` : `mode`, `face_h`, `yeux`, `lettre`, `mots`)
et `mark`, `mark_v`, gardés vides (il n'y a plus ni flèche ni cercle). Fichiers `<stem>-miniature-<i>.jpg` et
`<stem>-miniature-<i>-v.jpg`, comme aujourd'hui.

`best_frames(src, peak, start, end, count, size)` et `compose(frame, text, cam_box, out_vertical,
out_landscape, action_x)` gardent leur signature : le montage actuel profite déjà du nouveau moteur
(2 variantes, sans zone d'action).

Essai visuel, sur la machine de développement :
`vc py -m scripts.essai_miniatures` → `data/essai-miniatures/` (images, réductions à 320 px, planches).

## 8. Branchements (faits par le lot « montage » ; écrans : `voilaclip/web/posts.py`)

Le montage fabrique les trois miniatures, la première image et les brouillons de posts ; la publication
n'envoie que le post validé du réseau ; la page du short porte un onglet par réseau, le calendrier les
séries et le plan de la semaine. Le score d'un moment se montre en pourcentage (`posts.percent_of` :
« Potentiel » quand il est mesuré, sinon « Force » — son score rapporté au plus fort moment de la vidéo),
jamais en score brut ; le seuil de publication automatique aussi (`autopublish.percent`). Le tableau
d'origine, pour mémoire :

| Où | Quoi |
| --- | --- |
| `pipeline.render_short`, miniatures | remplacer la boucle `best_frames` / `compose` par `thumbnail.make_variants(path, out_dir, short_id, peak=main_peak, start=main_start, end=main_end, hooks=variants["hooks"], transcript=said, description=…, cam_box=cam_box, fullcam=…, action_x=action_x, expression=<réglage « expressions »>, rel=storage.rel, to_short=…)` : 3 variantes au lieu de 2 |
| `pipeline.render_short`, fin | `posts.ensure(s, sh)` une fois le short prêt (après un re-rendu : les couvertures suivent, les textes modifiés restent) |
| `pipeline.publish`, `_publish_zernio` | lire `posts.payload(post)` du réseau au lieu de `Short.title` / `variants[…][0]` ; ne publier qu'un post `valide` |
| YouTube | `title` → titre ; `text` → description ; `keywords` → tags ; `first_comment` → premier commentaire ; `cover.landscape` → miniature |
| TikTok | `text` → légende ; `cover_time_s × 1000` → `videoCoverTimestampMs` ET `cover.vertical` → `videoCoverImageUrl` ; `options.tiktok` → accords et choix ; `sponsored` → `commercialContentType: "brand_content"` |
| Instagram | `text` → légende ; `cover_time_s × 1000` → `thumbOffset`, `cover.vertical` → couverture ; `first_comment` ; `sponsored` → `isPaidPartnership` (liaison par Facebook Login seulement) |
| Facebook | `contentType: "reel"`, `title`, `text`, `first_comment`, `cover.landscape` ou `vertical` en miniature |
| X | `text` ; `first_comment` → un second élément de fil (chaque post est payant, plus cher avec un lien : décision de prix à prendre) ; `sponsored` → `paidPartnership` |
| Écran du short | un onglet par réseau : champs de `apply_edit`, variantes A/B/C (`title_choice`), miniatures A/B/C (`cover`), `check(post, conseils=True)`, case « collaboration commerciale » (`set_sponsored`), accords TikTok, bouton « réécrire » (`regenerate`), « valider » (`validate`) |
| Réglages du compte | `Account.settings["posts"]` : langue, fuseau, prochain live, plafonds ; écran des séries |
| Programmation | `posts.next_slot` à la place de `pipeline.suggest_time` ; `posts.plan_week` pour proposer la semaine |

## 9. Limites connues

- Le détecteur de visage n'a été essayé que sur un personnage dessiné, qu'il ne reconnaît pas
  (l'essai utilise alors la position connue) : la mesure de la bouche ouverte reste à regarder sur
  une vraie webcam, avec l'accord du streamer.
- Le paysage n'a été regardé que sur la vidéo d'essai et un personnage dessiné (`scripts/planche_paysage.py`) :
  aucun vrai visage, aucun vrai jeu. Le détecteur ne reconnaît presque jamais ce dessin (sa position connue
  est alors utilisée) : la place des yeux et la tête entière restent à regarder sur une vraie webcam.
- « Le jeu à l'instant de l'action » est l'image où le jeu bouge le plus entre deux images regardées (toutes
  les 0,33 s) : un changement d'écran compte comme une action, un jeu presque immobile n'en a pas de nette.
- En paysage, les mots évitent la zone d'action (un point) mais ne savent pas lire l'écran : ils peuvent
  couvrir un texte du jeu (« VICTOIRE »). Une webcam posée en bas à droite passe, en variante C, sous la
  durée de YouTube. Une source face caméra où le visage remplit déjà plus de la moitié de la hauteur garde
  ce cadrage : les yeux y sont plus bas que le tiers haut.
- YouTube ne montre pas la miniature personnalisée d'un Short partout (le fil des Shorts montre une image
  de la vidéo) : là, c'est la première image du short qui fait l'accroche. Non vérifié sur un vrai compte.
- Une webcam très petite donne un visage très agrandi, donc un peu mou (40 % de la largeur = 432 px).
- La règle du groupe de mots complet est une liste de mots-outils, pas une analyse de la phrase : elle
  peut garder un groupe correct mais faible (« LE MOMENT », « TOUT LE MONDE ») ou, en anglais, un groupe
  ambigu. Elle ne garde jamais une fin en suspens ; le streamer peut toujours écrire ses mots.
- Le contrôle « chaque mot de l'accroche se retrouve dans le short » ne fait que classer les accroches
  (les vraies d'abord) : il ne refuse pas une accroche rédigée (« FOU RIRE ») dont les mots ne sont pas dits.
- Les titres par gabarits restent généraux : ils ne disent que ce que le type de moment permet
  d'affirmer. La citation et le chiffre demandent une transcription.
- Le classement des titres est une règle, pas une mesure de vues : « mot concret » compare des débuts de
  mots, « fin racontée » et « gros mot » sont des listes (un juron déguisé ou mal transcrit passe), « il » en
  tête de phrase est pris pour le streamer même quand c'est un adversaire (le titre est seulement moins bien
  classé ; une description est remplacée par un texte neutre). Le duel du § 3 b ne lui donne pas raison.
- La liste des jeux reconnus dans un titre de live (`jeux_connus.KNOWN`) est courte et tenue à la main.
- Un titre à gros mot ne figure plus parmi les trois variantes (50 points de moins : les gabarits passent
  devant) ; le streamer peut l'écrire lui-même, il reçoit alors le conseil sur YouTube.
- L'appel au live d'un post déjà validé ne suit pas un changement de « Tes lives ».
- `SLOT_HOURS` et les poids des jours sont des valeurs de départ.
