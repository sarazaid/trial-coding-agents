"""Lot « son » (créatif) : effets sonores des effets de montage et musique de fond.

- l'ambiance choisie d'après le moment, la décision (jamais / proposée / automatique, live qui a déjà sa musique) ;
- le son de chaque effet et son dosage (jamais deux sons forts ensemble) ;
- la baisse de la musique sous la voix, présente dans le graphe ; fondus, coupure sur un gel ;
- « jamais » et effets sonores coupés : aucun son ajouté, graphe identique à celui du lot « effets » ;
- boucles : 20 à 40 s, exactement périodiques (aucun clic au raccord), à leur niveau ;
- registre des licences complet, aucun fichier audio de tiers dans le paquet ;
- écrans : proposition en un clic, choix du short, réglage de l'espace ; un vrai montage (si ffmpeg est là).
Aucun appel réseau."""
from __future__ import annotations

import shutil
import subprocess
from html import unescape
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from test_creatif_ecrans import _espace, _recette

from voilaclip.media import effets, musique, render, sfx, synthe

RACINE = Path(__file__).resolve().parent.parent


def _ctx(labels, **kw):
    base = {"start": 10.0, "end": 40.0, "peak": 26.0, "labels": list(labels), "lang": "fr"}
    base.update(kw)
    return effets.Contexte(**base)


def _recette_preparee(labels, style="dynamique", **kw) -> dict:
    return effets.preparer(effets.nouvelle(style), _ctx(labels, **kw), style)


# ---------------------------------------------------------------- l'ambiance et la décision

def test_l_ambiance_suit_le_type_de_moment():
    assert musique.ambiance(["death"]) == "echec"
    assert musique.ambiance([], nature="mort") == "echec"
    assert musique.ambiance(["victory"]) == "victoire"
    assert musique.ambiance(["kill", "laugh"]) == "victoire"          # le signal le plus sûr d'abord
    assert musique.ambiance(["laugh"]) == "drole"
    assert musique.ambiance([], {"laugh": 0.8}) == "drole"
    assert musique.ambiance(["scream"]) == "tension"
    assert musique.ambiance(["peur"]) == "tension"
    assert musique.ambiance(["rage"]) == "epique"
    assert musique.ambiance([], nature="fort") == "epique"
    assert musique.ambiance([]) == "detente"
    assert set(musique.AMBIANCES) == {"drole", "epique", "tension", "detente", "victoire", "echec"}


def test_la_decision_jamais_proposee_automatique():
    assert musique.MODE_DEFAUT == "proposee"
    defaut = musique.reglages(None, {})
    assert defaut == {"mode": "proposee", "musique": None, "volume": "moyen", "effets": True}
    assert musique.decider(defaut, "drole") == ("", "proposee")                     # montée sans, proposée
    auto = musique.reglages(None, {"musique_fond": "auto"})
    assert musique.decider(auto, "drole") == ("drole", "auto")
    assert musique.decider(musique.reglages(None, {"musique_fond": "jamais"}), "drole") == ("", "jamais")
    # Le live a déjà sa musique : jamais d'office, mais le choix explicite du streamer l'emporte.
    assert musique.decider(auto, "drole", {"present": True}) == ("", "fond_present")
    choisie = musique.reglages({"son": {"musique": "epique"}}, {"musique_fond": "jamais"})
    assert musique.decider(choisie, "drole", {"present": True}) == ("epique", "choisie")
    assert musique.decider(musique.reglages({"son": {"musique": "aucune"}}, {"musique_fond": "auto"}),
                           "drole") == ("", "aucune")
    # Valeurs inconnues : remises aux défauts.
    bizarre = musique.reglages({"son": {"musique": "techno", "volume": "fort", "effets": "oui"}},
                               {"musique_fond": "toujours", "effets_sonores": False})
    assert bizarre == {"mode": "proposee", "musique": None, "volume": "moyen", "effets": False}
    assert musique.reglages({"son": {"effets": True}}, {"effets_sonores": False})["effets"] is True


def _texte(r) -> str:
    return unescape(r.text).replace(" ", " ")


def _pcm(secondes: float, *couches) -> np.ndarray:
    n = int(secondes * 16000)
    x = np.zeros(n)
    for c in couches:
        x += c(np.arange(n) / 16000)
    return x


