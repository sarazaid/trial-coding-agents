"""Matière de démonstration du tableau de bord d'administration (/admin).

Appelée par `scripts.seed_demo.seed(s, admin=True)` (et par `python -m scripts.seed_demo --admin`, ce que
fait scripts/captures.py). Tout est FICTIF et marqué « (démo) » :
- « Équipe VoilaClip (démo) », espace INTERNE (exclu des indicateurs) où vit l'administrateur de
  démonstration : nom de connexion « Admin démo » ;
- quatre espaces de streamers (un Studio et un Créateur payants, un essai en cours, un essai terminé) avec
  leurs membres, leurs vidéos de toutes origines, des moments classés (émotion, classe, potentiel,
  important, vendeur), des shorts, des publications relevées, des annotations, des consommations, des
  validations et des refus datés, quelques tâches finies ou en échec, des pages vues du site public ;
- des demandes de contact de plus (autres langues, campagne, long message, envois de robots, transmission
  en attente) pour la page « Demandes ».

`python -m scripts.seed_admin --seul` ne pose que l'espace interne et son administrateur, sur une base
sans autre donnée : c'est la « base vide » des captures de /admin (scripts/captures.py --base-vide).

Idempotent (identifiants fixes) et déterministe (tirages à graine fixe ; seules les dates suivent le jour du
lancement). Aucune tâche en attente, aucun jeton, aucune connexion à un réseau : rien ne peut se publier.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

NOM_ADMIN = "Admin démo"          # nom à donner à la connexion de développement pour ouvrir /admin
ESPACE_INTERNE = "Équipe VoilaClip (démo)"
REFERENT = "demo.example"         # marque des pages vues de démonstration (page_hits.referer_host)

# clé, nom, formule, ancienneté (jours), fin d'essai (jours depuis aujourd'hui), prénoms, jeux, vidéos, goût
# (probabilité de garder un short moyen), origines des vidéos
ESPACES = (
    {"cle": "lumen", "nom": "Studio Lumen (démo)", "formule": "studio", "age": 58, "essai": -44,
     "membres": ("Inès", "Malo", "Sacha"), "jeux": ("valorant", "fortnite", "lol"), "videos": 6, "gout": 0.62},
    {"cle": "kaz", "nom": "Kaz en live (démo)", "formule": "createur", "age": 41, "essai": -27,
     "membres": ("Kaz",), "jeux": ("fortnite", "gta"), "videos": 5, "gout": 0.55},
    {"cle": "nox", "nom": "Nox Arcade (démo)", "formule": "essai", "age": 9, "essai": 5,
     "membres": ("Noé", "Lila"), "jeux": ("clash_royale", "generic"), "videos": 3, "gout": 0.45},
    {"cle": "pixel", "nom": "Petit Pixel (démo)", "formule": "essai", "age": 25, "essai": -11,
     "membres": ("Ana",), "jeux": ("generic",), "videos": 1, "gout": 0.4},
)
ORIGINES = ("twitch_vod", "upload", "youtube", "twitch_vod", "obs_live", "upload")
TITRES = ("Soirée classée entre amis", "On tente le sans-faute", "Live détente du dimanche", "Tournoi de la commu",
          "Session découverte", "La revanche", "Nuit blanche en équipe", "Objectif top 10")
# classe du juge → (émotion probable, événements et effets probables, facteur d'audience)
PROFILS = {
    "mort": ("rage", ("death", "scream"), 0.8), "victoire": ("joie", ("victory", "chat"), 2.1),
    "echec": ("triste", ("fail",), 0.7), "exploit": ("epique", ("kill", "react", "loud"), 1.6),
    "rires": ("drole", ("laugh", "chat"), 1.4), "rage": ("rage", ("scream", "loud"), 1.1),
    "peur": ("peur", ("scream", "motion"), 1.0), "surprise": ("surprise", ("react", "loud"), 0.9),
    "discussion": ("aucune", (), 0.5), "autre": ("aucune", ("motion",), 0.6),
}
VOIX = {"rage": "colère", "joie": "joie", "peur": "peur", "triste": "tristesse", "surprise": "surprise",
        "drole": "joie", "epique": "joie", "aucune": "calme"}
VISAGE = {"rage": "colère", "joie": "joie", "peur": "peur", "surprise": "surprise", "drole": "joie"}
ECHECS = ("aucune piste vidéo dans ce fichier", "La vidéo n'a pas pu être récupérée : réessaie dans quelques minutes.")


def _ident(nom: str) -> str:
    from scripts.seed_demo import identifiant
    return identifiant(f"admin:{nom}")


def _alea(section: str) -> random.Random:
    from scripts.seed_demo import GRAINE
    return random.Random(f"{GRAINE}:admin:{section}")


def _compte(s, cle: str, nom: str, formule: str, cree: datetime, essai: datetime, *, interne: bool = False,
            gout: float = 0.5):
    from scripts.seed_demo import _poser
    from voilaclip.models import Account

    reglages = {"layout": "auto", "game": "generic", "chat_offset": 6, "streamer_name": nom,
                "autopublish": {"enabled": False, "threshold": 1.2, "providers": ["youtube"]}}
    if formule != "essai":   # abonnement fictif en cours : la formule compte comme payante
        reglages["abonnement"] = {"statut": "active", "client": "cus_DEMOFICTIF", "abonnement": "sub_DEMOFICTIF"}
    if interne:
        reglages["interne"] = True
    return _poser(s, Account, _ident(f"espace:{cle}"), name=nom, plan=formule, trial_ends_at=essai,
                  settings=reglages, weights={}, created_at=cree)


def _membres(s, compte, cle: str, prenoms, cree: datetime, maintenant: datetime, alea: random.Random) -> None:
    from scripts.seed_demo import _poser, courriel_dev
    from voilaclip.models import User

    for i, prenom in enumerate(prenoms):
        admin = prenom == NOM_ADMIN
        _poser(s, User, _ident(f"membre:{cle}:{i}"), account_id=compte.id, name=prenom,
               email=courriel_dev(NOM_ADMIN) if admin else f"{cle}.{i}.demo@example.com",
               role="owner" if i == 0 else "membre", is_admin=admin, created_at=cree + timedelta(days=i),
               last_login_at=maintenant - timedelta(hours=alea.randint(2, 200)))


def _moment(alea: random.Random, duree: float, gout: float, seuil: float) -> dict:
    """Un moment tiré au sort, cohérent : sa classe donne son émotion, ses signaux, son score, son potentiel."""
    from voilaclip.media import expressions, scoring

    classe = alea.choices(list(PROFILS), weights=(14, 10, 6, 12, 16, 8, 6, 9, 5, 8))[0]
    emotion, forts, _ = PROFILS[classe]
    signaux = {nom: round(alea.uniform(0.02, 0.3), 3) for nom in scoring.SIGNALS}
    for nom in forts:
        if alea.random() < 0.85:
            signaux[nom] = round(alea.uniform(0.45, 0.98), 3)
    if alea.random() < 0.25:   # un effet de plus, sans lien avec la classe
        signaux[alea.choice(("laugh", "chat", "loud", "react", "motion"))] = round(alea.uniform(0.4, 0.9), 3)
    qualite = alea.betavariate(2.2, 2.0)                       # ce que vaut vraiment le moment (0 à 1)
    score = round(0.25 + 1.75 * (0.65 * qualite + 0.35 * alea.random()), 2)
    origine = alea.choices(("auto", "marker", "manual"), weights=(88, 8, 4))[0]
    if origine == "marker":
        signaux["marker"] = 1.0
    juge = alea.random() < 0.82
    avis: dict = {}
    if juge:
        lue = emotion if alea.random() < 0.8 else alea.choice(expressions.EMOTIONS_MOMENT)
        potentiel = int(min(100, max(3, round(100 * (0.7 * qualite + 0.3 * alea.random())))))
        avis["sens"] = {"emotion": "neutre" if lue == "aucune" else lue, "intensite": round(alea.uniform(0.42, 0.95), 2),
                        "source": "modele", "classe": classe, "potentiel": potentiel, "produit": alea.random() < 0.06,
                        "criteres": {c: round(alea.random(), 2) for c in expressions.CRITERES},
                        "raison": "Moment de démonstration."}
    elif alea.random() < 0.6:
        avis["sens"] = {"emotion": "neutre" if emotion == "aucune" else emotion,
                        "intensite": round(alea.uniform(0.3, 0.8), 2), "source": "lexique"}
    if alea.random() < 0.85:
        relative = round(alea.random(), 2)
        avis["voix"] = {"emotion": VOIX[emotion] if alea.random() < 0.7 else alea.choice(list(VOIX.values())),
                        "intensite": round(alea.uniform(0.3, 0.95), 2), "relative": relative}
        signaux["voix"] = relative
    if emotion in VISAGE and alea.random() < 0.45:
        avis["visage"] = VISAGE[emotion] if alea.random() < 0.75 else "surprise"
    etiquettes = [nom for nom, valeur in signaux.items() if valeur >= 0.35 and nom in scoring.LABELS_FR]
    colonnes = expressions.classer(avis=avis, labels=etiquettes, signals=signaux, score=score, origin=origine,
                                   texte=None, seuil_important=seuil)
    avis["classement"] = colonnes.pop("detail")
    garde = min(0.95, max(0.05, gout + 0.75 * (qualite - 0.5)))   # le streamer garde surtout les bons moments
    tirage = alea.random()
    etat = "proposed" if tirage < 0.12 else "kept" if alea.random() < garde else "rejected"
    if origine != "auto" and etat == "rejected":
        etat = "kept"
    debut = round(alea.uniform(60, max(120.0, duree - 90)), 1)
    longueur = round(alea.uniform(16, 44), 1)
    decale = alea.random() < 0.35 and etat == "kept"            # le streamer a repris la coupe
    return {"start": debut + (round(alea.uniform(-4, 3), 1) if decale else 0.0), "auto_start": debut,
            "end": debut + longueur + (round(alea.uniform(-2, 5), 1) if decale else 0.0), "auto_end": debut + longueur,
            "peak": debut + longueur * 0.6, "score": score, "labels": etiquettes, "signals": signaux,
            "origin": origine, "status": etat, "avis": avis, "qualite": qualite, "classe_vraie": classe, **colonnes}


def _espace(s, d: dict, maintenant: datetime) -> dict:
    """Un espace de streamer et tout ce qu'il a produit. Rend ses compteurs."""
    from scripts.seed_demo import _poser, fr
    from voilaclip import mesure
    from voilaclip.models import Moment, Publication, Short, Source
    from voilaclip.models_admin import AUCUN_MOMENT, Annotation
    from voilaclip.models_mesure import Event, Usage

    alea = _alea(d["cle"])
    cree = maintenant - timedelta(days=d["age"])
    compte = _compte(s, d["cle"], d["nom"], d["formule"], cree, maintenant + timedelta(days=d["essai"]),
                     gout=d["gout"])
    _membres(s, compte, d["cle"], d["membres"], cree, maintenant, alea)
    seuil = 1.2
    compteurs = {"videos": 0, "moments": 0, "shorts": 0, "publications": 0, "annotations": 0, "usages": 0}

    def usage(nom: str, genre: str, quantite: float, quand: datetime, source_id: str, short_id: str | None = None,
              **meta) -> None:
        _poser(s, Usage, _ident(f"usage:{nom}"), kind=genre, quantity=round(quantite, 3), unit=mesure.USAGES[genre],
               cost_eur=mesure.cout(genre, quantite), account_id=compte.id, source_id=source_id, short_id=short_id,
               job_id=None, meta=meta, created_at=quand)
        compteurs["usages"] += 1

    for v in range(d["videos"]):
        source_id = _ident(f"source:{d['cle']}:{v}")
        quand = cree + timedelta(days=(v + 0.4) * d["age"] / (d["videos"] + 0.6), hours=alea.randint(0, 8))
        echec = d["cle"] == "pixel" or (d["cle"] == "kaz" and v == 1)
        en_cours = d["cle"] == "nox" and v == d["videos"] - 1
        duree = 0.0 if echec and d["cle"] == "pixel" else float(alea.randint(35 * 60, 4 * 3600))
        genre = ORIGINES[(v + len(d["cle"])) % len(ORIGINES)]
        jeu = d["jeux"][v % len(d["jeux"])]
        _poser(s, Source, source_id, account_id=compte.id, kind=genre, title=fr(alea.choice(TITRES)),
               status="failed" if echec else "analyzing" if en_cours else "ready",
               progress=0.25 if echec else 0.5 if en_cours else 1.0, error=ECHECS[v % 2] if echec else "",
               original_url="", external_id="", channel_id="", game=jeu, file_path="", filename="",
               size=int(duree * 780_000), received=0, duration=duree, width=1920, height=1080, fps=60.0,
               analysis={}, shorts_wanted=0, created_at=quand, purged_at=quand + timedelta(days=7))
        compteurs["videos"] += 1
        if echec or en_cours:
            if duree:
                usage(f"{d['cle']}:{v}:ingest", "calcul", duree * 0.02, quand + timedelta(seconds=45 + duree * 0.02),
                      source_id, tache="ingest", echec=echec)
            continue
        heures = duree / 3600
        # Les lignes de calcul sont datées de la FIN de leur tâche, l'une après l'autre : le délai de bout en
        # bout se lit. Une vidéo attend longtemps dans la file, une autre est analysée par une machine saturée
        # (son traitement dure plus que la vidéo) : les deux cas que la page « Santé » doit faire voir.
        attente = 1500.0 if (d["cle"], v) == ("lumen", 5) else 45.0
        analyse = duree * alea.uniform(0.1, 0.16) * (13.0 if (d["cle"], v) == ("nox", 1) else 1.0)
        horloge = quand + timedelta(seconds=attente + duree * 0.02)
        usage(f"{d['cle']}:{v}:ingest", "calcul", duree * 0.02, horloge, source_id, tache="ingest", echec=False)
        horloge += timedelta(seconds=analyse)
        usage(f"{d['cle']}:{v}:analyze", "calcul", analyse, horloge, source_id, tache="analyze", echec=False)
        usage(f"{d['cle']}:{v}:transcription", "transcription", heures * alea.uniform(16, 26), horloge, source_id,
              moteur="gateway")
        moments = sorted((_moment(alea, duree, d["gout"], seuil) for _ in range(alea.randint(11, 17))),
                         key=lambda m: m["start"])
        annotee = (d["cle"] == "lumen" and v in (2, 4, 5)) or (d["cle"] == "kaz" and v in (3, 4))
        for i, m in enumerate(moments):
            moment_id = _ident(f"moment:{d['cle']}:{v}:{i}")
            qualite, classe_vraie = m.pop("qualite"), m.pop("classe_vraie")
            _poser(s, Moment, moment_id, account_id=compte.id, source_id=source_id, rank=i, transcript=[],
                   segments=[], learned=m["status"] != "proposed", created_at=quand + timedelta(minutes=20), **m)
            compteurs["moments"] += 1
            usage(f"{d['cle']}:{v}:{i}:entree", "jetons_entree", alea.randint(1500, 2600), quand, source_id,
                  appel="juge", modele="demo")
            usage(f"{d['cle']}:{v}:{i}:sortie", "jetons_sortie", alea.randint(180, 420), quand, source_id,
                  appel="juge", modele="demo")
            short_id = _ident(f"short:{d['cle']}:{v}:{i}")
            publie = m["status"] == "kept" and alea.random() < 0.7
            etat = {"proposed": "ready", "rejected": "rejected"}.get(m["status"], "published" if publie else "approved")
            _poser(s, Short, short_id, account_id=compte.id, source_id=source_id, moment_id=moment_id, status=etat,
                   error="", layout="auto", kind="clip", video_path=f"comptes/{compte.id}/{source_id}/shorts/{short_id}.mp4",
                   thumbs=[], thumb_choice=0, variants={}, title=fr(f"Short de démonstration n° {i + 1}"),
                   description="", hashtags=[], hook="", duration=round(m["end"] - m["start"], 1), score=m["score"],
                   publish_at=None, created_at=quand + timedelta(minutes=30))
            compteurs["shorts"] += 1
            montage = alea.uniform(28, 55)
            horloge += timedelta(seconds=montage)
            usage(f"{d['cle']}:{v}:{i}:render", "calcul", montage, horloge, source_id, short_id, tache="render",
                  echec=False)
            decision = quand + timedelta(hours=alea.randint(2, 40))
            if m["status"] != "proposed" and m["origin"] == "auto":
                _poser(s, Event, _ident(f"evenement:{d['cle']}:{v}:{i}"),
                       name="short_valide" if m["status"] == "kept" else "short_refuse", account_id=compte.id,
                       user_id=None, props={"short_id": short_id, "source_id": source_id, "automatique": False},
                       created_at=min(decision, maintenant - timedelta(minutes=5)))
            if publie:
                facteur = PROFILS[classe_vraie][2] * (1.5 if m["vendeur"] else 1.0) * (0.4 + 1.6 * qualite)
                for reseau in alea.sample(("youtube", "tiktok", "instagram"), alea.randint(1, 3)):
                    mise_en_ligne = min(decision + timedelta(hours=alea.randint(1, 30)),
                                        maintenant - timedelta(hours=1))
                    vues = int(alea.lognormvariate(6.4, 0.7) * facteur * (1.8 if reseau == "tiktok" else 1.0))
                    releve = mise_en_ligne < maintenant - timedelta(hours=20)   # les plus récentes : pas encore
                    _poser(s, Publication, _ident(f"publication:{d['cle']}:{v}:{i}:{reseau}"), account_id=compte.id,
                           short_id=short_id, connection_id=None, provider=reseau, status="published",
                           privacy="public", title=fr(f"Short de démonstration n° {i + 1}"), scheduled_at=mise_en_ligne,
                           published_at=mise_en_ligne, external_id="", url="", error="", automatic=False,
                           options={"consent": reseau == "tiktok"},
                           stats={"views": vues, "updated": (maintenant - timedelta(hours=2)).isoformat()}
                           if releve else {}, created_at=mise_en_ligne - timedelta(hours=1))
                    compteurs["publications"] += 1
            # Annotation : la personne confirme la plupart des bons moments, corrige parfois l'émotion.
            if annotee and m["origin"] == "auto" and qualite > 0.42 and alea.random() < 0.9:
                emotion = PROFILS[classe_vraie][0]
                _poser(s, Annotation, _ident(f"annotation:{d['cle']}:{v}:{i}"), source_id=source_id,
                       account_id=compte.id, start=m["auto_start"] + 2.0, end=m["auto_end"] - 1.0, kind=classe_vraie,
                       emotion=emotion, important=qualite > 0.7, vendeur=(qualite > 0.78) if alea.random() < 0.8 else None,
                       note="", author_id=_ident("membre:equipe:0"), created_at=maintenant - timedelta(days=1))
                compteurs["annotations"] += 1
        if annotee:   # deux bons moments que l'outil n'a pas proposés
            for k in range(2):
                debut = round(alea.uniform(30, max(60.0, duree - 60)), 1)
                _poser(s, Annotation, _ident(f"annotation:{d['cle']}:{v}:manque:{k}"), source_id=source_id,
                       account_id=compte.id, start=debut, end=debut + 14.0, kind=alea.choice(("rires", "exploit")),
                       emotion=alea.choice(("drole", "epique")), important=None, vendeur=None,
                       note="non proposé par l'outil", author_id=_ident("membre:equipe:0"),
                       created_at=maintenant - timedelta(days=1))
                compteurs["annotations"] += 1
        elif d["cle"] == "nox" and v == 0:   # une vidéo regardée en entier, sans rien de bon
            _poser(s, Annotation, _ident(f"annotation:{d['cle']}:{v}:rien"), source_id=source_id, account_id=compte.id,
                   start=0.0, end=duree, kind=AUCUN_MOMENT, emotion=None, important=None, vendeur=None, note="",
                   author_id=_ident("membre:equipe:0"), created_at=maintenant - timedelta(days=1))
            compteurs["annotations"] += 1
    return compteurs


