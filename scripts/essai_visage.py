"""Essai des miniatures et de la première image sur un VRAI visage (machine de développement seulement).

    python -m scripts.essai_visage                    # télécharge une photographie du domaine public
    python -m scripts.essai_visage --photo portrait.jpg

Le moteur des miniatures n'avait vu qu'un personnage dessiné, que le détecteur du dépôt ne reconnaît
pas. Cet essai pose une vraie photographie dans une « webcam » incrustée sur la vidéo d'essai du dépôt
(`scripts/make_sample.py`), encode le tout comme un vrai direct (la webcam bouge un peu, la bouche
s'ouvre autour du pic : assombrie entre les coins trouvés par le détecteur), puis fait travailler le
moteur réel : détection du visage dans la webcam, choix de l'image, trois miniatures, première image.

La photographie est téléchargée pour l'essai, gardée dans `data/essai-visage/` (ignoré par git) et
jamais ajoutée au dépôt : portraits officiels de la NASA, dans le domaine public.
Sorties : `data/essai-visage/` (miniatures, réductions, première image, planche).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from scripts.essai_miniatures import planche
from voilaclip.media import ffmpeg, thumbnail

SORTIE = Path("data/essai-visage")
# Portraits officiels de la NASA (domaine public), servis par Wikimedia Commons.
PHOTOS = (
    "https://commons.wikimedia.org/wiki/Special:FilePath/Sally_Ride_(1984).jpg?width=900",
    "https://commons.wikimedia.org/wiki/Special:FilePath/Neil_Armstrong_pose.jpg?width=900",
    "https://commons.wikimedia.org/wiki/Special:FilePath/Christina_Koch_official_portrait_in_an_EMU.jpg?width=900",
)
WEBCAM = [0.02, 0.60, 0.27, 0.38]      # webcam incrustée : en bas à gauche (fractions de l'image)
PIC, DEBUT, FIN = 57.6, 45.0, 62.0     # l'écran de mort de la vidéo d'essai
ACCROCHES = ["IL M'A TUÉ", "NON NON NON", "C'EST PAS POSSIBLE"]
PAROLES = "Non non non, c'est pas possible, il m'a tué !"
TAILLE = (1920, 1080)


def telecharger(dossier: Path) -> Path | None:
    for i, url in enumerate(PHOTOS):
        cible = dossier / f"photo-{i}.jpg"
        if cible.exists() and cible.stat().st_size > 10_000:
            return cible
        try:
            requete = urllib.request.Request(url, headers={"User-Agent": "essai-miniatures/1.0"})
            with urllib.request.urlopen(requete, timeout=30) as reponse:   # adresse fixe, en https
                data = reponse.read()
            if len(data) > 10_000:
                cible.write_bytes(data)
                Image.open(cible).verify()
                return cible
        except Exception as exc:   # noqa: BLE001 — on essaie la photographie suivante
            print(f"   téléchargement impossible ({type(exc).__name__}) : {url}")
    return None


def cadrer(photo: Path, largeur: int, hauteur: int) -> Image.Image:
    """La photographie cadrée comme une webcam : buste, visage au tiers haut."""
    img = Image.open(photo).convert("RGB")
    ratio = largeur / hauteur
    w = img.width
    h = min(img.height, round(w / ratio))
    haut = max(0, min(img.height - h, round(img.height * 0.04)))
    return img.crop((0, haut, w, haut + h)).resize((largeur, hauteur), Image.LANCZOS)


def bouche_ouverte(cam: Image.Image) -> Image.Image | None:
    """La même image, bouche ouverte : une ellipse sombre entre les coins de la bouche que le
    détecteur a trouvés (rien d'inventé ailleurs). `None` si aucun visage n'est trouvé."""
    visage = thumbnail.find_face(np.asarray(cam), fullcam=True)
    if visage is None:
        return None
    (rx, ry), (lx, ly) = visage["points"][3], visage["points"][4]
    largeur = max(8.0, abs(lx - rx))
    cx, cy = (rx + lx) / 2, (ry + ly) / 2 + largeur * 0.12
    calque = Image.new("L", cam.size, 0)
    ImageDraw.Draw(calque).ellipse((cx - largeur * 0.36, cy - largeur * 0.22, cx + largeur * 0.36, cy + largeur * 0.42),
                                   fill=255)
    sombre = Image.new("RGB", cam.size, (38, 12, 14))
    return Image.composite(sombre, cam, calque.filter(ImageFilter.GaussianBlur(max(1.0, largeur * 0.04))))


def fabriquer(dossier: Path, photo: Path) -> Path:
    """La vidéo d'essai : le jeu de `make_sample`, la webcam incrustée qui bouge un peu, la bouche
    ouverte de 0,2 s avant à 1,1 s après le pic. Encodée en H.264 comme un vrai direct."""
    jeu = dossier / "echantillon.mp4"
    if not jeu.exists():
        subprocess.run([sys.executable, "-m", "scripts.make_sample", str(jeu), "--duree", "70"], check=True)
    cw, ch = round(WEBCAM[2] * TAILLE[0]) // 2 * 2, round(WEBCAM[3] * TAILLE[1]) // 2 * 2
    calme = cadrer(photo, cw + 16, ch + 16)        # un peu plus large : la webcam « bouge » dans son cadre
    ouverte = bouche_ouverte(calme)
    calme.save(dossier / "webcam-calme.png")
    (ouverte or calme).save(dossier / "webcam-ouverte.png")
    x, y = round(WEBCAM[0] * TAILLE[0]), round(WEBCAM[1] * TAILLE[1])
    a, b = PIC - 0.2 - DEBUT + 2, PIC + 1.1 - DEBUT + 2
    bouge = f"crop={cw}:{ch}:8+6*sin(t*2.1):8+5*sin(t*1.3)"
    graphe = (f"[0:v]scale={TAILLE[0]}:{TAILLE[1]},setsar=1[jeu];"
              f"[1:v]{bouge}[c1];[2:v]{bouge}[c2];"
              f"[jeu][c1]overlay={x}:{y}[v1];"
              f"[v1][c2]overlay={x}:{y}:enable='between(t,{a:.2f},{b:.2f})',format=yuv420p[v]")
    sortie = dossier / "direct.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{DEBUT - 2}", "-t", f"{FIN - DEBUT + 4}",
                    "-i", str(jeu), "-loop", "1", "-framerate", "30", "-i", str(dossier / "webcam-calme.png"),
                    "-loop", "1", "-framerate", "30", "-i", str(dossier / "webcam-ouverte.png"),
                    "-filter_complex", graphe, "-map", "[v]", "-map", "0:a?", "-shortest", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "24", "-c:a", "aac", str(sortie)], check=True)
    return sortie


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--photo", help="photographie déjà sur la machine (sinon : téléchargée)")
    ap.add_argument("--sortie", default=str(SORTIE))
    args = ap.parse_args()
    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    photo = Path(args.photo) if args.photo else telecharger(dossier)
    if photo is None or not photo.exists():
        print("Aucune photographie : l'essai ne peut pas tourner.")
        return 1
    print(f"photographie : {photo} {Image.open(photo).size}")
    # 1. Le détecteur du dépôt trouve-t-il le visage sur la photographie elle-même ?
    seul = thumbnail.find_face(np.asarray(Image.open(photo).convert("RGB")), fullcam=True)
    print(f"1. visage sur la photographie entière : {'TROUVÉ' if seul else 'non trouvé'}"
          + (f" (boîte {tuple(round(v) for v in seul['box'])})" if seul else ""))
    # 2. Dans la webcam d'un direct encodé.
    video = fabriquer(dossier, photo)
    debut, fin, pic = 2.0, 2.0 + FIN - DEBUT, 2.0 + PIC - DEBUT     # temps de la vidéo d'essai
    trouves, mesures = 0, []
    instants = [pic - 1.5 + k * 3.5 / 12 for k in range(13)]
    for t in instants:
        image = ffmpeg.grab_frame(video, t, *TAILLE)
        visage = thumbnail.find_face(image, WEBCAM) if image is not None else None
        trouves += visage is not None
        if visage is not None:
            mesures.append((round(t - pic, 2), round(thumbnail.mouth_open(image, visage), 2),
                            round(visage["box"][2]), round(visage["box"][3])))
    print(f"2. visage dans la webcam ({round(WEBCAM[2] * TAILLE[0])} px de large) : {trouves}/{len(instants)} images")
    print("   (instant − pic, bouche ouverte 0–1, largeur, hauteur du visage) :", mesures)
    # 3. Le moteur réel : choix de l'image, miniatures, première image.
    for expression in (True, False):
        nom = "visage" if expression else "visage-sans-expression"
        choisies = thumbnail.pick_shots(video, pic, debut, fin, cam_box=WEBCAM, count=3, size=TAILLE,
                                        expression=expression)
        print(f"3. {nom} : images choisies " + ", ".join(
            f"t−pic={s.t - pic:+.2f} s {s.parts}" for s in choisies))
        if not expression:
            continue
        entrees = thumbnail.make_variants(video, dossier, nom, peak=pic, start=debut, end=fin, hooks=ACCROCHES,
                                          transcript=PAROLES, cam_box=WEBCAM, shots=choisies)
        for e in entrees:
            print(f"   {e['key']} « {e['text']} » visage={'oui' if e['face'] else 'NON'} côté={e['side'] or '-'}")
            for cle in ("landscape", "vertical"):
                image = Image.open(e[cle])
                image.resize((320, round(320 * image.height / image.width)), Image.LANCZOS).save(
                    Path(e[cle]).with_name(Path(e[cle]).stem + "-petit.jpg"), "JPEG", quality=85)
        for style, shot in zip(thumbnail.STYLES, choisies):     # la mise en page verticale de chaque variante
            _, mise = thumbnail.compose_variant(shot.image, entrees[0]["text"], style, face=shot.face, cam_box=WEBCAM,
                                                action=shot.action, fmt="vertical")
            centre = f"{mise['face_centre']:.1%}" if mise["face_centre"] else "-"
            print(f"   vertical {style.key} : mode « {mise['mode']} », visage {mise['face_width']:.0%} de la largeur, "
                  f"centre à {centre} de la hauteur, lettres de {mise['letter']} px, mot jaune « {mise['accent']} », "
                  f"texte {mise['text']}")
        if entrees:
            print(f"   {planche(entrees, dossier, nom)}")
        texte = thumbnail.thumb_texts(ACCROCHES, PAROLES, count=1)[0]
        image, mise = thumbnail.compose_intro(choisies[0].image, texte, face=choisies[0].face, cam_box=WEBCAM,
                                              action=choisies[0].action)
        image.save(dossier / "visage-premiere-image.jpg", "JPEG", quality=92)
        image.resize((270, 480), Image.LANCZOS).save(dossier / "visage-premiere-image-petit.jpg", "JPEG", quality=85)
        print(f"   première image : mode « {mise['mode']} », corps {mise['font_size']} px, visage {mise['face']}")
    # 4. Source face caméra : la photographie EST l'image (pas de webcam incrustée). Deux cadrages : la
    #    personne à mi-distance (cas courant), puis en très gros plan.
    portrait = Image.open(photo).convert("RGB")
    fond = portrait.resize((1280, 1600), Image.LANCZOS).crop((0, 300, 1280, 1020))
    moyen = fond.filter(ImageFilter.GaussianBlur(18))
    buste = portrait.resize((576, 720), Image.LANCZOS)
    moyen.paste(buste, ((1280 - 576) // 2, 0))
    for nom, cadre in (("plein-cadre", moyen), ("gros-plan", fond)):
        frame = np.asarray(cadre)
        visage = thumbnail.find_face(frame, fullcam=True)
        image, mise = thumbnail.compose_intro(frame, "NON NON NON", face=visage)
        image.save(dossier / f"visage-{nom}.jpg", "JPEG", quality=92)
        print(f"4. face caméra, {nom} : visage {'TROUVÉ' if visage else 'non trouvé'}, mode « {mise['mode']} », "
              f"corps {mise['font_size']} px, visage {mise['face']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
