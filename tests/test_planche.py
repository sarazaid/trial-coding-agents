"""La planche (voilaclip/media/planche.py) : ce qui se passe À L'IMAGE, lu par le modèle de la passerelle sur des
planches d'images gardées pendant le balayage — construction, lecture de la réponse, carte, vote du jeu, webcam
masquée, et l'analyse entière avec une passerelle simulée."""
import base64
import io
import json
import threading

import numpy as np
import pytest
from test_bornes import said
from test_vitesse import (
    TALK,
    TEXTS,
    WEBCAM,
    _faux_texte,
    _faux_visage,
    _reglages,
    _video,
    sans_ffmpeg,
)


def _image(couleur, taille=(640, 360)):
    img = np.zeros((taille[1], taille[0], 3), dtype=np.uint8)
    img[:] = couleur
    return img


def _ouvrir(octets: bytes) -> np.ndarray:
    from PIL import Image
    with Image.open(io.BytesIO(octets)) as im:
        return np.asarray(im.convert("RGB")).astype(int)


def _jaune(zone: np.ndarray) -> int:
    """Pixels jaunes (l'heure incrustée) d'une zone de la planche."""
    r, g, b = zone[..., 0], zone[..., 1], zone[..., 2]
    return int(((r > 200) & (g > 180) & (b < 90)).sum())


def _passerelle(monkeypatch, **valeurs):
    _reglages(monkeypatch, llm_base_url="https://gw.example/v1", llm_api_key="k", vision_model="gpt-5.6-luna",
              planche=True, **valeurs)


# ---------------------------------------------------------------- la planche

