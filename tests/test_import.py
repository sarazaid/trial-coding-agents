"""Lot « import » (15/11/2026) : « Pk je ne peux pas tout télécharger/sélectionner ? » et « Des erreurs, on peut
enlever automatiquement les doublons à l'import on ne réimporte que les nouvelles vidéos ? ».

Aucun appel réseau : listes, métadonnées et téléchargements sont remplacés. Les listes jouées reprennent les
débuts et les durées RÉELS mesurés le 15/11 sur les deux chaînes du premier utilisateur (scripts/essai_doublons.py),
avec des identifiants fictifs."""
import html
import io
import re
import zipfile
from datetime import UTC, datetime, timedelta

from conftest import login

CHAINE = "UCo6e1fUdYC2-8mBw381DUXg"
YT_STREAMS = f"https://www.youtube.com/channel/{CHAINE}/streams"
YT_VIDEOS = f"https://www.youtube.com/channel/{CHAINE}/videos"
TWITCH = "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time"


def _le(texte: str) -> str:
    return datetime.fromisoformat(texte).replace(tzinfo=UTC).isoformat()


def _v(ident, titre, duree, debut, genre="live"):
    return {"id": ident, "titre": titre, "duree": float(duree), "le": _le(debut) if debut else "",
            "genre": genre if debut else ""}


# Débuts et durées réels (UTC) ; identifiants fictifs.
REELLES = {
    "spam_yt1": _v("aaaaaaaaa01", "Je SPAM tout les sorts que j'ai", 15025, "2026-10-13T19:16:34"),
    "spam_yt2": _v("aaaaaaaaa02", "Je SPAM tout les sorts que j'ai", 15013, "2026-10-13T19:16:50"),
    "spam_tw": _v("2899904235", "Je SPAM tout les sorts que j'ai", 15674, "2026-10-13T19:05:50"),
    "lol_yt": _v("aaaaaaaaa03", "une peu de lol", 8180, "2026-10-07T07:40:19"),
    "lol_tw": _v("2894120277", "Est ce que je suis un bon support ???", 8230, "2026-10-07T07:39:20"),
    "gow_yt": _v("aaaaaaaaa04", "GOD OF WAR 2 #2", 10656, "2026-10-01T07:38:50"),
    "gow_tw": _v("2888755270", "GOD OF WAR 2 #2", 10782, "2026-10-01T07:36:54"),
    # deux VOD Twitch QUI SE SUIVENT (coupure) : jamais des doublons
    "coupe_1": _v("2893254872", "GOD OF WAR 2 #4", 639, "2026-10-06T07:15:45"),
    "coupe_2": _v("2893258173", "GOD OF WAR 2 #4", 144, "2026-10-06T07:26:40"),
    # 2017 : 59 s et 10 min 34 s à 5 min 36 s d'écart — la première règle les confondait
    "h17_1": _v("aaaaaaaaa05", "live événements Halloween pokemon go", 59, "2017-10-20T20:09:48"),
    "h17_2": _v("aaaaaaaaa06", "événements Halloween Pokemon Go + 3eme génération spectre", 634, "2017-10-20T20:15:24"),
    # même titre, même durée à 1 %, deux soirs différents : jamais confondus
    "soir_1": _v("aaaaaaaaa07", "Découverte du KACKY [1 / 75]", 9120, "2026-11-10T19:41:24"),
    "soir_2": _v("aaaaaaaaa08", "Découverte du KACKY [1 / 75]", 9150, "2026-11-11T19:41:24"),
}


def test_meme_live_par_la_date_sur_des_listes_reelles():
    from voilaclip import doublons
    r = REELLES
    assert doublons.meme_live(r["spam_yt1"], r["spam_yt2"])                     # deux rediffusions YouTube
    assert doublons.meme_live(r["spam_yt1"], r["spam_tw"])                      # YouTube a commencé 10 min 44 s plus tard
    assert doublons.meme_live(r["lol_yt"], r["lol_tw"])                         # titres différents, même live
    assert doublons.meme_live(r["gow_yt"], r["gow_tw"])
    assert not doublons.meme_live(r["coupe_1"], r["coupe_2"])                   # deux morceaux qui se suivent
    assert not doublons.meme_live(r["h17_1"], r["h17_2"])
    assert not doublons.meme_live(r["soir_1"], r["soir_2"])                     # même titre, autre jour
    groupes = [g for g in doublons.groupes(list(r.values())) if len(g) > 1]
    assert [[v["id"] for v in g] for g in groupes] == [
        ["aaaaaaaaa01", "aaaaaaaaa02", "2899904235"], ["aaaaaaaaa03", "2894120277"], ["aaaaaaaaa04", "2888755270"]]
    # sans date : l'ancienne règle (même titre, durées à 1 % près) ; une durée inconnue n'est jamais un doublon
    sans = [{**v, "le": "", "genre": ""} for v in (r["soir_1"], r["soir_2"])]
    assert doublons.meme_live(*sans)
    assert not doublons.meme_live({**sans[0], "duree": 0}, {**sans[1], "duree": 0})
    # une vidéo mise en ligne (pas un live) ne se compare pas par sa date
    assert not doublons.meme_live({**r["lol_yt"], "genre": "video"}, r["lol_tw"])


def _espace(client, monkeypatch, nom, listes):
    from voilaclip import chaines, db
    from voilaclip.models import Account, User
    login(client, nom)
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: [dict(v) for v in listes.get(url, [])])
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "heures_illimitees": True,
                           "chaines": {"twitch": ["sukoplay"], "youtube": [CHAINE, "sukoplayy"]}}
    return acc


def _lister(client, acc):
    from voilaclip import pipeline
    client.get("/app/videos")
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    return html.unescape(client.get("/app/videos").text)


