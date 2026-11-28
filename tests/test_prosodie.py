"""Intensité de la voix sans modèle (voilaclip/media/audio.py : f0_yin, prosodie, intensite_prosodique).

Banc du 20/11/2026 (docs/BANC-ANALYSE.md, section 6) : le modèle d'émotion de la voix classait les moments moins
bien qu'un indice sans modèle (sonie, hauteur, étendue de la hauteur, débit), et ses données d'entraînement sont
non commerciales. Il est retiré (VOICE_EMOTION=0 par défaut, hors de l'image) ; l'indice le remplace
(VOIX_PROSODIE=1), et aucune émotion n'est plus tirée de la voix.
"""
import dataclasses
import html
import shutil

import numpy as np
import pytest
import test_vitesse
from conftest import login

from voilaclip.media import audio

SR = audio.SR
sans_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
VOIX_LUE = {"sonie_db": -12.0, "f0_p10": 150.0, "f0_p50": 190.0, "f0_p90": 260.0, "debit": 2.4, "intensite": 0.71,
            "relative": 0.8}


def _voix(f0: float, duree: float, amplitude: float = 0.3) -> np.ndarray:
    """Son voisé : une fondamentale et ses quatre premières harmoniques, de plus en plus faibles."""
    t = np.arange(int(duree * SR)) / SR
    return amplitude * sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 6))


def _pcm(y: np.ndarray) -> np.ndarray:
    return (np.clip(y, -1.0, 1.0) * 32767).astype(np.int16)


# ---------------------------------------------------------------- la hauteur (YIN)

def test_une_sinusoide_de_200_hz_donne_une_hauteur_de_200_hz():
    t = np.arange(2 * SR) / SR
    f0 = audio.f0_yin(0.5 * np.sin(2 * np.pi * 200 * t))
    assert len(f0) >= 90                                    # 97 trames de 1024 échantillons, toutes voisées
    assert np.all(np.abs(f0 - 200) <= 2), (f0.min(), f0.max())


def test_un_son_voise_garde_sa_fondamentale_sans_erreur_d_octave():
    for f0 in (110.0, 180.0, 320.0):
        lu = audio.f0_yin(_voix(f0, 2.0))
        assert len(lu) >= 90 and abs(float(np.median(lu)) - f0) <= 0.01 * f0, (f0, np.median(lu))


def test_un_silence_n_a_aucune_trame_voisee():
    assert len(audio.f0_yin(np.zeros(3 * SR))) == 0
    souffle = 0.0005 * np.random.default_rng(1).standard_normal(3 * SR)     # ≈ -66 dBFS : sous le plancher
    assert len(audio.f0_yin(souffle)) == 0
    assert len(audio.f0_yin(np.zeros(500))) == 0                          # plus court qu'une trame
    p = audio.prosodie(np.zeros(12 * SR, dtype=np.int16), 0, 10)
    assert p["f0_p10"] is None and p["f0_p50"] is None and p["f0_p90"] is None and p["sonie_db"] < -100


# ---------------------------------------------------------------- les mesures d'un moment

def test_la_prosodie_rend_ses_quatre_mesures_et_la_sous_fenetre_la_plus_forte():
    y = np.zeros(20 * SR)
    y[5 * SR:15 * SR] = _voix(180.0, 10.0)
    sans = _pcm(y)
    y[12 * SR:13 * SR] *= 3.0                                 # un éclat d'une seconde
    avec = _pcm(y)
    p = audio.prosodie(avec, 4.0, 14.0)
    assert set(p) == {"sonie_db", "f0_p10", "f0_p50", "f0_p90"}
    assert abs(p["f0_p50"] - 180) <= 3 and p["f0_p10"] <= p["f0_p50"] <= p["f0_p90"]
    assert p["sonie_db"] > audio.prosodie(sans, 4.0, 14.0)["sonie_db"] + 3      # l'éclat fait la sonie
    assert audio.prosodie(avec, -4.0, 6.0)["sonie_db"] is not None            # pic à 2 s : la fenêtre déborde
    assert audio.prosodie(avec, 30.0, 40.0) == {"sonie_db": None, "f0_p10": None, "f0_p50": None, "f0_p90": None}