def test_la_planche_a_seize_cases_et_l_heure_du_live_incrustee():
    from voilaclip.media import planche
    images = [(15.0 + 30 * k, _image((20, 60, 160))) for k in range(16)]
    octets = planche.construire(images)
    vue = _ouvrir(octets)
    assert octets[:2] == b"\xff\xd8" and vue.shape == (1152, 2048, 3)       # 4 × 4 cases de 512 × 288
    for k in range(16):
        x, y = (k % 4) * 512, (k // 4) * 288
        assert _jaune(vue[y:y + 40, x:x + 140]) > 150, k                    # l'heure, en haut à gauche de la case
        assert _jaune(vue[y + 100:y + 200, x + 200:x + 400]) == 0           # l'image elle-même n'est pas touchée
    # L'heure écrite est celle de l'image : une autre heure, d'autres pixels ; même heure, mêmes pixels.
    une = _ouvrir(planche.construire([(15.0, _image((0, 0, 0)))]))
    autre = _ouvrir(planche.construire([(3725.0, _image((0, 0, 0)))]))
    meme = _ouvrir(planche.construire([(15.0, planche.jpeg(_image((0, 0, 0))))]))   # une image en JPEG aussi
    assert np.abs(une[:40, :140] - autre[:40, :140]).sum() > 0 and np.abs(une[:40, :140] - meme[:40, :140]).max() < 40
    assert planche.heure(3725.4) == "1:02:05" and planche.heure(15) == "0:00:15"


def test_une_planche_incomplete_a_moins_de_lignes_et_garde_les_proportions():
    from voilaclip.media import planche
    vue = _ouvrir(planche.construire([(t, _image((200, 30, 30))) for t in (15.0, 45.0, 75.0, 105.0, 135.0)]))
    assert vue.shape == (576, 2048, 3)
    verticale = _ouvrir(planche.construire([(15.0, _image((200, 30, 30), taille=(360, 640)))]))
    assert verticale.shape == (288, 512, 3)
    assert verticale[150, 20].sum() < 60 and verticale[150, 256, 0] > 150   # bandes noires, image au milieu
    with pytest.raises(ValueError):
        planche.construire([])


def test_les_heures_relues():
    from voilaclip.media import planche
    assert planche.lire_heure("0:43:50") == 2630 and planche.lire_heure("43:50") == 2630
    assert planche.lire_heure(12) == 12.0 and planche.lire_heure("1:00:00") == 3600
    for faux in ("x", "-1", "", None, True, "1:2:3:4", float("nan")):
        assert planche.lire_heure(faux) is None, faux


# ---------------------------------------------------------------- lecture de la réponse

def test_une_reponse_remise_dans_les_regles():
    from voilaclip.media import planche
    data = {"jeu": "Trackmania",
            "phases": [{"debut": "0:00:00", "fin": "0:02:00", "type": "attente", "quoi": "compte à rebours"},
                       {"debut": "0:02:00", "fin": "0:09:00", "type": "jeu", "quoi": "course"},
                       {"debut": "0:03:00", "fin": "0:04:00", "type": "inconnu"},          # type hors liste
                       {"debut": "0:05:00", "fin": "0:04:00", "type": "menu"},             # fin avant le début
                       {"debut": "x", "fin": "0:04:00", "type": "menu"}, "pas un objet"],
            "instants": [{"t": "0:03:10", "note": 95, "phrase": "Il rate le saut final.", "source": "les_deux"},
                         {"t": "2:00:00", "note": 99, "phrase": "Hors du live.", "source": "image"},
                         {"t": "0:07:30", "note": 80, "phrase": "Réussite.", "source": "autre"},
                         {"t": "0:07:40", "phrase": "Encore."}, {"t": "0:07:50", "phrase": "Un de trop."}],
            "action": "Il enchaîne les essais   sur une carte difficile."}
    r = planche.lire_reponse(data, 0.0, 480.0, duree=1500.0, marge=15.0)
    assert r["lue"] and r["jeu"] == "Trackmania"
    assert [(p["type"], p["debut"], p["fin"]) for p in r["phases"]] == [("attente", 0.0, 120.0), ("jeu", 120.0, 495.0)]
    assert [i["t"] for i in r["instants"]] == [190.0, 450.0, 460.0]       # 3 au plus, heures dans la période
    assert all("note" not in i for i in r["instants"])                    # la note n'est jamais gardée
    assert [i["source"] for i in r["instants"]] == ["les_deux", "image", "image"]
    assert r["action"] == "Il enchaîne les essais sur une carte difficile."
    # Bornées à la durée du live aussi.
    fin = planche.lire_reponse({"instants": [{"t": "0:25:10", "phrase": "après la fin"}]}, 1440.0, 1500.0,
                               duree=1500.0, marge=15.0)
    assert fin["instants"] == []


def test_une_reponse_illisible_donne_une_planche_vide():
    from voilaclip.media import planche
    for illisible in (None, "du texte", ["une", "liste"], 42):
        r = planche.lire_reponse(illisible, 0.0, 480.0, duree=1500.0, marge=15.0)
        assert not r["lue"] and r["phases"] == [] and r["instants"] == [] and r["jeu"] is None
    assert planche.lire_reponse({"jeu": None}, 0, 10, duree=10, marge=1)["jeu"] is None
    assert planche.lire_reponse({"jeu": "null"}, 0, 10, duree=10, marge=1)["jeu"] is None
    carte = planche.Carte(planches=[planche.lire_reponse(None, 0.0, 480.0, 1500.0, 15.0)], duree=1500.0)
    assert carte.vide and carte.phase_a(100) is None and carte.instants() == [] and carte.jeu_vote() == ""


# ---------------------------------------------------------------- la carte

def _carte(*planches, duree=3600.0, pas=30.0):
    from voilaclip.media import planche
    return planche.Carte(planches=[{"lue": True, "jeu": None, "instants": [], "action": "", **p} for p in planches],
                         duree=duree, pas=pas)


def test_la_phase_d_un_instant():
    carte = _carte({"debut": 0.0, "fin": 480.0, "action": "Il attend puis joue.",
                    "phases": [{"debut": 15.0, "fin": 105.0, "type": "attente"},
                               {"debut": 135.0, "fin": 225.0, "type": "menu"},
                               {"debut": 255.0, "fin": 465.0, "type": "jeu"}]})
    assert carte.phase_a(60) == "attente" and carte.phase_a(5) == "attente"     # demi-tranche avant la 1re image
    assert carte.phase_a(200) == "menu" and carte.phase_a(470) == "jeu"
    assert carte.phase_a(120) is None                    # entre une attente et un menu, à égale distance : on ne sait pas
    assert carte.phase_a(900) is None and carte.action_a(900) == ""            # hors des planches lues
    assert carte.action_a(300) == "Il attend puis joue."


def test_le_vote_du_jeu():
    from voilaclip.media import planche
    trackmania = _carte(*[{"debut": 480.0 * k, "fin": 480.0 * (k + 1), "phases": [],
                           "jeu": "Rocket League" if k == 5 else ("TrackMania" if k % 2 else "Trackmania")}
                          for k in range(19)] + [{"debut": 9120.0, "fin": 9600.0, "phases": []}], duree=9600.0)
    assert trackmania.jeu_vote() == "Trackmania"          # 18 sur 19 (casses mêlées), le nom du jeu connu
    partage = _carte(*[{"debut": 480.0 * k, "fin": 480.0 * (k + 1), "phases": [],
                        "jeu": "God of War II" if k < 7 else "God of War III"} for k in range(12)], duree=6000.0)
    assert partage.jeu_vote() == ""                       # 7 contre 5 : pas assez net
    seul = _carte({"debut": 0.0, "fin": 480.0, "phases": [], "jeu": "Trackmania"}, duree=480.0)
    assert seul.jeu_vote() == ""                          # un seul vote ne suffit pas
    pas_un_jeu = _carte(*[{"debut": 480.0 * k, "fin": 480.0 * (k + 1), "phases": [], "jeu": "Just Chatting"}
                          for k in range(3)])
    assert pas_un_jeu.jeu_vote() == ""
    assert planche.jeu_pour_le_juge("Autre jeu (mode générique)", trackmania) == "Trackmania"
    assert planche.jeu_pour_le_juge("Fortnite", trackmania) == "Fortnite"     # le profil ou les chapitres d'abord
    assert planche.jeu_pour_le_juge("Autre jeu (mode générique)", partage) == "Autre jeu (mode générique)"
    assert planche.jeu_pour_le_juge("Autre jeu (mode générique)", None) == "Autre jeu (mode générique)"


def _candidats():
    from voilaclip.media import scoring
    return [scoring.Candidate(peak=60.0, start=30.0, end=75.0, score=1.0, labels=["loud"]),          # en attente
            scoring.Candidate(peak=70.0, start=40.0, end=85.0, score=1.0, origin="marker"),           # marqueur
            scoring.Candidate(peak=200.0, start=170.0, end=215.0, score=1.2, labels=["laugh"]),       # dans un menu
            scoring.Candidate(peak=500.0, start=470.0, end=515.0, score=0.9),                         # chargement
            scoring.Candidate(peak=610.0, start=580.0, end=625.0, score=0.8, origin="parole"),        # discussion
            scoring.Candidate(peak=60.0, start=20.0, end=90.0, score=2.0, segments=[{"t": 1}]),      # compilation
            scoring.Candidate(peak=1500.0, start=1470.0, end=1515.0, score=1.1)]                      # hors jeu


def _carte_complete():
    return _carte({"debut": 0.0, "fin": 960.0, "action": "Il cherche le bon passage.",
                   "phases": [{"debut": 0.0, "fin": 120.0, "type": "attente"},
                              {"debut": 120.0, "fin": 240.0, "type": "menu"},
                              {"debut": 240.0, "fin": 480.0, "type": "jeu"},
                              {"debut": 480.0, "fin": 540.0, "type": "chargement"},
                              {"debut": 540.0, "fin": 660.0, "type": "discussion"},
                              {"debut": 660.0, "fin": 960.0, "type": "jeu"}],
                   "instants": [{"t": 505.0, "phrase": "Il meurt sur le dernier saut.", "source": "image", "rang": 0},
                                {"t": 800.0, "phrase": "Il franchit enfin la ligne.", "source": "les_deux",
                                 "rang": 1},
                                {"t": 90.0, "phrase": "Compte à rebours.", "source": "image", "rang": 2}]},
                  {"debut": 960.0, "fin": 1920.0, "action": "Il quitte le jeu.",
                   "phases": [{"debut": 960.0, "fin": 1920.0, "type": "hors_jeu"}],
                   "instants": [{"t": 1200.0, "phrase": "Bureau.", "source": "image", "rang": 0}]}, duree=1920.0)


def _appliquer(carte, cands, **options):
    from voilaclip.media import planche, scoring
    secondes = int(carte.duree)
    score = np.full(secondes, 0.3)
    score[800] = 0.75
    return planche.appliquer(carte, cands, score=score, curves={"loud": np.zeros(secondes)}, duree=carte.duree,
                             db_10hz=np.full(secondes * 10, -30.0), margins=dict(scoring.DEFAULT_MARGINS), events=[],
                             **options)


def test_la_carte_retire_l_attente_et_le_hors_jeu_et_penalise_les_menus():
    gardes, bilan = _appliquer(_carte_complete(), _candidats())
    par_pic = {(c.peak, c.origin, bool(c.segments)): c for c in gardes}
    assert (60.0, "auto", False) not in par_pic and (1500.0, "auto", False) not in par_pic    # attente, hors jeu
    assert sorted((r["pic"], r["phase"]) for r in bilan["retires"]) == [(60.0, "attente"), (1500.0, "hors_jeu")]
    assert (70.0, "marker", False) in par_pic and (60.0, "auto", True) in par_pic   # marqueur, compilation : gardés
    assert par_pic[(200.0, "auto", False)].score == 0.6 and bilan["penalises"] == 1     # menu : score × 0,5
    assert par_pic[(500.0, "auto", False)].score == 0.9          # un chargement (écran de mort) n'est jamais touché
    assert par_pic[(610.0, "parole", False)].score == 0.8        # une discussion non plus
    # Ce que la planche a vu reste avec chaque candidat : phase, action, phrase de l'instant le plus proche.
    mort = par_pic[(500.0, "auto", False)].avis["planche"]
    assert mort == {"phase": "chargement", "action": "Il cherche le bon passage.",
                    "phrase": "Il meurt sur le dernier saut.", "source": "image"}
    assert "planche" not in (par_pic[(60.0, "auto", True)].avis or {})       # une compilation n'en reçoit pas


def test_un_moment_de_la_parole_n_est_jamais_retire_par_la_carte():
    """La parole trouve ce qui se dit, sans dépendre de l'image : une histoire racontée sur l'écran d'attente, le chat lu
    dans le navigateur (relecture du 21/11/2026). Ni un moment qu'elle ajoute, ni une réaction qu'elle confirme n'est
    retiré ou pénalisé ; une réaction seule, si."""
    from voilaclip.media import scoring
    idee = {"titre": "L'histoire du chat", "potentiel": 70}
    cands = [scoring.Candidate(peak=60.0, start=30.0, end=75.0, score=0.8, origin="parole", avis={"parole": idee}),
             scoring.Candidate(peak=1500.0, start=1470.0, end=1515.0, score=1.1, labels=["loud", "parole"],
                               avis={"parole": idee}),                                  # réaction confirmée
             scoring.Candidate(peak=200.0, start=170.0, end=215.0, score=1.0, origin="parole", avis={"parole": idee}),
             scoring.Candidate(peak=1600.0, start=1570.0, end=1615.0, score=1.0)]       # réaction seule, hors jeu
    gardes, bilan = _appliquer(_carte_complete(), cands, reactions=False)
    par_pic = {c.peak: c for c in gardes}
    assert set(par_pic) == {60.0, 1500.0, 200.0}
    assert [(r["pic"], r["origine"], r["phase"]) for r in bilan["retires"]] == [(1600.0, "auto", "hors_jeu")]
    assert par_pic[200.0].score == 1.0 and bilan["penalises"] == 0                # pas pénalisé dans un menu
    assert par_pic[60.0].avis["planche"]["phase"] == "attente" and par_pic[60.0].avis["parole"] == idee


def test_les_instants_de_la_planche_deviennent_des_candidats_sans_sa_note():
    gardes, bilan = _appliquer(_carte_complete(), _candidats())
    ajoutes = [c for c in gardes if c.origin == "planche"]
    # 505 s : dans la fenêtre d'un candidat déjà là (confirmé) ; 90 s : attente ; 1200 s : hors jeu.
    assert [c.peak for c in ajoutes] == [800.0] and bilan["ajoutes"] == 1 and bilan["confirmes"] == 1
    c = ajoutes[0]
    assert "planche" in c.labels and c.score == 0.75            # le score de la vidéo à son pic, rien de la planche
    assert c.avis["planche"]["phrase"] == "Il franchit enfin la ligne." and c.avis["planche"]["phase"] == "jeu"
    assert c.start < 800 < c.end and 38 <= c.end - c.start <= 60     # une fenêtre de réaction
    # Hors du mode « Shorts » (un short = un moment), aucun candidat d'un seul moment n'est ajouté.
    gardes, bilan = _appliquer(_carte_complete(), _candidats(), reactions=False)
    assert not [c for c in gardes if c.origin == "planche"] and bilan["ajoutes"] == 0
    # Au plus `n`, et une carte vide ne change rien.
    gardes, bilan = _appliquer(_carte_complete(), [], n=0)
    assert gardes == [] and bilan["ajoutes"] == 0
    vide = _carte({"debut": 0.0, "fin": 960.0, "lue": False, "phases": []}, duree=1920.0)
    cands = _candidats()
    gardes, bilan = _appliquer(vide, cands)
    assert gardes == cands and bilan["retires"] == [] and all("planche" not in (c.avis or {}) for c in cands)


def test_contexte_du_juge_et_texte_des_titres():
    from voilaclip.media import planche
    avis = {"planche": {"phase": "jeu", "action": "Il enchaîne les essais.", "phrase": "Il rate le saut."}}
    assert planche.contexte(avis) == ("À l'image, vers cet instant : Il rate le saut.\n"
                                      "À l'image, pendant cette partie du live : Il enchaîne les essais.")
    assert planche.texte_pour_les_titres(avis) == "Il rate le saut."
    # Sans phrase de l'instant, rien : l'action résume ≈ 8 min de live, un titre en tirerait un fait hors du short
    # (relecture du 21/11/2026 : « … passe ensuite à la map 523 » pour un moment de 0:54:41).
    assert planche.texte_pour_les_titres({"planche": {"action": "Il passe ensuite à la map 523."}}) == ""
    assert planche.contexte(None) == planche.texte_pour_les_titres({}) == ""


def test_un_moment_sans_phrase_n_offre_aux_titres_aucun_fait_de_la_periode():
    """Le brief des posts (`posts.brief_for`) et les accroches (`render_short`) ne prennent que la phrase de l'instant :
    ni le texte ni les chiffres de l'action de la période ne deviennent des preuves (`Brief.evidence`, `numbers`)."""
    from voilaclip import copywriter
    from voilaclip.media import planche
    action = planche.texte_pour_les_titres({"planche": {"phase": "jeu", "action": "Il passe ensuite à la map 523."}})
    brief = copywriter.Brief(transcript="allez", action=action)
    assert action == "" and "523" not in brief.numbers() and "523" not in brief.evidence
    phrase = planche.texte_pour_les_titres({"planche": {"action": "Il passe à la map 523.",
                                                        "phrase": "Il passe la ligne en 12 secondes."}})
    brief = copywriter.Brief(transcript="allez", action=phrase)
    assert "12" in brief.numbers() and "523" not in brief.numbers()


def test_les_accroches_et_les_titres_recoivent_ce_qui_se_voit(env, monkeypatch):
    import httpx

    from voilaclip import copywriter
    vus = []

    def passerelle(request):
        vus.append(json.loads(request.read())["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    _passerelle(monkeypatch)
    copywriter.generate("generic", ["death"], "non non non", [], "Suko", action="Il rate le saut final.")
    copywriter.generate("generic", ["death"], "no no no", [], "Suko", action="He misses the last jump.", lang="en")
    assert "Ce qu'il fait à l'image : Il rate le saut final." in vus[0]
    assert "What he does on screen: He misses the last jump." in vus[1]
    brief = copywriter.Brief(transcript="non", action="Il passe la ligne en 12 secondes.")
    assert "12" in brief.numbers() and "Ce qu'il fait à l'image : Il passe la ligne" in copywriter._posts_context(brief)
    allemand = copywriter.Brief(action="Er springt.", lang="de")
    assert "Was er im Bild macht: Er springt." in copywriter._posts_context(allemand)


# ---------------------------------------------------------------- réglages

def test_reglages_et_cadence(env, monkeypatch):
    from voilaclip import config
    from voilaclip.media import planche
    assert config.settings.planche is False                       # coupée dans les tests (tests/conftest.py)
    monkeypatch.delenv("PLANCHE")
    defaut = config.reload_settings()
    assert defaut.planche is True and defaut.planche_pas == 30 and defaut.planche_pas_action == 15   # allumée
    _passerelle(monkeypatch)

    def espace(reglages):
        return type("Espace", (), {"settings": reglages})()
    assert planche.active(espace({}))
    assert not planche.active(espace({"planche": False}))         # coupée pour un espace
    _reglages(monkeypatch, llm_api_key="")
    assert not planche.active(type("E", (), {"settings": {}})())  # sans passerelle
    assert planche.pas_pour("generic", "Autre jeu (mode générique)", "Kacky Remix #12") == 30
    assert planche.pas_pour("generic", "God of War II", "") == 15
    assert planche.pas_pour("fortnite", "Fortnite", "") == 15 and planche.pas_pour("generic", "", "GTA RP") == 15
    assert planche.pas_pour("generic", "Trackmania", "Halloween : la carte maudite") == 30   # « halo » en mot entier
    assert planche.combien(1500) == 3 and planche.combien(8 * 3600) == 20 and planche.combien(2 * 3600) == 10


def test_la_collecte_garde_une_image_par_tranche():
    from voilaclip.media import planche
    collecte = planche.Collecte(30)
    images = [(float(t), _image((t % 255, 0, 0))) for t in range(0, 125, 2)]
    rendues = list(collecte.garder(iter(images)))
    assert [t for t, _ in rendues] == [t for t, _ in images]                       # rien n'est retenu ni changé
    assert [t for t, _ in collecte.images] == [16.0, 46.0, 76.0, 106.0]             # une par tranche de 30 s
    assert all(o[:2] == b"\xff\xd8" for _, o in collecte.images)
    assert planche.decoder(collecte.images[0][1]).shape == (360, 640, 3)
    collecte.offrir(140.0, "pas une image")                                         # jamais d'erreur
    assert collecte.echecs == 1


def test_un_live_tres_long_garde_une_image_sur_deux(monkeypatch):
    from voilaclip.media import planche
    monkeypatch.setattr(planche, "IMAGES_MAX", 10)
    collecte = planche.Collecte(30)
    petite = _image((10, 10, 10), taille=(64, 36))
    for t in range(0, 3600, 2):
        collecte.offrir(float(t), petite)
    assert len(collecte.images) <= 10 and collecte.pas >= 240
    assert all(b - a >= 200 for (a, _), (b, _) in zip(collecte.images, collecte.images[1:]))


# ---------------------------------------------------------------- lecture par la passerelle (simulée)

def _reponse(**data):
    import httpx
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(data)}}],
                                     "usage": {"prompt_tokens": 4500, "completion_tokens": 900}})