def _taches(s, maintenant: datetime) -> int:
    """Des tâches FINIES (faites ou en échec) : la page « Santé » a de la matière, la file reste vide."""
    from scripts.seed_demo import _poser
    from voilaclip.models import Job

    alea = _alea("taches")
    lignes = [("purge", "done", 0.6, ""), ("refresh_stats", "done", 0.9, ""), ("snapshots", "done", 7.0, ""),
              ("render", "failed", 5.0, "OSError: [Errno 28] espace disque insuffisant (démonstration)"),
              ("analyze", "failed", 26.0, "RuntimeError: analyse interrompue (démonstration)"),
              ("ingest", "failed", 49.0, "TimeoutError: délai dépassé (démonstration)")]
    lignes += [(alea.choice(("ingest", "analyze", "render", "render", "publish")), "done", alea.uniform(1, 150), "")
               for _ in range(24)]
    for i, (genre, etat, il_y_a, erreur) in enumerate(lignes):
        fini = maintenant - timedelta(hours=il_y_a)
        _poser(s, Job, _ident(f"tache:{i}"), account_id=_ident("espace:lumen") if genre not in (
            "purge", "refresh_stats", "snapshots") else None, kind=genre, payload={}, status=etat,
               attempts=3 if etat == "failed" else 1, max_attempts=3, run_after=fini - timedelta(minutes=10),
               locked_by="", locked_at=None, error=erreur, dedup_key=None, created_at=fini - timedelta(minutes=12),
               finished_at=fini)
    return len(lignes)


