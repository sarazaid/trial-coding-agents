"""Tableau de bord d'administration (/admin) : accès, rendu de chaque page sur une base vide et sur la base
de démonstration, valeurs exactes de quelques indicateurs sur un petit jeu construit à la main, CSV, JSON,
actions sur un espace, annotation (créer, modifier, supprimer, cloisonnement), temps de traitement par
vidéo, demandes de contact (lecture seule, page d'origine, robots, aucune adresse à l'écran)."""
import csv
import dataclasses
import html
import io
import re
from datetime import timedelta

import pytest
from conftest import login

from scripts import captures, seed_demo

PAGES = ("/admin", "/admin/videos", "/admin/detection", "/admin/humeurs", "/admin/audience", "/admin/couts",
         "/admin/espaces", "/admin/demandes", "/admin/sante", "/admin/annotation", "/admin/croissance")
JETON = "jeton-d-administration-de-test-0123456789"
CLE_NUE = re.compile(r"admin\.[a-z0-9_]+\.[a-z0-9_.]+")   # une clé de texte restée telle quelle : texte manquant


def _admin(client, nom: str = "Régie") -> str:
    """Ouvre une session d'administrateur de la plateforme ; rend l'identifiant de son espace."""
    from voilaclip import db
    from voilaclip.models import User

    login(client, nom)
    with db.session() as s:
        user = s.query(User).filter(User.name == nom).one()
        user.is_admin = True
        return user.account_id


def _propre(page: str, chemin: str) -> str:
    """La page ne laisse passer ni clé de texte nue, ni script ou style en ligne, ni ressource tierce."""
    texte = html.unescape(page)
    assert not CLE_NUE.search(re.sub(r'(href|action|src)="[^"]*"', "", texte)), (chemin, CLE_NUE.search(texte))
    for balise in re.findall(r"<script\b[^>]*>", page):
        assert 'src="/static/js/' in balise, (chemin, balise)
    assert "<style" not in page and not re.search(r"\son[a-z]+=", page), chemin
    for adresse in re.findall(r'<(?:script|link|img|video|source|iframe)\b[^>]*?\s(?:src|href)="([^"]*)"', page):
        assert adresse.startswith("/") and not adresse.startswith("//"), (chemin, adresse)
    return texte


def _jeu_a_la_main() -> dict:
    """Un espace, cinq vidéos (600, 1 200, 1 800 et 6 000 s, plus une en échec sans durée), cinq moments
    (émotions : 2 joie, 1 rage, 1 aucune, 1 non mesurée), cinq publications dont une sans relevé."""
    from voilaclip import db
    from voilaclip.models import Account, Moment, Publication, Short, Source, now

    t0 = now() - timedelta(days=3)
    with db.session() as s:
        compte = Account(name="La Tanière")
        s.add(compte)
        s.flush()
        sources = []
        for i, (duree, etat, genre, jeu) in enumerate((
                (600.0, "ready", "upload", "fortnite"), (1200.0, "ready", "twitch_vod", "fortnite"),
                (1800.0, "ready", "twitch_vod", "valorant"), (6000.0, "analyzing", "youtube", "valorant"),
                (0.0, "failed", "upload", "generic"))):
            src = Source(account_id=compte.id, kind=genre, title=f"Vidéo {i}", status=etat, duration=duree, game=jeu,
                         error="fichier illisible" if etat == "failed" else "", created_at=t0)
            s.add(src)
            sources.append(src)
        s.flush()
        # émotion, signaux, vendeur, vues des publications (None : publication partie mais pas encore relevée)
        lignes = (("joie", {"death": 0.9, "laugh": 0.6}, True, (100, 300)), ("joie", {"victory": 0.95}, True, (1000,)),
                  ("rage", {"death": 0.2, "scream": 0.8}, False, (50,)), ("aucune", {"laugh": 0.1}, False, (None,)),
                  (None, {}, None, ()))
        ids = {"compte": compte.id, "sources": [x.id for x in sources], "shorts": []}
        for i, (emotion, signaux, vendeur, vues) in enumerate(lignes):
            m = Moment(account_id=compte.id, source_id=sources[0].id, start=10.0 + 40 * i, end=30.0 + 40 * i,
                       peak=20.0 + 40 * i, score=1.0 + i / 10, signals=signaux, origin="auto", status="proposed",
                       emotion=emotion, classe="victoire" if "victory" in signaux else None, important=bool(signaux),
                       vendeur=vendeur, created_at=t0)
            s.add(m)
            s.flush()
            sh = Short(account_id=compte.id, source_id=sources[0].id, moment_id=m.id, status="published" if vues else "ready",
                       created_at=t0)
            s.add(sh)
            s.flush()
            ids["shorts"].append(sh.id)
            for j, v in enumerate(vues):
                s.add(Publication(account_id=compte.id, short_id=sh.id, provider=("youtube", "tiktok")[j],
                                  status="published", published_at=t0 + timedelta(hours=2),
                                  stats={"views": v, "updated": now().isoformat()} if v is not None else {}))
    return ids


# ---------------------------------------------------------------- accès