def _source(s, acc, ident, kind="youtube", **champs):
    from voilaclip.models import Source
    src = Source(account_id=acc, kind=kind, title=champs.pop("title", ident), status=champs.pop("status", "ready"),
                 external_id=ident, original_url=f"https://www.youtube.com/watch?v={ident}", **champs)
    s.add(src)
    s.flush()
    return src


LISTES = {YT_STREAMS: [REELLES["spam_yt1"], REELLES["spam_yt2"], REELLES["lol_yt"], REELLES["soir_2"]],
          YT_VIDEOS: [_v("bbbbbbbbbb1", "Best of de la semaine", 612, "2026-11-01T12:00:00", "video")],
          TWITCH: [{**REELLES["spam_tw"], "id": "v2899904235"}, {**REELLES["lol_tw"], "id": "v2894120277"},
                   {**REELLES["soir_1"], "id": "v2925154367"}]}


def test_la_liste_se_comprend_d_un_coup_d_oeil(client, monkeypatch):
    from voilaclip import db
    from voilaclip.models import Moment, Short
    acc = _espace(client, monkeypatch, "Coup d'œil", LISTES)
    page = _lister(client, acc)
    # 8 lignes. D'un live présent sur les deux réseaux, la VOD Twitch est la « nouvelle » (analyse bien plus rapide,
    # chapitres de jeux, chat) : 5 nouvelles (spam_tw, lol_tw, soir_1, soir_2, best of), 3 doublons (spam_yt1,
    # spam_yt2, lol_yt)
    assert "<b>0</b> déjà importée" in page and "<b>5</b> nouvelles" in page and "<b>3</b> doublons d'un même live" in page
    assert "Importer les 5 nouvelles vidéos" in page and "Tout est déjà importé" not in page
    assert page.count('name="tout_chaine"') == 3                    # toute la liste, puis chaque chaîne
    assert 'value="*" data-tout="*"' in page
    assert "Tout sélectionner sur cette chaîne (2 nouvelles vidéos)" in page          # YouTube : soir_2, best of
    assert "Tout sélectionner sur cette chaîne (3 nouvelles vidéos)" in page          # Twitch : les trois VOD
    assert page.count("data-coche=") == 5                            # « Tout sélectionner » ne coche que les nouvelles
    assert "Même live que « Je SPAM tout les sorts que j'ai » : laissé de côté" in page
    assert "Même live que « Est ce que je suis un bon support ??? »" in page    # YouTube, autre titre : reconnu par la date
    # les nouvelles en haut, par date de live (la plus récente d'abord), puis les doublons
    youtube = page[page.index("<b>YouTube</b>"):page.index("<b>Twitch</b>")]
    ordre = [m for m in re.findall(r'value="([\w-]{10,11})" id="v-', youtube)]
    assert ordre[:2] == ["aaaaaaaaa08", "bbbbbbbbbb1"] and sorted(ordre[2:]) == ["aaaaaaaaa01", "aaaaaaaaa02", "aaaaaaaaa03"]
    assert ordre[-1] == "aaaaaaaaa03"                                # le doublon du live le plus ancien en dernier
    twitch = page[page.index("<b>Twitch</b>"):]
    assert re.findall(r'value="(\d{10})" id="v-', twitch)[:3] == ["2925154367", "2899904235", "2894120277"]
    # deux vidéos importées : discrètes, avec leur état et leurs shorts
    with db.session() as s:
        prete = _source(s, acc, "aaaaaaaaa01", title="Je SPAM tout les sorts que j'ai", duration=15025,
                        recorded_at=datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC), recorded_kind="live")
        # en échec APRÈS sa récupération (le quota se vérifie une fois le fichier là) : elle tient sa place ; une
        # VOD en échec SANS fichier (expirée) ne la tient pas (tests/test_relecture_16_11.py)
        _source(s, acc, "2894120277", kind="twitch_vod", status="failed", error="Quota de la formule Essai atteint",
                duration=8230, recorded_at=datetime(2026, 10, 7, 7, 39, 20, tzinfo=UTC), recorded_kind="live",
                file_path=f"comptes/{acc}/vod/source.mp4")
        for i in range(17):
            m = Moment(account_id=acc, source_id=prete.id, start=i * 60, end=i * 60 + 30, peak=i * 60 + 10,
                       labels=[], score=1.0, auto_start=0, auto_end=30)
            s.add(m)
            s.flush()
            s.add(Short(account_id=acc, source_id=prete.id, moment_id=m.id, status="ready", title=f"S{i}"))
    page = html.unescape(client.get("/app/videos").text)
    # la VOD Twitch importée (même en échec) fait de sa rediffusion YouTube un doublon
    assert "<b>2</b> déjà importées" in page and "<b>3</b> nouvelles" in page and "<b>3</b> doublons" in page
    assert "Même live que « 2894120277 »" in page                        # le titre de la vidéo de l'espace
    assert "prête</span> · 17 shorts" in page and "en échec</span>" in page
    assert page.count('class="imp-l imp-l--importee"') == 2 and "vidéo déjà importée" in page
    # tout importé : bouton éteint, la page le dit
    with db.session() as s:
        for ident in ("aaaaaaaaa03", "aaaaaaaaa08", "bbbbbbbbbb1", "2925154367"):
            _source(s, acc, ident, status="queued")
    page = html.unescape(client.get("/app/videos").text)
    assert "Tout est déjà importé" in page and "<b>0</b> nouvelle" in page
    assert re.search(r'<button class="btn btn--pri" type="submit" name="action" value="nouvelles" disabled>Aucune '
                     r'nouvelle vidéo</button>', page)
    assert "en attente</span>" in page


