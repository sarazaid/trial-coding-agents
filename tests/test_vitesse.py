"""Vitesse de l'analyse : ce qui se mène de front ne change rien à ce qu'elle trouve.

- un seul décodage rend, à l'octet près, les images que deux décodages rendaient ;
- le balayage de l'image et l'émotion du visage donnent le même résultat seuls ou en une passe ;
- l'analyse entière (vraie petite vidéo, transcription et passerelle simulées) trouve les mêmes moments
  l'un après l'autre et à plusieurs, et ces moments sont ceux de la RÉFÉRENCE ci-dessous, relevée sur le
  code d'avant le lot « vitesse » (commit 0931929) : le test échoue si l'analyse change de résultat.
"""
import dataclasses
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from test_bornes import said, synth

sans_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")

# Ce que l'analyse trouvait avant le lot (commit 0931929) sur la vidéo de `_video` : relevé par
# `VITESSE_REFERENCE=<fichier> pytest tests/test_vitesse.py -k reference` lancé sur ce commit.
# Tolérances de la comparaison : bornes et pic à 0,5 s, score à 0,02, mêmes étiquettes.
# Lot « modes » (18/11/2026) : un short = une réaction (hausse de voix), ≈ 30 s avant et 15 s après ; sur cette vidéo
# de 72 s, le marqueur du streamer et la voix forte de la 7e phrase (relevé VITESSE_REFERENCE du 18/11/2026).
REFERENCE = [
    {"pic": 13.0, "debut": 0.0, "fin": 38.3, "score": 1.968, "etiquettes": ["surprise", "marker", "laugh"],
     "classe": "discussion", "emotion": "surprise"},
    {"pic": 48.0, "debut": 16.4, "fin": 61.1, "score": 1.701,
     "etiquettes": ["surprise", "laugh", "scream", "loud", "keywords", "voix"], "classe": "discussion",
     "emotion": "surprise"},
]
TOLERANCE_BORNES, TOLERANCE_SCORE = 0.5, 0.02

TALK = [(3.0, 9.0), (9.8, 16.0), (16.9, 24.0), (25.0, 31.0), (32.2, 38.0), (39.0, 44.0), (47.0, 52.5), (54.0, 60.0),
        (61.5, 67.0)]
TEXTS = ["Bon on commence la partie tranquille.", "Alors là regarde bien ce coffre dans le coin,",
         "je crois que c'est le bon moment pour y aller.", "Non non non c'est pas possible il m'a eu.",
         "Attends je recommence tout de suite", "et cette fois ça passe tranquille.",
         "Oh mon dieu regarde ça c'est incroyable !", "Bon allez on continue vers la sortie.",
         "Let's go on a gagné la partie."]
DUREE = 72.0
WEBCAM = {"box": [0.0, 0.5, 0.25, 0.5], "face": [0.05, 0.6, 0.1, 0.2], "confidence": 0.9}


def _video(dossier: Path) -> tuple[Path, np.ndarray]:
    """Mire animée de 72 s (640×360, 25 images/s, une image clé toutes les 5 s), grise de 40 à 44 s, avec une
    « voix » de synthèse plus forte sur la 7e phrase. Toujours la même, à l'octet près (un seul fil d'encodage)."""
    from voilaclip.media import audio
    pcm = synth(DUREE, TALK).astype(np.float64)
    pcm[int(47.0 * 16000):int(52.5 * 16000)] *= 2.2
    pcm = np.clip(pcm, -32767, 32767).astype(np.int16)
    wav = audio.write_wav(pcm, 0, DUREE, dossier / "son.wav")
    video = dossier / "live.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size=640x360:rate=25:duration={DUREE}", "-i", str(wav),
                    "-vf", "hue=s='if(between(t,40,44),0,1)'", "-c:v", "libx264", "-preset", "ultrafast",
                    "-threads", "1", "-g", "125", "-bf", "0", "-c:a", "aac", "-b:a", "128k", "-shortest", str(video)],
                   check=True)
    return video, pcm


# ---------------------------------------------------------------- faux moteurs, sûrs à plusieurs fils

