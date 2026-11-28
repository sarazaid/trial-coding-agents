"""Indicateurs : fonctions pures de voilaclip/qualite.py, puis requêtes de voilaclip/indicateurs.py."""
import json
from datetime import timedelta

import pytest

from voilaclip import qualite
from voilaclip.qualite import PAS_ASSEZ

# ---------------------------------------------------------------- fonctions pures


def test_wilson_et_seuil_d_effectif():
    assert qualite.wilson(8, 10) == pytest.approx([0.4902, 0.9433], abs=0.001)
    assert qualite.wilson(0, 0) is None
    assert qualite.wilson(0, 20)[0] == 0.0 and qualite.wilson(20, 20)[1] == 1.0
    assert qualite.taux(3, 5) == {"valeur": None, "k": 3, "n": 5, "ic95": None, "etat": PAS_ASSEZ}
    plein = qualite.taux(15, 20)
    assert plein["valeur"] == 0.75 and plein["etat"] == "ok" and plein["ic95"] == pytest.approx([0.531, 0.888], abs=0.001)
    assert qualite.taux(0, 0, seuil=0)["valeur"] is None          # jamais de division par zéro


def test_appariement_par_recouvrement_un_a_un():
    assert qualite.recouvrement((10, 40), (30, 35)) == 1.0         # l'annotation courte est toute dans le short
    assert qualite.recouvrement((10, 40), (35, 60)) == pytest.approx(0.2)
    assert qualite.recouvrement((10, 40), (50, 60)) == 0.0
    proposes = [{"start": 10, "end": 40, "score": 0.9}, {"start": 12, "end": 42, "score": 0.5},
                {"start": 100, "end": 130, "score": 0.7}]
    verites = [{"start": 20, "end": 30}, {"start": 200, "end": 210}]
    # Deux propositions sur le même moment : la mieux notée le prend, l'autre est une fausse alerte.
    assert qualite.apparier(proposes, verites) == {"paires": [(0, 0, 1.0)], "fp": [1, 2], "fn": [1]}
    assert qualite.apparier(proposes, [{"start": 38, "end": 60}]) == {"paires": [], "fp": [0, 1, 2], "fn": [0]}
    assert "50 %" in qualite.DEFINITIONS["appariement"]


def test_precision_rappel_f1():
    m = qualite.mesures(15, 5, 10)
    assert (m["vp"], m["fp"], m["fn"]) == (15, 5, 10)
    assert m["precision"]["valeur"] == 0.75 and m["precision"]["n"] == 20
    assert m["rappel"]["valeur"] == 0.6 and m["rappel"]["n"] == 25
    assert m["f1"] == {"valeur": 0.6667, "n": 30, "ic95": None, "etat": "ok"}
    peu = qualite.mesures(3, 1, 1)
    assert peu["precision"]["valeur"] is None and peu["f1"]["etat"] == PAS_ASSEZ and peu["f1"]["n"] == 5


def _elements():
    a = ([{"verdict": "vp", "score": 2.0 - i / 20} for i in range(12)] + [{"verdict": "fp", "score": 0.3}] * 4
         + [{"verdict": "fn", "score": None}] * 6)
    b = ([{"verdict": "fp", "score": 3.0}] + [{"verdict": "vp", "score": 1.0 - i / 10} for i in range(3)]
         + [{"verdict": "fn", "score": None}] * 4)
    return ([{**e, "source_id": "A", "jeu": "fortnite", "classe": "mort"} for e in a]
            + [{**e, "source_id": "B", "jeu": "isaac", "classe": None} for e in b])


def test_detection_globale_par_video_par_jeu_par_classe():
    d = qualite.detection(_elements())
    assert (d["global"]["vp"], d["global"]["fp"], d["global"]["fn"]) == (15, 5, 10)
    assert d["global"]["f1"]["valeur"] == 0.6667
    assert [(r["cle"], r["vp"] + r["fp"] + r["fn"]) for r in d["par_video"]] == [("A", 22), ("B", 8)]
    assert d["par_video"][1]["precision"]["etat"] == PAS_ASSEZ      # 4 propositions : pas de pourcentage
    assert [r["cle"] for r in d["par_jeu"]] == ["fortnite", "isaac"]
    assert [r["cle"] for r in d["par_classe"]] == ["mort", "non classé"]
    assert [(p["premiers"], p["n"]) for p in d["precision_k"]] == [(1, 2), (3, 6), (5, 9)]
    franc = qualite.precision_k(_elements(), seuil=1)
    assert [p["valeur"] for p in franc] == [0.5, round(5 / 6, 4), round(8 / 9, 4)]


