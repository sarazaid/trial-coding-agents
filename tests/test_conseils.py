"""Conseils dans l'application (voilaclip/conseils.py) : chaque condition de la bibliothèque est calculée sur
des données CONSTRUITES ici, jamais devinée ; puis les écrans (tableau de bord, page du short, /app/conseils)."""
import html
import statistics
from datetime import UTC, datetime, timedelta

import pytest
from conftest import login
from interdits import trouves

MAINTENANT = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
CAMERA = {"box": [0.7, 0.05, 0.25, 0.3], "face": [0.8, 0.1, 0.08, 0.14], "confidence": 0.9}
TITRE_SIMPLE = "Le saut qui change tout"          # 5 mots, 23 caractères, rien à redire
# Tout en capitales, long, 16 mots : trois conseils d'un coup sur un short à valider.
TITRE_CHARGE = "UN TITRE QUI RACONTE ABSOLUMENT TOUTE LA PARTIE DU DÉBUT À LA FIN SANS RIEN OUBLIER"


class Espace:
    """Un espace de test : de quoi y poser des vidéos, des shorts, leurs couvertures et leurs publications."""

    def __init__(self, s, nom: str = "Conseils"):
        from voilaclip import services

        self.s = s
        self.user = services.login_user(s, email=f"{nom.lower()}@example.com", name=nom)
        self.compte = self.user.account
        self.n = 0
        self.source = self.video()

    def video(self, *, camera: bool = True, jeu: str = "fortnite", il_y_a: float = 40):
        from voilaclip.models import Source

        src = Source(account_id=self.compte.id, kind="upload", status="ready", duration=3600.0, game=jeu,
                     analysis={"webcam": dict(CAMERA) if camera else None},
                     created_at=MAINTENANT - timedelta(days=il_y_a))
        self.s.add(src)
        self.s.flush()
        return src

    def short(self, titre: str = TITRE_SIMPLE, *, etat: str = "published", duree: float = 40.0,
              publie_il_y_a: float | None = 3, vues: int | None = None, reseau: str = "youtube",
              couverture: dict | None = None, miniatures: int = 3, choix: int = 0, pic: float = 0.3,
              emotion: str | None = None, visage: str | None = None, ouverture: bool = True, paroles: str = "",
              cree_il_y_a: float | None = None, source=None):
        """Un short et son moment ; `publie_il_y_a` (jours) pose sa publication, `vues` son relevé.
        `pic` : place du pic dans le moment (0 à 1). `couverture` : ce que le montage a relevé sur LA
        couverture — la première image quand le short s'ouvre dessus (`ouverture`), sinon ses miniatures."""
        from voilaclip.models import Moment, Publication, Short

        self.n += 1
        src = source or self.source
        debut, fin = 100.0 * self.n, 100.0 * self.n + 30.0
        mots = [{"w": mot, "s": debut + 1 + i, "e": debut + 1.5 + i} for i, mot in enumerate(paroles.split())]
        m = Moment(account_id=self.compte.id, source_id=src.id, start=debut, end=fin, peak=debut + 30.0 * pic,
                   score=1.0, emotion=emotion, avis={"visage": visage} if visage else {}, transcript=mots,
                   status="kept" if etat != "ready" else "proposed")
        self.s.add(m)
        self.s.flush()
        releve = couverture or {}
        thumbs = [{"landscape": f"m{i}.jpg", "vertical": f"m{i}-v.jpg", "t": debut + 5, "text": "GROS PLAN",
                   "face": True, **({} if ouverture else releve)} for i in range(miniatures)]
        variants = {"intro": {"on": False}}
        if ouverture:
            variants = {"intro": {"on": True, "image": "accroche.jpg", "seconds": 0.5,
                                  "words": releve.get("text", "GROS PLAN"), "face": releve.get("face", True),
                                  **({"mesures": releve["mesures"]} if "mesures" in releve else {})}}
        age = cree_il_y_a if cree_il_y_a is not None else (publie_il_y_a or 0) + 1
        sh = Short(account_id=self.compte.id, source_id=src.id, moment_id=m.id, status=etat, title=titre,
                   video_path=f"s{self.n}.mp4", thumbs=thumbs, thumb_choice=choix, variants=variants, duration=duree,
                   score=1.0, created_at=MAINTENANT - timedelta(days=age, minutes=-self.n))
        self.s.add(sh)
        self.s.flush()
        if etat == "published" and publie_il_y_a is not None:
            quand = MAINTENANT - timedelta(days=publie_il_y_a, minutes=-self.n)
            releve = {"viewCount": str(vues), "updated": MAINTENANT.isoformat()} if vues is not None else {}
            self.s.add(Publication(account_id=self.compte.id, short_id=sh.id, provider=reseau, status="published",
                                   title=titre, published_at=quand, scheduled_at=quand, stats=releve))
            self.s.flush()
        return sh

    def bilan(self, maintenant: datetime = MAINTENANT) -> dict:
        from voilaclip import conseils

        return conseils.mesurer(conseils.charger(self.s, self.compte, maintenant))

    def rendu(self, lang: str = "fr", maintenant: datetime = MAINTENANT) -> dict:
        from voilaclip import conseils

        return {c["id"]: c for c in conseils.pour_espace(self.s, self.compte, lang=lang, maintenant=maintenant)}


@pytest.fixture()
def espace(env):
    from voilaclip import db

    with db.session() as s:
        yield Espace(s)


def etats(bilan: dict) -> dict:
    return {cle: m.etat for cle, m in bilan.items()}


# ---------------------------------------------------------------- la bibliothèque

