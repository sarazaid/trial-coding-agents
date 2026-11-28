# VoilaClip — plan

Outil SaaS pour streamers : d'un live ou d'une vidéo longue, il trouve les moments
forts, en fait des shorts verticaux prêts à poster (sous-titres, miniature, titre,
hashtags) et les publie après validation du streamer.

Premier utilisateur : Jérémy GIOVENALE (Twitch « sukoplay »).

> **Nom : VoilaClip** (choisi par Benjamin le 14/11/2026, compris en français et en anglais :
> « Voilà, ton clip »). `voilaclip.com`, `.fr` et `.app` étaient libres ce jour-là. Écartés :
> « AutoClip » (autoclip.dev vend exactement ce produit), « AutoShorts » (autoshorts.ai),
> HypeCut, ClutchClip, ComboClip (produits existants). Réserve : « Voilà » est aussi le nom
> d'une plateforme de vidéo en direct d'Orange et Publicis : recherche INPI/EUIPO avant
> d'acheter les domaines. La marque vit dans un seul réglage (`BRAND_NAME`).

---

## 1. Architecture

```
                ┌──────────── entrées ────────────┐
 glisser-déposer│ VOD Twitch │ lien YouTube │ OBS (étape 2)
 (envoi par     │ (yt-dlp,   │ (yt-dlp,     │ RTMP/SRT → MediaMTX
  morceaux)     │ propriété  │ propriété    │ segments de 10 s
                │ vérifiée)  │ vérifiée)    │
                └─────┬──────┴──────┬───────┴──────┬──────────┘
                      ▼             ▼              ▼
                ┌──────────────────────────────────────────┐
                │  API FastAPI (site public + application) │──── Twitch EventSub (webhook) :
                │  Postgres : comptes, sources, moments,   │     chat en direct, live on/off,
                │  shorts, publications, file de tâches    │     commande !clip
                └─────┬────────────────────────────────────┘
                      │ table `jobs` (SELECT … FOR UPDATE SKIP LOCKED)
                      ▼
                ┌──────────────────────────────────────────┐
                │  Worker(s) Python + ffmpeg                │
                │  1. ingest   : téléchargement, ffprobe    │
                │  2. analyze  : signaux voix/chat/image/jeu│
                │                → score → fenêtres          │
                │  3. transcribe : fenêtres retenues         │
                │  4. render   : 9:16, sous-titres animés,  │
                │                zoom, miniature, textes     │
                │  5. publish  : YouTube (puis TikTok, IG…) │
                └─────┬────────────────────────────────────┘
                      ▼
           stockage : disque /data en MVP → Object Storage (S3) ensuite
```

### Pile technique

| Bloc | Choix | Pourquoi |
| --- | --- | --- |
| API, site public, application | Python 3.12, FastAPI, Jinja2 rendu serveur, un peu de JS sans framework | Un seul conteneur ; rendu serveur exigé par la skill SaaS (SEO, moteurs génératifs) ; même langage que le traitement vidéo |
| Base | Postgres (Coolify) ; SQLite en local et en test | SQLAlchemy 2, mêmes modèles partout |
| File de tâches | Table `jobs` en base, verrou `SKIP LOCKED`, reprises avec délai | Pas de Redis à opérer ; suffisant jusqu'à des centaines de tâches/heure |
| Vidéo | ffmpeg (filtres, libass pour les sous-titres, x264) | Standard, CPU seul |
| Audio | numpy sur PCM 16 kHz : volume, brillance, modulation à 3–7 Hz (rires) | Aucun modèle lourd ; le modèle d'émotion vient à l'étape 2 |
| Image | OpenCV (visage de la webcam, mouvement, écran gris/rouge), OCR ONNX sur les zones du jeu | Tourne sur CPU, faible mémoire |
| Transcription | Passerelle IA ASphere (API compatible OpenAI, horodatage par mot) ; repli local whisper (faster-whisper) | Coût maîtrisé : seulement les fenêtres candidates |
| Titres, hashtags | Passerelle IA, `gpt-5.6-luna`, **sans `temperature`** | Règle de coût ASphere ; repli sur des gabarits si la passerelle ne répond pas |
| Miniatures | Pillow (image du moment, visage, texte court) | Rien à payer à l'image |
| Publication | API YouTube Data v3 (envoi résumable) ; TikTok, Instagram, X par leurs API ou par Zernio | Jetons chiffrés AES-GCM, jamais de mot de passe |
| Hébergement | Coolify (Scaleway), un conteneur `web` + N conteneurs `worker` | Comme les autres SaaS ASphere |
| Secrets | Coffre (console.asphere-lab.fr) → variables Coolify | Jamais dans le dépôt |