def test_musique_deja_la_mesuree_entre_les_mots():
    rng = np.random.default_rng(3)

    def accords(t):
        return sum(0.05 * np.sin(2 * np.pi * f * t) for f in (261.6, 329.6, 392.0)) * (0.6 + 0.4 * (np.floor(t / 2) % 2))

    def grondement(t):
        return 0.08 * synthe.bande(rng.standard_normal(len(t)), 40, 260)

    def explosions(t):
        return 0.3 * rng.standard_normal(len(t)) * (np.mod(t, 2.7) < 0.3)

    mots = [{"w": "x", "s": 1.0 + k, "e": 1.3 + k} for k in range(0, 10, 3)]
    assert musique.fond_present(_pcm(12, accords), 16000, mots, 0, 12)["present"] is True
    assert musique.fond_present(_pcm(12, grondement, explosions), 16000, mots, 0, 12)["present"] is False
    assert musique.fond_present(_pcm(12), 16000, mots, 0, 12)["present"] is False             # silence
    # Rien n'est affirmé sans 2 s hors parole.
    bavard = [{"w": "x", "s": k * 0.3, "e": k * 0.3 + 0.3} for k in range(40)]
    resultat = musique.fond_present(_pcm(12, accords), 16000, bavard, 0, 12)
    assert resultat["present"] is False and resultat["mesure_s"] < 2.0


# ---------------------------------------------------------------- les effets sonores

def test_chaque_effet_recoit_son_son_avec_dosage():
    mort = sfx.poser_sons(_recette_preparee(["death"], action=(540.0, 1300.0), action_t=26.0,
                                            events=[{"t": 26.0, "kind": "death", "conf": 0.9}]), True)
    sons = {e["nom"]: e["son"] for e in mort["effets"]}
    assert sons.get("gel") == "chute"                                   # une mort : le trombone qui descend
    cri = sfx.poser_sons(_recette_preparee(["scream"], signals={"scream": 0.9}), True)
    poses = [(e["nom"], e["son"]) for e in cri["effets"] if e["son"]]
    assert ("zoom_appui", "impact") in poses or ("secousse", "impact") in poses
    # Le même geste (secousse + zoom d'un cri, au même instant) ne sonne qu'une fois.
    assert sum(1 for _, s in poses if s == "impact") == 1
    victoire = sfx.poser_sons(_recette_preparee(["victory"], events=[{"t": 26.0, "kind": "victory", "conf": 0.9}]),
                              True)
    assert any(e["son"] in ("ralenti", "tintement") for e in victoire["effets"])
    # Coupés, ou en style sobre : aucun son.
    assert all(e["son"] == "" for e in sfx.poser_sons(mort, False)["effets"])
    assert all(e["son"] == "" for e in sfx.poser_sons(_recette_preparee(["death"], "sobre"), True)["effets"])
    # Jamais deux sons forts qui sonnent ensemble.
    for recette in (mort, cri, victoire, sfx.poser_sons(_recette_preparee(["scream", "death"], "dejante",
                                                                          signals={"scream": 0.9}), True)):
        forts = sorted((sfx.instant_du_son(e, e["son"]) - sfx.ANCRES.get(e["son"], 0.0),
                        sfx.DUREES[e["son"]] * sfx.AUDIBLE, e["son"])
                       for e in recette["effets"] if e["son"] in sfx.FORTS)
        for (a, d, _), (b, _, _) in pairwise(forts):
            assert b >= a + d - 1e-6 and b - a >= 0.6, forts


def test_instants_des_sons_montee_et_ralenti():
    effets_montes = [
        {"nom": "zoom_lent", "son": "montee", "ts_morceau": 16.0, "reglages": {"montee": 2.5}},
        {"nom": "ralenti", "son": "ralenti", "ts_morceau": 17.0, "reglages": {"avant": 0.5, "vitesse": 0.5}},
        {"nom": "gel", "son": "chute", "ts_morceau": 1.0, "reglages": {}},
        {"nom": "mot", "son": "inconnu", "ts_morceau": 3.0, "reglages": {}},
        {"nom": "zoom_lent", "son": "montee", "ts_morceau": 1.2, "reglages": {}},
    ]
    sons = effets.sons_des_effets(effets_montes)
    assert sons[0] == ("montee", 14.0, sfx.VOLUMES["montee"], 0.0)       # finit AU pic
    assert sons[1] == ("ralenti", 16.0, sfx.VOLUMES["ralenti"], 0.0)     # à l'entrée du ralenti (0,5 s × 2)
    assert sons[2] == ("chute", 1.0, sfx.VOLUMES["chute"], 0.0)
    assert sons[3] == ("montee", 0.0, sfx.VOLUMES["montee"], 0.8)        # coupée à son début
    assert len(sons) == 4                                                # un nom inconnu est ignoré


