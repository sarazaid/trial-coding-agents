"""Moments de parole (voilaclip/media/parole.py) : la transcription entière lue par le modèle de la passerelle,
le vocabulaire donné au moteur de transcription, et le vrai nom du jeu donné au juge."""
import json
import threading
import wave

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


def _mots(*phrases):
    return [w for texte, a, b in phrases for w in said(texte, a, b)]


# ---------------------------------------------------------------- transcription entière

def test_les_morceaux_couvrent_toute_la_video_et_se_recouvrent():
    from voilaclip.media import parole
    parts = parole.morceaux(1500.0)
    assert parts[0] == (0.0, 602.0) and parts[-1][1] == 1500.0
    assert all(b > a for a, b in parts) and all(parts[i + 1][0] < parts[i][1] for i in range(len(parts) - 1))
    assert parole.morceaux(0.0) == []


def test_un_mot_du_recouvrement_n_est_garde_qu_une_fois():
    from voilaclip.media import parole
    w = lambda m, s, e: {"w": m, "s": s, "e": e}
    recolle = parole.recoller([(0.0, 602.0, [w("avant", 590.0, 590.5), w("pile", 599.5, 600.4), w("après", 601.0, 601.5)]),
                               (600.0, 900.0, [w("pile", 599.6, 600.4), w("après", 601.0, 601.5), w("fin", 700.0, 700.3)])])
    assert [x["w"] for x in recolle] == ["avant", "pile", "après", "fin"]


def test_phrases_et_texte_lu_par_le_modele():
    from voilaclip.media import parole
    mots = _mots(("Alors là regarde bien.", 3600.0, 3603.0), ("Non c'est pas possible.", 3605.0, 3607.0))
    lignes = parole.phrases(mots)
    assert [p["texte"] for p in lignes] == ["Alors là regarde bien.", "Non c'est pas possible."]
    texte = parole.texte_horodate(lignes, [(3606.0, "KEKW"), (10.0, "hors tranche")], 3500.0, 3700.0)
    assert "[1:00:00] Alors là regarde bien." in texte and "[1:00:06] KEKW" in texte and "hors tranche" not in texte


def test_un_moment_rendu_par_le_modele_est_remis_dans_les_regles():
    from voilaclip.media import parole
    assert parole.valider({"debut": "x", "fin": 10}, 100.0, 0.0, 100.0) is None
    court = parole.valider({"debut": 50, "fin": 52, "classe": "inconnue", "potentiel": 0.8}, 100.0, 0.0, 100.0)
    assert court["end"] - court["start"] == pytest.approx(15.0) and court["classe"] == "discussion"
    assert court["potentiel"] == 80 and court["start"] <= court["peak"] <= court["end"]
    long = parole.valider({"debut": 10, "fin": 300, "pic": 20}, 400.0, 0.0, 400.0)
    assert long["end"] - long["start"] == parole.LONGUEUR_MAX and long["peak"] == 20


def test_combien_de_moments_selon_la_duree():
    from voilaclip.media import parole
    assert parole.combien(600) == 3 and parole.combien(2 * 3600) == 10 and parole.combien(12 * 3600) == 20


def test_sans_passerelle_aucun_appel(env, monkeypatch):
    from voilaclip.media import parallele, parole
    _reglages(monkeypatch, llm_base_url="", llm_api_key="", moments_parole=True)
    monkeypatch.setattr(parallele, "poster", lambda *a, **k: pytest.fail("aucun appel sans passerelle"))
    assert parole.proposer("Trackmania", _mots(("Bonjour à tous.", 1.0, 2.0)), [], 60.0) == []
    assert not parole.active(None)


def _repondre(monkeypatch, moments, demandes):
    import httpx

    from voilaclip.media import parallele

    def poster(url, **options):
        demandes.append(options["json"])
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": json.dumps({"moments": moments})}}],
                                    "usage": {"prompt_tokens": 1000, "completion_tokens": 200}})
    monkeypatch.setattr(parallele, "poster", poster)


def test_le_modele_propose_sans_doublon_et_dans_l_ordre(env, monkeypatch):
    from voilaclip.media import parole
    _reglages(monkeypatch, llm_base_url="https://gw.example/v1", llm_api_key="k", moments_parole=True)
    demandes = []
    _repondre(monkeypatch, [
        {"debut": 100, "fin": 130, "pic": 120, "titre": "Le flipper", "accroche": "Il est un flipper",
         "classe": "rires", "raison": "Chute nette.", "potentiel": 70, "citation": "je suis un flipper"},
        {"debut": 105, "fin": 135, "titre": "Doublon", "potentiel": 60},
        {"debut": 300, "fin": 340, "titre": "La pub cachée", "classe": "rage", "potentiel": 90},
        "pas un objet"], demandes)
    mots = _mots(("Je suis un flipper quoi.", 110.0, 115.0))
    trouves = parole.proposer("Trackmania", mots, [(112.0, "MDR")], 600.0, n=5)
    assert [m["titre"] for m in trouves] == ["La pub cachée", "Le flipper"]
    assert trouves[1]["citation"] == "je suis un flipper" and trouves[1]["classe"] == "rires"
    corps = demandes[0]
    assert corps["model"] and "temperature" not in corps and corps["response_format"] == {"type": "json_object"}
    assert "Jeu : Trackmania" in corps["messages"][1]["content"] and "MDR" in corps["messages"][1]["content"]