def _pages_vues(s, maintenant: datetime) -> int:
    from sqlalchemy import delete

    from voilaclip.models_mesure import PageHit

    alea = _alea("pages")
    s.execute(delete(PageHit).where(PageHit.referer_host == REFERENT))
    chemins = (("/", 22), ("/tarifs", 7), ("/streamers-twitch", 5), ("/blog", 4))
    lignes = [PageHit(day=maintenant.date() - timedelta(days=il_y_a), path=chemin, lang="fr", referer_host=REFERENT,
                      hits=max(0, round(alea.gauss(moyenne, moyenne * 0.3))))
              for il_y_a in range(60) for chemin, moyenne in chemins]
    s.add_all(lignes)
    return sum(ligne.hits for ligne in lignes)


# Demandes de contact de plus (scripts/seed_demo.py en pose trois) : il y a (jours), puis les champs.
DEMANDES = (
    {"il_y_a": 0.3, "name": "Jordan (démo)", "channel": "twitch.tv/chaine-fictive-2", "lang": "en",
     "page": "/en/pricing", "entree": "/en/twitch-streamers", "source": "https://www.reddit.com/",
     "referent": "https://www.reddit.com/", "utm": {"utm_source": "reddit", "utm_medium": "social",
                                                    "utm_campaign": "lancement-demo"},
     "forwarded": True, "message": "Hi, does the Creator plan cover two three-hour streams a week? Thanks!"},
    {"il_y_a": 1.2, "name": "Maëlle (démo)", "channel": "", "lang": "fr", "page": "/streamers-twitch",
     "entree": "/", "source": "direct", "referent": "", "utm": {}, "forwarded": False, "forward_error": "HTTP 502",
     "message": "Bonjour, je streame cinq soirs par semaine depuis deux ans et je n'ai jamais eu le temps de "
                "découper mes lives. J'ai essayé de le faire à la main le dimanche, puis avec un monteur, mais "
                "dans les deux cas j'abandonne au bout de trois semaines. Ce que je cherche : un outil qui me "
                "propose les moments, que je valide depuis mon téléphone, et qui publie aux bonnes heures. "
                "Mes questions : est-ce que le chat est pris en compte pour repérer les moments, est-ce que je "
                "peux garder ma webcam en haut de l'image, est-ce que les sous-titres suivent quand je parle "
                "vite, et combien de temps faut-il attendre entre la fin du live et les premiers shorts ? "
                "Dernière chose : je joue surtout à des jeux de tir, mais aussi à des jeux de gestion où il ne "
                "se passe rien pendant vingt minutes. Est-ce que l'outil sait ne rien proposer quand il n'y a "
                "rien de bon ? Merci d'avance pour votre réponse, et bravo pour le site."},
    {"il_y_a": 3.0, "name": "Robot (démo)", "channel": "", "lang": "fr", "page": "/contact", "entree": "/contact",
     "source": "direct", "referent": "", "utm": {}, "forwarded": False, "motif": "piege",
     "message": "Message de démonstration d'un envoi automatique : le champ caché du formulaire était rempli."},
    {"il_y_a": 4.5, "name": "Pressé (démo)", "channel": "", "lang": "es", "page": "/es/contacto",
     "entree": "/es/contacto", "source": "direct", "referent": "", "utm": {}, "forwarded": False,
     "motif": "trop_rapide", "message": "Mensaje de demostración enviado en menos de tres segundos."},
    {"il_y_a": 9.0, "name": "Lou (démo)", "channel": "youtube.com/@chaine-fictive-3", "lang": "de",
     "page": "/de/kontakt", "entree": "/de", "source": "https://www.youtube.com/",
     "referent": "https://www.youtube.com/", "utm": {}, "forwarded": True,
     "message": "Hallo, gibt es die Untertitel auch auf Deutsch? (Nachricht zur Demonstration.)"},
)


