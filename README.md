# VoilaClip

Les lives des streamers deviennent des shorts : l'outil trouve seul les moments forts
d'un live ou d'une vidéo longue, monte des shorts verticaux sous-titrés avec titre,
miniature et hashtags, et les publie après validation du streamer.

SaaS ASphere. Premier utilisateur : Jérémy GIOVENALE (Twitch « sukoplay », YouTube « @SuKoPlayy »).
Marque : **VoilaClip** (choisie le 14/11/2026 ; `.com`, `.fr` et `.app` libres à cette date, à vérifier
à l'INPI et à l'EUIPO avant d'acheter les domaines). Elle se règle dans `BRAND_NAME`.

- Plan, architecture, coûts, décisions : [`docs/PLAN.md`](docs/PLAN.md)
- ERP (canal « Streaming ») : [`docs/erp-streaming.md`](docs/erp-streaming.md) — Revenue OS : [`docs/revenueos.md`](docs/revenueos.md)
- Conventions de code (où ranger un modèle, une route, un texte ; pages publiques traduites) : [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md)

## Ce que fait l'outil

```
fichier glissé (morceaux, reprise) ┐
VOD Twitch / vidéo YouTube         ├─► ingest ─► analyze ─────────► render ─────────► validation ─► publish
de la chaîne connectée             │   ffprobe   voix, chat, jeu,     9:16, sous-titres,   titre, coupe,  YouTube, TikTok,
direct OBS (MediaMTX)              ┘             visage, voix, sens   zoom, ralenti,       miniature,     Instagram, X,
  └─ short pendant le live                        → score → moments   compilations         réseaux        Facebook
```

| Détection | Comment |
| --- | --- |
| Voix | volume et brillance (relatifs au live et à son rang), rires (enveloppe régulière à 3–7 Hz), mots-clés de la transcription |
| Intensité de la voix | sur les moments candidats : volume, hauteur (F0 par YIN), étendue de la hauteur et débit de parole, comparés aux autres moments de la vidéo ; numpy seul, sans modèle, aucune émotion (`VOIX_PROSODIE`, depuis le 21/11/2026 : l'ancien modèle d'émotion de la voix est retiré) |
| Visage | émotion du visage de la webcam (FER+, ONNX, local), seconde par seconde |
| Sens et scène | le modèle de la passerelle lit la transcription, le chat et deux images du moment (drôle, rage, surprise, épique…) ; lexique en repli |
| Planche | une image du live toutes les 30 s (15 s pour un jeu d'action), gardée pendant le balayage ; seize par planche, lues par le modèle de la passerelle : phases du live (jeu, menus, attente, hors jeu…), nom du jeu, instants et phrases d'action. Retire les moments en attente ou hors jeu, pénalise les menus, ajoute ses instants comme candidats (`media/planche.py`, `PLANCHE`, coupable par espace, depuis le 21/11/2026) |
| Chat | enregistré en direct par EventSub (pseudos hachés) ou importé ; afflux et réactions |
| Jeu | OCR des bandeaux (ÉLIMINÉ, VICTOIRE, WASTED…) par jeu, écran gris ou rouge, mouvement |
| Marqueurs | `!clip`, marqueurs Twitch, jeton OBS / Stream Deck |
| Préférences | chaque short gardé ou refusé, chaque coupe corrigée, ajuste le compte |

Ce que le streamer choisit, pas l'IA (`voilaclip/modes.py`, 18/11/2026) : **Shorts** (un short = une réaction, la
hausse de voix, ≈ 30 s avant et 15 s après, toutes celles de la vidéo, sans nombre à donner), **Compilations** (dans
une même partie), **Mèmes** (non, automatiques, ou choisis short par short). Par défaut : des shorts, sans mème.
Formule offerte sans paiement : `billing.offrir` (`POST /api/admin/comptes/<id>` `{"offert": true, …}`).
Shorts pendant le live : `docs/DIRECT.md`.

| Montage | |
| --- | --- |
| Clip | webcam + jeu ou fond flouté, sous-titres animés, accroche, zoom sur le pic, ralenti rejoué à la fin |
| Compilation | morts enchaînées (accéléré, « boum », compteur), carton « Quelques instants plus tard… » dessiné ici, puis la réussite — ou « Toujours pas… » |
| Sons | effets fabriqués par calcul (aucun extrait, aucune musique de tiers) |

Publication : YouTube en direct (API Google) ou par Zernio ; TikTok (accord explicite du
streamer), Instagram Reels, X, Facebook, Threads, Bluesky, Pinterest, LinkedIn, Discord et Telegram
par Zernio (Snapchat Spotlight et Reddit codés, fermés par `RESEAUX_FERMES` tant que le service ne
les ouvre pas ; `docs/POSTS.md` § 2 b). Rien ne part sans validation, sauf la règle « publier seul
au-dessus du score X » (formules Pro et Studio).

Snapchat et Reddit, en attendant : publication assistée (vidéo de 60 s, texte à copier, page du réseau, « J'ai
publié » ; `docs/POSTS.md` § 2 c). Onglet « Ambassadeur » (ambassadeurs et administrateurs) : messages prêts à copier
pour d'autres communautés de streamers, mention du statut (équipe ou collaboration commerciale) et lien suivi posés
par le code, versions rédigées validées par un administrateur avant toute copie, suivi des inscriptions
(`docs/kit-campagnes.md` § 7).

Tableau de bord : vues par réseau et par live, meilleurs shorts, abonnés gagnés, meilleure
heure apprise sur les publications du compte, titres A/B séquentiels sur YouTube.
Liens suivis `/l/<code>` sous les shorts (boutique, affiliation, sites d'ASphere → ERP).
Abonnements Stripe : Essai (14 j, 5 h), Créateur 19 €, Pro 39 €, Studio 99 € (grille à valider).

## Lancer en local

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m scripts.telecharger_modeles      # modèle d'émotion du visage
copy .env.example .env          # DEV_LOGIN=1 permet d'entrer sans OAuth
.venv\Scripts\python -m uvicorn voilaclip.web.app:app --reload     # http://localhost:8000
.venv\Scripts\python -m voilaclip.worker                           # second terminal
```

ffmpeg avec libass dans le PATH ; node (ou deno) pour que yt-dlp lise YouTube. Sur un poste à
8 Go, `FFMPEG_THREADS=2`.

Recette sur une vraie vidéo (sans interface ni OAuth, vidéos de streamers qui ont donné leur accord) :

```powershell
.venv\Scripts\python -m scripts.recette --url https://www.twitch.tv/videos/<id> --debut 600 --duree 3600 --compte sukoplay
.venv\Scripts\python -m scripts.recette --url https://www.youtube.com/watch?v=<id> --compte sukoplay
```

Vidéo de test sans contenu de tiers : `python -m scripts.make_sample samples\live-test.mp4`.
Tests : `python -m pytest -q` (61 tests, sans réseau). Blog : `python -m scripts.blog --help`. Contrôle d'un site en ligne : `python -m scripts.controle_site <adresse>`.

## Recette visuelle

Voir chaque page avec un contenu réaliste, sans compte ni clé (tout est fictif, rien ne sort de la machine).

- `python -m scripts.seed_demo` pose dans la base courante « Chaîne démo » (Pro : 3 vidéos, 11 moments et leurs
  shorts dans tous les états, publications, liens suivis, relevés, blog, contacts) et un « Nouveau compte » vide.
  Sur `/connexion`, connexion de développement au nom « Démo » (ou « Nouveau compte »). Relancer ne duplique rien ;
  refusé en production ; aucune tâche n'est mise en file.
- `python -m scripts.captures --sortie DOSSIER --nom NOM [--public] [--compte NOM] [--largeurs 1440,390]
  [--theme clair|sombre] [--env CLÉ=VALEUR] [--toutes] chemin… [--attendu-404 chemin…]` : application lancée sur
  une base jetable, JPEG pleine page (bureau, mobile), code HTTP, débordement horizontal et erreurs de console
  affichés, code de sortie 1 si une page répond 400 ou plus. `{source}`, `{short}`, `{article}`… désignent les
  objets de démonstration (`--help`). Demande Playwright (`pip install playwright`, `playwright install chromium`).
- `tests/test_seed_demo.py` : toutes les pages se rendent avec ces données ; une page nouvelle s'ajoute à
  `PAGES_PUBLIQUES` ou `PAGES_APPLICATION` de `scripts/captures.py` (testée, et capturée par `--toutes`).

## En ligne (bêta fermée)

- **https://voilaclip.asphere-lab.fr** depuis le 14/11/2026, non indexé, entrée sur invitation.
- Coolify : projet « VoilaClip », application `voilaclip-beta` (`vkyoufmyzbccth4rv7ucsui5`, Dockerfile,
  site + worker dans un conteneur, 3 CPU / 6 Go, volume `/data`), Postgres `voilaclip-db`.
  Redéployer : `POST https://coolify.asphere-lab.fr/api/v1/deploy {"uuid": "vkyoufmyzbccth4rv7ucsui5"}`.
- Passerelle IA : projet « VoilaClip » (plafond 15 € / 30 jours, `gpt-5.6-luna` et `whisper-1`).
- Invitations : `POST /api/admin/invitations {"nom", "email"?, "twitch": [...], "youtube": [...]}` avec
  `Authorization: Bearer <ADMIN_API_TOKEN>` → lien `/invitation/<jeton>` (usage unique, 30 jours au plus).

## Configuration

Tout est dans [`.env.example`](.env.example) ; en production, valeurs du coffre posées dans Coolify.

| À créer avant la mise en service | Notes |
| --- | --- |
| Clé de **projet** « voilaclip » sur la passerelle IA | `gpt-5.6-luna` (textes, avis sur les moments) + un modèle de transcription horodaté au mot ; plafond mensuel |
| Application Twitch | redirection `{BASE_URL}/auth/twitch/callback` ; `TWITCH_EVENTSUB_SECRET` |
| Projet Google Cloud (facultatif si YouTube passe par Zernio) | API YouTube Data v3 ; audit et quota à demander tôt |
| Clé Zernio | profil Zernio par streamer (référence `voilaclip:<compte>`) |
| Stripe | trois prix créés à la main ; webhook `{BASE_URL}/webhooks/stripe` ; seuls les objets `metadata.produit=voilaclip` sont lus |
| MediaMTX | machine « direct » (`infra/direct/README.md`) : RTMPS 1936, RTMP 1935, SRT 8890/udp, `LIVE_HOST`, `LIVE_HOOK_SECRET`, `DIRECT` ; développement : `deploy/mediamtx.yml` |
| Revenue OS | activité VoilaClip, domaine d'envoi vérifié, clé liée `mail:transactional` |
| ERP | `STREAMING_ERP_KEY` donnée à la session ERP |
| Prospection des streamers (facultatif, `/admin/prospection`) | `YOUTUBE_API_KEY` (clé à part, projet Google dédié), `REVENUEOS_PROSPECTION_KEY` (`mail:write`, `mail:read`), `REVENUEOS_COLD_DOMAIN` ; sans eux l'outil est inerte (`docs/kit-campagnes.md`) |

## Organisation du code

| Dossier | Rôle |
| --- | --- |
| `voilaclip/media/` | ffmpeg, signaux audio, image (OCR, webcam), expressions (visage, voix, sens), chat, score, transcription, sous-titres, rendu 9:16, montages, effets sonores, miniatures |
| `voilaclip/integrations/` | Twitch, Google/YouTube, Zernio, téléchargement |
| `voilaclip/pipeline.py`, `live.py` | tâches du worker : ingest, analyze, render, publish, direct, A/B, relevés, purge |
| `voilaclip/billing.py`, `stats.py`, `links.py`, `blog.py`, `revenueos.py` | abonnements, tableau de bord, liens suivis, blog, Revenue OS |
| `voilaclip/web/` | site public rendu serveur, application, API, webhooks |
| `deploy/` | compose Coolify (`web`, `worker`, `mediamtx`, `postgres`), configuration MediaMTX |
| `infra/direct/` | machine « direct » : MediaMTX durci, veilleur et passages du live (`ROLE=direct`), amorce, essai d'un faux OBS, mise en production |

## Règles maison appliquées

- Jamais de `temperature` envoyée à `gpt-5.6-luna`.
- Aucun fournisseur ni modèle cité sur le site public (un test le vérifie) ; l'hébergeur est nommé (obligation légale).
- Contact par formulaire uniquement, aucun téléphone ; aucun traceur avant consentement.
- Chat minimisé (pseudo haché, texte effacé à 30 jours), vidéos d'origine effacées à 7 jours, clics sans IP (13 mois).
- Lecture des émotions déclarée (règlement européen sur l'IA) et désactivable par le streamer.
- Compte Stripe partagé : on ne touche qu'aux objets marqués VoilaClip.
- E-mails par Revenue OS uniquement, jamais vers une adresse d'essai.
- Aucune mise en prod pendant les webinaires de Loge (1er mardi du mois, 11 h – 15 h 30, et webinaires en direct).

## Limites connues

- Les deux modèles d'émotion sont entraînés sur des données sous licence non commerciale : à
  trancher avant la production (`voilaclip/assets/models/LICENCES.md`).
- Le modèle de voix est entraîné en anglais : il lit surtout l'intensité.
- yt-dlp pour les VOD Twitch et YouTube : réservé aux vidéos de la chaîne connectée.
- Le chat des VOD passées n'est pas disponible par l'API Twitch (seulement en direct, ou par export).
- Le dossier du projet s'appelle encore `Projets\autoshort` (verrouillé par un autre programme au
  moment du renommage) : le renommer en `Projets\VoilaClip` quand VS Code est fermé.
