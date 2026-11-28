"""Miniatures : texte honnête, choix de l'image, composition (dimensions, zones de sécurité, texte dans
le cadre), trois variantes distinctes. Sans ffmpeg ni réseau : images de synthèse, détecteur simulé."""
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from voilaclip import copywriter
from voilaclip.media import thumbnail
from voilaclip.media.thumbnail import STYLES

CAM = [0.02, 0.60, 0.27, 0.38]                       # webcam : x 26..371, y 432..706 sur 1280×720
FACE = {"box": (140.0, 470.0, 120.0, 160.0),
        "points": [(175.0, 530.0), (225.0, 530.0), (200.0, 565.0), (180.0, 595.0), (220.0, 595.0)]}
SAID = "Non non non, c'est pas possible ! Il me reste 1 PV et je tente quand même."


def scene(shift: int = 0, mouth: float = 0.0, cam: bool = True, square: tuple | None = None) -> np.ndarray:
    """Une image de « jeu » de synthèse, avec une webcam et un visage dessinés (bouche plus ou moins ouverte)."""
    y, x = np.mgrid[0:720, 0:1280]
    img = np.stack([(x // 5 + shift) % 255, (y // 3) % 255, ((x + y) // 7) % 255], axis=-1).astype(np.uint8)
    if square:
        img[square[1]:square[1] + 90, square[0]:square[0] + 90] = (255, 255, 255)
    if not cam:
        return img
    pil = Image.fromarray(img)
    d = ImageDraw.Draw(pil)
    d.rectangle((26, 432, 371, 706), fill=(30, 40, 90))
    d.rectangle((140, 470, 260, 630), fill=(230, 185, 150))
    half = 2 + 22 * mouth
    d.ellipse((184, 600 - half, 216, 600 + half), fill=(40, 10, 10))
    return np.asarray(pil)


def overlap(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


# ------------------------------------------------------------------ texte

def test_texte_raccourci_par_regle_sans_rien_ajouter():
    assert thumbnail.thumb_words("Il ne fallait pas") == "IL NE FALLAIT PAS"
    assert thumbnail.thumb_words("La victoire au bout du suspense") == "LA VICTOIRE"      # pas de fin en suspens
    assert thumbnail.thumb_words("J'ai jamais crié aussi fort 😱") == "J'AI JAMAIS CRIÉ"
    assert thumbnail.thumb_words("« Non non non… »") == "NON NON NON"
    assert thumbnail.thumb_words("Regarde ça !") == "REGARDE ÇA!"
    for hook in ("La mort la plus bête de ma vie", "Personne ne m'arrête", "Le jump scare qui m'a détruit",
                 "It all comes down to this last play", "ON L'A FAIT"):
        words = thumbnail.thumb_words(hook).split()
        assert 2 <= len(words) <= 4, hook
        assert words == hook.upper().split()[:len(words)], hook                           # ses mots, dans l'ordre


# Accroches de plus de quatre mots (ou coupées trop tôt par leur auteur) → le groupe COMPLET attendu.
# « » : aucun groupe de 2 à 4 mots ne se suffit, l'accroche est refusée (une autre prend sa place).
GROUPES = {
    "Le patron va être furieux": "VA ÊTRE FURIEUX",          # le défaut vu sur une vraie vidéo : « LE PATRON VA ÊTRE »
    "LE PATRON VA ÊTRE": "",
    "Le patron va être": "",
    "Il sortait de nulle part": "DE NULLE PART",
    "Attends la fin de ce truc": "ATTENDS LA FIN",
    "Il ne fallait vraiment pas y aller": "VRAIMENT PAS Y ALLER",       # pas « IL NE FALLAIT » : négation coupée
    "Non non non, c'est pas possible": "NON NON NON",        # la proposition entière, pas « NON NON NON C'EST »
    "Mais non, j'ai sauté tout seul dans le vide": "MAIS NON",
    "J'ai construit l'escalier à l'envers": "J'AI CONSTRUIT L'ESCALIER",
    "Il était juste derrière moi": "JUSTE DERRIÈRE MOI",
    "Tout seul dans le vide": "TOUT SEUL",
    "Je suis mort de rire là": "MORT DE RIRE LÀ",            # pas « JE SUIS MORT »
    "Le chat avait tout prédit depuis le début": "PRÉDIT DEPUIS LE DÉBUT",
    "He was right behind me the whole time": "THE WHOLE TIME",
    "On a gagné la partie de justesse": "ON A GAGNÉ",
    "C'est qui ce mec ?": "C'EST QUI CE MEC?",
    "Il est où ? Il est où celui-là ?": "IL EST OÙ?",
}
SUSPENS = thumbnail._DET | thumbnail._PREP | thumbnail._CONJ_END | thumbnail._NEG | thumbnail._AUX_INF


def test_accroche_jamais_tronquee():
    """Une accroche de miniature est toujours un groupe de mots complet, pris tel quel dans l'accroche."""
    for hook, attendu in GROUPES.items():
        assert thumbnail.thumb_words(hook) == attendu, hook
    hooks = [*GROUPES, "La victoire au bout du suspense", "J'ai jamais crié aussi fort", "Le jump scare qui m'a détruit",
             "La mort la plus bête de ma vie", "It all comes down to this last play", "Top 1 avec un seul point de vie",
             "Je n'y croyais plus et pourtant", "Le final le plus tendu de la soirée", "Regarde ça jusqu'au bout",
             "Tout le monde l'avait vu venir sauf moi", "Quatre tentatives ratées, une réussie",
             "This is the dumbest death of my life", "I can't believe this just happened to me",
             "Le moment que le chat a demandé de garder", "Un point de vie et il tente quand même"]
    for hook in hooks:
        text = thumbnail.thumb_words(hook)
        if not text:
            continue                                       # refusée : jamais remplacée par une phrase coupée
        words = text.split()
        assert 2 <= len(words) <= 4, (hook, text)
        mots = thumbnail._hook_words(hook)[0]
        assert any(mots[i:i + len(words)] == words for i in range(len(mots))), (hook, text)   # ses mots, d'un seul tenant
        dernier = thumbnail._bare(words[-1])
        assert words[-1][-1] in "!?" or words[-1] == "LÀ" or dernier not in SUSPENS, (hook, text)   # pas de fin en suspens
        assert not ("NE" in words and not {"PAS", "PLUS", "JAMAIS", "RIEN", "PERSONNE", "QUE"} & set(words)), (hook, text)
    # Les textes des trois variantes : des groupes complets, les mots entendus dans le short d'abord.
    texts = thumbnail.thumb_texts(["LE PATRON VA ÊTRE", "Le clutch de la soirée", "Il ne reste qu'un point de vie"],
                                  "Il ne me reste qu'un point de vie, c'est pas possible, il va être furieux")
    assert "LE PATRON VA ÊTRE" not in texts and len(texts) == 3 and all(texts)
    assert thumbnail._grounded(texts[0], {"il", "ne", "me", "reste", "un", "point", "de", "vie"})
    # Les mots saisis par le streamer pour sa première image : les siens ; au-delà de 4, leur groupe complet.
    assert thumbnail.intro_words("  attends   la fin de ce truc  ") == "ATTENDS LA FIN"
    assert thumbnail.intro_words("regarde ça") == "REGARDE ÇA" and thumbnail.intro_words("") == ""
    # Le mot écrit en jaune : le dernier mot plein.
    assert [w.split()[thumbnail.accent_index(w.split())] for w in ("IL M'A TUÉ", "NON NON NON", "C'EST PAS POSSIBLE",
                                                                   "ON L'A FAIT")] == ["TUÉ", "NON", "POSSIBLE", "FAIT"]


def test_jamais_un_chiffre_absent_de_la_video():
    assert thumbnail.thumb_words("3 kills en 10 secondes", "il fait 3 kills en 10 secondes") == "3 KILLS"
    assert thumbnail.thumb_words("1 PV", SAID) == "1 PV"
    assert thumbnail.thumb_words("2 kills", "il fait deux kills") == "2 KILLS"            # dit en toutes lettres
    assert thumbnail.thumb_words("37 kills", SAID) == ""
    texts = thumbnail.thumb_texts(["JE TENTE QUAND MÊME", "37 KILLS D'AFFILÉE", "je tente quand même"], SAID)
    assert texts[0] == "JE TENTE QUAND MÊME" and len(texts) == 3 and len({copywriter._norm(t) for t in texts}) == 3
    assert not any("37" in t for t in texts)
    assert copywriter._said(texts[1], SAID)                       # le deuxième vient de la transcription, mot pour mot
    assert texts[2] in thumbnail.RESERVE["fr"]
    assert thumbnail.thumb_texts([], lang="en") == list(thumbnail.RESERVE["en"])
    assert thumbnail.thumb_texts(["A", "B", "C", "D"], count=2) == ["A", "B"]


# ------------------------------------------------------------------ choix de l'image

def test_image_ou_l_expression_est_la_plus_marquee():
    def grab(src, t, width, height):
        return scene(shift=int(t * 40), mouth=max(0.0, 1 - abs(t - 10.4) / 0.5))

    def detect(image, cam_box, fullcam):
        return FACE if cam_box else None
    shots = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, cam_box=CAM, grab=grab, detect=detect)
    assert len(shots) == 3 and abs(shots[0].t - 10.4) <= 0.2 and shots[0].parts["bouche"] >= 0.6
    assert shots[0].score >= shots[1].score >= shots[2].score
    assert all(abs(a.t - b.t) >= thumbnail.MIN_SPACING for i, a in enumerate(shots) for b in shots[i + 1:])
    assert all(9.0 <= s.t <= 13.0 for s in shots)                              # de 1 s avant le pic à 3 s après
    calm = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, cam_box=CAM, grab=grab, detect=detect, expression=False)
    assert all(s.parts["bouche"] == 0.0 for s in calm)                                     # réglage coupé : bouche non lue


def test_image_choisie_par_l_emotion_du_visage():
    """L'émotion lue sur le visage décide ; la bouche, la netteté et la taille ne font que départager."""
    lus = []

    def grab(src, t, width, height):
        return scene(shift=int(t * 40), mouth=max(0.0, 1 - abs(t - 9.3) / 0.5))       # bouche ouverte AVANT le pic

    def emotion(image, face):
        t = 9.0 + len(lus) * 4.0 / 12
        lus.append(t)
        return max(0.05, 1 - abs(t - 12.0) / 1.0)                                    # la réaction : 2 s APRÈS le pic
    shots = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, cam_box=CAM, grab=grab, emotion=emotion,
                                 detect=lambda image, cam_box, fullcam: FACE)
    assert abs(shots[0].t - 12.0) <= 0.2 and shots[0].parts["emotion"] >= 0.9 and len(lus) == 13
    assert shots[0].parts["bouche"] <= 0.1                                            # pas l'image de la bouche ouverte
    # Réglage « expressions » coupé : l'émotion n'est pas lue du tout.
    lus.clear()
    calm = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, cam_box=CAM, grab=grab, emotion=emotion,
                                detect=lambda image, cam_box, fullcam: FACE, expression=False)
    assert lus == [] and all("emotion" not in s.parts for s in calm)


