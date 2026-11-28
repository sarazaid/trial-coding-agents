"""Le film de l'accueil : fichiers livrés (présence, forme, poids), bloc `public/_film.html` dans les six langues,
page de démonstration fermée en production, scène sans minuteur."""
import dataclasses
import re
import struct

import pytest

from scripts.film import capturer
from tests.test_design import _sans_code_en_ligne
from voilaclip import i18n
from voilaclip.web.deps import WEB_DIR

FILM = WEB_DIR / "static" / "film"
SCENE = capturer.RACINE / "scripts" / "film"
CLES = ("surtitre", "duree", "titre", "description", "lire", "pause", "son", "sans_son")
RENDUS = [(fmt, langue) for fmt in capturer.FORMATS for langue in capturer.LANGUES]


def _taille_jpeg(data: bytes) -> tuple[int, int]:
    """Largeur et hauteur lues dans l'en-tête d'un JPEG (segment SOF)."""
    assert data[:2] == b"\xff\xd8", "pas un JPEG"
    i = 2
    while i < len(data):
        assert data[i] == 0xFF
        marqueur, longueur = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marqueur <= 0xCF and marqueur not in (0xC4, 0xC8, 0xCC):
            hauteur, largeur = struct.unpack(">HH", data[i + 5:i + 9])
            return largeur, hauteur
        i += 2 + longueur
    raise AssertionError("JPEG sans dimensions")


@pytest.mark.parametrize("fmt,langue", RENDUS)
def test_les_fichiers_du_film_existent_et_restent_sous_leur_plafond(fmt, langue):
    f = capturer.FORMATS[fmt]
    mp4 = capturer.nom(fmt, langue, "mp4")
    assert mp4.parent == FILM and mp4.is_file(), f"{mp4.name} manque : python -m scripts.film.capturer"
    data = mp4.read_bytes()
    assert 200_000 < len(data) <= f.plafond_mp4, (mp4.name, len(data))
    assert data[4:8] == b"ftyp" and b"avc1" in data[:4096]            # MP4, vidéo H.264
    assert 0 < data.find(b"moov") < data.find(b"mdat")                 # index en tête : lecture dès le début du chargement
    entete = data[:data.find(b"mdat")]
    assert not re.search(rb"\xa9[A-Za-z]{3}", entete) and b"creation_time" not in entete   # aucune étiquette (titre, outil, date)
    assert b"x264 - core" not in data and b"Lavf5" not in data and b"Lavf6" not in data      # ni version d'encodeur
    assert b"mp4a" in entete and b"soun" in entete                     # la musique du film : une piste AAC

    affiche = capturer.nom(fmt, langue, "jpg")
    assert affiche.is_file(), affiche.name
    image = affiche.read_bytes()
    assert 20_000 < len(image) <= f.plafond_affiche, (affiche.name, len(image))   # 20 ko : pas une image vide
    assert _taille_jpeg(image) == f.taille

    webm = capturer.nom(fmt, langue, "webm")
    if f.plafond_webm:
        assert webm.is_file(), webm.name
        video = webm.read_bytes()
        assert 200_000 < len(video) <= f.plafond_webm, (webm.name, len(video))
        assert video[:4] == b"\x1a\x45\xdf\xa3" and b"webm" in video[:64] and b"V_VP9" in video[:4096]
        assert b"A_OPUS" in video[:4096]                                # la musique du film
    else:
        assert not webm.exists()


def test_le_film_du_site_reste_leger():
    assert capturer.FORMATS["16x9"].plafond_mp4 <= 1_800_000 and capturer.FORMATS["16x9"].plafond_webm <= 1_500_000
    assert capturer.MUSIQUE.is_file() and (capturer.MUSIQUE.parent / "MUSIQUE.md").is_file()
    assert capturer.FORMATS["16x9"].taille == (1280, 720) and capturer.FORMATS["9x16"].taille == (1080, 1920)
    assert capturer.IPS == 30