def test_acces_anonyme_utilisateur_administrateur(client, monkeypatch):
    from voilaclip import config, db
    from voilaclip.models import Source

    with db.session() as s:
        assert s.query(Source).count() == 0
    ecritures = ("/admin/espaces/x/formule", "/admin/espaces/x/essai", "/admin/espaces/x/interne",
                 "/admin/annotation/x", "/admin/annotation/x/y", "/admin/annotation/x/y/supprimer")
    for qui in ("anonyme", "streamer"):
        if qui == "streamer":
            login(client, "Streamer ordinaire")
            assert 'href="/admin"' not in client.get("/app").text   # le lien du menu est réservé
        for chemin in (*PAGES, "/admin/espaces/x", "/admin/annotation/x", "/admin/media/x", "/admin?format=csv"):
            assert client.get(chemin, follow_redirects=False).status_code == 404, (qui, chemin)   # /admin ne se révèle pas
        for chemin in ecritures:
            assert client.post(chemin, data={"confirmer": "1"}, follow_redirects=False).status_code == 404, (qui, chemin)
    client.post("/auth/deconnexion")
    _admin(client)
    assert 'href="/admin"' in client.get("/app").text
    for chemin in PAGES:
        assert client.get(chemin).status_code == 200, chemin
    for chemin in ("/admin/espaces/inconnu", "/admin/annotation/inconnue", "/admin/media/inconnue"):
        assert client.get(chemin).status_code == 404, chemin

    # La même donnée en JSON : par le jeton d'administration, pas par la session.
    assert client.get("/api/admin/indicateurs/videos").status_code == 401
    assert client.get("/api/admin/indicateurs/videos", headers={"Authorization": "Bearer faux"}).status_code == 403
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=JETON))
    cle = {"Authorization": f"Bearer {JETON}"}
    assert client.get("/api/admin/indicateurs/videos", headers={"Authorization": "Bearer faux"}).status_code == 403
    noms = client.get("/api/admin/indicateurs", headers=cle).json()["indicateurs"]
    assert {"ensemble", "etoiles", "videos", "detection", "humeurs", "signaux", "audience", "couts", "sante"} <= set(noms)
    for nom in noms:
        assert client.get(f"/api/admin/indicateurs/{nom}?periode=tout", headers=cle).status_code == 200, nom
    assert client.get("/api/admin/indicateurs/inconnu", headers=cle).status_code == 404


# ---------------------------------------------------------------- rendu

def test_chaque_page_se_rend_sur_une_base_vide(client):
    _admin(client)
    for chemin in PAGES:
        reponse = client.get(chemin)
        assert reponse.status_code == 200, chemin
        texte = _propre(reponse.text, chemin)
        assert '<body class="app">' in reponse.text and "/static/css/admin.css" in reponse.text, chemin
    accueil = html.unescape(client.get("/admin").text)
    assert "non mesuré" in accueil and "Aucune activité sur cette période." in accueil
    assert "Aucun espace créé dans la période" not in accueil   # l'espace de l'administrateur vient d'être créé
    # « Non mesuré » ou « pas assez d'étiquettes » s'écrivent : jamais un zéro, jamais un pourcentage inventé.
    assert "Aucune étiquette sur cette période." in html.unescape(client.get("/admin/detection").text)
    assert "Aucun moment sur cette période." in html.unescape(client.get("/admin/humeurs").text)
    assert "Aucune publication sur cette période." in html.unescape(client.get("/admin/audience").text)
    couts = html.unescape(client.get("/admin/couts").text)
    assert "Aucun coût mesuré sur cette période." in couts and "non mesuré" in couts
    assert "Aucune demande sur cette période." in html.unescape(client.get("/admin/demandes").text)
    sante = html.unescape(client.get("/admin/sante").text)
    assert "Aucune vidéo de durée connue sur cette période." in sante
    assert sante.count("Aucune vidéo en échec sur cette période.") == 1
    # Sans revenu : pas de taux de marge ; le retour sur investissement se lit quand même (les serveurs coûtent).
    assert "pas de taux sans revenu" in accueil and "retour sur investissement du mois" in accueil
    assert "0 %" not in html.unescape(client.get("/admin/detection").text)
    # Des filtres inconnus ne cassent rien.
    assert client.get("/admin/videos?periode=xyz&espace=inconnu&jeu=inconnu").status_code == 200
    assert "kit de campagnes" in texte.lower() and "À valider avant tout envoi." in texte   # dernière page : croissance


def test_chaque_page_se_rend_sur_la_base_de_demonstration(client):
    from voilaclip import db, indicateurs
    from voilaclip.models import Account, User
    from voilaclip.models_admin import Annotation

    with db.session() as s:
        rapport = seed_demo.seed(s, medias=False, admin=True)
        assert seed_demo.seed(s, medias=False, admin=True)["administration"] == rapport["administration"]   # idempotent
    with db.session() as s:
        assert s.query(Account).count() == 7 and s.query(User).filter(User.is_admin.is_(True)).count() == 1
        assert s.query(Annotation).count() == rapport["mesures"]["annotations"] + rapport["administration"]["annotations"]
        detection = indicateurs.detection(s)
        humeurs = indicateurs.humeurs(s)
        etoiles = indicateurs.etoiles(s)
    # Assez de matière pour que les taux se lisent : F1 chiffré sur des annotations, matrice de confusion.
    assert detection["verite"] == "annotations" and detection["etiquettes"] >= 40
    assert detection["global"]["f1"]["valeur"] is not None and detection["global"]["precision"]["ic95"]
    assert humeurs["confusion"]["n"] >= 20 and humeurs["retenue"]["mesures"] >= 40
    assert etoiles["streamers_actifs"]["comptes"] == 6 and etoiles["heures_live"]["valeur"] is None

    # Un compte ordinaire de la démonstration ne voit rien ; l'administrateur de démonstration voit tout.
    login(client, seed_demo.NOM_DEMO)
    assert client.get("/admin").status_code == 404
    client.post("/auth/deconnexion")
    assert login(client, seed_demo.NOM_ADMIN).headers["location"] == "/app"
    for chemin in captures.PAGES_ADMIN:
        reponse = client.get(captures.resoudre(chemin))
        assert reponse.status_code == 200, chemin
        texte = _propre(reponse.text, chemin)
        assert "@example." not in texte and "dev+" not in texte, chemin   # aucune adresse à l'écran
    # Chaque tableau de chaque page s'exporte.
    for chemin in captures.PAGES_ADMIN:
        adresse = captures.resoudre(chemin)
        for cle in sorted(set(re.findall(r"format=csv&amp;tableau=([a-z_]+)", client.get(adresse).text))):
            export = client.get(f"{adresse}?format=csv&tableau={cle}")
            assert export.status_code == 200 and export.headers["content-type"].startswith("text/csv"), (chemin, cle)
            assert len(list(csv.reader(io.StringIO(export.text.lstrip("﻿")), delimiter=";"))) >= 2, (chemin, cle)
    ensemble = html.unescape(client.get("/admin?periode=90").text)
    assert "non mesuré" in ensemble and "streamers actifs sur 7 jours" in ensemble   # heures regardées en live
    fiche = html.unescape(client.get(captures.resoudre("/admin/espaces/{espace}")).text)
    assert "Studio Lumen (démo)" in fiche and "Inès" in fiche and "Changer de formule" in fiche
    # Les filtres d'espace et de jeu passent par l'adresse.
    assert client.get(f"/admin/detection?espace={seed_demo.REPERES['espace']}&jeu=valorant&periode=tout").status_code == 200
    assert "Aucune vidéo sur cette période." in html.unescape(client.get("/admin/videos?jeu=gta&periode=7&espace="
                                                                         + seed_demo.REPERES["espace"]).text)


