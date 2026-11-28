"""Textes des trois articles de blog de démonstration (voir scripts/seed_demo.py).

Texte neutre sur le montage de shorts : aucun chiffre inventé, aucun témoignage, aucune personne
nommée, aucun outil ni fournisseur cité. Ils passent les contrôles de `voilaclip.blog.check`
(longueurs, liens vers les pages d'offre, interdits) : le seed les publie par `blog.publish`.
Les espaces insécables du français sont posées par le seed (`seed_demo.fr`).
"""

ARTICLES = (
    {
        "slug": "monter-ses-lives-en-shorts-par-ou-commencer",
        "zone": "Metz",
        "publie_il_y_a": 24,      # jours
        "modifie_il_y_a": 9,
        "titre": "Monter ses lives en shorts : par où commencer",
        "description": ("Quels moments garder, où couper, comment passer au format vertical : la méthode pas à pas "
                        "pour transformer un live en shorts, sans y passer tes soirées."),
        "tldr": ("Un short montre un seul moment, qui se comprend sans le reste du live. Coupe au plus court, passe "
                 "au format vertical, ajoute des sous-titres lisibles et une accroche honnête. Publie régulièrement "
                 "plutôt que tout d'un coup."),
        "mots_cles": ["monter un live en shorts", "shorts de live", "découper un live", "format vertical",
                      "sous-titres"],
        "faq": [
            {"q": "Combien de shorts tirer d'un live ?",
             "a": "Autant qu'il y a de moments qui se comprennent seuls. Mieux vaut trois shorts nets que dix "
                  "passages moyens : chaque short est la première image que quelqu'un aura de ta chaîne."},
            {"q": "Faut-il garder la webcam à l'écran ?",
             "a": "Oui, dès que ta réaction fait partie du moment. Si seule l'action compte, le jeu entier sur un "
                  "fond flouté reste plus lisible."},
            {"q": "Quelle durée viser ?",
             "a": "Celle du moment. Une réaction tient en une vingtaine de secondes, une série de tentatives "
                  "demande davantage. Le repère : chaque seconde doit servir la scène."},
            {"q": "Peut-on publier le même short sur plusieurs réseaux ?",
             "a": "Oui. La vidéo reste la même, c'est le texte qui l'accompagne qui s'adapte aux usages de chaque "
                  "réseau."},
        ],
        "corps": """## Pourquoi un live ne se suffit pas à lui-même ?

Un live dure souvent plusieurs heures. Les personnes qui te découvrent n'ont ni le temps ni l'envie de parcourir une rediffusion entière pour trouver le passage qui les fera rester. Un short règle ce problème : il montre un seul moment, tout de suite, à quelqu'un qui ne te connaît pas encore.

Le live et le short ne jouent donc pas le même rôle. Le live fidélise les personnes déjà présentes : il crée l'habitude et la conversation. Le short va chercher celles qui ne sont pas encore là, sur YouTube Shorts, TikTok ou Instagram, là où l'on fait défiler des vidéos verticales. L'un nourrit l'autre : un bon moment de live devient une porte d'entrée vers ta chaîne.

Encore faut-il que ce moment existe ailleurs que dans une rediffusion de trois heures. C'est tout l'enjeu du montage : repérer, couper, habiller, publier. Aucune de ces étapes n'est difficile ; c'est leur répétition, live après live, qui décourage. Autant leur donner une méthode.

## Quels moments méritent de devenir un short ?

Tous les passages d'un live ne se valent pas une fois sortis de leur contexte. Un short fonctionne quand il se comprend seul, sans avoir vu ce qui précède. Quelques familles de moments reviennent souvent :

- **la réaction forte** : un cri, un fou rire, un silence stupéfait après une action inattendue ;
- **le retournement** : une partie mal engagée qui bascule, une victoire arrachée à la dernière seconde ;
- **l'échec spectaculaire** : la mort bête, la chute, le plan parfait qui s'effondre ;
- **l'échange avec le chat** : une question, une blague, une réponse qui fait réagir tout le monde ;
- **la série** : plusieurs tentatives ratées, puis la réussite, qui racontent une petite histoire à elles seules.

À l'inverse, un long passage d'explication, une discussion qui dépend d'une blague faite une heure plus tôt ou une action brillante mais illisible pour qui ne connaît pas le jeu passent mal en format court. Ce n'est pas qu'ils sont mauvais : ils appartiennent au live.

### Comment les retrouver sans tout revoir ?

Revoir un live en entier pour y chercher trois passages est le meilleur moyen d'abandonner au bout de deux semaines. Mieux vaut laisser des traces pendant le direct. Un marqueur posé au moment où quelque chose se passe, une commande tapée par un modérateur, une note griffonnée avec l'heure : tout ce qui évite de repartir de zéro compte.

Le chat est aussi un bon indicateur. Quand les messages s'accélèrent d'un coup, il s'est presque toujours passé quelque chose à l'écran quelques secondes plus tôt. Ta voix en est un autre : un pic de volume, un rire, une phrase comme « non non non » ou « c'est pas possible » signalent rarement un moment plat.

C'est ce que fait un outil de montage automatique quand tu relies ta chaîne : la voix, le chat, les marqueurs et les écrans du jeu sont croisés pour proposer une liste de moments. La page [Streamers Twitch](/streamers-twitch) détaille ce que chaque signal apporte. Tu gardes la main : tu valides, tu corriges ou tu refuses chaque proposition.

## Où couper : le début et la fin d'un moment

Un short raté est souvent un bon moment mal coupé. Deux erreurs dominent : commencer trop tôt, et finir trop tard.

**Le début.** Les premières secondes décident si la personne reste. Il faut juste assez de contexte pour comprendre l'enjeu, pas davantage. Si l'action met vingt secondes à démarrer, le pouce est déjà parti. Cherche l'instant où la tension monte : l'adversaire qui apparaît, la question posée au chat, le compte à rebours qui commence.

**La fin.** Un short se termine sur la réaction, pas sur le retour au calme. Coupe juste après le rire, le cri ou la phrase qui conclut. Laisser dix secondes de flottement dilue l'effet, alors qu'une fin nette donne envie de revoir la scène.

**Le silence, ton allié.** Couper au milieu d'un mot s'entend immédiatement. Cale tes bornes sur une respiration ou un court silence : le montage paraît plus propre sans aucun effort supplémentaire.

La durée idéale n'existe pas. Un moment très dense tient en une vingtaine de secondes, une série de tentatives demande davantage. Le bon repère est simple : chaque seconde doit servir la scène. Si tu peux en retirer une sans rien perdre, retire-la.

## Le format vertical change la mise en page

Un live est horizontal, un short est vertical. On ne peut pas se contenter de rogner les côtés : on perdrait soit ton visage, soit l'action.

Deux mises en page font l'essentiel du travail. La première empile ta webcam en haut et le jeu en bas, recadré sur la zone où l'action se passe. Elle convient dès que ta réaction compte autant que le jeu. La seconde garde le jeu entier au centre, sur un fond flouté, quand l'image doit rester lisible d'un bord à l'autre. Les jeux mobiles filmés à la verticale, eux, restent tels quels.

Pense aussi à ce qui se lit sur un téléphone tenu à bout de bras. Une interface chargée de petits textes devient illisible une fois réduite. Un zoom léger sur le moment fort aide l'œil à trouver où regarder, et un ralenti rejoué à la fin laisse le temps de comprendre une action trop rapide.

## Sous-titres, accroche et titre : le trio qui retient

Un short se regarde souvent sans le son, au moins pendant les premières secondes. Les sous-titres ne sont donc pas un bonus : ils portent le propos. Gros, contrastés, deux à quatre mots à la fois, avec le mot prononcé mis en avant : c'est la forme qui se lit le mieux sur un petit écran.

L'accroche est la courte phrase affichée au début du short. Elle annonce ce qui va se passer sans le dévoiler : « il ne fallait pas y aller », « le chat avait prévenu ». Elle doit rester vraie. Promettre un exploit qui n'arrive pas fait partir les gens, et ils ne reviennent pas.

Le titre, enfin, sert à la fois aux personnes et à la recherche des plateformes. Le nom du jeu, ce qui se passe, une pointe d'émotion : cela suffit. Prépare deux ou trois variantes et garde celle qui dit le plus de choses en le moins de mots.

## Les erreurs qui reviennent le plus souvent

Quelques pièges se retrouvent chez presque toutes les chaînes qui débutent en format court :

- **vouloir tout garder** : un short qui contient trois moments n'en met aucun en valeur ;
- **oublier le son** : une musique protégée peut faire retirer la vidéo, et un volume qui bondit fatigue ;
- **négliger la relecture** : un sous-titre faux ou un nom de personnage déformé se remarque avant tout le reste ;
- **changer de style à chaque vidéo** : une mise en page et des sous-titres constants aident à te reconnaître ;
- **publier sans regarder** : chaque short mérite d'être vu une fois en entier, sur un téléphone, avant de partir.

Aucun de ces pièges n'est grave pris isolément. Ils le deviennent quand ils se répètent, parce qu'ils donnent une impression de travail bâclé à des personnes qui te voient pour la première fois.

## Publier régulièrement plutôt que beaucoup d'un coup

Sortir dix shorts le même soir puis disparaître trois semaines est moins efficace que d'en publier un par jour. La régularité aide : ton public prend l'habitude de te voir passer, et tu apprends plus vite ce qui fonctionne.

Un live de deux heures donne en général de quoi alimenter plusieurs jours. Répartis les moments : le plus fort en premier, les autres à la suite, en variant les genres pour ne pas enchaîner trois échecs d'affilée. La page [YouTube Shorts](/youtube-shorts) explique comment programmer une publication à l'heure choisie, après ta validation.

Garde enfin un œil sur ce qui marche pour ta chaîne. Les moments qui plaisent chez toi ne sont pas forcément ceux qui plaisent ailleurs : c'est en regardant tes propres résultats que tu affineras tes choix.

## Par où commencer cette semaine

Inutile de tout mettre en place d'un coup. Que tu streames depuis Metz ou d'ailleurs, la méthode tient en quatre gestes :

- pendant ton prochain live, pose un marqueur dès qu'un moment te semble fort ;
- le lendemain, choisis-en trois et coupe-les au plus court ;
- ajoute des sous-titres lisibles et une accroche honnête ;
- publie-les sur trois jours, à la même heure.

Si tu préfères passer ce temps à streamer, laisse l'outil proposer les moments et le montage, et garde pour toi la décision finale. L'essai gratuit se lance depuis la page [Tarifs](/tarifs) : relie ta chaîne, envoie une rediffusion, et regarde ce qui sort de ton dernier live.
""",
    },
    {
        "slug": "sous-titres-accroche-miniature-soigner-un-short-de-jeu",
        "zone": "Palaiseau",
        "publie_il_y_a": 12,
        "modifie_il_y_a": 12,
        "titre": "Sous-titres, accroche, miniature : soigner un short de jeu",
        "description": ("Un bon moment ne suffit pas : sous-titres lisibles, accroche tenue, miniature nette et titre "
                        "précis font qu'un short de jeu est regardé jusqu'au bout."),
        "tldr": ("L'habillage d'un short répond à trois questions : de quoi s'agit-il, pourquoi rester, que se "
                 "passe-t-il. Des sous-titres courts et gros, une accroche qui tient sa promesse, une miniature "
                 "lisible en tout petit. Le reste est affaire de relecture."),
        "mots_cles": ["sous-titres de short", "accroche", "miniature", "titre de short", "short de jeu vidéo"],
        "faq": [
            {"q": "Les sous-titres sont-ils vraiment nécessaires ?",
             "a": "Oui : un short se regarde souvent sans le son. Sans texte à l'écran, ce que tu dis n'existe pas "
                  "pour une partie des personnes qui le voient."},
            {"q": "Combien de mots afficher à la fois ?",
             "a": "Deux à quatre. Une phrase entière oblige à lire au lieu de regarder, et masque l'action."},
            {"q": "Peut-on réutiliser la même accroche sur plusieurs shorts ?",
             "a": "Mieux vaut l'éviter. Une accroche répétée ne promet plus rien de précis, et ta chaîne paraît "
                  "tourner en rond."},
            {"q": "Faut-il une miniature différente pour chaque réseau ?",
             "a": "Pas forcément. Une image nette, avec deux ou trois mots très gros, lisible en vertical comme en "
                  "paysage, convient presque partout."},
        ],
        "corps": """## Un bon moment ne suffit pas

Tu as trouvé le passage : la partie qui bascule, le fou rire, la chute au pire instant. Posé tel quel sur un réseau, il passe pourtant inaperçu. Entre un moment fort et un short que l'on regarde jusqu'au bout, il reste l'habillage : ce qui se lit, ce qui s'entend, et ce que l'on voit avant même d'appuyer sur lecture.

Cet habillage n'a rien de décoratif. Il répond à trois questions que se pose, sans y penser, la personne qui fait défiler son écran : de quoi s'agit-il, pourquoi rester, et que se passe-t-il exactement ? Les sous-titres, l'accroche et la miniature y répondent chacun à leur manière.

La bonne nouvelle, c'est que cet habillage s'apprend vite. Il repose sur quelques règles de lisibilité, toujours les mêmes, qu'il suffit d'appliquer avec constance d'un short à l'autre.

## Des sous-titres qui se lisent d'un coup d'œil

Un short se regarde souvent sans le son, au moins au début. Sans texte à l'écran, ta meilleure réplique n'existe pas. Avec un texte trop petit ou trop long, elle n'existe pas davantage.

### Quelle forme leur donner ?

Les sous-titres qui fonctionnent en format court ont peu de points communs avec ceux d'un film :

- **peu de mots à la fois** : deux à quatre, pas une phrase entière ;
- **de grandes lettres**, épaisses, avec un contour sombre qui les détache de n'importe quel fond ;
- **le mot prononcé mis en avant**, par une couleur ou une taille différente, pour que l'œil suive la voix ;
- **une place fixe**, hors des zones où les applications posent leurs propres boutons et légendes.

Le rythme compte autant que la forme. Un texte qui arrive en avance dévoile la chute, un texte en retard donne l'impression d'un doublage raté. Le calage au mot près demande de la patience à la main : c'est typiquement une tâche à confier à un outil.

### Faut-il tout transcrire ?

Non. Les hésitations, les mots répétés, les bruits de bouche alourdissent la lecture. Garde ce qui porte le sens et l'émotion. En revanche, ne réécris pas ce que tu as dit : un sous-titre qui ne correspond pas à la voix se remarque tout de suite, et la personne qui regarde perd confiance.

Relis toujours avant de publier. Un nom de personnage mal compris, un terme de jeu déformé, et le commentaire le plus visible sous ton short sera une moquerie sur la faute.

## L'accroche : une promesse tenue

L'accroche est la courte phrase affichée pendant les toutes premières secondes. Elle donne une raison de rester avant que le moment n'arrive.

Une bonne accroche annonce sans raconter. « Il ne fallait pas ouvrir cette porte » intrigue ; « Je meurs en ouvrant la porte » a déjà tout dit. Elle tient en quelques mots, se lit en une seconde, et s'efface avant de gêner l'action.

Surtout, elle doit rester honnête. Promettre « la meilleure action de l'année » pour une élimination ordinaire fonctionne une fois. La fois suivante, la même personne passe son chemin en reconnaissant ta chaîne. La confiance se construit short après short, et elle se perd bien plus vite.

Quelques pistes qui marchent sans tricher :

- nommer l'enjeu : « dernière vie », « un seul essai » ;
- citer le chat : « le chat avait prévenu » ;
- poser une question que la suite résout : « combien de tentatives avant d'y arriver ? » ;
- annoncer l'émotion plutôt que le fait : « je n'étais pas prêt ».

## La miniature et le titre : avant même la lecture

Sur certains réseaux, le short démarre tout seul et la miniature compte peu. Sur d'autres, et sur ta page de chaîne, c'est elle qui décide du clic. Elle mérite donc mieux qu'une image prise au hasard.

Choisis une image nette, prise au plus fort de l'action ou de ta réaction. Un visage expressif attire le regard plus sûrement qu'un décor. Ajoute deux ou trois mots très gros, pas davantage : la miniature s'affiche souvent dans un format minuscule. Et vérifie qu'elle reste lisible en vertical comme en paysage, car tous les réseaux ne la recadrent pas de la même façon.

Le titre complète la miniature au lieu de la répéter. Si l'image montre ta réaction, le titre dit ce qui l'a provoquée. Glisse le nom du jeu : c'est par lui que beaucoup de personnes cherchent. La page [Jeux](/jeux) liste ceux pour lesquels les écrans clés sont reconnus automatiquement.

Prépare plusieurs variantes de titre. Il est difficile de deviner laquelle plaira : comparer deux formulations sur des publications réelles t'en apprend plus que n'importe quelle règle générale.

## Le son, discret mais décisif

Un short dont le volume bondit ou s'effondre d'une seconde à l'autre fatigue. Égalise le niveau pour que ta voix reste claire sans que le cri final n'écorche les oreilles.

Méfie-toi de la musique. Un morceau protégé peut faire retirer ta vidéo ou en couper le son. Le plus sûr est de s'en tenir au son de ton live et, si tu veux souligner un instant, à des effets que tu as le droit d'utiliser.

Le silence a aussi sa place. Une demi-seconde sans rien juste avant la chute la rend plus forte que n'importe quel effet ajouté.

## La cohérence d'un short à l'autre

Une chaîne se reconnaît à ses habitudes. La même police pour les sous-titres, la même couleur pour le mot mis en avant, la même place pour l'accroche : ces détails finissent par former une signature. Quelqu'un qui a aimé un de tes shorts identifie le suivant avant même d'avoir lu ton nom.

Cela ne veut pas dire tout figer. Fais évoluer un élément à la fois, et laisse-lui quelques semaines avant de juger. Changer tout en même temps empêche de savoir ce qui a fait la différence.

## Adapter sans tout refaire

Chaque réseau a ses habitudes. Une légende plus bavarde ici, davantage de mots-clés là, un ton plus direct ailleurs. Le short, lui, reste le même : même coupe, mêmes sous-titres, même format vertical.

Garde donc une base commune et n'adapte que le texte qui l'accompagne. Tu évites de monter trois fois la même scène, et tu peux consacrer ce temps au live suivant. Sur la page [YouTube Shorts](/youtube-shorts), tu verras comment un short validé part avec son titre, sa description et ses mots-clés.

Relis enfin chaque légende comme si tu la découvrais. Une phrase écrite pour un réseau peut sembler étrange sur un autre : un mot-clé de trop, une formule qui ne s'y emploie pas. Deux minutes de relecture par réseau suffisent, et elles évitent la plupart des maladresses.

## La liste à garder sous la main

Avant de publier, que tu sois à Palaiseau ou ailleurs, passe ton short au crible de ces quelques questions :

- comprend-on la scène sans le son ?
- l'accroche promet-elle quelque chose qui arrive vraiment ?
- la miniature se lit-elle en tout petit ?
- le titre dit-il autre chose que l'image ?
- la fin tombe-t-elle sur la réaction, sans temps mort ?

Cinq réponses positives, et ton short est prêt. Pour le prochain, essaie de laisser l'outil préparer sous-titres, accroche et miniatures à ta place : il te restera à choisir et à valider. L'essai gratuit se lance depuis la page [Tarifs](/tarifs).
""",
    },
    {
        "slug": "quand-et-ou-publier-ses-shorts-apres-un-live",
        "zone": "Nancy",
        "publie_il_y_a": 3,
        "modifie_il_y_a": 3,
        "titre": "Quand et où publier ses shorts après un live",
        "description": ("À quelle heure publier, sur quels réseaux et dans quel ordre : une méthode simple pour "
                        "programmer tes shorts après un live et trouver ton propre rythme."),
        "tldr": ("Il n'existe pas d'horaire magique : il existe ton public. Étale tes shorts sur plusieurs jours, "
                 "commence par le plus fort, publie à heure fixe et observe. Ajoute un réseau à la fois."),
        "mots_cles": ["quand publier un short", "programmer ses shorts", "meilleure heure de publication",
                      "calendrier de publication", "réseaux sociaux"],
        "faq": [
            {"q": "Faut-il publier tous ses shorts le soir du live ?",
             "a": "Non. Publiés ensemble, ils se font concurrence, et ta chaîne n'a plus rien à proposer les jours "
                  "suivants. Mieux vaut les étaler."},
            {"q": "Existe-t-il une meilleure heure pour publier ?",
             "a": "Pas d'heure valable pour tout le monde. La tienne se trouve en publiant à des heures différentes "
                  "pendant quelques semaines, puis en comparant."},
            {"q": "Par quel réseau commencer ?",
             "a": "Par celui où se trouve déjà une partie de ton public, ou que tu connais le mieux comme spectateur. "
                  "Ajoute les autres ensuite, un par un."},
            {"q": "Un short peut-il être publié sans mon accord ?",
             "a": "Non. Chaque short attend ta validation, sauf si tu actives toi-même une règle de publication "
                  "automatique."},
        ],
        "corps": """## Le montage est fini, le travail continue

Tes shorts sont prêts. Reste une question que l'on néglige souvent : quand les publier, et où ? Un très bon moment mis en ligne n'importe comment trouve rarement son public. Un moment correct, publié avec méthode, finit par installer ta chaîne dans les habitudes de celles et ceux qui te suivent.

Il n'existe pas d'horaire magique valable pour tout le monde. Il existe en revanche une façon simple de trouver le tien : publier régulièrement, observer, ajuster. Cet article déroule cette méthode, du soir du live jusqu'à la lecture des résultats.

## Faut-il tout publier le soir même ?

La tentation est forte : le live vient de se terminer, l'énergie est encore là, autant tout envoyer. C'est rarement la meilleure idée.

Publier dix shorts d'un coup les met en concurrence les uns avec les autres. Les personnes qui te suivent n'en verront qu'une partie, et tu n'auras plus rien à proposer les jours suivants. À l'inverse, étaler les publications garde ta chaîne vivante entre deux lives, y compris les jours où tu ne peux pas streamer.

Un rythme tenable vaut mieux qu'un rythme ambitieux. Un short par jour pendant une semaine demande moins d'efforts qu'on ne le croit quand le montage est déjà fait : il suffit de programmer les publications en une fois.

### Dans quel ordre ?

Commence par le moment le plus fort : c'est lui qui a le plus de chances de faire venir de nouvelles personnes, et elles trouveront ensuite les autres sur ta chaîne. Alterne ensuite les genres. Trois échecs de suite lassent, alors qu'un échec, un fou rire puis une victoire racontent ta soirée sous des angles différents.

Garde les moments liés à l'actualité d'un jeu pour les premiers jours : une mise à jour, un événement en jeu ou un mode temporaire perdent vite leur intérêt. Les moments qui ne dépendent d'aucune actualité, eux, peuvent attendre la fin de la semaine sans rien perdre.

## Comment trouver sa bonne heure ?

Les conseils d'horaires que l'on lit partout sont des moyennes. Ils ne disent rien de ton public à toi, qui a ses propres habitudes : des lycéens ne regardent pas leur téléphone aux mêmes heures que des salariés.

La méthode la plus fiable reste l'observation :

- publie pendant deux ou trois semaines à des heures différentes, en notant chaque fois l'heure et le résultat ;
- compare ce qui est comparable : un short très fort publié à une mauvaise heure peut dépasser un short moyen publié à la bonne ;
- garde l'heure qui revient le plus souvent en tête, puis tiens-toi à elle ;
- recommence de temps en temps : les habitudes changent avec les vacances, les saisons et les sorties de jeux.

Tant que tu n'as pas assez de publications pour conclure, une heure de fin de journée en semaine et de milieu de journée le week-end constitue un point de départ raisonnable. Considère-la comme une hypothèse, pas comme une règle.

C'est exactement ce que fait le calendrier de l'outil : il propose une heure par défaut, puis l'ajuste d'après les résultats de tes propres publications dès qu'il y en a assez pour apprendre.

## Programmer plutôt que publier à la main

Publier à la main, chaque jour, à la bonne heure, tient rarement plus de deux semaines : un imprévu, une soirée chargée, et la série s'interrompt. Programmer règle le problème. Tu choisis les dates une fois, au calme, et les publications partent sans toi.

Programmer ne veut pas dire tout automatiser les yeux fermés. Regarde chaque short une dernière fois avant de fixer sa date, vérifie le titre et la miniature, et garde la possibilité d'annuler. Si un moment n'a plus de sens trois jours plus tard, mieux vaut le retirer que le laisser partir.

## Un réseau ou plusieurs ?

Chaque réseau touche des personnes différentes, et un même short peut vivre plusieurs fois. Rien n'oblige pourtant à être partout dès le premier jour.

Commence par le réseau où se trouve déjà une partie de ton public, ou celui que tu connais le mieux comme spectateur. Une fois le rythme installé, ajoute-en un deuxième. Publier sur trois réseaux sans jamais répondre aux commentaires rapporte moins que d'en animer un seul avec soin.

Adapte le texte, pas la vidéo. Le short reste le même ; la légende, elle, suit les usages du lieu : plus courte ici, plus descriptive là. Vérifie aussi les règles propres à chaque plateforme : certaines demandent ton accord explicite avant chaque publication automatisée. La page [YouTube Shorts](/youtube-shorts) décrit le parcours complet, de la proposition à la mise en ligne.

### Et les commentaires ?

Un short publié n'est pas un short terminé. Les premières réponses sous une vidéo donnent le ton des suivantes : passe quelques minutes à répondre dans l'heure qui suit la mise en ligne. C'est aussi là que tu apprends ce que les gens ont compris, ou pas, de ton moment.

## Relier les shorts au live

Un short n'est pas une fin en soi. Il doit donner envie de venir te voir en direct, ou au moins de s'abonner pour ne pas manquer le suivant.

Dis clairement quand tu streames. Une ligne dans la description, toujours la même, suffit : les jours, l'heure, le jeu du moment. Mets le lien vers ta chaîne là où le réseau l'autorise. Et pendant tes lives, rappelle que les meilleurs moments sortent en shorts : les personnes présentes les partageront d'autant plus volontiers qu'elles y étaient.

Tu peux aussi suivre ce que rapportent tes liens. Un lien suivi placé sous tes shorts te montre combien de personnes cliquent, et depuis quel réseau, sans rien garder sur elles. La page [Streamers Twitch](/streamers-twitch) explique comment la connexion de ta chaîne simplifie tout cela.

## Lire ses résultats sans s'y perdre

Les tableaux de chiffres donnent vite le tournis. Trois questions suffisent pour commencer :

- quel short a été le plus regardé ce mois-ci, et qu'avait-il de particulier ?
- sur quel réseau tes shorts trouvent-ils le plus facilement leur public ?
- les jours où tu publies, vois-tu arriver de nouvelles personnes sur ton live ?

Ne tire pas de conclusion d'une seule vidéo. Un short peut décoller pour une raison qui t'échappe, ou rester discret malgré toutes ses qualités. C'est la tendance sur plusieurs semaines qui compte.

Note aussi ce que tu changes. Si tu modifies en même temps l'heure, le titre et le réseau, tu ne sauras jamais lequel des trois a compté. Un seul changement à la fois, et les résultats deviennent lisibles.

## Ce que tu peux faire dès ton prochain live

Que tu streames depuis Nancy ou d'ailleurs, voici un plan simple pour la semaine qui vient :

- choisis les trois meilleurs moments de ton dernier live ;
- programme-les sur trois jours, à la même heure ;
- note ce qui se passe, sans rien changer d'autre ;
- la semaine suivante, décale l'heure et compare.

En un mois, tu sauras à quelle heure ton public répond le mieux. Et si tu veux gagner du temps, laisse l'outil programmer les publications à l'heure conseillée : tu gardes la validation de chaque short. L'essai gratuit est présenté sur la page [Tarifs](/tarifs).
""",
    },
)
