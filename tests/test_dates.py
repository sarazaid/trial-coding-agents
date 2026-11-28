"""Le fuseau de l'espace et la date du live (voilaclip/fuseau.py, voilaclip/dates.py, voilaclip/chaines.py).

Demande du 15/11 : « On a pas la date du live ici et partout dans le saas plutot et/ou la date d'import des
vidéos ? » — et les heures s'affichaient à l'heure du serveur (UTC) : « liste lue le 15/11/2026 15:55 » à 16 h 55.
Aucun appel réseau : la lecture des listes et celle des métadonnées sont remplacées."""
import html
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from conftest import login

CHAINE = "UCo6e1fUdYC2-8mBw381DUXg"
HIVER = datetime(2026, 11, 15, 15, 55, tzinfo=UTC)       # 16:55 à Paris (UTC+1)
ETE = datetime(2026, 7, 14, 19, 30, tzinfo=UTC)          # 21:30 à Paris (UTC+2)


def _rendu(gabarit: str, fuseau: str | None = None, lang: str = "fr", **contexte) -> str:
    """Rend un bout de gabarit comme une page de l'espace dont le fuseau est `fuseau`."""
    from voilaclip.web.deps import templates
    requete = SimpleNamespace(state=SimpleNamespace(fuseau=fuseau))
    return templates.env.from_string(gabarit).render(request=requete, lang=lang, **contexte)


def _compte(client, nom="Dateur"):
    from voilaclip import db
    from voilaclip.models import User
    login(client, nom)
    with db.session() as s:
        return s.query(User).filter(User.name == nom).one().account_id


# ---------------------------------------------------------------- A. le fuseau

def test_les_dates_s_ecrivent_a_la_montre_de_l_espace_ete_comme_hiver():
    assert _rendu("{{ d | date }}", d=HIVER) == "15/11/2026 16:55"                        # défaut : Paris, heure d'hiver
    assert _rendu("{{ d | date }}", d=ETE) == "14/07/2026 21:30"                          # heure d'été
    assert _rendu("{{ d | date }}", "Europe/Paris", d=HIVER.replace(tzinfo=None)) == "15/11/2026 16:55"   # sans fuseau = UTC
    assert _rendu("{{ d | date }}", "America/Toronto", d=HIVER) == "15/11/2026 10:55"     # un espace au Québec
    assert _rendu("{{ d | date }}", "America/Toronto", d=ETE) == "14/07/2026 15:30"
    assert _rendu("{{ d | date }}", "Pacific/Noumea", d=HIVER) == "16/11/2026 02:55"      # le jour change aussi
    assert _rendu("{{ d | date }}", "Fuseau/Inconnu", d=HIVER) == "15/11/2026 16:55"      # nom inconnu : Paris, jamais d'erreur
    assert _rendu("{{ d | date }}", d=None) == "" and _rendu("{{ (d | date)[:10] }}", d=HIVER) == "15/11/2026"
    assert _rendu("{{ d | date_input }}", d=HIVER) == "2026-11-15T16:55"
    assert _rendu("{{ d | date_input }}", "America/Toronto", d=ETE) == "2026-07-14T15:30"
    # un rendu sans requête (e-mail) : le fuseau qu'on lui donne, sinon Paris — jamais celui du serveur
    from voilaclip.web.deps import templates
    assert templates.env.from_string("{{ d | date }}").render(d=HIVER) == "15/11/2026 16:55"
    assert templates.env.from_string("{{ d | date }}").render(d=HIVER, fuseau="UTC") == "15/11/2026 15:55"


def test_une_date_ecrite_dans_la_langue_de_la_page():
    assert _rendu("{{ d | jour }}", d=ETE) == "14/07/2026"
    assert _rendu("{{ d | jour_heure }}", d=ETE) == "14/07/2026 à 21:30"
    assert _rendu("{{ d | jour }}", lang="en", d=ETE) == "Jul 14, 2026"
    assert _rendu("{{ d | jour_heure }}", lang="en", d=ETE) == "Jul 14, 2026, 9:30 PM"
    assert _rendu("{{ d | jour_heure }}", "America/Toronto", "en", d=HIVER) == "Nov 15, 2026, 10:55 AM"
    assert _rendu("{{ d | jour_heure }}", "UTC", "en", d=datetime(2026, 1, 2, 0, 5, tzinfo=UTC)) == "Jan 2, 2026, 12:05 AM"
    assert _rendu("{{ d | jour_heure }}", d="2026-07-14T19:30:00+00:00") == "14/07/2026 à 21:30"   # date gardée en texte ISO
    assert _rendu("{{ d | jour }}", d=None) == "" and _rendu("{{ d | jour }}", d="pas une date") == ""
    # chaque langue de l'espace a son format (traductions du 16/11/2026 : les six langues sont écrites)
    assert _rendu("{{ d | jour }}", lang="de", d=ETE) == "14.07.2026"
    assert _rendu("{{ d | jour_heure }}", lang="de", d=ETE) == "14.07.2026, 21:30 Uhr"
    assert _rendu("{{ d | jour_heure }}", lang="es", d=ETE) == "14/07/2026, 21:30"
    assert _rendu("{{ d | jour_heure }}", lang="it", d=ETE) == "14/07/2026 alle 21:30"
    assert _rendu("{{ d | jour_heure }}", lang="pt", d=ETE) == "14/07/2026 às 21:30"