def test_la_bibliotheque_et_le_moteur_se_correspondent(env):
    from voilaclip import conseils, i18n

    lib = conseils.bibliotheque()
    assert len(lib) == 29 and [c["id"] for c in lib] == list(conseils.REGLES)
    for c in lib:
        assert c["famille"] in conseils.FAMILLES and 1 <= c["force"] <= 5, c["id"]
        for champ in ("condition", "source"):
            assert c[champ].strip(), (c["id"], champ)
        # Seuil, mesure et texte : des textes de l'application (six langues, contrôlés par scripts.i18n).
        assert not {"seuil", "seuil_en", "mesure_fr", "mesure_en", "texte_fr", "texte_en"} & set(c), c["id"]
        cle = f"app.espace2.conseil.{c['id']}"
        assert "{valeur}" in i18n.t(f"{cle}.mesure", "fr") and "{valeur}" in i18n.t(f"{cle}.mesure", "en"), c["id"]
        assert ("{valeur}" in i18n.t(f"{cle}.texte", "fr")) == ("{valeur}" in i18n.t(f"{cle}.texte", "en")), c["id"]
        for lang in ("fr", "en"):
            assert i18n._lookup(f"app.conseils.titre_de.{c['id']}", lang)[1] == lang, c["id"]
            for champ in ("seuil", "mesure", "texte"):
                assert i18n._lookup(f"{cle}.{champ}", lang)[1] == lang, (c["id"], champ, lang)
            texte = i18n.t(f"{cle}.texte", lang) + " " + i18n.t(f"{cle}.mesure", lang)
            assert trouves(texte, lang) == [], c["id"]   # aucun fournisseur
    # Chaque raison « pas encore mesurable » que le moteur peut donner a son texte, fr et en.
    import inspect
    import re

    raisons = set(re.findall(r'_manque\("([a-z0-9_]+)"', inspect.getsource(conseils)))
    assert len(raisons) >= 15
    for raison in raisons:
        for lang in ("fr", "en"):
            assert i18n._lookup(f"app.conseils.manque.{raison}", lang)[1] == lang, raison
    # Les conseils d'un short seul ont leur propre texte, avec la même valeur de part et d'autre.
    for conseil_id in ("titre_long", "titre_trop_de_mots", "emoji_trop", "hashtags_dans_titre", "capitales",
                       "nom_du_duo", "visage_petit", "couverture_sans_visage", "visage_en_bas", "accroche_longue",
                       "couverture_sombre", "ouverture_tardive", "short_trop_court", "short_trop_long",
                       "gagnant_chez_toi"):
        fr, en = (i18n._lookup(f"app.conseils.short.{conseil_id}", lang)[0] for lang in ("fr", "en"))
        assert isinstance(fr, str) and isinstance(en, str) and ("{valeur}" in fr) == ("{valeur}" in en), conseil_id


def test_mesures_d_un_titre_comme_dans_l_etude(env):
    from voilaclip.conseils import mesurer_titre

    t = mesurer_titre("IL SORT DE NULLE PART !! 😱😂 #fortnite #clutch")
    assert (t["caracteres"], t["mots"], t["emojis"], t["hashtags"]) == (len("IL SORT DE NULLE PART !! 😱😂"), 5, 2, 2)
    assert t["exclamation"] and t["capitales"]
    t = mesurer_titre("Le fou rire que personne n'attendait")
    assert (t["mots"], t["emojis"], t["hashtags"], t["exclamation"], t["capitales"]) == (6, 0, 0, False, False)
    assert t["reaction"] and not mesurer_titre(TITRE_SIMPLE)["reaction"]
    assert not mesurer_titre("GG")["capitales"]            # moins de cinq lettres : pas « tout en capitales »
    assert mesurer_titre("")["mots"] == 0


# ---------------------------------------------------------------- rien n'est deviné

def test_un_espace_vide_n_a_aucun_conseil_et_aucun_bon_point(env):
    from voilaclip import conseils, db, services

    with db.session() as s:
        compte = services.login_user(s, email="vide@example.com", name="Vide").account
        bilan = conseils.mesurer(conseils.charger(s, compte, MAINTENANT))
        assert set(etats(bilan).values()) == {conseils.NON_MESURABLE}
        rendu = conseils.pour_espace(s, compte, maintenant=MAINTENANT)
        assert conseils.a_montrer(rendu) == [] and all(c["manque"] and not c["texte"] for c in rendu)
        assert conseils.compte(rendu) == {"a_faire": 0, "ranges": 0, "bon": 0, "non_mesurable": 29}
        # Sans aucune vidéo analysée, on ne dit pas « aucune caméra détectée dans tes vidéos » : on ne sait pas.
        assert bilan["couverture_sans_visage"].manque == "couvertures"


def test_avant_cinq_shorts_publies_les_titres_ne_sont_pas_juges(espace):
    from voilaclip import conseils

    for _ in range(4):
        espace.short("UN TITRE BEAUCOUP TROP LONG !!! #a #b #c " * 2)
    bilan = espace.bilan()
    for cle in ("titre_long", "titre_trop_de_mots", "titre_un_mot", "exclamation", "emoji_absent", "emoji_trop",
                "hashtags_dans_titre", "capitales", "nom_du_jeu", "short_trop_court", "short_trop_long", "silence"):
        assert (bilan[cle].etat, bilan[cle].manque, bilan[cle].besoin, bilan[cle].acquis) == (
            conseils.NON_MESURABLE, "publies", 5, 4), cle
    assert bilan["trop_tot_pour_juger"].etat == conseils.A_FAIRE and bilan["trop_tot_pour_juger"].valeur == 4
    espace.short("UN TITRE BEAUCOUP TROP LONG !!! #a #b #c " * 2)
    assert espace.bilan()["titre_long"].etat == conseils.A_FAIRE


# ---------------------------------------------------------------- titres

def test_titres_mesures_sur_les_shorts_publies(espace):
    from voilaclip import conseils

    mauvais = ["CE TITRE EST VRAIMENT BEAUCOUP TROP LONG POUR ÊTRE LU D'UN COUP D'ŒIL SUR UN TÉLÉPHONE !!! 😱😂 #a #b #c",
               "ENCORE UN TITRE QUI N'EN FINIT PAS ET QUI RACONTE TOUTE LA PARTIE AU LIEU DU MOMENT !!! 😱😂 #a #b #c"]
    for i in range(6):
        espace.short(mauvais[i % 2])
    bilan = espace.bilan()
    mesures = [conseils.mesurer_titre(mauvais[i % 2]) for i in range(6)]
    assert bilan["titre_long"].etat == conseils.A_FAIRE
    assert bilan["titre_long"].valeur == round(statistics.fmean(m["caracteres"] for m in mesures)) > 60
    assert (bilan["titre_trop_de_mots"].etat, bilan["titre_trop_de_mots"].valeur) == (conseils.A_FAIRE, 100)
    assert (bilan["exclamation"].etat, bilan["exclamation"].valeur) == (conseils.A_FAIRE, 100)
    assert (bilan["emoji_trop"].etat, bilan["emoji_trop"].valeur) == (conseils.A_FAIRE, 2.0)
    assert (bilan["hashtags_dans_titre"].etat, bilan["hashtags_dans_titre"].valeur) == (conseils.A_FAIRE, 3.0)
    assert (bilan["capitales"].etat, bilan["capitales"].valeur) == (conseils.A_FAIRE, 100)
    assert (bilan["emoji_absent"].etat, bilan["emoji_absent"].valeur) == (conseils.BON, 100)
    assert (bilan["titre_un_mot"].etat, bilan["titre_un_mot"].valeur) == (conseils.BON, 0)


