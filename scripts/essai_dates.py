"""Essai RÉEL du lot « dates » : ce que yt-dlp donne comme date pour les vidéos d'une chaîne.

    python -m scripts.essai_dates mesure        # ce que donnent les listes à plat et une lecture par vidéo
    python -m scripts.essai_dates listes        # les listes telles que l'application les garde (chaines.lire_liste)
    python -m scripts.essai_dates dater         # le vrai chemin : listes, puis tâche `chaines_dates`, puis relecture

MÉTADONNÉES publiques seulement (jamais de téléchargement) des deux chaînes déclarées du premier utilisateur,
avec son accord. Sert à décider d'où vient la date d'une ligne de liste : voir `voilaclip/chaines.py`
(`lire_liste`, `tache_dater`). `dater` passe par une base jetable (`data/essai-dates`, ignoré par git) ; les deux
autres modes n'écrivent rien.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

TWITCH = "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time"
YOUTUBE = "https://www.youtube.com/channel/UCo6e1fUdYC2-8mBw381DUXg"
CHAMPS = ("timestamp", "release_timestamp", "upload_date", "release_date", "live_status", "was_live", "duration")


def _yt_dlp(*args: str, delai: int = 240) -> tuple[dict | None, float, str]:
    from voilaclip.integrations.download import js_runtime_args
    debut = time.time()
    proc = subprocess.run([sys.executable, "-m", "yt_dlp", *js_runtime_args(), "--no-warnings", *args],
                          check=False, capture_output=True, timeout=delai)
    duree = time.time() - debut
    if proc.returncode != 0:
        return None, duree, proc.stderr.decode("utf-8", "replace")[-300:].strip()
    try:
        return json.loads(proc.stdout.decode("utf-8", "replace").splitlines()[-1]), duree, ""
    except (ValueError, IndexError):
        return None, duree, "sortie illisible"


def _quand(valeur) -> str:
    if not isinstance(valeur, (int, float)):
        return "—"
    return datetime.fromtimestamp(valeur, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _liste(nom: str, url: str, *options: str, limite: int = 30) -> list[dict]:
    data, duree, erreur = _yt_dlp("--flat-playlist", "--playlist-end", str(limite), "--dump-single-json", *options, url)
    entrees = [e for e in ((data or {}).get("entries") or []) if isinstance(e, dict)]
    dates = sum(1 for e in entrees if isinstance(e.get("timestamp"), (int, float)))
    print(f"\n== {nom} : {len(entrees)} entrées en {duree:.1f} s, {dates} avec « timestamp »"
          + (f" — ERREUR : {erreur}" if erreur else ""))
    for e in entrees[:6]:
        champs = ", ".join(f"{c}={e.get(c)!r}" for c in CHAMPS if e.get(c) is not None)
        titre = str(e.get("title") or "")[:44]
        print(f"   {e.get('id')!s:<12} {_quand(e.get('timestamp')):<24} {titre!r} [{champs}]")
    return entrees


def _video(nom: str, url: str) -> dict:
    data, duree, erreur = _yt_dlp("--skip-download", "--no-playlist", "--dump-json", url)
    data = data or {}
    print(f"   {nom} : lecture par vidéo en {duree:.1f} s" + (f" — ERREUR : {erreur}" if erreur else ""))
    for champ in CHAMPS:
        valeur = data.get(champ)
        print(f"      {champ:<18} {valeur!r}" + (f"  → {_quand(valeur)}" if champ.endswith("timestamp") else ""))
    return data


def mesure() -> int:
    twitch = _liste("Twitch, liste à plat", TWITCH)
    streams = _liste("YouTube /streams, liste à plat", f"{YOUTUBE}/streams")
    approx = _liste("YouTube /streams, liste à plat + approximate_date", f"{YOUTUBE}/streams",
                    "--extractor-args", "youtubetab:approximate_date")
    _liste("YouTube /videos, liste à plat", f"{YOUTUBE}/videos")
    _liste("YouTube /videos, liste à plat + approximate_date", f"{YOUTUBE}/videos",
           "--extractor-args", "youtubetab:approximate_date")
    print("\n== Lecture par vidéo (date exacte) et écart de la date approchée")
    if twitch:
        vod = str(twitch[0].get("id") or "").lstrip("v")
        exact = _video(f"Twitch {vod}", f"https://www.twitch.tv/videos/{vod}")
        print(f"      liste à plat : {_quand(twitch[0].get('timestamp'))} ; par vidéo : {_quand(exact.get('timestamp'))}")
    approchees = {str(e.get("id")): e.get("timestamp") for e in approx}
    for e in [*streams[:2], *streams[-1:]]:
        ident = str(e.get("id"))
        exact = _video(f"YouTube {ident}", f"https://www.youtube.com/watch?v={ident}")
        vrai = exact.get("release_timestamp") or exact.get("timestamp")
        a_peu_pres = approchees.get(ident)
        if isinstance(vrai, (int, float)) and isinstance(a_peu_pres, (int, float)):
            print(f"      date approchée : {_quand(a_peu_pres)} ; vraie : {_quand(vrai)} ; "
                  f"écart : {(a_peu_pres - vrai) / 3600:+.1f} h")
    return 0


def listes() -> int:
    from voilaclip import chaines
    for nom, url in (("Twitch", TWITCH), ("YouTube /streams", f"{YOUTUBE}/streams"), ("YouTube /videos", f"{YOUTUBE}/videos")):
        debut = time.time()
        videos = chaines.lire_liste(url)
        print(f"\n== {nom} : {len(videos)} vidéos en {time.time() - debut:.1f} s, "
              f"{sum(1 for v in videos if v.get('le'))} datées par la liste")
        for v in videos[:8]:
            print(f"   {v['id']:<12} {(v.get('le') or '—')!s:<26} {v['duree']:>7.0f} s  {v['titre'][:50]!r}")
    return 0


def dater() -> int:
    """Le chemin de l'application, sur les deux chaînes réelles : `chaines.lister` (listes à plat), la tâche
    `chaines_dates` (une lecture par vidéo, en arrière-plan en production), puis une seconde relecture des
    chaînes — qui ne doit relire AUCUNE vidéo déjà datée."""
    dossier = Path("data") / "essai-dates"
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True, exist_ok=True)
    os.environ.update(DATA_DIR=str(dossier / "data"), DATABASE_URL=f"sqlite:///{(dossier / 'essai.db').as_posix()}",
                      OPENAI_BASE_URL="", OPENAI_API_KEY="", MIN_FREE_GB="0")
    from voilaclip import chaines, config, dates, db, fuseau, services
    from voilaclip.models import Account, Job
    config.reload_settings()
    db.reset_engine()
    db.init_db()
    lectures: list[str] = []
    vraie = dates.lire_metadonnees
    dates.lire_metadonnees = lambda url: (lectures.append(url), vraie(url))[1]
    with db.session() as s:
        compte_id = services.login_user(s, email="essai-dates@example.com", name="Essai dates").account_id
        compte = s.get(Account, compte_id)
        compte.settings = {**(compte.settings or {}),
                           "chaines": {"twitch": ["sukoplay"], "youtube": ["UCo6e1fUdYC2-8mBw381DUXg", "sukoplayy"]}}
    debut = time.time()
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, compte_id))
        en_file = s.query(Job).filter_by(kind="chaines_dates").count()
    total = sum(len(c["videos"]) for c in garde["chaines"])
    print(f"== listes lues en {time.time() - debut:.1f} s : {total} vidéos, {len(lectures)} lecture(s) par vidéo, "
          f"{len(chaines._sans_date(garde))} sans date, tâche `chaines_dates` en file : {en_file}")
    debut = time.time()
    chaines.tache_dater({"account_id": compte_id})
    duree = time.time() - debut
    with db.session() as s:
        garde = s.get(Account, compte_id).settings[chaines.CLE]
    datees = sum(1 for c in garde["chaines"] for v in c["videos"] if v.get("le"))
    print(f"== tâche `chaines_dates` : {len(lectures)} lectures en {duree:.1f} s ({chaines.FILS_DATES} à la fois), "
          f"{datees} vidéos datées sur {total}, en panne : {garde.get('dates_ko') or {}}")
    zone = fuseau.zone()
    for chaine in garde["chaines"]:
        print(f"-- {chaine['reseau']} ({chaine['nom']}), heure de Paris")
        for v in chaine["videos"]:
            print(f"   {dates.jour_heure(v.get('le'), zone, 'fr') or '—':<20} {v.get('genre') or '':<6} "
                  f"{v['duree']:>7.0f} s  {v['titre'][:56]!r}")
    avant = len(lectures)
    debut = time.time()
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, compte_id))
    chaines.tache_dater({"account_id": compte_id})
    print(f"== seconde relecture des chaînes + tâche : {len(lectures) - avant} lecture(s) par vidéo de plus "
          f"en {time.time() - debut:.1f} s, {len(chaines._sans_date(garde))} sans date")
    shutil.rmtree(dossier, ignore_errors=True)
    return 0 if datees else 1


if __name__ == "__main__":
    modes = {"mesure": mesure, "listes": listes, "dater": dater}
    sys.exit(modes.get(sys.argv[1] if len(sys.argv) > 1 else "mesure", mesure)())
