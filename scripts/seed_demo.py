"""Données de démonstration complètes, pour voir chaque écran avec un contenu réaliste (recette visuelle).

    python -m scripts.seed_demo                # dans la base de DATABASE_URL, fichiers sous DATA_DIR
    python -m scripts.seed_demo --sans-medias  # sans fabriquer les vidéos ni les miniatures
    python -m scripts.seed_demo --admin        # avec la matière du tableau de bord d'administration

Tout est FICTIF : aucune vraie personne, aucun contenu de tiers, aucun jeton de réseau.
- « Chaîne démo » (formule Pro) est le compte de la connexion de développement : sur /connexion,
  entre le nom « Démo ». Trois vidéos (prête, en analyse, en échec), onze moments et leurs shorts dans
  tous les états, publications, liens suivis, relevés d'abonnés, articles de blog, demandes de contact.
- « Nouveau compte » (même connexion, nom « Nouveau compte ») est vide, en essai : les écrans sans donnée.
- Avec `--admin` (ou `seed(s, admin=True)`) : d'autres espaces fictifs et l'administrateur de démonstration,
  nom de connexion « Admin démo », pour les écrans de /admin (scripts/seed_admin.py).

Idempotent : relancer remet les objets de démonstration dans leur état de référence sans rien dupliquer
(identifiants fixes, voir `identifiant`). Déterministe : tirages par `random.Random` à graine fixe ; seules
les dates suivent le jour du lancement (trente jours de recul, publications programmées dans les jours à venir).
Passe par les modèles et les services du dépôt. Refusé en production (et sans DEV_LOGIN). Aucune tâche
n'est mise en file et aucune connexion ne porte de jeton : un worker lancé sur ces données ne publie rien.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.seed_demo_articles import ARTICLES

GRAINE = 20261114
NOM_DEMO = "Démo"              # nom à donner à la connexion de développement
COMPTE_DEMO = "Chaîne démo"
NOM_VIDE = "Nouveau compte"    # second compte, vide, en essai (arrivé par une invitation)
NOM_ADMIN = "Admin démo"       # administrateur de la plateforme (seulement avec `admin=True` : scripts/seed_admin.py)
JEU = "fortnite"
DUREE_LIVE = 7384.0            # la vidéo prête : 2 h 03


def identifiant(nom: str) -> str:
    """Identifiant fixe d'un objet de démonstration : 32 caractères hexadécimaux, comme `models.new_id`."""
    return hashlib.sha256(f"voilaclip-demo:{nom}".encode()).hexdigest()[:32]


SOURCE_PRETE = identifiant("source:prete")
SOURCE_ANALYSE = identifiant("source:analyse")
SOURCE_ECHEC = identifiant("source:echec")
# Repères des pages de démonstration : `{nom}` dans un chemin de scripts/captures.py.
REPERES = {
    "source": SOURCE_PRETE, "source_analyse": SOURCE_ANALYSE, "source_echec": SOURCE_ECHEC,
    "short": identifiant("short:1"),               # à valider, le mieux noté : la page de validation entière
    "short_valide": identifiant("short:6"),        # validé, sans date
    "short_programme": identifiant("short:4"),
    "short_publie": identifiant("short:3"),        # quatre réseaux, test A/B du titre
    "short_compilation": identifiant("short:7"),
    "short_refuse": identifiant("short:8"),
    "short_echec": identifiant("short:10"),        # montage en échec : ni vidéo ni miniature
    "short_echec_publication": identifiant("short:11"),
    "article": ARTICLES[0]["slug"],
    "espace": identifiant("admin:espace:lumen"),   # un espace de scripts/seed_admin.py (pages de /admin)
    # Lot « ambassadeur » (scripts/seed_ambassadeur.py, avec /admin) : l'ambassadeur « Kaz » et son groupe Facebook.
    "ambassadeur": identifiant("admin:membre:kaz:0"),
    "communaute": identifiant("ambassadeur:communaute:groupe"),
    # Jetons FIXES des deux liens de partage de démonstration (scripts/seed_partage.py) : un short, une sélection.
    "partage": identifiant("partage:short") + identifiant("partage:short:suite")[:11],
    "partage_selection": identifiant("partage:selection") + identifiant("partage:selection:suite")[:11],
}
# Avis du juge sur les moments de la vidéo prête : classe, potentiel (0 à 100). Sans entrée : pas de juge.
JUGE = {1: ("mort", 78), 2: ("rires", 71), 3: ("victoire", 92), 5: ("peur", 74), 6: ("surprise", 58),
        8: ("mort", 22), 9: ("rires", 63), 10: ("autre", 41), 11: ("victoire", 81)}
# Annotations de la vidéo prête (la vérité terrain) : moment confirmé → (classe, émotion, important, vendeur).
# Les moments 6, 8 et 10 ne sont pas confirmés (fausses alertes) ; le 4 vient d'un marqueur, le 7 d'une
# compilation ; une annotation de plus marque un bon moment que l'outil n'a pas proposé.
ANNOTATIONS = {1: ("mort", "rage", True, True), 2: ("rires", "drole", False, True), 3: ("victoire", "joie", True, True),
               5: ("peur", "peur", False, None), 9: ("rires", "drole", False, False),
               11: ("victoire", "joie", True, True)}