def test_importer_les_nouvelles_ne_cree_jamais_un_doublon(client, monkeypatch):
    from voilaclip import beta, db, pipeline
    from voilaclip.models import Job, Source
    acc = _espace(client, monkeypatch, "Nouvelles", LISTES)
    _lister(client, acc)
    r = client.post("/app/videos/importer", data={"action": "nouvelles"}, follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        demande = s.query(Job).filter_by(kind="chaines_import").one()
        # les trois VOD Twitch, et de YouTube seulement ce qui n'existe pas sur Twitch
        assert sorted(v["id"] for v in demande.payload["videos"]) == sorted(
            ["2899904235", "2894120277", "2925154367", "aaaaaaaaa08", "bbbbbbbbbb1"])
        assert {v["mode"] for v in demande.payload["videos"]} == {"lot"}
    assert "3 doublons du même live sont laissés de côté" in html.unescape(client.get("/app/videos").text)
    toutes = {**{v["id"]: v for liste in LISTES.values() for v in liste},
              **{v["id"].lstrip("v"): v for v in LISTES[TWITCH]}}

    def metadonnees(url, timeout=None):
        ident = url.rsplit("/", 1)[-1].replace("watch?v=", "")
        v = toutes[ident]
        debut = datetime.fromisoformat(v["le"]).timestamp() if v["le"] else None
        twitch = "twitch.tv" in url
        return {"extractor": "twitch:vod" if twitch else "youtube", "uploader_id": "sukoplay",
                "channel_id": "" if twitch else CHAINE, "uploader": "SuKoPlay", "title": v["titre"],
                "duration": v["duree"], "id": ident, "timestamp": debut,
                "release_timestamp": debut, "live_status": "was_live" if v["genre"] == "live" else "not_live"}
    monkeypatch.setattr(beta, "video_channel", metadonnees)
    pipeline.HANDLERS["chaines_import"](demande.payload)
    with db.session() as s:
        sources = s.query(Source).filter_by(account_id=acc).all()
        assert sorted(src.external_id.lstrip("v") for src in sources) == sorted(
            ["2899904235", "2894120277", "2925154367", "aaaaaaaaa08", "bbbbbbbbbb1"])
        assert {src.import_mode for src in sources} == {"lot"} and all(src.status == "queued" for src in sources)
        s.query(Job).filter_by(kind="chaines_import").update({"status": "done", "dedup_key": None})
    page = html.unescape(client.get("/app/videos").text)
    assert "Tout est déjà importé" in page and "<b>5</b> déjà importées" in page
    # relancé : rien de nouveau, rien ne part
    client.post("/app/videos/importer", data={"action": "nouvelles"}, follow_redirects=False)
    with db.session() as s:
        assert s.query(Job).filter_by(kind="chaines_import", status="queued").count() == 0


def test_une_date_lue_entre_temps_evite_le_doublon_a_l_import(client, monkeypatch):
    """Sans date à la demande, les deux rediffusions semblent différentes (titres différents) ; la date lue
    entre-temps les rapproche : la seconde n'est pas créée, et elle n'apparaît dans aucun refus."""
    from voilaclip import beta, chaines, db, pipeline
    from voilaclip.models import Account, Job, Source
    sans_date = {YT_STREAMS: [{**REELLES["lol_yt"], "le": "", "genre": ""}],
                 TWITCH: [{**REELLES["lol_tw"], "id": "v2894120277", "le": "", "genre": ""}]}
    acc = _espace(client, monkeypatch, "Entre-temps", sans_date)
    page = _lister(client, acc)
    assert "<b>2</b> nouvelles" in page
    client.post("/app/videos/importer", data={"action": "nouvelles"}, follow_redirects=False)
    with db.session() as s:            # la tâche des dates a lu les deux débuts
        chaines._ecrire(s, s.get(Account, acc), lambda g: g.update(dates={
            "aaaaaaaaa03": {"le": REELLES["lol_yt"]["le"], "genre": "live"},
            "2894120277": {"le": REELLES["lol_tw"]["le"], "genre": "live"}}))
        demande = s.query(Job).filter_by(kind="chaines_import").one()
    def metadonnees(url, timeout=None):
        if "twitch.tv" in url:
            debut = datetime.fromisoformat(REELLES["lol_tw"]["le"]).timestamp()
            return {"extractor": "twitch:vod", "uploader_id": "sukoplay", "channel_id": "", "uploader": "SuKoPlay",
                    "title": "Est ce que je suis un bon support ???", "duration": 8230.0, "id": "v2894120277",
                    "timestamp": debut, "release_timestamp": debut, "live_status": "was_live"}
        return {"extractor": "youtube", "uploader_id": "sukoplayy", "channel_id": CHAINE, "uploader": "SuKoPlay",
                "title": "une peu de lol", "duration": 8180.0, "id": "aaaaaaaaa03",
                "release_timestamp": datetime.fromisoformat(REELLES["lol_yt"]["le"]).timestamp(), "live_status": "was_live"}
    monkeypatch.setattr(beta, "video_channel", metadonnees)
    assert [v["id"] for v in demande.payload["videos"]] == ["aaaaaaaaa03", "2894120277"]     # demandées dans cet ordre
    pipeline.HANDLERS["chaines_import"](demande.payload)
    with db.session() as s:            # la VOD Twitch a pris la place de la rediffusion YouTube, créée juste avant
        assert [src.external_id.lstrip("v") for src in s.query(Source).filter_by(account_id=acc)] == ["2894120277"]
    page = html.unescape(client.get("/app/videos").text)
    assert "Import terminé : 1 vidéo sur 2 ajoutée" in page and "1 doublon d'un même live n'a pas été créé" in page
    assert "refusée" not in page


def test_un_doublon_coche_expres_est_importe_et_jamais_ecarte(client, monkeypatch):
    from voilaclip import beta, db, doublons, pipeline
    from voilaclip.models import Job, Source
    acc = _espace(client, monkeypatch, "Exprès", LISTES)
    _lister(client, acc)
    with db.session() as s:
        _source(s, acc, "aaaaaaaaa01", title="Je SPAM tout les sorts que j'ai", duration=15025,
                recorded_at=datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC), recorded_kind="live")
    client.post("/app/videos/importer", data={"action": "selection", "videos": ["aaaaaaaaa02"]}, follow_redirects=False)
    with db.session() as s:
        demande = s.query(Job).filter_by(kind="chaines_import").one()
        assert [(v["id"], v["mode"]) for v in demande.payload["videos"]] == [("aaaaaaaaa02", "choix")]
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=None: {
        "extractor": "youtube", "uploader_id": "sukoplayy", "channel_id": CHAINE, "uploader": "SuKoPlay",
        "title": "Je SPAM tout les sorts que j'ai", "duration": 15013.0, "id": "aaaaaaaaa02",
        "release_timestamp": datetime.fromisoformat(REELLES["spam_yt2"]["le"]).timestamp(), "live_status": "was_live"})
    pipeline.HANDLERS["chaines_import"](demande.payload)
    with db.session() as s:
        jumelle = s.query(Source).filter_by(account_id=acc, external_id="aaaaaaaaa02").one()
        assert jumelle.import_mode == "choix"
        ident = jumelle.id
    assert doublons.ecarter(ident) == ""                         # c'est le choix du streamer : l'entrée le respecte
    with db.session() as s:
        s.get(Source, ident).import_mode = "lot"
    assert doublons.ecarter(ident) == "Je SPAM tout les sorts que j'ai"
    with db.session() as s:
        assert s.get(Source, ident) is None