def _planche_envoyee(contenu) -> np.ndarray:
    url = next(c for c in contenu if c["type"] == "image_url")["image_url"]["url"]
    return _ouvrir(base64.b64decode(url.split(",", 1)[1]))


def test_lire_le_live_par_la_passerelle(env, monkeypatch):
    import httpx

    from voilaclip import mesure
    from voilaclip.media import planche
    _passerelle(monkeypatch, passerelle_parallele=3)
    demandes, jetons, verrou = [], [], threading.Lock()

    def passerelle(request):
        corps = json.loads(request.read())
        with verrou:
            demandes.append(corps)
        texte = corps["messages"][1]["content"][0]["text"]
        if "de 0:08:00" in texte:
            return httpx.Response(200, json={"choices": [{"message": {"content": "pas du JSON"}}]})
        return _reponse(jeu="Trackmania", phases=[{"debut": "0:00:15", "fin": "0:07:45", "type": "jeu", "quoi": "x"}],
                        instants=[{"t": "0:03:10", "note": 97, "phrase": "Il rate le saut.", "source": "image"},
                                  {"t": "9:00:00", "note": 99, "phrase": "Hors du live.", "source": "image"}],
                        action="Il enchaîne les essais.")
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    monkeypatch.setattr(mesure, "record_tokens", lambda appel, usage, modele="": jetons.append((appel, modele)))
    images = [(15.0 + 30 * k, planche.jpeg(_image((30, 90, 30)))) for k in range(20)]     # 16 + 4 : deux planches
    mots = [w for w in said("Allez on y va cette fois.", 180.0, 183.0)]
    carte = planche.lire_live(images, mots, langue="en", duree=615.0)
    assert len(demandes) == 2 and len(carte.planches) == 2
    for corps in demandes:
        assert corps["model"] == "gpt-5.6-luna" and "temperature" not in corps
        assert corps["response_format"] == {"type": "json_object"}
        image = next(c for c in corps["messages"][1]["content"] if c["type"] == "image_url")
        assert image["image_url"]["detail"] == "high" and image["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert "Langue du live : anglais." in corps["messages"][1]["content"][0]["text"]
    textes = sorted(c["messages"][1]["content"][0]["text"] for c in demandes)
    assert textes[0].startswith("Période : de 0:00:00 à 0:08:00.") and "[0:03:00] Allez on y va cette fois." in textes[0]
    assert "(rien de dit)" in textes[1]
    assert sorted(_planche_envoyee(c["messages"][1]["content"]).shape for c in demandes) == [(288, 2048, 3),
                                                                                            (1152, 2048, 3)]
    premiere, seconde = carte.planches
    assert premiere["lue"] and not seconde["lue"] and carte.echecs == 1      # réponse illisible : planche vide
    assert [i["t"] for i in carte.instants()] == [190.0]                     # l'instant hors du live est écarté
    assert carte.phase_a(200) == "jeu" and carte.phase_a(560) is None
    assert carte.jetons == {"entree": 4500, "sortie": 900} and jetons == [("planche", "gpt-5.6-luna")] * 2
    bilan = carte.bilan()
    assert bilan["planches"] == 2 and bilan["lues"] == 1 and bilan["phases"] == {"jeu": 450.0}


def test_une_panne_de_la_passerelle_donne_une_carte_vide(env, monkeypatch):
    import httpx

    from voilaclip.media import planche
    _passerelle(monkeypatch)
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(400, json={})))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    carte = planche.lire_live([(15.0, planche.jpeg(_image((0, 0, 0))))], [], duree=30.0)
    assert carte.vide and carte.echecs == 1
    _reglages(monkeypatch, llm_base_url="")
    assert planche.lire_live([(15.0, planche.jpeg(_image((0, 0, 0))))], [], duree=30.0).planches == []


