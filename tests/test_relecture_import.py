"""Relecture des lots « dates » et « import » (15/11/2026) : ce qui a été essayé pour CASSER ces lots.

Chaque test dit ce qu'il essaie. Ceux marqués « corrigé » échouaient avant la relecture ; les autres vérifient un
comportement annoncé par les comptes rendus. Aucun appel réseau : listes et métadonnées sont remplacées."""
import html
import io
import zipfile
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from conftest import login
from test_import import (
    LISTES,
    REELLES,
    TWITCH,
    YT_STREAMS,
    _espace,
    _lister,
    _meta_de,
    _shorts,
    _source,
    _v,
)

# ---------------------------------------------------------------- doublons


def test_meme_live_cas_limites_des_vraies_listes():
    from voilaclip import doublons
    # deux lives différents le même soir (11/11, mesurés) : 20:06 pendant 8 min 25 s, puis 20:16 pendant 3 h 35
    assert not doublons.meme_live(_v("2926102355", "Découverte du KACKY [1 / 75] jour2", 505, "2026-11-11T20:06:28"),
                                  _v("2926111102", "[ Mode chill sans cam ] OBJECTIF 3 FINISH", 12952,
                                     "2026-11-11T20:16:32"))
    # un live coupé en trois VOD Twitch (29/09, mesurés) et sa rediffusion YouTube entière : aucun doublon
    parties = [_v("2887425286", "Le meilleur Support", 1387, "2026-09-29T19:09:42"),
               _v("2887443367", "Le meilleur Support", 3358, "2026-09-29T19:32:59"),
               _v("2887484601", "Le meilleur Support", 11047, "2026-09-29T20:29:15")]
    entiere = _v("eeeeeeeee01", "Le meilleur Support", 15950, "2026-09-29T19:09:50")
    assert not any(doublons.meme_live(a, b) for a in parties + [entiere] for b in parties + [entiere] if a is not b)
    # le même titre deux semaines de suite, datés : jamais confondus
    semaine_1 = _v("ffffffffff1", "Soirée LoL", 10800, "2026-11-01T19:00:00")
    semaine_3 = _v("ffffffffff2", "Soirée LoL", 10830, "2026-11-15T19:00:00")
    assert not doublons.meme_live(semaine_1, semaine_3)
    # corrigé : l'une mise en ligne (pas un début de live), l'autre un live, deux semaines d'écart, même titre et
    # durées à 1 % : la règle sans date les confondait
    assert not doublons.meme_live({**semaine_1, "genre": "video"}, semaine_3)
    assert doublons.meme_live({**semaine_1, "genre": "video"}, {**semaine_1, "id": "x", "duree": 10830})   # même jour
    # sans aucune date : l'ancienne règle (titre + durée à 1 %), la seule possible — mais jamais pour supprimer
    sans = [{**v, "le": "", "genre": ""} for v in (semaine_1, semaine_3)]
    assert doublons.meme_live(*sans) and not doublons.meme_live(*sans, par_la_date=True)


def test_l_entree_ne_supprime_jamais_une_video_sur_le_seul_titre(env):
    """Corrigé : une vidéo « Importer les nouvelles » sans date, de même titre et de même durée (à 1 %) qu'une vidéo
    déjà là, était SUPPRIMÉE sans bruit à l'entrée — une émission hebdomadaire au titre fixe perdait un live."""
    from voilaclip import db, doublons
    from voilaclip.models import Account, Source
    with db.session() as s:
        compte = Account(name="Hebdo")
        s.add(compte)
        s.flush()
        _source(s, compte.id, "ggggggggg01", title="Soirée LoL", duration=10800,
                created_at=datetime(2026, 11, 1, 23, 0, tzinfo=UTC))
        nouvelle = _source(s, compte.id, "ggggggggg02", title="Soirée LoL", duration=10860, status="queued",
                           import_mode="lot")
        ident = nouvelle.id
    assert doublons.ecarter(ident) == ""
    with db.session() as s:
        assert s.get(Source, ident) is not None
    # deux débuts de live vérifiés : là, le doublon est bien écarté
    with db.session() as s:
        src = s.get(Source, ident)
        jumelle = s.query(Source).filter_by(external_id="ggggggggg01").one()
        jumelle.recorded_at, jumelle.recorded_kind = datetime(2026, 11, 1, 19, 0, tzinfo=UTC), "live"
        src.recorded_at, src.recorded_kind = datetime(2026, 11, 1, 19, 0, 30, tzinfo=UTC), "live"
        src.duration = 10790
    assert doublons.ecarter(ident) == "Soirée LoL"


