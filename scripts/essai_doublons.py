"""Essai RÉEL du lot « import » : la règle « même live » (voilaclip/doublons.py) sur les vraies listes.

    python -m scripts.essai_doublons lire [n]     # lit les listes des deux chaînes (n vidéos par liste, défaut 30)
                                                  # et la date de chaque vidéo ; garde le tout dans data/essai-doublons
    python -m scripts.essai_doublons tableau      # applique la règle aux listes gardées : groupes, puis voisins écartés

MÉTADONNÉES publiques seulement (jamais de téléchargement) des deux chaînes déclarées du premier utilisateur,
avec son accord. `lire` écrit `data/essai-doublons/listes.json` (ignoré par git) ; `tableau` ne lit que ce fichier.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

DOSSIER = RACINE / "data" / "essai-doublons"
YOUTUBE = "https://www.youtube.com/channel/UCo6e1fUdYC2-8mBw381DUXg"
LISTES = (("youtube", f"{YOUTUBE}/streams"), ("youtube", f"{YOUTUBE}/videos"),
          ("twitch", "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time"))


def lire(limite: int) -> int:
    from voilaclip import chaines, dates
    videos, vues = [], set()
    for reseau, url in LISTES:
        debut = time.time()
        lues = chaines.lire_liste(url, limite)
        if not lues and reseau == "twitch":          # la liste Twitch revient parfois vide : une relecture
            time.sleep(2)
            lues = chaines.lire_liste(url, limite)
        print(f"{url} : {len(lues)} vidéos en {time.time() - debut:.1f} s")
        for video in lues:
            propre = chaines._propre(reseau, video)
            if propre is not None and propre["id"] not in vues:
                vues.add(propre["id"])
                videos.append({**propre, "reseau": reseau})

    def dater(video: dict) -> dict:
        try:
            quand, genre = dates.du_live(dates.lire_metadonnees(video["url"]))
        except Exception as exc:  # noqa: BLE001 — essai : la panne est écrite, la vidéo reste sans date
            print(f"   date illisible : {video['id']} ({type(exc).__name__})")
            quand, genre = None, ""
        return {**video, "le": quand.astimezone(UTC).isoformat() if quand else "", "genre": genre}

    debut = time.time()
    with ThreadPoolExecutor(max_workers=4) as fils:
        videos = list(fils.map(dater, videos))
    print(f"{len(videos)} vidéos, {sum(1 for v in videos if v['le'])} datées en {time.time() - debut:.1f} s")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    (DOSSIER / "listes.json").write_text(json.dumps(videos, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def _duree(secondes: float) -> str:
    h, reste = divmod(int(secondes), 3600)
    return f"{h} h {reste // 60:02d} min {reste % 60:02d} s"


def _ligne(video: dict) -> str:
    from voilaclip import dates
    quand = dates._instant(video["le"])
    date = quand.strftime("%Y-%m-%d %H:%M:%S") if quand else "sans date          "
    return (f"{video['reseau']:<7} | {video['id']:<11} | {date} UTC | {video['genre'] or '—':<5} | "
            f"{_duree(video['duree']):<17} | {video['titre'][:70]}")


def tableau() -> int:
    from voilaclip import dates, doublons
    videos = json.loads((DOSSIER / "listes.json").read_text(encoding="utf-8"))
    par_reseau: dict[str, int] = {}
    for v in videos:
        par_reseau[v["reseau"]] = par_reseau.get(v["reseau"], 0) + 1
    print(f"{len(videos)} vidéos ({par_reseau}), {sum(1 for v in videos if v['le'])} datées, "
          f"{sum(1 for v in videos if v['genre'] == 'live')} lives")
    print(f"règle : débuts à {doublons.ECART_DEBUT} près, fins à {doublons.ECART_FIN} près, recouvrement "
          f"{doublons.RECOUVREMENT:.0%} de la plus courte ; "
          f"sans date : même titre et durées à {doublons.MEME_DUREE:.0%} près\n")
    groupes = [g for g in doublons.groupes(videos) if len(g) > 1]
    print(f"== {len(groupes)} live(s) présent(s) plusieurs fois, {sum(len(g) - 1 for g in groupes)} doublon(s)")
    for i, groupe in enumerate(groupes, 1):
        print(f"-- groupe {i}")
        for j, video in enumerate(groupe):
            ecart = ""
            a, b = dates._instant(groupe[0]["le"]), dates._instant(video["le"])
            if j and a and b:
                fin = (b + timedelta(seconds=video["duree"])) - (a + timedelta(seconds=groupe[0]["duree"]))
                ecart = f"  [début {(b - a).total_seconds():+.0f} s, fin {fin.total_seconds():+.0f} s]"
            print(("   gardée  " if j == 0 else "   doublon ") + _ligne(video) + ecart)
    print("\n| Live | Titre | Réseau | Date du live (UTC) | Durée | Ligne |\n|---|---|---|---|---|---|")
    for i, groupe in enumerate(groupes, 1):
        for j, video in enumerate(groupe):
            quand = dates._instant(video["le"])
            titre = video["titre"][:70].replace("|", "/")
            print(f"| {i} | {titre} | {video['reseau']} | {quand:%d/%m/%Y %H:%M:%S} | {_duree(video['duree'])} | "
                  f"{'gardée' if j == 0 else 'doublon'} |")
    # Les voisins que la règle n'a PAS regroupés : débuts à moins d'une heure, pour voir ce qu'elle laisse de côté.
    datees = sorted((v for v in videos if v["le"]), key=lambda v: v["le"])
    print("\n== voisins NON regroupés (débuts à moins d'une heure l'un de l'autre)")
    n = 0
    for i, a in enumerate(datees):
        for b in datees[i + 1:]:
            ecart = dates._instant(b["le"]) - dates._instant(a["le"])
            if ecart > timedelta(hours=1):
                break
            if not doublons.meme_live(a, b):
                n += 1
                print(f"-- écart de début {ecart}, durées {_duree(a['duree'])} / {_duree(b['duree'])}")
                print("   " + _ligne(a))
                print("   " + _ligne(b))
    print(f"   ({n} paire(s))")
    # Ancienne règle (même titre, durée à 1 % près) : ce qu'elle regroupait, pour comparer.
    sans_date = [{**v, "le": "", "genre": ""} for v in videos]
    anciens = [g for g in doublons.groupes(sans_date) if len(g) > 1]
    print(f"\n== ancienne règle (titre + durée à 1 %) : {len(anciens)} groupe(s), "
          f"{sum(len(g) - 1 for g in anciens)} doublon(s)")
    for groupe in anciens:
        print("   " + " + ".join(f"{v['reseau']}:{v['id']}" for v in groupe) + f" | {groupe[0]['titre'][:60]}")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "lire":
        raise SystemExit(lire(int(sys.argv[2]) if len(sys.argv) > 2 else 30))
    if mode == "tableau":
        raise SystemExit(tableau())
    print(__doc__)
    raise SystemExit(2)
