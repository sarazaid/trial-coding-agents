"""« Ton activité » (voilaclip/activite.py) : jour par jour au fuseau de l'espace, un live compté une fois, des
chiffres absents qui restent absents, un espace qui ne voit que les siens, et le bloc rendu en tête du tableau de bord."""
import html
from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import login

MAINTENANT = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)      # mercredi, 13:00 à Paris


def _espace(s, nom="Activité", fuseau=None, twitch_depuis=None):
    from voilaclip.models import Account, Connection
    compte = Account(name=nom, settings={"fuseau": fuseau} if fuseau else {})
    s.add(compte)
    s.flush()
    if twitch_depuis is not None:
        s.add(Connection(account_id=compte.id, provider="twitch", external_id=f"tw-{compte.id[:8]}",
                         created_at=twitch_depuis))
        s.flush()
    return compte


def _source(s, compte, **champs):
    from voilaclip.models import Source
    src = Source(account_id=compte.id, **{"kind": "upload", "status": "ready", "created_at": MAINTENANT, **champs})
    s.add(src)
    s.flush()
    return src


def _short(s, compte, src, statut, cree):
    from voilaclip.models import Moment, Short
    m = Moment(account_id=compte.id, source_id=src.id, start=0, end=10, peak=5)
    s.add(m)
    s.flush()
    sh = Short(account_id=compte.id, source_id=src.id, moment_id=m.id, status=statut, created_at=cree)
    s.add(sh)
    s.flush()
    return sh


def _pub(s, compte, sh, reseau, quand, stats, statut="published"):
    from voilaclip.models import Publication
    p = Publication(account_id=compte.id, short_id=sh.id, provider=reseau, status=statut, published_at=quand,
                    stats=stats, created_at=quand)
    s.add(p)
    s.flush()
    return p


def _live(s, compte, debut, fin):
    from voilaclip.models import LiveSession
    s.add(LiveSession(account_id=compte.id, channel_id="tw", started_at=debut, ended_at=fin))
    s.flush()


def _jour(resultat, jour):
    return next(ligne for ligne in resultat["jours"] if ligne["jour"] == jour)


def test_jour_par_jour_au_fuseau_de_l_espace(env):
    from voilaclip import activite, db

    with db.session() as s:
        paris = _espace(s, "Paris", twitch_depuis=MAINTENANT - timedelta(days=40))
        utc = _espace(s, "UTC", fuseau="UTC", twitch_depuis=MAINTENANT - timedelta(days=40))
        for compte in (paris, utc):
            # 17/11 à 23:30 UTC : le 18/11 à 00:30 à Paris, encore le 17/11 en UTC.
            _live(s, compte, datetime(2026, 11, 17, 23, 30, tzinfo=UTC), datetime(2026, 11, 18, 1, 30, tzinfo=UTC))
            src = _source(s, compte, created_at=datetime(2026, 11, 16, 23, 30, tzinfo=UTC))
            _source(s, compte, status="failed", created_at=datetime(2026, 11, 16, 10, 0, tzinfo=UTC))   # en échec
            cree = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)
            for statut in ("ready", "approved", "rejected", "published", "queued", "rendering", "failed"):
                _short(s, compte, src, statut, cree)
            sh = _short(s, compte, src, "published", cree)
            _pub(s, compte, sh, "youtube", datetime(2026, 11, 17, 23, 15, tzinfo=UTC), {})
            _pub(s, compte, sh, "tiktok", datetime(2026, 11, 17, 20, 0, tzinfo=UTC), {}, statut="failed")
        s.flush()
        a = activite.activite(s, paris.id, maintenant=MAINTENANT)
        b = activite.activite(s, utc.id, maintenant=MAINTENANT)

    assert len(a["jours"]) == 30 and a["jours"][-1]["jour"] == date(2026, 11, 18)
    assert a["jours"][0]["jour"] == date(2026, 10, 20) and a["periode"]["fuseau"] == "Europe/Paris"
    # Paris : le live, le post et la vidéo tombent le lendemain de leur jour UTC.
    assert _jour(a, date(2026, 11, 18))["heures"] == pytest.approx(2.0) and _jour(a, date(2026, 11, 18))["lives"] == 1
    assert _jour(a, date(2026, 11, 17))["heures"] == 0.0                      # suivi, sans live : zéro, et on le sait
    assert _jour(a, date(2026, 11, 17))["videos"] == 1 and _jour(a, date(2026, 11, 16))["videos"] == 0
    assert _jour(a, date(2026, 11, 18))["posts"] == 1
    # Shorts faits : prêts ou plus loin (refusé compris), jamais en file, en montage ou en échec.
    assert _jour(a, date(2026, 11, 17))["shorts"] == 5
    assert a["total"] == {"heures": pytest.approx(2.0), "lives": 1, "sans_duree": 0, "videos": 1, "shorts": 5,
                          "posts": 1}
    # UTC : les mêmes faits, un jour plus tôt.
    assert _jour(b, date(2026, 11, 17))["heures"] == pytest.approx(2.0) and _jour(b, date(2026, 11, 18))["heures"] == 0
    assert _jour(b, date(2026, 11, 16))["videos"] == 1 and _jour(b, date(2026, 11, 17))["posts"] == 1


