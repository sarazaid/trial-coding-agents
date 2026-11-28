"""Planche de contrôle des miniatures PAYSAGE 1280×720 (à lancer sur la machine de développement).

    python -m scripts.planche_paysage                 # → data/essai-miniatures/paysage/

La matière est celle des essais du dépôt, sans rien d'un tiers : la vidéo de `scripts/make_sample.py`
(mire animée, écran de mort à 57 s, victoire à 140 s) et la webcam DESSINÉE de
`scripts/essai_miniatures.py` (un personnage tracé au pinceau, qui n'est le visage de personne ; si le
détecteur ne le reconnaît pas, sa position connue est utilisée). Les cas couvrent : avec et sans visage,
webcam en bas à gauche ou petite en haut à droite, source face caméra (aussi en très gros plan, et
verticale), mots courts et longs, jeu sombre et jeu clair.

Sorties :
- `<cas>-<A|B|C>.jpg` : chaque miniature à sa taille réelle (1280×720) ;
- `planche-<n>.jpg` : les trois variantes de chaque cas côte à côte, à demi-taille ;
- `vignettes.jpg` : toutes les miniatures à 168×94 (la taille d'une liste YouTube), au pixel près, sur fond
  clair puis sombre, avec une pastille de durée dessinée dans le coin bas droit ;
- `zones.jpg` : la première variante de chaque cas avec ses zones tracées (visage, mots, coin de la durée).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from scripts import essai_miniatures
from voilaclip.media import ffmpeg, thumbnail

SORTIE = Path("data/essai-miniatures/paysage")
BAS_GAUCHE = [0.02, 0.60, 0.27, 0.38]
HAUT_DROITE = [0.77, 0.03, 0.21, 0.27]       # une petite webcam
PLEIN_CADRE = [0.0, 0.0, 1.0, 1.0]            # source face caméra : l'image est le visage
MORT = {"pic": 57.6, "debut": 45.0, "fin": 62.0}
VICTOIRE = {"pic": 141.0, "debut": 128.0, "fin": 146.0}
PARTIE = {"pic": 21.0, "debut": 12.0, "fin": 26.0}      # la mire en couleurs, sans écran de fin
CAS = [
    {"nom": "mort-webcam", **MORT, "webcam": BAS_GAUCHE,
     "accroches": ["IL M'A TUÉ", "NON NON NON", "C'EST PAS POSSIBLE"],
     "paroles": "Non non non, c'est pas possible, il m'a tué !"},
    {"nom": "victoire-petite-webcam", **VICTOIRE, "webcam": HAUT_DROITE,
     "accroches": ["ON A GAGNÉ", "LET'S GO", "LA VICTOIRE AU BOUT DU SUSPENSE"],
     "paroles": "Let's go, on a gagné, victoire !"},
    {"nom": "mots-courts-webcam", **PARTIE, "webcam": BAS_GAUCHE,
     "accroches": ["NON", "QUOI ?", "ALLEZ"], "paroles": "Non ! Quoi ? Allez, allez."},
    {"nom": "mots-longs-webcam", **PARTIE, "webcam": BAS_GAUCHE,
     "accroches": ["J'AI CONSTRUIT L'ESCALIER", "PRÉDIT DEPUIS LE DÉBUT", "ANTICONSTITUTIONNELLEMENT INTERMINABLE"],
     "paroles": "J'ai construit l'escalier à l'envers, le chat avait tout prédit depuis le début, "
                "anticonstitutionnellement interminable."},
    {"nom": "sombre-webcam", **MORT, "webcam": BAS_GAUCHE, "gamma": 2.6,
     "accroches": ["JUSTE DERRIÈRE MOI", "J'AI RIEN VU", "DANS LE NOIR"],
     "paroles": "Il était juste derrière moi, j'ai rien vu dans le noir."},
    {"nom": "clair-webcam", **PARTIE, "webcam": HAUT_DROITE, "gamma": 0.45,
     "accroches": ["TOP 1", "ON L'A FAIT", "REGARDE ÇA"], "paroles": "Top 1, on l'a fait, regarde ça !"},
    {"nom": "mort-sans-visage", **MORT, "webcam": None,
     "accroches": ["IL M'A TUÉ", "NON NON NON", "C'EST PAS POSSIBLE"],
     "paroles": "Non non non, c'est pas possible, il m'a tué !"},
    {"nom": "victoire-sans-visage", **VICTOIRE, "webcam": None,
     "accroches": ["ON A GAGNÉ", "LET'S GO", "LA VICTOIRE AU BOUT DU SUSPENSE"],
     "paroles": "Let's go, on a gagné, victoire !"},
    {"nom": "sombre-sans-visage", **PARTIE, "webcam": None, "gamma": 2.6,
     "accroches": ["JUSTE DERRIÈRE MOI", "NON", "ANTICONSTITUTIONNELLEMENT INTERMINABLE"],
     "paroles": "Il était juste derrière moi, non, anticonstitutionnellement interminable."},
    {"nom": "face-camera", **PARTIE, "webcam": PLEIN_CADRE, "fullcam": True,
     "accroches": ["MORT DE RIRE LÀ", "C'EST QUI CE MEC ?", "NON NON NON"],
     "paroles": "Je suis mort de rire là. C'est qui ce mec ? Non non non."},
    # Une grande webcam (42 % de l'image) : dans la variante C elle reste à sa place, les mots ne la couvrent pas.
    {"nom": "grande-webcam", **MORT, "webcam": [0.56, 0.03, 0.42, 0.42],
     "accroches": ["IL M'A TUÉ", "NON NON NON", "J'AI CONSTRUIT L'ESCALIER"],
     "paroles": "Non non non, il m'a tué, j'ai construit l'escalier."},
    # Face caméra en très gros plan (le visage : 86 % de la hauteur de la source, le cadre reste rempli) et source
    # verticale 720×1280 (le visage : 65 % de sa largeur) : remplir la largeur du cadre y couperait la tête.
    {"nom": "face-camera-gros-plan", **PARTIE, "webcam": PLEIN_CADRE, "fullcam": True, "gros_plan": 0.86,
     "accroches": ["MORT DE RIRE LÀ", "C'EST QUI CE MEC ?", "NON NON NON"],
     "paroles": "Je suis mort de rire là. C'est qui ce mec ? Non non non."},
    {"nom": "face-camera-verticale", **PARTIE, "webcam": [-0.4, 0.2, 1.8, 0.57], "fullcam": True, "vertical": True,
     "accroches": ["ON L'A FAIT", "NON", "J'AI CONSTRUIT L'ESCALIER"],
     "paroles": "On l'a fait ! Non... j'ai construit l'escalier."},
]


def ton(frame: np.ndarray, gamma: float) -> np.ndarray:
    """Un jeu plus sombre (gamma > 1) ou plus clair (gamma < 1) : la même image, sa lumière changée."""
    return (255.0 * (frame.astype(np.float32) / 255.0) ** gamma).astype(np.uint8)


def deplacer(visage: dict, k: float, dx: float, dy: float) -> dict:
    """Le visage connu, après un agrandissement `k` puis un décalage."""
    x, y, w, h = visage["box"]
    return {"box": (x * k + dx, y * k + dy, w * k, h * k), "points": [(px * k + dx, py * k + dy) for px, py in visage["points"]]}


def gros_plan(frame: np.ndarray, visage: dict, part: float) -> tuple[np.ndarray, dict]:
    """La même image recadrée sur le visage, qui prend `part` de sa hauteur."""
    height, width = frame.shape[:2]
    x, y, w, h = visage["box"]
    ch = h / part
    cw = ch * width / height
    x0 = min(max(0.0, x + w / 2 - cw / 2), width - cw)
    y0 = min(max(0.0, y + h / 2 - ch / 2), height - ch)
    image = Image.fromarray(frame).resize((width, height), Image.LANCZOS, box=(x0, y0, x0 + cw, y0 + ch))
    return np.asarray(image), deplacer(visage, width / cw, -x0 * width / cw, -y0 * height / ch)


def source_verticale(webcam: list[float], ouverture: float) -> tuple[np.ndarray, dict]:
    """Une source face caméra VERTICALE (720×1280) : le personnage dessiné, le mur au-dessus, le pull en dessous."""
    width, height = 720, 1280
    fond = np.zeros((height, width, 3), np.uint8)
    y0, y1 = round(webcam[1] * height), round(webcam[1] * height) + round(webcam[3] * height)
    fond[:y0], fond[y0:] = (34, 40, 64), (196, 48, 72)
    essai_miniatures.WEBCAM = webcam
    image, visage = essai_miniatures.dessiner_webcam(fond, ouverture)
    image = image.copy()
    image[y0:y0 + 3], image[y1 - 3:y1] = image[y0 + 3], image[y1 - 4]      # sans le liseré de la webcam dessinée
    return image, visage


def pastille(image: Image.Image, texte: str = "0:42") -> Image.Image:
    """La pastille de durée de YouTube, dessinée à l'échelle d'une vignette de 168 px de large."""
    out = image.convert("RGB").copy()
    k = out.width / 168
    w, h, m = round((7 + 6 * len(texte)) * k), round(15 * k), round(4 * k)
    calque = Image.new("RGBA", out.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(calque)
    d.rounded_rectangle((out.width - m - w, out.height - m - h, out.width - m, out.height - m), radius=max(2, round(3 * k)),
                        fill=(0, 0, 0, 205))
    d.text((out.width - m - w / 2, out.height - m - h / 2), texte, fill=(255, 255, 255, 255), anchor="mm",
           font=thumbnail._font(max(8, round(11 * k))))
    return Image.alpha_composite(out.convert("RGBA"), calque).convert("RGB")


def jouer(video: Path, cas: dict, dossier: Path) -> list[dict]:
    """Les trois variantes d'un cas, par le vrai moteur (`make_variants`). Rend ses entrées, chemins compris."""
    webcam, gamma = cas.get("webcam"), cas.get("gamma")
    fullcam = bool(cas.get("fullcam"))
    connus: dict[int, dict] = {}
    reconnus = {"oui": 0, "non": 0}

    def grab(src, t, width, height):
        frame = ffmpeg.grab_frame(src, t, width, height)
        if frame is None:
            return None
        if gamma:
            frame = ton(frame, gamma)
        if webcam:
            essai_miniatures.WEBCAM = webcam
            ouverture = max(0.0, 1.0 - abs(t - (cas["pic"] + 0.3)) / 0.9)
            if cas.get("vertical"):
                frame, visage = source_verticale(webcam, ouverture)
            else:
                frame, visage = essai_miniatures.dessiner_webcam(frame, ouverture)
            if cas.get("gros_plan"):
                frame, visage = gros_plan(frame, visage, cas["gros_plan"])
            if gamma and gamma > 1 and not fullcam:      # pièce sombre : la webcam aussi
                x0, y0 = round(webcam[0] * width), round(webcam[1] * height)
                x1, y1 = x0 + round(webcam[2] * width), y0 + round(webcam[3] * height)
                frame = frame.copy()
                frame[y0:y1, x0:x1] = ton(frame[y0:y1, x0:x1], 1.9)
            connus[id(frame)] = visage
        return frame

    def detect(frame, cam_box, fullcam_):
        if not webcam:
            return None
        trouve = thumbnail.find_face(frame, cam_box, fullcam_)
        reconnus["oui" if trouve else "non"] += 1
        return trouve or connus.get(id(frame))

    entrees = thumbnail.make_variants(
        video, dossier, cas["nom"], peak=cas["pic"], start=cas["debut"], end=cas["fin"], hooks=cas["accroches"],
        transcript=cas.get("paroles", ""), cam_box=None if (fullcam or not webcam) else webcam, fullcam=fullcam,
        grab=grab, detect=detect)
    print(f"\n== {cas['nom']} ==")
    if webcam:
        print(f"   visage dessiné reconnu par le détecteur sur {reconnus['oui']} image(s) sur "
              f"{reconnus['oui'] + reconnus['non']}" + (" ; ailleurs, position connue utilisée" if reconnus["non"] else ""))
    for e in entrees:
        final = dossier / f"{cas['nom']}-{e['key']}.jpg"
        Path(e["landscape"]).replace(final)
        Path(e["vertical"]).unlink(missing_ok=True)
        e["landscape"] = str(final)
        m = e["paysage"]
        luma = float(np.asarray(Image.open(final).convert("L"), dtype=np.float32).mean())
        print(f"   {e['key']} « {e['text']} » mode={m['mode']} visage={m['face_h'] or '-'} yeux={m['yeux'] or '-'} "
              f"lettre={m['lettre']} ({round(m['lettre'] * 94, 1)} px en 168×94) côté={e['side'] or '-'} "
              f"t={e['t']:.2f} jeu={e['t_jeu']:.2f} luminance={luma:.0f}")
    return entrees


