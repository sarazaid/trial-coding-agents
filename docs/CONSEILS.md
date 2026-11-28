# Accompagnement : accès expliqués et conseils

Deux choses, un même but : que le streamer sache ce qu'il donne à VoilaClip, et quoi faire de ses shorts.
Textes : `voilaclip/web/locales/fr.accompagnement.json` et `en.accompagnement.json`. Feuille :
`voilaclip/web/static/css/accompagnement.css` (chargée par les seules pages et partiels du lot). Routes et
globales Jinja : `voilaclip/web/accompagnement.py`.

## 1. Les accès expliqués

Écrans : `/app/connexions` (Twitch, YouTube, TikTok, Instagram, X, Facebook) et, dans `/app/reglages`, les
sections `#direct` (direct depuis OBS) et `#jetons` (jeton de marqueur). Chaque fiche dit : à quoi ça sert,
comment faire pas à pas, ce que VoilaClip peut faire, ce qu'il ne peut pas faire, comment retirer l'accès et
ce que deviennent les données. Gabarit commun : `templates/app/_acces.html` (macro `fiche`).

### Ce qui est affirmé est lié au code

`voilaclip/acces.py` porte trois tables **portée → clé de texte** :

| Table | Portées lues dans | Fiche |
| --- | --- | --- |
| `PORTEES_TWITCH` | `integrations/twitch.py` `SCOPES` | Twitch |
| `PORTEES_YOUTUBE` | `integrations/google.py` `YOUTUBE_SCOPES` | YouTube (liaison directe) |
| `PORTEES_RESEAUX` | `integrations/zernio.py` `SCOPES` | TikTok, Instagram, X, Facebook (service de publication) |

Les lignes « Ce que VoilaClip peut faire » sont produites à partir des portées que le code demande au moment
du rendu (`acces.portees`). Conséquences :

- **ajouter une portée** : `tests/test_acces.py` échoue tant que la table et les textes (fr et en) ne
  l'expliquent pas ; d'ici là, l'écran la montre quand même, telle quelle, avec un avertissement
  (`app.acces.portee_inconnue`) — une autorisation demandée n'est jamais cachée ;
- **retirer une portée** : le même test échoue tant que sa ligne reste dans la table ;
- les portées que l'écran dit « jamais demandées » (clé de stream, écriture dans le chat, gestion de la
  chaîne YouTube, messages privés, publicité…) sont listées dans
  `test_les_autorisations_que_l_ecran_dit_jamais_demandees_ne_le_sont_pas` : en demander une fait échouer
  le test, il faut alors réécrire « ne peut pas » avant de livrer.

D'autres affirmations sont vérifiées par le même fichier de tests : le jeton de marqueur n'ouvre que
`POST /api/markers` ; le code Twitch n'écrit rien chez Twitch (hors jetons OAuth et abonnement aux
événements) ; la liste fermée des routes du service de publication n'a ni suppression de post, ni messages ;
la lecture du flux du direct est toujours refusée ; les durées dites à l'écran sont celles du serveur
(`CHAT_RETENTION_DAYS`, `SOURCE_RETENTION_DAYS`, `recordDeleteAfter` de `deploy/mediamtx.yml`).

### Couper la clé du direct

`POST /app/reglages/direct/couper` (`live.cut_stream_key`) efface l'empreinte de la clé sans en créer une
autre : `live.authorize` refuse alors toute publication. Le chemin est gardé pour la prochaine clé. Un envoi
déjà accepté n'est pas interrompu (le serveur de réception n'authentifie qu'à la connexion) : l'écran le dit.

### Ce que les fiches disent parce que c'est ainsi aujourd'hui

À relire si le code change (voir aussi le compte rendu du lot) :

- délier un compte efface l'autorisation de notre base ; elle n'est pas révoquée chez Twitch ni chez Google
  (la fiche le dit et donne le chemin du menu pour le faire depuis le réseau). Tant qu'elle n'est pas retirée
  chez Twitch, ses événements de chat arrivent encore : `api.handle_event` les jette, rien n'est enregistré
  (`test_twitch_delie_le_chat_recu_n_est_plus_enregistre`) ;