def test_bons_titres_et_fenetre_des_vingt_derniers(espace):
    from voilaclip import conseils

    for _ in range(5):                                   # anciens, mauvais : hors de la fenêtre
        espace.short("TROP LONG !!! " * 8, publie_il_y_a=200)
    for i in range(20):                                  # les vingt derniers : sobres, un émoji une fois sur deux
        espace.short(TITRE_SIMPLE + (" 😂" if i % 2 else ""), publie_il_y_a=1 + i)
    bilan = espace.bilan()
    for cle in ("titre_long", "titre_trop_de_mots", "titre_un_mot", "exclamation", "emoji_absent", "emoji_trop",
                "hashtags_dans_titre", "capitales"):
        assert bilan[cle].etat == conseils.BON, cle
    # Un titre sur deux porte un émoji : 23 et 25 caractères, 24 en moyenne.
    assert bilan["titre_long"].valeur == 24 and bilan["emoji_absent"].valeur == 50
    assert bilan["trop_tot_pour_juger"].etat == conseils.BON and bilan["trop_tot_pour_juger"].valeur == 25


def test_titres_d_un_mot_sans_emoji_et_nom_du_jeu(espace):
    from voilaclip import conseils

    for titre in ("Fortnite", "Clutch Fortnite", "Fortnite fail", "Oups", "Fortnite encore", TITRE_SIMPLE):
        espace.short(titre)
    bilan = espace.bilan()
    assert (bilan["titre_un_mot"].etat, bilan["titre_un_mot"].valeur) == (conseils.A_FAIRE, 83)   # 5 titres sur 6
    assert (bilan["emoji_absent"].etat, bilan["emoji_absent"].valeur) == (conseils.A_FAIRE, 0)
    assert (bilan["nom_du_jeu"].etat, bilan["nom_du_jeu"].valeur) == (conseils.A_FAIRE, 67)       # 4 titres sur 6


def test_nom_du_jeu_sans_jeu_renseigne_n_est_pas_mesurable(espace):
    from voilaclip import conseils

    inconnu = espace.video(jeu="generic")
    for _ in range(6):
        espace.short("Fortnite partout", source=inconnu)
    m = espace.bilan()["nom_du_jeu"]
    assert (m.etat, m.manque, m.besoin, m.acquis) == (conseils.NON_MESURABLE, "jeu", 5, 0)


def test_titre_traduit_demande_youtube_relie_et_dix_shorts(espace):
    from voilaclip import conseils, services

    for _ in range(10):
        espace.short()
    assert espace.bilan()["titre_traduit"].manque == "youtube"
    services.upsert_connection(espace.s, espace.compte.id, "youtube", "UC1", "Ma chaîne", {})
    m = espace.bilan()["titre_traduit"]
    assert (m.etat, m.valeur) == (conseils.A_FAIRE, 10)
    autre = Espace(espace.s, "Tiktokeur")                # publié ailleurs que sur YouTube : pas concerné
    services.upsert_connection(espace.s, autre.compte.id, "youtube", "UC2", "Autre", {})
    for _ in range(10):
        autre.short(reseau="tiktok")
    m = autre.bilan()["titre_traduit"]
    assert (m.etat, m.manque, m.besoin, m.acquis) == (conseils.NON_MESURABLE, "publies_youtube", 10, 0)


def test_reaction_et_duo_lus_dans_les_moments_gardes(espace):
    from voilaclip import conseils

    assert espace.bilan()["nom_du_duo"].manque == "duos"             # pas de liste : rien n'est deviné
    for i in range(5):
        espace.short(TITRE_SIMPLE, etat="approved", publie_il_y_a=None, cree_il_y_a=2 + i, emotion="drole",
                     paroles="non mais regarde Zorglub il a sauté" if i < 3 else "rien de spécial")
    bilan = espace.bilan()
    assert (bilan["reaction_dans_titre"].etat, bilan["reaction_dans_titre"].mesure) == (conseils.A_FAIRE, 0)
    espace.compte.settings = {**(espace.compte.settings or {}), "duos": ["@zorglub", "Autre"]}
    m = espace.bilan()["nom_du_duo"]
    assert (m.etat, m.valeur, m.mesure) == (conseils.A_FAIRE, "zorglub", 3)
    # Un titre qui nomme la réaction, un titre qui nomme le duo : les deux conseils tombent.
    espace.short("Le fou rire avec Zorglub", etat="approved", publie_il_y_a=None, cree_il_y_a=1, emotion="drole",
                 paroles="Zorglub arrête")
    bilan = espace.bilan()
    assert (bilan["reaction_dans_titre"].etat, bilan["reaction_dans_titre"].mesure) == (conseils.BON, 1)
    assert bilan["nom_du_duo"].mesure == 3                           # ce short-là le nomme : il ne compte pas
    # Trop peu de moments à forte émotion : pas mesurable.
    autre = Espace(espace.s, "Calme")
    for _ in range(5):
        autre.short(etat="approved", publie_il_y_a=None, cree_il_y_a=3, emotion="aucune")
    m = autre.bilan()["reaction_dans_titre"]
    assert (m.etat, m.manque, m.acquis) == (conseils.NON_MESURABLE, "moments_forts", 0)


# ---------------------------------------------------------------- couvertures

def test_couvertures_mesurees(espace):
    from voilaclip import conseils

    mesures = {"face_w": 0.15, "face_cy": 0.8, "luma": 41.0}
    for _ in range(6):
        espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=2,
                     couverture={"text": "REGARDE BIEN CE QUI VA SE PASSER", "mesures": mesures})
    bilan = espace.bilan()
    assert (bilan["visage_petit"].etat, bilan["visage_petit"].valeur) == (conseils.A_FAIRE, 15)
    assert (bilan["visage_en_bas"].etat, bilan["visage_en_bas"].valeur) == (conseils.A_FAIRE, 100)
    assert (bilan["couverture_sombre"].etat, bilan["couverture_sombre"].valeur) == (conseils.A_FAIRE, 41)
    assert (bilan["accroche_longue"].etat, bilan["accroche_longue"].valeur) == (conseils.A_FAIRE, 7.0)
    assert (bilan["couverture_sans_visage"].etat, bilan["couverture_sans_visage"].valeur) == (conseils.BON, 0)


def test_bonnes_couvertures_et_seule_la_miniature_choisie_compte(espace):
    from voilaclip import conseils

    for _ in range(6):
        sh = espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=2, choix=1, ouverture=False,
                          couverture={"text": "GROS PLAN", "mesures": {"face_w": 0.15, "face_cy": 0.8, "luma": 30.0}})
        thumbs = [dict(t) for t in sh.thumbs]            # la miniature CHOISIE (n° 1) est bonne, les autres non
        thumbs[1] = {**thumbs[1], "mesures": {"face_w": 0.31, "face_cy": 0.28, "luma": 96.0}}
        sh.thumbs = thumbs
    bilan = espace.bilan()
    assert (bilan["visage_petit"].etat, bilan["visage_petit"].valeur) == (conseils.BON, 31)
    assert (bilan["visage_en_bas"].etat, bilan["visage_en_bas"].valeur) == (conseils.BON, 0)
    assert (bilan["couverture_sombre"].etat, bilan["couverture_sombre"].valeur) == (conseils.BON, 96)
    assert (bilan["accroche_longue"].etat, bilan["accroche_longue"].valeur) == (conseils.BON, 2.0)