def test_une_date_saisie_est_comprise_a_la_montre_de_l_espace():
    """Avant / après : « 18:00 » saisi pour programmer une publication part à 18 h de l'espace."""
    from voilaclip import fuseau
    from voilaclip.models import Account
    from voilaclip.web import posts as ecrans
    paris, quebec = Account(settings={}), Account(settings={"fuseau": "America/Toronto"})
    assert ecrans.saisie_locale("2027-01-20T18:00", paris) == datetime(2027, 1, 20, 17, 0, tzinfo=UTC)    # hiver : UTC+1
    assert ecrans.saisie_locale("2027-07-20T18:00", paris) == datetime(2027, 7, 20, 16, 0, tzinfo=UTC)    # été : UTC+2
    assert ecrans.saisie_locale("2027-01-20T18:00", quebec) == datetime(2027, 1, 20, 23, 0, tzinfo=UTC)   # UTC−5
    assert ecrans.saisie_locale("2027-07-20T18:00", quebec) == datetime(2027, 7, 20, 22, 0, tzinfo=UTC)   # UTC−4
    assert ecrans.saisie_locale("", paris) is None
    with pytest.raises(ValueError):
        ecrans.saisie_locale("demain soir", paris)
    # aller-retour : ce que le champ affiche se relit au même instant
    for instant in (HIVER, ETE):
        for compte in (paris, quebec):
            zone = fuseau.de(compte)
            assert fuseau.saisie(fuseau.pour_saisie(instant, zone), zone) == instant
    # nuit du passage à l'heure d'été (29/03/2026) : 02:30 n'existe pas, la publication part une heure plus tard
    assert fuseau.saisie("2026-03-29T02:30", fuseau.zone("Europe/Paris")) == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    # retour à l'heure d'hiver (25/10/2026) : 02:30 existe deux fois, la première est prise
    assert fuseau.saisie("2026-10-25T02:30", fuseau.zone("Europe/Paris")) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    # l'heure à la montre du compte (calendrier, créneaux) suit le même fuseau
    assert ecrans.heure_du_compte(HIVER, quebec).strftime("%H:%M") == "10:55"
    assert ecrans.heure_du_compte(HIVER, paris).strftime("%H:%M") == "16:55"


def test_le_fuseau_se_choisit_dans_les_reglages_et_tout_le_suit(client):
    from voilaclip import db, fuseau, posts
    from voilaclip.models import Account, Source
    acc = _compte(client)
    page = html.unescape(client.get("/app/reglages").text)
    assert "Fuseau horaire" in page and 'action="/app/reglages/fuseau"' in page
    assert '<option value="Europe/Paris" selected>Paris, Bruxelles, Genève, Madrid, Berlin, Rome — il est ' in page
    assert page.count("<option value=") >= len(fuseau.CHOIX) and "Montréal, New York — il est " in page
    with db.session() as s:
        assert posts.settings_of(s.get(Account, acc))["tz"] == "Europe/Paris"
        s.add(Source(account_id=acc, kind="upload", title="Fichier du soir", status="ready", duration=600,
                     created_at=HIVER))
    assert "envoyée le 15/11/2026" in html.unescape(client.get("/app/videos").text)
    assert "Fichier du soir" in html.unescape(client.get("/app").text)

    r = client.post("/app/reglages/fuseau", data={"zone": "Pacific/Noumea"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/reglages#fuseau"
    page = html.unescape(client.get("/app/reglages").text)
    assert "Fuseau enregistré" in page and '<option value="Pacific/Noumea" selected>' in page
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.settings["fuseau"] == "Pacific/Noumea" and fuseau.nom(compte) == "Pacific/Noumea"
        assert posts.settings_of(compte)["tz"] == "Pacific/Noumea"                     # créneaux, séries, calendrier
    assert "envoyée le 16/11/2026" in html.unescape(client.get("/app/videos").text)     # 15/11 15:55 UTC = 16/11 à Nouméa
    assert "Pacific/Noumea" in html.unescape(client.get("/app/calendrier").text)

    # jamais un texte libre : un fuseau hors de la liste est refusé et rien ne change
    for refuse in ("Europe/Moscow", "n'importe quoi", ""):
        client.post("/app/reglages/fuseau", data={"zone": refuse}, follow_redirects=False)
        assert "Ce fuseau n'est pas dans la liste" in html.unescape(client.get("/app/reglages").text)
    with db.session() as s:
        assert s.get(Account, acc).settings["fuseau"] == "Pacific/Noumea"


def test_l_ancien_reglage_des_posts_reste_lu_et_la_liste_dit_l_heure():
    from voilaclip import fuseau
    from voilaclip.models import Account
    assert fuseau.nom(None) == "Europe/Paris" and fuseau.nom(Account(settings={})) == "Europe/Paris"
    ancien = Account(settings={"posts": {"tz": "Europe/London"}})
    assert fuseau.nom(ancien) == "Europe/London"
    assert fuseau.nom(Account(settings={"fuseau": "UTC", "posts": {"tz": "Europe/London"}})) == "UTC"
    assert fuseau.nom(Account(settings={"fuseau": "Nulle/Part"})) == "Europe/Paris"
    lignes = {ligne["nom"]: ligne for ligne in fuseau.choix("Europe/Paris", HIVER)}
    assert lignes["Europe/Paris"] == {"nom": "Europe/Paris", "cle": "paris", "heure": "16:55", "decalage": "UTC+1",
                                      "choisi": True}
    assert lignes["America/Toronto"]["heure"] == "10:55" and lignes["America/Toronto"]["decalage"] == "UTC−5"
    assert lignes["UTC"]["decalage"] == "UTC" and lignes["Pacific/Tahiti"]["decalage"] == "UTC−10"
    assert {ligne["nom"]: ligne for ligne in fuseau.choix("Europe/Paris", ETE)}["Europe/Paris"]["decalage"] == "UTC+2"
    # un fuseau posé hors de la liste (ancien réglage) reste proposé, coché
    hors_liste = fuseau.choix("Asia/Tokyo", HIVER)
    assert hors_liste[-1]["nom"] == "Asia/Tokyo" and hors_liste[-1]["choisi"] and hors_liste[-1]["heure"] == "00:55"


def test_la_meilleure_heure_et_le_creneau_conseille_suivent_le_fuseau(env):
    from voilaclip import db, pipeline, services, stats
    from voilaclip.models import Account, Moment, Publication, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="ete@example.com", name="Été").account_id
        src = Source(account_id=acc, kind="upload", status="ready", duration=100)
        s.add(src)
        s.flush()
        for i in range(10):
            m = Moment(account_id=acc, source_id=src.id, start=0, end=20, peak=5)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="published")
            s.add(sh)
            s.flush()
            heure = 11 if i % 2 else 20                      # UTC, en juillet : 13 h ou 22 h à Paris (+2)
            s.add(Publication(account_id=acc, short_id=sh.id, provider="youtube", status="published",
                              published_at=datetime(2026, 7, 10, heure, tzinfo=UTC),
                              stats={"viewCount": "1000" if heure == 11 else "50", "updated": "x"}))
        s.flush()
        assert stats.best_hour(s, acc, "youtube") == (13, 0)                 # avant : 12 h (décalage fixe d'une heure)
        assert stats.best_hour(s, acc, "youtube", 1) == (12, 0)              # un décalage fixe reste possible
        # le créneau conseillé : 13 h à la montre de Paris, été (11:00 UTC) comme hiver (12:00 UTC)
        assert pipeline.suggest_time("youtube", datetime(2026, 7, 14, 6, tzinfo=UTC), s=s, account_id=acc) == \
            datetime(2026, 7, 14, 11, tzinfo=UTC)
        assert pipeline.suggest_time("youtube", datetime(2026, 12, 14, 6, tzinfo=UTC), s=s, account_id=acc) == \
            datetime(2026, 12, 14, 12, tzinfo=UTC)
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "fuseau": "America/Toronto"}
        s.flush()
        assert stats.best_hour(s, acc, "youtube") == (7, 0)                  # 11:00 UTC = 7 h à Montréal l'été
    assert pipeline.suggest_time("youtube", datetime(2026, 7, 14, 6, tzinfo=UTC)) == datetime(2026, 7, 14, 17, tzinfo=UTC)