def test_le_debit_compte_les_mots_qui_commencent_dans_la_fenetre():
    mots = [{"w": "mot", "s": s, "e": s + 0.2} for s in (0.5, 3.0, 4.0, 9.9, 10.5)]
    assert audio.debit_de_parole(mots, 0.0, 10.0) == 0.4
    assert audio.debit_de_parole([], 0.0, 10.0) == 0.0
    assert audio.debit_de_parole(None, 0.0, 10.0) is None                     # pas de transcription : absent


# ---------------------------------------------------------------- l'intensité, relative aux autres moments

def test_l_intensite_monte_avec_chaque_mesure_et_reste_entre_0_et_1():
    base = {"sonie_db": -20.0, "f0_p10": 120.0, "f0_p50": 160.0, "f0_p90": 220.0, "debit": 2.0}
    sonies = audio.intensite_prosodique([{**base, "sonie_db": db} for db in (-30.0, -25.0, -20.0, -15.0)])
    assert sonies == sorted(sonies) and len(set(sonies)) == 4 and all(0 < v < 1 for v in sonies)
    hauts = audio.intensite_prosodique([{**base, "f0_p90": p} for p in (200.0, 260.0)])
    assert hauts[1] > hauts[0]
    etendues = audio.intensite_prosodique([{**base, "f0_p10": p} for p in (180.0, 100.0)])
    assert etendues[1] > etendues[0]
    debits = audio.intensite_prosodique([{**base, "debit": d} for d in (1.0, 3.0)])
    assert debits[1] > debits[0]


def test_une_mesure_absente_prend_la_mediane_et_rien_ne_casse():
    base = {"sonie_db": -20.0, "f0_p10": 120.0, "f0_p50": 160.0, "f0_p90": 220.0, "debit": 2.0}
    trou = {"sonie_db": -20.0, "f0_p10": None, "f0_p50": None, "f0_p90": None, "debit": None}
    assert audio.intensite_prosodique([base, trou, base]) == [0.5, 0.5, 0.5]
    assert audio.intensite_prosodique([]) == []
    assert audio.intensite_prosodique([base]) == [0.5]                    # seul moment : rien à comparer
    assert audio.intensite_prosodique([{"sonie_db": None}, {}]) == [0.5, 0.5]


def test_l_intensite_de_la_voix_ne_donne_jamais_d_emotion():
    from voilaclip import indicateurs
    from voilaclip.media import expressions
    assert expressions.emotion_retenue({"voix": VOIX_LUE}) == (None, None)          # pas une lecture d'émotion
    tiede = {"emotion": "rage", "intensite": 0.2, "source": "modele"}
    assert expressions.emotion_retenue({"sens": tiede, "voix": VOIX_LUE}) == ("aucune", None)
    assert indicateurs._emotion_lue({"voix": VOIX_LUE}, "voix") is None
    ancienne = {"emotion": "colère", "intensite": 0.9, "relative": 0.9}            # moment lu par l'ancien modèle
    assert indicateurs._emotion_lue({"voix": ancienne}, "voix") == "rage"


# ---------------------------------------------------------------- réglages et modèle retiré

def test_par_defaut_l_intensite_remplace_l_emotion_de_la_voix(env, monkeypatch):
    from pathlib import Path

    from scripts import telecharger_modeles
    from voilaclip import config
    monkeypatch.delenv("VOIX_PROSODIE", raising=False)
    monkeypatch.delenv("VOICE_EMOTION", raising=False)
    reglages = config.load_settings()
    assert reglages.voix_prosodie is True and reglages.voice_emotion is False
    assert not [nom for nom in telecharger_modeles.MODELES if "voice" in nom or "wav2vec" in nom]
    exemple = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    assert "\nVOICE_EMOTION=0\n" in exemple and "\nVOIX_PROSODIE=1\n" in exemple