def test_couvertures_sans_mesure_pas_encore_mesurable(espace):
    """Les shorts montés avant la mesure des couvertures n'ont ni largeur de visage ni luminance : rien n'est dit."""
    from voilaclip import conseils

    for _ in range(8):
        espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=2)
    bilan = espace.bilan()
    for cle in ("visage_petit", "visage_en_bas", "couverture_sombre"):
        assert (bilan[cle].etat, bilan[cle].manque, bilan[cle].besoin, bilan[cle].acquis) == (
            conseils.NON_MESURABLE, "mesure_couverture", 5, 0), cle
    assert bilan["accroche_longue"].etat == conseils.BON             # l'accroche, elle, est connue depuis toujours
    assert bilan["sous_titres_coupes"].manque == "sous_titres"       # cette donnée n'existe nulle part


def test_couverture_sans_visage_et_camera(espace):
    from voilaclip import conseils

    for i in range(6):
        espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=2, couverture={"face": i < 2})
    m = espace.bilan()["couverture_sans_visage"]
    assert (m.etat, m.valeur) == (conseils.A_FAIRE, 67)              # 4 couvertures sur 6 sans visage
    # Sans caméra dans les vidéos, le conseil ne s'applique pas ; « pas de caméra » demande 5 vidéos analysées.
    sans = Espace(espace.s, "Sanscam")
    sans.source.analysis = {"webcam": None}
    for _ in range(6):
        sans.short(etat="ready", publie_il_y_a=None, cree_il_y_a=2, couverture={"face": False})
    bilan = sans.bilan()
    assert bilan["couverture_sans_visage"].manque == "camera"
    assert (bilan["pas_de_camera"].manque, bilan["pas_de_camera"].besoin, bilan["pas_de_camera"].acquis) == ("videos", 5, 1)
    for _ in range(4):
        sans.video(camera=False, il_y_a=10)
    m = sans.bilan()["pas_de_camera"]
    assert (m.etat, m.valeur) == (conseils.A_FAIRE, 0)
    sans.video(camera=True, il_y_a=1)                                # la dernière vidéo a une caméra
    m = sans.bilan()["pas_de_camera"]
    assert (m.etat, m.valeur) == (conseils.BON, 1)
    en_cours = sans.video(il_y_a=0)                                  # une vidéo pas encore analysée ne compte pas
    en_cours.analysis = {}
    assert sans.bilan()["pas_de_camera"].valeur == 1


def test_expression_neutre_et_miniature_par_defaut(espace):
    from voilaclip import conseils

    for i in range(20):
        espace.short(etat="approved", publie_il_y_a=None, cree_il_y_a=1 + i,
                     visage="neutre" if i % 5 else "joie")
    bilan = espace.bilan()
    assert (bilan["expression_neutre"].etat, bilan["expression_neutre"].valeur) == (conseils.A_FAIRE, 80)
    assert (bilan["miniature_par_defaut"].etat, bilan["miniature_par_defaut"].valeur) == (conseils.A_FAIRE, 20)
    espace.short(etat="approved", publie_il_y_a=None, cree_il_y_a=0, choix=2, visage="joie")
    bilan = espace.bilan()
    assert (bilan["miniature_par_defaut"].etat, bilan["miniature_par_defaut"].valeur) == (conseils.BON, 19)
    espace.compte.settings = {**(espace.compte.settings or {}), "expressions": False}
    assert espace.bilan()["expression_neutre"].manque == "emotions"  # lecture coupée : rien n'est lu
    peu = Espace(espace.s, "Peu")
    for _ in range(19):
        peu.short(etat="approved", publie_il_y_a=None, cree_il_y_a=2)
    m = peu.bilan()["miniature_par_defaut"]
    assert (m.etat, m.manque, m.besoin, m.acquis) == (conseils.NON_MESURABLE, "shorts_gardes", 20, 19)
    assert peu.bilan()["expression_neutre"].manque == "visages_lus"  # aucun visage lu : pas « neutre » pour autant


def test_une_couverture_choisie_dans_un_post_n_est_pas_la_miniature_par_defaut(espace):
    """La couverture se choisit aussi post par post (`Post.cover`, noté dans `Post.edited`) : `Short.thumb_choice`
    reste alors à 0, et dire « tu gardes toujours la première miniature » serait faux."""
    from voilaclip import conseils
    from voilaclip.models_posts import Post

    shorts = [espace.short(etat="approved", publie_il_y_a=None, cree_il_y_a=1 + i) for i in range(20)]
    assert espace.bilan()["miniature_par_defaut"].etat == conseils.A_FAIRE
    espace.s.add(Post(account_id=espace.compte.id, short_id=shorts[3].id, network="tiktok",
                      cover={"thumb": 2}, edited=["cover"]))
    espace.s.add(Post(account_id=espace.compte.id, short_id=shorts[4].id, network="youtube",
                      cover={"thumb": 0}, edited=["title"]))        # titre corrigé, couverture laissée : ne compte pas
    espace.s.flush()
    m = espace.bilan()["miniature_par_defaut"]
    assert (m.etat, m.valeur) == (conseils.BON, 19)


def test_une_camera_reglee_a_la_main_vaut_camera(espace):
    from voilaclip import conseils

    espace.source.analysis = {"webcam": None}
    for _ in range(4):
        espace.video(camera=False, il_y_a=10)
    assert espace.bilan()["pas_de_camera"].etat == conseils.A_FAIRE
    espace.compte.settings = {**(espace.compte.settings or {}), "webcam_box": [0.7, 0.05, 0.25, 0.3]}
    m = espace.bilan()["pas_de_camera"]
    assert (m.etat, m.valeur) == (conseils.BON, 5)


# ---------------------------------------------------------------- montage, rythme, résultats

def test_ouverture_tardive_et_durees(espace):
    from voilaclip import conseils

    for i in range(6):
        espace.short(duree=12.0 if i < 4 else 95.0, pic=0.8, ouverture=i >= 4)
    bilan = espace.bilan()
    assert (bilan["ouverture_tardive"].etat, bilan["ouverture_tardive"].valeur) == (conseils.A_FAIRE, 67)
    assert (bilan["short_trop_court"].etat, bilan["short_trop_court"].valeur) == (conseils.A_FAIRE, 12)
    assert (bilan["short_trop_long"].etat, bilan["short_trop_long"].valeur) == (conseils.A_FAIRE, 33)
    bien = Espace(espace.s, "Bien")
    for _ in range(6):
        bien.short(duree=44.0, pic=0.8, ouverture=True)    # le pic est tard, mais la première image l'annonce
    bilan = bien.bilan()
    assert (bilan["ouverture_tardive"].etat, bilan["ouverture_tardive"].valeur) == (conseils.BON, 0)
    assert (bilan["short_trop_court"].etat, bilan["short_trop_court"].valeur) == (conseils.BON, 44)
    assert (bilan["short_trop_long"].etat, bilan["short_trop_long"].valeur) == (conseils.BON, 0)