# ---------------------------------------------------------------- valeurs exactes

def test_valeurs_exactes_sur_un_petit_jeu(client):
    from voilaclip import db, indicateurs, qualite

    ids = _jeu_a_la_main()
    with db.session() as s:
        videos = indicateurs.videos(s)
        humeurs = indicateurs.humeurs(s)
        signaux = indicateurs.signaux(s, seuil=1)
        audience = indicateurs.audience(s)
        comparee = indicateurs.audience(s, seuil=1)
        ensemble = indicateurs.ensemble(s)
        par_jeu = indicateurs.videos(s, jeu="valorant")
    # Durées : 600, 1 200, 1 800 et 6 000 s ; la vidéo en échec n'a pas de durée (non mesurée, jamais zéro).
    assert videos["videos"] == 5
    assert videos["duree"] == {"n": 4, "non_mesure": 1, "min_s": 600.0, "max_s": 6000.0, "moyenne_s": 2400.0,
                               "mediane_s": 1500.0, "total_heures": 2.67}
    assert [(r["cle"], r["n"]) for r in videos["par_origine"]] == [("upload", 2), ("twitch_vod", 2), ("youtube", 1)]
    assert [(r["cle"], r["n"]) for r in videos["par_jeu"]] == [("fortnite", 2), ("valorant", 2), ("generic", 1)]
    assert videos["par_etat"] == {"pretes": 3, "en_cours": 1, "en_echec": 1,
                                  "motifs": [{"motif": "fichier illisible", "n": 1}]}
    assert videos["moments_par_video"] == {"n": 3, "moyenne": 1.667, "mediane": 0.0, "min": 0.0, "max": 5.0}
    assert par_jeu["videos"] == 2 and par_jeu["duree"]["min_s"] == 1800.0
    # Émotions : 2 joie, 1 rage, 1 aucune sur 4 moments lus ; le cinquième n'est pas mesuré.
    parts = {p["cle"]: (p["k"], p["valeur"]) for p in humeurs["retenue"]["parts"]}
    assert (humeurs["retenue"]["mesures"], humeurs["retenue"]["non_mesure"]) == (4, 1)
    assert parts["joie"] == (2, 0.5) and parts["rage"] == (1, 0.25) and parts["aucune"] == (1, 0.25)
    assert parts["peur"] == (0, 0.0)
    assert humeurs["aucune"] == {"valeur": None, "k": 1, "n": 4, "ic95": None, "etat": qualite.PAS_ASSEZ}
    # Effets et actions : le seuil d'un signal est 0,35 ; le moment sans signaux n'est pas mesuré.
    effets = {r["cle"]: (r["k"], r["n"]) for r in signaux["effets"]}
    actions = {r["cle"]: (r["k"], r["valeur"]) for r in signaux["actions"]}
    assert (signaux["mesures"], signaux["non_mesure"]) == (4, 1)
    assert effets["laugh"] == (1, 4) and effets["scream"] == (1, 4) and effets["chat"] == (0, 4)
    assert actions["death"] == (1, 0.25) and actions["victory"] == (1, 0.25) and actions["marker"] == (0, 0.0)
    assert signaux["sans_action"]["k"] == 2
    # Vues par action : mort = 100 et 300 ; victoire = 1 000 ; sans action = 50 ; une publication sans relevé.
    assert (audience["publications"], audience["mesurees"], audience["non_mesurees"]) == (5, 4, 1)
    par_action = {r["cle"]: r for r in audience["par_action"]}
    assert par_action["death"] == {"cle": "death", "n": 2, "shorts": 1, "vues": 400, "moyenne": 200.0, "mediane": 200.0,
                                   "rapport_mediane": None, "etat": indicateurs.PAS_ASSEZ_PUBLICATIONS}
    assert (par_action["victory"]["vues"], par_action["victory"]["mediane"]) == (1000, 1000.0)
    assert (par_action["aucune"]["n"], par_action["aucune"]["vues"]) == (1, 50)
    assert audience["ensemble"]["vues"] == 1450 and audience["ensemble"]["mediane"] == 200.0
    assert audience["vendeurs"]["etat"] == indicateurs.PAS_ASSEZ_PUBLICATIONS   # pas de comparaison sous 5
    assert {r["cle"]: r["rapport_mediane"] for r in comparee["par_action"]} == {"death": 1.0, "victory": 5.0, "aucune": 0.25}
    assert comparee["vendeurs"]["rapport_medianes"] == 6.0   # médianes : 300 contre 50
    assert audience["meilleurs"][0]["vues"] == 1000 and audience["meilleurs"][0]["actions"] == ["victory"]
    assert (ensemble["videos"], ensemble["videos_traitees"], ensemble["heures_video"]) == (5, 3, 2.67)
    assert (ensemble["shorts_proposes"], ensemble["shorts_publies"], ensemble["vues"]) == (5, 4, 1450)
    assert (ensemble["publications"], ensemble["publications_non_mesurees"]) == (5, 1)
    # Retour sur investissement : sans revenu et avec les seuls serveurs à payer, −100 % ; pas de taux de marge.
    with db.session() as s:
        roi = indicateurs.roi(s)
    assert roi["roi"] == -1.0 and roi["cout_total_eur_mois"] > 0 and roi["taux_marge_apres_fixe"] is None

    # Les mêmes chiffres à l'écran.
    _admin(client)
    page = html.unescape(client.get("/admin/videos").text)
    for attendu in ("10:00", "1 h 40", "40:00", "25:00", "2,7 h", "fichier illisible", "VOD Twitch"):
        assert attendu in page, attendu
    page = html.unescape(client.get("/admin/humeurs").text)
    assert "50 %" in page and "2 sur 4" in page and "pas assez d'étiquettes (n = 4)" in page
    assert humeurs["detectee"]["k"] == 3 and "moments où une émotion est détectée" in page
    page = html.unescape(client.get("/admin/audience").text)
    assert "pas assez de publications (n = 2)" in page and "1 450" in page and "trop peu pour comparer" in page

    # Un espace marqué « interne » sort de tous les indicateurs, sauf quand on le regarde lui.
    from voilaclip.models import Account
    with db.session() as s:
        compte = s.get(Account, ids["compte"])
        compte.settings = {**(compte.settings or {}), "interne": True}
    with db.session() as s:
        assert indicateurs.videos(s)["videos"] == 0 and indicateurs.audience(s)["publications"] == 0
        assert indicateurs.humeurs(s)["moments"] == 0 and indicateurs.ensemble(s)["shorts_proposes"] == 0
        assert indicateurs.videos(s, account_id=ids["compte"])["videos"] == 5