### Multi-locataires

Chaque ligne porte `account_id`. Toutes les requêtes de l'application passent par
`current_account()` et filtrent dessus ; un test vérifie qu'un compte ne lit ni les
sources, ni les moments, ni les shorts d'un autre. Les fichiers sont rangés sous
`/data/<account_id>/…` et servis seulement après contrôle du propriétaire.

### Détection des moments forts

Chaque signal donne une courbe à la seconde, normalisée par rapport au **niveau
habituel du live** (médiane glissante sur 2 minutes) : un streamer qui crie tout le
temps ne voit pas tout son live classé « fort ».

| Signal | Mesure | MVP |
| --- | --- | --- |
| Voix : volume | pics de dB au-dessus de la médiane glissante | oui |
| Voix : cris | volume + brillance (centroïde spectral) élevés | oui |
| Voix : rires | modulation de l'enveloppe entre 3 et 7 Hz (rythme des « ha ha ») | oui |
| Voix : mots-clés | transcription des fenêtres candidates (« non non non », « c'est pas possible », « let's go », « clip ») | oui |
| Voix : émotion | modèle audio d'émotion (ONNX) | étape 2 |
| Chat | messages / 5 s, emotes (KEKW, LUL, Pog…), « GG », « clip it », décalage de ~5 s retiré | oui (chat enregistré en direct par EventSub ou importé) |
| Jeu | OCR sur les zones du jeu : ÉLIMINÉ, WASTED, VICTOIRE, DÉFAITE… + écran qui passe au gris (mort LoL, GTA) ou au rouge | oui : générique + Fortnite, Valorant, LoL, Clash Royale, GTA |
| Image : visage | surprise, rire, rage sur la webcam | étape 2 |
| Image : mouvement | changement brusque entre deux images | oui |
| Marqueurs | marqueurs de stream Twitch, commande `!clip`, raccourci (API) | oui (API + Twitch) |
| Parole | transcription ENTIÈRE du live lue par le modèle de la passerelle : histoires, blagues, phrases cultes dites sans crier (`media/parole.py`, réglage `MOMENTS_PAROLE`, coupable par espace) | oui depuis le 20/11/2026 (banc : `docs/BANC-ANALYSE.md`) |
| Image : planche | planches 4×4 d'images du live (une toutes les 30 s, 15 s pour un jeu d'action) lues par le modèle de la passerelle : phases, nom du jeu, instants, phrases d'action (`media/planche.py`, réglage `PLANCHE`, coupable par espace) | oui depuis le 21/11/2026 (banc : `docs/BANC-ANALYSE.md` § 7) |

Score = Σ poids × signal + bonus d'événement (mort, victoire, marqueur). Les poids
sont **par compte** : chaque moment accepté ou refusé par le streamer ajuste ses
poids (régression logistique en ligne, bornée), et ses corrections de début/fin
ajustent les marges avant/après. Le streamer qui refuse tous les « rires » finit
par ne plus en recevoir.

Choix des fenêtres : pics séparés d'au moins 45 s, fenêtre de 20 à 60 s (12 à 20 s
avant le pic, 4 à 10 s après), bornes calées sur un silence. Nombre de shorts : 3
à 5 pour 1 h, jusqu'à 15 pour un long live.

### Montage

- 9:16, 1080×1920, 30 i/s, x264, son normalisé à −14 LUFS.
- **Empilé** si une webcam est trouvée (webcam en haut, jeu recadré en bas, centré
  sur le mouvement) ; sinon **jeu entier sur fond flouté**. Le streamer peut régler
  les deux rectangles une fois pour sa chaîne.
- Sous-titres animés (2 à 4 mots à la fois, mot courant surligné et grossi), police
  libre (OFL) embarquée.