def test_la_webcam_est_masquee_quand_la_lecture_est_coupee(env, monkeypatch):
    """Lecture des expressions coupée : la zone de la webcam est noircie AVANT la planche ; sans zone connue, ou
    webcam plein écran, aucune planche ne part."""
    import httpx

    from voilaclip.media import planche
    _passerelle(monkeypatch)
    envoyees = []

    def passerelle(request):
        envoyees.append(_planche_envoyee(json.loads(request.read())["messages"][1]["content"]))
        return _reponse(jeu=None, phases=[], instants=[], action="")
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    image = _image((40, 40, 200))
    image[180:360, 0:160] = (250, 250, 250)                 # la webcam : en bas à gauche (x 0, y 0,5, l 0,25, h 0,5)
    images = [(15.0, planche.jpeg(image))]
    webcam = {"box": [0.0, 0.5, 0.25, 0.5], "fullcam": False}

    planche.lire_live(images, [], duree=30.0, webcam=webcam, lecture=True)
    planche.lire_live(images, [], duree=30.0, webcam=webcam, lecture=False)
    visible, masquee = envoyees
    assert visible[200:280, 40:100].mean() > 200                    # lecture permise : la webcam part telle quelle
    assert masquee[200:280, 40:100].mean() < 15                     # lecture coupée : noircie
    assert masquee[60:120, 300:400, 2].mean() > 150                 # le jeu, lui, reste

    for sans in ({"fullcam": True, "box": [0, 0, 1, 1]}, {}, None):
        carte = planche.lire_live(images, [], duree=30.0, webcam=sans, lecture=False)
        assert carte.vide
    assert len(envoyees) == 2                                       # aucune autre planche n'est partie
    assert planche.images_permises({}, lecture=False, zone_reglee=[0.7, 0.0, 0.3, 0.3])
    assert not planche.images_permises({"fullcam": True}, lecture=False, zone_reglee=[0.7, 0.0, 0.3, 0.3])
    assert planche.images_permises(None, lecture=True)


