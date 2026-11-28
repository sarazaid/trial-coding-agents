"""Image de partage du site (Open Graph), 1200 × 630, dans le style « RÉGIE ».

    python -m scripts.image_partage            # écrit voilaclip/web/static/img/partage.png
    python -m scripts.image_partage --sortie data/partage.png

Dessinée par calcul (Pillow, polices du site) : aucune image externe, aucun logo de plateforme, aucun texte
à traduire (la marque, « 16:9 », « 9:16 », « LIVE », « SHORTS »), donc une seule image pour les six langues.
Le tirage est fixé : relancer le script redonne le même fichier.
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RACINE = Path(__file__).resolve().parent.parent
POLICES = RACINE / "voilaclip" / "web" / "static" / "fonts"
SORTIE = RACINE / "voilaclip" / "web" / "static" / "img" / "partage.png"
TAILLE = (1200, 630)

# Jetons de voilaclip.css.
FOND, PANNEAU, FILET, FILET_FORT = "#0A0B0D", "#111317", "#24272C", "#4A4E55"
TEXTE, TEXTE2, TEXTE3 = "#F3F1EC", "#B9BCC2", "#8E939B"
AMBRE, ENCRE, DIRECT = "#FFC233", "#17120A", "#FF4438"
SCENE = ("#021417", "#0A3A40", "#0F4F55", "#2A8F8E")


def police(nom: str, taille: int, graisse: int, largeur: int | None = None) -> ImageFont.FreeTypeFont:
    """Police variable du site (woff2), réglée sur ses axes ; repli sur la police par défaut de Pillow."""
    try:
        font = ImageFont.truetype(str(POLICES / nom), taille)
        axes = [axe["name"] for axe in font.get_variation_axes()]
        valeurs = {b"Weight": graisse, b"Width": largeur or 100}
        font.set_variation_by_axes([valeurs.get(axe, 100) for axe in axes])
        return font
    except (OSError, AttributeError):
        return ImageFont.load_default(taille)


def degrade(taille: tuple[int, int], haut: str, bas: str) -> Image.Image:
    """Dégradé vertical."""
    w, h = taille
    a, b = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (haut, bas))
    image = Image.new("RGB", (1, h))
    image.putdata([tuple(round(a[k] + (b[k] - a[k]) * y / max(1, h - 1)) for k in range(3)) for y in range(h)])
    return image.resize((w, h))


def ondes(d: ImageDraw.ImageDraw, x0: int, x1: int, milieu: int, haut: int, chauds: list[tuple[int, int]],
          fin: int, tirage: random.Random) -> None:
    """Forme d'onde en barres : ambre sur les moments forts, éteinte après la tête de lecture."""
    x = x0
    while x < x1:
        fort = any(a <= x <= b for a, b in chauds)
        amplitude = tirage.uniform(.55, 1) if fort else tirage.uniform(.08, .42)
        demi = max(2, round(haut * amplitude / 2))
        couleur = AMBRE if fort else ("#2C3036" if x > fin else "#565C66")
        d.rectangle((x, milieu - demi, x + 3, milieu + demi), fill=couleur)
        x += 7


def short(image: Image.Image, d: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, numero: int,
          mono: ImageFont.FreeTypeFont) -> None:
    """Un short 9:16 : scène dessinée, bandeau de sous-titre, barre de lecture, numéro."""
    scene = degrade((w, h), SCENE[0], SCENE[2])
    masque = Image.new("L", (w, h), 0)
    ImageDraw.Draw(masque).rounded_rectangle((0, 0, w - 1, h - 1), radius=8, fill=255)
    image.paste(scene, (x, y), masque)
    d.ellipse((x + w * .2, y + h * .3, x + w * .8, y + h * .3 + w * .6), fill=SCENE[3])   # halo de la scène
    d.rectangle((x, y + round(h * .46), x + w, y + round(h * .46) + 2), fill=FOND)        # webcam / jeu
    d.rounded_rectangle((x + 14, y + round(h * .74), x + w - 14, y + round(h * .74) + 20), radius=4, fill=AMBRE)
    d.rectangle((x + 26, y + round(h * .74) + 30, x + w - 26, y + round(h * .74) + 38), fill=TEXTE)
    d.rectangle((x + 10, y + h - 14, x + w - 10, y + h - 11), fill=FILET_FORT)
    d.rectangle((x + 10, y + h - 14, x + 10 + round((w - 20) * (.35 + .2 * numero)), y + h - 11), fill=AMBRE)
    d.rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=8, outline=FILET_FORT, width=2)
    d.rounded_rectangle((x + 10, y + 10, x + 36, y + 34), radius=4, fill=ENCRE)
    d.text((x + 23, y + 22), str(numero), font=mono, fill=AMBRE, anchor="mm")