def test_une_reponse_illisible_saute_la_tranche(env, monkeypatch):
    import httpx

    from voilaclip.media import parallele, parole
    _reglages(monkeypatch, llm_base_url="https://gw.example/v1", llm_api_key="k", moments_parole=True)
    monkeypatch.setattr(parallele, "poster", lambda url, **o: httpx.Response(
        200, request=httpx.Request("POST", url), json={"choices": [{"message": {"content": "pas du JSON"}}]}))
    assert parole.proposer("Trackmania", _mots(("Salut.", 1.0, 2.0)), [], 60.0) == []


def test_un_espace_peut_couper_les_moments_de_parole(env, monkeypatch):
    from types import SimpleNamespace

    from voilaclip.media import parole
    _reglages(monkeypatch, llm_base_url="https://gw.example/v1", llm_api_key="k", moments_parole=True)
    assert parole.active(SimpleNamespace(settings={}))
    assert not parole.active(SimpleNamespace(settings={"moments_parole": False}))
    _reglages(monkeypatch, moments_parole=False)
    assert not parole.active(SimpleNamespace(settings={}))


# ---------------------------------------------------------------- vocabulaire de la transcription

def test_le_vocabulaire_du_live():
    from voilaclip.media import transcribe
    assert transcribe.vocabulaire_du_live("SuKoPlay", "Trackmania", ["bump", "Bump", "stab"]) == (
        "Live de SuKoPlay sur Trackmania. Mots : bump, stab.")
    assert transcribe.vocabulaire_du_live("SuKoPlay", "Autre jeu (mode générique)") == "Live de SuKoPlay."
    assert transcribe.vocabulaire_du_live() == ""
    assert len(transcribe.vocabulaire_propre("mot " * 300)) <= transcribe.VOCABULAIRE_MAX
    assert '"' not in transcribe.vocabulaire_propre('un "test" <b>')


def _wav(path, secondes=1.0):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * secondes))
    return path


def test_le_vocabulaire_part_avec_la_transcription_et_seulement_lui(env, monkeypatch, tmp_path):
    import httpx

    from voilaclip.media import transcribe
    _reglages(monkeypatch, transcribe_backend="gateway", llm_base_url="https://gw.example/v1", llm_api_key="k")
    corps = []

    def handler(request):
        corps.append(request.read())
        return httpx.Response(200, json={"words": [{"word": "salut", "start": 0.1, "end": 0.4}]})
    monkeypatch.setattr(transcribe.httpx, "post",
                        lambda *a, **k: httpx.Client(transport=httpx.MockTransport(handler)).post(*a, **k))
    wav = _wav(tmp_path / "a.wav")
    with transcribe.contexte("Live de SuKoPlay sur Trackmania."):
        assert transcribe.transcribe(wav) == [{"w": "salut", "s": 0.1, "e": 0.4}]
        assert transcribe._vocabulaire() == "Live de SuKoPlay sur Trackmania."
    transcribe.transcribe(wav)
    transcribe.transcribe(wav, vocabulaire="Live de Zed.")
    assert b'name="prompt"' in corps[0] and b"SuKoPlay" in corps[0]
    assert b'name="prompt"' not in corps[1] and b"Live de Zed." in corps[2]
    assert transcribe._vocabulaire() == ""