def test_un_live_vu_en_direct_et_importe_ne_compte_qu_une_fois(env):
    from voilaclip import activite, db

    with db.session() as s:
        compte = _espace(s, twitch_depuis=MAINTENANT - timedelta(days=40))
        soir = datetime(2026, 11, 10, 19, 0, tzinfo=UTC)
        _live(s, compte, soir, soir + timedelta(hours=2))                                       # vu en direct
        _source(s, compte, kind="twitch_vod", recorded_at=soir + timedelta(seconds=30),        # sa VOD importée
                duration=7170.0)
        _source(s, compte, kind="youtube", recorded_at=soir + timedelta(minutes=5),            # sa rediffusion
                recorded_kind="live", duration=6900.0)
        # Un live coupé (cinq minutes de coupure) : un seul live, sans la coupure.
        coupe = datetime(2026, 11, 12, 19, 0, tzinfo=UTC)
        _live(s, compte, coupe, coupe + timedelta(hours=1))
        _live(s, compte, coupe + timedelta(minutes=65), coupe + timedelta(hours=2))
        # Un message de fin perdu (live ouvert depuis des jours) : la VOD donne la durée…
        perdu = datetime(2026, 11, 14, 19, 0, tzinfo=UTC)
        _live(s, compte, perdu, None)
        _source(s, compte, kind="twitch_vod", recorded_at=perdu + timedelta(seconds=40), duration=5400.0)
        # … sans VOD, le live compte sans heures.
        _live(s, compte, datetime(2026, 11, 15, 19, 0, tzinfo=UTC), None)
        # Une vidéo YouTube qui n'était pas un live ne fait pas d'heures de live.
        _source(s, compte, kind="youtube", recorded_at=datetime(2026, 11, 16, 12, 0, tzinfo=UTC),
                recorded_kind="video", duration=600.0)
        # En cours depuis 30 minutes : compté jusqu'à maintenant.
        _live(s, compte, MAINTENANT - timedelta(minutes=30), None)
        a = activite.activite(s, compte.id, maintenant=MAINTENANT)

    assert _jour(a, date(2026, 11, 10))["heures"] == pytest.approx(2.0) and _jour(a, date(2026, 11, 10))["lives"] == 1
    assert _jour(a, date(2026, 11, 12))["heures"] == pytest.approx(115 / 60) and _jour(a, date(2026, 11, 12))["lives"] == 1
    assert _jour(a, date(2026, 11, 14))["heures"] == pytest.approx(1.5)
    assert _jour(a, date(2026, 11, 14))["lives"] == 1 and _jour(a, date(2026, 11, 14))["sans_duree"] == 0
    assert _jour(a, date(2026, 11, 15))["heures"] is None                     # durée inconnue : pas de 0
    assert _jour(a, date(2026, 11, 15))["lives"] == 1 and _jour(a, date(2026, 11, 15))["sans_duree"] == 1
    assert _jour(a, date(2026, 11, 16))["heures"] == 0.0
    aujourd_hui = _jour(a, date(2026, 11, 18))
    assert aujourd_hui["heures"] == pytest.approx(0.5) and aujourd_hui["en_cours"]
    assert a["total"]["lives"] == 5 and a["total"]["sans_duree"] == 1


def test_sans_chaine_twitch_un_jour_sans_live_connu_reste_inconnu(env):
    from voilaclip import activite, db

    with db.session() as s:
        jamais = _espace(s, "Sans Twitch")
        _source(s, jamais, kind="twitch_vod", recorded_at=datetime(2026, 11, 10, 19, 0, tzinfo=UTC), duration=3600.0)
        rien = _espace(s, "Rien")
        depuis = _espace(s, "Depuis le 14", twitch_depuis=datetime(2026, 11, 14, 9, 0, tzinfo=UTC))
        a = activite.activite(s, jamais.id, maintenant=MAINTENANT)
        vide = activite.activite(s, rien.id, maintenant=MAINTENANT)
        c = activite.activite(s, depuis.id, maintenant=MAINTENANT)

    assert _jour(a, date(2026, 11, 10))["heures"] == pytest.approx(1.0)       # le live importé compte
    assert _jour(a, date(2026, 11, 11))["heures"] is None                     # pas de 0 fabriqué
    assert a["total"]["heures"] == pytest.approx(1.0) and not a["twitch_relie"]
    assert vide["total"]["heures"] is None and all(j["heures"] is None for j in vide["jours"])
    assert vide["total"]["videos"] == 0 and vide["reseaux"] == []             # ce que l'espace sait : rien, donc 0
    assert vide["non_relies"] == ["youtube", "tiktok", "instagram", "x", "facebook"]
    assert _jour(c, date(2026, 11, 13))["heures"] is None and _jour(c, date(2026, 11, 14))["heures"] == 0.0
    assert c["total"]["heures"] == 0.0


