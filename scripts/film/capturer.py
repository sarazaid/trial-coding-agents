"""Fabrication du film d'animation VoilaClip : capture image par image de scripts/film/scene.html, puis encodage.

La scène ne porte aucune horloge : ses animations (Web Animations) sont mises en pause, puis `currentTime` de
chacune est fixé à l'instant de l'image voulue et la page est photographiée — 30 images par seconde, toujours
les mêmes d'un lancement à l'autre.

    vc py -m scripts.film.capturer                               # tout : 16:9 et 9:16, en français et en anglais
    vc py -m scripts.film.capturer --formats 16x9 --langues fr   # un seul rendu
    vc py -m scripts.film.capturer --planche 12                  # planches de contrôle tirées de la scène (rapide)
    vc py -m scripts.film.capturer --planche 0 --instants 7.4,10.56
    vc py -m scripts.film.capturer --controle                    # planches tirées des MP4 livrés, raccord de la boucle

Sorties : voilaclip/web/static/film/voilaclip-<format>-<langue>.mp4 (H.264), .webm (VP9, 16:9 seulement) et .jpg
(l'affiche). Images intermédiaires et planches : .cache/film/ (hors dépôt). Il faut Chromium (Playwright) et
ffmpeg : ceux de la machine de développement. ffmpeg est toujours lancé sans passer par un shell.

Textes : scripts/film/textes.js. Déroulé (tous les instants) : scripts/film/scene.js. Mode d'emploi : docs/DESIGN.md.
"""
from __future__ import annotations

import argparse
import functools
import json
import shutil
import struct
import subprocess
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
SCENE = "scripts/film/scene.html"
SORTIE = RACINE / "voilaclip" / "web" / "static" / "film"
CACHE = RACINE / ".cache" / "film"
IPS = 30
DUREE_MIN, DUREE_MAX = 18.0, 24.0
# La musique du film : un instrumental original de la durée du film (voir scripts/film/MUSIQUE.md). La page lit
# le film muet ; le son ne part que sur le bouton. Place gardée pour la piste dans le poids de chaque fichier.
MUSIQUE = RACINE / "scripts" / "film" / "musique.flac"
RESERVE_SON = {"mp4": 300_000, "webm": 200_000}   # AAC 96 kbit/s, Opus 64 kbit/s


@dataclass(frozen=True)
class Format:
    largeur: int          # fenêtre de la scène, en pixels CSS
    hauteur: int
    echelle: int          # pixels de l'image par pixel CSS
    plafond_mp4: int      # octets
    plafond_webm: int     # 0 = pas de WebM pour ce format
    plafond_affiche: int
    crf_mp4: int          # qualité visée tant que le plafond tient ; au-delà, deux passes au débit du plafond
    crf_webm: int

    @property
    def taille(self) -> tuple[int, int]:
        return self.largeur * self.echelle, self.hauteur * self.echelle


# 16:9 : la vidéo du site (poids compté). 9:16 : le fichier à publier sur les réseaux (qualité d'abord).
FORMATS = {
    "16x9": Format(1280, 720, 1, plafond_mp4=1_800_000, plafond_webm=1_500_000, plafond_affiche=200_000,
                   crf_mp4=20, crf_webm=31),
    "9x16": Format(540, 960, 2, plafond_mp4=6_000_000, plafond_webm=0, plafond_affiche=450_000,
                   crf_mp4=19, crf_webm=0),
}
LANGUES = ("fr", "en")


def nom(fmt: str, langue: str, extension: str) -> Path:
    return SORTIE / f"voilaclip-{fmt}-{langue}.{extension}"


def ffmpeg(*arguments: str | Path, outil: str = "ffmpeg") -> subprocess.CompletedProcess:
    """Lance ffmpeg (ou ffprobe) avec une LISTE d'arguments : jamais de shell."""
    binaire = shutil.which(outil)
    if not binaire:
        raise SystemExit(f"{outil} introuvable : ce script tourne sur la machine de développement")
    commande = [binaire, "-hide_banner", *(str(a) for a in arguments)]
    fait = subprocess.run(commande, capture_output=True, text=True, check=False)
    if fait.returncode:
        raise SystemExit(f"{outil} a échoué ({fait.returncode}) : {' '.join(commande)}\n{fait.stderr[-2000:]}")
    return fait