def planches(tout: list[tuple[dict, list[dict]]], dossier: Path) -> None:
    """Demi-taille par cas, puis les vignettes au pixel près, puis les zones."""
    for n in range(0, len(tout), 3):
        lot = tout[n:n + 3]
        sheet = Image.new("RGB", (3 * 640 + 40, len(lot) * 374 + 10), (24, 24, 28))
        for r, (_, entrees) in enumerate(lot):
            for c, e in enumerate(entrees):
                sheet.paste(Image.open(e["landscape"]).resize((640, 360), Image.LANCZOS), (10 + c * 650, 10 + r * 374))
        sheet.save(dossier / f"planche-{n // 3 + 1}.jpg", "JPEG", quality=88)
    # Vignettes 168×94 : une ligne par cas ; à gauche sur fond clair, à droite sur fond sombre, durée posée.
    rows = len(tout)
    sheet = Image.new("RGB", (2 * (3 * 180 + 20), rows * 106 + 12), (255, 255, 255))
    ImageDraw.Draw(sheet).rectangle((3 * 180 + 20, 0, sheet.width, sheet.height), fill=(15, 15, 15))
    for r, (_, entrees) in enumerate(tout):
        for c, e in enumerate(entrees):
            petit = pastille(Image.open(e["landscape"]).resize((168, 94), Image.LANCZOS))
            sheet.paste(petit, (10 + c * 180, 10 + r * 106))
            sheet.paste(petit, (3 * 180 + 30 + c * 180, 10 + r * 106))
    sheet.save(dossier / "vignettes.jpg", "JPEG", quality=95)