def _faux_visage(monkeypatch):
    """Un « visage » toujours au milieu de la zone, dont l'expression suit la luminosité de l'image :
    le résultat dépend donc des images reçues, et de leur ordre."""
    from voilaclip.media import expressions, vision
    monkeypatch.setattr(expressions, "_session", lambda name: object())

    def visages(rgb, min_size=24):
        h, w = rgb.shape[:2]
        return [(w * 0.25, h * 0.25, w * 0.5, h * 0.5)]

    def expression(face_rgb):
        v = (int(face_rgb.astype(np.int64).sum()) % 97) / 97.0     # une autre image : une autre valeur
        return np.array([1.0 - v, v, 0, 0, 0, 0, 0, 0], dtype=np.float64)
    monkeypatch.setattr(vision, "detect_faces", visages)
    monkeypatch.setattr(expressions, "face_probs", expression)


def _faux_texte(monkeypatch):
    """« YOU DIED » lu sur une image grise, rien ailleurs ; garde le fil de chaque lecture."""
    from voilaclip.media import vision
    fils = []

    def lire(image):
        fils.append(threading.current_thread().name)
        sat = image.max(axis=2).astype(np.int16) - image.min(axis=2)
        return "YOU DIED" if float(sat.mean()) < 12 else ""
    monkeypatch.setattr(vision, "read_text", lire)
    return fils


def _reglages(monkeypatch, **valeurs):
    from voilaclip import config
    connus = {f.name for f in dataclasses.fields(config.settings)}
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, **{k: v for k, v in valeurs.items() if k in connus}))


# ---------------------------------------------------------------- un seul décodage

@sans_ffmpeg
def test_un_seul_decodage_rend_les_memes_images(tmp_path):
    from voilaclip.media import ffmpeg
    video, _ = _video(tmp_path)
    decoupe = (64, 180, 160, 120)
    for options in ({"fps": 1.0}, {"fps": 0.2, "keyframes_only": True}):
        grandes = [(t, f.copy()) for t, f in ffmpeg.iter_frames(video, width=640, height=360, **options)]
        petites = [(t, f.copy()) for t, f in ffmpeg.iter_frames(video, width=320, height=240, crop=decoupe, **options)]
        ensemble = [(t, [v.copy() for v in vues]) for t, vues in ffmpeg.iter_frames_multi(
            video, sorties=[(640, 360, None), (320, 240, decoupe)], **options)]
        assert len(grandes) == len(petites) == len(ensemble) >= 14
        for (t1, grande), (t2, petite), (t, (a, b)) in zip(grandes, petites, ensemble):
            assert t1 == t2 == t
            assert a.shape == (360, 640, 3) and b.shape == (240, 320, 3)
            assert np.array_equal(a, grande) and np.array_equal(b, petite)
    # La plus petite vue en premier : chaque vue garde sa taille, complétée de noir puis recoupée.
    _, (b, a) = next(iter(ffmpeg.iter_frames_multi(video, fps=1.0, sorties=[(320, 240, decoupe), (640, 360, None)],
                                                   start=10.0, duration=1.0)))
    assert np.array_equal(a, ffmpeg.grab_frame(video, 10.0, 640, 360))
    assert b.shape == (240, 320, 3) and b.flags["C_CONTIGUOUS"] and b.any()