class _Muet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:   # pas de journal des requêtes
        pass


@contextmanager
def serveur():
    """Sert le dépôt sur une adresse locale : la scène charge son CSS, ses textes et les polices du site."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Muet, directory=str(RACINE)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------------------------------------------------------------- la scène

class Scene:
    """La scène ouverte dans Chromium, toutes animations en pause : `image(t)` rend l'image de l'instant t."""

    def __init__(self, navigateur, base: str, fmt: str, langue: str):
        f = FORMATS[fmt]
        self.format = f
        self.contexte = navigateur.new_context(viewport={"width": f.largeur, "height": f.hauteur},
                                               device_scale_factor=f.echelle)
        self.page = self.contexte.new_page()
        erreurs: list[str] = []
        self.page.on("pageerror", lambda e: erreurs.append(str(e)))
        self.page.on("console", lambda m: erreurs.append(m.text) if m.type == "error" else None)
        self.page.on("requestfailed", lambda r: erreurs.append(f"requête échouée : {r.url}"))
        self.page.goto(f"{base}/{SCENE}?format={fmt}&lang={langue}")
        self.page.wait_for_function("window.FILM && (window.FILM.pret || window.FILM.erreur)", timeout=30_000)
        etat = self.page.evaluate("window.FILM")
        if etat["erreur"] or erreurs:
            raise SystemExit(f"la scène {fmt}/{langue} ne s'est pas construite : {etat['erreur'] or erreurs}")
        if etat["langue"] != langue:
            raise SystemExit(f"langue « {langue} » absente de scripts/film/textes.js")
        self.duree = float(etat["duree"])
        self.affiche = float(etat["affiche"])
        if not DUREE_MIN <= self.duree <= DUREE_MAX:
            raise SystemExit(f"durée du film hors de {DUREE_MIN}-{DUREE_MAX} s : {self.duree}")
        # Tout est mis en pause : à partir d'ici, seul ce script fait avancer le film.
        self.animations = self.page.evaluate(
            "() => { const a = document.getAnimations(); for (const x of a) x.pause(); return a.length; }")
        if self.animations < 50:
            raise SystemExit(f"{self.animations} animation(s) seulement : la scène est incomplète")

    def image(self, t: float) -> bytes:
        """PNG de l'instant t (secondes) : `currentTime` de chaque animation, un rendu, une photo."""
        self.page.evaluate(
            "t => { for (const a of document.getAnimations()) a.currentTime = t;"
            " return new Promise(r => requestAnimationFrame(() => r())); }", t * 1000)
        png = self.page.screenshot(type="png", animations="allow", caret="initial", scale="device")
        largeur, hauteur = struct.unpack(">II", png[16:24])
        if (largeur, hauteur) != self.format.taille:
            raise SystemExit(f"image de {largeur}×{hauteur} au lieu de {self.format.taille}")
        return png

    def fermer(self) -> None:
        self.contexte.close()


def dossier_vide(chemin: Path) -> Path:
    shutil.rmtree(chemin, ignore_errors=True)
    chemin.mkdir(parents=True)
    return chemin


# ---------------------------------------------------------------- encodage

def _entree(images: Path) -> list[str]:
    return ["-loglevel", "error", "-y", "-framerate", str(IPS), "-i", str(images / "%05d.png")]