def test_rythme_et_silence(espace):
    from voilaclip import conseils

    for i in range(5):
        espace.short(publie_il_y_a=45 + i)
    for _ in range(3):
        espace.short(etat="approved", publie_il_y_a=None, cree_il_y_a=2)
    bilan = espace.bilan()
    assert (bilan["silence"].etat, bilan["silence"].valeur) == (conseils.A_FAIRE, 44)      # dernier short : 45 j − 1 min
    assert (bilan["rythme_faible"].etat, bilan["rythme_faible"].valeur) == (conseils.A_FAIRE, 3)
    for i in range(8):                                    # deux par semaine sur quatre semaines : plus rien à dire
        espace.short(publie_il_y_a=1 + 3 * i)
    bilan = espace.bilan()
    assert (bilan["silence"].etat, bilan["silence"].valeur) == (conseils.BON, 0)
    assert (bilan["rythme_faible"].etat, bilan["rythme_faible"].valeur) == (conseils.BON, 3)


def test_un_short_programme_sur_youtube_n_est_pas_encore_publie(espace):
    """Programmé sur YouTube, un short est noté « publié » à sa date À VENIR (pipeline.publish) : il ne compte
    ni comme publié, ni dans le rythme, tant que cette date n'est pas passée."""
    from voilaclip import conseils

    for i in range(5):
        espace.short(publie_il_y_a=40 + i)
    espace.short("Programmé pour après-demain", publie_il_y_a=-2, cree_il_y_a=1)
    donnees = conseils.charger(espace.s, espace.compte, MAINTENANT)
    assert len(donnees.publies) == 5 and all(p.derniere <= MAINTENANT for p in donnees.publies)
    bilan = espace.bilan()
    assert (bilan["silence"].etat, bilan["silence"].valeur) == (conseils.A_FAIRE, 39)    # jamais « −2 jours »
    assert bilan["trop_tot_pour_juger"].valeur == 5
    # Sa date passée, il compte.
    plus_tard = conseils.charger(espace.s, espace.compte, MAINTENANT + timedelta(days=3))
    assert len(plus_tard.publies) == 6


def test_une_regle_en_panne_ne_fait_tomber_ni_les_autres_ni_la_page(espace, monkeypatch):
    from voilaclip import conseils

    for _ in range(6):
        espace.short(duree=12.0)

    def casse(d):
        raise TypeError("donnée d'un ancien format")

    monkeypatch.setitem(conseils.REGLES, "titre_long", casse)
    fr, en = espace.rendu("fr"), espace.rendu("en")
    assert fr["titre_long"]["etat"] == conseils.NON_MESURABLE
    assert fr["titre_long"]["manque"] == "Ce conseil n'a pas pu être calculé pour l'instant."
    assert en["titre_long"]["manque"] == "This tip could not be worked out for now."
    assert fr["short_trop_court"]["etat"] == conseils.A_FAIRE and len(fr) == 29     # les autres sont calculés


def test_premiere_image_le_lien_mene_la_ou_elle_se_remet(espace):
    """Réglage de l'espace déjà actif (cas par défaut) : la première image a été coupée short par short, le
    lien ouvre donc un short à corriger ; réglage coupé : le lien ouvre les réglages."""
    for _ in range(4):
        espace.short(pic=0.8, ouverture=False)
    a_corriger = espace.short(etat="approved", publie_il_y_a=None, cree_il_y_a=1, pic=0.8, ouverture=False)
    espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=0.5, pic=0.2, ouverture=False)   # pic tôt : pas lui
    lien = espace.rendu("fr")["ouverture_tardive"]["lien"]
    assert lien == {"href": f"/app/shorts/{a_corriger.id}#accroche", "texte": "Activer la première image"}
    espace.compte.settings = {**(espace.compte.settings or {}), "premiere_image": False}
    assert espace.rendu("fr")["ouverture_tardive"]["lien"]["href"] == "/app/reglages"


def test_vues_un_short_porte_tout_et_gagnant(espace):
    from voilaclip import conseils

    for i in range(20):
        espace.short(f"Short ordinaire {i}", publie_il_y_a=10 + i, vues=100)
    bilan = espace.bilan()
    assert (bilan["un_short_porte_tout"].etat, bilan["un_short_porte_tout"].valeur) == (conseils.BON, 10)
    assert (bilan["gagnant_chez_toi"].etat, bilan["gagnant_chez_toi"].mesure) == (conseils.BON, 1.0)
    vedette = espace.short("Le clutch impossible", publie_il_y_a=9, vues=4000)
    espace.short("Trop récent pour compter", publie_il_y_a=2, vues=90000)       # moins de 7 jours : pas encore jugé
    bilan = espace.bilan()
    m = bilan["gagnant_chez_toi"]
    assert (m.etat, m.valeur, m.mesure, m.short_id) == (conseils.A_FAIRE, "Le clutch impossible", 40.0, vedette.id)
    # 22 shorts mesurés : les 3 plus vus (10 %, arrondi au-dessus) font 94 100 vues sur 96 000.
    assert (bilan["un_short_porte_tout"].etat, bilan["un_short_porte_tout"].valeur) == (conseils.A_FAIRE, 98)


def test_sans_vues_relevees_les_resultats_ne_sont_pas_mesurables(espace):
    from voilaclip import conseils

    for i in range(22):
        espace.short(publie_il_y_a=10 + i, vues=None if i < 15 else 50)
    bilan = espace.bilan()
    assert (bilan["un_short_porte_tout"].manque, bilan["un_short_porte_tout"].acquis) == ("vues", 7)
    assert (bilan["gagnant_chez_toi"].manque, bilan["gagnant_chez_toi"].acquis) == ("vues_7_jours", 7)
    assert bilan["un_short_porte_tout"].etat == conseils.NON_MESURABLE


# ---------------------------------------------------------------- rendu, classement, « J'ai compris »