def test_les_sons_sont_fabriques_au_bon_niveau(env):
    for nom in sfx.SOUNDS:
        x = synthe.lire_wav(sfx.path(nom))
        assert x.shape[1] == 2 and np.abs(x).max() <= 0.91, nom
        if nom not in sfx.ORIGINE:
            assert np.abs(x[:5]).max() < 0.05 and np.abs(x[-5:]).max() < 0.05, nom      # aucun clic aux bouts
            assert abs(synthe.sonie(x) - (sfx.NIVEAU + 3.0)) < 0.6, nom            # stéréo : +3 dB
            assert sfx.path(nom).name == f"{nom}-v{sfx.VERSION_SONS}.wav"
            assert 0.05 <= sfx.VOLUMES[nom] <= 0.6, nom                          # sous la voix
    # Audible sur un téléphone : l'impact n'est pas qu'un grave.
    x = synthe.lire_wav(sfx.path("impact")).mean(axis=1)
    spectre = np.abs(np.fft.rfft(x)) ** 2
    freqs = np.fft.rfftfreq(len(x), 1 / sfx.SR)
    assert spectre[freqs < 150].sum() / spectre.sum() < 0.6


# ---------------------------------------------------------------- « jamais » : rien d'ajouté, rendu du lot « effets »

def test_jamais_et_effets_coupes_rendu_identique_au_lot_effets(env, tmp_path, monkeypatch):
    stack = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3], action_x=0.42)
    reglages = {"musique_fond": "jamais", "effets_sonores": False}
    for labels in (["death"], ["scream"], ["victory"], ["laugh"]):
        brute = _recette_preparee(labels, signals={"scream": 0.9, "laugh": 0.9})
        coupee = sfx.poser_sons(brute, musique.effets_sonores(brute, reglages))
        avant = effets.composer([dict(e) for e in brute["effets"]], start=10.0, end=40.0, layout=stack, mots=[])
        apres = effets.composer([dict(e) for e in coupee["effets"]], start=10.0, end=40.0, layout=stack, mots=[])
        assert (avant is None) == (apres is None)
        if avant is not None:
            g_avant = effets.graphe(avant, stack, 1920, 1080, ass_name="p0.ass")
            g_apres = effets.graphe(apres, stack, 1920, 1080, ass_name="p0.ass")
            assert g_avant == g_apres and "alimiter" not in g_apres and apres.sons == []
        # Avec les effets sonores, le même morceau les mêle, limiteur en sortie.
        sonore = sfx.poser_sons(brute, True)
        m = effets.composer([dict(e) for e in sonore["effets"]], start=10.0, end=40.0, layout=stack, mots=[])
        if m is not None and m.sons:
            g = effets.graphe(m, stack, 1920, 1080, ass_name="p0.ass")
            assert "amix=inputs=" in g and "alimiter=limit=0.75" in g
    # La musique : « jamais » ne lance rien, le fichier du short ne bouge pas.
    video = tmp_path / "short.mp4"
    video.write_bytes(b"video d'origine")

    def interdit(*a, **k):
        raise AssertionError("aucun mélange ne doit être lancé")
    monkeypatch.setattr(musique, "poser", interdit)
    recette = musique.apres_montage(video, {"effets": []}, reglages, contexte={"labels": ["laugh"], "duree": 10.0},
                                    work=tmp_path, pcm=lambda: interdit())
    assert recette["son"]["posee"] == "" and recette["son"]["raison"] == "jamais"
    assert recette["son"]["trouvee"] == "drole" and video.read_bytes() == b"video d'origine"
    # « proposée » (défaut) : rien de posé non plus, mais l'ambiance est trouvée pour la page.
    recette = musique.apres_montage(video, {"effets": []}, {}, contexte={"labels": ["victory"], "duree": 10.0},
                                    work=tmp_path)
    assert (recette["son"]["posee"], recette["son"]["raison"], recette["son"]["trouvee"]) == ("", "proposee",
                                                                                             "victoire")


# ---------------------------------------------------------------- le mélange

def test_la_musique_est_baissee_sous_la_voix_dans_le_graphe():
    g = musique.graphe()
    assert "[0:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[voix][cle]" in g
    assert "[cle]highpass=f=150,lowpass=f=4000[cle_f]" in g                         # la bande de la parole
    assert "[mus_in][cle_f]sidechaincompress=" in g and "ratio=8" in g             # la voix pilote la baisse
    assert "[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,adelay=60|60[mus_in]" in g
    assert "[mus_c]atrim=start=0.060,asetpts=PTS-STARTPTS[mus_b]" in g             # baisse anticipée, puis recalée
    assert "[voix][mus_b]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.75" in g
    ecoute = musique.graphe(ecoute=True)
    assert "[mus_b]asplit=2[mus_m][mus]" in ecoute and "[voix][mus_m]amix" in ecoute
    assert musique.CIBLE["haut"] <= -20 and musique.CIBLE["bas"] < musique.CIBLE["moyen"] < musique.CIBLE["haut"]