@sans_ffmpeg
def test_balayage_et_visage_en_une_passe_comme_en_deux(env, monkeypatch, tmp_path):
    from voilaclip.media import balayage, ffmpeg
    video, _ = _video(tmp_path)
    info = ffmpeg.probe(video)
    _faux_visage(monkeypatch)
    fils = _faux_texte(monkeypatch)
    decodages = []
    vrai = ffmpeg.iter_frames_multi

    def compte(path, **kw):
        decodages.append(len(kw["sorties"]))
        return vrai(path, **kw)
    monkeypatch.setattr(ffmpeg, "iter_frames_multi", compte)

    resultats = {}
    for mode in (1, 2):
        _reglages(monkeypatch, analyse_parallele=mode, ocr_enabled=True, face_emotion=True)
        del decodages[:], fils[:]
        vr, face = balayage.image_et_visage(video, info, "generic", webcam=WEBCAM, visage=True)
        resultats[mode] = (vr, face)
        if mode == 1:      # comme avant : deux décodages, tout dans le fil appelant
            assert decodages == [1, 1] and set(fils) == {threading.current_thread().name}
        else:              # un décodage à deux vues, le texte lu dans les fils du groupe local
            assert decodages == [2] and fils and all(nom.startswith("analyse-local") for nom in fils)
    (vr1, face1), (vr2, face2) = resultats[1], resultats[2]
    assert face1.frames == face2.frames >= 70 and face1.dominant == face2.dominant and face1.dominant
    assert np.array_equal(face1.signal, face2.signal) and face1.signal.max() > 0
    assert np.array_equal(vr1.motion, vr2.motion) and np.array_equal(vr1.static, vr2.static)
    assert vr1.events == vr2.events and vr1.ocr_calls == vr2.ocr_calls >= 4
    assert any(e["kind"] == "death" and 39 <= e["t"] <= 45 for e in vr2.events)
    # Lecture des expressions coupée : aucune image du visage n'est décodée ni lue.
    del decodages[:]
    vr3, face3 = balayage.image_et_visage(video, info, "generic", webcam=WEBCAM, visage=False)
    assert decodages == [1] and face3.frames == 0 and not face3.signal.any() and vr3.events == vr2.events


def test_un_seul_decodage_quand_les_cadences_sont_multiples():
    from voilaclip.media.balayage import un_sur
    assert un_sur(1.0, 1.0) == 1 and un_sur(0.5, 0.5) == 1          # même pas : comme avant
    assert un_sur(0.5, 1.0) == 2                                     # vidéo de plus de 2 h : une image sur deux
    assert un_sur(1.0, 0.5) == 0 and un_sur(0.4, 1.0) == 0           # pas multiples : deux décodages
    assert un_sur(0.0, 1.0) == 0 and un_sur(1.0, 0.0) == 0


@sans_ffmpeg
def test_une_video_de_plus_de_deux_heures_n_est_decodee_qu_une_fois(env, monkeypatch, tmp_path):
    """Rediffusion YouTube de plus de 2 h : balayage à 0,5 image/s, visage à 1 image/s. Avant : deux décodages de
    toute la vidéo. Maintenant un seul, dont le balayage prend une image sur deux ; le visage ne change pas."""
    import itertools

    from voilaclip.media import balayage, ffmpeg, vision
    video, _ = _video(tmp_path)
    info = ffmpeg.probe(video)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    monkeypatch.setattr(vision, "cadences", lambda path, info: (0.5, 1.0, False))
    decodages, vrai = [], ffmpeg.iter_frames_multi

    def compte(path, **kw):
        decodages.append((len(kw["sorties"]), kw["fps"]))
        return vrai(path, **kw)
    monkeypatch.setattr(ffmpeg, "iter_frames_multi", compte)
    vus, vrai_scan = [], vision.scan

    def scan(path, info, game_key="generic", **kw):
        def notees(images):
            for t, image in images:
                vus.append(t)
                yield t, image
        if kw.get("frames") is not None:
            kw["frames"] = notees(kw["frames"])
        vus.append(("cadence", kw.get("cadence")))
        return vrai_scan(path, info, game_key, **kw)
    monkeypatch.setattr(vision, "scan", scan)

    resultats = {}
    for mode in (1, 2):
        _reglages(monkeypatch, analyse_parallele=mode, ocr_enabled=True, face_emotion=True)
        del decodages[:], vus[:]
        resultats[mode] = balayage.image_et_visage(video, info, "generic", webcam=WEBCAM, visage=True)
        if mode == 1:      # un seul fil : deux décodages, chacun à sa cadence (comme avant)
            assert decodages == [(1, 0.5), (1, 1.0)]
        else:              # un décodage à deux vues, à la cadence du visage
            assert decodages == [(2, 1.0)]
            assert vus[0] == ("cadence", (0.5, False))
            temps = vus[1:]
            assert len(temps) >= 35 and temps[:4] == [0.0, 2.0, 4.0, 6.0]            # une image sur deux
            assert all(abs(b - a - 2.0) < 1e-6 for a, b in itertools.pairwise(temps))
    (vr1, face1), (vr2, face2) = resultats[1], resultats[2]
    # le visage reçoit exactement les mêmes images dans les deux cas
    assert face1.frames == face2.frames >= 70 and np.array_equal(face1.signal, face2.signal) and face1.signal.max() > 0
    # le balayage voit des images voisines d'une demi-seconde : même longueur, même mort trouvée au même endroit
    assert len(vr1.motion) == len(vr2.motion) and vr2.ocr_calls >= 2
    assert any(e["kind"] == "death" and 38 <= e["t"] <= 46 for e in vr2.events)
    assert threading.active_count() < 20