def test_csv_et_json_donnent_la_meme_donnee(client, monkeypatch):
    from voilaclip import config

    _jeu_a_la_main()
    _admin(client)
    export = client.get("/admin/videos?format=csv&tableau=origines")
    assert export.status_code == 200 and export.headers["content-type"] == "text/csv; charset=utf-8"
    assert "voilaclip-videos-origines.csv" in export.headers["content-disposition"]
    assert export.text.startswith("﻿")   # un tableur français l'ouvre tel quel
    lignes = list(csv.reader(io.StringIO(export.text.lstrip("﻿")), delimiter=";"))
    assert lignes == [["Origine", "Vidéos", "Heures de vidéo"], ["fichier envoyé", "2", "0,17"],
                      ["VOD Twitch", "2", "0,83"], ["YouTube", "1", "1,67"]]
    lignes = list(csv.reader(io.StringIO(client.get("/admin/audience?format=csv&tableau=actions").text.lstrip("﻿")),
                             delimiter=";"))
    assert lignes[0][:4] == ["Action", "Publications", "Shorts", "Vues"]
    assert ["mort", "2", "1", "400", "200,0", "200,0", "pas assez de publications (n = 2)"] in lignes
    assert client.get("/admin/videos?format=csv").status_code == 200            # sans nom : le premier tableau
    assert client.get("/admin/videos?format=csv&tableau=inconnu").status_code == 404
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=JETON))
    donnees = client.get("/api/admin/indicateurs/videos", headers={"Authorization": f"Bearer {JETON}"}).json()
    assert donnees["duree"]["mediane_s"] == 1500.0 and donnees["par_origine"][0] == {"cle": "upload", "n": 2, "heures": 0.17}
    filtre = client.get("/api/admin/indicateurs/videos?jeu=valorant", headers={"Authorization": f"Bearer {JETON}"}).json()
    assert filtre["videos"] == 2


# ---------------------------------------------------------------- espaces

def test_actions_sur_un_espace_confirmees(client):
    from voilaclip import db, indicateurs
    from voilaclip.models import Account, now

    ids = _jeu_a_la_main()
    _admin(client)
    fiche = f"/admin/espaces/{ids['compte']}"
    page = html.unescape(client.get(fiche).text)
    assert "La Tanière" in page and "Changer de formule" in page and "Prolonger l'essai" in page
    # Sans la case de confirmation, rien ne change.
    assert client.post(f"{fiche}/formule", data={"formule": "pro"}, follow_redirects=False).status_code == 303
    assert client.post(f"{fiche}/interne", data={"interne": "1"}, follow_redirects=False).status_code == 303
    with db.session() as s:
        compte = s.get(Account, ids["compte"])
        assert compte.plan == "essai" and not (compte.settings or {}).get("interne")
        compte.trial_ends_at = now() - timedelta(days=2)   # essai fini : la prolongation part d'aujourd'hui
    assert "case de confirmation" in html.unescape(client.get(fiche).text)
    assert client.post(f"{fiche}/formule", data={"formule": "inconnue", "confirmer": "1"},
                       follow_redirects=False).status_code == 303
    assert client.post(f"{fiche}/essai", data={"jours": "400", "confirmer": "1"}, follow_redirects=False).status_code == 303
    with db.session() as s:
        assert s.get(Account, ids["compte"]).plan == "essai" and s.get(Account, ids["compte"]).trial_ends_at < now()
    for action, champs in (("formule", {"formule": "pro"}), ("essai", {"jours": "10"}), ("interne", {"interne": "1"})):
        reponse = client.post(f"{fiche}/{action}", data={**champs, "confirmer": "1"}, follow_redirects=False)
        assert reponse.status_code == 303 and reponse.headers["location"] == fiche, action
    with db.session() as s:
        compte = s.get(Account, ids["compte"])
        assert compte.plan == "pro" and compte.settings["interne"] is True
        assert timedelta(days=9, hours=23) < compte.trial_ends_at - now() < timedelta(days=10, minutes=1)
        assert ids["compte"] in indicateurs.comptes_internes(s) and indicateurs.videos(s)["videos"] == 0
        liste = {r["account_id"]: r for r in indicateurs.espaces(s)["espaces"]}
        assert liste[ids["compte"]]["interne"] and liste[ids["compte"]]["videos"] == 5
    assert "interne" in html.unescape(client.get("/admin/espaces").text)
    client.post(f"{fiche}/interne", data={"interne": "0", "confirmer": "1"})
    with db.session() as s:
        assert "interne" not in s.get(Account, ids["compte"]).settings and indicateurs.videos(s)["videos"] == 5
    assert client.post("/admin/espaces/inconnu/formule", data={"formule": "pro", "confirmer": "1"}).status_code == 404


# ---------------------------------------------------------------- annotation

