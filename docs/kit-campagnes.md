# VoilaClip — kit de campagnes (textes prêts, À VALIDER PAR BENJAMIN AVANT TOUT ENVOI)

Écrit le 15/11/2026. Accompagne `croissance.md` (même dossier), qui donne la stratégie, les sources et les
décisions ouvertes. **Rien de ce kit n'est envoyé, publié ni programmé** : ce sont des brouillons.

## Avant d'utiliser un texte : la liste de contrôle

- [ ] Benjamin a relu et validé ce texte précis (et Jérémy, pour tout ce qui le nomme ou paraît sous son nom).
- [ ] Chaque `{champ}` est rempli avec une information **vraie et vérifiée** ; un champ vide = on n'envoie pas.
- [ ] Aucun chiffre d'audience, aucun témoignage, aucune phrase prêtée à Jérémy ou à un client.
- [ ] Aucun nom de fournisseur ni de modèle d'IA ; aucun numéro de téléphone ; aucune adresse e-mail de l'entreprise
      dans le corps (le contact passe par le formulaire du site).
- [ ] Aucune promesse de résultat (« tu vas percer », « + X abonnés ») ; jamais de CPF ; jamais de formation
      promue par Jérémy.
- [ ] E-mails : envoyés par la plateforme d'envoi de la maison, depuis un domaine vérifié, avec désinscription ;
      aucun envoi d'essai vers une vraie boîte, et jamais vers celle de Benjamin.
- [ ] LinkedIn : page d'entreprise ASphere seulement ; sur un profil personnel, c'est la personne qui reprend le
      texte elle-même.
- [ ] Typographie : poser les espaces insécables avant `: ; ? !` à la mise en page.
- [ ] Le site est en bêta fermée, sur invitation : tout lien d'essai est un **lien d'invitation personnel**.

Décision ouverte : ces textes **tutoient** les streamers, comme l'application. Si Benjamin préfère le vouvoiement
pour un premier contact, les trois e-mails du §1 sont à reprendre.

---

## Prospection des streamers : la règle retenue (20/11/2026)

L'outil d'administration `/admin/prospection` (`voilaclip/prospection.py`, `voilaclip/prospection_youtube.py`) sert
le § 1. Sa règle, tirée des conditions des plateformes et du code de Revenue OS : **découverte automatique sur
YouTube seulement, contact validé à la main, Twitch et Kick en saisie manuelle.**

- **YouTube, la seule voie automatique** : l'API officielle (YouTube Data v3), avec une clé à part
  (`YOUTUBE_API_KEY`, dans un projet Google dédié ; absente, l'outil est inerte et le dit). Recherches sur les noms
  d'un jeu de `voilaclip/jeux_connus.py` (GTA VI par défaut, `PROSPECTION_JEUX`), lives en cours puis lives des
  7 derniers jours, en France et en français ; 8 recherches par jour au plus (`PROSPECTION_RECHERCHES_JOUR`, sur un
  quota de 100). Jamais la page « À propos » d'une chaîne ni son bouton d'adresse e-mail (captcha), aucune
  aspiration de page.
- **Twitch et Kick : saisie à la main**, depuis la page publique de la chaîne (adresse, spectateurs constatés,
  adresse pro publiée s'il y en a une). Les conditions développeur de Twitch interdisent d'utiliser les données de
  ses API pour démarcher ses utilisateurs : aucun appel à l'API de Twitch pour la prospection, et jamais avec
  l'application Twitch de VoilaClip (une suspension couperait la liaison Twitch du produit).
- **Une adresse n'est retenue que si le streamer l'a publiée pour les contacts professionnels** (« pro »,
  « business », « partenariat », « collab », « contact »… sur sa ligne ou juste au-dessus) ; l'endroit où elle l'est
  est gardé comme preuve. Jamais d'adresse devinée, achetée, ni démasquée (« [at] », « arobase »). Une chaîne
  YouTube sans telle adresse n'est pas gardée.
- **Exclusions d'office** : mineurs probables (âge annoncé, collège, lycée, classes de 6e à 3e…), chaînes
  « conçues pour les enfants », refus du démarchage (« pas de démarchage », « no promo »…), contenus pour adultes,
  structures d'e-sport, clients et anciens clients, adresses et chaînes opposées, chaînes déjà contactées.
- **Contact validé à la main, fiche par fiche** : une personne coche « adresse publiée pour les contacts pro » et
  écrit le **détail vrai** (20 signes au moins) après avoir regardé un passage de ses lives. Sans ces deux gestes,
  rien ne part.
- **Score sur 100** pour classer les fiches : taille (spectateurs constatés, sinon abonnés : 40), régularité des
  lives (25), volume compatible avec une formule (15), besoin de shorts (peu ou pas de Shorts publiés : 20). Ce sont
  des hypothèses, à ajuster sur les réponses.
- **Export vers Revenue OS** : 20 chaînes par semaine au plus, les meilleurs scores d'abord ; les contacts, puis
  une campagne « cold » en **brouillon** par langue et par jeu, avec les e-mails 1 et 3 ci-dessous (deux messages,
  J et J+7, dans la langue de la chaîne), réponses à la main. L'outil n'appelle jamais « préparer » ni « confirmer » :
  le lancement se fait dans Revenue OS, par une personne, après relecture. Clé à part (`REVENUEOS_PROSPECTION_KEY`,
  portées `mail:write` et `mail:read`) et domaine d'envoi de prospection à part (`REVENUEOS_COLD_DOMAIN`, rôle
  « cold ») ; jamais la clé des e-mails du produit. Sans eux, le bouton d'export est désactivé et dit pourquoi.
- **Conservation** : chaque fiche est effacée 30 jours après sa collecte (ou rafraîchie si la découverte retrouve
  la chaîne) ; une opposition ou un premier contact ne laisse qu'une empreinte non réversible, pour ne plus jamais
  écrire. Une opposition dont l'adresse est déjà dans Revenue OS y est désinscrite (sinon l'écran dit quoi
  désinscrire à la main). Une chaîne relue par la découverte qui refuse désormais le démarchage, devient « pour
  enfants » ou retire son adresse pro voit sa fiche écartée, même validée. Aucune donnée de ces chaînes ne sort de
  l'administration. Politique de confidentialité : paragraphe « Prospection des créateurs », dans les six langues.