@sans_ffmpeg
def test_une_erreur_dans_la_lecture_du_visage_remonte_sans_bloquer(env, monkeypatch, tmp_path):
    from voilaclip.media import balayage, expressions, ffmpeg
    video, _ = _video(tmp_path)
    info = ffmpeg.probe(video)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    _reglages(monkeypatch, analyse_parallele=2, face_emotion=True)
    vues = []

    def casse(face_rgb):
        vues.append(1)
        if len(vues) == 5:
            raise RuntimeError("modèle en panne")
        return np.array([0.5, 0.5, 0, 0, 0, 0, 0, 0])
    monkeypatch.setattr(expressions, "face_probs", casse)
    debut = time.time()
    with pytest.raises(RuntimeError, match="modèle en panne"):
        balayage.image_et_visage(video, info, "generic", webcam=WEBCAM, visage=True)
    assert time.time() - debut < 60 and not [f for f in threading.enumerate() if f.name == "analyse-visage"]


# ---------------------------------------------------------------- l'analyse entière

def _analyser(monkeypatch, video: Path, pcm: np.ndarray, *, local: int, passerelle: int, email: str,
              transcription=None) -> dict:
    """Analyse la vidéo par le worker ; transcription, juge, voix, visage et texte simulés (mais dépendants
    de ce qu'ils reçoivent). Rend ce que l'analyse a trouvé, et les fils qui ont servi."""
    import httpx

    from voilaclip import db, services, worker
    from voilaclip.media import audio, expressions, transcribe, vision
    from voilaclip.models import Moment, Source
    from voilaclip.models_mesure import Usage
    # La RÉFÉRENCE a été relevée avec la lecture de la voix par expressions.voice_window, simulée plus bas : l'intensité
    # sans modèle (VOIX_PROSODIE, 21/11/2026), qui la remplace en production, est coupée ici pour garder cette mesure.
    _reglages(monkeypatch, transcribe_backend="gateway", ocr_enabled=True, face_emotion=True, voice_emotion=True,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True,
              analyse_parallele=local, passerelle_parallele=passerelle, voix_prosodie=False)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    words = [w for text, (a, b) in zip(TEXTS, TALK) for w in said(text, a, b)]
    fenetres: dict[str, tuple[float, float]] = {}
    fils = {"transcription": [], "juge": [], "voix": []}
    en_cours = {"n": 0, "max": 0}
    verrou = threading.Lock()
    real_write = audio.write_wav

    def write(samples, a, b, out, sr=16000):          # la fenêtre que l'analyse donne à transcrire, par fichier
        with verrou:
            fenetres[str(out)] = (max(0.0, a), b)
        return real_write(samples, a, b, out, sr)

    def transcrire(path, language=None):
        fils["transcription"].append(threading.current_thread().name)
        a, b = fenetres[str(path)]
        time.sleep(0.05)
        return transcribe.offset([w for w in words if w["s"] >= a and w["e"] <= b], -a)

    def voix(samples, start, end, **kw):
        fils["voix"].append(threading.current_thread().name)
        part = np.asarray(samples[int(max(0, start) * 16000):int(end * 16000)], dtype=np.float64)
        return {"intensite": round(min(1.0, float(np.sqrt(np.mean(part ** 2))) / 6000), 3), "emotion": "joie",
                "t": round(start, 2)}

    def passerelle_simulee(request):
        fils["juge"].append(threading.current_thread().name)
        with verrou:
            en_cours["n"] += 1
            en_cours["max"] = max(en_cours["max"], en_cours["n"])
        # Un appel « dure » assez pour que deux appels lancés ensemble se chevauchent même sur une machine très chargée
        # (à 0,1 s, le test tombait dès que la suite tournait à côté d'autres : chaque fil démarrait après la fin du précédent).
        time.sleep(0.5)
        contenu = json.loads(request.read())["messages"][1]["content"]
        texte, images = contenu[0]["text"], [c for c in contenu if c["type"] == "image_url"]
        n = len(texte)
        verdict = {"emotion": ("rage", "joie", "surprise")[n % 3], "intensite": round(0.3 + (n % 7) / 10, 2),
                   "drole": 0.2, "interet": round(0.3 + (n % 5) / 10, 2), "description": f"{len(images)} images",
                   "classe": ("mort", "exploit", "discussion")[n % 3], "potentiel": 40 + n % 50, "accroche": 0.9,
                   "chute": 0.7, "clarte": 0.6, "raison": "Situation posée.", "produit": False}
        with verrou:
            en_cours["n"] -= 1
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(verdict)}}],
                                         "usage": {"prompt_tokens": 900, "completion_tokens": 120}})
    client = httpx.Client(transport=httpx.MockTransport(passerelle_simulee))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    monkeypatch.setattr(audio, "write_wav", write)
    monkeypatch.setattr(transcribe, "transcribe", transcription or transcrire)
    monkeypatch.setattr(expressions, "voice_window", voix)
    monkeypatch.setattr(vision, "find_webcam", lambda path, info, samples=16: dict(WEBCAM))
    with db.session() as s:
        acc = services.login_user(s, email=email, name=email).account_id
        source_id = services.create_local_source(s, acc, video).id
        for t in (13.0, 35.0):                       # deux marqueurs du streamer : deux moments à coup sûr
            services.add_marker(s, acc, source_id=source_id, t=t)
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.error == "", src.error
        analyse = {k: v for k, v in (src.analysis or {}).items()
                   if k not in ("seconds", "etapes", "etapes_detail", "parallele")}
        moments = [{"pic": m.peak, "debut": m.start, "fin": m.end, "score": m.score, "rang": m.rank,
                    "etiquettes": list(m.labels), "signaux": dict(m.signals), "origine": m.origin,
                    "emotion": m.emotion, "classe": m.classe, "potentiel": m.potentiel, "avis": m.avis,
                    "mots": [w["w"] for w in m.transcript or []]}
                   for m in s.query(Moment).filter(Moment.source_id == source_id).order_by(Moment.peak).all()]
        jetons = s.query(Usage).filter(Usage.source_id == source_id, Usage.kind == "jetons_entree").all()
        assert len(jetons) == len(fils["juge"]) and all(u.job_id for u in jetons)   # mesure rattachée à la tâche
        etapes = (src.analysis or {}).get("etapes") or {}
    return {"analyse": analyse, "moments": moments, "fils": fils, "ensemble": en_cours["max"], "etapes": etapes}