# Les onze moments de la vidéo prête. `sens` : émotion, intensité, drôle, intérêt, description (vide = lu
# d'après les mots seulement) ; `voix` : émotion, intensité, intensité relative au reste de la vidéo.
MOMENTS = (
    {"n": 1, "pic": 438.0, "avant": 17.6, "apres": 8.2, "score": 1.58, "etat": "ready",
     "etiquettes": ["rage", "death", "scream"], "ralenti": True,
     "sens": ("rage", 0.86, 0.35, 0.82, "Éliminé à la dernière seconde en sortant de sa cachette, il hurle de rage."),
     "voix": ("colère", 0.93, 0.82), "visage": "colère",
     "paroles": "Non non non, c'est pas possible, il était où celui-là ?",
     "accroches": ["IL ÉTAIT OÙ ?!", "MORT SUR LE COUP", "POURQUOI MOI"],
     "titres": ["Il sortait de nulle part 😱 | Fortnite", "La mort la plus bête de ma soirée | Fortnite",
                "J'aurais dû rester caché… | Fortnite"],
     "description": "Dernier cercle, une cachette parfaite… et quelqu'un que personne n'avait vu venir. "
                    "Abonne-toi pour ne rien rater des prochains lives."},
    {"n": 2, "pic": 1182.0, "avant": 14.0, "apres": 7.0, "score": 1.31, "etat": "ready",
     "etiquettes": ["drole", "laugh", "chat"], "ralenti": False,
     "sens": ("drole", 0.74, 0.91, 0.78, "Un fou rire éclate après une chute absurde, le chat s'emballe."),
     "voix": ("joie", 0.71, 0.41), "visage": "joie",
     "paroles": "Mais non, j'ai sauté tout seul dans le vide, j'en peux plus !",
     "accroches": ["J'EN PEUX PLUS", "FOU RIRE", "TOUT SEUL DANS LE VIDE"],
     "titres": ["J'ai sauté tout seul dans le vide 😂", "Le fou rire que personne n'attendait",
                "Impossible de garder mon sérieux"],
     "description": "Une chute, un silence, puis le fou rire. Le chat n'a rien arrangé."},
    {"n": 3, "pic": 1865.0, "avant": 20.0, "apres": 9.0, "score": 1.92, "etat": "published",
     "etiquettes": ["epique", "victory", "chat"], "ralenti": True, "miniature": 1,
     "sens": ("epique", 0.92, 0.2, 0.95, "Victoire arrachée au dernier échange, cri de joie et chat en folie."),
     "voix": ("joie", 0.97, 1.0), "visage": "surprise",
     "paroles": "Let's go ! On l'a fait, top 1, je n'y croyais plus du tout !",
     "accroches": ["ON L'A FAIT", "LE CLUTCH", "TOP 1"],
     "titres": ["Top 1 avec un seul point de vie | Fortnite", "Je n'y croyais plus… et pourtant 🏆 | Fortnite",
                "Le final le plus tendu de la soirée | Fortnite"],
     "description": "Un point de vie, un dernier adversaire, et tout le chat qui retient son souffle. "
                    "Le top 1 de la soirée, en entier."},
    {"n": 4, "pic": 2690.0, "avant": 16.0, "apres": 6.0, "score": 1.74, "etat": "scheduled", "origine": "marker",
     "etiquettes": ["marker", "laugh"], "ralenti": True,
     "sens": ("drole", 0.5, 0.0, 0.0, ""), "voix": ("joie", 0.58, 0.27),
     "paroles": "Clip ça, clip ça, c'est trop bête, mdr !",
     "accroches": ["CLIP ÇA", "IL FALLAIT LE GARDER", "REGARDE ÇA"],
     "titres": ["Le moment que le chat a demandé de garder", "Regarde ça jusqu'au bout 👀",
                "Le passage du live à revoir"],
     "description": "Le chat a tapé « !clip » : voilà pourquoi."},
    {"n": 5, "pic": 3133.0, "avant": 15.0, "apres": 6.5, "score": 1.24, "etat": "published", "mise_en_page": "stack",
     "etiquettes": ["peur", "scream", "face"], "ralenti": True,
     "sens": ("peur", 0.88, 0.55, 0.7, "Un adversaire surgit derrière lui, il sursaute et crie dans le micro."),
     "voix": ("peur", 0.9, 0.74), "visage": "peur",
     "paroles": "Aaah ! Il est là, il est là, derrière moi, cours !",
     "accroches": ["J'AI EU PEUR", "LE CRI", "DERRIÈRE TOI"],
     "titres": ["J'ai jamais crié aussi fort | Fortnite", "Il était juste derrière moi 😨 | Fortnite",
                "Le sursaut du live | Fortnite"],
     "description": "Je fouillais tranquillement un coffre. Lui aussi me cherchait."},
    {"n": 6, "pic": 3807.0, "avant": 20.5, "apres": 6.0, "score": 0.97, "etat": "approved", "debut_auto": 3791.0,
     "etiquettes": ["chat", "react"], "ralenti": False,
     "sens": ("surprise", 0.52, 0.4, 0.6, "Le chat prédit l'embuscade quelques secondes avant qu'elle n'arrive."),
     "voix": ("surprise", 0.44, 0.12),
     "paroles": "Attends, le chat l'avait dit… vous êtes des devins ou quoi ?",
     "accroches": ["LE CHAT AVAIT PRÉVENU", "TOUT LE MONDE A VU", "ILS LE SAVAIENT"],
     "titres": ["Le chat avait tout prédit", "Tout le monde l'avait vu venir sauf moi",
                "Mes spectateurs sont des devins"],
     "description": "Dix messages d'avertissement, zéro lu à temps."},
    {"n": 7, "pic": 4540.0, "avant": 0.0, "apres": 0.0, "score": 1.66, "etat": "published", "genre": "compilation",
     "etiquettes": ["compilation", "death", "victory"], "ralenti": False, "morts": (4310.0, 4372.0, 4441.0, 4498.0),
     "paroles": "Enfin ! Cinquième essai, c'est passé, je le savais !",
     "accroches": ["ENCORE UNE…", "ÇA SE PASSE MAL", "ENFIN !"],
     "titres": ["Combien de morts avant d'y arriver ? | Fortnite", "J'ai failli abandonner… | Fortnite",
                "La persévérance finit par payer | Fortnite"],
     "description": "Quatre tentatives ratées, une réussie. Quelques instants plus tard…"},
    {"n": 8, "pic": 5042.0, "avant": 16.0, "apres": 6.0, "score": 0.71, "etat": "rejected",
     "etiquettes": ["death"], "ralenti": True,
     "sens": ("neutre", 0.2, 0.05, 0.25, "Élimination banale en début de partie, sans réaction particulière."),
     "voix": ("calme", 0.31, 0.0), "paroles": "Bon, tant pis, on relance."},
    {"n": 9, "pic": 5808.0, "avant": 14.5, "apres": 6.0, "score": 0.88, "etat": "scheduled", "mise_en_page": "blur",
     "etiquettes": ["drole", "laugh", "keywords"], "ralenti": False,
     "sens": ("drole", 0.61, 0.8, 0.66, "Il se moque de sa propre erreur de construction et éclate de rire."),
     "voix": ("joie", 0.62, 0.33), "visage": "joie",
     "paroles": "Mdr, j'ai construit l'escalier à l'envers, quel génie !",
     "accroches": ["QUEL GÉNIE", "À L'ENVERS", "MORT DE RIRE"],
     "titres": ["J'ai construit l'escalier à l'envers 🤦", "Quel génie, vraiment",
                "L'erreur de débutant en plein classé"],
     "description": "Des heures de jeu au compteur, et toujours pas fichu de monter un escalier."},
    {"n": 10, "pic": 6435.0, "avant": 16.0, "apres": 6.0, "score": 0.64, "etat": "failed", "echec": "montage",
     "etiquettes": ["loud", "motion"], "ralenti": False,
     "sens": ("surprise", 0.41, 0.2, 0.4, "Échange de tirs confus à l'entrée d'un bâtiment, issue incertaine."),
     "voix": ("surprise", 0.5, 0.19), "paroles": "Oh ! Attends, attends, il y en a combien là ?"},
    {"n": 11, "pic": 6930.0, "avant": 20.0, "apres": 9.0, "score": 1.47, "etat": "failed", "echec": "publication",
     "etiquettes": ["joie", "victory", "record"], "ralenti": True,
     "sens": ("joie", 0.83, 0.3, 0.88, "Nouvelle victoire et record personnel d'éliminations en fin de soirée."),
     "voix": ("joie", 0.86, 0.64), "visage": "joie",
     "paroles": "Victoire ! Et nouveau record, quatorze éliminations, incroyable !",
     "accroches": ["NOUVEAU RECORD", "JAMAIS VU", "VICTOIRE !"],
     "titres": ["Nouveau record personnel en classé, quatorze éliminations et la victoire au bout ! | Fortnite",
                "Je n'avais jamais fait ça | Fortnite", "Le record tombe en direct | Fortnite"],
     "description": "Quatorze éliminations et la victoire : la meilleure partie de la soirée, juste avant minuit."},
)

# Trois jeux de fichiers, un par palette (dégradé de deux couleurs) ; chaque short en reçoit une copie.
PALETTES = (("0x7c3aed", "0x16122b"), ("0x0ea5e9", "0x0b1b3a"), ("0xf97316", "0x3b0a45"))
# Silhouette d'un short (zone de la webcam, accroche, sous-titre et son mot surligné) et d'une miniature
# (le visage sur la moitié droite, tête entière et yeux au tiers haut, deux lignes de mots énormes à gauche
# sur le jeu, rien dans le coin bas droit) : de simples rectangles, rien d'un tiers.
HABILLAGE_VERTICAL = ("drawbox=x=0:y=0:w=iw:h=ih*0.36:color=black@0.30:t=fill,"
                      "drawbox=x=iw*0.10:y=ih*0.05:w=iw*0.80:h=ih*0.05:color=white@0.92:t=fill,"
                      "drawbox=x=iw*0.12:y=ih*0.72:w=iw*0.76:h=ih*0.065:color=white@0.92:t=fill,"
                      "drawbox=x=iw*0.40:y=ih*0.72:w=iw*0.26:h=ih*0.065:color=0xffe500:t=fill")
HABILLAGE_PAYSAGE = ("drawbox=x=iw*0.53:y=0:w=iw*0.47:h=ih:color=black@0.50:t=fill,"
                     "drawbox=x=iw*0.675:y=ih*0.13:w=iw*0.18:h=ih*0.48:color=white@0.30:t=fill,"
                     "drawbox=x=iw*0.62:y=ih*0.72:w=iw*0.29:h=ih*0.28:color=white@0.16:t=fill,"
                     "drawbox=x=iw*0.04:y=ih*0.46:w=iw*0.40:h=ih*0.20:color=white@0.95:t=fill,"
                     "drawbox=x=iw*0.04:y=ih*0.72:w=iw*0.30:h=ih*0.20:color=0xffe500:t=fill")
TEINTES = (0, 40, -50)   # les trois miniatures d'un short : même image, teinte décalée


def courriel_dev(nom: str) -> str:
    """Adresse que `POST /auth/dev` donne à ce nom (voilaclip/web/auth.py) : c'est par elle que la
    connexion de développement retombe sur le compte de démonstration."""
    from voilaclip import security
    return f"dev+{security.hash_token(nom)[:8]}@example.com"


