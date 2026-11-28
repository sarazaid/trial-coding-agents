"""Lot « modes » (18/11/2026) : le streamer choisit shorts, compilations, mèmes ; un short = une réaction ; une
compilation reste dans une partie ; une formule offerte ne se paie jamais."""
from itertools import pairwise

import numpy as np

from conftest import login


# ---------------------------------------------------------------- le choix

def test_le_choix_par_defaut_est_des_shorts_sans_compilation_ni_meme():
    from voilaclip import modes
    m = modes.normaliser(None)
    assert (m.shorts, m.compilations, m.memes) == (True, False, "non")
    # rien de coché : des shorts quand même ; une valeur abîmée reprend sa valeur par défaut
    assert modes.normaliser({"shorts": False, "compilations": False}).shorts is True
    assert modes.normaliser({"shorts": "oui", "memes": "beaucoup"}) == modes.DEFAUT
    f = modes.du_formulaire({"mode_compilations": "1", "memes": "main"})
    assert (f.shorts, f.compilations, f.memes) == (False, True, "main")


def test_le_choix_d_une_video_passe_avant_celui_de_l_espace():
    from voilaclip import modes

    class Espace:
        settings = {"modes": {"shorts": True, "compilations": True, "memes": "auto"}}

    class Video:
        modes = {"shorts": False, "compilations": True, "memes": "non"}

    assert modes.de_la_source(Video(), Espace()).memes == "non"
    Video.modes = None
    assert modes.de_la_source(Video(), Espace()).memes == "auto"


# ---------------------------------------------------------------- un short = une réaction

def _voix(seconds: int, pics: dict[int, float]) -> dict:
    loud = np.zeros(seconds)
    for p, h in pics.items():
        for k in range(-3, 4):
            if 0 <= p + k < seconds:
                loud[p + k] = max(loud[p + k], h * (1 - abs(k) / 4))
    return {"loud": loud, "scream": np.zeros(seconds), "laugh": np.zeros(seconds)}


def test_toutes_les_reactions_sont_proposees_avec_30_s_avant_et_15_s_apres():
    from voilaclip.media import scoring
    seconds = 1800
    signals = _voix(seconds, {300: 0.9, 700: 0.7, 1200: 0.8, 1500: 0.2})   # 1500 : un simple bavardage
    score, curves = scoring.combine(signals, [], seconds, scoring.DEFAULT_WEIGHTS)
    cands = scoring.pick_reactions(signals, score, curves, duration=seconds, db_10hz=np.full(seconds * 10, -30.0))
    assert [round(c.peak) for c in cands] == [300, 700, 1200]
    for c in cands:
        assert scoring.REACTION_MIN <= c.end - c.start <= scoring.REACTION_MAX
        assert 28 <= c.peak - c.start <= 40          # ≈ 30 s avant le début de la hausse de voix
        assert 13 <= c.end - c.peak <= 18             # ≈ 15 s après
    assert all(a.end <= b.start for a, b in pairwise(cands))   # deux shorts ne se recouvrent pas


def test_aucun_nombre_n_est_demande_mais_la_densite_est_bornee():
    from voilaclip.media import scoring
    seconds = 3600
    signals = _voix(seconds, {t: 0.9 for t in range(100, 3500, 60)})   # une réaction par minute
    score, curves = scoring.combine(signals, [], seconds, scoring.DEFAULT_WEIGHTS)
    cands = scoring.pick_reactions(signals, score, curves, duration=seconds, db_10hz=np.full(seconds * 10, -30.0))
    assert len(cands) == round(seconds / scoring.REACTION_DENSITE)      # au plus une toutes les 3 minutes


def test_sans_profil_de_jeu_un_ecran_gris_ne_nomme_pas_le_short():
    """Trackmania (18/11) : « RIP » posé sans mort. En mode générique, la mort supposée ne nomme rien."""
    from voilaclip.media import scoring
    seconds = 600
    signals = _voix(seconds, {300: 0.9})
    events = [{"t": 300, "kind": "death", "conf": 0.9}]
    score, curves = scoring.combine(signals, events, seconds, scoring.DEFAULT_WEIGHTS)
    kw = {"duration": seconds, "db_10hz": np.full(seconds * 10, -30.0), "events": events}
    fiable = scoring.pick_reactions(signals, score, curves, **kw)[0]
    generique = scoring.pick_reactions(signals, score, curves, evenements_fiables=False, **kw)[0]
    assert "death" in fiable.labels
    assert "death" not in generique.labels and "death" not in generique.signals and generique.labels