def _resume(moments: list[dict]) -> list[dict]:
    return [{"pic": m["pic"], "debut": m["debut"], "fin": m["fin"], "score": m["score"],
             "etiquettes": m["etiquettes"], "classe": m["classe"], "emotion": m["emotion"]} for m in moments]


@sans_ffmpeg
def test_l_analyse_trouve_la_meme_chose_seule_ou_a_plusieurs(env, monkeypatch, tmp_path):
    video, pcm = _video(tmp_path)
    seule = _analyser(monkeypatch, video, pcm, local=1, passerelle=1, email="seule@example.com")
    principal = threading.current_thread().name
    assert all(set(noms) == {principal} for noms in seule["fils"].values()) and seule["ensemble"] == 1

    ensemble = _analyser(monkeypatch, video, pcm, local=2, passerelle=6, email="ensemble@example.com")
    assert all(n.startswith("analyse-passerelle") for n in ensemble["fils"]["juge"] + ensemble["fils"]["transcription"])
    assert all(n.startswith("analyse-local") for n in ensemble["fils"]["voix"])
    assert ensemble["ensemble"] >= 2                                 # les avis du modèle se demandent ensemble
    assert len(ensemble["fils"]["juge"]) == len(seule["fils"]["juge"]) >= 2   # un seul appel par candidat

    # Le même résultat, à la valeur près : moments, bornes, scores, étiquettes, avis, mots, courbe, événements.
    assert json.dumps(ensemble["moments"], sort_keys=True) == json.dumps(seule["moments"], sort_keys=True)
    assert json.dumps(ensemble["analyse"], sort_keys=True) == json.dumps(seule["analyse"], sort_keys=True)
    assert len(seule["moments"]) >= 2 and seule["analyse"]["visage"]["images"] >= 70
    assert seule["analyse"]["transcription"] == "ok" and seule["analyse"]["ocr_calls"] >= 4
    # Les phases se suivent et couvrent l'analyse.
    assert {"son", "webcam", "image", "candidats", "transcription", "bornes", "avis", "ecriture"} <= set(
        ensemble["etapes"])

    # … et c'est ce que l'analyse trouvait avant le lot.
    trouve = _resume(ensemble["moments"])
    if os.environ.get("VITESSE_REFERENCE"):
        Path(os.environ["VITESSE_REFERENCE"]).write_text(json.dumps(trouve, ensure_ascii=False, indent=1), "utf-8")
    assert len(trouve) == len(REFERENCE), trouve
    for attendu, m in zip(REFERENCE, trouve):
        for cle in ("pic", "debut", "fin"):
            assert abs(m[cle] - attendu[cle]) <= TOLERANCE_BORNES, (cle, attendu, m)
        assert abs(m["score"] - attendu["score"]) <= TOLERANCE_SCORE, (attendu, m)
        assert (m["etiquettes"], m["classe"], m["emotion"]) == (
            attendu["etiquettes"], attendu["classe"], attendu["emotion"]), (attendu, m)


