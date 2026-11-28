"""Essai des miniatures sur une vidéo sans contenu de tiers (à lancer sur la machine de développement).

    python -m scripts.essai_miniatures                      # vidéo de scripts/make_sample.py, 4 cas
    python -m scripts.essai_miniatures --video X.mp4 --pic 57 --debut 45 --fin 62 \
        --accroches "IL M'A TUÉ|NON NON NON" --paroles "Non non non, il m'a tué"

Sans `--video`, le script fabrique `data/essai-miniatures/echantillon.mp4` (mire animée, écran de
mort à 57 s, victoire à 140 s) et joue chaque moment deux fois : tel quel (pas de visage : image du
pic d'action) et avec une webcam DESSINÉE (un personnage tracé au pinceau, dont la bouche s'ouvre
juste après le pic) pour voir le visage recadré, le côté et le choix de l'image. Le personnage
n'est le visage de personne ; si le détecteur ne reconnaît pas ce dessin, sa position connue est
utilisée et le script le dit.

Sorties dans `data/essai-miniatures/` : les six images de chaque cas, leurs réductions à 320 px
(`…-petit.jpg`, pour juger la lisibilité en tout petit) et une planche `planche-<cas>.jpg`.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from voilaclip.media import ffmpeg, thumbnail

SORTIE = Path("data/essai-miniatures")
WEBCAM = [0.02, 0.60, 0.27, 0.38]     # webcam dessinée : en bas à gauche (fractions de l'image)
CAS = [
    {"nom": "mort", "pic": 57.6, "debut": 45.0, "fin": 62.0, "action_x": 0.5,
     "accroches": ["IL M'A TUÉ", "NON NON NON", "C'EST PAS POSSIBLE"],
     "paroles": "Non non non, c'est pas possible, il m'a tué !"},
    {"nom": "victoire", "pic": 141.0, "debut": 128.0, "fin": 146.0, "action_x": 0.5,
     "accroches": ["ON A GAGNÉ", "LET'S GO", "LA VICTOIRE AU BOUT DU SUSPENSE"],
     "paroles": "Let's go, on a gagné, victoire !"},
]


def dessiner_webcam(frame: np.ndarray, ouverture: float) -> tuple[np.ndarray, dict]:
    """Pose une webcam dessinée sur l'image et rend (image, visage connu). `ouverture` : bouche, 0 à 1."""
    img = Image.fromarray(frame).convert("RGB")
    width, height = img.size
    x0, y0 = round(WEBCAM[0] * width), round(WEBCAM[1] * height)
    w, h = round(WEBCAM[2] * width), round(WEBCAM[3] * height)
    cam = Image.new("RGB", (w, h), (34, 40, 64))
    d = ImageDraw.Draw(cam)
    for k in range(h):   # mur : dégradé, une étagère
        d.line([(0, k), (w, k)], fill=(34 + k // 9, 40 + k // 10, 64 + k // 6))
    d.rectangle((w * 0.62, h * 0.18, w * 0.97, h * 0.22), fill=(90, 70, 60))
    d.ellipse((w * 0.14, h * 0.74, w * 0.86, h * 1.45), fill=(196, 48, 72))            # épaules, sweat
    d.rectangle((w * 0.43, h * 0.62, w * 0.57, h * 0.82), fill=(222, 170, 136))       # cou
    hx0, hy0, hx1, hy1 = w * 0.32, h * 0.14, w * 0.68, h * 0.74                        # tête
    d.ellipse((hx0 - 6, hy0 - 12, hx1 + 6, hy0 + (hy1 - hy0) * 0.55), fill=(52, 36, 28))   # cheveux
    d.ellipse((hx0, hy0, hx1, hy1), fill=(236, 188, 154))
    d.pieslice((hx0 - 4, hy0 - 10, hx1 + 4, hy0 + (hy1 - hy0) * 0.62), 180, 360, fill=(52, 36, 28))   # frange
    hw, hh = hx1 - hx0, hy1 - hy0
    yeux_y = hy0 + hh * 0.46
    yeux = []
    for cx in (hx0 + hw * 0.30, hx0 + hw * 0.70):
        r = hw * 0.105 * (1 + 0.25 * ouverture)                                        # yeux plus ouverts à la surprise
        d.ellipse((cx - r * 1.25, yeux_y - r, cx + r * 1.25, yeux_y + r), fill=(250, 250, 250))
        d.ellipse((cx - r * 0.55, yeux_y - r * 0.55, cx + r * 0.55, yeux_y + r * 0.55), fill=(40, 28, 22))
        lift = hh * 0.05 * ouverture
        d.line([(cx - r * 1.5, yeux_y - r * 1.9 - lift), (cx + r * 1.5, yeux_y - r * 2.2 - lift)],
               fill=(52, 36, 28), width=max(3, round(hw * 0.04)))
        yeux.append((x0 + cx, y0 + yeux_y))
    nez = (hx0 + hw * 0.5, hy0 + hh * 0.63)
    d.polygon([(nez[0], nez[1] - hh * 0.12), (nez[0] - hw * 0.06, nez[1]), (nez[0] + hw * 0.06, nez[1])],
              fill=(214, 160, 128))
    by, bw = hy0 + hh * 0.80, hw * 0.21
    bh = hh * (0.025 + 0.13 * ouverture)
    d.ellipse((nez[0] - bw, by - bh, nez[0] + bw, by + bh), fill=(70, 18, 24))         # bouche
    if ouverture > 0.3:
        d.rectangle((nez[0] - bw * 0.6, by - bh, nez[0] + bw * 0.6, by - bh * 0.55), fill=(245, 245, 240))   # dents
    d.arc((hx0 - 14, hy0 - 22, hx1 + 14, hy1 - hh * 0.2), 180, 360, fill=(20, 20, 24), width=9)       # casque
    for cx in (hx0 - 8, hx1 + 8):
        d.rounded_rectangle((cx - 12, yeux_y - 26, cx + 12, yeux_y + 34), radius=8, fill=(20, 20, 24))
    d.rectangle((0, 0, w - 1, h - 1), outline=(255, 255, 255), width=3)
    img.paste(cam, (x0, y0))
    visage = {"box": (x0 + hx0, y0 + hy0, hw, hh),
              "points": [yeux[0], yeux[1], (x0 + nez[0], y0 + nez[1]),
                         (x0 + nez[0] - bw, y0 + by), (x0 + nez[0] + bw, y0 + by)]}
    return np.asarray(img), visage


def planche(entrees: list[dict], dossier: Path, nom: str) -> Path:
    """Une image qui montre tout d'un coup : les 3 paysages, les 3 verticales, et leurs versions minuscules."""
    sheet = Image.new("RGB", (1300, 1110), (24, 24, 28))
    for i, e in enumerate(entrees):
        land, vert = Image.open(e["landscape"]), Image.open(e["vertical"])
        sheet.paste(land.resize((420, 236), Image.LANCZOS), (10 + i * 430, 10))
        sheet.paste(vert.resize((300, 533), Image.LANCZOS), (10 + i * 310, 260))
        sheet.paste(land.resize((160, 90), Image.LANCZOS), (950 + (i % 2) * 170, 270 + (i // 2) * 100))
        sheet.paste(vert.resize((90, 160), Image.LANCZOS), (950 + i * 100, 480))
        sheet.paste(land.resize((320, 180), Image.LANCZOS), (10 + i * 330, 810))
    out = dossier / f"planche-{nom}.jpg"
    sheet.save(out, "JPEG", quality=88)
    return out


def jouer(video: Path, cas: dict, dossier: Path, webcam: bool) -> list[dict]:
    nom = cas["nom"] + ("-webcam" if webcam else "")
    connus: dict[int, dict] = {}
    reconnus = {"oui": 0, "non": 0}

    def grab(src, t, width, height):
        frame = ffmpeg.grab_frame(src, t, width, height)
        if frame is None or not webcam:
            return frame
        ouverture = max(0.0, 1.0 - abs(t - (cas["pic"] + 0.3)) / 0.9)
        frame, visage = dessiner_webcam(frame, ouverture)
        connus[id(frame)] = visage
        return frame

    def detect(frame, cam_box, fullcam):
        if not webcam:
            return None
        trouve = thumbnail.find_face(frame, cam_box, fullcam)
        reconnus["oui" if trouve else "non"] += 1
        return trouve or connus.get(id(frame))

    entrees = thumbnail.make_variants(
        video, dossier, nom, peak=cas["pic"], start=cas["debut"], end=cas["fin"], hooks=cas["accroches"],
        transcript=cas.get("paroles", ""), cam_box=WEBCAM if webcam else None, action_x=cas.get("action_x", 0.5),
        grab=grab, detect=detect)
    print(f"\n== {nom} ==")
    if webcam:
        print(f"   visage dessiné reconnu par le détecteur sur {reconnus['oui']} image(s) sur "
              f"{reconnus['oui'] + reconnus['non']}" + (" ; ailleurs, position connue utilisée" if reconnus["non"] else ""))
    for e in entrees:
        print(f"   {e['key']} t={e['t']:.2f} s (short : {e['t_short']:.2f} s) « {e['text']} » "
              f"visage={'oui' if e['face'] else 'non'} côté={e['side'] or '-'} "
              f"paysage={e['paysage']['mode']} (jeu à {e['t_jeu']:.2f} s)")
        for cle in ("landscape", "vertical"):
            image = Image.open(e[cle])
            petit = image.resize((320, round(320 * image.height / image.width)), Image.LANCZOS)
            petit.save(Path(e[cle]).with_name(Path(e[cle]).stem + "-petit.jpg"), "JPEG", quality=85)
    if entrees:
        print(f"   {planche(entrees, dossier, nom)}")
    return entrees


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video")
    ap.add_argument("--pic", type=float)
    ap.add_argument("--debut", type=float)
    ap.add_argument("--fin", type=float)
    ap.add_argument("--accroches", default="")
    ap.add_argument("--paroles", default="")
    ap.add_argument("--sortie", default=str(SORTIE))
    args = ap.parse_args()
    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    if args.video:
        if args.pic is None:
            ap.error("--pic est obligatoire avec --video")
        cas = [{"nom": "essai", "pic": args.pic, "debut": args.debut if args.debut is not None else args.pic - 12,
                "fin": args.fin if args.fin is not None else args.pic + 5,
                "accroches": [a.strip() for a in args.accroches.split("|") if a.strip()], "paroles": args.paroles}]
        video, modes = Path(args.video), (False,)
    else:
        video, cas, modes = dossier / "echantillon.mp4", CAS, (False, True)
        if not video.exists():
            subprocess.run([sys.executable, "-m", "scripts.make_sample", str(video), "--duree", "150"], check=True)
    for c in cas:
        for webcam in modes:
            jouer(video, c, dossier, webcam)


if __name__ == "__main__":
    main()