def _demandes(s, maintenant: datetime) -> int:
    from scripts.seed_demo import _poser
    from voilaclip.models import ContactRequest

    for i, d in enumerate(DEMANDES):
        quand = maintenant - timedelta(days=d["il_y_a"])
        utm = d["utm"]
        _poser(s, ContactRequest, _ident(f"demande:{i}"), name=d["name"], email=f"demande.{i}.demo@example.com",
               channel=d["channel"], message=d["message"], page=d["page"], source=d["source"], utm=utm,
               forwarded=d["forwarded"], created_at=quand, lang=d["lang"], entree=d["entree"], referent=d["referent"],
               utm_source=utm.get("utm_source", ""), utm_medium=utm.get("utm_medium", ""),
               utm_campaign=utm.get("utm_campaign", ""), utm_content="", utm_term="", motif=d.get("motif", ""),
               forwarded_at=quand + timedelta(seconds=40) if d["forwarded"] else None,
               forward_error=d.get("forward_error", ""))
    return len(DEMANDES)


def _equipe(s, maintenant: datetime):
    """L'espace interne et l'administrateur de démonstration (nom de connexion : NOM_ADMIN)."""
    interne = _compte(s, "equipe", ESPACE_INTERNE, "essai", maintenant - timedelta(days=70),
                      maintenant + timedelta(days=300), interne=True)
    _membres(s, interne, "equipe", (NOM_ADMIN,), maintenant - timedelta(days=70), maintenant, _alea("equipe"))
    return interne