def fr(texte: str) -> str:
    """Espaces insécables du français : avant « : ; ? ! » et à l'intérieur des guillemets."""
    return re.sub(r" ([:;?!»])", " \\1", texte).replace("« ", "« ")


def _alea(section: str) -> random.Random:
    """Un tirage par section : en ajouter une ne déplace pas les valeurs des autres."""
    return random.Random(f"{GRAINE}:{section}")


def _heure(maintenant: datetime, jours: int, heure: int, minute: int = 0) -> datetime:
    """Aujourd'hui décalé de `jours`, à l'heure dite de la montre de l'espace (celle que les pages affichent :
    le fuseau par défaut, voilaclip/fuseau.py)."""
    from voilaclip import fuseau
    local = (maintenant.astimezone(fuseau.zone()) + timedelta(days=jours)).replace(hour=heure, minute=minute,
                                                                                    second=0, microsecond=0)
    return local.astimezone(UTC)


def _poser(s, modele, ident: str, **champs):
    """Crée l'objet d'identifiant fixe, ou remet ses champs à l'état de référence."""
    objet = s.get(modele, ident)
    if objet is None:
        objet = modele(id=ident, **champs)
        s.add(objet)
        s.flush()   # le parent d'abord : les clés étrangères sont vérifiées à l'insertion
    else:
        for cle, valeur in champs.items():
            setattr(objet, cle, valeur)
    return objet


# ---------------------------------------------------------------- comptes, connexions

def _compte_demo(s, maintenant: datetime):
    from sqlalchemy import select

    from voilaclip import billing, live, services
    from voilaclip.models import ApiToken

    utilisateur = services.login_user(s, email=courriel_dev(NOM_DEMO), name=NOM_DEMO)
    compte = utilisateur.account
    compte.name, utilisateur.name = COMPTE_DEMO, NOM_DEMO
    compte.created_at = utilisateur.created_at = maintenant - timedelta(days=34)
    compte.trial_ends_at = compte.created_at + timedelta(days=14)
    # Formule Pro : par le chemin du webhook de paiement (aucun appel réseau, identifiants fictifs).
    billing.handle_event(s, {"type": "customer.subscription.updated", "data": {"object": {
        "id": "sub_DEMOFICTIF", "customer": "cus_DEMOFICTIF", "status": "active",
        "current_period_end": int((maintenant + timedelta(days=19)).timestamp()),
        # La formule se lit sur le PRIX (voilaclip/billing.py) : un prix fictif qui porte sa formule.
        "items": {"data": [{"price": {"id": "price_DEMOFICTIF", "metadata": {"formule": "pro"}}}]},
        "metadata": {"produit": billing.PRODUCT_TAG, "compte": compte.id, "formule": "pro"}}}})
    services.update_settings(s, compte.id, {
        "game": JEU, "layout": "auto", "streamer_name": COMPTE_DEMO, "chat_offset": 6, "shorts_per_video": 0,
        "ralenti": True, "compilations": True, "expressions": True, "webcam_box": [0.72, 0.03, 0.26, 0.31],
        "autopublish": {"enabled": True, "threshold": 1.8, "providers": ["youtube"]}})
    if not ((compte.settings or {}).get("live") or {}).get("path"):
        live.new_stream_key(s, compte)   # clé de diffusion du direct : seul son haché est gardé
    etiquette = "Stream Deck"
    jeton = s.scalar(select(ApiToken).where(ApiToken.account_id == compte.id, ApiToken.label == etiquette))
    if jeton is None:
        services.create_api_token(s, compte.id, etiquette)   # le jeton lui-même n'est gardé nulle part
        s.flush()
        jeton = s.scalar(select(ApiToken).where(ApiToken.account_id == compte.id, ApiToken.label == etiquette))
    jeton.created_at = maintenant - timedelta(days=21)
    jeton.last_used_at = _heure(maintenant, -5, 21, 12)
    return compte, utilisateur


def _compte_vide(s, maintenant: datetime):
    from voilaclip import services

    utilisateur = services.login_user(s, email=courriel_dev(NOM_VIDE), name=NOM_VIDE)
    compte = utilisateur.account
    compte.name, compte.plan = NOM_VIDE, "essai"
    compte.created_at = utilisateur.created_at = maintenant - timedelta(days=2)
    compte.trial_ends_at = compte.created_at + timedelta(days=14)
    return compte


def _connexions(s, compte) -> dict:
    """Réseaux reliés, sans jeton : seules les portées sont posées (rien à déchiffrer, rien à appeler)."""
    from voilaclip import services
    from voilaclip.integrations import google, twitch

    relais = {"via": "zernio", "profile_id": "demo-profil", "username": "chaine-demo"}
    declarations = (
        ("twitch", "demo-twitch-0001", "chaine-demo", {"scope": list(twitch.SCOPES)},
         {"login": "chaine-demo", "image": ""}),
        ("youtube", "UC-demo-chaine-000000000", COMPTE_DEMO, {"scope": list(google.YOUTUBE_SCOPES)},
         {"email": courriel_dev(NOM_DEMO)}),
        ("tiktok", "demo-tiktok-0001", "@chaine-demo", {}, dict(relais)),
        ("instagram", "demo-instagram-0001", "@chaine-demo", {}, dict(relais)),
    )
    return {reseau: services.upsert_connection(s, compte.id, reseau, externe, nom, jeton, meta)
            for reseau, externe, nom, jeton, meta in declarations}


# ---------------------------------------------------------------- vidéos, moments, shorts

def _evenements() -> list[dict]:
    """Ce que la lecture de l'image aurait relevé : morts, victoires, record, marqueurs."""
    mots = {"death": "ELIMINE PAR", "victory": "VICTOIRE ROYALE", "record": "NOUVEAU RECORD"}
    trouves = []
    for d in MOMENTS:
        for t in d.get("morts", ()):
            trouves.append({"t": t, "kind": "death", "conf": 0.95, "word": mots["death"], "how": "ocr"})
        for genre in d["etiquettes"]:
            if genre in mots and not (genre == "death" and d.get("morts")):
                trouves.append({"t": d["pic"], "kind": genre, "conf": 0.97, "word": mots[genre], "how": "ocr"})
            elif genre == "marker":
                trouves.append({"t": d["pic"], "kind": "marker", "conf": 1.0, "word": "", "how": "marqueur"})
    return sorted(trouves, key=lambda e: e["t"])


def _analyse() -> dict:
    """Le résumé qu'écrit `pipeline.analyze` : courbe du score (400 points), webcam, compteurs."""
    alea = _alea("analyse")
    bosses = [(d["pic"], d["score"]) for d in MOMENTS]
    bosses += [(alea.uniform(120, DUREE_LIVE - 120), alea.uniform(0.25, 0.6)) for _ in range(11)]   # non retenus
    courbe = []
    for i in range(400):
        t = (i + 0.5) / 400 * DUREE_LIVE
        valeur = 0.07 + 0.09 * alea.random() + 0.05 * math.sin(i / 11.0) ** 2
        valeur += sum(hauteur * math.exp(-0.5 * ((t - pic) / 13.0) ** 2) for pic, hauteur in bosses)
        courbe.append(round(valeur, 3))
    return {"webcam": {"box": [0.72, 0.03, 0.26, 0.31], "face": [0.81, 0.09, 0.08, 0.14], "confidence": 0.88},
            "events": _evenements(), "ocr_calls": 911, "sample_fps": 0.5, "chat_messages": 3184, "markers": 2,
            "transcription": "ok", "candidates": 2 * len(MOMENTS), "kept": len(MOMENTS), "seconds": 412.6,
            "median_db": -31.4, "visage": {"images": 3692}, "compilations": 1, "image_figee": 0.041,
            "curve": courbe}