def test_annotation_creer_modifier_supprimer_cloisonnement(client):
    from voilaclip import db, indicateurs
    from voilaclip.models import Moment, User
    from voilaclip.models_admin import AUCUN_MOMENT, Annotation

    ids = _jeu_a_la_main()
    video, autre = ids["sources"][0], ids["sources"][1]

    def notes() -> list:
        with db.session() as s:
            return [(a.id, a.source_id, a.account_id, a.start, a.end, a.kind, a.emotion, a.important, a.vendeur, a.note)
                    for a in s.query(Annotation).order_by(Annotation.start)]

    plage = {"debut": "0:12", "fin": "0:28", "genre": "victoire", "emotion": "joie", "important": "oui", "vendeur": "",
             "note": "belle fin"}
    # Ni un visiteur ni un streamer ne posent d'annotation, même sur leur propre vidéo.
    assert client.post(f"/admin/annotation/{video}", data=plage, follow_redirects=False).status_code == 404
    login(client, "Streamer ordinaire")
    assert client.post(f"/admin/annotation/{video}", data=plage, follow_redirects=False).status_code == 404
    assert notes() == []
    client.post("/auth/deconnexion")

    _admin(client)
    page = html.unescape(client.get(f"/admin/annotation/{video}").text)
    assert "Vidéo 0" in page and "La Tanière" in page and "Aucune annotation sur cette vidéo" in page
    assert "n'existe plus" in page and "<video" not in page          # pas de fichier : la frise et les temps
    assert client.get(f"/admin/media/{video}").status_code == 404
    reponse = client.post(f"/admin/annotation/{video}", data=plage, follow_redirects=False)
    assert reponse.status_code == 303 and reponse.headers["location"] == f"/admin/annotation/{video}#annotations"
    (ident, source_id, compte, debut, fin, genre, emotion, important, vendeur, note), = notes()
    assert (source_id, compte, debut, fin, genre, emotion) == (video, ids["compte"], 12.0, 28.0, "victoire", "joie")
    assert (important, vendeur, note) == (True, None, "belle fin")   # « sans avis » reste None, jamais faux
    with db.session() as s:
        assert s.get(Annotation, ident).author_id == s.query(User).filter(User.name == "Régie").one().id
    # Saisies refusées : rien n'est créé.
    for refus in ({"debut": "abc"}, {"debut": "0:30", "fin": "0:20"}, {"genre": "inconnu"}, {"emotion": "colère"},
                  {"debut": "9:59", "fin": "10:30"}, {"debut": "20:00", "fin": "21:00"}):
        assert client.post(f"/admin/annotation/{video}", data={**plage, **refus}, follow_redirects=False).status_code == 303
    assert len(notes()) == 2 and notes()[1][3:5] == (599.0, 600.0)   # la fin est ramenée à la durée de la vidéo
    client.post(f"/admin/annotation/{video}/{notes()[1][0]}/supprimer")
    # « Rien de bon ici » : ni émotion ni avis, quoi que dise le formulaire.
    client.post(f"/admin/annotation/{autre}", data={**plage, "debut": "0", "fin": "1200", "genre": AUCUN_MOMENT})
    rien = next(n for n in notes() if n[1] == autre)
    assert rien[3:9] == (0.0, 1200.0, AUCUN_MOMENT, None, None, None)

    # Modifier.
    reponse = client.post(f"/admin/annotation/{video}/{ident}", follow_redirects=False,
                          data={"debut": "1:00", "fin": "1:20,5", "genre": "rires", "emotion": "", "important": "non",
                                "vendeur": "oui", "note": ""})
    assert reponse.status_code == 303
    assert next(n for n in notes() if n[0] == ident)[3:] == (60.0, 80.5, "rires", None, False, True, "")
    page = html.unescape(client.get(f"/admin/annotation/{video}").text)
    assert "1:00 → 1:20.5" in page and 'value="1:20.5"' in page and "rires" in page

    # Cloisonnement : une annotation ne se modifie ni ne se supprime par l'adresse d'une autre vidéo.
    avant = notes()
    assert client.post(f"/admin/annotation/{autre}/{ident}", data=plage, follow_redirects=False).status_code == 404
    assert client.post(f"/admin/annotation/{autre}/{ident}/supprimer", follow_redirects=False).status_code == 404
    assert client.post(f"/admin/annotation/inconnue/{ident}/supprimer", follow_redirects=False).status_code == 404
    assert notes() == avant

    # La vérité terrain nourrit la détection : la vidéo annotée compte en entier.
    with db.session() as s:
        detection = indicateurs.detection(s, seuil=1)
        assert detection["verite"] == "annotations" and s.query(Moment).count() == 5
    # 5 moments proposés sur la vidéo ; l'annotation 60–80,5 s recouvre le moment 50–70 s ; le reste : fausses alertes.
    assert (detection["global"]["vp"], detection["global"]["fp"], detection["global"]["fn"]) == (1, 4, 0)
    assert detection["global"]["precision"]["valeur"] == 0.2 and detection["global"]["rappel"]["valeur"] == 1.0
    page = html.unescape(client.get("/admin/detection").text)
    assert "pas assez d'étiquettes (n = 5)" in page and "annotations posées par une personne" in page

    # Supprimer.
    assert client.post(f"/admin/annotation/{video}/{ident}/supprimer", follow_redirects=False).status_code == 303
    assert [n[0] for n in notes()] == [rien[0]]
    liste = html.unescape(client.get("/admin/annotation").text)
    assert "Vidéo 1" in liste and "annotée" in liste and "1 annotées sur 4" in liste