def test_bouche_ouverte_mesuree():
    closed, opened = thumbnail.mouth_open(scene(mouth=0.0), FACE), thumbnail.mouth_open(scene(mouth=1.0), FACE)
    assert closed <= 0.15 and opened >= 0.8
    assert thumbnail.mouth_open(scene(), {"box": FACE["box"], "points": []}) == 0.0


def test_sans_visage_l_image_du_pic_d_action():
    moment = 9.0 + 8 * 4.0 / 12            # la neuvième des 13 images regardées entre 9 s et 13 s

    def grab(src, t, width, height):
        return scene(cam=False, square=(700, 200) if abs(t - moment) < 0.01 else None)
    shots = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, grab=grab, detect=lambda *a: None, count=2)
    assert shots[0].face is None and abs(shots[0].t - moment) < 0.01
    assert shots[0].action is not None
    assert abs(shots[0].action[0] - 745 / 1280) < 0.06 and abs(shots[0].action[1] - 245 / 720) < 0.08
    assert thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, grab=lambda *a: None) == []


def test_visage_cherche_seulement_dans_la_webcam(monkeypatch):
    seen = []

    def yunet(region):
        seen.append(region.shape[:2])
        h, w = region.shape[:2]
        return [[w * 0.4, h * 0.2, w * 0.2, h * 0.5] + [w * 0.5, h * 0.4] * 5 + [0.9],
                [1.0, 1.0, 10.0, 10.0] + [5.0, 5.0] * 5 + [0.8]]
    monkeypatch.setattr(thumbnail, "_yunet", yunet)
    image = scene()
    assert thumbnail.find_face(image, None) is None and seen == []      # hors webcam : jamais (visage d'un tiers)
    face = thumbnail.find_face(image, CAM)
    x, y, w, h = face["box"]                                             # le plus grand, ramené aux pixels de l'image
    assert (x, y, w, h) == pytest.approx((25 + 346 * 0.4, 432 + 274 * 0.2, 346 * 0.2, 274 * 0.5), abs=2.0)
    assert face["points"][0] == pytest.approx((25 + 346 * 0.5, 432 + 274 * 0.4), abs=2.0)
    assert seen[0][1] == 480                                             # petite webcam agrandie pour le détecteur
    whole = thumbnail.find_face(image, None, fullcam=True)
    assert whole["box"][0] == pytest.approx(1280 * 0.4, abs=2.0)