def test_sans_javascript_tout_selectionner_une_chaine(client, monkeypatch):
    from voilaclip import db
    from voilaclip.models import Job
    acc = _espace(client, monkeypatch, "Sans script", LISTES)
    _lister(client, acc)
    client.post("/app/videos/importer", data={"action": "selection", "tout_chaine": "twitch", "videos": ["aaaaaaaaa02"]},
                follow_redirects=False)
    with db.session() as s:
        videos = s.query(Job).filter_by(kind="chaines_import").one().payload["videos"]
    # « Tout sélectionner » sur Twitch : ses trois VOD sont des nouvelles (les rediffusions YouTube sont les doublons)
    assert [(v["id"], v["mode"]) for v in videos] == [
        ("2899904235", "lot"), ("2894120277", "lot"), ("2925154367", "lot"), ("aaaaaaaaa02", "choix")]


def test_les_anciennes_lignes_en_echec_du_meme_live_sont_retirees(env):
    from voilaclip import db, models_import, storage
    from voilaclip.models import Account, Source
    with db.session() as s:
        compte = Account(name="Anciennes")
        s.add(compte)
        s.flush()
        ancienne = _source(s, compte.id, "aaaaaaaaa02", status="failed",
                           error="même live que « Je SPAM tout les sorts que j'ai », déjà dans ton espace : laissé de côté")
        quota = _source(s, compte.id, "aaaaaaaaa09", status="failed", error="Quota de la formule Essai atteint")
        ids = (compte.id, ancienne.id, quota.id)
    dossier = storage.source_dir(ids[0], ids[1])
    (dossier / "w").mkdir(exist_ok=True)
    with db.session() as s:
        assert models_import.retirer_les_doublons_en_echec(s) == 1
    with db.session() as s:
        assert s.get(Source, ids[1]) is None and s.get(Source, ids[2]).status == "failed"   # le quota reste, à relancer
        assert models_import.retirer_les_doublons_en_echec(s) == 0                          # une fois
    assert not dossier.exists()


def test_une_video_youtube_reprend_les_chapitres_de_sa_vod_twitch(client, monkeypatch):
    from voilaclip import beta, db, doublons
    from voilaclip.models import Source
    acc = _espace(client, monkeypatch, "Chapitres", {TWITCH: [{**REELLES["gow_tw"], "id": "v2888755270"}]})
    _lister(client, acc)
    with db.session() as s:
        yt = _source(s, acc, "aaaaaaaaa04", duration=10656, recorded_kind="live",
                     recorded_at=datetime(2026, 10, 1, 7, 38, 50, tzinfo=UTC))
        ident = yt.id
    lues = []

    def metadonnees(url, timeout=None):
        lues.append(url)
        return {"extractor": "twitch:vod", "duration": 10782.0, "chapters": [
            {"start_time": 0, "end_time": 3600, "title": "Just Chatting"},
            {"start_time": 3600, "end_time": 10782, "title": "God of War II"}]}
    monkeypatch.setattr(beta, "video_channel", metadonnees)
    assert doublons.reprendre_chapitres(ident) is True
    assert lues == ["https://www.twitch.tv/videos/2888755270"]                 # UNE lecture, rien de téléchargé
    with db.session() as s:
        chapitres = s.get(Source, ident).chapters
    # Twitch a commencé 116 s plus tôt : les chapitres sont décalés d'autant, bornés à la vidéo YouTube
    assert chapitres == [{"debut": 0.0, "fin": 3484.0, "nom": "Just Chatting"},
                         {"debut": 3484.0, "fin": 10656.0, "nom": "God of War II"}]
    assert doublons.reprendre_chapitres(ident) is False and len(lues) == 1     # jamais relue
    # une VOD Twitch DÉJÀ importée sert sans aucune lecture
    with db.session() as s:
        _source(s, acc, "2888755270", kind="twitch_vod", duration=10782, recorded_kind="live",
                recorded_at=datetime(2026, 10, 1, 7, 36, 54, tzinfo=UTC),
                chapters=[{"debut": 0.0, "fin": 10782.0, "nom": "God of War II"}])
        autre = _source(s, acc, "aaaaaaaaa10", duration=10656, recorded_kind="live",
                        recorded_at=datetime(2026, 10, 1, 7, 38, 50, tzinfo=UTC))
        assert doublons.chapitres_des_jumelles(s, acc) == 1
        assert autre.chapters == [{"debut": 0.0, "fin": 10656.0, "nom": "God of War II"}]
    assert len(lues) == 1