def test_chaque_conseil_rendu_porte_sa_valeur_dans_les_deux_langues(espace):
    from voilaclip import conseils

    for _ in range(6):
        espace.short("TROP DE HASHTAGS ICI 😱😂😭 #a #b #c", duree=12.0)
    for _ in range(3):
        espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=1)
    fr, en = espace.rendu("fr"), espace.rendu("en")
    assert fr["emoji_trop"]["texte"].startswith("Tu mets 3 émojis par titre en moyenne.")
    assert en["emoji_trop"]["texte"].startswith("You use 3 emojis per title on average.")
    assert fr["emoji_trop"]["mesure"] == "émojis par titre, en moyenne : 3" and fr["emoji_trop"]["seuil"] == "≥ 2"
    assert not [c["id"] for c in (*fr.values(), *en.values()) if ">=" in c["seuil"]]
    assert fr["short_trop_court"]["texte"].startswith("Tes shorts durent 12 secondes en médiane.")
    assert en["short_trop_court"]["mesure"] == "median length of your shorts: 12 s"
    assert en["short_trop_court"]["seuil"] == "< 20 s" and fr["short_trop_court"]["seuil"] == "< 20 s"
    # Un conseil sans {valeur} dans son texte montre quand même sa mesure.
    assert "{valeur}" not in fr["capitales"]["texte"] and fr["capitales"]["mesure"] == "titres tout en capitales : 100 %"
    # Bon : la mesure, pas le texte du conseil ; pas encore mesurable : ce qui manque, en clair.
    assert fr["titre_long"]["etat"] == "bon" and fr["titre_long"]["texte"] == "" and fr["titre_long"]["mesure"]
    assert fr["un_short_porte_tout"]["manque"] == "Il faut les vues relevées de 20 shorts publiés ; tu en as 0."
    assert en["un_short_porte_tout"]["manque"] == "It takes the collected views of 20 published shorts; you have 0."
    for rendu, lang in ((fr, "fr"), (en, "en")):
        for c in rendu.values():
            assert "{" not in c["texte"] + c["mesure"] + c["manque"], (lang, c["id"])
            assert c["titre"] and not c["titre"].startswith("app."), (lang, c["id"])
    # Un lien pour agir : le short à valider pour un conseil de titre, le calendrier, les statistiques…
    a_valider = next(sh for sh in conseils.charger(espace.s, espace.compte, MAINTENANT).shorts if sh.status == "ready")
    assert fr["emoji_trop"]["lien"] == {"href": f"/app/shorts/{a_valider.id}#post", "texte": "Revoir le titre d'un short"}
    assert fr["trop_tot_pour_juger"]["lien"]["href"] == "/app/tableau-de-bord"
    assert en["short_trop_court"]["lien"]["texte"] == "Adjust a short's cut"
    assert conseils.nombre(2.5, "fr") == "2,5" and conseils.nombre(2.5, "en") == "2.5" and conseils.nombre(3.0) == "3"


def test_les_plus_utiles_d_abord_et_j_ai_compris_range_pour_l_espace(espace):
    from voilaclip import conseils

    for _ in range(6):
        espace.short("TROP DE HASHTAGS ICI 😱😂😭 #a #b #c", duree=12.0)
    rendu = conseils.pour_espace(espace.s, espace.compte, maintenant=MAINTENANT)
    montres = conseils.a_montrer(rendu)
    forces = [c["force"] for c in montres]
    assert forces == sorted(forces, reverse=True) and len(montres) > 3
    premier = montres[0]["id"]
    assert conseils.ranger(espace.compte, premier, MAINTENANT) is True
    assert conseils.ranger(espace.compte, "inconnu", MAINTENANT) is False
    apres = conseils.pour_espace(espace.s, espace.compte, maintenant=MAINTENANT)
    assert premier not in [c["id"] for c in conseils.a_montrer(apres)]
    range_ = next(c for c in apres if c["id"] == premier)
    assert range_["range"] and range_["etat"] == "a_faire" and range_["range_le"] == MAINTENANT
    assert conseils.compte(apres)["ranges"] == 1
    # Trente jours plus tard, la condition est toujours vraie : le conseil revient.
    plus_tard = MAINTENANT + timedelta(days=31)
    assert premier in [c["id"] for c in conseils.a_montrer(
        conseils.pour_espace(espace.s, espace.compte, maintenant=plus_tard))]
    assert conseils.range_le(espace.compte.settings, premier, plus_tard) is None
    # « Remettre » le ressort tout de suite ; un conseil d'information, lui, reste rangé.
    assert conseils.remettre(espace.compte, premier) is True and conseils.remettre(espace.compte, premier) is False
    assert conseils.ranger(espace.compte, "titre_traduit", MAINTENANT)
    assert conseils.range_le(espace.compte.settings, "titre_traduit", MAINTENANT + timedelta(days=400)) == MAINTENANT
    # Les autres réglages de l'espace ne bougent pas.
    espace.compte.settings = {**espace.compte.settings, "game": "fortnite"}
    conseils.ranger(espace.compte, premier, MAINTENANT)
    assert espace.compte.settings["game"] == "fortnite" and set(espace.compte.settings["conseils"]["ranges"]) == {
        premier, "titre_traduit"}


# ---------------------------------------------------------------- conseils d'un short

def test_conseils_propres_a_un_short(espace):
    from voilaclip import conseils

    net = espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=1,
                       couverture={"mesures": {"face_w": 0.3, "face_cy": 0.3, "luma": 95.0}})
    assert conseils.mesurer_short(espace.s, net, espace.compte) == []            # rien à redire : rien n'est dit
    titre = TITRE_CHARGE + " 😱😂 #a #b"
    t = conseils.mesurer_titre(titre)
    assert t["caracteres"] > 60 and t["mots"] == 16
    charge = espace.short(titre, etat="ready", publie_il_y_a=None, cree_il_y_a=1, duree=9.0, pic=0.9, ouverture=False,
                          couverture={"text": "UN DEUX TROIS QUATRE CINQ", "face": False,
                                      "mesures": {"face_w": 0.12, "face_cy": 0.9, "luma": 33.4}})
    trouves_ = dict(conseils.mesurer_short(espace.s, charge, espace.compte))
    assert trouves_ == {"titre_long": t["caracteres"], "titre_trop_de_mots": 16, "emoji_trop": 2, "hashtags_dans_titre": 2,
                        "capitales": None, "couverture_sans_visage": None, "visage_petit": 12, "visage_en_bas": None,
                        "accroche_longue": 5, "couverture_sombre": 33, "ouverture_tardive": None,
                        "short_trop_court": 9}
    rendus = {c["id"]: c for c in conseils.pour_short(espace.s, charge, "fr")}
    assert rendus["titre_long"]["texte"].startswith(f"Ce titre fait {t['caracteres']} caractères.")
    assert rendus["visage_petit"]["texte"].startswith("Sur cette couverture, ton visage occupe 12 % de la largeur.")
    assert rendus["ouverture_tardive"]["ancre"] == "#accroche" and rendus["titre_long"]["ancre"] == "#post"
    assert conseils.pour_short(espace.s, charge, "en")[0]["texte"].startswith(
        f"This title is {t['caracteres']} characters long.")
    assert all("{" not in c["texte"] for lang in ("fr", "en") for c in conseils.pour_short(espace.s, charge, lang))
    long_ = espace.short(etat="approved", publie_il_y_a=None, cree_il_y_a=1, duree=120.0)
    assert dict(conseils.mesurer_short(espace.s, long_, espace.compte)) == {"short_trop_long": 120}
    refuse = espace.short("TROP LONG " * 10, etat="rejected", publie_il_y_a=None, cree_il_y_a=1)
    assert conseils.mesurer_short(espace.s, refuse, espace.compte) == []         # un short refusé n'a plus de conseil
    # Le titre relu est celui du post YouTube quand il existe.
    from voilaclip.models_posts import Post
    espace.s.add(Post(account_id=espace.compte.id, short_id=net.id, network="youtube",
                      title="Un titre de post beaucoup, beaucoup trop long pour tenir sur une seule ligne de téléphone"))
    espace.s.flush()
    assert [c for c, _ in conseils.mesurer_short(espace.s, net, espace.compte)] == ["titre_long", "titre_trop_de_mots"]
    assert conseils.mesurer_short(espace.s, net, espace.compte, reseau="tiktok") == []    # pas de titre sur TikTok


