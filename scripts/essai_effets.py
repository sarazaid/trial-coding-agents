"""Essais réels des effets de montage (lot « créatif ») : mesure du temps de rendu et planches d'images.

    python -m scripts.essai_effets mesure      # secondes de rendu d'un short de 30 s : avant, sobre, dynamique, déjanté
    python -m scripts.essai_effets planches    # une planche par groupe d'effets (une image toutes les 0,2 s autour de
                                               # chaque effet) + trois shorts de démonstration (une image par 0,5 s)

Tout est fabriqué ici : la « vidéo de live » est une mire animée de ffmpeg avec une fausse webcam dessinée,
un écran gris « ÉLIMINÉ » et un « VICTOIRE » ; les médias de la bibliothèque d'essai (image, GIF, son) sont
dessinés ou calculés par ce script. Aucun média de tiers. Sorties dans data/essai-effets/ (ignoré par git).
Le script passe par le vrai `pipeline.render_short`, dans une base et un dossier de données à lui.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "data" / "essai-effets"
POLICE = RACINE / "voilaclip" / "assets" / "fonts" / "Anton-Regular.ttf"
CAM = [0.75, 0.0, 0.25, 1 / 3]                 # la fausse webcam : en haut à droite
DUREE = 64.0
MORT, VICTOIRE = 26.0, 50.0
START, END, PEAK = 10.0, 40.0, MORT            # le short d'essai : 30 s, le pic à 16 s
PAROLES = [("Bon", 10.6), ("on", 10.9), ("y", 11.1), ("va", 11.3), ("doucement", 11.8), ("regarde", 21.0),
           ("il", 21.4), ("arrive", 21.7), ("non", 25.1), ("non", 25.4), ("quoi", 27.0), ("c'est", 28.2),
           ("pas", 28.5), ("possible", 28.8), ("allez", 33.0), ("on", 33.4), ("recommence", 33.7)]


def _env() -> None:
    donnees = SORTIE / "donnees"
    os.environ.update(VOILACLIP_ENV="test", DATA_DIR=str(donnees), DATABASE_URL=f"sqlite:///{(SORTIE / 'essai.db').as_posix()}",
                      TRANSCRIBE_BACKEND="none", OPENAI_BASE_URL="", OPENAI_API_KEY="", DEV_LOGIN="1",
                      BASE_URL="http://localhost", INSERTS_PERSO="1")


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def fabriquer_source(out: Path) -> Path:
    """La fausse vidéo de live : 1280×720, 30 images/s, 64 s. Une mire animée (« le jeu »), une fausse webcam
    dessinée en haut à droite (un fond, une tête et deux yeux qui bougent), un écran gris « ÉLIMINÉ » à 26 s,
    « VICTOIRE » à 50 s, un fond sonore et des « mots » en bips."""
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    police = str(POLICE).replace("\\", "/").replace(":", "\\:")
    gris = f"between(t,{MORT},{MORT + 1.8})"
    jeu = (f"testsrc2=size=1280x720:rate=30:duration={DUREE},"
           f"hue=s='if({gris},0,1)',"
           f"drawtext=fontfile='{police}':text='ELIMINE':fontsize=110:fontcolor=white:borderw=6:bordercolor=black:"
           f"x=(w-text_w)/2-160:y=(h-text_h)/2:enable='{gris}',"
           f"drawtext=fontfile='{police}':text='VICTOIRE':fontsize=110:fontcolor=yellow:borderw=6:bordercolor=black:"
           f"x=(w-text_w)/2-160:y=(h-text_h)/2:enable='between(t,{VICTOIRE},{VICTOIRE + 2.5})'")
    cam = (f"color=c=0x24304a:size=320x240:rate=30:duration={DUREE},"
           "drawbox=x='110+10*sin(t*2)':y='50+6*sin(t*3)':w=100:h=130:color=0xe8b98a:t=fill,"
           "drawbox=x='130+10*sin(t*2)':y='90+6*sin(t*3)':w=16:h=16:color=black:t=fill,"
           "drawbox=x='174+10*sin(t*2)':y='90+6*sin(t*3)':w=16:h=16:color=black:t=fill,"
           "drawbox=x='140+10*sin(t*2)':y='140+6*sin(t*3)':w=40:h='10+8*abs(sin(t*5))':color=0x802020:t=fill")
    bips = "+".join(f"0.25*sin(2*PI*{180 + 20 * (k % 5)}*t)*between(t,{s},{s + 0.28})" for k, (_, s) in enumerate(PAROLES))
    son = f"aevalsrc='0.03*sin(2*PI*90*t)+{bips}+0.5*sin(2*PI*60*t)*between(t,{MORT},{MORT + 0.4})':s=48000:d={DUREE}"
    _ffmpeg("-f", "lavfi", "-i", jeu, "-f", "lavfi", "-i", cam, "-f", "lavfi", "-i", son,
            "-filter_complex", "[0:v][1:v]overlay=960:0,format=yuv420p[v]", "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", "30", "-c:a", "aac", "-b:a", "128k",
            "-shortest", str(out))
    return out


def _mots() -> list[dict]:
    return [{"w": w, "s": s, "e": s + 0.28} for w, s in PAROLES]


def creer_short(source: Path, nom: str, *, style: str | None = None, recette: dict | None = None,
                labels: tuple[str, ...] = ("death",), avant: bool = False, cam: bool = True,
                peak: float = PEAK, start: float = START, end: float = END, mots: list[dict] | None = None) -> dict:
    """Un compte, une source, un moment et un short d'essai. `avant=True` : un short « déjà monté » sans
    recette (le montage d'avant le lot). `recette` : une recette posée telle quelle (effets figés)."""
    from voilaclip import db, services, storage
    from voilaclip.models import Account, Moment, Short, Source
    with db.session() as s:
        compte = services.login_user(s, email=f"essai+{nom}@example.com", name=f"Essai {nom}").account_id
        acc = s.get(Account, compte)
        reglages = {**(acc.settings or {}), "streamer_name": "essai", "expressions": False}
        if cam:
            reglages["webcam_box"] = CAM
        if style:
            reglages["montage_style"] = style
        acc.settings = reglages
        src = Source(account_id=compte, kind="upload", status="ready", duration=DUREE, width=1280, height=720,
                     fps=30.0, game="generic", title="Vidéo d'essai",
                     analysis={"events": [{"t": MORT, "kind": "death", "conf": 0.9, "word": "", "how": "ocr"},
                                          {"t": VICTOIRE, "kind": "victory", "conf": 0.9, "word": "", "how": "ocr"}]})
        s.add(src)
        s.flush()
        dossier = storage.source_dir(compte, src.id)
        cible = dossier / "source.mp4"
        if not cible.exists():
            try:
                os.link(source, cible)
            except OSError:
                shutil.copyfile(source, cible)
        src.file_path = storage.rel(cible)
        m = Moment(account_id=compte, source_id=src.id, start=start, end=end, peak=peak, auto_start=start,
                   auto_end=end, labels=list(labels), signals={"scream": 0.7, "loud": 0.6}, score=1.2,
                   transcript=_mots() if mots is None else mots, avis={})
        s.add(m)
        s.flush()
        variants: dict = {"hooks": ["IL NE FALLAIT PAS"]}
        if recette is not None:
            variants["montage"] = recette
        sh = Short(account_id=compte, source_id=src.id, moment_id=m.id, status="queued", title=f"Essai {nom}",
                   variants=variants, video_path="deja-monte.mp4" if avant else "")
        s.add(sh)
        s.flush()
        return {"compte": compte, "source": src.id, "short": sh.id, "moment": m.id}


def monter(ids: dict) -> tuple[float, dict]:
    """Monte le short par la vraie tâche de rendu. Rend (secondes d'horloge, ce qui a été monté)."""
    from voilaclip import db, pipeline, storage
    from voilaclip.models import Short
    debut = time.monotonic()
    pipeline.render_short({"short_id": ids["short"]})
    secondes = time.monotonic() - debut
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        if sh.status != "ready":
            raise RuntimeError(f"montage en échec : {sh.status} {sh.error}")
        montage = (sh.variants or {}).get("montage") or {}
        return secondes, {"video": storage.abs_path(sh.video_path), "duree": sh.duration,
                          "style": montage.get("applique", "avant"), "rendu_s": montage.get("rendu_s"),
                          "effets": [{"nom": e["nom"], "ts": e.get("ts"), "ignore": e.get("ignore", ""),
                                      "reglages": e.get("reglages") or {}} for e in montage.get("effets") or []]}


def figee(effets: list[dict]) -> dict:
    """Une recette posée telle quelle (aucun recalcul) : pour montrer un effet précis."""
    return {"v": 1, "style": "sobre", "modifie": True, "attente": True,
            "effets": [{"id": f"x{k}", "auto": True, "son": "", **e} for k, e in enumerate(effets)]}


def planche(video: Path, out: Path, debut: float, pas: float, images: int, colonnes: int, cote: int = 300) -> Path:
    """Une planche : `images` images de la vidéo à partir de `debut`, une tous les `pas` secondes, l'instant
    écrit en haut de chacune."""
    police = str(POLICE).replace("\\", "/").replace(":", "\\:")
    lignes = math.ceil(images / colonnes)
    filtres = (f"fps={1 / pas:.4f}:start_time={max(0.0, debut):.3f},scale={cote}:-2,"
               f"drawtext=fontfile='{police}':text='%{{pts\\:hms}}':fontsize=22:fontcolor=white:box=1:"
               f"boxcolor=black@0.7:boxborderw=4:x=6:y=6,tile={colonnes}x{lignes}:margin=6:padding=4")
    _ffmpeg("-ss", f"{max(0.0, debut):.3f}", "-t", f"{images * pas:.3f}", "-copyts", "-i", str(video), "-vf", filtres,
            "-frames:v", "1", "-q:v", "3", str(out))
    return out


def medias_d_essai(compte: str) -> dict:
    """Trois médias fabriqués ici, importés dans la bibliothèque du compte par le vrai import (garantie cochée) :
    une image, un GIF animé, un son."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    from voilaclip import bibliotheque, db
    police = ImageFont.truetype(str(POLICE), 96)
    image = Image.new("RGBA", (640, 480), (255, 229, 0, 255))
    trace = ImageDraw.Draw(image)
    trace.rectangle([16, 16, 623, 463], outline=(20, 20, 20, 255), width=14)
    trace.text((320, 240), "TON IMAGE", font=police, fill=(20, 20, 20, 255), anchor="mm")
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    png = tampon.getvalue()
    vues = []
    for k in range(12):
        vue = Image.new("RGB", (480, 360), (16, 18, 40))
        trace = ImageDraw.Draw(vue)
        x = 40 + 30 * k
        trace.ellipse([x, 120, x + 120, 240], fill=(255, 90, 60))
        trace.text((240, 310), "TON GIF", font=ImageFont.truetype(str(POLICE), 56), fill=(255, 255, 255), anchor="mm")
        vues.append(vue)
    tampon = io.BytesIO()
    vues[0].save(tampon, "GIF", save_all=True, append_images=vues[1:], duration=120, loop=0)
    gif = tampon.getvalue()
    t = np.arange(int(48000 * 0.8)) / 48000
    onde = (0.5 * np.sin(2 * np.pi * (440 + 300 * t) * t) * np.exp(-t * 2) * 32767).astype(np.int16)
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(onde.tobytes())
    wav = tampon.getvalue()
    out = {}
    with db.session() as s:
        for nom, data in (("image", png), ("gif", gif), ("son", wav)):
            out[nom] = bibliotheque.importer(s, compte, "", f"Essai {nom}", data, garantie=True).id
    return out


def mesure(source: Path, tours: int) -> None:
    """Temps de rendu d'un short de 30 s (mort lue à l'écran, webcam + jeu), par `pipeline.render_short`."""
    resultats: dict[str, list[float]] = {}
    details = {}
    for tour in range(tours):
        for nom, style, avant in (("avant", None, True), ("sobre", "sobre", False), ("dynamique", "dynamique", False),
                                  ("dejante", "dejante", False)):
            ids = creer_short(source, f"mesure-{nom}-{tour}", style=style, avant=avant)
            secondes, monte = monter(ids)
            resultats.setdefault(nom, []).append(round(secondes, 1))
            details[nom] = {"duree_short_s": monte["duree"], "effets": [e["nom"] for e in monte["effets"]]}
            print(f"[mesure] tour {tour + 1} {nom:<10} {secondes:6.1f} s de rendu, short de {monte['duree']} s, "
                  f"effets : {', '.join(e['nom'] for e in monte['effets']) or '(montage d’avant)'}", flush=True)
    base = min(resultats["avant"])
    print("[mesure] --- meilleur de", tours, "tour(s) ---")
    for nom, valeurs in resultats.items():
        print(f"[mesure] {nom:<10} {min(valeurs):6.1f} s  (x{min(valeurs) / base:.2f} du montage d'avant)  "
              f"tous les tours : {valeurs}  short : {details[nom]['duree_short_s']} s")
    (SORTIE / "mesure.json").write_text(json.dumps({"secondes": resultats, "details": details}, ensure_ascii=False,
                                                   indent=1), encoding="utf-8")


def planches(source: Path) -> None:
    """Planches par groupe d'effets (une image toutes les 0,2 s autour de chaque effet), puis trois shorts de
    démonstration, un par style (une image par demi-seconde)."""
    for ancienne in SORTIE.glob("*.jpg"):
        ancienne.unlink()
    action = {"x": 430, "y": 1330}
    groupes = {
        # nom : (étiquettes, webcam montrée ?, effets figés)
        "gel": (("death",), True, [
            {"nom": "zoom_lent", "repere": "pic", "t": PEAK, "reglages": {"montee": 2.5, "force": 0.06}},
            {"nom": "gel", "repere": "pic", "t": PEAK, "reglages": {"duree": 0.7}},
            {"nom": "mot", "repere": "pic", "t": PEAK, "reglages": {"texte": "RIP", "duree": 0.7}},
            {"nom": "cercle", "repere": "pic", "t": PEAK, "reglages": {**action, "duree": 0.7}}]),
        "ralenti": (("victory",), True, [
            {"nom": "ralenti", "repere": "pic", "t": PEAK, "reglages": {"avant": 0.5, "apres": 0.7, "vitesse": 0.5}},
            {"nom": "mot", "repere": "pic", "t": PEAK, "reglages": {"texte": "GG", "duree": 1.0}},
            {"nom": "emoji", "repere": "pic", "t": PEAK, "reglages": {"emoji": "trophee", "nombre": 1, "duree": 1.0}}]),
        "secousse": (("scream",), True, [
            {"nom": "flash", "repere": "pic", "t": PEAK, "reglages": {}},
            {"nom": "secousse", "repere": "pic", "t": PEAK, "reglages": {}},
            {"nom": "zoom_appui", "repere": "pic", "t": PEAK, "reglages": {"foyer": "visage"}},
            {"nom": "mot", "repere": "pic", "t": PEAK, "reglages": {"texte": "QUOI ?!", "duree": 0.9}},
            {"nom": "emoji", "repere": "pic", "t": PEAK, "reglages": {"emoji": "peur", "nombre": 3, "duree": 0.9}},
            {"nom": "fleche", "repere": "instant", "t": PEAK + 4.0, "reglages": {**action, "duree": 0.9}}]),
        "accelere": (("death",), True, [
            {"nom": "accelere", "repere": "instant", "t": 12.6, "reglages": {"de": 12.6, "a": 20.2, "vitesse": 2.5}},
            {"nom": "carton", "repere": "instant", "t": 29.6, "reglages": {
                "coupe": [29.6, 32.6], "duree": 1.3, "texte": "Quelques instants plus tard…"}}]),
        "sans-webcam": (("scream",), False, [
            {"nom": "zoom_appui", "repere": "pic", "t": PEAK, "reglages": {"foyer": "action"}},
            {"nom": "mot", "repere": "pic", "t": PEAK, "reglages": {"texte": "IMPOSSIBLE !", "duree": 0.9}},
            {"nom": "emoji", "repere": "pic", "t": PEAK, "reglages": {"emoji": "rage", "nombre": 1, "duree": 0.9}},
            {"nom": "carton", "repere": "apres_pic", "t": PEAK + 5.0, "reglages": {
                "duree": 1.3, "texte": "Pendant ce temps…"}},
            {"nom": "emoji", "repere": "debut", "t": START + 1.0, "reglages": {"emoji": "feu", "nombre": 1,
                                                                                "duree": 1.0}},
            {"nom": "mot", "repere": "debut", "t": START + 1.6, "reglages": {"texte": "GG", "duree": 0.9}}]),
    }
    bilan = {}
    for nom, (labels, cam, effets) in groupes.items():
        ids = creer_short(source, f"planche-{nom}", recette=figee(effets), labels=labels, cam=cam)
        secondes, monte = monter(ids)
        bilan[nom] = monte["effets"]
        shutil.copyfile(monte["video"], SORTIE / f"effet-{nom}.mp4")
        vus = set()
        for e in monte["effets"]:
            if e["ts"] is None or e["nom"] == "zoom_lent" or round(e["ts"]) in vus:
                continue
            vus.add(round(e["ts"]))
            planche(monte["video"], SORTIE / f"effet-{nom}-{e['nom']}-{e['ts']:05.1f}.jpg", e["ts"] - 0.8, 0.2, 14, 7)
        print(f"[planches] {nom} : {secondes:.1f} s de rendu, short de {monte['duree']} s, "
              + ", ".join(f"{e['nom']}@{e['ts']}{' NON MONTÉ ' + e['ignore'] if e['ignore'] else ''}"
                          for e in monte["effets"]), flush=True)

    # Les inserts du streamer : image en incrustation, GIF en plein écran, son seul.
    ids = creer_short(source, "planche-inserts", style="sobre")
    medias = medias_d_essai(ids["compte"])
    from voilaclip import db
    from voilaclip.media import effets as fx
    from voilaclip.models import Short
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        recette = fx.nouvelle("sobre")
        recette = fx.ajouter(recette, "insert", "avant_pic", {"media": medias["image"], "mode": "incrustation",
                                                             "coin": "haut_droite", "duree": 2})
        recette = fx.ajouter(recette, "insert", "apres_pic", {"media": medias["gif"], "mode": "plein"})
        recette = fx.ajouter(recette, "insert", "fin", {"media": medias["son"], "mode": "son"})
        recette = fx.ajouter(recette, "insert", "debut", {"media": medias["image"], "mode": "incrustation",
                                                         "coin": "bas_gauche", "duree": 2})
        sh.variants = {**sh.variants, "montage": recette}
    secondes, monte = monter(ids)
    bilan["inserts"] = monte["effets"]
    shutil.copyfile(monte["video"], SORTIE / "effet-inserts.mp4")
    for e in monte["effets"]:
        if e["nom"] == "insert" and e["ts"] is not None and e["reglages"].get("mode") != "son":
            planche(monte["video"], SORTIE / f"effet-inserts-{e['reglages']['mode']}-{e['ts']:05.1f}.jpg",
                    e["ts"] - 0.6, 0.2, 14, 7)
    print(f"[planches] inserts : {secondes:.1f} s de rendu, short de {monte['duree']} s, "
          + ", ".join(f"{e['nom']}({e['reglages'].get('mode', '')})@{e['ts']}" for e in monte["effets"]), flush=True)

    # Trois shorts de démonstration complets, un par style, sur le même moment (une mort lue à l'écran).
    for style in ("sobre", "dynamique", "dejante"):
        ids = creer_short(source, f"demo-{style}", style=style)
        secondes, monte = monter(ids)
        bilan[f"demo-{style}"] = monte["effets"]
        shutil.copyfile(monte["video"], SORTIE / f"demo-{style}.mp4")
        images = math.ceil(monte["duree"] / 0.5)
        for page, depart in enumerate(range(0, images, 28)):
            planche(monte["video"], SORTIE / f"demo-{style}-{page + 1}.jpg", depart * 0.5, 0.5,
                    min(28, images - depart), 7)
        print(f"[planches] démonstration {style} : {secondes:.1f} s de rendu, short de {monte['duree']} s, "
              + ", ".join(f"{e['nom']}@{e['ts']}" for e in monte["effets"]), flush=True)
    (SORTIE / "planches.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[planches] {len(list(SORTIE.glob('*.jpg')))} image(s) dans {SORTIE}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("quoi", choices=("mesure", "planches"))
    ap.add_argument("--tours", type=int, default=2, help="mesure : nombre de tours (on garde le meilleur)")
    args = ap.parse_args(argv)
    SORTIE.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(SORTIE / "donnees", ignore_errors=True)
    (SORTIE / "essai.db").unlink(missing_ok=True)
    _env()
    from voilaclip import config, db
    config.reload_settings()
    db.reset_engine()
    db.init_db()
    source = fabriquer_source(SORTIE / "source.mp4")
    if args.quoi == "mesure":
        mesure(source, max(1, args.tours))
    else:
        planches(source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