def test_courbe_precision_rappel_et_calibration():
    elements = ([{"verdict": "vp", "score": s} for s in (0.9, 0.8, 0.4)] + [{"verdict": "fp", "score": s} for s in (0.7, 0.2)]
                + [{"verdict": "fn", "score": None}])
    courbe = qualite.courbe_precision_rappel(elements, seuil=1)
    assert courbe["n"] == 6 and courbe["etat"] == "ok"
    points = {p["seuil"]: p for p in courbe["points"]}
    assert sorted(points) == [0.2, 0.4, 0.7, 0.8, 0.9]
    assert (points[0.2]["precision"], points[0.2]["rappel"]) == (0.6, 0.75)
    assert (points[0.8]["vp"], points[0.8]["fp"], points[0.8]["fn"]) == (2, 0, 2)
    assert (points[0.8]["precision"], points[0.8]["rappel"]) == (1.0, 0.5) and points[0.9]["rappel"] == 0.25
    assert qualite.courbe_precision_rappel(elements)["etat"] == PAS_ASSEZ
    tranches = qualite.calibration(elements, seuil=1)
    assert [(t["de"], t["a"]) for t in tranches][-1] == (2.0, None) and len(tranches) == len(qualite.TRANCHES_SCORE)
    par_debut = {t["de"]: t["gardes"] for t in tranches}
    assert (par_debut[0.75]["k"], par_debut[0.75]["n"], par_debut[0.75]["valeur"]) == (2, 2, 1.0)
    assert (par_debut[0.5]["k"], par_debut[0.5]["n"]) == (0, 1) and par_debut[1.0]["valeur"] is None


def test_ecart_des_bornes_et_presence_des_signaux():
    bornes = qualite.ecart_bornes([
        {"start": 10, "auto_start": 12, "end": 40, "auto_end": 40},
        {"start": 5, "auto_start": 5, "end": 33, "auto_end": 30},
        {"start": 50, "auto_start": 50.02, "end": 80, "auto_end": 80}], seuil=1)
    assert bornes["n"] == 3 and (bornes["corriges"]["k"], bornes["corriges"]["n"]) == (2, 3)
    assert bornes["debut"] == {"n": 1, "ecart_moyen": 2.0, "ecart_median": 2.0, "sens_moyen": -2.0}
    assert bornes["fin"] == {"n": 1, "ecart_moyen": 3.0, "ecart_median": 3.0, "sens_moyen": 3.0}
    assert qualite.ecart_bornes([])["debut"]["ecart_moyen"] is None
    signaux = qualite.presence_signaux([
        {"signals": {"laugh": 0.8}, "garde": True}, {"signals": {"laugh": 0.5, "loud": 0.9}, "garde": True},
        {"signals": {"loud": 0.9}, "garde": False}, {"signals": {"loud": 0.4, "laugh": 0.1}, "garde": False}], seuil=1)
    assert (signaux["gardes"], signaux["refuses"]) == (2, 2)
    assert [(r["signal"], r["gardes"]["valeur"], r["refuses"]["valeur"], r["ecart"]) for r in signaux["signaux"]] == [
        ("laugh", 1.0, 0.0, 1.0), ("loud", 0.5, 1.0, -0.5)]