def zones(tout: list[tuple[dict, list[dict]]], dossier: Path) -> None:
    """La variante A de quatre cas, repères tracés : tiers de l'image, marge sûre (blanc), coin de la durée (rouge)."""
    choisis = [t for t in tout if t[0]["nom"] in ("mort-webcam", "mots-longs-webcam", "sombre-sans-visage", "face-camera")]
    sheet = Image.new("RGB", (2 * 650 + 10, ((len(choisis) + 1) // 2) * 374 + 10), (24, 24, 28))
    stamp = thumbnail.stamp_rect()
    safe = thumbnail.safe_rect("landscape")
    for k, (cas, entrees) in enumerate(choisis):
        image = Image.open(entrees[0]["landscape"]).convert("RGB")
        d = ImageDraw.Draw(image)
        d.rectangle(stamp, outline=(255, 59, 48), width=6)
        d.rectangle(safe, outline=(255, 255, 255), width=2)
        for x in (1280 // 3, 2 * 1280 // 3):
            d.line([(x, 0), (x, 720)], fill=(255, 255, 255), width=1)
        for y in (240, 480):
            d.line([(0, y), (1280, y)], fill=(255, 255, 255), width=1)
        sheet.paste(pastille(image).resize((640, 360), Image.LANCZOS), (10 + (k % 2) * 650, 10 + (k // 2) * 374))
    sheet.save(dossier / "zones.jpg", "JPEG", quality=88)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie", default=str(SORTIE))
    ap.add_argument("--cas", default="", help="noms de cas séparés par des virgules (défaut : tous)")
    args = ap.parse_args()
    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    video = dossier.parent / "echantillon.mp4"
    if not video.exists():
        subprocess.run([sys.executable, "-m", "scripts.make_sample", str(video), "--duree", "150"], check=True)
    voulus = {n.strip() for n in args.cas.split(",") if n.strip()}
    tout = [(cas, jouer(video, cas, dossier)) for cas in CAS if not voulus or cas["nom"] in voulus]
    planches(tout, dossier)
    zones(tout, dossier)
    print(f"\nplanches : {dossier}")


if __name__ == "__main__":
    main()