def test_une_ligne_importee_par_une_chaine_reliee_garde_la_date_de_la_liste(client, monkeypatch):
    """Corrigé : l'import d'une chaîne RELIÉE ne lit pas la date ; la ligne la connaissait déjà."""
    from voilaclip import chaines, db, services
    from voilaclip.models import Source
    acc = _espace(client, monkeypatch, "Reliée", {})

    def import_url(s, account_id, url, game=""):
        src = Source(account_id=account_id, kind="youtube", title="Vidéo YouTube", status="queued",
                     external_id=url.rsplit("=", 1)[-1], original_url=url)
        s.add(src)
        s.flush()
        return src
    monkeypatch.setattr(services, "import_url", import_url)
    ligne = {**REELLES["lol_yt"], "url": "https://www.youtube.com/watch?v=aaaaaaaaa03", "mode": "lot"}
    assert chaines.importer_une(acc, ligne) == "faite"
    with db.session() as s:
        src = s.query(Source).filter_by(account_id=acc, external_id="aaaaaaaaa03").one()
        assert (src.recorded_at.replace(tzinfo=UTC), src.recorded_kind) == (datetime(2026, 10, 7, 7, 40, 19,
                                                                                     tzinfo=UTC), "live")
        assert src.import_mode == "lot"


def test_la_reprise_des_anciens_echecs_ne_retire_que_ces_lignes(env):
    from voilaclip import db, models_import
    from voilaclip.models import Account, Moment, Short, Source
    with db.session() as s:
        compte = Account(name="Reprise")
        s.add(compte)
        s.flush()
        motif = "même live que « Soirée », déjà dans ton espace : laissé de côté"
        seule = _source(s, compte.id, "hhhhhhhhh01", status="failed", error=motif)
        avec_short = _source(s, compte.id, "hhhhhhhhh02", status="failed", error=motif)
        avec_fichier = _source(s, compte.id, "hhhhhhhhh03", status="failed", error=motif, file_path="x/source.mp4")
        autre_motif = _source(s, compte.id, "hhhhhhhhh04", status="failed", error="Le même live que hier ? non")
        prete = _source(s, compte.id, "hhhhhhhhh05", status="ready", error=motif)
        m = Moment(account_id=compte.id, source_id=avec_short.id, start=0, end=30, peak=10, labels=[], score=1.0,
                   auto_start=0, auto_end=30)
        s.add(m)
        s.flush()
        s.add(Short(account_id=compte.id, source_id=avec_short.id, moment_id=m.id, status="approved", title="Validé"))
        ids = [seule.id, avec_short.id, avec_fichier.id, autre_motif.id, prete.id]
    with db.session() as s:
        assert models_import.retirer_les_doublons_en_echec(s) == 1
    with db.session() as s:
        assert [s.get(Source, i) is not None for i in ids] == [False, True, True, True, True]


# ---------------------------------------------------------------- « Retirer » et « Relancer »