def test_repartition_accord_confusion_et_vues():
    r = qualite.repartition(["a", "b", "a", None], ("a", "b", "c"))
    assert (r["n"], r["mesures"], r["non_mesure"]) == (4, 3, 1)
    assert r["parts"] == [{"cle": "a", "k": 2, "n": 3, "valeur": 0.6667}, {"cle": "b", "k": 1, "n": 3, "valeur": 0.3333},
                          {"cle": "c", "k": 0, "n": 3, "valeur": 0.0}]
    assert qualite.repartition([None])["parts"] == [] and qualite.repartition([None])["non_mesure"] == 1
    accord = qualite.accord([("x", "x"), ("x", "y"), (None, "x")], seuil=1)
    assert (accord["k"], accord["n"], accord["valeur"]) == (1, 2, 0.5)
    paires = [("rage", "rage")] * 3 + [("joie", "rage")] + [("joie", "joie")] * 2 + [(None, "peur")]
    c = qualite.confusion(paires, ("joie", "rage", "peur"), seuil=1)
    assert c["categories"] == ["joie", "rage", "peur"] and c["matrice"] == [[2, 0, 0], [1, 3, 0], [0, 0, 0]]
    assert (c["n"], c["non_mesure"], c["exactitude"]["valeur"]) == (6, 1, 0.8333)
    assert c["f1_macro"] == {"valeur": 0.8286, "n": 6, "classes": 2, "etat": "ok"}
    assert c["par_classe"][0] == {"classe": "joie", "support": 2, "lus": 3, "precision": 0.6667, "rappel": 1.0, "f1": 0.8}
    assert c["par_classe"][2]["f1"] is None                          # jamais annotée, jamais lue : non mesuré
    assert qualite.confusion(paires, ("joie", "rage"))["f1_macro"]["valeur"] is None   # 6 couples : pas assez
    vues = qualite.comparer_vues([100, 200, 300, 400, 500], [50, 100, 150, 200, 250])
    assert vues["rapport_medianes"] == 2.0 and vues["vendeurs"] == {"n": 5, "mediane": 300.0, "moyenne": 300.0}
    court = qualite.comparer_vues([100, 200], [50, 100, 150, 200, 250])
    assert court["rapport_medianes"] is None and court["etat"] == PAS_ASSEZ and court["vendeurs"]["n"] == 2


# ---------------------------------------------------------------- requêtes

def _donnees():
    """Un compte Pro actif (deux vidéos, des décisions, des annotations, une publication) et un compte en essai."""
    from voilaclip import db, mesure, services
    from voilaclip.models import Account, Job, Moment, Publication, Short, Source
    from voilaclip.models_admin import Annotation
    from voilaclip.models_mesure import PageHit
    ids: dict = {}
    with db.session() as s:
        a = services.login_user(s, email="a@example.com", name="A").account_id
        b = services.login_user(s, email="b@example.com", name="B").account_id
        acc = s.get(Account, a)
        acc.plan, acc.settings = "pro", {**(acc.settings or {}), "abonnement": {"statut": "active"}}
        s1 = Source(account_id=a, kind="upload", status="ready", game="fortnite", duration=3600, size=2 * 1024 ** 3)
        s2 = Source(account_id=a, kind="upload", status="ready", game="isaac", duration=1800)
        s3 = Source(account_id=a, kind="upload", status="failed", error="vidéo trop courte (12 s, minimum 20 s)")
        s.add_all([s1, s2, s3])
        s.flush()

        def moment(src, start, *, status="proposed", origin="auto", score=1.0, short="ready", **kw):
            m = Moment(account_id=a, source_id=src.id, start=start, end=start + 30, peak=start + 10, score=score,
                       auto_start=start, auto_end=start + 30, status=status, origin=origin, **kw)
            s.add(m)
            s.flush()
            sh = Short(account_id=a, source_id=src.id, moment_id=m.id, status=short, video_path="v.mp4", score=score)
            s.add(sh)
            s.flush()
            return m, sh
        juge = {"sens": {"emotion": "rage", "intensite": 0.9, "source": "modele"},
                "voix": {"emotion": "colère", "intensite": 0.8, "relative": 0.9}, "visage": "joie"}
        _, sh_garde = moment(s1, 100, score=1.4, emotion="rage", classe="mort", potentiel=85, important=True,
                             vendeur=True, avis=juge, signals={"laugh": 0.8, "death": 0.9})
        moment(s1, 300, status="kept", score=1.1, emotion="aucune", classe="mort", potentiel=40, important=False,
               vendeur=False, avis={"sens": {"emotion": "neutre", "intensite": 0.1, "source": "modele"}})
        m3, _ = moment(s1, 500, status="kept", score=0.9, classe="rires", important=False)
        m3.start = 495.0                                           # borne corrigée par le streamer : 5 s plus tôt
        _, sh_refuse = moment(s1, 700, score=0.4, emotion="joie", classe="autre", potentiel=20, vendeur=False,
                              important=False, signals={"loud": 0.9})
        moment(s1, 900, status="kept", origin="manual", score=0.0)          # ajouté à la main : manqué
        moment(s1, 1100, origin="marker", score=1.7)                        # marqueur : manqué
        moment(s1, 1300, score=0.5)                                         # ni gardé ni refusé : ne compte pas
        moment(s2, 100, score=1.2, emotion="rage", classe="mort")           # recouvre l'annotation « mort »
        moment(s2, 300, score=0.8, emotion="joie", classe="autre")          # aucune annotation : fausse alerte
        s.add_all([Annotation(source_id=s2.id, account_id=a, start=110, end=125, kind="mort", emotion="rage"),
                   Annotation(source_id=s2.id, account_id=a, start=500, end=520, kind="victoire", emotion="joie"),
                   Annotation(source_id=s2.id, account_id=a, start=0, end=50, kind="aucun")])
        s.add(Publication(account_id=a, short_id=sh_garde.id, provider="youtube", status="published",
                          published_at=mesure.now(), stats={"viewCount": 900, "updated": "2026-11-15"}))
        s.add(Publication(account_id=a, short_id=sh_refuse.id, provider="youtube", status="published",
                          published_at=mesure.now() - timedelta(weeks=1), stats={"viewCount": 300, "updated": "x"}))
        s.add(PageHit(day=mesure.now().date(), path="/", lang="fr", referer_host="", hits=40))
        s.add(Job(kind="analyze", status="queued", payload={}))
        s.add(Job(kind="render", status="failed", payload={}, finished_at=mesure.now()))
        ids.update(a=a, b=b, s1=s1.id, s2=s2.id, garde=sh_garde.id, refuse=sh_refuse.id)
    with db.session() as s:                                        # les décisions du streamer, par le vrai chemin
        services.approve(s, a, ids["garde"])
        services.reject(s, a, ids["refuse"])
    mesure.record_usage("calcul", 10, account_id=a, source_id=ids["s1"], tache="analyze", echec=False)
    mesure.record_usage("calcul", 30, account_id=a, source_id=ids["s1"], short_id=ids["garde"], tache="analyze")
    mesure.record_usage("transcription", 10, account_id=a, source_id=ids["s1"], moteur="gateway")
    mesure.record_usage("jetons_entree", 100_000, account_id=a, source_id=ids["s1"], appel="juge")
    mesure.record_usage("calcul", 5)                               # entretien : ni compte ni source
    return ids