def _sources(s, compte, connexions: dict, maintenant: datetime) -> None:
    from sqlalchemy import func, select

    from voilaclip import services, storage
    from voilaclip.models import Marker, Source

    def fichier(source_id: str, nom: str) -> str:
        return storage.rel(storage.source_dir(compte.id, source_id) / nom)

    _poser(s, Source, SOURCE_PRETE, account_id=compte.id, kind="twitch_vod",
           title=fr("Soirée classée : objectif top 1 avant minuit"), status="ready", progress=1.0, error="",
           original_url="https://www.twitch.tv/videos/0000000000", external_id="0000000000",
           channel_id=connexions["twitch"].external_id, game=JEU, file_path=fichier(SOURCE_PRETE, "source.mp4"),
           filename="", size=5_538_000_000, received=0, duration=DUREE_LIVE, width=1920, height=1080, fps=60.0,
           recorded_at=_heure(maintenant, -5, 20, 30), recorded_kind="live", analysis=_analyse(), shorts_wanted=0,
           created_at=_heure(maintenant, -5, 23, 40), purged_at=None)
    _poser(s, Source, SOURCE_ANALYSE, account_id=compte.id, kind="upload", title="live du vendredi soir",
           status="analyzing", progress=0.6, error="", game="valorant",
           file_path=fichier(SOURCE_ANALYSE, "source.mkv"), filename="live-du-vendredi-soir.mkv",
           size=2_912_000_000, received=2_912_000_000, duration=4335.0, width=1920, height=1080, fps=60.0,
           analysis={}, shorts_wanted=0, created_at=maintenant - timedelta(minutes=25), purged_at=None)
    _poser(s, Source, SOURCE_ECHEC, account_id=compte.id, kind="upload", title="rediffusion audio du dimanche",
           status="failed", progress=0.25, error="aucune piste vidéo dans ce fichier", game="generic",
           file_path=fichier(SOURCE_ECHEC, "source.mkv"), filename="rediffusion-audio-du-dimanche.mkv",
           size=184_320_000, received=184_320_000, duration=0.0, width=0, height=0, fps=0.0,
           analysis={}, shorts_wanted=0, created_at=_heure(maintenant, -1, 21, 5), purged_at=None)
    # Deux marqueurs du streamer pendant le live : « !clip » d'un modérateur, raccourci du Stream Deck.
    if not s.scalar(select(func.count()).select_from(Marker).where(Marker.source_id == SOURCE_PRETE)):
        services.add_marker(s, compte.id, label="quel moment", origin="chat", source_id=SOURCE_PRETE, t=2682.0)
        services.add_marker(s, compte.id, label="", origin="api", source_id=SOURCE_PRETE, t=5800.0)


def _chaines_listees(s, compte, maintenant: datetime) -> None:
    """La liste GARDÉE des vidéos de la chaîne YouTube reliée (voilaclip/chaines.py), lue « à l'instant » : la
    page Vidéos montre ses lignes datées sans mettre de lecture en file. Tout est fictif. Trois lives portent le
    même titre : seule leur date les distingue. Une vidéo n'a pas pu être datée (tiret).
    Lot « import » (voilaclip/doublons.py) : la rediffusion YouTube de la VOD Twitch importée (une minute plus tard,
    même fin) et une seconde rediffusion d'un live sont des doublons d'un même live ; les autres sont nouvelles.
    Avec `DEMO_IMPORT=1` (captures du lot), deux lignes sont aussi déjà importées (`_importees_demo`)."""
    from voilaclip import chaines

    debut_de_la_vod = _heure(maintenant, -5, 20, 30) + timedelta(seconds=60)
    lignes = (("demoLive001", "Soirée classée : objectif top 1 avant minuit", DUREE_LIVE - 50, debut_de_la_vod, "live"),
              ("demoLive002", "Découverte du mode classé [1 / 75]", 9120.0, (-3, 21, 0), "live"),
              ("demoLive007", "Découverte du mode classé [1 / 75]", 9112.0, (-3, 21, 0, 8), "live"),
              ("demoLive003", "Découverte du mode classé [1 / 75]", 3840.0, (-4, 18, 15), "live"),
              ("demoLive004", "Découverte du mode classé [1 / 75]", 505.0, (-4, 17, 55), "live"),
              ("demoVideo05", "Best of de la semaine", 612.0, (-9, 12, 0), "video"),
              ("demoLive006", "Live détente du dimanche", 6130.0, None, ""))

    def quand_de(quand) -> str:
        if quand is None:
            return ""
        if isinstance(quand, datetime):
            return quand.isoformat()
        jours, heure, minute, *secondes = quand
        return (_heure(maintenant, jours, heure, minute) + timedelta(seconds=secondes[0] if secondes else 0)).isoformat()

    videos = [{"id": ident, "titre": fr(titre), "duree": duree, "url": f"https://www.youtube.com/watch?v={ident}",
               "le": quand_de(quand), "genre": genre}
              for ident, titre, duree, quand, genre in lignes]
    reglages = dict(compte.settings or {})
    reglages[chaines.CLE] = {
        "lu_le": maintenant.isoformat(), "demande_le": "",
        "chaines": [{"reseau": "youtube", "nom": COMPTE_DEMO, "videos": videos}],
        "dates": {v["id"]: {"le": v["le"], "genre": v["genre"]} for v in videos if v["le"]},
        "dates_ko": {v["id"]: chaines.ESSAIS_DATE for v in videos if not v["le"]}}
    compte.settings = reglages
    if os.environ.get("DEMO_IMPORT") == "1":
        _importees_demo(s, compte, videos, maintenant)


def _importees_demo(s, compte, videos: list[dict], maintenant: datetime) -> None:
    """Captures du lot « import » seulement (`DEMO_IMPORT=1`) : deux lignes de la liste sont déjà dans l'espace —
    une prête, une en attente de son tour. Aucune tâche n'est posée (rien ne peut se récupérer ni se publier)."""
    from voilaclip import pipeline
    from voilaclip.models import Source

    par_id = {v["id"]: v for v in videos}
    for ident, etat, erreur in (("demoLive003", "ready", ""), ("demoVideo05", "queued", pipeline.EN_ATTENTE_DE_TOUR)):
        v = par_id[ident]
        _poser(s, Source, identifiant(f"source:import:{ident}"), account_id=compte.id, kind="youtube",
               title=v["titre"], status=etat, progress=1.0 if etat == "ready" else 0.0, error=erreur,
               original_url=v["url"], external_id=ident, game="generic", file_path="", filename="", size=0,
               received=0, duration=v["duree"], recorded_at=datetime.fromisoformat(v["le"]),
               recorded_kind=v["genre"], analysis={}, shorts_wanted=0, import_mode="lot",
               created_at=maintenant - timedelta(hours=2), purged_at=None)


def _signaux_et_avis(alea: random.Random, d: dict) -> tuple[dict, dict, list[str]]:
    """Signaux autour du pic, avis (sens, voix, visage) et étiquettes, comme les pose `pipeline.analyze`."""
    from voilaclip.media import expressions, scoring

    etiquettes = list(d["etiquettes"])
    signaux = {nom: round(alea.uniform(0.02, 0.3), 3) for nom in scoring.SIGNALS if nom != "keywords"}
    for nom in etiquettes:
        if nom in scoring.SIGNALS:
            signaux[nom] = round(alea.uniform(0.62, 0.98), 3)
        elif nom in scoring.EVENT_KINDS:
            signaux[nom] = round(alea.uniform(0.9, 1.0), 3)
    avis: dict = {}
    if d.get("voix"):
        emotion, intensite, relative = d["voix"]
        avis["voix"] = {"intensite": intensite, "emotion": emotion, "t": round(d["pic"] - 1.5, 2),
                        "relative": relative}
        signaux["voix"] = relative
        if relative >= 0.6:
            etiquettes.append("voix")
    if d.get("visage"):
        avis["visage"] = d["visage"]
    if d.get("sens"):
        emotion, intensite, drole, interet, description = d["sens"]
        avis["sens"] = ({"emotion": emotion, "intensite": intensite, "drole": drole, "interet": interet,
                         "description": fr(description), "source": "modele"} if description
                        else {"emotion": emotion, "intensite": intensite, "source": "lexique"})
        if description and d["n"] in JUGE:   # classe et potentiel rendus par le juge (docs/INDICATEURS.md § 1)
            classe, potentiel = JUGE[d["n"]]
            avis["sens"].update(classe=classe, potentiel=potentiel, produit=False, raison="",
                                criteres={"accroche": round(intensite, 2), "chute": round(interet, 2),
                                          "clarte": 0.7, "emotion": round(intensite, 2)})
        signaux["sens"] = expressions.sens_score(avis["sens"])
    return signaux, avis, etiquettes