@sans_ffmpeg
def test_reference_de_l_analyse(env, monkeypatch, tmp_path):
    """Relève la référence (`VITESSE_REFERENCE=<fichier>`), sur n'importe quel commit : sans les réglages du
    lot quand le code ne les connaît pas."""
    if not os.environ.get("VITESSE_REFERENCE"):
        pytest.skip("relevé de la référence : VITESSE_REFERENCE=<fichier>")
    video, pcm = _video(tmp_path)
    trouve = _resume(_analyser(monkeypatch, video, pcm, local=1, passerelle=1, email="ref@example.com")["moments"])
    Path(os.environ["VITESSE_REFERENCE"]).write_text(json.dumps(trouve, ensure_ascii=False, indent=1), "utf-8")


@sans_ffmpeg
def test_une_transcription_en_panne_ne_fait_pas_echouer_l_analyse(env, monkeypatch, tmp_path):
    """Une panne de la transcription : l'analyse finit, dit « indisponible », et n'insiste pas."""
    from voilaclip.media import transcribe
    video, pcm = _video(tmp_path)
    for local, passerelle, email in ((1, 1, "p1@example.com"), (2, 6, "p6@example.com")):
        appels = []

        def en_panne(path, language=None, appels=appels):
            appels.append(path)
            raise transcribe.TranscriptionUnavailable("transcription refusée (503)")
        resultat = _analyser(monkeypatch, video, pcm, local=local, passerelle=passerelle, email=email,
                             transcription=en_panne)
        assert resultat["analyse"]["transcription"] == "indisponible"
        assert len(resultat["moments"]) >= 2 and all(not m["mots"] for m in resultat["moments"])
        # L'un après l'autre : un seul essai ; à plusieurs : au plus ceux déjà partis ensemble.
        assert len(appels) == 1 if passerelle == 1 else 1 <= len(appels) <= passerelle


