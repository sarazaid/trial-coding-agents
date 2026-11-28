"""Essais réels des cas limites du montage créatif (relecture du 16/11), par le vrai `pipeline.render_short`.

    python -m scripts.essai_casse limites   # short de 6 s, de 90 s, sans son, sans webcam, sans pic, compilation
    python -m scripts.essai_casse avant     # empreinte (framemd5) d'un short monté SANS recette : à comparer
                                            # avec la même commande lancée sur l'arbre de main (non-régression)

Tout est fabriqué ici (mire de ffmpeg, fausse webcam dessinée, bips) : aucun média de tiers. Sorties dans
data/essai-casse/ (ignoré par git). S'appuie sur scripts/essai_effets.py (même base d'essai).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

from scripts import essai_effets as ee

SORTIE = ee.RACINE / "data" / "essai-casse"


def _source(out: Path, duree: float, son: bool = True) -> Path:
    """Une fausse vidéo de live de `duree` secondes (mire animée, webcam dessinée en haut à droite), avec ou sans
    piste son (bips aux instants de `_mots_longs`)."""
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    cam = (f"color=c=0x24304a:size=320x240:rate=30:duration={duree},"
           "drawbox=x='110+10*sin(t*2)':y='50+6*sin(t*3)':w=100:h=130:color=0xe8b98a:t=fill")
    args = ["-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={duree}", "-f", "lavfi", "-i", cam]
    carte = ["-filter_complex", "[0:v][1:v]overlay=960:0,format=yuv420p[v]", "-map", "[v]"]
    if son:
        bips = "+".join(f"0.25*sin(2*PI*200*t)*between(t,{w['s']},{w['e']})" for w in _mots_longs(duree))
        args += ["-f", "lavfi", "-i", f"aevalsrc='0.03*sin(2*PI*90*t)+{bips}':s=48000:d={duree}"]
        carte += ["-map", "2:a", "-c:a", "aac", "-b:a", "128k"]
    ee._ffmpeg(*args, *carte, "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-g", "30", "-shortest",
               str(out))
    return out


def _mots_longs(duree: float) -> list[dict]:
    """Des mots toutes les 2 s, sauf un long silence de 22 à 34 s (passage creux d'un moment long)."""
    mots, t = [], 1.0
    while t < duree - 1:
        if not 22.0 <= t <= 34.0:
            mots.append({"w": "non" if int(t) % 10 == 3 else "bon", "s": round(t, 2), "e": round(t + 0.35, 2)})
        t += 2.0
    return mots


def _empreinte_video(video: Path) -> str:
    """Empreinte des images et du son DÉCODÉS (framemd5) : deux montages identiques donnent la même."""
    sortie = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video), "-map", "0",
                             "-f", "framemd5", "-"], check=True, capture_output=True, text=True).stdout
    lignes = [ligne for ligne in sortie.splitlines() if ligne and not ligne.startswith("#")]
    return f"{hashlib.sha256(chr(10).join(lignes).encode()).hexdigest()[:16]} ({len(lignes)} trames)"


def _bilan(nom: str, secondes: float, monte: dict) -> dict:
    effets = [f"{e['nom']}@{e['ts']}" + (f" NON MONTÉ ({e['ignore']})" if e["ignore"] else "")
              for e in monte["effets"]]
    print(f"[casse] {nom:<14} {secondes:6.1f} s de rendu, short de {monte['duree']} s, style {monte['style']} : "
          + (", ".join(effets) or "(aucun effet)"), flush=True)
    return {"rendu_s": round(secondes, 1), "duree": monte["duree"], "style": monte["style"], "effets": effets}


def limites() -> None:
    from voilaclip import db
    from voilaclip.models import Moment, Short
    longue = _source(SORTIE / "longue.mp4", 130.0)
    muette = _source(SORTIE / "muette.mp4", 64.0, son=False)
    normale = ee.fabriquer_source(ee.SORTIE / "source.mp4")
    cas = {
        "court-6s": {"source": normale, "style": "dynamique", "start": 21.0, "end": 27.0, "peak": ee.MORT},
        "long-90s": {"source": longue, "style": "dejante", "start": 10.0, "end": 100.0, "peak": 80.0, "labels": ("scream",),
                         "mots": _mots_longs(130.0)},
        "sans-son": {"source": muette, "style": "dynamique", "mots": []},
        "sans-webcam": {"source": normale, "style": "dejante", "cam": False, "labels": ("scream",)},
        "sans-pic": {"source": normale, "style": "dejante", "labels": ()},
        "compilation": {"source": normale, "style": "dejante", "labels": ("victory",)},
    }
    bilan = {}
    for nom, reglages in cas.items():
        source = reglages.pop("source")
        ids = ee.creer_short(source, f"casse-{nom}", **reglages)
        if nom == "sans-pic":
            with db.session() as s:
                s.get(Moment, ids["moment"]).signals = {}
        if nom == "compilation":
            with db.session() as s:
                m = s.get(Moment, ids["moment"])
                m.segments = [{"role": "mort", "start": 24.0, "end": 28.0, "peak": ee.MORT},
                              {"role": "mort", "start": 30.0, "end": 34.0, "peak": 32.0},
                              {"role": "reussite", "start": 44.0, "end": 56.0, "peak": ee.VICTOIRE}]
                s.get(Short, ids["short"]).status = "queued"
        try:
            secondes, monte = ee.monter(ids)
        except Exception as exc:  # noqa: BLE001 — le cas suivant quand même
            print(f"[casse] {nom:<14} ÉCHEC : {str(exc)[-400:]}", flush=True)
            bilan[nom] = {"echec": str(exc)[-400:]}
            continue
        bilan[nom] = _bilan(nom, secondes, monte)
        images = math.ceil(monte["duree"] / 0.5)
        for page, depart in enumerate(range(0, min(images, 56), 28)):
            ee.planche(monte["video"], SORTIE / f"{nom}-{page + 1}.jpg", depart * 0.5, 0.5, min(28, images - depart), 7)
    (SORTIE / "limites.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")


def avant() -> None:
    source = ee.fabriquer_source(ee.SORTIE / "source.mp4")
    ids = ee.creer_short(source, "non-regression", avant=True)
    debut = time.monotonic()
    _, monte = ee.monter(ids)
    print(f"[avant] {time.monotonic() - debut:.1f} s, short de {monte['duree']} s, style {monte['style']}, "
          f"empreinte {_empreinte_video(monte['video'])}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("quoi", choices=("limites", "avant"))
    args = ap.parse_args(argv)
    SORTIE.mkdir(parents=True, exist_ok=True)
    ee.SORTIE.mkdir(parents=True, exist_ok=True)
    for ancienne in SORTIE.glob("*.jpg"):
        ancienne.unlink()
    ee.SORTIE = SORTIE
    shutil.rmtree(SORTIE / "donnees", ignore_errors=True)
    (SORTIE / "essai.db").unlink(missing_ok=True)
    ee._env()
    from voilaclip import config, db
    config.reload_settings()
    db.reset_engine()
    db.init_db()
    if args.quoi == "limites":
        limites()
    else:
        avant()
    return 0


if __name__ == "__main__":
    sys.exit(main())