def _faux_detecteur(monkeypatch):
    """Détecteur de visages simulé : un « visage » là où l'image a un carré rouge (une webcam hors de la zone trouvée,
    une scène « face caméra ») ; rien ailleurs. Rend la liste des images vérifiées."""
    from voilaclip.media import vision
    vues = []

    def detect(rgb, min_size=24):
        vues.append(rgb.copy())
        rouge = (rgb[..., 0] > 200) & (rgb[..., 1] < 60) & (rgb[..., 2] < 60)
        if rouge.sum() < 400:
            return []
        ys, xs = np.nonzero(rouge)
        return [(float(xs.min()), float(ys.min()), float(xs.max() - xs.min()), float(ys.max() - ys.min()))]
    monkeypatch.setattr(vision, "detect_faces", detect)
    return vues


def test_un_visage_visible_hors_de_la_zone_ne_part_pas(env, monkeypatch):
    """Relecture du 21/11/2026 : la zone de la webcam est trouvée une fois pour tout le live (16 images), et la planche
    lit tout le live. Sur le live Kacky, la discussion du début montre le visage en grand au milieu de l'écran (24
    images sur 870, hors de la zone). Lecture coupée : une image où un visage reste visible une fois la zone noircie
    n'entre pas dans la planche ; le juge ne la reçoit pas non plus."""
    import httpx

    from voilaclip.media import expressions, planche
    _passerelle(monkeypatch)
    envoyees = []

    def passerelle(request):
        envoyees.append(_planche_envoyee(json.loads(request.read())["messages"][1]["content"]))
        return _reponse(jeu=None, phases=[], instants=[], action="")
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    verifiees = _faux_detecteur(monkeypatch)
    webcam = {"box": [0.0, 0.5, 0.25, 0.5], "fullcam": False}
    jeu = _image((40, 40, 200))
    jeu[180:360, 0:160] = (230, 30, 30)                 # la webcam, à sa place : noircie, donc plus de visage
    discussion = _image((40, 40, 200))
    discussion[60:300, 200:440] = (230, 30, 30)         # la webcam en grand, au milieu : hors de la zone
    images = [(15.0, planche.jpeg(jeu)), (45.0, planche.jpeg(discussion)), (75.0, planche.jpeg(jeu))]

    carte = planche.lire_live(images, [], duree=90.0, webcam=webcam, lecture=False)
    assert len(envoyees) == 1 and envoyees[0].shape == (288, 1024, 3)      # deux cases sur trois
    rouge = (envoyees[0][..., 0] > 200) & (envoyees[0][..., 1] < 60) & (envoyees[0][..., 2] < 60)
    assert rouge.sum() < 50 and len(verifiees) == 3                          # aucun « visage » n'est parti
    assert carte.bilan()["visages"] == 1 and carte.echecs == 0 and not carte.vide
    # Que des images où le visage se voit : aucune planche ne part, et ce n'est pas une panne.
    carte = planche.lire_live([(45.0, planche.jpeg(discussion))], [], duree=90.0, webcam=webcam, lecture=False)
    assert len(envoyees) == 1 and carte.planches[0]["sautee"] == "visage" and carte.echecs == 0
    assert carte.bilan()["visages"] == 1
    # Lecture permise : aucune vérification, tout part tel quel.
    planche.lire_live(images, [], duree=90.0, webcam=webcam, lecture=True)
    assert len(envoyees) == 2 and envoyees[1].shape == (288, 1536, 3) and len(verifiees) == 4
    # Le juge : même règle (deux images d'un moment).
    juge = expressions.images_du_juge([jeu, discussion], webcam, lecture=False)
    assert len(juge) == 1 and not juge[0][180:360, 0:160].any()
    assert expressions.images_du_juge([jeu, discussion], webcam, lecture=True)[1] is discussion