def test_temps_formats_et_markdown():
    from voilaclip.web import admin
    from voilaclip.web import admin_outils as o

    assert admin.lire_temps("12:34") == 754.0 and admin.lire_temps("1:02:03") == 3723.0
    assert admin.lire_temps(" 754,5 ") == 754.5 and admin.lire_temps("x") is None and admin.lire_temps("") is None
    assert o.temps(754.5) == "12:34.5" and o.temps(3723) == "1:02:03" and admin.lire_temps(o.temps(3723.4)) == 3723.4
    assert o.nb(None) == "non mesuré" and o.nb(1240) == "1 240" and o.pct(0.624) == "62 %"
    assert o.eur(0.0153) == "0,0153 €" and o.eur(39) == "39,00 €" and o.duree(7384) == "2 h 03"
    assert o.taux({"valeur": None, "k": 3, "n": 7, "ic95": None, "etat": "pas assez d'étiquettes"}) \
        == "pas assez d'étiquettes (n = 7)"
    assert o.taux({"valeur": 0.62, "k": 31, "n": 50, "ic95": [0.48, 0.74], "etat": "ok"}) == "62 %"
    assert o.effectif({"valeur": 0.62, "k": 31, "n": 50, "ic95": [0.48, 0.74]}) == "31 sur 50 · IC 95 % : 48–74 %"
    assert o.echelle(37) == [0.0, 10.0, 20.0, 30.0, 40.0] and o.echelle(0) == [0.0, 1.0]
    geo = o.courbe([{"nom": "a", "genre": "a", "points": [(0, 0), (1, None), (2, 10), (3, 5)]}])
    assert geo["series"][0]["segments"] == [(66.67, 0.0, 100.0, 50.0)] and len(geo["series"][0]["points"]) == 3
    assert o.courbe([{"nom": "a", "points": [(0, None)]}])["vide"] is True
    # Un texte qui commencerait par « = » n'est pas une formule dans le tableur.
    tableau = o.Tableau("t", "T", ["a", "b"], [["=1+1", o.C(0.5, "pct")], ["x", o.C(None, "n")]])
    assert tableau.csv() == "﻿a;b\r\n'=1+1;0,5\r\nx;\r\n"

    rendu = str(o.markdown("# Titre <b>\n\nUn **gras** et `du code` <script>alert(1)</script> [lien](http://x).\n\n"
                           "- [ ] à faire\n- deux\n  suite\n\n1. un\n2. deux\n\n> cité\n> - puce\n\n---\n\n"
                           "| A | B |\n| --- | --- |\n| 1 | <i>2</i> |\n", niveau=3))
    assert "<h3>Titre &lt;b&gt;</h3>" in rendu and "<strong>gras</strong>" in rendu and "<code>du code</code>" in rendu
    assert "<script" not in rendu and "&lt;script&gt;" in rendu and "<a " not in rendu   # tout est échappé, aucun lien
    assert '<li><span class="case" aria-hidden="true"></span>à faire</li><li>deux suite</li>' in rendu
    assert "<ol><li>un</li><li>deux</li></ol>" in rendu and "<blockquote><p>cité</p>\n<ul><li>puce</li></ul></blockquote>" in rendu
    assert "<hr>" in rendu and "<td>&lt;i&gt;2&lt;/i&gt;</td>" in rendu and '<th scope="col">A</th>' in rendu


def test_le_kit_de_campagnes_est_rendu_en_lecture(client):
    _admin(client)
    page = client.get("/admin/croissance").text
    texte = html.unescape(page)
    assert "À valider avant tout envoi." in texte and "Séquence de 3 e-mails" in texte
    assert "Heures regardées en live" in texte or "heures regardées en live" in texte
    assert page.count("<blockquote>") >= 5 and "<form" not in page.split('id="kit"')[1].split("</main>")[0]
    from interdits import trouves
    assert trouves(texte, "fr") == []   # aucun fournisseur ni modèle, même dans l'administration


@pytest.mark.parametrize("periode, jours", [("7", 7), ("30", 30), ("90", 90), ("tout", None)])
def test_filtre_de_periode(client, periode, jours):
    from voilaclip import db
    from voilaclip.models import Account, Source, now

    with db.session() as s:
        compte = Account(name="Ancien")
        s.add(compte)
        s.flush()
        for age in (1, 20, 60, 400):
            s.add(Source(account_id=compte.id, kind="upload", status="ready", duration=60.0 * age,
                         created_at=now() - timedelta(days=age)))
    _admin(client)
    attendu = sum(1 for age in (1, 20, 60, 400) if jours is None or age < jours)
    page = html.unescape(client.get(f"/admin/videos?periode={periode}").text)
    assert f"<b>{attendu}</b><span>vidéos importées</span>" in page
    assert f'<option value="{periode}" selected>' in page


# ---------------------------------------------------------------- temps de traitement

