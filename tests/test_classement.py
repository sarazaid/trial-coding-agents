"""Classement de chaque moment : avis du juge (transport de la passerelle simulé), règles de repli,
colonnes de Moment, vie privée (aucune image du visage quand la lecture des expressions est coupée)."""
import dataclasses
import json
import shutil
import subprocess

import numpy as np
import pytest

from voilaclip.media import expressions

VERDICT = {"emotion": "rage", "intensite": 0.8, "drole": 0.2, "interet": 0.7, "description": "Il se fait éliminer.",
           "classe": "mort", "potentiel": 82, "accroche": 0.9, "chute": 0.7, "clarte": 0.6,
           "raison": "La situation est posée dès le début et la chute est nette.", "produit": False}


def passerelle(monkeypatch, verdict, *, usage=None):
    """Simule la passerelle : rend `verdict` au juge, garde les corps reçus."""
    import httpx

    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True))
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.read()))
        payload = {"choices": [{"message": {"content": json.dumps(verdict)}}]}
        if usage:
            payload["usage"] = usage
        return httpx.Response(200, json=payload)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    return bodies


def images_de(body) -> list[np.ndarray]:
    import base64
    import io

    from PIL import Image
    out = []
    for part in body["messages"][1]["content"]:
        if part["type"] == "image_url":
            raw = base64.b64decode(part["image_url"]["url"].split(",", 1)[1])
            out.append(np.asarray(Image.open(io.BytesIO(raw)).convert("RGB")))
    return out


# ---------------------------------------------------------------- le juge

def test_le_juge_rend_classe_potentiel_criteres_et_produit_en_un_seul_appel(env, monkeypatch):
    bodies = passerelle(monkeypatch, {**VERDICT, "secret": "à jeter", "vendeur": True})
    avis = expressions.juge("Fortnite", "Non non non il m'a eu", ["KEKW"], [np.zeros((36, 64, 3), np.uint8)],
                            debut="Regarde bien ce coffre", fin="il m'a eu")
    assert len(bodies) == 1 and "temperature" not in bodies[0]
    assert avis["source"] == "modele" and avis["emotion"] == "rage"
    assert avis["classe"] == "mort" and avis["potentiel"] == 82 and avis["produit"] is False
    assert avis["criteres"] == {"accroche": 0.9, "chute": 0.7, "clarte": 0.6, "emotion": 0.8}
    assert avis["raison"].startswith("La situation")
    assert "secret" not in avis and "vendeur" not in avis          # liste blanche stricte
    texte = bodies[0]["messages"][1]["content"][0]["text"]
    assert "Regarde bien ce coffre" in texte and "il m'a eu" in texte
    for cle in ("classe", "potentiel", "accroche", "chute", "clarte", "raison", "produit"):
        assert f'"{cle}"' in bodies[0]["messages"][0]["content"]
    for classe in expressions.CLASSES:
        assert f'"{classe}"' in bodies[0]["messages"][0]["content"]


@pytest.mark.parametrize("rendu, attendu", [
    ({"classe": "danse"}, {"classe": None}),                   # hors de la liste fermée : non mesuré
    ({"potentiel": "beaucoup"}, {"potentiel": None}),
    ({"potentiel": 140}, {"potentiel": 100}),
    ({"potentiel": 0.75}, {"potentiel": 75}),                  # rendu sur 0 à 1 par erreur
    ({"produit": "oui"}, {"produit": None}),                   # ni vrai ni faux : non mesuré, jamais « faux »
    ({"produit": True}, {"produit": True}),
])
def test_un_champ_absent_ou_faux_du_juge_reste_non_mesure(env, monkeypatch, rendu, attendu):
    verdict = {k: v for k, v in VERDICT.items() if k not in ("classe", "potentiel", "produit", "accroche")}
    passerelle(monkeypatch, {**verdict, **rendu})
    avis = expressions.juge("Fortnite", "bon", [], [])
    for cle, valeur in attendu.items():
        assert avis[cle] == valeur if valeur is not None else avis[cle] is None
    assert avis["criteres"]["accroche"] is None and avis["criteres"]["chute"] == 0.7


def test_sans_passerelle_le_juge_n_invente_aucun_champ(env):
    avis = expressions.juge("Fortnite", "mdr j'en peux plus", ["KEKW"], [np.zeros((36, 64, 3), np.uint8)])
    assert avis == {"emotion": "drole", "intensite": avis["intensite"], "source": "lexique"}


# ---------------------------------------------------------------- les règles

def classer(**kw):
    base = {"avis": {}, "labels": [], "signals": {}, "score": 0.5, "origin": "auto", "texte": None}
    return expressions.classer(**{**base, **kw})