# ---------------------------------------------------------------- une compilation reste dans une partie

def _morts(*ts):
    return [{"t": t, "kind": "death", "conf": 1.0} for t in ts]


def test_une_compilation_ne_melange_pas_deux_cartes():
    from voilaclip.media import montage
    # cinq morts rapprochées sur une carte, puis cinq autres vingt minutes plus tard : deux parties
    events = _morts(100, 160, 220, 280, 340, 1500, 1560, 1620, 1680, 1740)
    comps = montage.find_compilations(events, 3000)
    assert comps and all(c["end"] - c["start"] < 600 for c in comps)
    for c in comps:
        pics = [s["peak"] for s in c["segments"]]
        assert max(pics) - min(pics) < 400
    # morts espacées de plus de 2 min 30 : jamais la même partie
    assert montage.find_compilations(_morts(100, 300, 500, 700, 900, 1100), 3000) == []


def test_un_ecran_d_attente_ou_un_chapitre_coupe_la_partie():
    from voilaclip.media import montage
    static = np.zeros(1000)
    static[400:420] = 1.0                       # chargement d'une autre carte
    coupures = montage.coupures_de_partie(static, [{"debut": 0.0, "fin": 700, "nom": "A"},
                                                   {"debut": 700.0, "fin": 1000, "nom": "B"}])
    assert coupures == [410.0, 700.0]
    events = _morts(300, 340, 380, 440, 480) + [{"t": 520, "kind": "victory", "conf": 1.0}]
    comps = montage.find_compilations(events, 1000, coupures=coupures)
    assert all(min(s["peak"] for s in c["segments"]) > 410 for c in comps)
    assert not montage.find_compilations(events, 1000, coupures=coupures, min_deaths=4)


def test_le_decor_change_entre_deux_morts_ecarte_la_compilation(monkeypatch):
    from voilaclip import pipeline
    from voilaclip.media import ffmpeg
    rouge, bleu = np.zeros((90, 160, 3), np.uint8), np.zeros((90, 160, 3), np.uint8)
    rouge[..., 0], bleu[..., 2] = 220, 220
    images = {1.0: rouge, 2.0: rouge, 3.0: bleu}
    monkeypatch.setattr(ffmpeg, "grab_frame", lambda path, t, w, h: images[t])
    comp = {"segments": [{"peak": 3.0}, {"peak": 4.0}, {"peak": 5.0}]}
    assert pipeline._meme_decor("x", comp) is False
    images[3.0] = rouge
    assert pipeline._meme_decor("x", comp) is True


# ---------------------------------------------------------------- les mèmes

def test_sans_memes_automatiques_le_montage_reste_sobre():
    from voilaclip import pipeline
    assert pipeline.style_du_montage(None, {}, memes_auto=False) == "sobre"
    assert pipeline.style_du_montage({"style": None}, {"montage_style": "dejante"}, memes_auto=False) == "sobre"
    assert pipeline.style_du_montage(None, {"montage_style": "dejante"}, memes_auto=True) == "dejante"
    assert pipeline.style_du_montage(None, {}, memes_auto=True) == "dynamique"
    # un style choisi pour CE short par le streamer reste le sien
    assert pipeline.style_du_montage({"style": "dynamique"}, {}, memes_auto=False) == "dynamique"


def test_le_style_sobre_ne_pose_ni_gel_ni_cercle_ni_rip():
    from voilaclip.media import effets
    ctx = effets.Contexte(start=0.0, end=45.0, peak=32.0, labels=["death", "loud"], signals={"death": 1.0},
                          action=(500.0, 900.0), action_t=32.0)
    noms = {e["nom"] for e in effets.calculer(ctx, "sobre")}
    assert not noms & {"gel", "cercle", "mot", "emoji", "fleche", "flash", "secousse"}
    assert {e["nom"] for e in effets.calculer(ctx, "dynamique")} & {"gel", "mot"}


# ---------------------------------------------------------------- les écrans

def _espace(nom):
    from voilaclip import db
    from voilaclip.models import Account, User
    with db.session() as s:
        return s.get(Account, s.query(User).filter(User.name == nom).one().account_id).id