def test_retirer_refuse_un_direct_et_un_short_en_montage(client):
    """Corrigé : un direct en cours (« live ») et une vidéo dont un short se monte se retiraient."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source, User
    login(client, "Retrait en cours")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Retrait en cours").one().account_id
        direct = Source(account_id=acc, kind="obs_live", title="Live du soir", status="live")
        montage = Source(account_id=acc, kind="youtube", title="Prête, un short en montage", status="ready")
        echec = Source(account_id=acc, kind="youtube", title="En échec, short resté en file", status="failed")
        s.add_all([direct, montage, echec])
        s.flush()
        for src, etat in ((montage, "rendering"), (echec, "queued")):
            m = Moment(account_id=acc, source_id=src.id, start=0, end=30, peak=10, labels=[], score=1.0,
                       auto_start=0, auto_end=30)
            s.add(m)
            s.flush()
            s.add(Short(account_id=acc, source_id=src.id, moment_id=m.id, status=etat, title="Short"))
        ids = (direct.id, montage.id, echec.id)
    for ident in ids[:2]:
        client.post(f"/app/sources/{ident}/retirer", data={"confirmer": "1"}, follow_redirects=False)
        assert "en cours de traitement" in html.unescape(client.get("/app/videos").text)
    client.post(f"/app/sources/{ids[2]}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    with db.session() as s:
        assert [s.get(Source, i) is not None for i in ids] == [True, True, False]


def test_relancer_en_double_clic_ne_lance_qu_une_entree(client):
    from voilaclip import db
    from voilaclip.models import Job, Source, User
    login(client, "Double clic")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Double clic").one().account_id
        src = _source(s, acc, "iiiiiiiii01", status="failed", error="Quota de la formule Essai atteint",
                      duration=600)
        ident = src.id
    for _ in range(2):
        r = client.post(f"/app/sources/{ident}/analyser", data={"game": "generic", "shorts_wanted": 0,
                                                               "retour": "videos"}, follow_redirects=False)
        assert r.headers["location"] == "/app/videos#videos"
    with db.session() as s:
        assert s.query(Job).filter_by(kind="ingest").count() == 1 and s.get(Source, ident).status == "queued"


# ---------------------------------------------------------------- import automatique


def _auto(client, monkeypatch, nom, listes):
    from voilaclip import beta, dates, db
    from voilaclip.models import Account
    acc = _espace(client, monkeypatch, nom, listes)
    _lister(client, acc)
    client.post("/app/videos/auto", data={"actif": "1"}, follow_redirects=False)
    with db.session() as s:
        compte = s.get(Account, acc)
        depuis = datetime.fromisoformat(compte.settings["import_auto"]["depuis"])
    debut = (depuis + timedelta(hours=1)).replace(tzinfo=None).isoformat(timespec="seconds")
    listes.setdefault(YT_STREAMS, []).insert(0, _v("jjjjjjjjj01", "Nouveau live", 3600, debut))
    lire = _meta_de(listes)
    monkeypatch.setattr(dates, "lire_metadonnees", lire)
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=None: lire(url))
    return acc


def test_l_import_automatique_eteint_pendant_un_passage_n_importe_plus_rien(client, monkeypatch):
    """Corrigé : éteint pendant un passage, l'import automatique importait encore ce qu'il venait de lire."""
    from voilaclip import dates, db, import_auto
    from voilaclip.models import Account, Source
    acc = _auto(client, monkeypatch, "Éteint en route", {YT_STREAMS: []})
    lire = dates.lire_metadonnees

    def lire_puis_eteindre(url):
        client.post("/app/videos/auto", data={}, follow_redirects=False)          # la personne l'éteint
        return lire(url)
    monkeypatch.setattr(dates, "lire_metadonnees", lire_puis_eteindre)
    import_auto.tache({})
    with db.session() as s:
        assert s.query(Source).filter_by(account_id=acc).count() == 0
        assert s.get(Account, acc).settings["import_auto"]["actif"] is False


def test_l_import_automatique_attend_la_fin_d_un_import_groupe(client, monkeypatch):
    """Corrigé : un import groupé en cours et un passage automatique pouvaient importer la même ligne ensemble."""
    from voilaclip import db, import_auto, jobs
    from voilaclip.models import Source
    acc = _auto(client, monkeypatch, "Import groupé en cours", {YT_STREAMS: []})
    with db.session() as s:
        jobs.enqueue(s, "chaines_import", {"account_id": acc, "videos": []}, account_id=acc,
                     dedup_key=f"chaines_import:{acc}")
    assert import_auto.tache({})["importees"] == 0
    with db.session() as s:
        assert s.query(Source).filter_by(account_id=acc).count() == 0


def test_un_espace_en_panne_n_arrete_pas_les_autres(env, monkeypatch):
    """Corrigé : une erreur imprévue dans un espace arrêtait le passage pour tous les suivants, et cet espace
    repassait en tête à chaque fois."""
    from voilaclip import db, import_auto
    from voilaclip.models import Account
    with db.session() as s:
        comptes = [Account(name=f"Auto {i}", settings={"import_auto": {"actif": True, "dernier": ""}}) for i in range(2)]
        s.add_all(comptes)
        s.flush()
        ids = [c.id for c in comptes]
    vus = []

    def passer(account_id, limite=None):
        vus.append(account_id)
        if account_id == ids[0]:
            raise RuntimeError("base qui hoquette")
        return {"importees": 0, "doublons": 0}
    monkeypatch.setattr(import_auto, "passer", passer)
    monkeypatch.setattr(import_auto, "_a_relire", lambda s: list(ids))
    assert import_auto.tache({})["espaces"] == 1 and vus == ids
    with db.session() as s:
        assert s.get(Account, ids[0]).settings["import_auto"]["dernier"]           # attend son tour, comme les autres


def test_une_chaine_illisible_ne_casse_pas_l_import_automatique(client, monkeypatch):
    import subprocess

    from voilaclip import chaines, db, import_auto
    from voilaclip.models import Source
    acc = _auto(client, monkeypatch, "Chaîne illisible", {YT_STREAMS: []})

    def illisible(url, limite=30):
        raise subprocess.TimeoutExpired(cmd="yt-dlp", timeout=150)
    monkeypatch.setattr(chaines, "lire_liste", illisible)
    bilan = import_auto.tache({})
    assert bilan["espaces"] == 1                     # la liste gardée sert telle quelle
    with db.session() as s:
        assert s.query(Source).filter_by(account_id=acc).count() == 0     # la nouvelle ligne n'y est pas : rien


# ---------------------------------------------------------------- l'archive


def test_l_archive_noms_dangereux_fichier_manquant_et_message(client):
    from voilaclip import db, storage
    from voilaclip.models import Short, Source
    acc, source_id, ids = _shorts(client, "Noms dangereux", 3)
    with db.session() as s:
        s.get(Source, source_id).title = '../../etc/passwd "live" <b>gras</b> \\ C:'
        s.get(Short, ids[0]).title = "🎮 clutch ../.. « fou » ?*|"
        s.get(Short, ids[1]).title = "..."
        manquant = storage.account_file(acc, s.get(Short, ids[2]).video_path)
    manquant.unlink()                                               # fichier disparu du disque
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": ids, "retour": "/app/videos"})
    assert r.status_code == 200 and r.headers["x-shorts-laisses"] == "1"
    noms = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert len(noms) == 2
    for nom in noms:
        assert not any(c in nom for c in '/\\:"*?<>|') and not nom.startswith(".")
    assert noms[0] == "2026-09-29 etc passwd live b gras b C - 🎮 clutch .. .. « fou ».mp4"
    assert noms[1] == "2026-09-29 etc passwd live b gras b C.mp4"          # titre du short vide après nettoyage
    # corrigé : le short laissé de côté était tu ; la page suivante le dit
    assert "1 short coché n'est pas dans l'archive" in html.unescape(client.get("/app/videos").text)


def test_l_archive_de_51_shorts_en_garde_50_et_le_dit(client, monkeypatch):
    from voilaclip import selection
    _, _, ids = _shorts(client, "Cinquante et un", 3)
    monkeypatch.setattr(selection, "MAX_ARCHIVE", 2)                 # 50 + 1, réduit à 2 + 1
    r = client.post("/app/shorts/lot", data={"action": "zip", "tout": "1", "visibles": ids})
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 2
    assert "1 short coché n'est pas dans l'archive" in html.unescape(client.get("/app/videos").text)


# ---------------------------------------------------------------- affichage


def test_un_titre_en_html_reste_du_texte(client, monkeypatch):
    from voilaclip import db
    piege = '<img src=x onerror="alert(1)">'
    acc = _espace(client, monkeypatch, "Piège", {TWITCH: [{**_v("2930000099", piege, 3600, "2026-11-10T19:00:00"),
                                                          "id": "v2930000099"}]})
    _lister(client, acc)
    page = client.get("/app/videos").text
    assert piege not in page and "&lt;img src=x" in page
    with db.session() as s:
        _source(s, acc, "kkkkkkkkk01", title=piege, status="failed", error=piege)
    page = client.get("/app/videos?videos=echec").text
    assert piege not in page and page.count("&lt;img src=x") >= 2


def test_la_page_des_videos_sans_javascript_et_sans_script_en_ligne(client, monkeypatch):
    import re
    acc = _espace(client, monkeypatch, "Sans script en ligne", LISTES)
    page = _lister(client, acc)
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page)          # CSP stricte : aucun script en ligne
    assert ' onclick=' not in page and ' onchange=' not in page
    # tout se fait par des formulaires : importer, tout sélectionner, retirer, télécharger
    assert 'action="/app/videos/importer"' in page and 'name="tout_chaine"' in page


# ---------------------------------------------------------------- le fuseau


def test_montreal_le_jour_du_changement_d_heure(env):
    from voilaclip import fuseau, posts
    montreal = fuseau.zone("America/Toronto")
    # 14/03/2027 : 02:30 n'existe pas à Montréal, l'heure saisie part une heure plus tard (03:30 EDT = 07:30 UTC)
    assert fuseau.saisie("2027-03-14T02:30", montreal) == datetime(2027, 3, 14, 7, 30, tzinfo=UTC)
    # 07/11/2027 : 01:30 existe deux fois, la première est prise (EDT, 05:30 UTC)
    assert fuseau.saisie("2027-11-07T01:30", montreal) == datetime(2027, 11, 7, 5, 30, tzinfo=UTC)
    # une série « dimanche 18:00 » garde 18:00 à Montréal des deux côtés du changement d'heure
    lignes = posts.serie_slots({"days": [6], "time": "18:00"}, datetime(2027, 3, 1, tzinfo=UTC), 2, montreal)
    assert lignes == [datetime(2027, 3, 7, 23, 0, tzinfo=UTC), datetime(2027, 3, 14, 22, 0, tzinfo=UTC)]


def test_un_fuseau_inconnu_en_base_et_l_heure_de_l_administration(client):
    from voilaclip import db, fuseau
    from voilaclip.models import Account, User
    from voilaclip.web import admin_outils
    login(client, "Fuseau inconnu")
    with db.session() as s:
        compte = s.get(Account, s.query(User).filter(User.name == "Fuseau inconnu").one().account_id)
        compte.settings = {**(compte.settings or {}), "fuseau": "Mars/Olympus", "posts": {"tz": "Pas/Un"}}
        assert fuseau.nom(compte) == "Europe/Paris"
    for page in ("/app", "/app/videos", "/app/calendrier", "/app/reglages", "/app/tableau-de-bord"):
        assert client.get(page).status_code == 200, page
    assert client.post("/app/reglages/fuseau", data={"zone": "Mars/Olympus"}, follow_redirects=False).status_code == 303
    assert "pas dans la liste" in html.unescape(client.get("/app/reglages").text)
    # l'administration écrit l'heure de Paris, jamais celle du serveur
    assert admin_outils.instant(datetime(2026, 7, 14, 13, 30, tzinfo=UTC)) == "14/07/2026 15:30"
    assert admin_outils.instant("2026-11-15T13:30:00+00:00") == "15/11/2026 14:30"


def test_une_publication_programmee_avant_le_lot_ne_bouge_pas(client):
    """Avant le lot, l'heure saisie était déjà comprise à la montre du compte et gardée en UTC : rien ne bouge."""
    from voilaclip import db
    from voilaclip.models import Publication, Short
    acc, _, ids = _shorts(client, "Programmée avant", 1)
    quand = (datetime.now(UTC) + timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
    with db.session() as s:
        s.get(Short, ids[0]).status = "scheduled"
        s.add(Publication(account_id=acc, short_id=ids[0], provider="youtube", status="scheduled", scheduled_at=quand))
    attendu = quand.astimezone(ZoneInfo("Europe/Paris")).strftime("%H:%M")
    assert f">{attendu}</span>" in client.get("/app/calendrier").text