# ---------------------------------------------------------------- B. la date du live, écrite partout pareil

def _video(**champs):
    from voilaclip.models import Source
    return Source(**{"kind": "twitch_vod", "title": "Live", "created_at": HIVER, **champs})


def test_les_dates_d_une_video_la_date_du_live_d_abord():
    from voilaclip import dates
    live = datetime(2026, 9, 29, 19, 9, 42, tzinfo=UTC)                     # 21:09 à Paris
    vod = _video(recorded_at=live, recorded_kind="live")
    assert dates.de_la_video(vod) == "live du 29/09/2026 · importée le 15/11/2026"
    assert dates.de_la_video(vod, heure=True) == "live du 29/09/2026 à 21:09 · importée le 15/11/2026 à 16:55"
    assert dates.de_la_video(vod, "America/Toronto", "en") == "stream of Sep 29, 2026 · imported Nov 15, 2026"
    assert dates.du_short(vod) == "extrait du live du 29/09/2026"
    assert dates.du_short(vod, lang="en") == "from the stream of Sep 29, 2026"
    # une VOD Twitch jamais vérifiée porte déjà le début du live ; une vidéo YouTube jamais vérifiée, sa mise en ligne
    assert dates.de_la_video(_video(recorded_at=live)).startswith("live du 29/09/2026")
    assert dates.de_la_video(_video(kind="youtube", recorded_at=live)) == \
        "mise en ligne le 29/09/2026 · importée le 15/11/2026"
    assert dates.de_la_video(_video(kind="youtube", recorded_at=live, recorded_kind="live")).startswith("live du ")
    assert dates.de_la_video(_video(kind="youtube", recorded_at=live, recorded_kind="video")).startswith("mise en ligne le ")
    assert dates.du_short(_video(kind="youtube", recorded_at=live, recorded_kind="video")) == \
        "extrait de la vidéo mise en ligne le 29/09/2026"
    # pas de date de live : la date d'import seule ; un fichier envoyé : « envoyée le » ; un direct : « live du »
    assert dates.de_la_video(_video()) == "importée le 15/11/2026"
    assert dates.du_short(_video()) == "extrait de la vidéo importée le 15/11/2026"
    assert dates.de_la_video(_video(kind="upload")) == "envoyée le 15/11/2026"
    assert dates.du_short(_video(kind="upload")) == "extrait de la vidéo envoyée le 15/11/2026"
    assert dates.de_la_video(_video(kind="obs_live", recorded_at=live)) == "live du 29/09/2026"
    assert dates.de_la_video(_video(kind="obs_live")) == "live du 15/11/2026"
    assert dates.du_short(None) == ""
    # le jour est celui de l'espace : un live commencé à 23:30 UTC est du lendemain à Paris
    tard = _video(recorded_at=datetime(2026, 9, 29, 23, 30, tzinfo=UTC), recorded_kind="live")
    assert dates.de_la_video(tard).startswith("live du 30/09/2026") and \
        dates.de_la_video(tard, "UTC").startswith("live du 29/09/2026")
    # le tri : la date du live, sinon la date d'import
    assert dates.instant(vod) == live and dates.instant(_video()) == HIVER