def test_le_choix_se_pose_depuis_l_accueil_et_s_affiche(client):
    from voilaclip import db, modes
    from voilaclip.models import Account
    login(client, "Choix")
    page = client.get("/app").text
    assert 'action="/app/modes"' in page and 'name="mode_shorts"' in page and 'name="memes"' in page
    r = client.post("/app/modes", data={"mode_shorts": "1", "mode_compilations": "1", "memes": "auto",
                                        "retour": "/app/videos#chaines"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/videos#chaines"
    with db.session() as s:
        m = modes.de_l_espace(s.get(Account, _espace("Choix")))
    assert (m.shorts, m.compilations, m.memes) == (True, True, "auto")
    # enregistré dès qu'on coche (static/js/modes.js) : pas de redirection
    r = client.post("/app/modes", data={"mode_shorts": "1", "memes": "non"}, headers={"X-Modes": "1"})
    assert r.status_code == 204
    with db.session() as s:
        assert modes.de_l_espace(s.get(Account, _espace("Choix"))).memes == "non"
    # jamais un retour vers un autre site
    r = client.post("/app/modes", data={"mode_shorts": "1", "retour": "https://ailleurs.example"},
                    follow_redirects=False)
    assert r.headers["location"] == "/app"
    assert 'name="mode_shorts"' in client.get("/app/reglages").text


def test_relancer_une_video_pose_son_propre_choix(client):
    from voilaclip import db
    from voilaclip.models import Source
    login(client, "Relance")
    aid = _espace("Relance")
    with db.session() as s:
        src = Source(account_id=aid, kind="upload", title="v", status="ready", file_path="x.mp4", duration=600)
        s.add(src)
        s.flush()
        sid = src.id
    page = client.get(f"/app/sources/{sid}").text
    assert 'name="modes_form"' in page and "shorts_wanted" not in page
    client.post(f"/app/sources/{sid}/analyser", data={"game": "generic", "modes_form": "1", "mode_shorts": "1",
                                                      "memes": "main"}, follow_redirects=False)
    with db.session() as s:
        assert s.get(Source, sid).modes == {"shorts": True, "compilations": False, "memes": "main"}


# ---------------------------------------------------------------- la formule offerte

def test_une_formule_offerte_donne_ses_heures_et_ne_se_paie_jamais(client, monkeypatch):
    from voilaclip import billing, db, essai
    from voilaclip.models import Account
    login(client, "Offert")
    aid = _espace("Offert")
    with db.session() as s:
        compte = s.get(Account, aid)
        billing.offrir(compte, "studio", 300, par="essai")
    with db.session() as s:
        compte = s.get(Account, aid)
        plan = billing.plan_of(compte)
        assert (plan.key, plan.hours, compte.plan) == ("studio", 300, "studio")
        assert billing.revenu_mensuel(compte) == 0
        assert essai.bandeau(s, compte) is None
        billing.check_hours(s, compte, 250 * 3600)        # 250 h passent : la formule offerte en donne 300
    page = client.get("/app/abonnement").text
    assert "offerte" in page and "300 h" in page and 'action="/app/abonnement/pro"' not in page
    # même un formulaire forgé n'ouvre aucun paiement
    appels = []
    monkeypatch.setattr(billing, "checkout_url", lambda *a, **k: appels.append(a) or "https://paiement.example")
    r = client.post("/app/abonnement/pro", data={"periode": "mensuel"}, follow_redirects=False)
    assert r.status_code == 303 and "paiement.example" not in r.headers["location"] and not appels


def test_l_administration_offre_une_formule(client, monkeypatch):
    from voilaclip import billing, config, db
    from voilaclip.models import Account
    monkeypatch.setenv("ADMIN_API_TOKEN", "jeton-admin-essai-assez-long-0123456789")
    config.reload_settings()
    login(client, "Admin offert")
    aid = _espace("Admin offert")
    r = client.post(f"/api/admin/comptes/{aid}", json={"offert": True, "offert_formule": "studio", "offert_heures": 300},
                    headers={"Authorization": "Bearer jeton-admin-essai-assez-long-0123456789"})
    assert r.status_code == 200, r.text
    assert r.json()["heures_par_mois"] == 300 and r.json()["formule"] == "studio"
    with db.session() as s:
        assert billing.offerte(s.get(Account, aid))["heures"] == 300
    r = client.post(f"/api/admin/comptes/{aid}", json={"offert": True, "offert_formule": "inconnue"},
                    headers={"Authorization": "Bearer jeton-admin-essai-assez-long-0123456789"})
    assert r.status_code == 400