def test_un_detecteur_en_panne_retient_l_image(env, monkeypatch):
    from voilaclip.media import expressions, vision

    def en_panne(rgb, min_size=24):
        raise RuntimeError("modèle illisible")
    monkeypatch.setattr(vision, "detect_faces", en_panne)
    webcam = {"box": [0.0, 0.5, 0.25, 0.5], "fullcam": False}
    assert expressions.images_masquees([_image((40, 40, 200))], webcam) == [None]
    assert expressions.images_du_juge([_image((40, 40, 200))], webcam, lecture=False) == []


def test_le_vrai_detecteur_ne_voit_aucun_visage_dans_une_image_de_jeu():
    """Le détecteur de la webcam (YuNet, dans le dépôt) : une image de jeu sans visage passe, sans le simuler."""
    from voilaclip.media import expressions
    image = _image((40, 40, 200))
    image[100:200, 300:500] = (240, 240, 40)
    assert expressions.visage_visible(image) is False


def test_une_analyse_en_echec_n_envoie_plus_de_planche(env, monkeypatch):
    """`arret` posé (l'analyse a échoué pendant que la planche attendait la transcription) : aucune planche ne part,
    et ce n'est pas une panne."""
    import httpx

    from voilaclip.media import planche
    _passerelle(monkeypatch)
    client = httpx.Client(transport=httpx.MockTransport(lambda request: pytest.fail("planche partie")))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    arret = threading.Event()
    arret.set()
    images = [(15.0 + 30 * k, planche.jpeg(_image((30, 90, 30)))) for k in range(20)]
    carte = planche.lire_live(images, [], duree=615.0, arret=arret)
    assert [p["sautee"] for p in carte.planches] == ["arret", "arret"] and carte.echecs == 0 and carte.vide