- un short PROGRAMMÉ sur YouTube (liaison directe) est envoyé tout de suite, en privé, avec sa date
  (`pipeline.schedule_publication`, `google.build_metadata`) : délier ne l'annule pas, YouTube le publiera, et
  nos portées ne permettent ni de le supprimer ni de changer sa date. La fiche le dit
  (`test_un_short_programme_sur_youtube_part_tout_de_suite_en_prive`) ;
- `youtube.upload` couvre aussi le filigrane des vidéos et l'envoi d'une image de bannière, `youtube.readonly`
  la lecture de tout le compte (documentation de l'API YouTube, relue le 15/11/2026) : la fiche le dit, le
  code n'appelle aucune de ces routes (`test_youtube_n_a_aucun_appel_de_suppression`) ;
- `user:bot` et `channel:bot` ne suffisent pas pour écrire dans le chat : Twitch exige `user:write:chat`
  (documentation Twitch, relue le 15/11/2026), que le test des portées « jamais demandées » surveille ;
- le chat est lu dès qu'un message arrive, en live ou non (abonnement `channel.chat.message`) ;
- se connecter à VoilaClip avec Twitch relie de nouveau la chaîne (la connexion demande les mêmes portées) ;
- `channel:read:subscriptions` est demandée et n'est lue par aucun code ;
- l'écran d'autorisation des réseaux reliés par le service de publication porte le nom de ce service : la
  fiche le dit sans le nommer.

## 2. Les conseils

### La bibliothèque

`voilaclip/assets/conseils.json` : les 29 conseils de la veille du 15/11/2026 (`id`, `condition`, `source`,
inchangés), plus `famille` (titres, couvertures, montage, rythme, resultats) et `force` (1 à 5, lue dans la
« Force » de chaque source : sert au classement). Ce que la personne lit est dans les dictionnaires, dans les six
langues (depuis le 15/11/2026 ; le français et l'anglais d'origine repris tels quels) :
`app.espace2.conseil.<id>.seuil`, `.mesure` (libellé de la valeur mesurée, `{valeur}`) et `.texte` (le conseil,
`{valeur}` facultatif). Aucune chaîne tierce n'est nommée ;
la phrase de preuve est celle des textes (« chez les streamers que nous avons étudiés… »). Les titres courts
de chaque conseil sont dans les dictionnaires (`app.conseils.titre_de.<id>`).

### Trois états, rien de deviné

`voilaclip/conseils.py` calcule chaque condition sur les données de l'espace (`charger` puis `mesurer`) :

- **à faire** : condition vraie ; le conseil s'affiche avec la valeur mesurée ;
- **bon** : condition mesurée et fausse ; la mesure s'affiche, pas le conseil ;
- **pas encore mesurable** : la donnée n'existe pas, ou l'échantillon est trop petit ; l'écran dit ce qui
  manque (`app.conseils.manque.<raison>`). Une mesure absente ne vaut jamais zéro ni « bon ».

Une règle qui échoue sur une donnée inattendue ne fait tomber ni les autres ni la page : son conseil passe
« pas encore mesurable » (`manque.erreur`) et l'erreur va au journal. Un short programmé sur YouTube est noté
« publié » à sa date à venir : `charger` ne le compte pas tant que cette date n'est pas passée.

Échantillons minimaux : 5 shorts publiés avant tout jugement sur les titres et les durées (règle de la
veille) ; 5 couvertures mesurées ; 5 moments gardés sur 30 jours ; les seuils propres à un conseil sont ceux
de la bibliothèque (20 shorts gardés, 5 vidéos analysées, 10 ou 20 shorts avec leurs vues…).

| Conseils | Données lues |
| --- | --- |
| titres (longueur, mots, « ! », émojis, hashtags, capitales, nom du jeu) | titre de la dernière publication des 20 derniers shorts publiés ; mêmes définitions que l'étude (`mesurer_titre`) |
| `nom_du_duo` | liste `duos` des réglages de l'espace (pas encore d'écran pour la saisir : pas mesurable), transcription des moments gardés sur 30 jours |
| `titre_traduit` | chaîne YouTube reliée, shorts publiés sur YouTube |
| `reaction_dans_titre`, `expression_neutre` | `Moment.emotion`, `Moment.avis["visage"]` des shorts gardés sur 30 jours |
| `visage_petit`, `visage_en_bas`, `couverture_sombre` | `mesures` de la couverture des 10 derniers shorts montés (`face_w`, `face_cy`, `luma`) |
| `couverture_sans_visage`, `pas_de_camera` | `face` de la couverture, `analysis["webcam"]` des vidéos, zone de caméra réglée à la main (`webcam_box`) |
| `accroche_longue` | mots de l'accroche de la couverture |
| `miniature_par_defaut` | `Short.thumb_choice` des 20 derniers shorts gardés, et couverture changée dans un post (`"cover"` dans `Post.edited`) |
| `sous_titres_coupes` | aucune donnée : le montage ne note pas s'il a dû se passer de sous-titres |
| `ouverture_tardive` | place du pic dans le moment, première image posée ou non |
| `short_trop_court`, `short_trop_long` | `Short.duration` des 20 derniers shorts publiés |
| `rythme_faible`, `silence`, `trop_tot_pour_juger` | dates de publication, shorts validés en attente |
| `un_short_porte_tout`, `gagnant_chez_toi` | vues relevées des publications ; pour le gagnant, shorts publiés depuis 7 jours au moins, « récent » = moins de 60 jours |