@sans_ffmpeg
def test_un_son_a_moitie_ecrit_n_est_jamais_lu(env, monkeypatch, tmp_path):
    """Le son se prépare dans son propre fil. Si l'image fait échouer l'analyse pendant ce temps, ce fil
    continue : le nouvel essai (30 s plus tard) et le rendu ne doivent trouver `audio.pcm` qu'entier."""
    from voilaclip import db, pipeline, services, storage, worker
    from voilaclip.media import ffmpeg, vision
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, analyse_parallele=2, passerelle_parallele=2, transcribe_backend="none",
              semantic_judge=False, ocr_enabled=False, face_emotion=False, voice_emotion=False)
    a_moitie, suite = threading.Event(), threading.Event()
    vraie = ffmpeg.extract_pcm
    entier = {}

    def lente(path, out, sr=16000):
        vraie(path, tmp_path / "entier.pcm", sr)
        octets = (tmp_path / "entier.pcm").read_bytes()
        entier["taille"] = len(octets)
        with open(out, "wb") as fh:
            fh.write(octets[:len(octets) // 2])
            fh.flush()
            a_moitie.set()
            suite.wait(30)
            fh.write(octets[len(octets) // 2:])
        return out

    def image_en_panne(path, info, samples=16):
        assert a_moitie.wait(30)
        raise RuntimeError("image illisible")
    monkeypatch.setattr(ffmpeg, "extract_pcm", lente)
    monkeypatch.setattr(vision, "find_webcam", image_en_panne)
    with db.session() as s:
        compte = services.login_user(s, email="moitie@example.com", name="Moitié").account_id
        source_id = services.create_local_source(s, compte, video).id
    assert worker.run_one("essai", ["ingest"])
    son = storage.work_dir(compte, source_id, "analyse") / "audio.pcm"
    try:
        with pytest.raises(RuntimeError, match="image illisible"):
            pipeline.analyze({"source_id": source_id})
        assert entier["taille"] > 2_000_000 and not son.exists()   # l'extraction est en cours : rien de lisible
    finally:
        suite.set()
        fin = time.time() + 30
        while time.time() < fin and [f for f in threading.enumerate() if f.name == "analyse-a-part"]:
            time.sleep(0.05)
    assert not [f for f in threading.enumerate() if f.name == "analyse-a-part"]
    assert son.stat().st_size == entier["taille"]                  # fini : le fichier arrive d'un coup, entier
    assert [p.name for p in son.parent.iterdir()] == ["audio.pcm"]   # aucun fichier partiel laissé
    # Le nouvel essai lit ce son entier, sans le refaire, et l'analyse aboutit.
    monkeypatch.setattr(vision, "find_webcam", lambda path, info, samples=16: None)
    monkeypatch.setattr(ffmpeg, "extract_pcm", lambda *a, **k: pytest.fail("le son est déjà là"))
    pipeline.analyze({"source_id": source_id})
    with db.session() as s:
        from voilaclip.models import Source
        assert s.get(Source, source_id).status in ("ready", "rendering")


# ---------------------------------------------------------------- durée de l'analyse, écrite pour être lue

def test_la_duree_de_l_analyse_se_lit():
    from voilaclip.web.deps import duree_lisible
    assert duree_lisible(2325.0) == "38 min 45 s"
    assert duree_lisible(2120.4, "en") == "35 min 20 s"
    assert duree_lisible(45.4) == "45 s" and duree_lisible(0.3) == "0 s" and duree_lisible(None) == "0 s"
    assert duree_lisible(59.6) == "1 min" and duree_lisible(120) == "2 min" and duree_lisible(61, "en") == "1 min 1 s"
    assert duree_lisible(3725) == "1 h 02 min" and duree_lisible(7200, "en") == "2 h 00 min"
    assert duree_lisible(3599.6) == "1 h 00 min"


def test_la_page_de_la_video_ecrit_la_duree_de_l_analyse(client):
    from conftest import login

    from voilaclip import db, i18n
    from voilaclip.models import Source, User
    login(client, "Vite")
    with db.session() as s:
        compte = s.query(User).filter(User.name == "Vite").one().account_id
        src = Source(account_id=compte, kind="upload", status="ready", duration=1320.0, title="Live du soir",
                     analysis={"seconds": 2325.0, "curve": [0.1, 0.5, 0.2], "kept": 0, "candidates": 6})
        s.add(src)
        s.flush()
        sid = src.id
    page = client.get(f"/app/sources/{sid}")
    assert page.status_code == 200 and "analyse en <b>38 min 45 s</b>" in page.text
    assert "2325" not in page.text
    client.cookies.set(i18n.LANG_COOKIE, "en")
    assert "analysed in <b>38 min 45 s</b>" in client.get(f"/app/sources/{sid}").text
    with db.session() as s:                              # une analyse d'avant : pas de durée, pas de ligne vide
        s.get(Source, sid).analysis = {"curve": [0.1, 0.5, 0.2], "kept": 0, "candidates": 6}
    assert "analysed in" not in client.get(f"/app/sources/{sid}").text


# ---------------------------------------------------------------- décodage léger (réglage, éteint par défaut)

@sans_ffmpeg
def test_le_decodage_leger_est_eteint_et_ne_change_rien_sans_images_b(env, monkeypatch, tmp_path):
    from voilaclip import config
    from voilaclip.media import ffmpeg, vision
    assert config.settings.analyse_decodage_leger is False
    video, _ = _video(tmp_path)                        # encodée sans image B : toutes les images servent
    normales = [(t, f.copy()) for t, f in ffmpeg.iter_frames(video, fps=1.0, width=320, height=180)]
    legeres = [(t, f.copy()) for t, f in ffmpeg.iter_frames(video, fps=1.0, width=320, height=180, leger=True)]
    assert len(normales) == len(legeres) >= 70
    assert all(t1 == t2 and np.array_equal(a, b) for (t1, a), (t2, b) in zip(normales, legeres))
    # Avec des images B : autant d'images, aux mêmes instants (celle d'un instant peut être sa voisine).
    avec_b = tmp_path / "b.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-t", "20", "-an", "-c:v",
                    "libx264", "-preset", "veryfast", "-threads", "1", "-bf", "2", "-b_strategy", "0", str(avec_b)],
                   check=True)
    a = [t for t, _ in ffmpeg.iter_frames(avec_b, fps=1.0, width=320, height=180)]
    b = [t for t, _ in ffmpeg.iter_frames(avec_b, fps=1.0, width=320, height=180, leger=True)]
    assert a == b and len(a) >= 19
    # Le balayage ne le demande que si le réglage est posé.
    demandes = []
    vrai = ffmpeg.iter_frames_multi

    def note(path, **kw):
        demandes.append(kw.get("leger"))
        return vrai(path, **kw)
    monkeypatch.setattr(ffmpeg, "iter_frames_multi", note)
    _faux_texte(monkeypatch)
    info = ffmpeg.probe(video)
    vision.scan(video, info, "generic")
    _reglages(monkeypatch, analyse_decodage_leger=True)
    vision.scan(video, info, "generic")
    assert demandes == [False, True]


# ---------------------------------------------------------------- passerelle saturée : on redemande

def test_une_passerelle_saturee_est_redemandee(env, monkeypatch, tmp_path):
    import wave

    import httpx

    from voilaclip.media import expressions, parallele, transcribe
    _reglages(monkeypatch, llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True,
              transcribe_backend="gateway")
    attentes, recus = [], []
    monkeypatch.setattr(parallele.time, "sleep", attentes.append)
    reponses = []

    def handler(request):
        recus.append(len(request.read()))
        return reponses.pop(0)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    verdict = {"choices": [{"message": {"content": json.dumps({"emotion": "joie", "intensite": 0.6})}}]}

    reponses[:] = [httpx.Response(429, text="trop de demandes"), httpx.Response(200, json=verdict)]
    assert expressions.juge("Fortnite", "let's go", [], [])["source"] == "modele" and attentes == [2.0]
    # Toujours saturée après deux nouvelles demandes : le lexique, comme pour toute panne.
    del attentes[:]
    reponses[:] = [httpx.Response(503), httpx.Response(429), httpx.Response(502)]
    assert expressions.juge("Fortnite", "let's go", [], [])["source"] == "lexique" and attentes == [2.0, 5.0]
    # Une autre erreur n'est pas redemandée.
    del attentes[:]
    reponses[:] = [httpx.Response(401, text="clé refusée"), httpx.Response(200, json=verdict)]
    assert expressions.juge("Fortnite", "let's go", [], [])["source"] == "lexique" and attentes == []

    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)
    del attentes[:], recus[:]
    reponses[:] = [httpx.Response(503), httpx.Response(200, json={"words": [{"word": "salut", "start": 0.1, "end": 0.4}]})]
    assert transcribe.transcribe(wav) == [{"w": "salut", "s": 0.1, "e": 0.4}]
    assert attentes == [2.0] and len(recus) == 2 and recus[0] == recus[1] > 32000   # le son repart en entier
    reponses[:] = [httpx.Response(429), httpx.Response(429), httpx.Response(429)]
    with pytest.raises(transcribe.TranscriptionUnavailable):
        transcribe.transcribe(wav)