def _moments_et_shorts(s, compte, maintenant: datetime) -> dict:
    """Un short par moment (comme l'analyse) ; validation et refus passent par `services`. Rend {n: short}."""
    from voilaclip import copywriter, services, storage
    from voilaclip.media import montage, transcribe
    from voilaclip.models import Moment, Short

    alea = _alea("moments")
    analyse_le = _heure(maintenant, -5, 23, 47)
    dossier = storage.source_dir(compte.id, SOURCE_PRETE) / "shorts"
    dossier.mkdir(exist_ok=True)
    rang = {d["n"]: i for i, d in enumerate(sorted(MOMENTS, key=lambda d: -d["score"]))}
    shorts = {}
    for d in MOMENTS:
        n, pic = d["n"], d["pic"]
        debut, fin, segments = round(pic - d["avant"], 2), round(pic + d["apres"], 2), []
        if d.get("morts"):   # compilation : la série de morts, puis la réussite
            evenements = [{"t": t, "kind": "death", "conf": 0.95} for t in d["morts"]]
            trouvee = montage.find_compilations([*evenements, {"t": pic, "kind": "victory", "conf": 0.97}],
                                                DUREE_LIVE)[0]
            debut, fin, segments = trouvee["start"], trouvee["end"], trouvee["segments"]
        signaux, avis, etiquettes = _signaux_et_avis(alea, d)
        paroles = transcribe.clean_words(transcribe.spread_words(d["paroles"], pic - 4.6, pic + 1.4))
        moment = _poser(s, Moment, identifiant(f"moment:{n}"), account_id=compte.id, source_id=SOURCE_PRETE,
                        start=debut, end=fin, peak=pic, score=d["score"], rank=rang[n], labels=etiquettes,
                        signals=signaux, origin=d.get("origine", "auto"), status="proposed",
                        auto_start=d.get("debut_auto", debut), auto_end=fin, transcript=paroles, avis=avis,
                        segments=segments, created_at=analyse_le)

        short_id = identifiant(f"short:{n}")
        monte = d.get("echec") != "montage"
        variantes, titre, hashtags, miniatures = {}, "", [], []
        if monte:
            variantes = copywriter.fallback(JEU, etiquettes, d["paroles"], COMPTE_DEMO, seed=short_id)
            if d.get("titres"):   # textes rédigés, fusionnés comme une réponse du modèle
                variantes = copywriter.merge(variantes, {
                    "hooks": [fr(a) for a in d["accroches"]], "titles": {"youtube": [fr(t) for t in d["titres"]]},
                    "description": fr(d["description"])}, JEU)
            titre, hashtags = copywriter.pick_variant(variantes, "youtube", 0)
            # `face` et `mesures` : ce que le montage relève sur la couverture verticale (largeur et hauteur
            # du visage, luminance) et que lisent les conseils (voilaclip/conseils.py). Valeurs fictives.
            miniatures = [{"landscape": storage.rel(dossier / f"{short_id}-miniature-{i}.jpg"),
                           "vertical": storage.rel(dossier / f"{short_id}-miniature-{i}-v.jpg"),
                           "t": round(pic + decalage, 2), "text": variantes["hooks"][i], "face": True,
                           "mesures": {"face_w": (0.17, 0.19, 0.18)[i], "face_cy": 0.27, "luma": (86.0, 91.5, 88.2)[i]}}
                          for i, decalage in enumerate((-0.9, 0.2, 1.1))]
        video, duree, erreur = "", 0.0, ""
        if monte:   # durée du short : le moment, plus le ralenti rejoué à la fin
            video = storage.rel(dossier / f"{short_id}.mp4")
            duree = 28.1 if segments else round(fin - debut + (4.8 if d["ralenti"] else 0.0), 2)
        else:       # message brut d'une vraie panne : long, sans espace, il met la mise en page à l'épreuve
            erreur = (f"[Errno 28] No space left on device: '/data/comptes/{compte.id}/{SOURCE_PRETE}/w/"
                      f"r-{short_id[:12]}/p0.mp4'")
        short = _poser(s, Short, short_id, account_id=compte.id, source_id=SOURCE_PRETE, moment_id=moment.id,
                       status="ready" if monte else "failed", error=erreur, layout=d.get("mise_en_page", "auto"),
                       kind=d.get("genre", "clip"), video_path=video, thumbs=miniatures,
                       thumb_choice=d.get("miniature", 0), variants=variantes, title=titre,
                       description=variantes.get("description", ""), hashtags=hashtags,
                       hook=(variantes.get("hooks") or [""])[0], duration=duree, score=d["score"],
                       publish_at=None, created_at=analyse_le)
        # Validation et refus par les services : le compte apprend de chaque décision, comme en vrai.
        if d["etat"] in ("approved", "scheduled", "published") or d.get("echec") == "publication":
            services.approve(s, compte.id, short.id)
        elif d["etat"] == "rejected":
            services.reject(s, compte.id, short.id)
        if monte:
            short.status = d["etat"]
        shorts[n] = short
    return shorts


def _classement_et_mesure(s, compte, shorts: dict, maintenant: datetime, classer: bool) -> dict:
    """Ce que la mesure aurait écrit pour la vidéo prête : les consommations de l'analyse et des montages,
    les annotations d'une personne (la vérité terrain de la détection) et, avec `classer`, le classement des
    moments — par la reprise que fait de toute façon le démarrage suivant (`models_mesure.reprendre_classement`)."""
    from sqlalchemy import select

    from voilaclip import mesure, models_mesure
    from voilaclip.models import Moment
    from voilaclip.models_admin import Annotation
    from voilaclip.models_mesure import Usage

    alea = _alea("mesure")
    moments = {d["n"]: s.get(Moment, identifiant(f"moment:{d['n']}")) for d in MOMENTS}
    if classer:
        for moment in moments.values():   # « important » vide = à classer : la reprise refait tout, à l'identique
            moment.emotion = moment.classe = moment.potentiel = moment.important = moment.vendeur = None
        s.flush()
        models_mesure.reprendre_classement(s)
    quand = _heure(maintenant, -5, 23, 50)
    consommations = [("ingest", "calcul", 96.0, None, {"tache": "ingest", "echec": False}),
                     ("analyze", "calcul", 412.6, None, {"tache": "analyze", "echec": False}),
                     ("transcription", "transcription", 41.5, None, {"moteur": "gateway"})]
    for n, short in shorts.items():
        consommations += [(f"juge-entree:{n}", "jetons_entree", alea.randint(1700, 2500), None, {"appel": "juge"}),
                          (f"juge-sortie:{n}", "jetons_sortie", alea.randint(200, 380), None, {"appel": "juge"})]
        if short.video_path:
            consommations += [
                (f"render:{n}", "calcul", round(alea.uniform(30, 52), 1), short.id, {"tache": "render", "echec": False}),
                (f"textes-entree:{n}", "jetons_entree", alea.randint(900, 1400), short.id, {"appel": "textes"}),
                (f"textes-sortie:{n}", "jetons_sortie", alea.randint(350, 600), short.id, {"appel": "textes"})]
        else:
            consommations.append((f"render:{n}", "calcul", 9.4, short.id, {"tache": "render", "echec": True}))
    for nom, genre, quantite, short_id, meta in consommations:
        _poser(s, Usage, identifiant(f"usage:{nom}"), kind=genre, quantity=quantite, unit=mesure.USAGES[genre],
               cost_eur=mesure.cout(genre, quantite), account_id=compte.id, source_id=SOURCE_PRETE,
               short_id=short_id, job_id=None, meta=meta, created_at=quand)
    for n, (classe, emotion, important, vendeur) in ANNOTATIONS.items():
        moment = moments[n]
        _poser(s, Annotation, identifiant(f"annotation:{n}"), source_id=SOURCE_PRETE, account_id=compte.id,
               start=round(moment.auto_start + 3.0, 2), end=round(moment.end - 1.0, 2), kind=classe, emotion=emotion,
               important=important, vendeur=vendeur, note="", author_id=None, created_at=_heure(maintenant, -4, 10))
    _poser(s, Annotation, identifiant("annotation:manque"), source_id=SOURCE_PRETE, account_id=compte.id,
           start=6012.0, end=6031.0, kind="rires", emotion="drole", important=None, vendeur=None,
           note=fr("Fou rire que l'outil n'a pas proposé."), author_id=None, created_at=_heure(maintenant, -4, 10))
    annotations = s.scalars(select(Annotation.id).where(Annotation.source_id == SOURCE_PRETE)).all()
    return {"consommations": len(consommations), "annotations": len(annotations)}