def test_par_reseau_un_reseau_sans_vues_n_invente_rien(env):
    from voilaclip import activite, db
    from voilaclip.models import Connection, StatSnapshot

    with db.session() as s:
        compte = _espace(s)
        s.add_all([Connection(account_id=compte.id, provider=p, external_id=f"{p}-1") for p in ("youtube", "tiktok")])
        src = _source(s, compte)
        sh = _short(s, compte, src, "published", MAINTENANT - timedelta(days=3))
        jour = MAINTENANT - timedelta(days=2)
        _pub(s, compte, sh, "youtube", jour, {"viewCount": "1000", "likeCount": "50", "commentCount": "10",
                                             "favoriteCount": "0", "updated": jour.isoformat()})
        _pub(s, compte, sh, "youtube", jour, {"privacy": "public"})               # pas encore relevée
        _pub(s, compte, sh, "tiktok", jour, {"via": "zernio", "views": 2000, "likes": 100, "comments": 5,
                                            "shares": 15, "updated": jour.isoformat()})
        _pub(s, compte, sh, "x", jour, {"via": "zernio", "etat": "published"})    # délié, jamais mesurée
        _pub(s, compte, sh, "instagram", MAINTENANT - timedelta(days=45), {"views": 9999})   # hors période
        for il_y_a, abonnes in ((20, 100), (10, 112), (1, 130)):
            s.add(StatSnapshot(account_id=compte.id, provider="twitch", day=(MAINTENANT - timedelta(days=il_y_a)).date(),
                               followers=abonnes))
        s.add(StatSnapshot(account_id=compte.id, provider="youtube", day=MAINTENANT.date(), followers=1500))
        s.add(StatSnapshot(account_id=compte.id, provider="tiktok", day=(MAINTENANT - timedelta(days=45)).date(),
                           followers=10))                                       # hors période
        s.flush()
        a = activite.activite(s, compte.id, maintenant=MAINTENANT)

    reseaux = {r["reseau"]: r for r in a["reseaux"]}
    assert [r["reseau"] for r in a["reseaux"]] == ["tiktok", "youtube", "x", "twitch"]   # par vues, puis l'ordre fixe
    yt, tt, x, tw = reseaux["youtube"], reseaux["tiktok"], reseaux["x"], reseaux["twitch"]
    assert (yt["publications"], yt["mesurees"], yt["vues"], yt["jaime"], yt["commentaires"]) == (2, 1, 1000, 50, 10)
    assert yt["partages"] is None and yt["taux"] == pytest.approx(0.06) and yt["abonnes"] is None   # un seul relevé
    assert (tt["vues"], tt["partages"], tt["taux"], tt["abonnes"]) == (2000, 15, pytest.approx(0.06), None)
    assert x["publications"] == 1 and x["vues"] is None and x["jaime"] is None and x["taux"] is None
    assert not x["relie"] and yt["relie"] and tw["abonnes"] == 30 and not tw["publiable"]
    assert a["non_relies"] == ["instagram", "x", "facebook"] and a["total"]["posts"] == 4


def test_un_espace_ne_voit_que_son_activite(env):
    from voilaclip import activite, db

    with db.session() as s:
        moi = _espace(s, "Moi", twitch_depuis=MAINTENANT - timedelta(days=40))
        autre = _espace(s, "Autre", twitch_depuis=MAINTENANT - timedelta(days=40))
        src = _source(s, autre, kind="twitch_vod", recorded_at=MAINTENANT - timedelta(days=2), duration=3600.0)
        _live(s, autre, MAINTENANT - timedelta(days=3), MAINTENANT - timedelta(days=3) + timedelta(hours=4))
        sh = _short(s, autre, src, "ready", MAINTENANT - timedelta(days=1))
        _pub(s, autre, sh, "youtube", MAINTENANT - timedelta(days=1), {"viewCount": "500", "updated": "x"})
        mien = activite.activite(s, moi.id, maintenant=MAINTENANT)
        sien = activite.activite(s, autre.id, maintenant=MAINTENANT)

    assert mien["total"] == {"heures": 0.0, "lives": 0, "sans_duree": 0, "videos": 0, "shorts": 0, "posts": 0}
    assert [r["reseau"] for r in mien["reseaux"]] == ["twitch"] and mien["reseaux"][0]["abonnes"] is None
    assert sien["total"]["heures"] == pytest.approx(5.0) and sien["total"]["posts"] == 1