def test_la_date_du_live_se_lit_partout_dans_l_espace(client):
    """Mes vidéos, tableau de bord, « Par live » des Statistiques (trié par date de live), page d'une vidéo,
    page d'un short, cartes de shorts."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source
    acc = _compte(client, "Partout")
    with db.session() as s:
        ancien = Source(account_id=acc, kind="twitch_vod", title="Live de septembre", status="ready", duration=4000,
                        recorded_at=datetime(2026, 9, 29, 19, 9, tzinfo=UTC), recorded_kind="live",
                        created_at=HIVER + timedelta(minutes=2))                       # importé EN DERNIER
        recent = Source(account_id=acc, kind="youtube", title="Live de novembre", status="ready", duration=4000,
                        recorded_at=datetime(2026, 11, 11, 20, 6, tzinfo=UTC), recorded_kind="live", created_at=HIVER)
        fichier = Source(account_id=acc, kind="upload", title="Fichier d'octobre", status="ready", duration=4000,
                         created_at=datetime(2026, 10, 20, 9, 0, tzinfo=UTC))
        s.add_all([ancien, recent, fichier])
        s.flush()
        m = Moment(account_id=acc, source_id=ancien.id, start=10, end=40, peak=30, labels=["laugh"], score=1.0,
                   auto_start=10, auto_end=40)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=ancien.id, moment_id=m.id, status="ready", title="Le fou rire",
                   video_path=f"comptes/{acc}/a/shorts/x.mp4", score=1.0, duration=31.0,
                   thumbs=[{"landscape": "l.jpg", "vertical": "v.jpg", "t": 30, "text": "REGARDE", "key": "A"}])
        s.add(sh)
        s.flush()
        ids = {"ancien": ancien.id, "short": sh.id}
    videos = html.unescape(client.get("/app/videos").text)
    assert "live du 29/09/2026 · importée le 15/11/2026" in videos and "live du 11/11/2026 · importée le 15/11/2026" in videos
    assert "envoyée le 20/10/2026" in videos
    assert '<p class="sc__m">extrait du live du 29/09/2026</p>' in videos              # sous la carte du short
    accueil = html.unescape(client.get("/app").text)
    assert "live du 29/09/2026 · importée le 15/11/2026" in accueil and "envoyée le 20/10/2026" in accueil
    stats = html.unescape(client.get("/app/tableau-de-bord").text)
    par_live = stats[stats.index("<h2>Par live</h2>"):]
    assert "live du 11/11/2026 · importée le 15/11/2026" in par_live
    # trié par date de LIVE, la plus récente d'abord — pas par date d'import
    assert par_live.index("Live de novembre") < par_live.index("Fichier d'octobre") < par_live.index("Live de septembre")
    page = html.unescape(client.get(f"/app/sources/{ids['ancien']}").text)
    assert "live du 29/09/2026 à 21:09 · importée le 15/11/2026 à 16:57" in page         # avec l'heure, à Paris
    assert "extrait du live du 29/09/2026" in html.unescape(client.get(f"/app/shorts/{ids['short']}").text)


def test_les_vod_twitch_d_une_chaine_reliee_portent_la_date_du_live(client, monkeypatch):
    from voilaclip import db, services
    from voilaclip.integrations import twitch
    acc = _compte(client, "Relié")
    with db.session() as s:
        services.upsert_connection(s, acc, "twitch", "tw-1", "relie", {"scope": []}, {"login": "relie"})
    monkeypatch.setattr(twitch, "configured", lambda: True)
    monkeypatch.setattr(twitch, "list_videos", lambda user_id, first=8: [
        {"id": "2926102355", "title": "Découverte du KACKY", "duration": "8m25s", "view_count": 8,
         "created_at": "2026-11-11T20:06:28Z"}])
    page = html.unescape(client.get("/app").text)
    assert "Tes dernières VOD Twitch" in page and '<span class="osd osd--tl">11/11/2026 à 21:06</span>' in page


# ---------------------------------------------------------------- D. recorded_at rempli

def test_la_date_du_live_lue_dans_les_metadonnees():
    from voilaclip import dates
    debut, mise_en_ligne = 1791918994, 1791934621        # live YouTube réel du 13/10/2026 : 19:16:34 → en ligne à 23:37:01
    assert dates.du_live({"extractor": "youtube", "live_status": "was_live", "release_timestamp": debut,
                          "timestamp": mise_en_ligne}) == (datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC), "live")
    assert dates.du_live({"extractor": "youtube", "live_status": "was_live", "release_timestamp": None,
                          "timestamp": mise_en_ligne}) == (datetime(2026, 10, 13, 23, 37, 1, tzinfo=UTC), "live")
    assert dates.du_live({"extractor": "youtube", "live_status": "not_live", "release_timestamp": None,
                          "timestamp": mise_en_ligne}) == (datetime(2026, 10, 13, 23, 37, 1, tzinfo=UTC), "video")
    assert dates.du_live({"extractor": "youtube", "timestamp": mise_en_ligne})[1] == "video"     # anciennes métadonnées
    assert dates.du_live({"extractor": "twitchvod", "timestamp": 1790708982}) == \
        (datetime(2026, 9, 29, 19, 9, 42, tzinfo=UTC), "live")
    for vide in ({}, {"extractor": "youtube", "timestamp": None}, {"extractor": "twitchvod", "timestamp": "hier"},
                 {"extractor": "youtube", "timestamp": 12}, {"extractor": "youtube", "timestamp": True}):
        assert dates.du_live(vide) == (None, "")


def test_l_import_par_lien_pose_le_debut_du_live(client, monkeypatch):
    from voilaclip import beta, db, services
    from voilaclip.models import Account, Job
    acc = _compte(client, "Importeur")
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "chaines": {"twitch": ["sukoplay"], "youtube": [CHAINE]}}

    def metadonnees(url):
        twitch = "twitch.tv" in url
        return {"extractor": "twitchvod" if twitch else "youtube", "uploader_id": "sukoplay", "channel_id": CHAINE,
                "uploader": "SuKoPlay", "title": "Titre", "duration": 600.0, "id": url[-11:],
                "timestamp": 1790708982 if twitch else 1791934621,
                "release_timestamp": None if twitch else 1791918994, "live_status": "was_live"}
    monkeypatch.setattr(beta, "video_channel", metadonnees)
    with db.session() as s:
        yt = services.import_url(s, acc, "https://www.youtube.com/watch?v=PBqqmKMHwgI")
        vod = services.import_url(s, acc, "https://www.twitch.tv/videos/2887425286")
        assert yt.recorded_at == datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC) and yt.recorded_kind == "live"   # le DÉBUT
        assert vod.recorded_at == datetime(2026, 9, 29, 19, 9, 42, tzinfo=UTC) and vod.recorded_kind == "live"
        assert s.query(Job).filter_by(kind="dates").count() == 0                # rien à rattraper
    # une vidéo qui n'était pas un live : sa mise en ligne, dite comme telle
    monkeypatch.setattr(beta, "video_channel", lambda url: {**metadonnees(url), "live_status": "not_live"})
    with db.session() as s:
        video = services.import_url(s, acc, "https://www.youtube.com/watch?v=7TLoQj9p8YE")
        assert video.recorded_at == datetime(2026, 10, 13, 23, 37, 1, tzinfo=UTC) and video.recorded_kind == "video"
    # métadonnées sans date : la vidéo entre quand même, et le rattrapage est demandé (une seule fois)
    monkeypatch.setattr(beta, "video_channel", lambda url: {**metadonnees(url), "timestamp": None,
                                                           "release_timestamp": None})
    with db.session() as s:
        for ident in ("aaaaaaaaaaa", "bbbbbbbbbbb"):
            sans = services.import_url(s, acc, f"https://www.youtube.com/watch?v={ident}")
            assert sans.recorded_at is None and sans.recorded_kind is None
        assert s.query(Job).filter_by(kind="dates").count() == 1


def test_le_rattrapage_date_les_videos_deja_importees(env, monkeypatch):
    from voilaclip import dates, db, jobs, pipeline, services
    from voilaclip.models import Job, Source
    lectures = []

    def lire(url):
        lectures.append(url)
        if "privee" in url:
            raise services.Refused("Vidéo illisible (privée, supprimée ou réservée aux abonnés).")
        if "lente" in url:
            raise TimeoutError
        return {"extractor": "youtube", "live_status": "was_live", "release_timestamp": 1791918994,
                "timestamp": 1791934621}
    monkeypatch.setattr(dates, "lire_metadonnees", lire)
    en_ligne = datetime(2026, 10, 13, 23, 37, 1, tzinfo=UTC)
    with db.session() as s:
        acc = services.login_user(s, email="rattrapage@example.com", name="R").account_id

        def source(nom, **champs):
            src = Source(**{"account_id": acc, "kind": "youtube", "title": nom, "status": "queued",
                            "original_url": f"https://www.youtube.com/watch?v={nom}", **champs})
            s.add(src)
            s.flush()
            return src.id
        ids = {
            "yt": source("yt", recorded_at=en_ligne),                                  # date de MISE EN LIGNE d'un live
            "sans": source("sans"),                                                    # aucune date
            "vod": source("vod", kind="twitch_vod", original_url="https://www.twitch.tv/videos/2887425286",
                          recorded_at=datetime(2026, 9, 29, 19, 9, 42, tzinfo=UTC)),   # déjà juste : aucune lecture
            "privee": source("privee", recorded_at=en_ligne),
            "lente": source("lente"),
            "fichier": source("fichier", kind="upload", original_url=""),              # un fichier envoyé n'est pas lu
            "fait": source("fait", recorded_at=en_ligne, recorded_kind="live"),        # déjà vérifiée : jamais relue
        }
    bilan = dates.rattraper({})
    assert bilan == {"lues": 4, "datees": 2, "sans_lecture": 1, "en_panne": 2, "reste": 0}
    assert len(lectures) == 4 and not any("twitch" in url or "fichier" in url or "fait" in url for url in lectures)
    with db.session() as s:
        etat = {nom: (s.get(Source, i).recorded_at, s.get(Source, i).recorded_kind) for nom, i in ids.items()}
        debut = datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC)
        assert etat["yt"] == (debut, "live") and etat["sans"] == (debut, "live")       # le début du live, corrigé
        assert etat["vod"] == (datetime(2026, 9, 29, 19, 9, 42, tzinfo=UTC), "live")
        assert etat["privee"] == (en_ligne, "essai:1") and etat["lente"] == (None, "essai:1")   # la date déjà là reste
        assert etat["fichier"] == (None, None) and etat["fait"] == (en_ligne, "live")
        assert s.query(Job).filter_by(kind="dates").count() == 0                       # plus rien à lire : pas de suite
    # une lecture en panne est reprise par le passage périodique, trois essais au plus, jamais par un passage de suite
    assert dates.rattraper({"suite": True})["lues"] == 0
    assert dates.rattraper({})["en_panne"] == 2 and dates.rattraper(None)["en_panne"] == 2
    with db.session() as s:
        assert s.get(Source, ids["privee"]).recorded_kind == "inconnu" and s.get(Source, ids["lente"]).recorded_kind == "inconnu"
    assert dates.rattraper({}) == {"lues": 0, "datees": 0, "sans_lecture": 0, "en_panne": 0, "reste": 0}
    assert len(lectures) == 8
    # la tâche est dans le worker, périodique, et ne lève jamais (même si tout casse)
    assert "dates" in pipeline.HANDLERS and "dates" in jobs.PERIODIC and "dates" not in jobs.LONGUES
    monkeypatch.setattr(dates, "_a_dater", lambda *a, **k: 1 / 0)
    assert dates.rattraper({})["lues"] == 0


def test_le_rattrapage_passe_par_petits_lots(env, monkeypatch):
    from voilaclip import dates, db, services
    from voilaclip.models import Job, Source
    monkeypatch.setattr(dates, "lire_metadonnees", lambda url: {"extractor": "youtube", "timestamp": 1791934621})
    monkeypatch.setattr(dates, "LOT", 5)
    with db.session() as s:
        acc = services.login_user(s, email="lots@example.com", name="L").account_id
        for i in range(12):
            s.add(Source(account_id=acc, kind="youtube", title=f"v{i}", status="queued",
                         original_url=f"https://www.youtube.com/watch?v=video{i:06d}"))
    assert dates.rattraper({}) == {"lues": 5, "datees": 5, "sans_lecture": 0, "en_panne": 0, "reste": 1}
    with db.session() as s:
        suite = s.query(Job).filter_by(kind="dates").one()                              # le passage suivant est en file
        assert suite.payload == {"suite": True} and suite.status == "queued"
        s.delete(suite)
    assert dates.rattraper({"suite": True})["lues"] == 5 and dates.rattraper({"suite": True})["lues"] == 2
    with db.session() as s:
        assert s.query(Source).filter(Source.recorded_kind == "video").count() == 12
        assert s.query(Job).filter_by(kind="dates").count() == 1                        # une seule suite, après le 2e lot
    # le budget de temps arrête un passage : le reste attend le suivant
    monkeypatch.setattr(dates, "BUDGET", -1.0)
    with db.session() as s:
        s.add(Source(account_id=acc, kind="youtube", title="tard", status="queued",
                     original_url="https://www.youtube.com/watch?v=tardtardtar"))
    assert dates.rattraper({})["lues"] == 0


# ---------------------------------------------------------------- C. les listes des chaînes

LISTES = {
    f"https://www.youtube.com/channel/{CHAINE}/streams": [
        {"id": "PBqqmKMHwgI", "titre": "Découverte du KACKY [1 / 75] jour2", "duree": 9120.0, "le": ""},
        {"id": "ePK-sMQvLl0", "titre": "Découverte du KACKY [1 / 75] jour2", "duree": 3840.0, "le": ""},
        {"id": "kNr6iwPxTZ8", "titre": "Vidéo privée depuis", "duree": 100.0, "le": ""}],
    "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time": [
        {"id": "v2926102355", "titre": "Découverte du KACKY [1 / 75] jour2", "duree": 505.0, "le": ""}],
}
DEBUTS = {"PBqqmKMHwgI": 1791918994, "ePK-sMQvLl0": 1791746194, "2926102355": 1794427588}


def _chaines(client, monkeypatch, nom="Listeur"):
    from voilaclip import chaines, dates, db
    from voilaclip.models import Account
    acc = _compte(client, nom)
    lectures = []

    def lire(url):
        lectures.append(url)
        ident = url.rsplit("/", 1)[-1].replace("watch?v=", "")
        if ident not in DEBUTS:
            raise RuntimeError("vidéo privée")
        twitch = "twitch.tv" in url
        return {"extractor": "twitchvod" if twitch else "youtube", "live_status": "was_live",
                "timestamp": DEBUTS[ident] if twitch else DEBUTS[ident] + 15000,
                "release_timestamp": None if twitch else DEBUTS[ident]}
    monkeypatch.setattr(dates, "lire_metadonnees", lire)
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: [dict(v) for v in LISTES.get(url, [])])
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "chaines": {"twitch": ["sukoplay"], "youtube": [CHAINE]}}
    return acc, lectures


def test_chaque_ligne_des_listes_porte_la_date_et_l_heure_du_live(client, monkeypatch):
    from voilaclip import chaines, db, pipeline
    from voilaclip.models import Account, Job
    acc, lectures = _chaines(client, monkeypatch)
    client.get("/app/videos")
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    assert lectures == []                                              # lire les listes ne lit AUCUNE vidéo
    with db.session() as s:
        tache = s.query(Job).filter_by(kind="chaines_dates").one()     # les dates partent en arrière-plan
        assert tache.payload == {"account_id": acc} and tache.max_attempts == 1
    # la page s'affiche tout de suite, sans les dates, et les attend sans se recharger
    page = html.unescape(client.get("/app/videos").text)
    assert "Date du live" in page and page.count("lecture…") == 4 and 'http-equiv="refresh"' not in page
    assert 'data-dates="/app/videos/dates"' in page and 'data-date-de="PBqqmKMHwgI"' in page
    assert '<script src="/static/js/dates.js?v=1"></script>' in page
    assert client.get("/app/videos/dates").json() == {"dates": {}, "en_cours": True}
    with db.session() as s:
        assert s.query(Job).filter_by(kind="chaines_dates").count() == 1          # rouvrir la page ne double rien

    pipeline.HANDLERS["chaines_dates"]({"account_id": acc})
    with db.session() as s:
        s.query(Job).filter_by(kind="chaines_dates").update({"status": "done", "dedup_key": None})
    assert sorted(lectures) == sorted([
        "https://www.youtube.com/watch?v=PBqqmKMHwgI", "https://www.youtube.com/watch?v=ePK-sMQvLl0",
        "https://www.youtube.com/watch?v=kNr6iwPxTZ8", "https://www.twitch.tv/videos/2926102355"])
    # trois vidéos de même titre : la date et l'heure les distinguent (heure de Paris)
    page = html.unescape(client.get("/app/videos").text)
    for date in ("13/10/2026 à 21:16", "11/10/2026 à 21:16", "11/11/2026 à 21:06"):
        assert f'<td class="n">{date}</td>' in page
    assert page.count("lecture…") == 1 and 'data-dates=' in page       # la vidéo illisible sera retentée une fois
    reponse = client.get("/app/videos/dates")
    assert reponse.headers["cache-control"] == "no-store"
    assert reponse.json()["dates"] == {"PBqqmKMHwgI": "13/10/2026 à 21:16", "ePK-sMQvLl0": "11/10/2026 à 21:16",
                                       "2926102355": "11/11/2026 à 21:06"}
    with db.session() as s:
        garde = s.get(Account, acc).settings[chaines.CLE]
        ligne = garde["chaines"][0]["videos"][0]
        assert ligne["le"] == "2026-10-13T19:16:34+00:00" and ligne["genre"] == "live"     # le DÉBUT du live, en UTC
        assert garde["dates"]["2926102355"] == {"le": "2026-11-11T20:06:28+00:00", "genre": "live"}
        assert garde["dates_ko"] == {"kNr6iwPxTZ8": 1}
        s.query(Job).filter_by(kind="chaines_dates").update({"status": "done", "dedup_key": None})

    # une vidéo déjà datée n'est JAMAIS relue : ni par une nouvelle tâche, ni après une relecture des chaînes
    pipeline.HANDLERS["chaines_dates"]({"account_id": acc})
    assert len(lectures) == 5 and lectures[-1].endswith("kNr6iwPxTZ8")             # seule l'illisible, une 2e et dernière fois
    with db.session() as s:
        s.query(Job).filter_by(kind="chaines_dates").update({"status": "done", "dedup_key": None})
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    pipeline.HANDLERS["chaines_dates"]({"account_id": acc})
    assert len(lectures) == 5
    page = html.unescape(client.get("/app/videos").text)
    assert "13/10/2026 à 21:16" in page and "lecture…" not in page and "data-dates=" not in page
    assert '<span title="La date de cette vidéo n\'a pas pu être lue sur ta chaîne.">—</span>' in page
    assert client.get("/app/videos/dates").json()["en_cours"] is False
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "chaines_dates", Job.status == "queued").count() == 0
    # en anglais, dans un espace au Québec
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.settings = {**compte.settings, "fuseau": "America/Toronto"}
    client.post("/langue", data={"langue": "en"}, follow_redirects=False)
    assert "Oct 13, 2026, 3:16 PM" in html.unescape(client.get("/app/videos").text)
    assert client.get("/app/videos/dates").json()["dates"]["PBqqmKMHwgI"] == "Oct 13, 2026, 3:16 PM"


def test_une_video_importee_et_datee_n_est_pas_relue_et_la_liste_date_les_importees(client, monkeypatch):
    from voilaclip import chaines, db, pipeline
    from voilaclip.models import Account, Source
    acc, lectures = _chaines(client, monkeypatch, "Importées")
    with db.session() as s:
        s.add(Source(account_id=acc, kind="youtube", title="Déjà là, datée", status="ready", external_id="PBqqmKMHwgI",
                     original_url="https://www.youtube.com/watch?v=PBqqmKMHwgI",
                     recorded_at=datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC), recorded_kind="live"))
        s.add(Source(account_id=acc, kind="twitch_vod", title="Déjà là, jamais vérifiée", status="queued",
                     external_id="v2926102355", original_url="https://www.twitch.tv/videos/2926102355"))
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    with db.session() as s:
        ligne = s.get(Account, acc).settings[chaines.CLE]["chaines"][0]["videos"][0]
        assert ligne["le"] == "2026-10-13T19:16:34+00:00" and ligne["genre"] == "live"     # reprise de la vidéo importée
    pipeline.HANDLERS["chaines_dates"]({"account_id": acc})
    assert "https://www.youtube.com/watch?v=PBqqmKMHwgI" not in lectures and len(lectures) == 3
    with db.session() as s:                                            # la date lue pour la liste sert aussi à la vidéo importée
        vod = s.query(Source).filter_by(external_id="v2926102355").one()
        assert vod.recorded_at == datetime(2026, 11, 11, 20, 6, 28, tzinfo=UTC) and vod.recorded_kind == "live"


def test_la_datation_est_bornee_et_ne_leve_jamais(client, monkeypatch):
    from voilaclip import chaines, dates, db, pipeline
    from voilaclip.models import Account
    acc, lectures = _chaines(client, monkeypatch, "Borné")
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    monkeypatch.setattr(chaines, "BUDGET_DATES", -1.0)                 # budget épuisé : rien n'est lu, rien n'est compté
    pipeline.HANDLERS["chaines_dates"]({"account_id": acc})
    with db.session() as s:
        garde = s.get(Account, acc).settings[chaines.CLE]
        assert lectures == [] and not garde.get("dates_ko") and len(chaines._sans_date(garde)) == 4
    monkeypatch.setattr(chaines, "BUDGET_DATES", 90.0)
    monkeypatch.setattr(dates, "lire_metadonnees", lambda url: 1 / 0)  # tout casse : compté, jamais levé
    pipeline.HANDLERS["chaines_dates"]({"account_id": acc})
    pipeline.HANDLERS["chaines_dates"]({"account_id": "espace-inconnu"})
    with db.session() as s:
        assert set(s.get(Account, acc).settings[chaines.CLE]["dates_ko"].values()) == {1}
    assert "chaines_dates" in pipeline.HANDLERS


def test_une_liste_vide_n_efface_pas_une_liste_connue_du_premier_coup(client, monkeypatch):
    """Mesuré le 15/11/2026 : la liste Twitch revient parfois vide sans erreur, puis entière la seconde d'après."""
    from voilaclip import chaines, db, pipeline
    from voilaclip.models import Account
    acc, _ = _chaines(client, monkeypatch, "Hoquet")
    monkeypatch.setattr(chaines, "PAUSE_VIDE", 0)
    twitch = "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time"
    appels, reponses = [], []

    def lire_liste(url, limite=30):
        if url != twitch:
            return [dict(v) for v in LISTES.get(url, [])]
        appels.append(url)
        return [dict(v) for v in LISTES[twitch]] if not reponses or reponses.pop(0) else []
    monkeypatch.setattr(chaines, "lire_liste", lire_liste)

    def listees() -> list[str]:
        pipeline.HANDLERS["chaines"]({"account_id": acc})
        with db.session() as s:
            garde = s.get(Account, acc).settings[chaines.CLE]
            return [v["id"] for c in garde["chaines"] if c["reseau"] == "twitch" for v in c["videos"]]
    assert listees() == ["2926102355"] and len(appels) == 1
    reponses[:] = [False, True]                        # vide, puis entière à la relecture immédiate
    assert listees() == ["2926102355"] and len(appels) == 3
    reponses[:] = [False, False]                       # vide deux fois : la liste précédente est gardée pour cette fois
    assert listees() == ["2926102355"] and len(appels) == 5
    reponses[:] = [False, False]                       # encore vide à la relecture suivante : la chaîne n'a plus rien
    assert listees() == [] and len(appels) == 7
    reponses[:] = [False]                              # une chaîne déjà vide n'est pas relue deux fois
    assert listees() == [] and len(appels) == 8
    assert listees() == ["2926102355"]                 # et elle revient dès que le réseau la rend