def test_piste_fondus_volume_et_arret_net_sur_un_gel(tmp_path):
    t = np.arange(int(2.0 * synthe.SR)) / synthe.SR
    boucle = synthe.ecrire_wav(tmp_path / "b.wav", 0.3 * np.sin(2 * np.pi * 220 * t))
    piste = musique.piste(boucle, 8.0, "moyen", [(4.0, 4.7)])
    assert piste.shape == (8 * synthe.SR, 2)
    sr = synthe.SR

    def rms(a, b):
        return float(np.sqrt(np.mean(piste[int(a * sr):int(b * sr)] ** 2)))
    assert np.abs(piste[:10]).max() < 1e-3 and np.abs(piste[-10:]).max() < 1e-3          # fondus aux deux bouts
    assert rms(0.0, 0.4) < rms(1.0, 1.4)
    assert rms(4.02, 4.68) == 0.0 and rms(4.0, 4.01) > 0                                # coupée net pendant le gel
    assert 0 < rms(4.7, 4.9) < rms(5.2, 5.6)                                              # reprise douce
    bas, haut = (musique.piste(boucle, 8.0, v) for v in ("bas", "haut"))
    assert 20 * np.log10(np.abs(haut).max() / np.abs(bas).max()) == pytest.approx(8.0, abs=0.1)


def test_les_boucles_bouclent_sans_clic_et_durent_20_a_40_s():
    for nom in musique.AMBIANCES:
        assert 20.0 <= musique.duree(nom) <= 40.0, nom
    x = musique.composer("detente")                              # la plus courte à calculer
    assert abs(len(x) / synthe.SR - musique.duree("detente")) < 0.01
    saut = float(np.abs(x[0] - x[-1]).max())
    typique = float(np.percentile(np.abs(np.diff(x, axis=0)), 99.9))
    assert saut <= typique                                          # le raccord n'est pas un saut
    assert abs(synthe.sonie(x) - musique.NIVEAU_BOUCLE) < 0.5 and np.abs(x).max() <= 0.701


# ---------------------------------------------------------------- sources et registre

def test_sources_bibliotheque_embarquee_et_emplacement_partenaire():
    assert musique.source().cle == "embarquee" and musique.source("partenaire").cle == "embarquee"
    partenaire = musique.SOURCES["partenaire"]
    assert partenaire.disponible() is False and partenaire.ambiances() == ()
    with pytest.raises(LookupError):
        partenaire.boucle("drole")
    texte = (RACINE / "voilaclip" / "media" / "musique.py").read_text(encoding="utf-8")
    for reseau in ("httpx", "requests", "urllib", "socket", "API_KEY", "os.environ"):
        assert reseau not in texte, reseau                          # aucun appel réseau, aucune clé