def seed(s, ctx: dict) -> dict:
    """Pose (ou remet en état) la matière de l'administration. `ctx` : `{"maintenant": datetime}`."""
    maintenant = ctx["maintenant"]
    interne = _equipe(s, maintenant)
    totaux: dict[str, int] = {}
    for d in ESPACES:
        for cle, valeur in _espace(s, d, maintenant).items():
            totaux[cle] = totaux.get(cle, 0) + valeur
    s.flush()
    return {"espaces": [interne.id] + [_ident(f"espace:{d['cle']}") for d in ESPACES], "administrateur": NOM_ADMIN,
            **totaux, "taches": _taches(s, maintenant), "pages_vues": _pages_vues(s, maintenant),
            "demandes": _demandes(s, maintenant)}


def main() -> int:
    """`python -m scripts.seed_admin --seul` : une base sans donnée, avec le seul administrateur de démonstration."""
    import argparse
    import sys

    from scripts.seed_demo import _refus
    from voilaclip import db
    from voilaclip.models import now

    ap = argparse.ArgumentParser(description="Pose l'administrateur de démonstration dans la base courante.")
    ap.add_argument("--seul", action="store_true", required=True,
                    help="l'espace interne et son administrateur seulement (la matière complète : "
                         "python -m scripts.seed_demo --admin)")
    ap.parse_args()
    if refus := _refus():
        print(refus, file=sys.stderr)
        return 2
    db.init_db()
    with db.session() as s:
        _equipe(s, now())
    print(f"Base sans donnée : espace « {ESPACE_INTERNE} », nom de connexion « {NOM_ADMIN} » pour /admin")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