def test_temps_de_traitement_par_video(client, monkeypatch):
    """Une vidéo de 22 minutes traitée en 45 minutes se voit : rapport × 2,05, sur un jeu posé à la main."""
    from voilaclip import config, db, indicateurs
    from voilaclip.models import Account, Source, now
    from voilaclip.models_mesure import Usage

    t0 = now() - timedelta(days=2)
    with db.session() as s:
        compte = Account(name="Préproduction", settings={"interne": True})   # un espace interne compte ici
        s.add(compte)
        s.flush()
        lente = Source(account_id=compte.id, kind="upload", title="Vidéo de 22 minutes", status="ready",
                       duration=1320.0, created_at=t0)
        rapide = Source(account_id=compte.id, kind="twitch_vod", title="Vidéo d'une heure", status="ready",
                        duration=3600.0, created_at=t0 - timedelta(hours=5))
        muette = Source(account_id=compte.id, kind="upload", title="Vidéo sans mesure", status="ready",
                        duration=600.0, created_at=t0 - timedelta(hours=9))
        sans_duree = Source(account_id=compte.id, kind="upload", title="Sans durée", status="failed", duration=0.0,
                            created_at=t0)
        en_cours = Source(account_id=compte.id, kind="upload", title="Vidéo en cours", status="analyzing",
                          duration=1000.0, created_at=t0 - timedelta(hours=1))
        s.add_all([lente, rapide, muette, sans_duree, en_cours])
        s.flush()
        # (vidéo, tâche, secondes, fin de la tâche après l'import, échec)
        lignes = ((lente, "ingest", 120.0, 300, False), (lente, "analyze", 1500.0, 1800, False),
                  (lente, "render", 100.0, 1900, False), (lente, "render", 110.0, 2010, True),
                  (lente, "render", 150.0, 3000, False),
                  (lente, "render", 500.0, 3 * 86400, False),     # remontage trois jours après : compté, hors délai
                  (lente, "publish", 9999.0, 3100, False),        # la publication n'est pas du traitement
                  (rapide, "ingest", 60.0, 100, False), (rapide, "analyze", 300.0, 400, False),
                  (rapide, "recaler", 0.5, 420, False), (en_cours, "ingest", 50.0, 60, False))
        for src, tache, secondes, fin, echec in lignes:
            s.add(Usage(kind="calcul", quantity=secondes, unit="s", cost_eur=0.0, account_id=compte.id,
                        source_id=src.id, meta={"tache": tache, "echec": echec},
                        created_at=src.created_at + timedelta(seconds=fin)))
        s.add(Usage(kind="transcription", quantity=22.0, unit="min", cost_eur=0.1, account_id=compte.id,
                    source_id=lente.id, meta={}, created_at=t0))
        ids = {"lente": lente.id, "rapide": rapide.id, "muette": muette.id, "compte": compte.id}
    with db.session() as s:
        t = indicateurs.traitement(s)
        seule = indicateurs.traitement(s, account_id="inconnu")
    assert (t["videos"], t["mesurees"], t["non_mesurees"]) == (4, 2, 2)      # la vidéo sans durée n'y est pas
    assert [r["source_id"] for r in t["recentes"]][::3] == [ids["lente"], ids["muette"]]
    lente, en_cours, rapide, muette = t["recentes"]
    assert lente == {"source_id": ids["lente"], "account_id": ids["compte"], "espace": "Préproduction",
                     "etat": "ready", "cree_le": lente["cree_le"], "duree_s": 1320.0, "recuperation_s": 120.0,
                     "analyse_s": 1500.0, "montage_s": 860.0, "montages": 4, "echecs": 1, "total_s": 2480.0,
                     "rapport": 1.879, "delai_s": 3000.0}
    # Une étape sans ligne de calcul n'est pas mesurée : None, pas zéro.
    assert (rapide["analyse_s"], rapide["montage_s"], rapide["montages"], rapide["total_s"]) == (300.5, None, 0, 360.5)
    # Une vidéo en cours : le temps déjà passé se lit, pas de rapport (il serait trop flatteur).
    assert (en_cours["recuperation_s"], en_cours["analyse_s"], en_cours["total_s"]) == (50.0, None, 50.0)
    assert (en_cours["rapport"], en_cours["delai_s"], en_cours["etat"]) == (None, None, "analyzing")
    assert (rapide["rapport"], rapide["delai_s"]) == (0.1, 420.0)
    # Sans ligne de calcul : non mesuré, jamais zéro.
    assert {muette[k] for k in ("recuperation_s", "analyse_s", "montage_s", "total_s", "rapport", "delai_s")} == {None}
    assert t["rapport"] == {"n": 2, "moyenne": 0.99, "mediane": 0.99, "min": 0.1, "max": 1.879}
    assert t["plus_longues_que_la_video"] == 1 and t["delai"]["max"] == 3000.0
    assert t["etapes"] == {"recuperation_s": 230.0, "analyse_s": 1800.5, "montage_s": 860.0, "total_s": 2890.5}
    assert seule["videos"] == 0 and seule["rapport"]["mediane"] is None

    _admin(client)
    page = html.unescape(client.get("/admin/sante").text)
    for attendu in ("Temps de traitement", "Vidéo de 22 minutes", "22:00", "41:20", "×\u00a01,88", "50:00",
                    "4 montages", "1 tâche en échec comprise", "n = 2 vidéos prêtes et mesurées · 2 non mesurées",
                    "Préproduction · analyse",
                    "vidéos plus longues à traiter qu'à regarder", "×\u00a00,99"):
        assert attendu in page, attendu
    assert "Sans durée" not in page.split('id="traitement"')[1].split("</section>")[0]
    ligne = page.split("Vidéo sans mesure")[1].split("</tr>")[0]
    assert ligne.count("non mesuré") == 6 and ">0:00<" not in ligne
    export = list(csv.reader(io.StringIO(client.get("/admin/sante?format=csv&tableau=traitement").text.lstrip("\ufeff")),
                             delimiter=";"))
    assert export[0] == ["Vidéo", "Espace", "État", "Importée le", "Durée (s)", "Récupération (s)", "Analyse (s)",
                         "Montage (s)", "Montages", "Tâches en échec", "Traitement (s)", "Traitement ÷ durée",
                         "Délai depuis l'import (s)"]
    assert export[1][:2] == ["Vidéo de 22 minutes", "Préproduction"]
    assert export[1][4:] == ["1320,0", "120,0", "1500,0", "860,0", "4", "1", "2480,0", "1,879", "3000,0"]
    assert export[2][0] == "Vidéo en cours" and export[2][5:] == ["50,0", "", "", "0", "0", "50,0", "", ""]
    assert export[4][0] == "Vidéo sans mesure" and export[4][5:] == [""] * 8
    assert client.get("/admin/sante?periode=7&format=csv&tableau=types").status_code == 200
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=JETON))
    donnees = client.get("/api/admin/indicateurs/traitement", headers={"Authorization": f"Bearer {JETON}"}).json()
    assert donnees["rapport"]["max"] == 1.879 and donnees["recentes"][3]["total_s"] is None


# ---------------------------------------------------------------- demandes de contact