_SANS_METADONNEES = ["-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-an"]
_BT709 = ["-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format=yuv420p",
          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
_X264 = ["-c:v", "libx264", "-preset", "veryslow", "-tune", "animation", "-profile:v", "high", *_BT709]
_VP9 = ["-c:v", "libvpx-vp9", "-row-mt", "1", "-threads", "4", "-deadline", "good", "-g", str(IPS * 8),
        "-auto-alt-ref", "1", "-lag-in-frames", "25", *_BT709]


def _deux_passes(images: Path, sortie: Path, codec: list[str], reglage: list[str], fin: list[str]) -> None:
    journal = str(CACHE / f"passe-{sortie.name}")
    rapide = ["-cpu-used", "4"] if "libvpx-vp9" in codec else []
    lent = ["-cpu-used", "1"] if "libvpx-vp9" in codec else []
    ffmpeg(*_entree(images), *codec, *reglage, *rapide, "-pass", "1", "-passlogfile", journal, "-an", "-f", "null", "-")
    ffmpeg(*_entree(images), *codec, *reglage, *lent, "-pass", "2", "-passlogfile", journal, *fin, sortie)


def encoder(images: Path, sortie: Path, crf: int, plafond: int, duree: float) -> str:
    """Encode à qualité constante ; si le fichier dépasse son plafond, recommence en deux passes au débit du
    plafond. C'est le débit qui s'ajuste : l'image garde sa taille, les textes leur netteté. Renvoie le réglage."""
    webm = sortie.suffix == ".webm"
    codec = _VP9 if webm else _X264
    # MP4 : index en tête, et sans le message où x264 inscrit sa version et ses réglages (SEI)
    fin = _SANS_METADONNEES if webm else ["-movflags", "+faststart", "-bsf:v", "filter_units=remove_types=6", *_SANS_METADONNEES]
    if webm:
        _deux_passes(images, sortie, codec, ["-crf", str(crf), "-b:v", "0"], fin)
    else:
        ffmpeg(*_entree(images), *codec, "-crf", str(crf), *fin, sortie)
    if sortie.stat().st_size <= plafond:
        return f"crf {crf}"
    debit = int(plafond * 0.95 * 8 / duree)
    _deux_passes(images, sortie, codec, ["-b:v", str(debit)] + (["-maxrate", str(debit * 2), "-bufsize", str(debit * 4)] if not webm else []), fin)
    if sortie.stat().st_size > plafond:
        raise SystemExit(f"{sortie.name} pèse {sortie.stat().st_size} octets, plafond {plafond}")
    return f"deux passes à {debit // 1000} kbit/s (crf {crf} dépassait le plafond)"


def sonoriser(video: Path) -> None:
    """Pose la musique sous le film, sans réencoder l'image (remplace la piste de son s'il y en a une)."""
    if not MUSIQUE.is_file():
        return
    webm = video.suffix == ".webm"
    muet = video.with_name("sans-son-" + video.name)
    video.replace(muet)
    son = ["-c:a", "libopus", "-b:a", "64k"] if webm else ["-c:a", "aac", "-b:a", "96k"]
    fin = [] if webm else ["-movflags", "+faststart"]
    ffmpeg("-loglevel", "error", "-y", "-i", muet, "-i", MUSIQUE, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", *son,
           "-shortest", "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact", *fin, video)
    muet.unlink()


def _reserve(extension: str) -> int:
    return RESERVE_SON[extension] if MUSIQUE.is_file() else 0


def fabriquer(navigateur, base: str, fmt: str, langue: str) -> None:
    f = FORMATS[fmt]
    scene = Scene(navigateur, base, fmt, langue)
    images = dossier_vide(CACHE / f"{fmt}-{langue}")
    total = round(scene.duree * IPS)
    for n in range(total):
        (images / f"{n:05d}.png").write_bytes(scene.image(n / IPS))
    scene.fermer()
    print(f"{fmt} {langue} : {total} images de {f.taille[0]}×{f.taille[1]} ({scene.animations} animations pilotées)", flush=True)

    SORTIE.mkdir(parents=True, exist_ok=True)
    mp4 = nom(fmt, langue, "mp4")
    print(f"  {mp4.name} : {encoder(images, mp4, f.crf_mp4, f.plafond_mp4 - _reserve('mp4'), scene.duree)}", flush=True)
    sonoriser(mp4)
    if f.plafond_webm:
        webm = nom(fmt, langue, "webm")
        print(f"  {webm.name} : {encoder(images, webm, f.crf_webm, f.plafond_webm - _reserve('webm'), scene.duree)}", flush=True)
        sonoriser(webm)
    affiche = nom(fmt, langue, "jpg")
    ffmpeg("-loglevel", "error", "-y", "-i", images / f"{round(scene.affiche * IPS):05d}.png", "-frames:v", "1", "-update", "1",
           "-pix_fmt", "yuvj420p", "-q:v", "3", "-map_metadata", "-1", "-fflags", "+bitexact", affiche)
    if affiche.stat().st_size > f.plafond_affiche:
        raise SystemExit(f"{affiche.name} pèse {affiche.stat().st_size} octets, plafond {f.plafond_affiche}")


# ---------------------------------------------------------------- contrôles

def _mosaique(fmt: str) -> tuple[int, int, int]:
    """Colonnes, lignes et largeur d'une vignette d'une planche (lisible avec l'outil de lecture d'images)."""
    return (2, 2, 960) if fmt == "16x9" else (4, 1, 480)


def planche_scene(navigateur, base: str, fmt: str, langue: str, nombre: int, instants: list[float]) -> None:
    """Planches tirées directement de la scène, sans encodage : pour régler le rythme et la mise en page."""
    scene = Scene(navigateur, base, fmt, langue)
    instants = sorted([*instants, *((i + 0.5) * scene.duree / nombre for i in range(nombre))])
    images = dossier_vide(CACHE / f"planche-{fmt}-{langue}")
    for n, t in enumerate(instants):
        (images / f"{n:02d}.png").write_bytes(scene.image(t))
    scene.fermer()
    colonnes, lignes, largeur = _mosaique(fmt)
    (CACHE / "planches").mkdir(parents=True, exist_ok=True)
    for ancienne in (CACHE / "planches").glob(f"scene-{fmt}-{langue}-*.jpg"):
        ancienne.unlink()
    ffmpeg("-loglevel", "error", "-y", "-framerate", "1", "-i", images / "%02d.png", "-vf",
           f"scale={largeur}:-2:flags=lanczos,tile={colonnes}x{lignes}:padding=6:margin=6:color=0x666666",
           "-q:v", "3", CACHE / "planches" / f"scene-{fmt}-{langue}-%d.jpg")
    print(f"planche scene-{fmt}-{langue} : " + " ".join(f"{t:.2f}" for t in instants), flush=True)


def controler(fmt: str, langue: str, nombre: int = 12) -> None:
    """Ce qui est LIVRÉ : fiche de chaque fichier, planches tirées du MP4, raccord de la boucle."""
    planches = CACHE / "planches"
    planches.mkdir(parents=True, exist_ok=True)
    for extension in ("mp4", "webm", "jpg"):
        fichier = nom(fmt, langue, extension)
        if not fichier.exists():
            continue
        fiche = json.loads(ffmpeg("-v", "error", "-count_frames", "-show_entries",
                                  "format=duration,size:format_tags:stream=codec_name,width,height,pix_fmt,nb_read_frames,r_frame_rate",
                                  "-of", "json", fichier, outil="ffprobe").stdout)
        flux = fiche["streams"][0]
        print(f"{fichier.name} : {int(fiche['format']['size']):>9} octets, {float(fiche['format'].get('duration') or 0):.2f} s, "
              f"{flux['codec_name']} {flux['width']}×{flux['height']} {flux.get('pix_fmt')}, {flux.get('nb_read_frames')} images à "
              f"{flux.get('r_frame_rate')}, {len(fiche['streams'])} flux, métadonnées : {fiche['format'].get('tags') or 'aucune'}", flush=True)
    mp4 = nom(fmt, langue, "mp4")
    if not mp4.exists():
        return
    colonnes, lignes, largeur = _mosaique(fmt)
    total = int(json.loads(ffmpeg("-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "json",
                                  mp4, outil="ffprobe").stdout)["streams"][0]["nb_read_frames"])
    ecart = total // nombre
    for ancienne in planches.glob(f"film-{fmt}-{langue}-*.jpg"):
        ancienne.unlink()
    ffmpeg("-loglevel", "error", "-y", "-i", mp4, "-vf",
           f"select='not(mod(n-{ecart // 2},{ecart}))',scale={largeur}:-2:flags=lanczos,"
           f"tile={colonnes}x{lignes}:padding=6:margin=6:color=0x666666",
           "-fps_mode", "vfr", "-q:v", "3", planches / f"film-{fmt}-{langue}-%d.jpg")
    print(f"planches film-{fmt}-{langue} : une image toutes les {ecart / IPS:.2f} s à partir de {ecart / 2 / IPS:.2f} s", flush=True)
    # Raccord de la boucle : la dernière image contre la première (côte à côte, et écart mesuré).
    premiere, derniere = CACHE / f"raccord-{fmt}-{langue}-a.png", CACHE / f"raccord-{fmt}-{langue}-b.png"
    ffmpeg("-loglevel", "error", "-y", "-i", mp4, "-frames:v", "1", "-update", "1", premiere)
    ffmpeg("-loglevel", "error", "-y", "-i", mp4, "-vf", f"select='eq(n,{total - 1})'", "-fps_mode", "vfr", "-frames:v", "1",
           "-update", "1", derniere)
    mesure = ffmpeg("-loglevel", "info", "-i", premiere, "-i", derniere, "-lavfi", "psnr", "-f", "null", "-").stderr
    psnr = next((ligne.split("average:")[1].split()[0] for ligne in mesure.splitlines() if "average:" in ligne), "?")
    ffmpeg("-loglevel", "error", "-y", "-i", premiere, "-i", derniere, "-lavfi",
           f"[0:v]scale={largeur}:-2[a];[1:v]scale={largeur}:-2[b];[a][b]hstack=inputs=2", "-frames:v", "1", "-update", "1",
           "-q:v", "3", planches / f"raccord-{fmt}-{langue}.jpg")
    print(f"raccord {fmt} {langue} : dernière image contre première, PSNR {psnr} dB (inf = identiques)", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--formats", default=",".join(FORMATS), help="16x9,9x16")
    ap.add_argument("--langues", default=",".join(LANGUES), help="langues présentes dans scripts/film/textes.js")
    ap.add_argument("--planche", type=int, default=None, metavar="N",
                    help="ne fabrique pas le film : N images de la scène réparties dans le temps, en planches")
    ap.add_argument("--instants", default="", help="avec --planche : instants en plus, en secondes (7.4,10.56)")
    ap.add_argument("--controle", action="store_true", help="contrôle les fichiers livrés (après la fabrication, ou seul)")
    ap.add_argument("--sans-fabrication", action="store_true", help="avec --controle : ne refabrique rien")
    ap.add_argument("--sonoriser", action="store_true",
                    help="ne refabrique pas l'image : pose (ou remplace) la musique dans les fichiers livrés")
    args = ap.parse_args(argv)
    formats = [f for f in args.formats.split(",") if f]
    langues = [code for code in args.langues.split(",") if code]
    for f in formats:
        if f not in FORMATS:
            ap.error(f"format inconnu : {f}")
    CACHE.mkdir(parents=True, exist_ok=True)
    if args.sonoriser:
        for f in formats:
            for langue in langues:
                for extension in ("mp4", "webm"):
                    fichier = nom(f, langue, extension)
                    if fichier.is_file():
                        sonoriser(fichier)
                        print(f"  {fichier.name} : {fichier.stat().st_size} octets, musique posée", flush=True)
        return 0
    if not (args.controle and args.sans_fabrication):
        from playwright.sync_api import sync_playwright
        with serveur() as base, sync_playwright() as p:
            navigateur = p.chromium.launch()
            for f in formats:
                for langue in langues:
                    if args.planche is not None:
                        planche_scene(navigateur, base, f, langue, args.planche,
                                      [float(x) for x in args.instants.split(",") if x])
                    else:
                        fabriquer(navigateur, base, f, langue)
            navigateur.close()
    if args.controle:
        for f in formats:
            for langue in langues:
                controler(f, langue)
    return 0


if __name__ == "__main__":
    sys.exit(main())
