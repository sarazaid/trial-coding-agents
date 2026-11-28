"""Essai RÉEL du lot « jeu » : les chapitres d'une VOD Twitch, lus dans ses métadonnées publiques.

    python -m scripts.essai_jeu [URL …]

Pour chaque VOD (par défaut les quatre de la chaîne déclarée du premier utilisateur, avec son accord) :
lit ses MÉTADONNÉES (`beta.video_channel`, la commande de l'import — jamais de téléchargement), l'importe dans
une base jetable par le vrai chemin (`services.import_url` d'une chaîne déclarée), puis affiche les chapitres
gardés, le profil de lecture choisi, le libellé affiché, et — pour un moment placé au milieu de chaque
chapitre — ce que `posts.brief_for` donne au rédacteur : nom du jeu, nom court, tête du titre YouTube, hashtags.

Chaque VOD est lue UNE fois (la sortie est réemployée par l'import). Rien n'est écrit hors de `data/essai-jeu`.
Code de sortie 1 si une lecture échoue.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

VODS = ("https://www.twitch.tv/videos/2887425286", "https://www.twitch.tv/videos/2887124255",
        "https://www.twitch.tv/videos/2926102355", "https://www.twitch.tv/videos/2895850633")
DOSSIER = Path("data") / "essai-jeu"


def _base_jetable() -> None:
    shutil.rmtree(DOSSIER, ignore_errors=True)
    DOSSIER.mkdir(parents=True, exist_ok=True)
    os.environ.update(DATA_DIR=str(DOSSIER / "data"), DATABASE_URL=f"sqlite:///{(DOSSIER / 'essai.db').as_posix()}",
                      OPENAI_BASE_URL="", OPENAI_API_KEY="", MIN_FREE_GB="0")
    from voilaclip import config, db
    config.reload_settings()
    db.reset_engine()
    db.init_db()


def essayer(urls: list[str]) -> int:
    _base_jetable()
    from voilaclip import beta, copywriter, db, jeu, posts, services
    from voilaclip.models import Job, Moment, Short

    lues: dict[str, dict] = {}
    lire = beta.video_channel
    echecs = 0
    with db.session() as s:
        compte = services.login_user(s, email="essai-jeu@example.com", name="Essai jeu").account
        compte.settings = {**(compte.settings or {}), "streamer_name": "Essai", "heures_illimitees": True}
        compte_id = compte.id
    for url in urls:
        print(f"\n=== {url}")
        try:
            lues[url] = lire(url)                                    # LA lecture réelle (métadonnées seulement)
        except Exception as exc:  # noqa: BLE001 — l'essai dit l'échec et passe à la suivante
            print(f"  lecture impossible : {type(exc).__name__} : {exc}")
            echecs += 1
            continue
        meta = lues[url]
        print(f"  titre du live     : {meta['title']!r}  ({meta['duration']:.0f} s, extracteur {meta['extractor']})")
        beta.video_channel = lambda u, **k: lues[u]                  # l'import réemploie la sortie déjà lue
        try:
            with db.session() as s:
                beta.declare_channels(s, compte_id, [meta["uploader_id"]], [])
                src = services.import_url(s, compte_id, url)         # jeu par défaut de l'espace : vide, comme en production
                s.flush()
                print(f"  chapitres gardés  : {[(c['nom'], c['debut'], c['fin']) for c in src.chapters or []]}")
                print(f"  profil de lecture : {src.game}   (calcul : {jeu.profil(src.chapters)})")
                print(f"  libellé affiché   : {jeu.libelle(src)}")
                for chapitre in src.chapters or []:
                    milieu = round((chapitre["debut"] + chapitre["fin"]) / 2, 1)
                    m = Moment(account_id=compte_id, source_id=src.id, start=max(0.0, milieu - 10), end=milieu + 15,
                               peak=milieu, labels=["scream"])
                    s.add(m)
                    s.flush()
                    sh = Short(account_id=compte_id, source_id=src.id, moment_id=m.id, status="ready", duration=25.0,
                               hook="ESSAI", variants={"hooks": ["ESSAI"]})
                    s.add(sh)
                    s.flush()
                    b = posts.brief_for(s, sh)
                    print(f"  moment à {milieu:>8.1f} s dans « {chapitre['nom']} »")
                    print(f"      nom du jeu = {b.game!r} ; nom court = {b.game_short!r} ; tête du titre YouTube = "
                          f"{b.title_game!r} ; profil des hashtags = {b.game_key}")
                    print(f"      hashtags du jeu : YouTube {copywriter.tag_pool(b, 'youtube')['jeu']} ; "
                          f"TikTok {copywriter.tag_pool(b, 'tiktok')['jeu']}")
                    print(f"      titre YouTube d'un gabarit : "
                          f"{copywriter.youtube_title('Tu aurais crié aussi, à ma place ?', b)!r}")
                assert s.query(Job).filter(Job.kind == "ingest").count() >= 1
        except services.Refused as exc:
            print(f"  import refusé : {exc}")
            echecs += 1
        finally:
            beta.video_channel = lire
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(essayer(sys.argv[1:] or list(VODS)))