- **Ce que le message ne peut pas dire** : une campagne Revenue OS ne personnalise que le nom de la chaîne
  (`{company}`). Le détail vrai sert à la validation ; le message dit seulement qu'un passage des lives a été
  regardé (ce que la validation garantit) et nomme le jeu. Pas de lien d'invitation personnel non plus : le
  streamer intéressé répond, et une personne lui envoie son lien.

---

## 1. Séquence de 3 e-mails à des streamers (prospection respectueuse)

**À qui** : un streamer francophone qui affiche sur sa chaîne une adresse **pour les contacts professionnels**.
Pas d'adresse devinée, pas d'adresse personnelle, pas de liste achetée, pas de collecte automatique.
**Combien** : 20 par semaine au plus, chacun écrit pour son destinataire. **Rythme** : J, J+4, J+10, puis plus rien,
pour toujours. Une réponse, même « non », arrête la séquence. Une opposition est notée dans la liste d'opposition.
**Expéditeur** : `Benjamin d'ASphere <{adresse du domaine d'envoi vérifié}>`.
**Condition d'envoi** : avoir regardé au moins un passage d'un live récent de la chaîne. Le champ
`{détail vrai}` ne se remplit pas autrement.

### E-mail 1 (J) — l'offre

**Objet** : 3 shorts tirés de ta dernière VOD, offerts
**Objet (variante)** : {pseudo}, ton live de {jour} en 3 shorts