def test_l_emotion_suit_la_regle_ecrite_juge_puis_visage_puis_voix_puis_lexique():
    juge = {"emotion": "rage", "intensite": 0.8, "source": "modele"}
    tiede = {"emotion": "rage", "intensite": 0.2, "source": "modele"}
    voix = {"emotion": "joie", "intensite": 0.9, "relative": 0.7}
    assert classer(avis={"sens": juge, "visage": "joie", "voix": voix})["emotion"] == "rage"
    assert classer(avis={"sens": tiede, "visage": "colère", "voix": voix})["emotion"] == "rage"   # visage : colère
    assert classer(avis={"sens": tiede, "visage": "surprise"})["detail"]["emotion_source"] == "visage"
    assert classer(avis={"sens": tiede, "voix": voix})["emotion"] == "joie"
    assert classer(avis={"sens": tiede, "voix": {**voix, "relative": 0.3}})["emotion"] == "aucune"
    assert classer(avis={"sens": {"emotion": "drole", "intensite": 0.5, "source": "lexique"}})["emotion"] == "drole"
    neutre = classer(avis={"sens": {"emotion": "neutre", "intensite": 0.0, "source": "modele"}})
    assert neutre["emotion"] == "aucune" and neutre["detail"]["emotion_source"] is None
    assert classer(avis={})["emotion"] is None                      # aucun canal lu : non mesuré, pas « aucune »
    assert classer(avis={"voix": {"emotion": "calme", "intensite": 0.1, "relative": 0.9}})["emotion"] == "aucune"


def test_la_classe_vient_du_juge_sinon_des_evenements_et_des_signaux():
    assert classer(avis={"sens": {"classe": "discussion", "source": "modele", "emotion": "neutre"}},
                   signals={"death": 0.9})["classe"] == "discussion"
    assert classer(signals={"death": 0.9, "victory": 0.4})["classe"] == "mort"
    assert classer(signals={"record": 0.8})["classe"] == "exploit"
    assert classer(signals={"fail": 0.5})["classe"] == "echec"
    assert classer(signals={"laugh": 0.6, "loud": 0.9})["classe"] == "rires"
    assert classer(avis={"sens": {"emotion": "peur", "intensite": 0.7, "source": "lexique"}})["classe"] == "peur"
    assert classer(labels=["compilation", "death", "victory"], signals={"death": 1.0})["classe"] == "mort"
    assert classer(signals={"loud": 0.9, "motion": 0.8})["classe"] is None       # rien de lisible : non mesuré
    assert set(expressions.CLASSES_FR) == set(expressions.CLASSES)


def test_important_score_evenement_majeur_ou_marqueur():
    assert classer(score=1.3)["important"] is True and classer(score=1.3)["detail"]["important_motifs"] == ["score"]
    assert classer(score=1.3, seuil_important=2.0)["important"] is False
    assert classer(score=0.9, seuil_important=0.8)["important"] is True
    assert classer(score=0.1, signals={"victory": 0.5})["detail"]["important_motifs"] == ["evenement"]
    assert classer(score=0.1, signals={"death": 0.9})["important"] is False      # une mort n'est pas « majeure »
    assert classer(score=0.1, origin="marker")["detail"]["important_motifs"] == ["marqueur"]
    assert classer(score=0.1, origin="manual")["important"] is True
    assert classer(score=0.1, signals={"marker": 0.9})["important"] is True


def test_vendeur_potentiel_ou_produit_et_rien_d_invente():
    fort = {"sens": {"potentiel": 70, "produit": False, "source": "modele", "emotion": "neutre"}}
    faible = {"sens": {"potentiel": 69, "produit": False, "source": "modele", "emotion": "neutre"}}
    assert classer(avis=fort)["vendeur"] is True and classer(avis=fort)["detail"]["vendeur_motifs"] == ["potentiel"]
    assert classer(avis=faible)["vendeur"] is False and classer(avis=faible)["potentiel"] == 69
    produit = classer(avis=faible, texte="Allez voir Instant Gaming, le lien est en description",
                      liens=[("Instant Gaming", "https://www.instant-gaming.com/fr/?igr=suko")])
    assert produit["vendeur"] is True and produit["detail"]["produit"] is True
    assert "instant gaming" in produit["detail"]["produit_termes"]
    # Sans passerelle : pas de potentiel, donc « vendeur » n'est connu que si un produit est cité.
    assert classer(texte="on y va tranquille")["vendeur"] is None
    assert classer(texte="on y va tranquille")["detail"]["produit"] is False     # texte lu, rien trouvé
    assert classer(texte=None)["detail"]["produit"] is None                      # pas de texte : non mesuré
    assert classer(texte="ma souris Razer est top", produits=["Razer"])["vendeur"] is True
    assert expressions.SEUIL_VENDEUR == 70 and str(expressions.SEUIL_VENDEUR) in expressions.DEFINITIONS["vendeur"]


