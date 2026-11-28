# deno : le moteur JavaScript que yt-dlp emploie pour lire YouTube (le node de Debian n'est plus reconnu : essai du
# 16/11/2026, « JS runtimes: node-20.19.2 (unsupported) », puis refus « Sign in to confirm you're not a bot »).
# Épinglé par empreinte (relecture du 16/11) : une étiquette se republie, l'empreinte non (image du 21/10/2026).
FROM denoland/deno:bin-2.9.8@sha256:b507583d3c68ba69f3ed2ce5969ae5b8b70f43421c781279c7aea06435263543 AS deno

# Image de base épinglée par empreinte, elle aussi (audit du 16/11/2026) : Python 3.12.16, image du 05/11/2026.
# Pour la mettre à jour : docker pull python:3.12-slim, puis reprendre l'empreinte de « docker images --digests ».
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
COPY --from=deno /deno /usr/local/bin/deno

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app

# ffmpeg avec libass (sous-titres) et zoompan ; libglib pour OpenCV ; node pour que yt-dlp lise YouTube.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libglib2.0-0 nodejs curl \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Transcription locale : seulement dans l'image de la machine de calcul (infra/calcul/superviseur.sh construit avec
# --build-arg TRANSCRIPTION_LOCALE=1). L'image du site n'en a pas besoin (elle transcrit par la passerelle) et ne
# prend pas ses ≈ 310 Mo. Le modèle, lui, n'est dans aucune image (téléchargé au premier usage).
COPY requirements-calcul.txt .
ARG TRANSCRIPTION_LOCALE=0
RUN if [ "$TRANSCRIPTION_LOCALE" = "1" ]; then \
      pip install --no-cache-dir -r requirements.txt -r requirements-calcul.txt; \
    fi

# Modèles d'expression (visage, voix) : téléchargés et vérifiés à la construction, AVANT le code — une nouvelle
# version du code ne les retélécharge pas (cache des couches ; la machine de calcul reconstruit à chaque mise en
# production). Le script ne lit rien du paquet ; il écrit dans voilaclip/assets/models, que COPY ne retire pas.
COPY scripts/telecharger_modeles.py ./scripts/telecharger_modeles.py
RUN python scripts/telecharger_modeles.py

COPY voilaclip ./voilaclip
COPY scripts ./scripts

# /data/live : le dossier des segments du direct, partagé avec MediaMTX (deploy/docker-compose.yml) — un volume neuf
# prend le propriétaire de ce dossier (10001), sans quoi MediaMTX ne pourrait pas y écrire.
RUN useradd --uid 10001 --create-home voilaclip && mkdir -p /data/live && chown -R voilaclip /data
USER voilaclip

# L'image tourne en production par défaut : sans SECRET_KEY ni TOKENS_KEY du coffre elle refuse de démarrer,
# et la connexion de développement n'existe pas. Essai local de l'image : -e VOILACLIP_ENV=dev.
# (Posé après les étapes de construction : elles n'ont pas les secrets.)
ENV VOILACLIP_ENV=prod
# Le commit construit (Coolify le passe à la construction ; le superviseur de la machine de calcul aussi) : le site
# le publie avec l'empreinte de son code, et la machine construit EXACTEMENT ce commit (voilaclip/calcul.py).
# En dernier : sa valeur change à chaque commit sans défaire le cache des couches précédentes.
ARG SOURCE_COMMIT=""
ENV SOURCE_COMMIT=$SOURCE_COMMIT

EXPOSE 8000
# Bêta : le site et le worker dans le même conteneur (voilaclip.serve) ; WORKER_IN_WEB=0 pour les séparer.
CMD ["python", "-m", "voilaclip.serve"]