@pytest.mark.parametrize("langue", i18n.LANGS)
def test_le_bloc_du_film_se_rend_dans_chaque_langue(client, langue):
    chemin = f"/dev/film?langue={langue}"
    r = client.get(chemin)
    assert r.status_code == 200
    html = r.text
    assert f'<html lang="{langue}">' in html
    bloc = html[html.index('<section class="sec film"'):]
    bloc = bloc[:bloc.index("</section>")]

    # la vidéo de la langue de la page : le français pour le français, l'anglais pour toutes les autres
    rendu = "fr" if langue == "fr" else "en"
    base = f"/static/film/voilaclip-16x9-{rendu}"
    sources = re.findall(r'<source src="([^"]+)" type="([^"]+)">', bloc)
    assert sources == [(f"{base}.webm?v=2", "video/webm"), (f"{base}.mp4?v=2", "video/mp4")]   # WebM d'abord
    video = re.search(r"<video\b[^>]*>", bloc).group(0)
    assert f'poster="{base}.jpg?v=2"' in video
    for attribut in ("muted", "loop", "playsinline", 'preload="none"', 'width="1280"', 'height="720"'):
        assert attribut in video, attribut
    assert "autoplay" not in video and "controls" not in video   # le script décide, jamais la balise
    assert 'data-film-bouton' in bloc and re.search(r"<button\b[^>]*\bhidden\b", bloc)   # sans script : l'affiche seule
    from markupsafe import escape
    assert 'data-film-son' in bloc and str(escape(i18n.t("site.film.son", langue))) in bloc   # la musique : sur demande

    # les textes viennent du dictionnaire de la langue, sans repli
    for cle in CLES:
        valeur = i18n.catalogs()[langue][f"site.film.{cle}"]
        assert isinstance(valeur, str) and valeur.strip()
        if langue not in ("fr", "en"):
            assert valeur != i18n.catalogs()["en"][f"site.film.{cle}"], (langue, cle)
    assert i18n.t("site.film.surtitre", langue) in bloc and i18n.t("site.film.duree", langue) in bloc
    assert i18n.t("site.film.pause", langue) in bloc
    assert "{marque}" not in bloc and "site.film." not in bloc

    # aucune ressource tierce, aucun script en ligne ; tout ce que la page charge pour le film existe chez nous
    _sans_code_en_ligne(html, chemin)
    assert '<script src="/static/js/film.js?v=4" defer></script>' in html
    for adresse in re.findall(r'(?:src|poster|href)="([^"]+)"', bloc):
        assert adresse.startswith("/static/film/"), adresse
        assert (WEB_DIR / adresse.lstrip("/").split("?")[0]).is_file(), adresse
    assert "http" not in bloc


def test_les_fichiers_du_film_sont_servis(client):
    for extension, genre in (("webm", "video/webm"), ("mp4", "video/mp4"), ("jpg", "image/jpeg")):
        r = client.get(f"/static/film/voilaclip-16x9-fr.{extension}?v=2")
        assert r.status_code == 200 and r.headers["content-type"] == genre, extension
    assert client.get("/static/js/film.js").status_code == 200


def test_la_page_de_demonstration_est_fermee_en_production(client, monkeypatch):
    from voilaclip import config
    assert client.get("/dev/film").status_code == 200
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, env="prod"))
    assert client.get("/dev/film").status_code == 404
    assert client.get("/dev/film?langue=en").status_code == 404


def test_le_script_de_lecture_tourne_a_l_ecran_avec_la_musique_des_que_possible():
    """Demande du 15/11 : le film tourne en boucle AVEC sa musique. Le navigateur refuse le son avant un premier
    geste : le script essaie avec le son, repart sans lui, puis l'allume au premier clic sur la page."""
    script = (WEB_DIR / "static" / "js" / "film.js").read_text(encoding="utf-8")
    assert "IntersectionObserver" in script and "saveData" in script      # à l'écran seulement ; économie de données
    assert "prefers-reduced-motion" not in script                          # il tourne aussi quand les animations sont réduites
    assert ".play()" in script and ".pause()" in script
    assert "video.muted = !sonVoulu" in script and "sansLeSon()" in script   # avec le son d'abord, sinon sans
    assert all(geste in script for geste in ('"click"', '"keydown"', '"touchend"')) and "premierGeste" in script
    assert "localStorage" not in script              # le son coupé ne l'est que pour la page : à la visite suivante il revient
    assert "userActivation" in script and '"scroll"' in script             # dès que le navigateur l'accepte, même au défilement
    assert "autoplay" not in script and "http" not in script and "eval(" not in script


def test_la_scene_ne_porte_aucune_horloge():
    """Le film est codé : tout mouvement est une animation déclarée, que la capture pilote par `currentTime`."""
    scene = (SCENE / "scene.js").read_text(encoding="utf-8")
    code = "\n".join(ligne for ligne in scene.splitlines() if not ligne.strip().startswith("//"))
    for interdit in ("setTimeout", "setInterval", "requestAnimationFrame", "Date.now", "performance.now"):
        assert interdit not in code, interdit
    assert ".animate(" in code
    page = (SCENE / "scene.html").read_text(encoding="utf-8")
    feuille = (SCENE / "scene.css").read_text(encoding="utf-8")
    assert "http://" not in page and "https://" not in page and "http" not in feuille   # aucune ressource tierce
    assert "@keyframes" not in feuille and "transition" not in feuille                  # le mouvement est dans scene.js
    textes = (SCENE / "textes.js").read_text(encoding="utf-8")
    for langue in capturer.LANGUES:
        assert re.search(rf"^\s*{langue}: \{{", textes, re.MULTILINE), langue
    for cle in ("etape1", "etape6", "sub1", "sub3", "titre_valeur", "hashtags", "fin1", "fin2"):
        assert len(re.findall(rf"\b{cle}:", textes)) == len(capturer.LANGUES), cle