def dessiner() -> Image.Image:
    tirage = random.Random(20261114)
    image = Image.new("RGB", TAILLE, FOND)
    d = ImageDraw.Draw(image)
    titre = police("archivo-latin.woff2", 132, 740, 70)
    marque = police("archivo-latin.woff2", 46, 740, 76)
    mono = police("chivo-mono-latin.woff2", 20, 500)
    petit = police("chivo-mono-latin.woff2", 16, 500)

    # Grille fine de la régie.
    for x in range(0, TAILLE[0], 48):
        d.line((x, 0, x, TAILLE[1]), fill="#101216")
    for y in range(0, TAILLE[1], 48):
        d.line((0, y, TAILLE[0], y), fill="#101216")

    # Marque : le cadre 16:9 et son recadrage 9:16 ambre.
    d.rounded_rectangle((72, 70, 126, 102), radius=5, outline=TEXTE, width=4)
    d.rounded_rectangle((105, 61, 133, 111), radius=5, fill=AMBRE)
    d.text((150, 86), "VoilaClip", font=marque, fill=TEXTE, anchor="lm")

    # Le propos, sans mot à traduire : une image 16:9 devient des images 9:16.
    d.text((72, 250), "16:9", font=titre, fill=TEXTE2, anchor="ls")
    d.line((330, 206, 420, 206), fill=AMBRE, width=8)
    d.polygon(((420, 186), (456, 206), (420, 226)), fill=AMBRE)
    d.text((72, 376), "9:16", font=titre, fill=AMBRE, anchor="ls")
    d.ellipse((74, 414, 88, 428), fill=DIRECT)
    d.text((100, 421), "LIVE", font=mono, fill=TEXTE, anchor="lm")
    fleche = 100 + round(d.textlength("LIVE", font=mono)) + 16   # flèche dessinée : le glyphe manque à la police
    d.line((fleche, 421, fleche + 30, 421), fill=AMBRE, width=3)
    d.polygon(((fleche + 30, 414), (fleche + 42, 421), (fleche + 30, 428)), fill=AMBRE)
    d.text((fleche + 58, 421), "SHORTS", font=mono, fill=TEXTE, anchor="lm")

    # Trois shorts verticaux.
    for numero, x in enumerate((560, 770, 980), start=1):
        short(image, d, x, 70, 170, 302, numero, petit)

    # La frise du live : trois moments forts, la tête de lecture.
    d.rectangle((0, 470, TAILLE[0], TAILLE[1]), fill=PANNEAU)
    d.line((0, 470, TAILLE[0], 470), fill=FILET)
    for n, x in enumerate(range(72, TAILLE[0], 141)):
        d.line((x, 484, x, 494), fill=FILET_FORT)
        d.text((x + 8, 490), f"{n * 15 // 60:02d}:{n * 15 % 60:02d}", font=petit, fill=TEXTE3, anchor="lm")
    chauds = [(250, 330), (560, 650), (880, 960)]
    ondes(d, 72, 1128, 556, 84, chauds, 1010, tirage)
    for numero, (a, b) in enumerate(chauds, start=1):
        d.rectangle((a - 6, 504, b + 6, 608), outline=AMBRE, width=2)
        d.rectangle((a - 6, 504, a + 18, 524), fill=AMBRE)
        d.text((a + 6, 514), str(numero), font=petit, fill=ENCRE, anchor="mm")
    d.rectangle((1010, 498, 1012, 614), fill=DIRECT)
    return image


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fabrique l'image de partage du site (1200 × 630).")
    ap.add_argument("--sortie", type=Path, default=SORTIE)
    args = ap.parse_args(argv)
    args.sortie.parent.mkdir(parents=True, exist_ok=True)
    dessiner().save(args.sortie, optimize=True)
    print(f"{args.sortie} : {TAILLE[0]} × {TAILLE[1]}, {args.sortie.stat().st_size} octets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