def test_la_couverture_lue_est_la_premiere_image_sauf_choix_du_post(espace):
    """Un short qui s'ouvre sur sa première image la propose comme couverture : c'est elle qui est mesurée.
    Si le post a choisi une miniature, c'est cette miniature."""
    from voilaclip import conseils
    from voilaclip.models_posts import Post

    sh = espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=1,
                      couverture={"text": "GROS PLAN", "mesures": {"face_w": 0.3, "face_cy": 0.3, "luma": 95.0}})
    thumbs = [dict(t) for t in sh.thumbs]
    thumbs[2] = {**thumbs[2], "text": "UN DEUX TROIS QUATRE CINQ SIX", "mesures": {"face_w": 0.1, "face_cy": 0.3, "luma": 20.0}}
    sh.thumbs = thumbs
    assert conseils.couverture_choisie(sh)["mesures"]["face_w"] == 0.3
    assert conseils.mesurer_short(espace.s, sh, espace.compte) == []
    post = Post(account_id=espace.compte.id, short_id=sh.id, network="youtube", title=TITRE_SIMPLE,
                cover={"thumb": 2, "t": 1.0})
    espace.s.add(post)
    espace.s.flush()
    assert dict(conseils.mesurer_short(espace.s, sh, espace.compte)) == {
        "visage_petit": 10, "accroche_longue": 6, "couverture_sombre": 20}
    post.cover = {"thumb": conseils.PREMIERE_IMAGE, "t": 0.0}
    espace.s.flush()
    assert conseils.mesurer_short(espace.s, sh, espace.compte) == []
    # Une première image montée avant la mesure : la couverture n'est pas mesurable, la miniature n'est pas lue à sa place.
    ancien = espace.short(etat="ready", publie_il_y_a=None, cree_il_y_a=1)
    assert conseils.couverture_choisie(ancien).get("mesures") is None
    from voilaclip import posts
    assert conseils.PREMIERE_IMAGE == posts.INTRO_COVER


def test_un_short_publie_ne_recoit_que_la_bonne_nouvelle(espace):
    from voilaclip import conseils

    for i in range(12):
        espace.short("TROP LONG " * 10, publie_il_y_a=10 + i, vues=100)
    vedette = espace.short("TROP LONG " * 10, publie_il_y_a=8, vues=700)
    assert conseils.mesurer_short(espace.s, vedette, espace.compte, MAINTENANT) == [("gagnant_chez_toi", 7.0)]
    ordinaire = conseils.charger(espace.s, espace.compte, MAINTENANT).publies[-1].short
    assert conseils.mesurer_short(espace.s, ordinaire, espace.compte, MAINTENANT) == []
    texte = conseils.pour_short(espace.s, vedette, "fr", MAINTENANT)[0]["texte"]
    assert texte.startswith("Ce short fait 7 fois ton score habituel.")


# ---------------------------------------------------------------- la mesure des couvertures au montage

def test_mesures_d_une_couverture(env):
    from PIL import Image

    from voilaclip.media import thumbnail

    image = Image.new("RGB", (1080, 1920), (128, 128, 128))
    avec = thumbnail.cover_measures(image, {"size": (1080, 1920), "face": (378, 384, 702, 768)})
    assert avec == {"face_w": 0.3, "face_cy": 0.3, "luma": 128.0}
    sans = thumbnail.cover_measures(Image.new("RGB", (1080, 1920), (0, 0, 0)), {"size": (1080, 1920), "face": None})
    assert sans == {"face_w": None, "face_cy": None, "luma": 0.0}


# ---------------------------------------------------------------- écrans

def _compte_de(nom: str):
    from voilaclip import db
    from voilaclip.models import User

    with db.session() as s:
        return s.query(User).filter(User.name == nom).one().account_id


def _remplir(nom: str) -> dict:
    """Six shorts publiés aux titres chargés et trois à valider, dans l'espace de la personne connectée."""
    from voilaclip import db
    from voilaclip.models import Account, User

    with db.session() as s:
        e = Espace.__new__(Espace)
        e.s, e.n = s, 0
        e.user = s.query(User).filter(User.name == nom).one()
        e.compte = s.get(Account, e.user.account_id)
        e.source = e.video()
        maintenant = datetime.now(UTC)
        global MAINTENANT
        ancien, MAINTENANT = MAINTENANT, maintenant
        try:
            for _ in range(6):
                e.short("TROP DE HASHTAGS ICI 😱😂😭 #a #b #c", duree=12.0)
            a_valider = [e.short(TITRE_CHARGE, etat="ready", publie_il_y_a=None, cree_il_y_a=0).id
                         for _ in range(3)]
        finally:
            MAINTENANT = ancien
        return {"a_valider": a_valider}