def test_mots_cles_de_produit_libelles_domaines_et_liste_du_compte():
    liens = [("Ma chaise", "https://secretlab.eu/fr?ref=suko"), ("", "https://www.amazon.fr/dp/B0")]
    trouve = expressions.mots_produit
    assert trouve("franchement la Secretlab elle est bien", liens) == ["secretlab"]
    assert trouve("je parle de ma chaise", liens) == ["ma chaise"]
    assert trouve("c'est sur Amazon", liens) == ["amazon"]
    assert trouve("rien à voir", liens, ["Razer"]) == []
    assert trouve("avec le code promo SUKO", []) == ["code promo"]
    assert trouve("la chaiselongue", liens) == []                   # mots entiers seulement


# ---------------------------------------------------------------- vie privée

def test_lecture_coupee_aucune_image_du_visage_ne_part():
    image = np.full((90, 160, 3), 200, np.uint8)
    webcam = {"box": [0.0, 0.5, 0.25, 0.5], "face": [0.05, 0.6, 0.1, 0.2], "confidence": 0.9}
    assert expressions.images_du_juge([image], webcam, lecture=True)[0] is image
    masquee = expressions.images_du_juge([image], webcam, lecture=False)[0]
    assert not masquee[45:, :40].any() and masquee[:40, 60:].min() == 200 and image.min() == 200
    # Zone de la webcam inconnue, ou webcam en plein écran : le juge travaille sur le texte seul.
    assert expressions.images_du_juge([image], None, lecture=False) == []
    assert expressions.images_du_juge([image], {"box": None, "face": [0.3, 0.2, 0.3, 0.4], "fullcam": True},
                                      lecture=False) == []
    assert expressions.images_du_juge([image], {"box": None, "face": [0.3, 0.2, 0.1, 0.2]}, lecture=False) == []
    # La zone réglée à la main par le streamer est masquée elle aussi.
    reglee = expressions.images_du_juge([image], webcam, lecture=False, zone_reglee=[0.75, 0.0, 0.25, 0.5])[0]
    assert not reglee[:45, 120:].any() and not reglee[45:, :40].any()


# ---------------------------------------------------------------- l'analyse entière