# ---------------------------------------------------------------- publications

def _publications(s, compte, connexions: dict, shorts: dict, maintenant: datetime) -> int:
    """Posées par le modèle, sans passer par la file de tâches : aucune ne doit partir vers un réseau."""
    from voilaclip.models import Publication

    alea = _alea("publications")
    releve = (maintenant - timedelta(hours=2)).isoformat()   # dernier relevé des vues

    def vues_youtube(bas: int, haut: int) -> dict:
        vues = alea.randint(bas, haut)
        return {"privacy": "public", "viewCount": str(vues), "likeCount": str(int(vues * alea.uniform(0.05, 0.09))),
                "favoriteCount": "0", "commentCount": str(int(vues * alea.uniform(0.003, 0.008))), "updated": releve}

    def vues_relais(bas: int, haut: int) -> dict:
        vues = alea.randint(bas, haut)
        return {"via": "zernio", "etat": "published", "views": vues, "impressions": int(vues * alea.uniform(1.2, 1.6)),
                "likes": int(vues * alea.uniform(0.06, 0.11)), "comments": int(vues * alea.uniform(0.002, 0.006)),
                "shares": int(vues * alea.uniform(0.004, 0.012)), "saves": int(vues * alea.uniform(0.003, 0.009)),
                "reach": int(vues * alea.uniform(0.8, 0.95)), "updated": releve}

    def ab(n: int, **suite) -> dict:
        """Test A/B du titre sur YouTube : les deux premières variantes du short, puis ce qu'a noté le contrôle."""
        a, b = shorts[n].variants["titles"]["youtube"][:2]
        return {"consent": False, "ab": {"a": a, "b": b, **suite}}

    oui, non = {"consent": True}, {"consent": False}   # accord explicite demandé par TikTok
    # Le refus tel que l'application l'enregistre (voilaclip/integrations/google.py) : la réponse brute du réseau.
    refus = ("YouTube a refusé l'envoi (403) : "
             '{"error": {"code": 403, "message": "The request cannot be completed because you have exceeded your '
             'quota.", "errors": [{"message": "The request cannot be completed because you have exceeded your quota.", '
             '"domain": "youtube.quota", "reason": "quotaExceeded"}]}}')
    # Le short 5 garde son titre A ; le 3, sous la médiane à 24 h, est passé au titre B ; le 7 n'est pas encore mesuré.
    bascule = ab(3, vues_24h=412, miniature_b="posée", bascule_le=_heure(maintenant, -2, 18).isoformat(), vues_a=412,
                 reference=2210)
    # short, réseau, état, date, puis ce qui sort de l'ordinaire
    lignes = (
        (5, "youtube", "published", _heure(maintenant, -4, 18),
         {"stats": vues_youtube(5200, 6900), "options": ab(5, vues_24h=2210), "external_id": "demo-000005"}),
        (5, "tiktok", "published", _heure(maintenant, -4, 19),
         {"stats": vues_relais(13000, 17000), "options": oui, "url": "https://www.tiktok.com/@chaine-demo/video/5"}),
        (3, "youtube", "published", _heure(maintenant, -3, 18),
         {"stats": vues_youtube(16500, 19800), "options": bascule, "title": bascule["ab"]["b"], "automatic": True,
          "external_id": "demo-000003"}),
        (3, "tiktok", "published", _heure(maintenant, -3, 19),
         {"stats": vues_relais(38000, 46000), "options": oui, "url": "https://www.tiktok.com/@chaine-demo/video/3"}),
        (3, "instagram", "published", _heure(maintenant, -2, 12, 30), {"stats": vues_relais(8500, 11000)}),
        (3, "x", "published", _heure(maintenant, -2, 13),   # compte X délié depuis : l'historique reste
         {"stats": vues_relais(1700, 2600), "url": "https://x.com/chaine-demo/status/3"}),
        (7, "instagram", "published", _heure(maintenant, -1, 12, 30), {"stats": vues_relais(2900, 3900)}),
        (7, "youtube", "published", maintenant - timedelta(hours=2),
         {"stats": {"privacy": "public"}, "options": ab(7), "external_id": "demo-000007"}),
        (11, "youtube", "failed", _heure(maintenant, -1, 18), {"error": refus, "options": ab(11)}),
        (4, "youtube", "scheduled", _heure(maintenant, 1, 18), {"options": ab(4)}),
        (4, "tiktok", "scheduled", _heure(maintenant, 2, 19), {"options": oui}),
        (4, "instagram", "scheduled", _heure(maintenant, 3, 12, 30), {}),
        (9, "youtube", "scheduled", _heure(maintenant, 5, 18), {"options": ab(9)}),
        (9, "tiktok", "scheduled", _heure(maintenant, 6, 19), {"options": oui}),
    )
    for i, (n, reseau, etat, quand, extras) in enumerate(lignes):
        short, connexion = shorts[n], connexions.get(reseau)
        # Demandée une heure avant sa mise en ligne ; les programmées, tout à l'heure (en tête de l'historique).
        demandee = maintenant - timedelta(minutes=30 + i) if etat == "scheduled" else quand - timedelta(hours=1)
        externe = extras.get("external_id", "")   # un identifiant YouTube qui ne peut pas exister (dernier caractère)
        _poser(s, Publication, identifiant(f"publication:{n}-{reseau}"), account_id=compte.id, short_id=short.id,
               connection_id=connexion.id if connexion else None, provider=reseau, status=etat, privacy="public",
               title=extras.get("title", short.title), scheduled_at=quand,
               published_at=quand if etat == "published" else None, external_id=externe,
               url=extras.get("url", f"https://youtube.com/shorts/{externe}" if externe else ""),
               error=extras.get("error", ""), automatic=extras.get("automatic", False),
               options=dict(extras.get("options", non)), stats=extras.get("stats", {}), created_at=demandee)
        if etat == "scheduled":
            short.publish_at = min(short.publish_at or quand, quand)
    return len(lignes)


# ---------------------------------------------------------------- liens suivis, relevés d'abonnés

def _liens(s, compte, shorts: dict, maintenant: datetime) -> tuple[int, int]:
    from sqlalchemy import delete, select

    from voilaclip import links
    from voilaclip.models import LinkClick, TrackedLink

    alea = _alea("liens")
    # libellé, adresse, revenu déclaré, posé sous les shorts, clics par jour
    declarations = (
        ("Ma boutique", "https://boutique.example.com/chaine-demo", 184.5, True, 9.0),
        ("Mon matériel (affiliation)", "https://www.example.org/materiel?ref=chaine-demo", 62.0, False, 4.0),
        ("Formations ASphere", "https://www.asphere.fr/", None, True, 2.0),
    )
    liens = []
    for i, (libelle, adresse, revenu, sous_les_shorts, par_jour) in enumerate(declarations):
        lien = s.scalar(select(TrackedLink).where(TrackedLink.account_id == compte.id, TrackedLink.label == libelle))
        if lien is None:
            lien = links.create(s, compte.id, libelle, adresse)   # range seul les sites d'ASphere en « partenaire »
        lien.code = identifiant(f"lien:{i}")[:7]
        lien.active, lien.in_posts, lien.revenue_eur = True, sous_les_shorts, revenu
        lien.created_at = maintenant - timedelta(days=31 - i)
        liens.append((lien, par_jour))
    # Les clics : trente jours, plusieurs réseaux ; ni adresse IP ni visiteur, comme en vrai.
    s.execute(delete(LinkClick).where(LinkClick.account_id == compte.id))
    reseaux = (("youtube", 38, "www.youtube.com"), ("tiktok", 30, "www.tiktok.com"),
               ("instagram", 14, "l.instagram.com"), ("x", 5, "t.co"), ("twitch", 8, "www.twitch.tv"), ("live", 5, ""))
    # Shorts en ligne sur chaque réseau, avec l'ancienneté (en jours) de leur publication.
    en_ligne = {"youtube": ((5, 4), (3, 3), (7, 0)), "tiktok": ((5, 4), (3, 3)), "instagram": ((3, 2), (7, 1)),
                "x": ((3, 2),)}
    aujourd_hui = maintenant.date()
    clics = []
    for il_y_a in range(29, -1, -1):
        elan = 2.2 if il_y_a <= 4 else 1.0   # les shorts publiés ces derniers jours ramènent du monde
        for lien, par_jour in liens:
            for _ in range(max(0, round(alea.gauss(par_jour * elan, par_jour * 0.35)))):
                reseau, _poids, referent = alea.choices(reseaux, weights=[r[1] for r in reseaux])[0]
                candidats = [n for n, depuis in en_ligne.get(reseau, ()) if depuis >= il_y_a]
                short = shorts[alea.choice(candidats)].id if candidats and lien.in_posts else None
                clics.append(LinkClick(link_id=lien.id, account_id=compte.id, day=aujourd_hui - timedelta(days=il_y_a),
                                       network=reseau, short_id=short, referer_host=referent))
    s.add_all(clics)
    return len(liens), len(clics)