# ---------------------------------------------------------------- dans le balayage : aucun second décodage

@sans_ffmpeg
@pytest.mark.parametrize("local", [1, 2])
def test_le_balayage_garde_les_images_sans_second_decodage(env, monkeypatch, tmp_path, local):
    from voilaclip.media import balayage, ffmpeg, planche, vision
    video, _ = _video(tmp_path)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    _reglages(monkeypatch, analyse_parallele=local, ocr_enabled=True, face_emotion=True)
    vrai = ffmpeg.iter_frames_multi
    decodages = []

    def compte(*a, **k):
        decodages.append(1)
        return vrai(*a, **k)
    monkeypatch.setattr(ffmpeg, "iter_frames_multi", compte)
    info = ffmpeg.probe(video)
    sans_vr, sans_visage = balayage.image_et_visage(video, info, webcam=dict(WEBCAM))
    n_sans = len(decodages)
    collecte = planche.Collecte(10)
    avec_vr, avec_visage = balayage.image_et_visage(video, info, webcam=dict(WEBCAM), planche=collecte)
    assert len(decodages) - n_sans == n_sans                         # autant de décodages qu'avant
    assert np.array_equal(sans_vr.motion, avec_vr.motion) and sans_vr.events == avec_vr.events
    assert np.array_equal(sans_visage.signal, avec_visage.signal)
    assert [round(t) for t, _ in collecte.images] == [5, 15, 25, 35, 45, 55, 65]
    assert planche.decoder(collecte.images[0][1]).shape == (360, 640, 3)
    assert vision.taille_du_balayage(info) == (640, 360)


# ---------------------------------------------------------------- dans l'analyse