# ------------------------------------------------------------------ composition

@pytest.mark.parametrize("text", ["NON", "IL NE FALLAIT PAS", "C'EST PAS POSSIBLE", "ÉLIMINÉ À ÇA!",
                                  "ANTICONSTITUTIONNELLEMENT INTERMINABLEMENT"])
def test_dimensions_zones_de_securite_texte_dans_le_cadre(text):
    frame = scene(mouth=1.0)
    for style in STYLES:
        for fmt, size in (("landscape", (1280, 720)), ("vertical", (1080, 1920))):
            image, layout = thumbnail.compose_variant(frame, text, style, face=FACE, cam_box=CAM, action=(0.62, 0.35),
                                                      fmt=fmt)
            assert image.size == size and image.mode == "RGB"
            safe, rect, face = layout["safe"], layout["text"], layout["face"]
            assert safe[0] <= rect[0] < rect[2] <= safe[2] and safe[1] <= rect[1] < rect[3] <= safe[3], (fmt, rect)
            lignes = 2 if fmt == "vertical" else 3
            assert 1 <= len(layout["lines"]) <= lignes and " ".join(layout["lines"]) == text    # jamais coupé
            assert all(mot in " ".join(layout["lines"]).split() for mot in text.split())        # jamais un mot coupé
            if fmt == "vertical":
                # La recette de l'étude : rien d'important dans les 8 % du haut ni dans le quart bas ; le visage
                # gros (35 à 45 % de la largeur) et haut (centre entre 25 et 30 % de la hauteur) ; les mots entre
                # la caméra et le jeu, jamais sur les yeux ni la bouche ; ni flèche ni cercle ; un mot en jaune.
                assert safe == (76, 154, 1004, 1440)
                assert layout["mode"] == {"A": "split", "B": "face", "C": "game"}[style.key] and layout["mark"] is None
                assert rect[2] - rect[0] <= 0.86 * 1080 + 2 and layout["accent"] in text.split()
                if style.key == "C":
                    assert face is None and 0.36 * 1920 <= rect[1] and rect[3] <= 0.545 * 1920
                else:
                    assert 0.35 <= layout["face_width"] <= 0.45 and 0.25 <= layout["face_centre"] <= 0.30
                    assert safe[0] <= face[0] < face[2] <= safe[2] and safe[1] <= face[1] < face[3] <= safe[3]
                    assert abs((face[0] + face[2]) / 2 - 540) <= 2                         # centré
                    bouche = face[1] + (595 - 470) / 160 * (face[3] - face[1])             # la bouche, dans l'image
                    assert rect[1] >= bouche + 20, (style.key, rect, bouche)
                    if style.key == "A":
                        assert layout["junction"] == round(0.445 * 1920)
                        assert rect[1] < layout["junction"] < rect[3] or len(text) > 30     # à cheval sur la jonction
                    else:
                        assert rect[1] >= 0.55 * 1920 - 1                                   # sous le menton
            else:
                # Le paysage, dans la même logique : le visage gros d'un côté (tête entière, yeux dans le tiers
                # haut), le jeu de l'autre, les mots jamais sur le visage ni dans le coin où YouTube écrit la
                # durée ; ni flèche, ni cercle, ni vignette ; un mot en jaune.
                stamp = layout["stamp"]
                assert safe == (38, 36, 1242, 684) and stamp == (845, 547, 1280, 720) == thumbnail.stamp_rect()
                assert not overlap(rect, stamp), (style.key, rect)
                assert layout["mode"] == {"A": "split", "B": "face", "C": "game"}[style.key] and layout["mark"] is None
                assert layout["accent"] in text.split()
                if style.key == "C":       # le jeu seul : la webcam y reste à sa place, les mots vont à l'opposé
                    assert face is None and layout["face_side"] is None and layout["junction"] is None
                    assert layout["cam"] == (26, 432, 371, 706) and not overlap(rect, layout["cam"])
                else:
                    assert not overlap(rect, face), (fmt, style.key)
                    assert 0 <= face[0] < face[2] <= 1280 and safe[1] <= face[1] < face[3] <= stamp[1]
                    assert 0.44 <= layout["face_height"] <= 0.56, layout["face_height"]     # gros : la moitié de la hauteur
                    assert 0.24 <= layout["eyes"] <= 0.345, layout["eyes"]                  # yeux dans le tiers haut
                    yeux = face[1] + (530 - 470) / 160 * (face[3] - face[1])                # les yeux, dans l'image
                    assert abs(yeux - layout["eyes"] * 720) <= 2
                    assert layout["text_side"] != layout["face_side"] == style.face_side    # les mots à l'opposé du visage
                    centre = (face[0] + face[2]) / 2
                    assert (centre > 640) == (style.face_side == "right")
                    if style.key == "A":   # une moitié pour le visage, l'autre pour le jeu
                        assert layout["junction"] == 1280 - round(0.47 * 1280) == 678 and face[0] >= layout["junction"]
                        assert abs(centre - (678 + 1280) / 2) <= 2
                        assert rect[2] <= layout["junction"] or rect[1] >= face[3]          # sur le jeu, ou sous le menton
            if len(text.split()) <= 4 and len(text) <= 20:
                assert layout["font_size"] >= 110                                           # des mots énormes
                if fmt == "vertical":
                    assert layout["letter"] >= thumbnail.V_LETTER, (text, layout["letter"])  # 6 % de la hauteur
                else:                      # lisibles sur une miniature de 168×94 : 12 % de la hauteur, 11 px
                    assert layout["letter"] >= thumbnail.L_LETTER and layout["letter"] * 94 / 720 >= 11, text