def _releves(s, compte, maintenant: datetime) -> int:
    """Un relevé par jour et par réseau relié, sur trente jours : d'où sortent les « abonnés gagnés »."""
    from sqlalchemy import delete

    from voilaclip.models import StatSnapshot

    alea = _alea("releves")
    s.execute(delete(StatSnapshot).where(StatSnapshot.account_id == compte.id))
    # réseau : abonnés au départ, gain moyen par jour, vues de la chaîne (YouTube seulement)
    departs = {"twitch": (3512, 2.6, None), "youtube": (1240, 7.6, 182_400), "tiktok": (2905, 28.5, None),
               "instagram": (618, 2.8, None)}
    aujourd_hui = maintenant.date()
    lignes = []
    for reseau, (abonnes, par_jour, vues) in departs.items():
        for il_y_a in range(29, -1, -1):
            lignes.append(StatSnapshot(account_id=compte.id, provider=reseau, day=aujourd_hui - timedelta(days=il_y_a),
                                       followers=round(abonnes), views=vues))
            abonnes += alea.gauss(par_jour * (2.4 if il_y_a <= 4 else 1.0), par_jour * 0.6)
            if vues is not None:
                vues += alea.randint(900, 2600)
    s.add_all(lignes)
    return len(lignes)


# ---------------------------------------------------------------- invitations, blog, contact

def _invitations(s, maintenant: datetime) -> int:
    from sqlalchemy import select

    from voilaclip import beta
    from voilaclip.models import Invitation

    # Utilisée : c'est par elle que « Nouveau compte » est arrivé (lien à usage unique, seul son haché est gardé).
    courriel = courriel_dev(NOM_VIDE)
    utilisee = s.scalar(select(Invitation).where(Invitation.email == courriel))
    if utilisee is None:
        lien = beta.create_invitation(s, NOM_VIDE, courriel, days=14)
        beta.redeem(s, lien.rsplit("/", 1)[1])
        utilisee = s.scalar(select(Invitation).where(Invitation.email == courriel))
    utilisee.created_at = maintenant - timedelta(days=3)
    utilisee.used_at = maintenant - timedelta(days=2)
    utilisee.expires_at = utilisee.created_at + timedelta(days=14)
    # En attente, avec les chaînes déclarées par l'administrateur.
    courriel = "invitation.demo@example.com"
    attente = s.scalar(select(Invitation).where(Invitation.email == courriel))
    if attente is None:
        beta.create_invitation(s, "Streamer invité (démo)", courriel, days=14,
                               channels={"twitch": ["chaine-invitee"], "youtube": []})
        attente = s.scalar(select(Invitation).where(Invitation.email == courriel))
    attente.created_at = maintenant - timedelta(days=1)
    attente.expires_at = attente.created_at + timedelta(days=14)
    return 2


def _articles(s, maintenant: datetime) -> list[str]:
    """Trois articles publiés par `blog.publish` : ils passent donc les contrôles de la maison."""
    from sqlalchemy import select

    from voilaclip import blog
    from voilaclip.models import Article

    for a in ARTICLES:
        donnees = {"titre": fr(a["titre"]), "description": fr(a["description"]), "tldr": fr(a["tldr"]),
                   "corps": fr(a["corps"]), "mots_cles": list(a["mots_cles"]),
                   "faq": [{"q": fr(q["q"]), "a": fr(q["a"])} for q in a["faq"]]}
        article = s.scalar(select(Article).where(Article.slug == a["slug"]))
        if article is None:
            article = blog.save_draft(s, donnees, a["zone"])
        else:
            article.title, article.description, article.tldr = donnees["titre"], donnees["description"], donnees["tldr"]
            article.body, article.faq, article.keywords = donnees["corps"], donnees["faq"], donnees["mots_cles"]
            article.zone = a["zone"]
        if article.slug != a["slug"]:
            raise RuntimeError(f"seed_demo : l'article « {a['titre']} » arrive à l'adresse {article.slug}")
        blog.publish(s, article.slug)
        article.published_at = _heure(maintenant, -a["publie_il_y_a"], 9, 30)
        article.updated_at = (_heure(maintenant, -a["modifie_il_y_a"], 14, 10)
                              if a["modifie_il_y_a"] != a["publie_il_y_a"] else article.published_at)
        article.created_at = article.published_at - timedelta(days=1)
    return [a["slug"] for a in ARTICLES]


def _contacts(s, maintenant: datetime) -> int:
    from voilaclip.models import ContactRequest

    demandes = (
        {"name": "Camille (démo)", "email": "camille.demo@example.com", "channel": "", "page": "/tarifs",
         "source": "https://www.google.com/", "utm": {}, "forwarded": True, "il_y_a": 2,
         "message": "Bonjour, la formule Créateur suffit-elle pour deux lives de trois heures par semaine ? Merci !"},
        {"name": "Sacha (démo)", "email": "sacha.demo@example.com", "channel": "twitch.tv/chaine-fictive",
         "page": f"/blog/{ARTICLES[0]['slug']}", "source": "", "forwarded": True, "il_y_a": 6,
         "utm": {"utm_source": "youtube", "utm_medium": "streaming", "utm_campaign": "chaine-demo"},
         "message": "Salut,\nje streame surtout des jeux de combat, trois soirs par semaine.\nEst-ce que les fins de "
                    "manche sont reconnues, ou est-ce que je dois poser des marqueurs moi-même ?\nBonne journée."},
        {"name": "Alex (démo)", "email": "alex.demo@example.org", "channel": "youtube.com/@chaine-fictive",
         "page": "/contact", "source": "https://www.bing.com/", "utm": {}, "forwarded": False, "il_y_a": 13,
         "message": "Bonjour, serait-il possible d'avoir une démonstration sur une de mes rediffusions ?"},
    )
    for i, demande in enumerate(demandes, start=1):
        champs = {cle: valeur for cle, valeur in demande.items() if cle != "il_y_a"}
        champs["message"] = fr(champs["message"])
        _poser(s, ContactRequest, identifiant(f"contact:{i}"),
               created_at=_heure(maintenant, -demande["il_y_a"], 16, 45), **champs)
    return len(demandes)


# ---------------------------------------------------------------- vrais petits fichiers

def _fabriquer(dossier: Path) -> list[dict[str, Path]]:
    """Par palette : une vidéo 9:16 de 3 s (360×640, piste son muette) et trois miniatures dans les deux
    formats. Un seul appel à ffmpeg par palette, sources `lavfi` seulement (dégradés, rectangles)."""
    from voilaclip.media import ffmpeg

    jeux = []
    for k, (c0, c1) in enumerate(PALETTES):
        jeu = {"video": dossier / f"base-{k}.mp4"}
        degrade = f"c0={c0}:c1={c1}:n=2:x0=0:y0=0"
        graphe = [f"[0:v]{HABILLAGE_VERTICAL},format=yuv420p[film]", "[2:v]split=3[a0][a1][a2]",
                  "[3:v]split=3[b0][b1][b2]"]
        sorties: list[str] = []
        for i, teinte in enumerate(TEINTES):
            jeu[f"v{i}"], jeu[f"p{i}"] = dossier / f"base-{k}-v{i}.jpg", dossier / f"base-{k}-p{i}.jpg"
            graphe += [f"[a{i}]hue=h={teinte},{HABILLAGE_VERTICAL}[v{i}]",
                       f"[b{i}]hue=h={teinte},{HABILLAGE_PAYSAGE}[p{i}]"]
            for format_ in ("v", "p"):
                sorties += ["-map", f"[{format_}{i}]", "-frames:v", "1", "-update", "1", "-q:v", "5",
                            str(jeu[f"{format_}{i}"])]
        ffmpeg.run(["-f", "lavfi", "-i", f"gradients=s=360x640:{degrade}:x1=360:y1=640:d=3:r=25:speed=0.02",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-f", "lavfi", "-i", f"gradients=s=360x640:{degrade}:x1=360:y1=640:d=1:r=1",
                    "-f", "lavfi", "-i", f"gradients=s=640x360:{degrade}:x1=640:y1=360:d=1:r=1",
                    "-filter_complex", ";".join(graphe),
                    "-map", "[film]", "-map", "1:a", "-t", "3", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "30", "-c:a", "aac", "-b:a", "32k", "-movflags", "+faststart", str(jeu["video"]),
                    *sorties], timeout=120)
        jeux.append(jeu)
    return jeux