> Bonjour {pseudo},
>
> Je suis Benjamin, d'ASphere. Nous éditons VoilaClip, un outil français qui repère les moments forts d'un live et
> en fait des shorts verticaux sous-titrés, prêts à poster.
>
> J'ai regardé ton live de {jour} sur {jeu} : {détail vrai — un moment précis, en une phrase}. C'est exactement le
> genre de passage que l'outil sait trouver.
>
> Je te propose un essai simple : tu relies ta chaîne, tu choisis ta dernière VOD, et tu reçois 3 shorts montés,
> avec titre, sous-titres et miniature. C'est offert, sans carte bancaire. Tu les gardes, que tu continues ou non.
>
> Deux choses à savoir :
> - rien n'est publié sans ta validation, et seulement sur les comptes que tu relies toi-même ;
> - je ne te promets ni vues ni abonnés. Je te promets 3 shorts à regarder, et ton avis m'intéresse s'ils sont ratés.
>
> Ton lien d'invitation (valable 30 jours, pour toi seul) : {lien d'invitation personnel}
>
> Bonne continuation pour tes lives,
> Benjamin
> ASphere, éditeur de VoilaClip — {adresse du site}
>
> —
> Pourquoi ce message : ta chaîne {plateforme} affiche cette adresse pour les contacts professionnels, et notre
> outil concerne ton activité de streamer. Je t'écrirai deux fois encore au plus. Pour ne plus rien recevoir :
> {lien de désinscription}, ou réponds « stop ». {raison sociale, forme, adresse du siège, numéro d'immatriculation}

### E-mail 2 (J+4) — comment ça marche, en clair

**Objet** : Ce que l'outil cherche dans ton live

> Bonjour {pseudo},
>
> Un complément à mon message de {jour du premier envoi}, puis je te laisse tranquille.
>
> Ce que VoilaClip écoute et regarde pour trouver un moment : ta voix quand elle monte, les rires, l'emballement du
> chat, ce que le jeu affiche (une élimination, une victoire), et les marqueurs que tu poses toi-même avec `!clip`.
> Il compare tout cela au niveau habituel de TON live : si tu parles fort tout le temps, il ne classe pas tout en
> « moment fort ».
>
> Ce qu'il te rend : des shorts en 9:16, sous-titrés, avec une accroche, un titre et des hashtags que tu peux
> corriger. Chaque short que tu gardes ou que tu refuses lui apprend ce que tu veux.
>
> Ce qu'il ne fait pas : publier à ta place sans ton accord, utiliser une musique ou un extrait qui ne t'appartient
> pas, garder tes vidéos d'origine (elles sont effacées au bout de 7 jours).
>
> Les 3 shorts offerts sur ta dernière VOD tiennent toujours : {lien d'invitation personnel}
>
> Benjamin
> ASphere, éditeur de VoilaClip — {adresse du site}
>
> —
> Tu reçois ce message parce que ta chaîne affiche cette adresse pour les contacts professionnels. Encore un
> message au plus. Pour ne plus rien recevoir : {lien de désinscription}, ou réponds « stop ». {mentions de l'éditeur}

### E-mail 3 (J+10) — le dernier

**Objet** : Dernier message de ma part

> Bonjour {pseudo},
>
> C'est mon dernier message : après celui-ci, tu n'entendras plus parler de moi, sauf si tu me réponds.
>
> Si le moment est mal choisi, l'invitation reste ouverte jusqu'au {date de fin de validité} :
> {lien d'invitation personnel}. Trois shorts sur ta dernière VOD, offerts, sans carte, rien de publié sans toi.
>
> Et si ce n'est pas pour toi, une ligne pour me dire pourquoi m'aiderait beaucoup : trop cher ensuite, déjà
> équipé, pas envie de faire des shorts ? Nous construisons l'outil avec des streamers, et un « non » expliqué
> vaut de l'or.
>
> Bons lives,
> Benjamin
> ASphere, éditeur de VoilaClip — {adresse du site}
>
> —
> Dernier message de cette série. Ta chaîne affichait cette adresse pour les contacts professionnels. Pour être
> retiré dès maintenant de notre liste : {lien de désinscription}, ou réponds « stop ». {mentions de l'éditeur}

**À ne pas faire dans cette séquence** : citer le nombre de spectateurs du destinataire (cela se lit comme un
jugement), citer Jérémy sans son accord écrit, écrire « partenariat » (ce n'en est pas un), relancer par message
privé sur un réseau après un silence.

---

## 2. Infolettre n° 1 des spectateurs de Jérémy (gabarit)

**Envoyée à** : les seules personnes inscrites avec double accord (formulaire, puis clic de confirmation), ayant
déclaré l'âge requis. **Fréquence** : le vendredi. **Validation** : le numéro est relu et validé par Jérémy, puis
par une personne d'ASphere, avant l'envoi. **Expéditeur** : `{nom de la chaîne} <{adresse du domaine d'envoi}>`.

**Objet** : Le Top 3 de la semaine + le live de {jour}
**Texte d'aperçu** : {titre du clip n° 1} — et le rendez-vous de {jour} à {heure}

> # {Nom de la chaîne} — la semaine en 3 clips
>
> ## Le mot de {prénom ou pseudo du streamer}
>
> **[À ÉCRIRE PAR JÉRÉMY — champ laissé vide exprès. Trois lignes, avec ses mots. Personne ne l'écrit pour lui ;
> si le champ est vide le vendredi, ce bloc est retiré du numéro.]**
>
> ## Les 3 meilleurs clips de la semaine
>
> **3. {titre du clip}** — {une phrase qui dit ce qu'on y voit, sans rien exagérer}
> {image de couverture} → Regarder : {lien suivi}
>
> **2. {titre du clip}** — {une phrase}
> {image de couverture} → Regarder : {lien suivi}
>
> **1. {titre du clip}** — {une phrase}
> {image de couverture} → Regarder : {lien suivi}
>
> ## Le prochain live
>
> **{jour} à {heure}** sur {plateforme} : {jeu et programme, en une phrase}.
> → Être prévenu au début du live : {lien suivi vers la chaîne}
> Les autres rendez-vous de la semaine : {jour, heure} · {jour, heure}
>
> ## À vous
>
> {une question à laquelle on répond en un clic ou d'un mot : le prochain jeu, le défi de la semaine}
>
> ---
>
> *[BLOC FACULTATIF — un numéro sur deux au plus ; à supprimer s'il n'y a rien à dire]*
> **Collaboration commerciale** — {produit d'ASphere} : {ce que c'est, en une phrase factuelle}. {lien suivi}
>
> ---
>
> Tu reçois cette lettre parce que tu t'y es inscrit sur la page de {nom de la chaîne} et que tu as confirmé ton
> adresse. Elle est envoyée pour {nom de la chaîne} par VoilaClip, un service d'ASphere ({mentions de l'éditeur}).
> Se désinscrire en un clic : {lien de désinscription} · Tes données : {lien vers la politique de confidentialité}

Notes de fabrication : les trois clips et leurs images viennent du classement de la semaine ; les liens sont des
liens suivis (réseau « infolettre » à ajouter à la liste des réseaux du produit) ; aucune image de tiers ; pas
plus d'un bloc commercial ; pas de pièce jointe.

**E-mail de confirmation d'inscription** (le double accord) :

> **Objet** : Confirme ton inscription à la lettre de {nom de la chaîne}
>
> Tu as demandé à recevoir la lettre hebdomadaire de {nom de la chaîne}. Pour confirmer, clique ici :
> {lien de confirmation}. Sans ce clic, tu ne recevras rien et ton adresse sera effacée sous {n} jours.
> Ce n'était pas toi ? Ignore ce message.

---

## 3. Six posts LinkedIn pour la page d'entreprise ASphere

Chaque post : 800 à 1 300 caractères, première ligne seule (c'est elle qu'on voit avant « voir plus »), 3 hashtags
au plus, une image ou une courte vidéo **faite par nous** (capture de l'application en compte de démonstration, ou
short de Jérémy **avec son accord**). Un post par semaine, le mardi ou le jeudi matin. Les `{champs}` qui
contiennent un fait ne se remplissent qu'avec un fait vérifié.

### Post 1 — le lancement

> Un live de trois heures contient cinq moments que personne ne reverra.
>
> Un streamer joue, rit, rate, réussit. Puis le live se termine, et tout disparaît dans une rediffusion que presque
> personne n'ouvre. Pour exister ailleurs, il faudrait revoir trois heures de vidéo, couper, recadrer, sous-titrer,
> écrire un titre, publier. Chaque jour.
>
> Nous avons construit VoilaClip pour faire ce travail-là. L'outil retrouve les moments forts d'un live, les monte
> en shorts verticaux sous-titrés, propose un titre et une miniature, et attend la validation du streamer avant de
> publier quoi que ce soit.
>
> VoilaClip est en bêta fermée depuis le 14 novembre 2026. Notre premier utilisateur est un streamer de jeux vidéo,
> et nous construisons l'outil avec lui, live après live.
>
> Nous cherchons d'autres streamers francophones pour l'essayer. Si vous en connaissez un, le formulaire est sur
> la page de VoilaClip : {adresse du site}
>
> #streaming #créateurs #VoilaClip

### Post 2 — les coulisses

> Ce qu'on a appris en regardant un outil regarder un live.
>
> Première leçon : « fort » ne veut rien dire. Un streamer qui crie tout le temps n'a pas cent moments forts. Il a
> un niveau habituel, et quelques instants qui en sortent. VoilaClip mesure donc chaque signal par rapport au
> niveau normal de CE live, pas par rapport à un seuil universel.
>
> Deuxième leçon : le bon moment commence avant le cri. Un short qui démarre sur l'explosion a raté la mise en
> place. On garde donc entre 12 et 20 secondes avant le pic, et on cale la coupe sur un silence.
>
> Troisième leçon : le streamer a toujours raison. Chaque short gardé ou refusé, chaque coupe corrigée, ajuste les
> réglages de son compte. Celui qui refuse tous les fous rires finit par ne plus en recevoir.
>
> Nous publierons ici ce que nous apprenons, y compris ce qui ne marche pas.
>
> #produit #streaming #VoilaClip

### Post 3 — ce que l'outil détecte

> Comment un logiciel sait-il qu'un moment est drôle ? Il ne le sait pas. Il additionne des indices.
>
> Voici ceux que VoilaClip regarde dans un live :
> → la voix : le volume qui monte, les cris, le rythme régulier d'un rire ;
> → les mots : « non non non », « c'est pas possible », « let's go » ;
> → le chat : l'afflux soudain de messages et de réactions ;
> → le jeu : ce que l'écran affiche (une élimination, une victoire), un écran qui vire au gris ;
> → le streamer lui-même : la commande !clip, un marqueur posé pendant le live.
>
> Aucun indice ne suffit seul. Ensemble, ils donnent un score, et les meilleurs scores deviennent des propositions
> de shorts. Des propositions : le streamer garde, corrige ou jette.
>
> Deux choix que nous assumons : les pseudonymes du chat sont hachés et ses messages effacés au bout de 30 jours ;
> la vidéo d'origine est effacée au bout de 7 jours.
>
> #streaming #vidéo #VoilaClip

### Post 4 — la règle « rien ne se publie sans validation »

> Notre règle la plus importante tient en une ligne : rien ne se publie sans la validation du streamer.
>
> Un outil qui publie à votre place sur vos réseaux peut vous faire gagner des heures. Il peut aussi publier, sous
> votre nom, le moment que vous auriez voulu garder pour vous. Entre les deux, nous avons choisi.
>
> Dans VoilaClip :
> → chaque short est une proposition, que le streamer regarde avant tout ;
> → il peut changer le début, la fin, le titre, la miniature, ou refuser ;
> → la publication ne touche que les comptes qu'il a reliés lui-même ;
> → la publication automatique existe, mais c'est lui qui l'allume, au-dessus d'un score qu'il choisit.
>
> Cela nous coûte un peu de « magie ». Cela vaut la confiance de ceux dont le visage est à l'écran.
>
> #confiance #créateurs #VoilaClip

### Post 5 — l'appel aux streamers bêta-testeurs

> Nous cherchons {nombre} streamers francophones pour essayer VoilaClip en bêta.
>
> Pour qui : vous diffusez des jeux vidéo en direct au moins deux fois par semaine, sur Twitch ou sur YouTube, et
> vous n'avez ni le temps ni l'envie de monter vos shorts.
>
> Ce que vous recevez : l'accès à l'outil pendant la bêta, vos lives découpés en shorts verticaux sous-titrés, et
> un interlocuteur qui lit vos retours.
>
> Ce que nous demandons : votre avis, sans filtre, sur ce que l'outil propose. Les shorts ratés nous intéressent
> autant que les réussis.
>
> Ce que nous ne promettons pas : des vues ou des abonnés. Nous promettons de vous faire gagner le temps du montage,
> et de ne jamais rien publier sans vous.
>
> Pour candidater : le formulaire de la page VoilaClip ({adresse du site}). Vous connaissez un streamer que cela
> aiderait ? Envoyez-lui ce post.
>
> #streaming #bêta #VoilaClip

### Post 6 — pour les structures (agences, équipes, associations d'e-sport)

> Une structure qui accompagne dix streamers a dix fois le même problème : qui découpe les lives ?
>
> Les agences de talents, les équipes et les associations d'e-sport que nous rencontrons décrivent la même chose.
> Les lives s'enchaînent, les meilleurs moments existent, et personne n'a le temps d'en faire des vidéos courtes
> pour les réseaux de chaque joueur.
>
> VoilaClip fait ce premier travail : repérer, monter, sous-titrer, proposer. Chaque streamer garde la main sur ce
> qui sort sous son nom, et la structure voit ce qui est prêt, validé, publié.
>
> Nous ouvrons la bêta à {nombre} structures francophones. Si vous en dirigez une, parlons de vos contraintes
> avant de parler de l'outil : le formulaire est sur {adresse du site}.
>
> #esport #créateurs #VoilaClip

Notes : le post 6 ne part que lorsque le suivi de plusieurs chaînes par une structure existe vraiment dans le
produit (il n'est pas contrôlé aujourd'hui). Aucun post ne nomme Jérémy tant qu'il n'a pas donné son accord écrit
pour être cité ; avec son accord, le post 1 peut dire « Jérémy, sukoplay sur Twitch ».

---

## 4. Trois scripts de shorts de présentation de VoilaClip (15 à 25 secondes)

Format 1080 × 1920, sous-titres incrustés, aucune musique de tiers, images de l'application en compte de
démonstration ou extraits d'un live **dont le streamer a donné l'accord écrit**. Voix : Benjamin ou une voix
humaine de l'équipe ; à défaut, texte à l'écran seulement. Accroche à l'écran dès la première image.

### Script A — « 3 heures → 5 shorts » (≈ 20 s)

| Temps | Image | Texte à l'écran | Voix |
| --- | --- | --- | --- |
| 0–2 s | Barre de lecture d'un live de 3 h qui défile à toute vitesse | **3 HEURES DE LIVE.** | « Trois heures de live. » |
| 2–5 s | La barre se fige, cinq repères s'allument | **5 MOMENTS.** | « Cinq moments qui valent d'être revus. » |
| 5–11 s | Un repère s'ouvre : recadrage vertical, sous-titres qui s'animent, titre qui s'écrit | REPÉRÉ · MONTÉ · SOUS-TITRÉ | « VoilaClip les trouve, les monte en vertical et les sous-titre. » |
| 11–16 s | Écran de validation : un doigt garde un short, en refuse un autre | **TU VALIDES. OU PAS.** | « Toi, tu regardes, tu gardes ou tu jettes. Rien ne part sans toi. » |
| 16–20 s | Nom du produit, adresse du site | VoilaClip — bêta sur invitation | « VoilaClip. Tes lives deviennent des shorts. » |

Texte du post : « Trois heures de live, cinq moments, zéro montage. Bêta sur invitation : lien en bio. »
Hashtags : `#streaming #twitchfr #shorts`

### Script B — « Le moment que tu as oublié » (≈ 18 s)

| Temps | Image | Texte à l'écran | Voix |
| --- | --- | --- | --- |
| 0–3 s | Extrait de live : le pic (cri, rire), cadré serré | **TU TE SOUVIENS DE ÇA ?** | (son du live) |
| 3–7 s | Le même extrait dans la rediffusion, perdu à 1 h 47 min | 1 h 47 min 12 s. PERSONNE N'IRA LE CHERCHER. | « Ce moment est à une heure quarante-sept de ta rediffusion. Personne n'ira le chercher. » |
| 7–13 s | Les courbes de la voix et du chat montent ensemble, un repère se pose | LA VOIX MONTE. LE CHAT S'EMBALLE. | « VoilaClip, lui, l'a vu : ta voix monte, le chat s'emballe. » |
| 13–18 s | Le short fini, puis le nom du produit | **PRÊT À POSTER.** VoilaClip | « Il t'attend, monté, prêt à poster. » |

Texte du post : « Tes meilleurs moments sont déjà dans tes rediffusions. Il reste à les en sortir. »
Hashtags : `#streamer #clips #shorts`

### Script C — « Rien ne part sans toi » (≈ 22 s)

| Temps | Image | Texte à l'écran | Voix |
| --- | --- | --- | --- |
| 0–3 s | Un téléphone, une notification « 4 shorts prêts à valider » | **UN OUTIL QUI PUBLIE À TA PLACE ?** | « Un outil qui publie à ta place ? Non. » |
| 3–9 s | Écran de validation : lecture, curseurs de début et de fin, titre modifiable | TU RÈGLES LE DÉBUT, LA FIN, LE TITRE | « Tu regardes chaque short. Tu changes le début, la fin, le titre. » |
| 9–14 s | Un short refusé part à la corbeille ; une ligne « noté » apparaît | **REFUSÉ = APPRIS** | « Tu refuses ? L'outil retient ce que tu ne veux pas. » |
| 14–19 s | Liste des réseaux reliés, un par un, par le streamer | SEULEMENT TES COMPTES. SEULEMENT TON ACCORD. | « Et il ne publie que sur les comptes que tu as reliés, quand tu l'as décidé. » |
| 19–22 s | Nom du produit, adresse du site | VoilaClip — bêta sur invitation | « VoilaClip. » |

Texte du post : « La règle de la maison : rien ne se publie sans la validation du streamer. »
Hashtags : `#streaming #créateurs #shorts`

---

## 5. Plan publicitaire d'essai — À NE LANCER QUE SUR DÉCISION DE BENJAMIN

Aucun budget n'est décidé. Ce plan est une proposition ; tous ses chiffres sont des **hypothèses de départ**.

| Rubrique | Proposition |
| --- | --- |
| **Objectif** | Savoir si amplifier un short qui retient déjà fait gagner des abonnés et des visites de la chaîne à un coût acceptable. Ce n'est pas un essai de vente. |
| **Condition d'entrée** | Au moins 20 shorts publiés avec des statistiques de rétention lues ; 2 shorts dans le quart supérieur de la chaîne pour la part regardée **et** pour les abonnés gagnés, sur au moins 500 vues sans publicité. Sinon on attend. |
| **Ce qu'on amplifie** | Ces 2 shorts, tels quels, avec le rendez-vous du live en carton de fin. Aucun short qui cite un produit d'ASphere dans ce premier essai. |
| **Où** | Reels Instagram et Facebook pour commencer (budget quotidien minimal le plus bas chez l'agrégateur : 1 $ par jour, contre 20 $ par jour sur TikTok, d'après la note interne sur l'agrégateur, §8). À la main dans le gestionnaire de publicités ; rien d'automatisé. |
| **Ciblage** | France ; 18 ans et plus ; langue française ; centres d'intérêt : le jeu du short et le streaming de jeux ; exclure les abonnés actuels ; emplacement : vidéos verticales seulement. |
| **Budget plancher** | 5 € par jour et par short pendant 7 jours = 70 €. **Plafond total de l'essai : 150 €**, posé dans l'outil, sans rallonge. |
| **Compte qui paie** | À décider : compte publicitaire d'ASphere, ou celui de Jérémy avec remboursement. Le compte de Jérémy n'est touché que s'il le relie et valide lui-même. |
| **Création** | Campagne créée **à l'arrêt** ; relue par Benjamin ; mise en marche par une personne. |
| **Mesures** | Coût par abonné gagné ; coût par visite du profil ; part regardée des vues payées comparée aux vues gratuites ; spectateurs moyens des deux lives suivants. |
| **Critères d'arrêt** | Arrêt immédiat d'une annonce si : 15 € dépensés sans un abonné gagné ; ou part regardée des vues payées inférieure à la moitié de celle des vues gratuites ; ou commentaires négatifs sur la publicité. Arrêt de l'essai au plafond, quoi qu'il arrive. |
| **Décision à la fin** | On continue seulement si le coût par abonné est sous un seuil que Benjamin fixe **avant** le lancement (proposition : 0,50 €) et si les spectateurs moyens des lives suivants ne baissent pas. Sinon on arrête, et le budget retourne au contenu. |
| **Mentions** | Champs « bénéficiaire » et « payeur » de l'annonce (règlement européen sur les services numériques) remplis avec les vrais noms ; l'annonce est étiquetée « Sponsorisé » par la plateforme ; aucun produit, aucune formation, aucun prix dans cet essai ; rien qui vise les mineurs. |

Second essai, plus tard et à part : la publicité pour VoilaClip auprès des streamers (objectif : demandes des
« 3 shorts offerts »). À n'ouvrir que lorsque l'entonnoir gratuit convertit (voir `croissance.md` §6.2).

---

## 6. Fiche « collaboration commerciale » pour Jérémy

À relire par un juriste avant signature. Elle ne prête aucune opinion à Jérémy : elle dit comment **annoncer**,
pas quoi penser.

### 6.1 Le principe

ASphere te fournit VoilaClip et t'accompagne ; en retour tu peux parler de ses produits. Parce qu'il y a une
contrepartie, la loi française du 9 juin 2023 sur l'influence commerciale s'applique à chaque fois que tu cites
un produit d'ASphere : **le public doit le savoir, clairement, à chaque fois.**

### 6.2 Les mentions obligatoires (choix de la maison : toujours la mention la plus claire)

| Où | Ce que tu fais |
| --- | --- |
| **En live** | Le bandeau **« Collaboration commerciale »** est à l'écran pendant tout le passage où tu parles du produit (scène ou source dédiée dans ton logiciel de diffusion). Tu le dis aussi à voix haute au début du passage. Tu actives l'outil de déclaration de contenu sponsorisé de la plateforme. |
| **Dans un short** | **« Collaboration commerciale »** incrusté à l'image du début à la fin du passage (ou du short entier s'il porte sur le produit), lisible sur téléphone ; la même mention en **première ligne** du texte du post ; le réglage « contenu commercial » ou « partenariat rémunéré » du réseau activé. |
| **Dans l'infolettre, sur Discord, sur ta page** | Le bloc commence par **« Collaboration commerciale »**. |
| **Sur un lien** | Le lien suivi est précédé de la mention quand il mène à un produit d'ASphere. |

« Publicité » est l'autre mention admise par la loi. Les formules floues (« merci à… », « partenaire », un simple
hashtag perdu en fin de texte, « sp », « collab ») ne suffisent pas.

### 6.3 Phrases types pour annoncer (à dire avec tes mots)

Elles servent seulement à ouvrir le passage. **Ce que tu penses du produit, tu le dis toi-même, ou tu ne dis rien.**

En live :
- « Petite parenthèse, et c'est une collaboration commerciale : ASphere me fournit {produit}. »
- « Je vous parle de {produit} deux minutes. C'est une collaboration commerciale avec ASphere, l'éditeur. »
- « Les shorts de la chaîne sont montés avec VoilaClip. C'est une collaboration commerciale : ASphere me fournit
  l'outil. Le lien est dans la commande {commande de chat}. »

Sous un short (première ligne du texte) :
- « Collaboration commerciale avec ASphere — {produit} : {ce que c'est, en une phrase factuelle}. Lien en bio. »
- « Collaboration commerciale — Monté avec VoilaClip (ASphere me fournit l'outil). »

Fin de passage : « Fin de la parenthèse, on reprend. »

### 6.4 Ce que tu ne dis jamais

- Un résultat promis (« vous allez gagner… », « ça marche à tous les coups ») ou un chiffre que tu n'as pas vérifié.
- Une comparaison avec un concurrent nommé ; « le meilleur », « le seul ».
- Quoi que ce soit sur une **formation** d'ASphere, son financement ou le CPF : ce n'est pas dans ton périmètre.
- Un avis que tu n'as pas : si le produit ne te plaît pas, tu le dis à ASphere, pas à l'antenne, et tu n'en parles pas.
- Un produit non adapté à ton public (une partie de tes spectateurs peut être mineure).

### 6.5 Tes droits

- Tu refuses n'importe quel produit, n'importe quel texte, n'importe quand, sans avoir à te justifier.
- Au plus un passage par live, au plus un short sur dix, jamais deux de suite.
- Rien n'est publié sur tes comptes sans ta validation ; ASphere ne touche à aucun compte que tu n'as pas relié
  toi-même à ton espace VoilaClip.
- Tu vois les clics que tes liens ont produits.

### 6.6 À faire avant la première mention

- [ ] Le contrat écrit entre ASphere et toi est signé (objet, contrepartie, durée, droit de refus, mentions).
- [ ] Le bandeau « Collaboration commerciale » existe dans ton logiciel de diffusion.
- [ ] Tu sais où est l'outil de déclaration de chaque plateforme (Twitch, YouTube, TikTok, Instagram).
- [ ] Les liens suivis des produits sont créés dans ton espace.
- [ ] La liste des produits que tu acceptes de citer est écrite et datée.

Sources de cette fiche : `croissance.md`, sources 12 à 14 (loi du 9 juin 2023, ordonnance du 6 novembre 2024,
outils de déclaration des réseaux). La version en vigueur de l'article 5 de la loi est à lire sur Légifrance par
le juriste : mes recherches n'ont pas confirmé la ratification de l'ordonnance.

---

## 7. Onglet « Ambassadeur » : messages prêts à copier pour d'autres communautés (21/11/2026)

Demande de Benjamin : un onglet pour que Jérémy (et l'équipe) prépare des messages à copier-coller dans des groupes
Facebook, des sous-forums Reddit, des serveurs Discord, ou à envoyer à une agence par LinkedIn, avec le lien direct.
Code : `voilaclip/ambassadeur.py`, `voilaclip/models_ambassadeur.py`, écrans `voilaclip/web/ambassadeur.py` et
`templates/ambassadeur/`, textes `app.ambassadeur.*` (`locales/<langue>.ambassadeur.json`, six langues), tests
`tests/test_ambassadeur.py`.

- **Accès** : `User.ambassadeur` (posé par un administrateur : bloc « Ambassadeurs de l'espace » de
  `/admin/espaces/<id>`, ou `POST /api/admin/utilisateurs/<id>` `{"ambassadeur": true}`) et les administrateurs ;
  404 pour tout autre. Personne n'est marqué dans le code. Les administrateurs voient aussi les communautés de chaque
  ambassadeur (`/app/ambassadeur?pour=<id>`) et le **pilotage** (`/app/ambassadeur/pilotage`) : son suivi et son
  activité (lives importés, shorts à valider, validés, publiés, publications par réseau, comptes reliés et manquants,
  dernières actions de la mesure).
- **Statut** (relecture du 21/11/2026), posé par un administrateur avec la marque (liste « Statut » du bloc
  « Ambassadeurs de l'espace », ou `POST /api/admin/utilisateurs/<id>` `{"ambassadeur_statut": "equipe" | "partenaire"}`,
  table `ambassadeur_statuts` : qui l'a posé, quand) : **équipe** (membre de l'équipe VoilaClip) ou **collaboration
  commerciale** (« partenaire » : un streamer à qui ASphere fournit l'outil en échange de sa promotion, comme Jérémy,
  § 6). Un administrateur sans statut posé est de l'équipe ; tout autre ambassadeur sans statut : aucune rédaction,
  aucune copie. Le statut décide de la mention, de la consigne donnée au modèle et du crible.
- **Communauté** : nom, plateforme, adresse, langue, résumé des règles d'autopromotion, accord des modérateurs (pas
  demandé, demandé, obtenu, refusé : aucune rédaction, et plus aucune copie ni « Posté ici »), notes, délai de repos
  (14 jours par défaut). Pour une structure (LinkedIn) : la structure, jamais une personne (aides des champs) ; un
  profil personnel (`linkedin.com/in/…`) est refusé, et ce qui ressemble à une coordonnée (adresse e-mail, lien,
  numéro) est retiré du nom, des règles et des notes avant d'aller à la passerelle, qui ne journalise pas l'entrée de
  l'appel (`mask_input`).
- **Trois messages par rédaction**, par le modèle de la passerelle (tâche `ambassadeur` du worker ; modèle de la
  configuration, jamais de `temperature`) sur `blog.faits_produit()` seulement, puis le crible du code (`ecart`) :
  **aucun chiffre**, ni en chiffres (sauf le nom d'un jeu connu, `jeux_connus.chiffre_hors_jeu`, et le nom du lieu lu en
  entier) ni en lettres dans la langue du lieu ; aucun prix, montant ni durée d'essai (`blog.PRIX`), aucune statistique
  (`blog.CHIFFRES`) ; aucune citation, aucun témoignage, aucun récit ni usage vécu prêté à la personne qui poste
  (`blog.RECITS`, et dans les six langues « j'utilise », « je vous le recommande », « ça me fait gagner du temps »,
  « depuis quelques semaines », « I've been using », « saves me hours », « lo uso », « ich nutze », « mi fa
  risparmiare »…) ; aucune promesse de vues, d'abonnés ou de revenus ; aucun superlatif ni dénigrement ; aucun
  fournisseur ; jamais « rien ne part sans validation » sans l'exception de la publication automatique ; pour un
  partenaire, jamais « nous », « notre », « on a construit ». Une version écartée est remplacée par un gabarit (sans
  passerelle : les trois gabarits). Les gabarits sont écrits sans « nous » (valables pour les deux statuts) et portent
  la phrase des faits sur la validation : « Rien n'est publié sans l'accord du streamer : il valide chaque short, ou
  active lui-même une règle qui publie seuls les shorts notés au-dessus d'un score. » Tout lien, toute adresse et
  toute mention écrits par le modèle sont retirés (`nettoyer`) ; une version qui se dit indépendante (« simple
  utilisateur », « pas sponsorisé ») est écartée. Seconde relecture du 21/11/2026 : « adresse » veut dire aussi tout
  mot de forme domaine, quelle que soit son extension (« opus.pro », « vizard.ai », « klap.live », un « voilaclip.ai »
  inventé), et les adresses e-mail ; une phrase qui DÉCRIT le produit (« VoilaClip travaille sur tes lives
  terminés », « pour chaque créateur de contenu ») n'est plus retirée ; une version où la personne se dit de
  l'équipe, y travaille ou l'a fondée (« je travaille chez VoilaClip », « I work at VoilaClip », « je fais partie de
  l'équipe VoilaClip », « notre équipe ») est écartée entière (motif « appartenance »), plutôt qu'envoyée amputée.
- **Validation** : une version rédigée par le modèle ne se copie qu'une fois **relue et validée par un administrateur**
  (bouton « Valider ce texte » sur la page du lieu, case « J'ai relu ce texte précis… » ; `valide_par`, `valide_at`) ;
  d'ici là, l'ambassadeur qui n'administre pas n'en voit pas le texte, et « Posté ici » est refusé. Les gabarits, des
  textes fixes, se copient tout de suite : **ils sont à relire une fois par Benjamin** (six langues) avant la première
  utilisation réelle.
- **Posés par le code, jamais par le modèle** (`composer`) : la **mention du statut** en tête, dans la langue du lieu —
  équipe : « Transparence : je fais partie de l'équipe VoilaClip. » (LinkedIn : « Bonjour, » puis « Je suis
  <présentation> et je fais partie de l'équipe VoilaClip. ») ; collaboration commerciale : « Collaboration commerciale
  avec ASphere, l'éditeur de VoilaClip. » (en : « Ad — paid partnership with ASphere… », es « Publicidad — colaboración
  comercial… », de « Werbung — bezahlte Kooperation… », it « Pubblicità — collaborazione commerciale… », pt
  « Publicidade — colaboração comercial… » ; LinkedIn : la mention d'abord, puis « Bonjour, » et « Je suis
  <présentation>. ») — **libellés à faire valider par le juriste** (§ 6, en tête) ; pour un lieu qui n'est pas en
  français, la phrase vraie sur les langues (« La transcription, les sous-titres et les mots-clés sont réglés pour les
  lives en français ; les autres signaux… ne dépendent pas de la langue. ») ; le **lien suivi** à la fin : un
  `TrackedLink` de genre `ambassadeur` (`links.creer_lien_ambassadeur` : jamais sous les shorts, ni dans les liens, les
  clics ou le plafond du streamer) par communauté et par cible (accueil, page comparative, /tarifs), adresse propre au
  message (`/l/<code>?s=<plateforme>&c=<message>`). Vers notre site, `/l/` redirige sans page intermédiaire
  (`links.notre_site`) ; la page d'arrivée porte `?depuis=ambassadeur:<communauté>&utm_content=<message>` et ses
  boutons d'essai et de connexion la portent jusqu'à `/inscription` (`ambassadeur.suite_inscription`, dans
  `public._contexte` : l'adresse seule, aucun cookie), où l'origine est notée sur l'espace créé
  (`Account.settings["origine"]`, `services.provenance` admet « : »). Preuve facultative : un short publié de
  l'ambassadeur, ou un de ses liens de partage actifs (`/p/<jeton>`), annoncé « Un exemple de short monté par
  VoilaClip ».
- **Ce qui ne se copie plus** (`ambassadeur.blocage`) : tout message d'un lieu dont les modérateurs ont refusé ; un
  message **caduc**, composé pour une autre langue, une autre plateforme ou un autre statut (rangé sous « Messages
  précédents ») ; une version rédigée pas encore validée ; tout message d'un ambassadeur sans statut.
- **Copie** : bouton « Copier » par message, soumis à la case « J'ai relu les règles de ce lieu », à recocher avant
  CHAQUE copie (`static/js/copier.js`) ; au repos, une seconde case (« Je confirme reposter ici avant le JJ/MM… »)
  avant chaque copie aussi. « Posté ici » (date, adresse du post facultative) dit quand le lieu était au repos. Une
  communauté servie il y a moins de son délai de repos est signalée, et la rédaction suivante demande une confirmation.
- **Suivi** (`ambassadeur.suivi`) : par communauté et par message, clics (`LinkClick.short_id` = le message),
  inscriptions (origine notée, espaces internes exclus) et abonnements payants (`billing.revenu_mensuel` > 0). Un
  ambassadeur qui n'administre pas ne voit les abonnements payants qu'au total, « moins de 3 » en dessous de 3 : dans
  un petit groupe, un abonnement par message dirait qui paie. Le détail reste au pilotage des administrateurs, qui
  montre aussi le statut de chacun et ses versions à valider. Les robots d'aperçu de lien (Discordbot,
  facebookexternalhit, LinkedInBot, Twitterbot, Slackbot, TelegramBot, redditbot, WhatsApp…) qui lisent un message
  collé sont redirigés sans compter de clic (`links.robot_d_apercu`, pour tous les liens suivis). Le lien d'une
  communauté supprimée mène à la même page de notre site, sans attribution ni clic compté (`links.repli_inactif`) :
  ses messages restent postés. Le tableau « origines des inscriptions » de /admin regroupe tous ces liens sous « lien
  d'ambassadeur », sans identifiant de communauté. Donner ou retirer l'accès s'écrit au journal
  (« administration : utilisateur … ambassadeur=… »).
- **Limite connue, à décider** : l'origine passe par les boutons d'essai et de connexion de la page d'arrivée ; un
  visiteur qui va d'abord sur une autre page du site (par exemple /tarifs par le menu) la perd. La porter sur tous
  les liens internes, ou la garder dans la session (un cookie sur une page publique) : décision de Benjamin.
- **Ce que l'outil ne fait jamais** : publier, se connecter à Facebook, Reddit, Discord ou LinkedIn, lire un groupe.
- **Ce que le code garantit, et ce qu'il ne garantit pas** : la mention du statut, la phrase des langues et le lien
  sont garantis par le code ; le crible écarte les chiffres, prix, usages vécus et « nous » d'un partenaire qu'il sait
  reconnaître, mais il ne remplace pas une lecture : c'est pourquoi une version rédigée attend la validation d'un
  administrateur. La liste de contrôle en tête de ce kit s'applique toujours : Benjamin relit une fois les gabarits et
  les mentions, valide chaque version rédigée (ou la fait valider par un administrateur qu'il désigne), et le juriste
  valide le libellé de la mention de collaboration commerciale avant le premier message de Jérémy.