def test_le_registre_des_licences_est_complet():
    doc = (RACINE / "docs" / "SONS.md").read_text(encoding="utf-8")
    for registre, noms in ((sfx.REGISTRE, sfx.SOUNDS), (musique.REGISTRE, musique.AMBIANCES)):
        assert set(registre) == set(noms)
        for nom, ligne in registre.items():
            for cle in ("fichier", "auteur", "source", "licence"):
                assert ligne.get(cle), (nom, cle)
            assert f"`{nom}`" in doc, nom
    assert musique.BibliothequeEmbarquee().licence("drole")["licence"] == musique.REGISTRE["drole"]["licence"]
    # Aucun fichier audio embarqué dans le paquet : tout ce qu'on entend est calculé.
    audio = [p for p in (RACINE / "voilaclip").rglob("*")
             if p.suffix.lower() in (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus")]
    assert audio == []


# ---------------------------------------------------------------- écrans

def test_panneau_proposition_en_un_clic_et_choix_du_short(client):
    from voilaclip import db
    from voilaclip.models import Job, Short
    recette = {**effets.nouvelle(), "applique": "dynamique",
               "effets": [{"id": "a1", "nom": "gel", "repere": "pic", "t": 26.0, "ts": 16.6, "auto": True,
                           "reglages": {}, "son": "chute"}],
               "son": {"trouvee": "echec", "posee": "", "raison": "proposee", "volume": "moyen"}}
    ids = _espace(client, "Sonore", variants={"hooks": ["X"], "montage": recette})
    page = _texte(client.get(f"/app/shorts/{ids['short']}"))
    assert 'id="son"' in page and "Une musique « Échec » irait bien à ce moment." in page
    assert "Ajouter la musique « Échec »" in page and "son : trombone qui descend" in page
    assert "Échec (trouvée pour ce moment)" in page and "Selon ton espace (Proposée)" in page
    r = client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "musique", "ambiance": "echec"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#son")
    assert _recette(ids["short"])["son"]["musique"] == "echec"
    with db.session() as s:
        assert s.get(Short, ids["short"]).status == "queued"
        assert s.query(Job).filter(Job.kind == "render").count() == 1
        s.get(Short, ids["short"]).status = "ready"
    # Le choix du short : aucune musique, volume bas, effets sonores coupés.
    client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "son", "musique": "aucune", "volume": "bas"})
    son = _recette(ids["short"])["son"]
    assert (son["musique"], son["volume"], son["effets"]) == ("aucune", "bas", False)
    with db.session() as s:
        s.get(Short, ids["short"]).status = "ready"
    client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "son", "musique": "", "volume": "x",
                                                             "effets_sonores": "oui"})
    son = _recette(ids["short"])["son"]
    assert (son["musique"], son["volume"], son["effets"]) == (None, "moyen", True)
    # Une ambiance inconnue est refusée.
    with db.session() as s:
        s.get(Short, ids["short"]).status = "ready"
    page = _texte(client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "musique", "ambiance": "x"},
                              follow_redirects=True))
    assert "Cette ambiance n'existe pas." in page


def test_un_short_d_avant_recoit_le_son_en_gardant_son_montage(client):
    ids = _espace(client, "Ancien")
    assert _recette(ids["short"]) is None
    client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "son", "musique": "drole", "volume": "haut",
                                                             "effets_sonores": "oui"})
    recette = _recette(ids["short"])
    assert recette["style"] == "sobre" and recette["son"]["musique"] == "drole"


def test_reglages_son_de_l_espace(client):
    from voilaclip import db
    from voilaclip.models import Account
    ids = _espace(client, "Reglee")
    page = _texte(client.get("/app/reglages"))
    assert 'action="/app/reglages/son"' in page and "Son des shorts" in page
    assert 'value="proposee" checked' in page                         # défaut : proposée
    client.post("/app/reglages/son", data={"musique_fond": "auto"})
    with db.session() as s:
        assert s.get(Account, ids["acc"]).settings["musique_fond"] == "auto"
        assert s.get(Account, ids["acc"]).settings["effets_sonores"] is False
    client.post("/app/reglages/son", data={"musique_fond": "jamais", "effets_sonores": "oui"})
    page = _texte(client.post("/app/reglages/son", data={"musique_fond": "toujours"}, follow_redirects=True))
    assert "Choisis « jamais », « proposée » ou « automatique »." in page
    with db.session() as s:
        reglages = s.get(Account, ids["acc"]).settings
        assert (reglages["musique_fond"], reglages["effets_sonores"]) == ("jamais", True)


# ---------------------------------------------------------------- un vrai montage

@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_un_vrai_montage_pose_la_musique_en_automatique(env):
    from test_bornes import said, synth
    from test_recalage import _seed

    from voilaclip import db, pipeline, storage
    from voilaclip.media import audio
    from voilaclip.models import Account, Short, Source
    words = said("Attends je regarde ce truc là bas maintenant", 7.2, 9.4)
    pcm = synth(24.0, [(7.2, 9.4)])
    ids = _seed(pcm, start=7.0, end=15.0, peak=10.0, transcript=words, labels=[], short_status="queued")
    with db.session() as s:
        src = s.get(Source, ids["source"])
        src.duration, src.width, src.height = 24.0, 640, 360
        s.get(Short, ids["short"]).video_path = ""                     # jamais monté : il reçoit sa recette
        acc = s.get(Account, ids["account"])
        acc.settings = {**(acc.settings or {}), "musique_fond": "auto", "premiere_image": False}
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(pcm, 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(folder / "source.mp4")],
                   check=True)
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert (sh.status, sh.error) == ("ready", "")
        son = sh.variants["montage"]["son"]
        assert (son["trouvee"], son["posee"], son["raison"]) == ("detente", "detente", "auto")
        assert son["fond"]["present"] is False and son["rendu_s"] > 0
        video = storage.abs_path(sh.video_path)
        duree = sh.duration
    assert not list(video.parent.glob(".*-musique.mp4"))                  # aucun fichier provisoire laissé
    assert abs(duree - 8.0) < 0.3