def test_le_diagramme_et_ses_textes(env):
    from voilaclip import activite

    lignes = [{"jour": date(2026, 11, 1) + timedelta(days=i), "heures": h, "en_cours": False}
              for i, h in enumerate([None, 0.0, 2.5, 0.0, 0.25] + [0.0] * 25)]
    g = activite.graphe(lignes, "fr")
    assert not g["vide"] and len(g["colonnes"]) == 30 and g["inconnus"]
    assert [gr["texte"] for gr in g["graduations"]] == ["0 h", "1 h", "2 h", "3 h"]
    haute = g["colonnes"][2]
    assert haute["hauteur"] == pytest.approx(150 * 2.5 / 3, abs=0.1) and haute["titre"] == "03/11/2026 : 2 h 30 de live"
    assert g["colonnes"][0]["inconnu"] and "pas encore suivis" in g["colonnes"][0]["titre"]
    assert g["colonnes"][1]["hauteur"] == 0 and g["colonnes"][4]["hauteur"] >= 2          # 15 min : visible
    assert g["sommet"]["texte"] == "2 h 30" and float(g["sommet"]["x"]) == pytest.approx(2.5 * 100 / 30, abs=0.001)
    assert [d["texte"] for d in g["dates"]] == ["6 nov.", "13 nov.", "20 nov.", "27 nov."]
    assert {d["ancre"] for d in g["dates"]} == {"middle"}
    assert activite.graphe([{**ligne, "heures": h} for ligne, h in zip(lignes, [None, 0.0] * 15)], "en") == {"vide": True}
    assert activite.duree(None) == "—" and activite.duree(0.75) == "45 min" and activite.duree(12.5, "en") == "12h 30m"
    assert activite.jour_court(date(2026, 11, 9), "en") == "Nov 9" and activite.jour_court(date(2026, 11, 9), "de") == "9. Nov."


def test_le_bloc_se_rend_en_tete_du_tableau_de_bord(client):
    from voilaclip import db
    from voilaclip.models import User

    login(client, "Vide")
    page = html.unescape(client.get("/app/tableau-de-bord").text)
    assert page.index("Ton activité") < page.index("Tes résultats") < page.index("Vues par réseau")
    assert "Aucune heure de live connue sur ces 30 jours." in page and "<svg class=\"act-ch__svg\"" not in page
    assert "Ta chaîne Twitch n'est pas reliée" in page and "Pas encore reliés : YouTube, TikTok" in page
    assert "Aucun réseau relié et aucun post publié" in page and "/static/css/activite.css" in page

    with db.session() as s:
        compte = s.query(User).filter(User.name == "Vide").one().account
        _source(s, compte, kind="twitch_vod", recorded_at=datetime.now(UTC) - timedelta(days=1, hours=2),
                duration=5400.0, created_at=datetime.now(UTC))
    page = html.unescape(client.get("/app/tableau-de-bord").text)
    assert '<svg class="act-ch__svg"' in page and "1 h 30" in page and "1 live" in page
    client.post("/langue", data={"langue": "en"})
    anglais = html.unescape(client.get("/app/tableau-de-bord").text)
    assert "Your activity" in anglais and "Hours streamed per day" in anglais and "Ton activité" not in anglais


def test_la_demonstration_compte_chaque_live_une_fois(client):
    from scripts import seed_activite, seed_demo
    from voilaclip import activite, db, fuseau
    from voilaclip.models import Source

    with db.session() as s:
        rapport = seed_demo.seed(s, medias=False)
        seed_demo.seed(s, medias=False)                                          # relancé : rien en double
    with db.session() as s:
        a = activite.activite(s, rapport["compte"])
        prete = s.get(Source, seed_demo.SOURCE_PRETE)
    assert a["total"]["lives"] == len(seed_activite.SOIREES) + 1                # la vidéo prête : vue ET importée
    assert all(j["heures"] is not None for j in a["jours"])                     # Twitch relié depuis l'ouverture
    soir = next(j for j in a["jours"] if j["jour"] == fuseau.local(prete.recorded_at).date())
    assert soir["lives"] == 1 and soir["heures"] == pytest.approx((prete.duration + 40) / 3600)
    assert {r["reseau"] for r in a["reseaux"]} >= {"youtube", "tiktok", "instagram", "twitch"}
    login(client, seed_demo.NOM_DEMO)
    page = html.unescape(client.get("/app/tableau-de-bord").text)
    assert '<svg class="act-ch__svg"' in page and page.count('class="act-ch__col"') == 30