- Accroche en haut pendant les 3 premières secondes, zoom progressif sur le pic.
- Étape 2 : carton « Quelques instants plus tard… » **dessiné par nous**,
  enchaînement saccadé des morts puis le passage réussi, ralenti, effets sonores
  libres de droits (bibliothèque créée ou sous licence CC0, liste tenue à jour).

### Publication

Le cycle d'un short : `proposé → validé | refusé | corrigé → programmé → publié`.
Rien ne part sans validation, sauf la règle que le streamer active lui-même
(« publier seul au-dessus du score X, sur tel réseau »).

---

## 2. Coûts estimés par heure de vidéo

Hypothèses : VOD 1080p60 à 6 Mb/s (≈ 2,7 Go/h), 5 shorts de 40 s par heure,
source gardée 7 jours. Prix à reconfirmer sur les grilles en vigueur.

| Poste | Détail | Par heure de vidéo |
| --- | --- | --- |
| Calcul analyse | ≈ 8 min d'un serveur 4 vCPU (images clés seulement, OCR sur zones) | ≈ 0,015 € |
| Calcul montage | 5 × 40 s en 1080×1920, ≈ 4 min | ≈ 0,008 € |
| Transcription | fenêtres candidates seulement, ≈ 20 min d'audio × 0,006 $/min | ≈ 0,11 € (0,33 € si tout le live) ; ≈ 0 € en whisper local |
| Titres, hashtags | 5 appels `gpt-5.6-luna`, ≈ 2 k jetons chacun | < 0,01 € |
| Stockage | 2,7 Go × 7 jours en stockage objet | ≈ 0,01 € |
| Trafic sortant | 5 shorts ≈ 150 Mo vers les réseaux | ≈ 0 € (franchise mensuelle) |
| **Total** | | **≈ 0,15 € à 0,40 € / h** |

Le vrai coût fixe est le worker : un serveur 4 vCPU / 16 Go allumé en permanence
coûte de l'ordre de 70 à 100 € par mois et traite environ 150 heures de vidéo par
jour. Tant qu'il y a peu de clients, un seul worker suffit ; on en ajoute quand la
file dépasse 30 minutes d'attente. Aucun GPU n'est nécessaire au MVP.

### Paliers proposés (à valider, règle de marge ×2,5 minimum sur le coût variable)

| Palier | Prix | Heures traitées / mois | Réseaux | Publication auto | Coût variable max |
| --- | --- | --- | --- | --- | --- |
| Essai | 0 €, 14 jours | 5 h | 1 | non | 2 € |
| Créateur | 19 € / mois | 20 h | 2 | non | 8 € |
| Pro | 39 € / mois | 60 h | tous | oui | 24 € → marge ×1,6 au plafond, à revoir si les vrais coûts sont hauts |
| Studio | 99 € / mois | 200 h | tous, plusieurs chaînes | oui + A/B | 80 € au plafond |

Les plafonds se calculent avec l'hypothèse haute (0,40 €/h) ; avec la transcription
locale on reste sous 0,15 €/h et toutes les marges dépassent ×2,5. **À trancher.**

---

## 3. MVP (2 à 3 semaines)

Parcours : vidéo glissée-déposée ou VOD Twitch → moments forts (voix + chat + morts)
→ 3 à 5 shorts verticaux sous-titrés avec titre et miniature → validation →
publication YouTube Shorts.

| Semaine | Livré |
| --- | --- |
| 1 | Socle : comptes, connexion Twitch et Google, envoi par morceaux, file de tâches, ffprobe ; analyse voix + image (morts, écran gris) ; fenêtres ; premier rendu 9:16 |
| 2 | Chat Twitch (EventSub en direct, import), VOD Twitch par URL, transcription des fenêtres, sous-titres animés, miniatures, titres et hashtags ; écran de validation (lecture, début/fin, titre, miniature) |
| 3 | Publication YouTube (OAuth, envoi résumable, date programmée), apprentissage des poids, site public (pages légales, formulaire, sitemap, robots, llms.txt), recette avec Jérémy sur un vrai live |

Critère de sortie : sur un live de Jérémy, au moins 3 des 5 shorts proposés sont
jugés publiables par lui sans retouche autre que le titre.

## 4. Étapes suivantes — état au 14/11/2026

Tout est codé et testé en local (61 tests) ; rien n'est déployé (gel des mises en prod).