def test_demandes_de_contact_en_lecture_seule(client, monkeypatch):
    """La demande du formulaire apparaît au tableau de bord avec sa page d'origine ; un envoi de robot est
    gardé avec son motif ; l'adresse n'est sur aucun écran ; rien de saisi n'est un lien."""
    from voilaclip import config, contact, db, indicateurs
    from voilaclip.models import ContactRequest, Job, now

    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, contact_backend_url="",
                                                                admin_api_token=JETON))
    long_message = "Bonjour. " + "Je voudrais savoir comment marche la détection. " * 20 + "FIN-DU-MESSAGE"
    with db.session() as s:
        ancienne = contact.record(s, name="Aline Test", email="aline@adresse-de-test.fr", channel="twitch.tv/aline",
                                  message=long_message, lang="fr", page="https://voilaclip.test/tarifs?x=1",
                                  source="https://www.google.com/search?q=shorts", entree="/streamers-twitch",
                                  referent="https://www.google.com/", utm={"utm_source": "lettre", "utm_medium": "email"})
        ancienne.created_at = now() - timedelta(days=3)
        ancienne.forwarded, ancienne.forwarded_at = True, now() - timedelta(days=3)
        recente = contact.record(s, name="=cmd|' /C calc'!A0", email="bob@adresse-de-test.fr", channel="",
                                 message="<script>alert(1)</script> https://exemple.test/lien", lang="en",
                                 page="/en/pricing", source="")
        recente.created_at = now() - timedelta(hours=1)
        recente.forward_error = "HTTP 502"
        robot = contact.record(s, name="Robot", email="robot@adresse-de-test.fr", channel="", message="spam",
                               lang="fr", page="/contact", source="", motif=contact.MOTIF_PIEGE)
        robot.created_at = now() - timedelta(days=1)
        vieille = contact.record(s, name="Vieille demande", email="v@adresse-de-test.fr", channel="", message="hors période",
                                 lang="fr", page="/contact", source="")
        vieille.created_at = now() - timedelta(days=200)
    with db.session() as s:
        d = indicateurs.demandes(s)
        tout = indicateurs.demandes(s, debut=now() - timedelta(days=4000))
        assert s.query(Job).count() == 0                        # la lecture ne met rien en file
    assert (d["demandes"], d["ordinaires"], d["transmises"], d["en_attente"], d["robots"]) == (3, 2, 1, 1, 1)
    assert d["transmission"] is False and tout["demandes"] == 4
    assert [r["nom"] for r in d["lignes"]] == ["=cmd|' /C calc'!A0", "Robot", "Aline Test"]   # la plus récente d'abord
    assert d["par_page"] == [{"cle": "/en/pricing", "n": 1}, {"cle": "https://voilaclip.test/tarifs", "n": 1}]
    assert d["par_provenance"] == [{"cle": "direct", "n": 1}, {"cle": "lettre", "n": 1}]
    aline = d["lignes"][2]
    assert aline["page"] == "https://voilaclip.test/tarifs" and aline["entree"] == "/streamers-twitch"
    assert aline["utm"] == {"utm_source": "lettre", "utm_medium": "email"} and aline["transmise"] is True
    assert d["lignes"][1]["motif"] == "piege" and d["lignes"][1]["transmise"] is False
    assert all("email" not in r and "@" not in str(r) for r in d["lignes"])

    _admin(client)
    brut = client.get("/admin/demandes").text
    page = _propre(brut, "/admin/demandes")
    for attendu in ("Aline Test", "twitch.tv/aline", "https://voilaclip.test/tarifs", "entrée par /streamers-twitch",
                    "https://www.google.com/", "utm_medium = email · utm_source = lettre", "champ caché rempli",
                    "non\u00a0: pris pour un robot", "dernier essai\u00a0: HTTP 502", "/en/pricing", "page en EN",
                    "copie locale seulement", "n = 3 envois du formulaire", "3 affichées sur 3"):
        assert attendu in page, attendu
    assert "adresse-de-test" not in page and "@" not in page.split("<main")[1].split("</main>")[0]
    assert "<script>alert(1)</script>" not in brut and "&lt;script&gt;alert(1)&lt;/script&gt;" in brut
    corps = brut.split("<tbody>")[-1].split("</tbody>")[0]
    assert "<a " not in brut.split("Toutes les demandes")[1].split("</tbody>")[0].split("<tbody>")[1], corps[:200]
    assert "FIN-DU-MESSAGE" not in page and "…" in page          # message long : coupé à l'écran
    assert page.index("=cmd|") < page.index("Robot</td>") < page.index("Aline Test")
    assert "Vieille demande" not in page and "Vieille demande" in html.unescape(client.get("/admin/demandes?periode=tout").text)
    # Lecture seule : aucun formulaire d'écriture, aucune route d'écriture.
    assert 'method="post"' not in brut.split("<main")[1].split("</main>")[0]
    assert client.post("/admin/demandes", data={"confirmer": "1"}).status_code in (403, 404, 405)
    with db.session() as s:
        assert s.query(ContactRequest).count() == 4

    export = list(csv.reader(io.StringIO(client.get("/admin/demandes?format=csv&tableau=demandes").text.lstrip("\ufeff")),
                             delimiter=";"))
    assert export[0] == ["Reçue le", "Nom", "Chaîne", "Message", "Langue", "Page d'origine", "Page d'entrée",
                         "Provenance", "Campagne (utm)", "Pris pour un robot", "Transmise", "Transmise le",
                         "Dernier essai"]
    assert export[1][4:7] == ["en", "/en/pricing", ""] and export[1][9:11] == ["", "non"] and export[1][12] == "HTTP 502"
    assert export[2][9:11] == ["champ caché rempli", "non"]
    assert export[3][2] == "twitch.tv/aline" and export[3][6:9] == [
        "/streamers-twitch", "https://www.google.com/", "utm_medium = email · utm_source = lettre"]
    assert export[3][10] == "oui" and export[3][11] != ""
    assert export[1][1] == "'=cmd|' /C calc'!A0"                  # jamais lu comme une formule par un tableur
    assert export[3][3].endswith("FIN-DU-MESSAGE") and export[3][5] == "https://voilaclip.test/tarifs"   # en entier
    assert all("@" not in cellule for ligne in export for cellule in ligne)
    pages = list(csv.reader(io.StringIO(client.get("/admin/demandes?format=csv&tableau=pages").text.lstrip("\ufeff")),
                            delimiter=";"))
    assert pages == [["Page d'origine", "Demandes"], ["/en/pricing", "1"], ["https://voilaclip.test/tarifs", "1"]]
    # En JSON : les comptes, jamais les noms ni les messages.
    donnees = client.get("/api/admin/indicateurs/demandes", headers={"Authorization": f"Bearer {JETON}"})
    assert donnees.status_code == 200 and "lignes" not in donnees.json() and donnees.json()["robots"] == 1
    assert "Aline" not in donnees.text
    # Un utilisateur ordinaire n'y a pas accès.
    client.post("/auth/deconnexion")
    login(client, "Streamer ordinaire")
    assert client.get("/admin/demandes").status_code == 404
    assert client.get("/admin/demandes?format=csv&tableau=demandes").status_code == 404