def test_detection_par_les_decisions_puis_par_les_annotations(env):
    from voilaclip import db, indicateurs
    ids = _donnees()
    with db.session() as s:
        d = indicateurs.detection(s, verite="decisions", seuil=1)
        assert d["verite"] == "decisions" and (d["global"]["vp"], d["global"]["fp"], d["global"]["fn"]) == (3, 1, 2)
        assert d["global"]["precision"]["valeur"] == 0.75 and d["global"]["rappel"]["valeur"] == 0.6
        assert d["etiquettes"] == 6 and d["videos"] == 1
        assert [r["cle"] for r in d["par_jeu"]] == ["fortnite"]
        assert {r["cle"]: r["vp"] for r in d["par_classe"]}["mort"] == 2
        assert d["bornes"]["debut"]["n"] == 1 and d["bornes"]["debut"]["ecart_moyen"] == 5.0
        assert d["bornes"]["n"] == 3                                 # le moment ajouté à la main n'a pas de proposition
        assert (d["signaux"]["gardes"], d["signaux"]["refuses"]) == (3, 1)
        assert d["precision_k"][0]["premiers"] == 1 and d["precision_k"][0]["valeur"] == 1.0
        assert indicateurs.detection(s, verite="decisions")["global"]["f1"]["etat"] == PAS_ASSEZ
        # Des annotations existent : en mode automatique, la vérité est celle de la personne.
        auto = indicateurs.detection(s, seuil=1)
        assert auto["verite"] == "annotations" and auto["videos"] == 1
        assert (auto["global"]["vp"], auto["global"]["fp"], auto["global"]["fn"]) == (1, 1, 1)
        assert {r["cle"]: (r["vp"], r["fn"]) for r in auto["par_classe"]} == {
            "mort": (1, 0), "autre": (0, 0), "victoire": (0, 1)}
        assert [r["cle"] for r in auto["par_video"]] == [ids["s2"]]
        autre = indicateurs.detection(s, account_id=ids["b"], seuil=1)
        assert autre["etiquettes"] == 0 and autre["global"]["precision"]["valeur"] is None
        json.dumps(d), json.dumps(auto)