def test_vertical_mots_blancs_un_mot_jaune():
    """Blanc à contour noir épais, un seul mot d'accent en jaune ; le visage vient de la webcam, agrandi."""
    image, layout = thumbnail.compose_vertical(scene(mouth=1.0), "IL M'A TUÉ", face=FACE, cam_box=CAM)
    assert layout["mode"] == "split" and layout["accent"] == "TUÉ" and layout["lines"] == ["IL M'A TUÉ"]
    x0, y0, x1, y1 = layout["text"]
    pixels = np.asarray(image)[y0:y1, x0:x1].astype(int)
    blanc = (pixels.min(axis=2) > 235).sum()
    jaune = ((pixels[..., 0] > 235) & (pixels[..., 1] > 200) & (pixels[..., 2] < 60)).sum()
    noir = (pixels.max(axis=2) < 25).sum()
    assert blanc > 8000 and jaune > 8000 and noir > 20000                                # deux mots blancs, un jaune
    # Le visage : la couleur de peau de la scène, là où la mise en page le dit ; au-dessus de la jonction.
    fx0, fy0, fx1, fy1 = layout["face"]
    centre = np.asarray(image)[(fy0 + fy1) // 2 - 60, (fx0 + fx1) // 2 - 100].astype(int)
    assert np.abs(centre - np.array((230, 185, 150))).sum() < 90 and fy1 <= layout["junction"]
    # Source face caméra : l'image est le visage, les mots passent sous le menton.
    _, plein = thumbnail.compose_vertical(scene(), "NON NON NON", face=(540.0, 200.0, 200.0, 260.0))
    assert plein["mode"] == "face" and plein["text"][1] >= 0.55 * 1920 - 1 and 0.35 <= plein["face_width"] <= 0.45


def test_le_texte_est_dessine_dans_son_rectangle():
    frame = scene(cam=False)
    for fmt in ("landscape", "vertical"):
        for style in STYLES:
            with_text, layout = thumbnail.compose_variant(frame, "ÉLIMINÉ PAR ÇA", style, fmt=fmt)
            without, _ = thumbnail.compose_variant(frame, "", style, fmt=fmt)
            diff = np.abs(np.asarray(with_text, np.int16) - np.asarray(without, np.int16)).sum(axis=2) > 24
            # Un voile sombre passe sous les mots et déborde d'eux : on regarde les lettres.
            glyphes = np.asarray(with_text, np.int16)
            diff &= (glyphes.min(axis=2) > 225) | ((glyphes[..., 0] > 225) & (glyphes[..., 1] > 190)
                                                  & (glyphes[..., 2] < 80)) | (glyphes.max(axis=2) < 12)
            ys, xs = np.nonzero(diff)
            rect = layout["text"]
            assert xs.min() >= rect[0] - 2 and xs.max() <= rect[2] + 2, (fmt, style.key, xs.min(), xs.max(), rect)
            assert ys.min() >= rect[1] - 2 and ys.max() <= rect[3] + 2, (fmt, style.key, ys.min(), ys.max(), rect)
            assert 0 <= rect[0] and rect[2] <= with_text.width and 0 <= rect[1] and rect[3] <= with_text.height
            assert diff.sum() > 20000                                   # et il est bien là


def test_trois_variantes_reellement_differentes(tmp_path):
    def grab(src, t, width, height):
        return scene(shift=int(t * 40), mouth=max(0.0, 1 - abs(t - 10.4) / 0.9))
    entries = thumbnail.make_variants(
        Path("x.mp4"), tmp_path, "s1", peak=10.0, start=2.0, end=14.0, transcript=SAID, cam_box=CAM,
        hooks=["JE TENTE QUAND MÊME", "NON NON NON", "C'EST PAS POSSIBLE"], grab=grab,
        detect=lambda image, cam_box, fullcam: FACE, to_short=lambda t: t - 2.0, rel=lambda p: f"rel/{p.name}")
    assert [e["key"] for e in entries] == ["A", "B", "C"]
    assert [e["text"] for e in entries] == ["JE TENTE QUAND MÊME", "NON NON NON", "C'EST PAS POSSIBLE"]
    assert [e["side"] for e in entries] == ["right", "left", ""]              # C : le jeu seul, pas de visage recadré
    assert [e["paysage"]["mode"] for e in entries] == ["split", "face", "game"]
    assert all(e["mark"] == "" and e["mark_v"] == "" for e in entries)        # plus ni flèche ni cercle
    assert all(9.0 <= e["t_jeu"] <= 13.0 for e in entries)                    # le jeu : une image du même moment
    assert len({e["t"] for e in entries}) == 3
    images = []
    for i, e in enumerate(entries):
        assert {"landscape", "vertical", "t", "text"} <= set(e)             # ce que lisent les gabarits et la publication
        assert e["landscape"] == f"rel/s1-miniature-{i}.jpg" and e["vertical"] == f"rel/s1-miniature-{i}-v.jpg"
        assert e["t_short"] == pytest.approx(e["t"] - 2.0, abs=0.011) and e["face"] is True
        land, vert = Image.open(tmp_path / f"s1-miniature-{i}.jpg"), Image.open(tmp_path / f"s1-miniature-{i}-v.jpg")
        assert land.size == (1280, 720) and vert.size == (1080, 1920) and land.format == "JPEG"
        images.append(np.asarray(land.convert("RGB"), np.int16))
    for a in range(3):
        for b in range(a + 1, 3):
            assert np.abs(images[a] - images[b]).mean() > 12                # pas la même image à un détail près
    assert {s.face_side for s in STYLES} == {"left", "right"} and [s.key for s in STYLES] == ["A", "B", "C"]


def glyphes(image, rect) -> tuple[int, int, int]:
    """Pixels blancs, jaunes et noirs d'un rectangle : les mots (blancs, un mot jaune) et leur contour."""
    x0, y0, x1, y1 = rect
    pixels = np.asarray(image)[y0:y1, x0:x1].astype(int)
    blanc = (pixels.min(axis=2) > 235).sum()
    jaune = ((pixels[..., 0] > 235) & (pixels[..., 1] > 200) & (pixels[..., 2] < 60)).sum()
    return int(blanc), int(jaune), int((pixels.max(axis=2) < 25).sum())


def test_paysage_visage_gros_sur_une_moitie_jeu_de_l_autre():
    """La miniature YouTube : la caméra recadrée SUR LE VISAGE (plus de vignette dans un coin), le jeu de
    l'autre côté, les mots du vertical — blancs à contour noir, un mot jaune — sur le jeu."""
    frame = scene(mouth=1.0, square=(700, 200))
    image, layout = thumbnail.compose_landscape(frame, "IL M'A TUÉ", face=FACE, cam_box=CAM, action=(0.58, 0.34))
    assert image.size == (1280, 720) and layout["mode"] == "split" and layout["accent"] == "TUÉ"
    assert layout["face_side"] == "right" and layout["text_side"] == "left" and layout["junction"] == 678
    pixels = np.asarray(image).astype(int)
    fx0, fy0, fx1, fy1 = layout["face"]
    # Le visage : la couleur de peau de la scène, là où la mise en page le dit ; la moitié de la hauteur.
    peau = pixels[(fy0 + fy1) // 2 - 40, (fx0 + fx1) // 2 - 60]
    assert np.abs(peau - np.array((230, 185, 150))).sum() < 90
    assert fy1 - fy0 >= 0.44 * 720 and fx1 - fx0 >= 0.18 * 1280            # ~ 4 fois la vignette de 380 px d'avant
    # La webcam n'est montrée qu'une fois : le fond bleu de la caméra n'apparaît pas côté jeu.
    jeu = pixels[:, :678]
    assert (np.abs(jeu - np.array((30, 40, 90))).sum(axis=2) < 30).mean() < 0.01
    # Le jeu est cadré sur l'action : le carré blanc de la scène s'y voit.
    assert (jeu.min(axis=2) > 235).sum() > 4000
    # Les mots : blancs, un mot jaune, contour noir ; rien dans le coin de la durée, rien sur le visage.
    blanc, jaune, noir = glyphes(image, layout["text"])
    assert blanc > 8000 and jaune > 8000 and noir > 20000
    assert not overlap(layout["text"], layout["stamp"]) and not overlap(layout["text"], layout["face"])
    assert glyphes(image, layout["stamp"])[1] == 0                         # aucun jaune sous la durée
    # Sans le texte : la même image, sans mots.
    sans, vide = thumbnail.compose_landscape(frame, "", face=FACE, cam_box=CAM)
    assert vide["text"] is None and vide["lines"] == [] and sans.size == (1280, 720)
    # Le visage à gauche : les mots passent à droite, au-dessus de la durée.
    _, gauche = thumbnail.compose_landscape(frame, "IL M'A TUÉ", face=FACE, cam_box=CAM, side="left")
    assert gauche["face"][2] <= gauche["junction"] == round(0.47 * 1280) and gauche["text_side"] == "right"
    assert gauche["text"][3] <= gauche["stamp"][1]
    # Ce qu'on garde avec le short.
    assert thumbnail.landscape_measures(layout) == {"mode": "split", "face_h": layout["face_height"],
                                                    "yeux": layout["eyes"], "lettre": round(layout["letter"] / 720, 3),
                                                    "mots": 3}


def test_paysage_le_jeu_a_l_instant_de_l_action():
    """Le visage vient de l'instant de l'émotion, le jeu de l'instant de l'action : deux images du même moment."""
    action = 9.0 + 3 * 4.0 / 12            # la quatrième des 13 images regardées : le jeu bouge (carré blanc)

    def grab(src, t, width, height):
        return scene(mouth=max(0.0, 1 - abs(t - 12.0) / 0.5), square=(700, 200) if abs(t - action) < 0.01 else None)
    shots = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, cam_box=CAM, grab=grab,
                                 detect=lambda image, cam_box, fullcam: FACE)
    assert abs(shots[0].t - 12.0) <= 0.2 and shots[0].parts["bouche"] >= 0.6       # l'émotion : après le pic
    assert abs(shots[0].game_t - action) < 0.01 and shots[0].game is not None       # l'action : avant
    assert shots[0].game_action is not None and abs(shots[0].game_action[0] - 745 / 1280) < 0.06
    assert shots[1].game_t == shots[0].game_t and shots[2].game_t != shots[0].game_t   # C : une autre image du jeu
    def carre(image) -> int:               # le carré blanc de l'action, côté jeu
        return int((np.asarray(image).astype(int)[:, :678].min(axis=2) > 235).sum())
    avec, _ = thumbnail.compose_landscape(shots[0].image, "", face=FACE, cam_box=CAM, game=shots[0].game,
                                          game_action=shots[0].game_action)
    sans, _ = thumbnail.compose_landscape(shots[0].image, "", face=FACE, cam_box=CAM)
    assert carre(avec) > 4000 and carre(sans) < 500
    # Sans visage, l'image retenue EST celle de l'action : rien d'autre à montrer.
    nus = thumbnail.pick_shots(Path("x.mp4"), 10.0, 2.0, 14.0, grab=grab, detect=lambda *a: None)
    assert all(s.game is None and s.game_t is None for s in nus)


def test_paysage_trois_lignes_plutot_que_des_lettres_minuscules():
    """Des mots longs à côté du visage : une troisième ligne plutôt que des lettres illisibles en petit."""
    _, layout = thumbnail.compose_landscape(scene(), "J'AI CONSTRUIT L'ESCALIER", face=FACE, cam_box=CAM)
    assert layout["lines"] == ["J'AI", "CONSTRUIT", "L'ESCALIER"] and layout["letter"] >= thumbnail.L_LETTER
    assert layout["text"][2] <= layout["junction"]
    # Le vertical reste à deux lignes au plus.
    _, vertical = thumbnail.compose_vertical(scene(), "J'AI CONSTRUIT L'ESCALIER", face=FACE, cam_box=CAM)
    assert len(vertical["lines"]) <= 2
    # Des mots courts ne passent pas sur trois lignes : deux lignes plus grosses.
    _, court = thumbnail.compose_landscape(scene(), "NON NON NON", face=FACE, cam_box=CAM)
    assert len(court["lines"]) <= 2 and court["letter"] >= 150


def test_paysage_jeu_seul_les_mots_jamais_sur_une_grande_webcam():
    """Variante C : la webcam reste à sa place dans le jeu. Même grande (40 % de l'image), même avec des mots
    longs, les mots ne la couvrent jamais : le visage du streamer y est."""
    assert thumbnail._clear_of((0, 0, 100, 100), (200, 0, 300, 50), 10) == [(0, 0, 100, 100)]      # loin : entière
    assert thumbnail._clear_of((0, 0, 800, 600), (600, 0, 900, 200), 20) == [(0, 0, 580, 600), (0, 220, 800, 600)]
    frame = scene(cam=False)
    for cam_box in ([0.55, 0.05, 0.42, 0.40], [0.03, 0.05, 0.45, 0.42], [0.50, 0.52, 0.47, 0.44], [0.03, 0.50, 0.50, 0.45]):
        x, y = cam_box[0] * 1280, cam_box[1] * 720
        face = (x + 0.35 * cam_box[2] * 1280, y + 0.2 * cam_box[3] * 720, 0.25 * cam_box[2] * 1280, 0.6 * cam_box[3] * 720)
        for text in ("NON", "J'AI CONSTRUIT L'ESCALIER", "ANTICONSTITUTIONNELLEMENT INTERMINABLE"):
            _, layout = thumbnail.compose_landscape(frame, text, face=face, cam_box=cam_box, mode="game")
            rect, cam, safe = layout["text"], layout["cam"], layout["safe"]
            assert layout["mode"] == "game" and cam is not None and rect is not None, (cam_box, text)
            assert not overlap(rect, cam) and not overlap(rect, layout["stamp"]), (cam_box, text, rect, cam)
            assert safe[0] <= rect[0] < rect[2] <= safe[2] and safe[1] <= rect[1] < rect[3] <= safe[3], (cam_box, rect)
            assert " ".join(layout["lines"]) == text
            if text == "NON":
                assert layout["letter"] >= thumbnail.L_LETTER, (cam_box, layout["letter"])


def test_paysage_face_camera_verticale():
    """Source face caméra VERTICALE (405×720) : remplir la largeur du cadre y grossirait le visage au-delà de
    l'image (175 % de la hauteur). Le visage s'arrête à 70 % de la hauteur, tête entière, les bords de la
    caméra la prolongent, et les mots restent gros, dans l'image, hors du visage."""
    vertical = np.ascontiguousarray(scene(cam=False)[:, :405])
    cas = [(vertical, (60.0, 150.0, 280.0, 380.0), 0.70),              # visage de 53 % de la hauteur, 69 % de la largeur
           (vertical, (110.0, 200.0, 180.0, 240.0), 0.70),
           (vertical, (150.0, 100.0, 90.0, 120.0), 0.55),               # petit visage : la largeur est remplie, comme avant
           (scene(cam=False), (500.0, 180.0, 220.0, 290.0), 0.55)]      # source 16:9, le cas courant : inchangé
    for frame, face, plafond in cas:
        for style in STYLES:
            image, layout = thumbnail.compose_variant(frame, "NON NON NON", style, face=face)
            visage, rect, safe = layout["face"], layout["text"], layout["safe"]
            assert image.size == (1280, 720) and layout["mode"] == "face", face
            assert 0.44 <= layout["face_height"] <= plafond + 0.005, (face, layout["face_height"])
            assert 0 <= visage[1] < visage[3] <= 720 and layout["eyes"] <= thumbnail.L_EYES_MAX, (face, visage)
            assert rect is not None and not overlap(rect, visage) and not overlap(rect, layout["stamp"]), (face, rect)
            assert safe[0] <= rect[0] < rect[2] <= safe[2] and safe[1] <= rect[1] < rect[3] <= safe[3], (face, rect)
            assert layout["letter"] >= thumbnail.L_LETTER, (face, layout["letter"])
    # Une source 16:9 en très gros plan (visage de 86 % de sa hauteur) remplit toujours le cadre : rien n'en sort.
    _, gros = thumbnail.compose_variant(scene(cam=False), "NON NON NON", STYLES[0], face=(400.0, 60.0, 480.0, 620.0))
    assert gros["face_height"] > 0.85 and 0 <= gros["face"][1] and gros["face"][3] <= 720
    assert not overlap(gros["text"], gros["face"]) and gros["letter"] >= thumbnail.L_LETTER


def test_sans_webcam_ni_visage_et_source_verticale():
    for frame in (scene(cam=False), np.ascontiguousarray(scene(cam=False)[:, :405])):      # paysage, puis 405×720
        for fmt, size in (("landscape", (1280, 720)), ("vertical", (1080, 1920))):
            for style in STYLES:
                image, layout = thumbnail.compose_variant(frame, "REGARDE ÇA", style, fmt=fmt)
                assert image.size == size and layout["face"] is None and layout["text"] is not None
                assert layout["mode"] == "game"
                if fmt == "landscape":     # le jeu plein cadre et les mots, sans vide : aucune bande unie
                    pixels = np.asarray(image).astype(int)
                    for bande in (pixels[:60], pixels[-60:], pixels[:, :60], pixels[:, -60:]):
                        assert bande.std() > 20
                    assert not overlap(layout["text"], layout["stamp"]) and layout["letter"] >= thumbnail.L_LETTER
                    assert layout["cam"] is None and layout["face_side"] is None
    # Les trois variantes sans visage : les mots à gauche, à droite au-dessus de la durée, à gauche.
    sides = [thumbnail.compose_variant(scene(cam=False), "REGARDE ÇA", style)[1]["text_side"] for style in STYLES]
    assert sides == ["left", "right", "left"]
    # Face caméra : l'image est le visage, recadrée sur lui ; les mots à l'opposé, jamais sur lui.
    image, layout = thumbnail.compose_variant(scene(), "NON", STYLES[0], face=(900.0, 200.0, 200.0, 260.0))
    assert layout["mode"] == "face" and layout["face_side"] == "right" and layout["text_side"] == "left"
    assert layout["face"] is not None and not overlap(layout["text"], layout["face"])
    assert layout["face_height"] >= 0.44 and (layout["face"][0] + layout["face"][2]) / 2 > 640
    _, gauche = thumbnail.compose_variant(scene(), "NON", STYLES[1], face=(900.0, 200.0, 200.0, 260.0))
    assert gauche["face_side"] == "left" and gauche["text_side"] == "right" and gauche["text"][3] <= gauche["stamp"][1]


def test_ancienne_interface_gardee(tmp_path, monkeypatch):
    """`pipeline.render_short` appelle encore `best_frames` puis `compose` : mêmes signatures, mêmes fichiers."""
    monkeypatch.setattr(thumbnail.ffmpeg, "grab_frame", lambda src, t, w, h: scene(shift=int(t * 40), cam=False))
    frames = thumbnail.best_frames(Path("x.mp4"), 10.0, 2.0, 14.0, count=2)
    assert len(frames) == 2 and frames[0][1].shape == (720, 1280, 3) and isinstance(frames[0][0], float)
    v, land = tmp_path / "s-miniature-1-v.jpg", tmp_path / "s-miniature-1.jpg"
    assert thumbnail.compose(frames[0][1], "Il ne fallait vraiment pas y aller…", None, v, land, 0.4) == (v, land)
    assert Image.open(v).size == (1080, 1920) and Image.open(land).size == (1280, 720)