def _analyser_avec_planche(monkeypatch, tmp_path, email, reponse_planche):
    """Vraie petite vidéo (72 s), passerelle simulée : rend (analyse, moments, demandes de la planche, textes du
    juge, jetons notés)."""
    import httpx

    from voilaclip import db, services, worker
    from voilaclip.media import audio, expressions, transcribe, vision
    from voilaclip.models import Moment, Source
    from voilaclip.models_mesure import Usage
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, transcribe_backend="gateway", ocr_enabled=True, face_emotion=True,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True, moments_parole=True,
              analyse_parallele=2, passerelle_parallele=3, planche=True, planche_pas=4, planche_pas_action=4)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    mots = [w for texte, (a, b) in zip(TEXTS, TALK) for w in said(texte, a, b)]
    fenetres, verrou = {}, threading.Lock()
    planches, juges = [], []
    vraie = audio.write_wav

    def write(samples, a, b, out, sr=16000):
        with verrou:
            fenetres[str(out)] = (max(0.0, a), b)
        return vraie(samples, a, b, out, sr)

    def transcrire(path, language=None):
        a, b = fenetres[str(path)]
        return transcribe.offset([w for w in mots if w["s"] >= a and w["e"] <= b], -a)

    def passerelle(request):
        contenu = json.loads(request.read())["messages"][1]["content"]
        if isinstance(contenu, str):     # moments de parole : rien de plus
            reponse = {"moments": []}
        elif any(c.get("image_url", {}).get("detail") == "high" for c in contenu if c["type"] == "image_url"):
            with verrou:
                planches.append(contenu[0]["text"])
            return reponse_planche(contenu[0]["text"])
        else:
            with verrou:
                juges.append(contenu[0]["text"])
            reponse = {"emotion": "joie", "intensite": 0.5, "drole": 0.2, "interet": 0.6, "description": "ok",
                       "classe": "discussion", "potentiel": 50, "accroche": 0.5, "chute": 0.5, "clarte": 0.5,
                       "raison": "ok", "produit": False}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reponse)}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    monkeypatch.setattr(audio, "write_wav", write)
    monkeypatch.setattr(transcribe, "transcribe", transcrire)
    monkeypatch.setattr(expressions, "voice_window", lambda *a, **k: {"intensite": 0.4, "emotion": "joie", "t": 0})
    monkeypatch.setattr(vision, "find_webcam", lambda path, info, samples=16: dict(WEBCAM))
    with db.session() as s:
        user = services.login_user(s, email=email, name="SuKoPlay")
        source_id = services.create_local_source(s, user.account_id, video).id
        services.add_marker(s, user.account_id, source_id=source_id, t=13.0)
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.error == "", src.error
        moments = [{"pic": m.peak, "origine": m.origin, "etiquettes": list(m.labels), "avis": m.avis,
                    "score": m.score} for m in s.query(Moment).filter(Moment.source_id == source_id).all()]
        jetons = [u.meta.get("appel") for u in s.query(Usage).filter(Usage.source_id == source_id,
                                                                    Usage.kind == "jetons_entree").all()]
        return src.analysis, moments, planches, juges, jetons


@sans_ffmpeg
def test_l_analyse_avec_la_planche(env, monkeypatch, tmp_path):
    """La carte retire le pic tombé sur un écran d'attente, ajoute l'instant que la planche a vu (origine
    « planche »), donne au juge le nom du jeu voté et ce qui se voit à l'image."""

    def reponse(texte):
        return _reponse(jeu="Trackmania",
                        phases=[{"debut": "0:00:00", "fin": "0:00:40", "type": "jeu", "quoi": "course"},
                                {"debut": "0:00:42", "fin": "0:00:54", "type": "attente", "quoi": "écran figé"},
                                {"debut": "0:00:58", "fin": "0:01:12", "type": "jeu", "quoi": "course"}],
                        instants=[{"t": "0:01:05", "note": 99, "phrase": "Il franchit la ligne d'arrivée.",
                                   "source": "image"}],
                        action="Il termine la carte.")
    analyse, moments, planches, juges, jetons = _analyser_avec_planche(monkeypatch, tmp_path, "planche@example.com",
                                                                        reponse)
    bilan = analyse["planche"]
    assert bilan["active"] and bilan["planches"] == 2 and bilan["lues"] == 2 and bilan["images"] == 18
    assert bilan["jeu"] == "Trackmania" and analyse["jeu_du_juge"] == "Trackmania"   # aucun chapitre : le vote
    assert [r["pic"] for r in bilan["retires"]] == [48.0] and bilan["retires"][0]["phase"] == "attente"
    assert bilan["ajoutes"] == 1 and bilan["jetons"] == {"entree": 9000, "sortie": 1800}
    assert "[0:00:54] Bon allez on continue vers la sortie." in min(planches)   # les phrases de la période
    assert all(abs(m["pic"] - 48.0) > 1 for m in moments)                           # retiré
    vus = [m for m in moments if m["origine"] == "planche"]
    assert len(vus) == 1 and vus[0]["pic"] == 65.0 and "planche" in vus[0]["etiquettes"]
    assert vus[0]["avis"]["planche"]["phrase"] == "Il franchit la ligne d'arrivée."
    assert vus[0]["avis"]["sens"]["source"] == "modele"                             # jugé comme les autres
    assert any(abs(m["pic"] - 13.0) < 1 for m in moments)                           # le marqueur reste
    assert juges and all(j.startswith("Jeu : Trackmania") for j in juges)
    assert any("À l'image, vers cet instant : Il franchit la ligne d'arrivée." in j for j in juges)
    assert jetons.count("planche") == 2                                             # coût noté : /admin/couts


@sans_ffmpeg
def test_une_planche_en_panne_ne_fait_pas_echouer_l_analyse(env, monkeypatch, tmp_path):
    import httpx
    analyse, moments, planches, juges, _ = _analyser_avec_planche(
        monkeypatch, tmp_path, "panne@example.com", lambda texte: httpx.Response(400, json={"error": "refus"}))
    bilan = analyse["planche"]
    assert len(planches) == 2 and bilan["lues"] == 0 and bilan["echecs"] == 2
    assert bilan["retires"] == [] and bilan["ajoutes"] == 0
    assert any(abs(m["pic"] - 48.0) <= 1 for m in moments)            # rien n'est retiré sans carte
    assert analyse["jeu_du_juge"] == "Autre jeu (mode générique)" and juges