def test_humeurs_et_classes(env):
    from voilaclip import db, indicateurs
    _donnees()
    with db.session() as s:
        h = indicateurs.humeurs(s, seuil=1)
        assert h["moments"] == 9
        retenue = {p["cle"]: p["k"] for p in h["retenue"]["parts"]}
        assert (retenue["rage"], retenue["joie"], retenue["aucune"]) == (2, 2, 1) and h["retenue"]["non_mesure"] == 4
        assert (h["aucune"]["k"], h["aucune"]["n"]) == (1, 5)
        juge = {p["cle"]: p["k"] for p in h["par_source"]["juge"]["parts"]}
        assert (juge["rage"], juge["aucune"]) == (1, 1) and h["par_source"]["juge"]["mesures"] == 2
        assert h["par_source"]["voix"]["mesures"] == 1 and h["par_source"]["visage"]["mesures"] == 1
        assert (h["accord"]["juge_voix"]["k"], h["accord"]["juge_voix"]["n"]) == (1, 1)     # rage et colère
        assert (h["accord"]["juge_visage"]["k"], h["accord"]["juge_visage"]["n"]) == (0, 1)
        assert h["confusion"]["n"] == 1 and h["confusion"]["exactitude"]["valeur"] == 1.0
        c = indicateurs.classes(s, seuil=1)
        classe = {p["cle"]: p["k"] for p in c["classe"]["parts"]}
        assert (classe["mort"], classe["rires"], classe["autre"]) == (3, 1, 2) and c["classe"]["non_mesure"] == 3
        assert (c["important"]["k"], c["important"]["n"], c["important"]["non_mesure"]) == (1, 4, 5)
        assert (c["vendeur"]["k"], c["vendeur"]["n"], c["vendeur"]["valeur"]) == (1, 3, 0.3333)
        assert (c["potentiel"]["n"], c["potentiel"]["mediane"]) == (3, 40.0)
        assert [t["k"] for t in c["potentiel"]["tranches"]] == [0, 0, 1, 0, 1, 0, 0, 0, 1, 0]
        assert c["vendeurs_resultat"]["vendeurs"] == {"n": 1, "mediane": 900.0, "moyenne": 900.0}
        assert c["vendeurs_resultat"]["autres"]["n"] == 1 and c["vendeurs_resultat"]["rapport_medianes"] is None
        assert indicateurs.classes(s)["vendeur"]["etat"] == PAS_ASSEZ
        json.dumps(h), json.dumps(c)


def test_entonnoir_activite_et_etoile_polaire(env):
    from voilaclip import db, indicateurs
    _donnees()
    with db.session() as s:
        e = indicateurs.entonnoir(s, seuil=1)
        assert e["pages_vues"] == 40 and e["inscriptions_pour_100_pages_vues"] == 5.0
        assert [(x["cle"], x["n"]) for x in e["etapes"]] == [
            ("inscription", 2), ("premiere_video", 1), ("premier_short_pret", 1), ("premier_short_valide", 1),
            ("premiere_publication", 1), ("abonnement", 1)]
        assert e["etapes"][1]["depuis_inscription"]["valeur"] == 0.5
        assert e["etapes"][2]["depuis_precedente"]["valeur"] == 1.0
        assert indicateurs.entonnoir(s)["etapes"][1]["depuis_inscription"]["etat"] == PAS_ASSEZ
        act = indicateurs.activite(s, semaines=4, seuil=1)
        assert len(act["semaines"]) == 4 and act["mesure_depuis"]
        semaine, avant = act["semaines"][-1], act["semaines"][-2]
        assert (semaine["comptes_actifs"], semaine["videos"], semaine["heures_traitees"]) == (1, 3, 1.5)
        assert (semaine["shorts_proposes"], semaine["shorts_valides"], semaine["shorts_refuses"]) == (9, 1, 1)
        assert semaine["taux_validation"]["valeur"] == 0.5 and semaine["shorts_publies"] == 1
        assert avant["shorts_publies"] == 1 and avant["shorts_valides"] is None      # avant la mise en service
        assert act["etoile_polaire"] == {"cle": "shorts_publies", "semaine_en_cours": 1, "semaine_precedente": 1}
        assert act["semaines"][0]["shorts_publies"] == 0
        json.dumps(e), json.dumps(act)