def _analyser(monkeypatch, tmp_path, *, expressions_on: bool, verdict=VERDICT, cle=True):
    """Analyse d'une vraie petite vidéo (mire + voix de synthèse), passerelle et transcription simulées."""
    from test_bornes import said, synth

    from voilaclip import config, db, services, worker
    from voilaclip.media import audio, transcribe, vision
    from voilaclip.models import Account, TrackedLink
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, transcribe_backend="gateway", ocr_enabled=False, face_emotion=False, voice_emotion=False))
    bodies = passerelle(monkeypatch, verdict, usage={"prompt_tokens": 900, "completion_tokens": 120}) if cle else []
    talk = [(3.0, 9.0), (9.8, 16.0), (16.9, 24.0), (25.0, 31.0), (32.2, 38.0), (39.0, 44.0)]
    texts = ["Bon on commence la partie tranquille.", "Alors là regarde bien ce coffre dans le coin,",
             "je crois que c'est le bon moment pour y aller.", "Non non non c'est pas possible il m'a eu.",
             "Allez voir Instant Gaming le lien est en description", "et cette fois ça passe tranquille."]
    words = [w for text, (a, b) in zip(texts, talk) for w in said(text, a, b)]
    pcm = synth(48.0, talk)
    wav = audio.write_wav(pcm, 0, 48.0, tmp_path / "son.wav")
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=48", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(video)], check=True)
    window = {}
    real_write = audio.write_wav

    def write(samples, a, b, out, sr=16000):
        window.update(a=max(0.0, a), b=b)
        return real_write(samples, a, b, out, sr)

    def fake(path, language=None):
        heard = [w for w in words if w["s"] >= window["a"] and w["e"] <= window["b"]]
        return transcribe.offset(heard, -window["a"])
    monkeypatch.setattr(audio, "write_wav", write)
    monkeypatch.setattr(transcribe, "transcribe", fake)
    # Une webcam incrustée en bas à gauche (la mire n'a pas de visage : on pose la zone trouvée).
    monkeypatch.setattr(vision, "find_webcam", lambda path, info, samples=16: {
        "box": [0.0, 0.5, 0.25, 0.5], "face": [0.05, 0.6, 0.1, 0.2], "confidence": 0.9})
    with db.session() as s:
        acc = services.login_user(s, email="a@example.com", name="A").account_id
        account = s.get(Account, acc)
        account.settings = {**(account.settings or {}), "expressions": expressions_on}
        s.add(TrackedLink(account_id=acc, code="ig", label="Instant Gaming",
                          destination="https://www.instant-gaming.com/fr/?igr=a"))
        source_id = services.create_local_source(s, acc, video).id
        for t in (13.0, 35.0):
            services.add_marker(s, acc, source_id=source_id, t=t)
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    return source_id, bodies


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_l_analyse_remplit_les_colonnes_du_moment(env, monkeypatch, tmp_path):
    from voilaclip import db
    from voilaclip.models import Moment, Source
    source_id, bodies = _analyser(monkeypatch, tmp_path, expressions_on=True)
    with db.session() as s:
        assert s.get(Source, source_id).error == ""
        moments = s.query(Moment).filter(Moment.source_id == source_id).order_by(Moment.peak).all()
        assert len(moments) >= 2 and len(bodies) >= len(moments)          # un seul appel par candidat
        for m in moments:
            assert (m.emotion, m.classe, m.potentiel, m.vendeur) == ("rage", "mort", 82, True)
            assert m.avis["sens"]["criteres"]["accroche"] == 0.9 and m.important is not None
        marques = [min(moments, key=lambda m: abs(m.peak - t)) for t in (13.0, 35.0)]
        for m in marques:
            assert m.important is True and m.avis["classement"]["important_motifs"][-1] == "marqueur"
        produit = marques[1]
        assert produit.avis["classement"]["produit"] is True
        assert "instant gaming" in produit.avis["classement"]["produit_termes"]
    for body in bodies:                                                   # lecture permise : images entières
        for image in images_de(body):
            assert image[image.shape[0] * 3 // 4:, :image.shape[1] // 8].max() > 60


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_lecture_des_expressions_coupee_la_webcam_est_masquee_dans_l_analyse(env, monkeypatch, tmp_path):
    from voilaclip import db
    from voilaclip.models import Moment
    source_id, bodies = _analyser(monkeypatch, tmp_path, expressions_on=False)
    assert bodies
    vues = [image for body in bodies for image in images_de(body)]
    assert vues
    for image in vues:
        h, w = image.shape[:2]
        assert image[h // 2 + 8:, :w // 4 - 8].max() < 40                 # zone de la webcam : noire (JPEG)
        assert image[:h // 2 - 8, w // 4 + 8:].max() > 100                # le reste de l'image est là
    with db.session() as s:
        m = s.query(Moment).filter(Moment.source_id == source_id).first()
        assert "voix" not in m.avis and "visage" not in m.avis and m.classe == "mort"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_sans_passerelle_l_analyse_classe_par_regles_et_laisse_le_reste_non_mesure(env, monkeypatch, tmp_path):
    from voilaclip import db
    from voilaclip.models import Moment
    source_id, _ = _analyser(monkeypatch, tmp_path, expressions_on=True, cle=False)
    with db.session() as s:
        moments = s.query(Moment).filter(Moment.source_id == source_id).all()
        assert moments
        for m in moments:
            assert m.potentiel is None and m.important is not None and m.emotion in expressions.EMOTIONS_MOMENT
            assert m.vendeur in (True, None) and m.avis["sens"]["source"] == "lexique"
        assert any(m.vendeur is True for m in moments)                    # le lien suivi est cité à l'oral


# ---------------------------------------------------------------- reprise des moments déjà en base

def test_la_reprise_remplit_les_moments_deja_en_base_et_ne_refait_rien(env):
    from voilaclip import db, models_mesure, services
    from voilaclip.models import Account, Moment, Source
    with db.session() as s:
        acc = services.login_user(s, email="a@example.com", name="A").account_id
        s.get(Account, acc).settings = {"autopublish": {"enabled": False, "threshold": 0.9}}
        src = Source(account_id=acc, kind="upload", title="v", status="ready", duration=600)
        s.add(src)
        s.flush()
        s.add(Moment(account_id=acc, source_id=src.id, start=10, end=40, peak=20, score=1.0, labels=["rage"],
                     signals={"death": 0.8}, avis={"sens": {"emotion": "rage", "intensite": 0.9, "drole": 0.1,
                                                            "interet": 0.5, "description": "…", "source": "modele"}}))
        s.add(Moment(account_id=acc, source_id=src.id, start=100, end=130, peak=110, score=0.2, origin="manual",
                     labels=["marker"], avis=None))
    with db.session() as s:
        assert models_mesure.reprendre_classement(s) == 2
    with db.session() as s:
        ancien, main = s.query(Moment).order_by(Moment.start).all()
        # Ancien avis du juge : pas de classe ni de potentiel rendus à l'époque, donc règles et « non mesuré ».
        assert (ancien.emotion, ancien.classe, ancien.potentiel, ancien.important, ancien.vendeur) == (
            "rage", "mort", None, True, None)
        assert (main.emotion, main.classe, main.potentiel, main.important, main.vendeur) == (
            None, None, None, True, None)
        assert models_mesure.reprendre_classement(s) == 0                 # idempotente, gratuite ensuite