def _medias(s, shorts: dict, medias: bool | None) -> bool:
    """Range les fichiers des shorts là où l'application les attend (voilaclip/storage.py) : la vidéo et
    ses miniatures, par copie des trois jeux fabriqués. Rend True si tous les fichiers sont en place."""
    from voilaclip import config, storage
    from voilaclip.media import ffmpeg
    from voilaclip.models import Source

    attendus = [(0, "video", storage.abs_path(s.get(Source, SOURCE_PRETE).file_path))]   # la « vidéo d'origine »
    for n, short in shorts.items():
        if not short.video_path:
            continue
        k = n % len(PALETTES)
        attendus.append((k, "video", storage.abs_path(short.video_path)))
        for i, miniature in enumerate(short.thumbs):
            attendus += [(k, f"v{i}", storage.abs_path(miniature["vertical"])),
                         (k, f"p{i}", storage.abs_path(miniature["landscape"]))]
    if medias is False:
        return False
    if all(destination.is_file() for _, _, destination in attendus):
        return True
    if shutil.which(config.settings.ffmpeg) is None:
        if medias:
            raise RuntimeError("seed_demo : ffmpeg introuvable, impossible de fabriquer les médias")
        return False
    with tempfile.TemporaryDirectory(prefix="voilaclip-demo-") as tmp:
        try:
            jeux = _fabriquer(Path(tmp))
        except ffmpeg.FFmpegError as exc:
            if medias:
                raise
            print(f"seed_demo : médias non fabriqués ({str(exc)[:300]})", file=sys.stderr)
            return False
        for k, genre, destination in attendus:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(jeux[k][genre], destination)
    return True


# ---------------------------------------------------------------- entrée

def _refus() -> str:
    """Ces données n'ont leur place que là où la connexion de développement existe : jamais en production."""
    from voilaclip import config

    if config.settings.env == "prod" or not config.settings.dev_login:
        return ("seed_demo : refusé en production et partout où la connexion de développement est fermée "
                "(comptes, publications et articles fictifs)")
    return ""


def seed(s, *, medias: bool | None = None, admin: bool = False) -> dict:
    """Pose (ou remet en état) les données de démonstration dans la session `s`. Rend un compte rendu.

    `medias` : None fabrique les vidéos et les miniatures si ffmpeg est là, True l'exige, False s'en passe
    (les pages se rendent quand même ; seuls les fichiers manquent). `admin` : pose aussi la matière du
    tableau de bord d'administration (d'autres espaces fictifs, l'administrateur « Admin démo »)."""
    from scripts import seed_montage, seed_partage
    from voilaclip.models import now

    if refus := _refus():
        raise RuntimeError(refus)
    maintenant = now()
    compte, utilisateur = _compte_demo(s, maintenant)
    vide = _compte_vide(s, maintenant)
    connexions = _connexions(s, compte)
    _sources(s, compte, connexions, maintenant)
    _chaines_listees(s, compte, maintenant)
    shorts = _moments_et_shorts(s, compte, maintenant)
    publications = _publications(s, compte, connexions, shorts, maintenant)
    liens, clics = _liens(s, compte, shorts, maintenant)
    releves = _releves(s, compte, maintenant)
    invitations = _invitations(s, maintenant)
    articles = _articles(s, maintenant)
    contacts = _contacts(s, maintenant)
    mesures = _classement_et_mesure(s, compte, shorts, maintenant, classer=admin)
    administration = None
    ambassadeurs = None
    if admin:
        from scripts import seed_admin
        administration = seed_admin.seed(s, {"maintenant": maintenant})
        # Lot « ambassadeur » : un ambassadeur (« Kaz »), ses communautés, messages, clics et inscriptions.
        from scripts import seed_ambassadeur
        ambassadeurs = seed_ambassadeur.seed(s, {"maintenant": maintenant})
    s.flush()
    # Lot « partage » : second membre, avis, commentaires, liens de partage.
    partage = seed_partage.seed(s, {"compte": compte, "utilisateur": utilisateur, "shorts": shorts,
                                    "maintenant": maintenant})
    # Lot « montage » : potentiel des moments, posts par réseau, première image, séries.
    montage = seed_montage.seed(s, {"compte": compte, "shorts": shorts})
    # Lot « créatif » : recette d'effets, bibliothèque (un média, un retiré), signalements de contenu.
    from scripts import seed_creatif
    creatif = seed_creatif.seed(s, {"compte": compte, "utilisateur": utilisateur, "shorts": shorts,
                                    "maintenant": maintenant})
    # Lot « activité » : les lives vus en direct sur trente jours (bloc « Ton activité » du tableau de bord).
    from scripts import seed_activite
    activite = seed_activite.seed(s, {"compte": compte, "connexions": connexions, "maintenant": maintenant})
    etats: dict[str, list[str]] = {}
    for short in shorts.values():
        etats.setdefault(short.status, []).append(short.id)
    return {"compte": compte.id, "utilisateur": utilisateur.id, "courriel": utilisateur.email, "compte_vide": vide.id,
            "connexions": sorted(connexions), "sources": [SOURCE_PRETE, SOURCE_ANALYSE, SOURCE_ECHEC],
            "moments": len(MOMENTS), "shorts": etats, "publications": publications, "liens": liens, "clics": clics,
            "releves": releves, "invitations": invitations, "articles": articles, "contacts": contacts,
            "mesures": mesures, **({"administration": administration} if administration else {}),
            **({"ambassadeurs": ambassadeurs} if ambassadeurs else {}),
            "partage": partage, "montage": montage, "creatif": creatif, "activite": activite,
            "medias": _medias(s, shorts, medias)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Pose les données de démonstration (fictives) dans la base courante.")
    ap.add_argument("--sans-medias", action="store_true", help="ne fabrique ni les vidéos ni les miniatures")
    ap.add_argument("--json", action="store_true", help="affiche le compte rendu en JSON")
    ap.add_argument("--admin", action="store_true",
                    help=f"pose aussi la matière de /admin (connexion de développement : « {NOM_ADMIN} »)")
    args = ap.parse_args()
    from voilaclip import config, db

    if refus := _refus():
        print(refus, file=sys.stderr)
        return 2
    db.init_db()
    with db.session() as s:
        rapport = seed(s, medias=False if args.sans_medias else None, admin=args.admin)
    if args.json:
        print(json.dumps(rapport, ensure_ascii=False, indent=2))
        return 0
    shorts = ", ".join(f"{len(ids)} {etat}" for etat, ids in sorted(rapport["shorts"].items()))
    print(f"Données de démonstration posées dans {config.settings.database_url.split('@')[-1]}")
    print(f"  compte « {COMPTE_DEMO} » (pro) : {len(rapport['sources'])} vidéos, {rapport['moments']} moments, "
          f"shorts : {shorts}")
    print(f"  {rapport['publications']} publications, {rapport['liens']} liens ({rapport['clics']} clics), "
          f"{rapport['releves']} relevés, {rapport['invitations']} invitations, {len(rapport['articles'])} articles, "
          f"{rapport['contacts']} demandes de contact")
    print(f"  médias : {'en place' if rapport['medias'] else 'absents (ffmpeg manquant ou --sans-medias)'}")
    print(f"  connexion de développement : nom « {NOM_DEMO} » (compte rempli) ou « {NOM_VIDE} » (compte vide)")
    if "administration" in rapport:
        a = rapport["administration"]
        print(f"  administration : {len(a['espaces'])} espaces de plus, {a['videos']} vidéos, {a['moments']} moments, "
              f"{a['publications']} publications, {a['annotations']} annotations ; nom « {NOM_ADMIN} » pour /admin")
    return 0


if __name__ == "__main__":
    sys.exit(main())