def test_tableau_de_bord_trois_conseils_avec_valeur_lien_et_j_ai_compris(client):
    from voilaclip import conseils, db
    from voilaclip.models import Account

    login(client, "Écran")
    vide = html.unescape(client.get("/app").text)
    assert "Conseils pour ta chaîne" in vide and "Aucun conseil à suivre pour l'instant" in vide
    ids = _remplir("Écran")
    page = html.unescape(client.get("/app").text)
    assert "Conseils pour ta chaîne" in page and page.count('class="cs__i cs__i--a"') == 3
    with db.session() as s:
        attendus = conseils.a_montrer(conseils.pour_espace(s, s.get(Account, _compte_de("Écran"))))
    assert len(attendus) > 3
    for c in attendus[:3]:                                  # chacun : son texte (avec sa valeur), sa mesure, un lien
        assert c["texte"] in page and c["mesure"] in page and f'href="{c["lien"]["href"]}"' in page
        assert f'action="/app/conseils/{c["id"]}/compris"' in page
    assert f"{len(attendus) - 3} autres conseils t'attendent." in page
    assert 'href="/app/conseils"' in page and trouves(page, "fr") == []
    assert ids["a_valider"][-1] in page or ids["a_valider"][0] in page

    # « J'ai compris » : rangé pour l'espace, le suivant prend sa place ; la page des conseils le garde, rangé.
    premier = attendus[0]["id"]
    r = client.post(f"/app/conseils/{premier}/compris", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    page = html.unescape(client.get("/app").text)
    assert f'action="/app/conseils/{premier}/compris"' not in page and page.count('class="cs__i cs__i--a"') == 3
    assert f'action="/app/conseils/{attendus[3]["id"]}/compris"' in page
    tous = html.unescape(client.get("/app/conseils").text)
    assert f'action="/app/conseils/{premier}/remettre"' in tous and "Rangé le" in tous
    r = client.post(f"/app/conseils/{premier}/remettre", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/conseils"
    assert f'action="/app/conseils/{premier}/compris"' in html.unescape(client.get("/app").text)
    # Un identifiant inconnu ne range rien ; sans session, rien n'est ouvert.
    assert client.post("/app/conseils/inconnu/compris", follow_redirects=False).status_code == 303
    with db.session() as s:
        assert "inconnu" not in ((s.get(Account, _compte_de("Écran")).settings or {}).get("conseils") or {}).get("ranges", {})
    client.cookies.clear()
    for chemin in ("/app/conseils",):
        r = client.get(chemin, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/connexion")
    r = client.post(f"/app/conseils/{premier}/compris", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/connexion")


def test_j_ai_compris_ne_range_que_dans_son_espace(client):
    from voilaclip import db
    from voilaclip.models import Account

    login(client, "Voisin")
    _remplir("Voisin")
    client.cookies.clear()
    login(client, "Moi")
    _remplir("Moi")
    assert client.post("/app/conseils/emoji_trop/compris", follow_redirects=False).status_code == 303
    with db.session() as s:
        moi, voisin = (s.get(Account, _compte_de(nom)).settings or {} for nom in ("Moi", "Voisin"))
        assert list(moi["conseils"]["ranges"]) == ["emoji_trop"] and "conseils" not in voisin


def test_page_des_conseils_tous_les_etats_en_francais_et_en_anglais(client):
    from voilaclip import conseils, db
    from voilaclip.models import Account

    login(client, "Page")
    _remplir("Page")
    page = html.unescape(client.get("/app/conseils").text)
    with db.session() as s:
        bilan = conseils.pour_espace(s, s.get(Account, _compte_de("Page")))
    assert page.count('id="conseil-') == 29
    for c in bilan:                                         # les 29 conseils, chacun avec son état et sa preuve
        assert f'id="conseil-{c["id"]}"' in page and c["titre"] in page
        assert (c["texte"] or c["mesure"] or c["manque"]) in page, c["id"]
    compte = conseils.compte(bilan)
    assert compte["a_faire"] >= 4 and compte["bon"] >= 3 and compte["non_mesurable"] >= 5
    for libelle in ("à faire", "bon", "pas encore mesurable", "Titres", "Couvertures", "Montage", "Rythme", "Résultats",
                    "42 chaînes", "Seuil du conseil : > 60 caractères", "Mesuré chez toi :"):
        assert libelle in page, libelle
    assert 'href="/app/conseils" aria-current="page"' in page         # la rubrique est dans le menu
    assert trouves(page, "fr") == []
    client.post("/langue", data={"langue": "en"})
    en = html.unescape(client.get("/app/conseils").text)
    with db.session() as s:
        bilan_en = conseils.pour_espace(s, s.get(Account, _compte_de("Page")), lang="en")
    for c in bilan_en:
        assert (c["texte"] or c["mesure"] or c["manque"]) in en, c["id"]
    for libelle in ("Tips for your channel", "to do", "not measurable yet", "Got it", "9,222 shorts",
                    "Tip threshold: > 60 characters"):
        assert libelle in en, libelle
    assert trouves(en, "en") == []
    assert "Tips for your channel" in html.unescape(client.get("/app").text)


def test_la_page_du_short_montre_ses_conseils_par_une_ligne(client):
    from voilaclip import db
    from voilaclip.models import Short

    login(client, "Short")
    ids = _remplir("Short")
    from voilaclip.models_posts import Post

    # À l'ouverture, les posts sont rédigés : le titre jugé est celui du post du réseau ouvert, pas celui du short.
    assert client.get(f"/app/shorts/{ids['a_valider'][0]}").status_code == 200
    with db.session() as s:
        for post in s.query(Post).filter(Post.short_id == ids["a_valider"][0]):
            post.title = TITRE_CHARGE if post.network == "youtube" else TITRE_SIMPLE
    page = html.unescape(client.get(f"/app/shorts/{ids['a_valider'][0]}?reseau=youtube").text)
    assert "Conseils pour ce short" in page and f"Ce titre fait {len(TITRE_CHARGE)} caractères." in page
    autre = html.unescape(client.get(f"/app/shorts/{ids['a_valider'][0]}?reseau=tiktok").text)
    assert "Ce titre fait" not in autre                     # TikTok n'a pas de titre : pas de conseil de titre
    assert "Ce titre fait 16 mots." in page and "Ce titre est tout en capitales." in page
    assert trouves(page, "fr") == []
    assert client.get(f"/app/shorts/{ids['a_valider'][1]}").status_code == 200
    with db.session() as s:                                 # un short sans rien à redire : le bloc n'apparaît pas
        s.get(Short, ids["a_valider"][1]).title = TITRE_SIMPLE
        for post in s.query(Post).filter(Post.short_id == ids["a_valider"][1]):
            post.title = TITRE_SIMPLE
    page = html.unescape(client.get(f"/app/shorts/{ids['a_valider'][1]}").text)
    assert "Conseils pour ce short" not in page and 'id="equipe"' in page
    # Une seule ligne ajoutée au gabarit du short (il appartient aussi à un autre lot).
    from pathlib import Path
    gabarit = (Path(__file__).resolve().parent.parent / "voilaclip/web/templates/app/short.html").read_text("utf-8")
    assert gabarit.count('{% include "app/_conseils_short.html" %}') == 1 and "conseils_du_short" not in gabarit


def test_un_partiel_en_panne_ne_fait_pas_tomber_la_page(client, monkeypatch):
    from voilaclip import conseils

    login(client, "Panne")
    ids = _remplir("Panne")

    def casse(*a, **kw):
        raise RuntimeError("bibliothèque illisible")
    monkeypatch.setattr(conseils, "pour_espace", casse)
    monkeypatch.setattr(conseils, "pour_short", casse)
    assert client.get("/app").status_code == 200
    assert client.get(f"/app/shorts/{ids['a_valider'][0]}").status_code == 200