def test_mes_videos_par_onglet_triees_par_date_de_live_et_paginees(client):
    from voilaclip import db
    from voilaclip.models import Source, User
    login(client, "Vidéothèque")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Vidéothèque").one().account_id
        base = datetime(2026, 9, 1, 20, 0, tzinfo=UTC)
        for i in range(52):
            s.add(Source(account_id=acc, kind="youtube", title=f"Live {i:02d}", status="ready", duration=3600,
                         recorded_at=base + timedelta(days=i), recorded_kind="live"))
        s.add(Source(account_id=acc, kind="youtube", title="Live en cours", status="analyzing", duration=3600,
                     recorded_at=base - timedelta(days=30), recorded_kind="live"))
        echec = Source(account_id=acc, kind="youtube", title="Live en échec", status="failed", duration=3600,
                       error="Quota de la formule Essai atteint (5.0 h sur 5 h ce mois-ci).", game="generic",
                       original_url="https://www.youtube.com/watch?v=aaaaaaaaa11", external_id="aaaaaaaaa11",
                       recorded_at=base - timedelta(days=40), recorded_kind="live")
        s.add(echec)
        s.flush()
        echec_id = echec.id
    page = html.unescape(client.get("/app/videos").text)
    for libelle, n in (("Toutes", 54), ("En cours", 1), ("Prêtes", 52), ("En échec", 1)):
        assert re.search(rf'{libelle}<span class="num">{n}</span>', page), libelle
    titres = re.findall(r'<a href="/app/sources/[0-9a-f]+">(Live [^<]+)</a>', page)
    assert titres[:3] == ["Live 51", "Live 50", "Live 49"] and len(titres) == 50     # le plus récent live d'abord
    deuxieme = html.unescape(client.get("/app/videos?vpage=2").text)
    assert re.findall(r'<a href="/app/sources/[0-9a-f]+">(Live [^<]+)</a>', deuxieme) == [
        "Live 01", "Live 00", "Live en cours", "Live en échec"]
    assert "Vidéos précédentes" in deuxieme and "Vidéos suivantes" not in deuxieme
    en_echec = html.unescape(client.get("/app/videos?videos=echec").text)
    assert "Quota de la formule Essai atteint" in en_echec                            # le motif reste lisible
    assert f'action="/app/sources/{echec_id}/analyser"' in en_echec and f'action="/app/sources/{echec_id}/retirer"' in en_echec
    assert re.findall(r'<a href="/app/sources/[0-9a-f]+">(Live [^<]+)</a>', en_echec) == ["Live en échec"]
    # « Relancer » depuis la ligne : l'entrée est remise en file, on revient à la liste
    r = client.post(f"/app/sources/{echec_id}/analyser", data={"game": "generic", "shorts_wanted": 0, "retour": "videos"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/videos#videos"
    with db.session() as s:
        assert s.get(Source, echec_id).status == "queued"
    assert client.get("/app/videos?videos=inconnu&vpage=abc").status_code == 200


def test_retirer_une_video_en_echec(client):
    from voilaclip import db, storage
    from voilaclip.models import Moment, Short, Source, User
    login(client, "Retrait")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Retrait").one().account_id
        echec = Source(account_id=acc, kind="upload", title="Fichier sans image", status="failed",
                       error="aucune piste vidéo dans ce fichier")
        gardee = Source(account_id=acc, kind="youtube", title="Avec un short validé", status="failed")
        s.add_all([echec, gardee])
        s.flush()
        m = Moment(account_id=acc, source_id=gardee.id, start=0, end=30, peak=10, labels=[], score=1.0,
                   auto_start=0, auto_end=30)
        s.add(m)
        s.flush()
        s.add(Short(account_id=acc, source_id=gardee.id, moment_id=m.id, status="approved", title="Gardé"))
        ids = (echec.id, gardee.id)
    fichier = storage.source_dir(acc, ids[0]) / "source.mkv"
    fichier.write_bytes(b"x")
    # sans la case de confirmation : rien
    client.post(f"/app/sources/{ids[0]}/retirer", data={}, follow_redirects=False)
    assert "Coche la case pour confirmer" in html.unescape(client.get("/app/videos").text)
    r = client.post(f"/app/sources/{ids[0]}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        assert s.get(Source, ids[0]) is None
    assert not fichier.exists() and not fichier.parent.exists()
    assert "Vidéo retirée, avec ses fichiers." in html.unescape(client.get("/app/videos").text)
    client.post(f"/app/sources/{ids[1]}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    assert "elle est gardée" in html.unescape(client.get("/app/videos").text)
    with db.session() as s:
        assert s.get(Source, ids[1]) is not None
    # la vidéo d'un autre espace : jamais
    client.post("/auth/deconnexion")
    login(client, "Intrus")
    client.post(f"/app/sources/{ids[1]}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    with db.session() as s:
        assert s.get(Source, ids[1]) is not None


# ---------------------------------------------------------------- import automatique

def _meta_de(listes):
    toutes = {v["id"].lstrip("v"): v for liste in listes.values() for v in liste}

    def lire(url):
        ident = url.rsplit("/", 1)[-1].replace("watch?v=", "")
        v = toutes[ident]
        debut = datetime.fromisoformat(v["le"]).timestamp() if v["le"] else None
        twitch = "twitch.tv" in url
        meta = {"extractor": "twitch:vod" if twitch else "youtube", "uploader_id": "sukoplay",
                "channel_id": "" if twitch else CHAINE, "uploader": "SuKoPlay", "title": v["titre"],
                "duration": v["duree"], "id": ident, "timestamp": debut, "release_timestamp": debut,
                "live_status": v.get("live_status") or ("was_live" if v["genre"] == "live" else "not_live")}
        return meta
    return lire


def test_import_automatique_des_nouveaux_lives(client, monkeypatch):
    from voilaclip import beta, dates, db, import_auto, jobs, pipeline
    from voilaclip.models import Account, Source, now
    assert jobs.PERIODIC["chaines_auto"][0] == timedelta(minutes=30)
    listes = {YT_STREAMS: [REELLES["soir_2"]], TWITCH: [{**REELLES["soir_1"], "id": "v2925154367"}]}
    monkeypatch.setattr(import_auto, "MAX_LECTURES", 10)
    acc = _espace(client, monkeypatch, "Automatique", listes)
    page = _lister(client, acc)
    assert "Importer automatiquement mes nouveaux lives" in page and 'name="actif" value="1">' in page   # éteint
    assert import_auto.tache({}) == {"espaces": 0, "importees": 0, "doublons": 0, "chapitres": 0}
    r = client.post("/app/videos/auto", data={"actif": "1"}, follow_redirects=False)
    assert r.headers["location"] == "/app/videos#auto"
    page = html.unescape(client.get("/app/videos").text)
    assert "Import automatique allumé" in page and 'value="1" checked>' in page
    with db.session() as s:
        garde = s.get(Account, acc).settings["import_auto"]
        assert sorted(garde["connues"]) == ["2925154367", "aaaaaaaaa08"]           # déjà listées : jamais importées
        depuis = datetime.fromisoformat(garde["depuis"])
    # après l'activation : un nouveau live sur YouTube ET sa VOD Twitch (le même live), un live en cours, une
    # vidéo mise en ligne, et un live plus ancien que l'activation qui apparaît tard dans la liste
    debut = depuis + timedelta(hours=1)
    nouveau_yt = _v("ccccccccc01", "Nouveau live", 7200, debut.replace(tzinfo=None).isoformat(timespec="seconds"))
    nouveau_tw = {**_v("2930000001", "Nouveau live (Twitch)", 7260,
                       (debut - timedelta(seconds=60)).replace(tzinfo=None).isoformat(timespec="seconds")),
                  "id": "v2930000001"}
    en_cours = {**_v("ccccccccc02", "En direct", 600, (debut + timedelta(hours=3)).replace(tzinfo=None)
                     .isoformat(timespec="seconds")), "live_status": "is_live"}
    envoi = _v("ccccccccc03", "Best of", 600, debut.replace(tzinfo=None).isoformat(timespec="seconds"), "video")
    ancien = _v("ccccccccc04", "Vieux live", 3600, "2026-09-01T20:00:00")
    listes[YT_STREAMS][:0] = [en_cours, nouveau_yt, ancien]
    listes[YT_VIDEOS] = [envoi]
    listes[TWITCH][:0] = [nouveau_tw]
    monkeypatch.setattr(dates, "lire_metadonnees", _meta_de(listes))
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=None: _meta_de(listes)(url))
    with db.session() as s:              # dernier passage il y a plus de 25 minutes
        compte = s.get(Account, acc)
        compte.settings = {**compte.settings, "import_auto": {**compte.settings["import_auto"],
                                                               "dernier": (now() - timedelta(hours=1)).isoformat()}}
    bilan = import_auto.tache({})
    assert bilan["espaces"] == 1 and bilan["importees"] == 1 and bilan["doublons"] == 1
    with db.session() as s:
        sources = s.query(Source).filter_by(account_id=acc).all()
        # du nouveau live présent sur les deux réseaux, c'est la VOD Twitch qui est importée (analyse plus rapide)
        assert [(src.external_id, src.import_mode) for src in sources] == [("2930000001", "auto")]
        connues = set(s.get(Account, acc).settings["import_auto"]["connues"])
    assert {"ccccccccc01", "2930000001", "ccccccccc03", "ccccccccc04"} <= connues
    assert "ccccccccc02" not in connues                                         # en direct : relu au prochain passage
    page = html.unescape(client.get("/app/videos").text)
    assert "1 nouveau live importé automatiquement depuis hier" in page
    # tout de suite après : l'espace n'est pas relu (ESPACEMENT)
    assert import_auto.tache({})["espaces"] == 0
    # éteint : plus rien
    client.post("/app/videos/auto", data={}, follow_redirects=False)
    with db.session() as s:
        assert s.get(Account, acc).settings["import_auto"]["actif"] is False
    assert pipeline.HANDLERS["chaines_auto"]({})["espaces"] == 0


def test_import_automatique_dans_les_heures_de_la_formule(client, monkeypatch):
    from voilaclip import beta, dates, db, import_auto
    from voilaclip.models import Account, Source
    listes = {YT_STREAMS: []}
    acc = _espace(client, monkeypatch, "Formule pleine", listes)
    _lister(client, acc)
    client.post("/app/videos/auto", data={"actif": "1"}, follow_redirects=False)
    with db.session() as s:
        compte = s.get(Account, acc)
        reglages = dict(compte.settings)
        reglages.pop("heures_illimitees")
        reglages["import_auto"] = {**reglages["import_auto"], "dernier": ""}
        compte.settings = reglages
        depuis = datetime.fromisoformat(reglages["import_auto"]["depuis"])
        s.add(Source(account_id=acc, kind="upload", title="Déjà 5 h", status="ready", duration=5 * 3600))
    listes[YT_STREAMS].append(_v("ddddddddd01", "Live trop long", 7200,
                                 (depuis + timedelta(hours=1)).replace(tzinfo=None).isoformat(timespec="seconds")))
    monkeypatch.setattr(dates, "lire_metadonnees", _meta_de(listes))
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=None: _meta_de(listes)(url))
    assert import_auto.tache({})["importees"] == 0
    with db.session() as s:
        garde = s.get(Account, acc).settings["import_auto"]
        assert garde["pause"] == "heures" and "ddddddddd01" not in garde["connues"]   # retentée plus tard
        assert s.query(Source).filter_by(account_id=acc, external_id="ddddddddd01").count() == 0
    assert "Import automatique en pause" in html.unescape(client.get("/app/videos").text)


def test_le_cout_de_l_import_automatique_est_borne(env, monkeypatch):
    from voilaclip import db, import_auto
    from voilaclip.models import Account
    passes = []
    monkeypatch.setattr(import_auto, "passer", lambda account_id, limite=None: (passes.append(account_id),
                                                                                  {"importees": 0, "doublons": 0})[1])
    with db.session() as s:
        for i in range(8):
            s.add(Account(name=f"Auto {i}", settings={"import_auto": {"actif": True, "dernier": ""}}))
        s.add(Account(name="Éteint", settings={"import_auto": {"actif": False}}))
    assert import_auto.tache({})["espaces"] == import_auto.MAX_ESPACES == 5 and len(passes) == 5


# ---------------------------------------------------------------- actions groupées sur les shorts

def _shorts(client, nom, n=3):
    from voilaclip import db, storage
    from voilaclip.models import Moment, Short, Source, User
    login(client, nom)
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        src = Source(account_id=acc, kind="twitch_vod", title="Soirée classée : top 1", status="ready",
                     duration=7200, recorded_at=datetime(2026, 9, 29, 19, 9, 42, tzinfo=UTC), recorded_kind="live")
        s.add(src)
        s.flush()
        ids = []
        for i in range(n):
            m = Moment(account_id=acc, source_id=src.id, start=i * 60, end=i * 60 + 30, peak=i * 60 + 10,
                       labels=[], score=1.0, auto_start=0, auto_end=30)
            s.add(m)
            s.flush()
            chemin = storage.source_dir(acc, src.id) / "shorts" / f"{i}.mp4"
            chemin.parent.mkdir(parents=True, exist_ok=True)
            chemin.write_bytes(bytes([i]) * (1000 + i))
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title=f"Le clutch n°{i}",
                       video_path=storage.rel(chemin), duration=30)
            s.add(sh)
            s.flush()
            ids.append(sh.id)
    return acc, src.id, ids


def test_telecharger_les_shorts_coches_en_zip(client, monkeypatch):
    from voilaclip import db, selection
    from voilaclip.models import Short
    _, _, autres = _shorts(client, "Autre espace", 1)
    client.post("/auth/deconnexion")
    _, source_id, ids = _shorts(client, "Archive", 3)
    with db.session() as s:
        s.get(Short, ids[2]).status = "queued"                      # en montage : pas dans l'archive
    page = html.unescape(client.get("/app/videos").text)
    assert 'id="f-shorts"' in page and page.count('form="f-shorts"') == 3 and "Tout sélectionner (3 shorts)" in page
    assert "Télécharger (.zip)" in page and 'data-tout="shorts"' in page
    assert 'id="f-shorts"' in html.unescape(client.get(f"/app/sources/{source_id}").text)
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": [*ids, autres[0]], "retour": "/app/videos"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"] and r.headers["x-shorts-laisses"] == "1"
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert archive.namelist() == ["2026-09-29 Soirée classée top 1 - Le clutch n°0.mp4",       # date du live, titres
                                  "2026-09-29 Soirée classée top 1 - Le clutch n°1.mp4"]
    assert archive.read(archive.namelist()[1]) == bytes([1]) * 1001        # le short d'un autre espace : jamais
    assert archive.testzip() is None
    # rien de monté parmi les cases : on le dit, rien n'est envoyé
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": [ids[2]]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/videos#shorts"
    # 50 au plus par archive (ici 1), « Tout sélectionner » sans script : la liste des shorts de la page
    monkeypatch.setattr(selection, "MAX_ARCHIVE", 1)
    r = client.post("/app/shorts/lot", data={"action": "zip", "tout": "1", "visibles": ids})
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 1 and r.headers["x-shorts-laisses"] == "2"


def test_l_archive_est_envoyee_au_fil_de_l_eau(tmp_path, monkeypatch):
    from voilaclip import selection
    monkeypatch.setattr(selection, "MORCEAU", 1000)
    fichier = tmp_path / "a.mp4"
    fichier.write_bytes(b"z" * 5500)
    morceaux = list(selection.flux_zip([(fichier, "a.mp4")]))
    assert len(morceaux) >= 6 and max(len(m) for m in morceaux) < 2000          # jamais le fichier entier d'un coup
    assert zipfile.ZipFile(io.BytesIO(b"".join(morceaux))).read("a.mp4") == b"z" * 5500


def test_valider_et_refuser_en_lot_comme_les_boutons(client):
    from voilaclip import db
    from voilaclip.models import Publication, Short
    _, _, autres = _shorts(client, "Voisin", 1)
    client.post("/auth/deconnexion")
    acc, source_id, ids = _shorts(client, "Lot", 3)
    with db.session() as s:
        s.get(Short, ids[2]).status = "queued"                      # pas prêt : la règle du bouton le refuse
    r = client.post("/app/shorts/lot", data={"action": "valider", "shorts": [*ids, autres[0]],
                                             "retour": f"/app/sources/{source_id}"}, follow_redirects=False)
    assert r.headers["location"] == f"/app/sources/{source_id}#shorts"
    assert "2 shorts validés. 1 short laissé tel quel" in html.unescape(client.get(f"/app/sources/{source_id}").text)
    with db.session() as s:
        assert [s.get(Short, i).status for i in ids] == ["approved", "approved", "queued"]
        assert s.get(Short, autres[0]).status == "ready"            # le short d'un autre espace n'a pas bougé
        s.add(Publication(account_id=acc, short_id=ids[0], provider="youtube", status="scheduled", external_id="x"))
    client.post("/app/shorts/lot", data={"action": "refuser", "tout": "1", "visibles": ids}, follow_redirects=False)
    with db.session() as s:              # déjà remis à un réseau : la règle du bouton « Refuser » le garde
        assert [s.get(Short, i).status for i in ids] == ["approved", "rejected", "rejected"]
    r = client.post("/app/shorts/lot", data={"action": "valider", "retour": "https://ailleurs.example/"},
                    follow_redirects=False)
    assert r.headers["location"] == "/app/videos#shorts"            # jamais un retour hors de l'application
    assert "Coche au moins un short" in html.unescape(client.get("/app/videos").text)


def test_d_un_meme_live_en_attente_la_vod_twitch_est_gardee(env):
    """16/11 : en production, une rediffusion YouTube de 4 h demandait 50 à 60 min d'analyse (une image clé toutes
    les 5 s : tout est décodé), la VOD Twitch du même live quelques minutes. Tant qu'aucune copie n'est récupérée,
    c'est la VOD Twitch qu'on garde — quelle que soit celle qui entre la première."""
    from voilaclip import db, doublons
    from voilaclip.models import Account, Moment, Short, Source
    debut_yt = datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC)
    debut_tw = datetime(2026, 10, 13, 19, 5, 50, tzinfo=UTC)

    def paire(nom, **twitch):
        with db.session() as s:
            compte = Account(name=nom)
            s.add(compte)
            s.flush()
            yt = _source(s, compte.id, "aaaaaaaaa01", title="Je SPAM (YouTube)", status="queued", duration=15025,
                         recorded_at=debut_yt, recorded_kind="live", import_mode="lot")
            yt2 = _source(s, compte.id, "aaaaaaaaa02", title="Je SPAM (YouTube, 2e)", status="queued", duration=15013,
                          recorded_at=debut_yt + timedelta(seconds=16), recorded_kind="live", import_mode="lot")
            tw = _source(s, compte.id, "v2899904235", kind="twitch_vod", title="Je SPAM (Twitch)", duration=15674,
                         recorded_at=debut_tw, recorded_kind="live",
                         **{"status": "queued", "import_mode": "lot", **twitch})
            autre = _source(s, compte.id, "aaaaaaaaa08", title="Un autre soir", status="queued", duration=15025,
                            recorded_at=debut_yt + timedelta(days=1), recorded_kind="live", import_mode="lot")
            return compte.id, yt.id, yt2.id, tw.id, autre.id

    def restent(compte):
        with db.session() as s:
            return sorted(src.title for src in s.query(Source).filter_by(account_id=compte))

    # 1. la rediffusion YouTube entre la première : elle laisse sa place à la VOD Twitch, qui attend encore
    compte, yt, yt2, tw, _ = paire("YouTube d'abord")
    assert doublons.ecarter(yt) == "Je SPAM (Twitch)"
    assert restent(compte) == ["Je SPAM (Twitch)", "Je SPAM (YouTube, 2e)", "Un autre soir"]
    # 2. la VOD Twitch entre la première : elle continue (« »), ses deux rediffusions YouTube sont retirées
    compte, yt, yt2, tw, autre = paire("Twitch d'abord")
    assert doublons.ecarter(tw) == ""
    assert restent(compte) == ["Je SPAM (Twitch)", "Un autre soir"]
    assert doublons.ecarter(autre) == "" and restent(compte) == ["Je SPAM (Twitch)", "Un autre soir"]     # un autre live
    # 3. une copie déjà récupérée (ou en cours, ou prête) reste, même si c'est la rediffusion YouTube
    compte, yt, yt2, tw, _ = paire("YouTube déjà là")
    with db.session() as s:
        s.get(Source, yt).file_path, s.get(Source, yt).status = "comptes/x/y/source.mp4", "analyzing"
    assert doublons.ecarter(tw) == "Je SPAM (YouTube)"
    assert restent(compte) == ["Je SPAM (YouTube)", "Je SPAM (YouTube, 2e)", "Un autre soir"]
    assert doublons.ecarter(yt2) == "Je SPAM (YouTube)" and restent(compte) == ["Je SPAM (YouTube)", "Un autre soir"]
    # 4. une copie CHOISIE exprès par le streamer n'est jamais retirée au profit d'une autre
    compte, yt, yt2, tw, _ = paire("Choisie exprès")
    with db.session() as s:
        s.get(Source, yt).import_mode = "choix"
    assert doublons.ecarter(tw) == "Je SPAM (YouTube)"          # la VOD arrivée par lot s'efface devant le choix
    assert doublons.ecarter(yt) == "" and "Je SPAM (YouTube)" in restent(compte)
    # 5. une copie qui a déjà un short ne part jamais
    compte, yt, yt2, tw, _ = paire("Avec un short")
    with db.session() as s:
        m = Moment(account_id=compte, source_id=yt2, start=1, end=20, peak=10, labels=[], score=1.0)
        s.add(m)
        s.flush()
        s.add(Short(account_id=compte, source_id=yt2, moment_id=m.id, status="ready", title="gardé"))
    assert doublons.ecarter(tw) == "Je SPAM (YouTube, 2e)"      # elle « tient » : la VOD s'efface
    assert "Je SPAM (YouTube, 2e)" in restent(compte)
    # 6. une VOD Twitch en échec ne compte pas : la rediffusion YouTube passe
    compte, yt, yt2, tw, _ = paire("Twitch en échec", status="failed")
    assert doublons.ecarter(yt2) == "Je SPAM (YouTube)"         # entre deux rediffusions YouTube : la première arrivée
    assert doublons.ecarter(yt) == "" and restent(compte) == ["Je SPAM (Twitch)", "Je SPAM (YouTube)", "Un autre soir"]