def test_couts_revenus_marge_et_sante(env):
    from voilaclip import config, db, indicateurs
    ids = _donnees()
    t = config.settings
    with db.session() as s:
        c = indicateurs.couts(s)
        calcul = 45 * t.tarif_calcul_eur_seconde
        attendu = calcul + 10 * t.tarif_transcription_eur_minute + 0.1 * t.tarif_jetons_entree_eur_million
        assert c["total_eur"] == pytest.approx(attendu, abs=1e-4) and c["lignes"] == 5 and c["sans_tarif"] == 0
        assert c["par_genre"]["calcul"]["quantite"] == 45 and c["par_genre"]["transcription"]["unite"] == "min"
        assert c["par_genre"]["jetons_sortie"] == {"quantite": 0.0, "unite": "jeton", "cout_eur": 0.0, "lignes": 0}
        assert c["passerelle_eur"] == pytest.approx(attendu - calcul, abs=1e-4)
        de_la_source = attendu - 5 * t.tarif_calcul_eur_seconde
        assert c["par_source"] == {"valeur": pytest.approx(de_la_source, abs=1e-4), "n": 1}
        assert c["par_short"]["n"] == 1 and c["par_heure_video"] == {"valeur": pytest.approx(de_la_source, abs=1e-4), "n": 1.0}
        assert c["sources_les_plus_cheres"][0]["source_id"] == ids["s1"]
        assert c["stockage_estime_eur"] == pytest.approx(
            2 * t.source_retention_days / 30 * t.tarif_stockage_eur_go_mois, abs=1e-5)
        assert indicateurs.couts(s, account_id=ids["b"])["total_eur"] == 0 and \
            indicateurs.couts(s, account_id=ids["b"])["par_source"] == {"valeur": None, "n": 0}
        r = indicateurs.revenus(s)
        assert (r["comptes"], r["payants"], r["revenu_mensuel_eur"]) == (2, 1, 39)
        assert {x["formule"]: (x["comptes"], x["payants"], x["revenu_eur"]) for x in r["par_formule"]} == {
            "essai": (1, 0, 0), "createur": (0, 0, 0), "pro": (1, 1, 39), "studio": (0, 0, 0)}
        roi = indicateurs.roi(s)
        assert roi["revenu_mensuel_eur"] == 39 and roi["cout_fixe_eur_mois"] == t.cout_fixe_eur_mois
        assert roi["marge_variable_eur"] == pytest.approx(39 - attendu, abs=0.02)
        assert roi["marge_apres_fixe_eur"] == pytest.approx(39 - (attendu - calcul) - t.cout_fixe_eur_mois, abs=0.02)
        assert roi["taux_marge_variable"] == pytest.approx((39 - attendu) / 39, abs=0.001)
        sante = indicateurs.sante(s)
        assert (sante["file"]["en_attente"], sante["file"]["echecs"]) == (1, 1)
        assert sante["file"]["attente_la_plus_longue_s"] >= 0
        par_type = {k["type"]: k for k in sante["par_type"]}
        assert par_type["analyze"]["en_attente"] == 1 and par_type["analyze"]["duree_mediane_s"] == 20.0
        assert par_type["render"]["echecs"] == 1 and par_type["render"]["duree_mediane_s"] is None
        assert sante["sources"]["en_echec"] == 1
        assert sante["sources"]["motifs"] == [{"motif": "vidéo trop courte (12 s, minimum 20 s)", "n": 1}]
        json.dumps(c), json.dumps(r), json.dumps(roi), json.dumps(sante)


def test_un_abonnement_arrete_ne_compte_plus_et_sans_revenu_pas_de_taux(env):
    from voilaclip import db, indicateurs
    from voilaclip.models import Account
    ids = _donnees()
    with db.session() as s:
        acc = s.get(Account, ids["a"])
        acc.settings = {**acc.settings, "abonnement": {"statut": "canceled"}}
    with db.session() as s:
        assert indicateurs.revenus(s)["payants"] == 0 and indicateurs.revenus(s)["revenu_moyen_par_payant_eur"] is None
        roi = indicateurs.roi(s)
        assert roi["revenu_mensuel_eur"] == 0 and roi["taux_marge_variable"] is None
        assert indicateurs.entonnoir(s, seuil=1)["etapes"][-1]["n"] == 0


def test_les_definitions_sont_livrees_avec_les_chiffres(env):
    from voilaclip import indicateurs
    d = indicateurs.definitions()
    assert set(d["classement"]) == {"emotion", "classe", "potentiel", "produit", "important", "vendeur"}
    assert {"verite", "appariement", "precision", "rappel", "f1", "intervalle"} <= set(d["qualite"])
    assert {"etoile_polaire", "taux_validation", "entonnoir", "couts", "marge"} <= set(d["activite"])
    assert d["seuils"]["effectif"] == 20 and d["seuils"]["vendeur"] == 70 and "short_valide" in d["evenements"]
    json.dumps(d)