def test_l_emotion_de_la_voix_rallumee_sans_son_modele_ne_lit_rien(env, monkeypatch, tmp_path):
    from voilaclip import config
    from voilaclip.media import expressions
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, voice_emotion=True))
    monkeypatch.setattr(expressions, "MODEL_DIR", tmp_path)          # le fichier du modèle n'y est pas
    monkeypatch.setattr(expressions, "_sessions", {})
    assert expressions.voice_window(_pcm(_voix(180.0, 6.0)), 0.0, 6.0) == {}


# ---------------------------------------------------------------- dans l'analyse

def _avec_prosodie(monkeypatch):
    """L'analyse entière de tests/test_vitesse.py (vraie petite vidéo, transcription et passerelle simulées), avec
    l'intensité de la voix allumée : la RÉFÉRENCE de ce fichier la coupe."""
    vrai = test_vitesse._reglages
    monkeypatch.setattr(test_vitesse, "_reglages",
                        lambda mp, **valeurs: vrai(mp, **{**valeurs, "voix_prosodie": True}))


@sans_ffmpeg
def test_l_analyse_mesure_l_intensite_de_la_voix_sans_modele(env, monkeypatch, tmp_path):
    _avec_prosodie(monkeypatch)
    video, pcm = test_vitesse._video(tmp_path)
    r = test_vitesse._analyser(monkeypatch, video, pcm, local=1, passerelle=1, email="prosodie@example.com")
    assert r["fils"]["voix"] == []                 # l'ancienne lecture (expressions.voice_window) n'est plus appelée
    lus = [m for m in r["moments"] if (m["avis"] or {}).get("voix")]
    assert lus, r["moments"]
    for m in lus:
        voix = m["avis"]["voix"]
        assert set(voix) == {"sonie_db", "f0_p10", "f0_p50", "f0_p90", "debit", "intensite", "relative"}, voix
        assert 0 < voix["intensite"] < 1 and 0 <= voix["relative"] <= 1 and voix["debit"] is not None
        assert m["signaux"]["voix"] == voix["relative"]
        assert ("voix" in m["etiquettes"]) == (voix["relative"] >= 0.6)
        assert m["avis"]["classement"]["emotion_source"] != "voix"


@sans_ffmpeg
@pytest.mark.parametrize("en_panne", ["prosodie", "intensite_prosodique"])
def test_une_panne_de_l_intensite_de_la_voix_ne_fait_pas_echouer_l_analyse(env, monkeypatch, tmp_path, en_panne):
    _avec_prosodie(monkeypatch)

    def panne(*args, **kwargs):
        raise RuntimeError("panne simulée")
    monkeypatch.setattr(audio, en_panne, panne)
    video, pcm = test_vitesse._video(tmp_path)
    r = test_vitesse._analyser(monkeypatch, video, pcm, local=1, passerelle=1, email=f"{en_panne}@example.com")
    assert r["moments"]                            # _analyser vérifie déjà que la source n'est pas en erreur
    assert not [m for m in r["moments"] if (m["avis"] or {}).get("voix") or "voix" in m["signaux"]]


# ---------------------------------------------------------------- ce que voit le streamer

def test_la_page_d_un_short_dit_l_intensite_de_la_voix_sans_emotion(client):
    from scripts import captures, seed_demo
    from voilaclip import db
    from voilaclip.models import Moment, Short
    with db.session() as s:
        seed_demo.seed(s, medias=False)
        m = s.get(Moment, s.get(Short, seed_demo.REPERES["short_publie"]).moment_id)
        m.avis = {**(m.avis or {}), "voix": dict(VOIX_LUE)}
    login(client, seed_demo.NOM_DEMO)
    attendus = {"fr": "Voix : nettement plus intense que dans le reste de la vidéo",
                "en": "Voice: much more intense than in the rest of the video",
                "es": "Voz: mucho más intensa que en el resto del vídeo",
                "de": "Stimme: deutlich intensiver als im Rest des Videos",
                "it": "Voce: molto più intensa che nel resto del video",
                "pt": "Voz: muito mais intensa do que no resto do vídeo"}
    for langue, texte in attendus.items():
        client.post("/langue", data={"langue": langue})
        page = html.unescape(client.get(captures.resoudre("/app/shorts/{short_publie}")).text)
        assert texte in page, langue