### La couverture mesurée

La couverture d'un short est sa **première image** quand il s'ouvre dessus (c'est elle que les réseaux
montrent par défaut), sinon la miniature choisie ; sur la page du short, c'est celle du post du réseau ouvert.
Au montage, `media/thumbnail.cover_measures` relève sur l'image verticale la largeur du visage (part de la
largeur), la hauteur de son centre et la luminance moyenne : clé `mesures` de chaque miniature
(`Short.thumbs`) et de la première image (`Short.variants["intro"]`). Les shorts montés avant cette mesure
n'en ont pas : leurs conseils de couverture restent « pas encore mesurables » jusqu'au prochain montage.

### Affichage

- **Tableau de bord** (`templates/app/_conseils_tableau.html`, une ligne d'include, sous « À valider » : les
  shorts à valider restent en premier) : les 3 conseils à faire les plus utiles (`a_montrer` : force
  décroissante, puis ordre de la veille), chacun avec sa valeur, un lien pour agir et « J'ai compris ». Le
  lien de la première image ouvre le short à corriger quand le réglage de l'espace est déjà actif, sinon les
  réglages.
- **Page du short** (`_conseils_short.html`, une ligne d'include) : les conseils propres à ce short
  (`mesurer_short`), avec leurs textes (`app.conseils.short.<id>`). Mêmes seuils, appliqués à un seul short ;
  « trop court » : moins de 15 s. Les conseils de titre jugent le titre du post du réseau ouvert, et ne
  s'affichent pas sur un réseau sans titre. Un short publié ne reçoit que « un short sort du lot ».
- **`/app/conseils`** (menu « Conseils ») : les 29 conseils et leur état.

« J'ai compris » range le conseil pour tout l'espace (`Account.settings["conseils"]["ranges"]`). Un conseil
rangé revient au bout de 30 jours si sa condition est toujours vraie (règle de la veille : pas deux fois le
même en 30 jours), sauf `titre_traduit`, dit une seule fois. « Remettre » le ressort tout de suite.

### Ajouter ou changer un conseil

1. l'écrire dans `assets/conseils.json` (tous les champs, fr et en) ;
2. écrire sa règle dans `conseils.py` et l'inscrire dans `REGLES` (le test compare les deux listes) ;
3. son titre court (`app.conseils.titre_de.<id>`), et s'il vaut pour un short seul, son texte
   (`app.conseils.short.<id>`) et sa ligne dans `mesurer_short` ;
4. un test sur des données construites dans `tests/test_conseils.py` (classe `Espace`).

Vérifications : `vc test -q tests/test_conseils.py tests/test_acces.py`, `vc py -m scripts.i18n verifier`.