def test_le_son_passe_decode_au_moteur_local(tmp_path):
    from voilaclip.media import transcribe
    with wave.open(str(tmp_path / "b.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(np.array([0, 16384, -32768], dtype=np.int16).tobytes())
    assert transcribe._wav_float32(tmp_path / "b.wav").tolist() == [0.0, 0.5, -1.0]


# ---------------------------------------------------------------- le vrai jeu pour le juge

def test_le_nom_du_jeu_a_un_instant():
    from voilaclip import jeu
    chapitres = [{"debut": 0.0, "fin": 100.0, "nom": "Trackmania"}, {"debut": 100.0, "fin": 200.0, "nom": "Just Chatting"}]
    assert jeu.nom_a(chapitres, 50.0) == "Trackmania"
    assert jeu.nom_a(chapitres, 150.0) == "" and jeu.nom_a(chapitres, 500.0) == "" and jeu.nom_a(None, 5.0) == ""


# ---------------------------------------------------------------- dans l'analyse

@sans_ffmpeg
def test_l_analyse_ajoute_les_moments_de_parole(env, monkeypatch, tmp_path):
    """Vraie petite vidéo, passerelle simulée : la transcription entière remplace celles des fenêtres, le modèle
    propose un passage que les signaux n'avaient pas, qui devient un moment « parole » avec son idée de titre."""
    import httpx

    from voilaclip import db, services, worker
    from voilaclip.media import audio, expressions, transcribe, vision
    from voilaclip.models import Moment, Source
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, transcribe_backend="gateway", ocr_enabled=True, face_emotion=True, voice_emotion=True,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True, moments_parole=True,
              analyse_parallele=2, passerelle_parallele=3)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    mots = [w for texte, (a, b) in zip(TEXTS, TALK) for w in said(texte, a, b)]
    fenetres, transcrits, jeux_vus, verrou = {}, [], [], threading.Lock()
    vraie = audio.write_wav

    def write(samples, a, b, out, sr=16000):
        with verrou:
            fenetres[str(out)] = (max(0.0, a), b)
        return vraie(samples, a, b, out, sr)

    def transcrire(path, language=None):
        a, b = fenetres[str(path)]
        transcrits.append((a, b, transcribe._vocabulaire()))
        return transcribe.offset([w for w in mots if w["s"] >= a and w["e"] <= b], -a)

    def passerelle(request):
        contenu = json.loads(request.read())["messages"][1]["content"]
        if isinstance(contenu, str):     # moments de parole : la transcription entière, en texte
            assert "[0:00:54] Bon allez on continue vers la sortie." in contenu
            reponse = {"moments": [{"debut": 54, "fin": 67, "pic": 62, "titre": "La sortie, enfin",
                                    "accroche": "On a gagné", "classe": "victoire", "raison": "Chute nette.",
                                    "potentiel": 85, "citation": "Let's go on a gagné la partie."}]}
        else:
            jeux_vus.append(contenu[0]["text"].split("\n")[0])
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
        user = services.login_user(s, email="parole@example.com", name="SuKoPlay")
        source_id = services.create_local_source(s, user.account_id, video).id
        services.add_marker(s, user.account_id, source_id=source_id, t=13.0)
        s.get(Source, source_id).chapters = [{"debut": 0.0, "fin": 72.0, "nom": "Trackmania"}]
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.error == "", src.error
        moments = s.query(Moment).filter(Moment.source_id == source_id).all()
        analyse = src.analysis
    # Une seule transcription (la vidéo entière, un morceau), avec le vocabulaire du live ; aucune par fenêtre.
    assert len(transcrits) == 1 and transcrits[0][:2] == (0.0, 72.0)
    assert transcrits[0][2] == "Live de SuKoPlay sur Trackmania."
    assert analyse["parole"]["propositions"] == 1 and analyse["jeu_du_juge"] == "Trackmania"
    assert jeux_vus and set(jeux_vus) == {"Jeu : Trackmania"}     # le juge sait à quoi joue le streamer
    paroles = [m for m in moments if m.origin == "parole"] or [m for m in moments if "parole" in (m.labels or [])]
    assert len(paroles) == 1
    m = paroles[0]
    assert "parole" in m.labels and m.signals["parole"] == 0.85 and m.avis["parole"]["titre"] == "La sortie, enfin"
    assert m.transcript and all(w["s"] >= m.start - 30 for w in m.transcript)
    assert all(mo.avis["sens"]["source"] == "modele" for mo in moments if mo.avis and mo.avis.get("sens"))


def test_les_phrases_fantomes_de_la_transcription_sont_retirees():
    from voilaclip.media import transcribe
    mots = _mots(("Oh le bump !", 1.0, 2.0), ("Sous-titres réalisés par la communauté d'Amara.org", 3.0, 6.0),
                 ("Merci d'avoir regardé.", 7.0, 8.0), ("Subtitles by the Amara.org community", 9.0, 10.0), ("GG", 11.0, 12.0))
    propres = transcribe.clean_words(mots)
    texte = transcribe.text_of(propres)
    assert "Amara" not in texte and "Subtitles" not in texte
    assert "Oh le bump" in texte and "Merci d'avoir regardé." in texte and texte.endswith("GG")
    suite = next(w for w in propres if w["w"] == "Merci")
    assert suite.get("p") == 1     # la phrase d'après garde sa marque de début


def test_les_jetons_parakeet_deviennent_des_mots():
    from voilaclip.media import transcribe
    mots = transcribe.mots_de_jetons(3.65, 4.89, [" Ah", " ou", "ais", " j", "'", "é", "tais", " pas", " lo", "in", "."],
                                     [0.0, 0.32, 0.48, 0.56, 0.64, 0.64, 0.72, 0.88, 0.96, 1.04, 1.12])
    assert [m["w"] for m in mots] == ["Ah", "ouais", "j'étais", "pas", "loin."]
    assert mots[0]["s"] == 3.65 and mots[1]["s"] == 3.97 and mots[0]["e"] == mots[1]["s"] and mots[-1]["e"] == 4.89
    assert transcribe.mots_de_jetons(0.0, 1.0, [], []) == []