| Étape | État |
| --- | --- |
| Expressions : visage, voix, sens des phrases, scène | fait : FER+ en ONNX local (visage), intensité de la voix sans modèle (volume, hauteur, débit ; l'émotion de la voix par wav2vec2 est retirée le 21/11/2026), avis du modèle de la passerelle (texte + 2 images), lexique en repli ; désactivable par le streamer |
| Flux OBS en direct | fait : MediaMTX (RTMP/SRT, clé par streamer), short pendant le live sur marqueur ou moment net, analyse complète à la fin ; testé avec des segments simulés, pas encore avec un vrai OBS |
| Autres réseaux | fait par Zernio : TikTok (accord explicite), Instagram Reels, X, Facebook, et YouTube sans audit Google ; depuis le 21/11/2026 Threads, Bluesky, Pinterest, LinkedIn, Discord, Telegram (Snapchat et Reddit codés, fermés par `RESEAUX_FERMES`) — `docs/POSTS.md` § 2 b ; non essayé en vrai (clé absente) |
| Montages comiques | fait : compilation des morts puis réussite, carton maison, ralenti, effets sonores calculés |
| Tableau de bord | fait : vues par réseau et par live, meilleurs shorts, abonnés gagnés, meilleure heure apprise, A/B séquentiel des titres YouTube |
| Stripe | fait : Checkout, portail, webhook filtré, quotas d'heures, de réseaux, de publication automatique ; prix à créer à la main |
| Lien ERP « Streaming » | fait côté VoilaClip : liens `/l/<code>`, API `/public/streaming/clics` ; côté ERP à faire avec sa session |
| Revenue OS | fait : e-mail « shorts prêts » par son API, synthèse lue par Revenue OS ; activité et clé à créer |
| Blog du site public | fait : file de mots-clés, rédacteur sous garde-fous, cadence, `/admin/blog`, IndexNow ; aucun article encore (clé de passerelle requise) |

## 5. Risques et décisions à prendre

| Sujet | Risque | Proposition |
| --- | --- | --- |
| Téléchargement des VOD Twitch | Aucune API officielle ne fournit le fichier ; yt-dlp passe par les points d'accès internes de Twitch | Seulement les VOD de la chaîne connectée (identifiant vérifié) ; chemin officiel de repli : le streamer télécharge sa VOD depuis son tableau de bord et la glisse ; à terme le flux OBS rend ce point inutile |
| Chat des VOD passées | L'API officielle ne donne pas le chat d'une VOD | Enregistrer le chat en direct (EventSub) dès la connexion du compte ; pour l'historique, import d'un fichier de chat fourni par le streamer |
| Liens YouTube | Les conditions de YouTube interdisent le téléchargement hors outils prévus | Seulement des vidéos de la chaîne connectée (vérifié par l'API) ; sinon envoi du fichier |
| Envoi YouTube par API | Les projets Google non audités voient leurs envois forcés en privé (règle documentée depuis 2020, son maintien en 2026 est contradictoire) ; quota de 10 000 unités/jour (≈ 6 envois) | Projet Google Cloud dédié, demande d'audit et de quota dès la semaine 1 ; en attendant, envoi en privé et passage en public par le streamer |
| Droits des jeux | Politiques de monétisation propres à chaque éditeur | Fiche par jeu dans `games.py` (lien vers la politique, statut vérifié/non vérifié) affichée au streamer |
| RGPD du chat | Pseudonymes de spectateurs | Pseudonyme haché (sel par compte), texte gardé 30 jours puis supprimé, seules les courbes agrégées restent |
| Fournisseurs | Ne jamais les citer en public | La politique de confidentialité nomme des catégories de sous-traitants, et l'hébergeur (obligation légale) |
| Mise en prod | Gel des mises en prod de tous les projets depuis le 09/11 | Développement et recette en local ; rien n'est déployé avant la levée du gel |
| Modèles d'émotion | Données d'entraînement sous licence non commerciale (RAVDESS, FER2013) | Avis juridique, ou modèles entraînés sur des données sous licence commerciale, ou canaux coupés en production |
| Règlement européen sur l'IA | Reconnaissance des émotions : obligation d'informer | Déclaré dans la politique de confidentialité, réglage pour couper |