def test_la_liste_a_plat_garde_la_date_quand_le_reseau_la_donne(monkeypatch):
    """Mesuré le 15/11/2026 : ni Twitch ni YouTube ne la donnent ; si un réseau la donne un jour, elle est prise."""
    import json
    import subprocess

    from voilaclip import chaines
    sortie = {"entries": [{"id": "v2926102355", "title": "Avec date", "duration": 505, "timestamp": 1794427588},
                          {"id": "v2926111102", "title": "Sans date", "duration": 12952.0, "timestamp": None}]}
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: SimpleNamespace(
        returncode=0, stdout=json.dumps(sortie).encode(), stderr=b""))
    videos = chaines.lire_liste("https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time")
    assert videos == [{"id": "v2926102355", "titre": "Avec date", "duree": 505.0, "le": "2026-11-11T20:06:28+00:00"},
                      {"id": "v2926111102", "titre": "Sans date", "duree": 12952.0, "le": ""}]
    assert chaines._propre("twitch", videos[0])["le"] == "2026-11-11T20:06:28+00:00"
    assert chaines._propre("twitch", {**videos[1], "le": "n'importe quoi", "genre": "live"}) == {
        "id": "2926111102", "titre": "Sans date", "duree": 12952.0, "url": "https://www.twitch.tv/videos/2926111102",
        "le": "", "genre": ""}
