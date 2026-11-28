"""Les vidéos des chaînes d'un espace : les lister, en importer plusieurs d'un coup (voilaclip/chaines.py).

Demande du 15/11 : « Comment on importe toutes les vidéos d'une chaîne ? Je ne peux pas prendre celle déjà
déclarée. » Aucun appel réseau : la lecture des listes (yt-dlp) et celle des métadonnées sont remplacées."""
import html

from conftest import login

CHAINE = "UCo6e1fUdYC2-8mBw381DUXg"
LISTES = {
    f"https://www.youtube.com/channel/{CHAINE}/streams": [
        {"id": "peRzpyF-nVo", "titre": "Le jeu me laisse ma chance | ISAAC", "duree": 10800.0},
        {"id": "aaaaaaaaaaa", "titre": "Soirée Garden Cleanup", "duree": 10800.0}],
    f"https://www.youtube.com/channel/{CHAINE}/videos": [
        {"id": "aaaaaaaaaaa", "titre": "Soirée Garden Cleanup", "duree": 10800.0},          # déjà vue dans /streams
        {"id": "bbbbbbbbbbb", "titre": "Best of de la semaine", "duree": 10800.0},
        {"id": "pas un identifiant", "titre": "Entrée douteuse", "duree": 1.0}],
    "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time": [
        {"id": "v2301234567", "titre": "Live du dimanche", "duree": 7200.0}],
}


def _espace(client, monkeypatch, nom="Chaîniste"):
    from voilaclip import chaines, db
    from voilaclip.models import Account, User
    login(client, nom)
    lues = []
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: (lues.append(url), LISTES.get(url, []))[1])
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}),
                           "chaines": {"twitch": ["SuKoPlay", "nom invalide !"], "youtube": [CHAINE, "sukoplayy"]}}
    return acc, lues


def test_les_chaines_de_l_espace_et_leurs_adresses(client, monkeypatch):
    from voilaclip import chaines, db
    from voilaclip.models import Account
    acc, _ = _espace(client, monkeypatch)
    with db.session() as s:
        listes = chaines.chaines_de(s, s.get(Account, acc))
    assert [c["reseau"] for c in listes] == ["youtube", "twitch"]                      # les rediffusions d'abord
    assert listes[0]["listes"] == [f"https://www.youtube.com/channel/{CHAINE}/streams",
                                   f"https://www.youtube.com/channel/{CHAINE}/videos"]
    assert listes[1]["listes"] == ["https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time"]
    assert listes[1]["nom"] == "twitch.tv/sukoplay"                                    # jamais un texte libre dans une adresse


def test_la_page_videos_liste_les_chaines_puis_importe_la_selection(client, monkeypatch):
    from voilaclip import beta, db, pipeline
    from voilaclip.models import Job, Source
    acc, lues = _espace(client, monkeypatch)
    page = html.unescape(client.get("/app/videos").text)
    assert "Vidéos de tes chaînes" in page and "Lecture de tes chaînes en cours" in page
    assert 'http-equiv="refresh"' in page                                              # la page se recharge seule
    client.get("/app/videos")                                                          # deux ouvertures : une seule lecture
    with db.session() as s:
        taches = s.query(Job).filter_by(kind="chaines").all()
        assert len(taches) == 1 and taches[0].payload == {"account_id": acc} and lues == []
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    assert len(lues) == 3
    page = html.unescape(client.get("/app/videos").text)
    assert "Lecture de tes chaînes en cours" not in page and 'http-equiv="refresh"' not in page
    for titre in ("Le jeu me laisse ma chance | ISAAC", "Soirée Garden Cleanup", "Best of de la semaine", "Live du dimanche"):
        assert titre in page
    assert page.count("Soirée Garden Cleanup") == 2 and "Entrée douteuse" not in page  # titre + libellé de la case ; ni doublon ni entrée douteuse
    assert page.count('name="videos"') == 4 and 'value="2301234567"' in page           # l'identifiant Twitch sans son « v »
    assert "3 vidéos" in page and "1 vidéo" in page and "0 h de vidéo prises sur 5 h" in page
    assert 'href="/app/videos#chaines"' in html.unescape(client.get("/app").text)      # le tableau de bord y mène

    # rien de coché : on le dit, rien ne part
    r = client.post("/app/videos/importer", data={"action": "selection"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/videos#chaines"
    assert "Coche au moins une vidéo" in html.unescape(client.get("/app/videos").text)
    # une sélection ; un identifiant qui n'est pas dans la liste gardée ne part jamais
    r = client.post("/app/videos/importer", follow_redirects=False,
                    data={"action": "selection", "videos": ["peRzpyF-nVo", "zzzzzzzzzzz", "2301234567"]})
    assert r.status_code == 303
    with db.session() as s:
        demande = s.query(Job).filter_by(kind="chaines_import").one()
        assert [v["url"] for v in demande.payload["videos"]] == [
            "https://www.youtube.com/watch?v=peRzpyF-nVo", "https://www.twitch.tv/videos/2301234567"]
    page = html.unescape(client.get("/app/videos").text)
    assert "2 vidéos partent à l'import" in page and "Import en cours : 0 sur 2" in page and 'http-equiv="refresh"' in page

    def metadonnees(url):
        twitch = "twitch.tv" in url
        return {"extractor": "twitchvod" if twitch else "youtube", "uploader_id": "sukoplay" if twitch else "sukoplayy",
                "channel_id": "" if twitch else CHAINE, "uploader": "SuKoPlay", "title": "Titre lu chez le réseau",
                "duration": 7200.0, "timestamp": 1_794_000_000, "id": url.rsplit("/", 1)[-1].replace("watch?v=", "")}
    monkeypatch.setattr(beta, "video_channel", metadonnees)
    pipeline.HANDLERS["chaines_import"](demande.payload)
    with db.session() as s:
        sources = s.query(Source).filter_by(account_id=acc).order_by(Source.created_at).all()
        assert [(src.kind, src.status) for src in sources] == [("youtube", "queued"), ("twitch_vod", "queued")]
        assert s.query(Job).filter_by(kind="ingest").count() == 2                      # chacune part à la récupération
    page = html.unescape(client.get("/app/videos").text)
    assert "Import terminé : 2 vidéos sur 2" in page and 'http-equiv="refresh"' not in page
    assert "<b>2</b> déjà importées" in page and page.count('name="videos"') == 2      # plus de case pour elles
    assert page.count('class="imp-l imp-l--importee"') == 2                            # discrètes, avec leur état
    assert "Importer les 2 nouvelles vidéos" in page
    # tant que l'import n'est pas fini, une nouvelle demande est refusée (un double clic ne lance pas deux imports)
    client.post("/app/videos/importer", data={"action": "tout"}, follow_redirects=False)
    assert "Un import est déjà en cours" in html.unescape(client.get("/app/videos").text)
    with db.session() as s:
        assert s.query(Job).filter_by(kind="chaines_import").count() == 1
        s.query(Job).filter_by(kind="chaines_import").update({"status": "done", "dedup_key": None})
    # les redemander ne les double pas
    client.post("/app/videos/importer", data={"action": "selection", "videos": ["peRzpyF-nVo"]}, follow_redirects=False)
    assert "Ces vidéos sont déjà dans ton espace." in html.unescape(client.get("/app/videos").text)


def test_tout_importer_s_arrete_aux_heures_de_la_formule(client, monkeypatch):
    from voilaclip import beta, db, pipeline
    from voilaclip.models import Job, Source
    acc, _ = _espace(client, monkeypatch, "Gourmand")
    client.get("/app/videos")
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    assert client.post("/app/videos/importer", data={"action": "tout"}, follow_redirects=False).status_code == 303
    with db.session() as s:
        demande = s.query(Job).filter_by(kind="chaines_import").one()
        assert len(demande.payload["videos"]) == 4                                     # tout ce qui est listé
    monkeypatch.setattr(beta, "video_channel", lambda url: {
        "extractor": "twitchvod" if "twitch.tv" in url else "youtube", "uploader_id": "sukoplay", "channel_id": CHAINE,
        "uploader": "SuKoPlay", "title": "Trois heures de live", "duration": 10800.0, "timestamp": None,
        "id": url.rsplit("/", 1)[-1].replace("watch?v=", "")})
    pipeline.HANDLERS["chaines_import"](demande.payload)
    with db.session() as s:                                                           # essai : 5 h ; 3 h + 3 h, puis c'est plein
        assert s.query(Source).filter_by(account_id=acc).count() == 2
    page = html.unescape(client.get("/app/videos").text)
    assert "Import terminé : 2 vidéos sur 4" in page
    assert "2 vidéos refusées — Quota de la formule Essai atteint" in page             # regroupés par motif, titres dépliables
    assert page.count("Quota de la formule Essai atteint") == 1 and "<li>Live du dimanche</li>" in page


def test_sans_chaine_la_page_ne_propose_rien_et_les_routes_ne_font_rien(client):
    from voilaclip import db
    from voilaclip.models import Job
    login(client, "Sans chaîne")
    page = html.unescape(client.get("/app/videos").text)
    assert "Vidéos de tes chaînes" not in page and 'http-equiv="refresh"' not in page
    assert 'href="/app/videos#chaines"' not in html.unescape(client.get("/app").text)
    client.post("/app/videos/importer", data={"action": "tout"})
    client.post("/app/videos/actualiser")
    with db.session() as s:
        assert s.query(Job).filter(Job.kind.in_(("chaines", "chaines_import"))).count() == 0
    client.post("/auth/deconnexion")
    assert client.post("/app/videos/importer", data={"action": "tout"}, follow_redirects=False).status_code in (303, 307)


def test_une_recuperation_attend_quand_le_disque_est_presque_plein(env, monkeypatch):
    """Import groupé : la vidéo n'échoue pas et ne remplit pas le serveur, elle repart en file plus tard."""
    import shutil
    from collections import namedtuple
    from datetime import timedelta

    import pytest

    from voilaclip import config, db, jobs, pipeline
    from voilaclip.integrations import download
    from voilaclip.models import Account, Job, Source, now
    with db.session() as s:
        compte = Account(name="Plein")
        s.add(compte)
        s.flush()
        src = Source(account_id=compte.id, kind="youtube", title="Longue vidéo", status="queued",
                     original_url="https://www.youtube.com/watch?v=aaaaaaaaaaa", external_id="aaaaaaaaaaa")
        s.add(src)
        s.flush()
        source_id = src.id
        tache = jobs.enqueue(s, "ingest", {"source_id": source_id}, account_id=compte.id, dedup_key=f"ingest:{source_id}")
        tache_id = tache.id
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("rien ne doit être téléchargé"))
    Usage = namedtuple("Usage", "total used free")
    plancher = config.settings.min_free_gb or 15
    monkeypatch.setattr(config, "settings", __import__("dataclasses").replace(config.settings, min_free_gb=plancher))
    monkeypatch.setattr(shutil, "disk_usage", lambda chemin: Usage(100 * 1024 ** 3, 99 * 1024 ** 3, 1 * 1024 ** 3))
    pris = jobs.claim("essai")
    assert pris is not None and pris.id == tache_id and pris.attempts == 1
    with pytest.raises(jobs.Later) as attente:
        pipeline.ingest({"source_id": source_id})
    assert jobs.fail(tache_id, attente.value) is False                         # pas un échec définitif
    with db.session() as s:
        tache = s.get(Job, tache_id)
        assert tache.status == "queued" and tache.attempts == 0                # le report ne compte pas comme un essai
        assert jobs.utc(tache.run_after) > now() + timedelta(minutes=25)
        src = s.get(Source, source_id)
        assert src.status == "queued" and src.error.startswith("En attente")   # dit à la personne, sans mot « erreur »


def test_tout_importer_laisse_les_doublons_d_un_meme_live(client, monkeypatch):
    """Une chaîne garde souvent deux rediffusions du même live, et le même live sur YouTube et sur Twitch."""
    from voilaclip import chaines, db, pipeline
    from voilaclip.models import Job
    acc, _ = _espace(client, monkeypatch, "Doublons")
    jumelles = {
        f"https://www.youtube.com/channel/{CHAINE}/streams": [
            {"id": "aaaaaaaaaa1", "titre": "ALL TIME SUPPORT c'est ici", "duree": 17040.0},
            {"id": "aaaaaaaaaa2", "titre": "ALL TIME SUPPORT c'est ici", "duree": 17040.0},      # la même, en double
            {"id": "aaaaaaaaaa3", "titre": "Découverte du KACKY", "duree": 9120.0}],
        f"https://www.youtube.com/channel/{CHAINE}/videos": [],
        "https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time": [
            {"id": "v2300000001", "titre": "all time support  c'est ici", "duree": 17200.0},     # le même live, +0,9 %
            {"id": "v2300000002", "titre": "Découverte du KACKY", "duree": 3840.0}]}             # même titre, autre soir
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: jumelles.get(url, []))
    client.get("/app/videos")
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    page = html.unescape(client.get("/app/videos").text)
    assert page.count('class="imp-l imp-l--doublon"') == 2 and page.count('name="videos"') == 5   # signalés, cochables
    assert page.count("data-coche=") == 3                                 # « Tout sélectionner » : les nouvelles seulement
    assert "<b>3</b> nouvelles" in page and "<b>2</b> doublons d'un même live" in page
    client.post("/app/videos/importer", data={"action": "tout"}, follow_redirects=False)
    with db.session() as s:
        # du live présent sur les deux réseaux, c'est la VOD Twitch qui part (analyse bien plus rapide) : ses deux
        # rediffusions YouTube sont les doublons
        assert [v["id"] for v in s.query(Job).filter_by(kind="chaines_import").one().payload["videos"]] == [
            "aaaaaaaaaa3", "2300000001", "2300000002"]
    assert "2 doublons du même live sont laissés de côté" in html.unescape(client.get("/app/videos").text)
    assert chaines.sans_doublons([{"titre": "A", "duree": 0}, {"titre": "A", "duree": 0}])[1] == 0   # durée inconnue : jamais un doublon


def test_un_espace_sans_plafond_d_heures(client, monkeypatch):
    """« Mets-moi en illimité » : posé par un administrateur, pour un espace de la maison."""
    from voilaclip import beta, billing, db, pipeline
    from voilaclip.models import Account, Job, Source
    acc, _ = _espace(client, monkeypatch, "Illimité")
    client.get("/app/videos")
    pipeline.HANDLERS["chaines"]({"account_id": acc})
    with db.session() as s:
        compte = s.get(Account, acc)
        assert billing.unlimited(compte) is False
        compte.settings = {**compte.settings, "heures_illimitees": True}
    page = html.unescape(client.get("/app/videos").text)
    assert "sans plafond pour cet espace" in page and "sur 5 h" not in page
    client.post("/app/videos/importer", data={"action": "tout"}, follow_redirects=False)
    monkeypatch.setattr(beta, "video_channel", lambda url: {
        "extractor": "twitchvod" if "twitch.tv" in url else "youtube", "uploader_id": "sukoplay", "channel_id": CHAINE,
        "uploader": "SuKoPlay", "title": "Trois heures " + url[-4:], "duration": 10800.0, "timestamp": None,
        "id": url.rsplit("/", 1)[-1].replace("watch?v=", "")})
    with db.session() as s:
        demande = s.query(Job).filter_by(kind="chaines_import").one()
    pipeline.HANDLERS["chaines_import"](demande.payload)
    with db.session() as s:                                                    # 12 h pour un essai de 5 h : tout passe
        assert s.query(Source).filter_by(account_id=acc).count() == 4
    page = html.unescape(client.get("/app/videos").text)
    assert "4 vidéos sur 4 ajoutées" in page and "refusée" not in page


def test_deux_videos_au_plus_en_cours_par_espace_et_un_meme_live_une_seule_fois(env, monkeypatch):
    from datetime import timedelta

    import pytest

    from voilaclip import db, jobs, pipeline
    from voilaclip.integrations import download
    from voilaclip.models import Account, Source, now
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("rien ne doit être téléchargé"))
    with db.session() as s:
        compte = Account(name="File")
        s.add(compte)
        s.flush()
        ids = []
        for i, (titre, duree, fichier, etat) in enumerate((
                ("Live A", 7200, "comptes/x/a/source.mp4", "analyzing"),      # deux vidéos déjà en cours
                ("Live B", 7200, "comptes/x/b/source.mp4", "queued"),
                ("Live C", 7200, "", "queued"),                               # la troisième attend
                ("Live fini", 3600, "comptes/x/d/source.mp4", "ready"),       # une vidéo finie ne compte pas
                ("live  a", 7230, "", "queued"))):                            # le même live que A (0,4 % d'écart)
            src = Source(account_id=compte.id, kind="youtube", title=titre, status=etat, duration=duree, file_path=fichier,
                         original_url=f"https://www.youtube.com/watch?v=aaaaaaaaaa{i}", external_id=f"aaaaaaaaaa{i}",
                         created_at=now() + timedelta(seconds=i))
            s.add(src)
            s.flush()
            ids.append(src.id)
    with pytest.raises(jobs.Later) as attente:
        pipeline.ingest({"source_id": ids[2]})
    assert attente.value.delay == timedelta(minutes=5)
    with db.session() as s:
        assert s.get(Source, ids[2]).status == "queued" and "attend son tour" in s.get(Source, ids[2]).error
    # le même live que A, arrivé par « Importer les nouvelles vidéos » : retiré sans bruit, jamais « en échec » —
    # mais seulement quand les deux débuts de live sont connus (relecture du 15/11 : jamais sur le seul titre)
    with db.session() as s:
        s.get(Source, ids[4]).import_mode = "lot"
    with pytest.raises(jobs.Later):
        pipeline.ingest({"source_id": ids[4]})                       # sans date : gardée, elle attend son tour
    with db.session() as s:
        debut = now() - timedelta(days=2)
        for i, ecart in ((0, 0), (4, 20)):
            s.get(Source, ids[i]).recorded_at = debut + timedelta(seconds=ecart)
            s.get(Source, ids[i]).recorded_kind = "live"
    assert pipeline.ingest({"source_id": ids[4]}) is None
    with db.session() as s:
        assert s.get(Source, ids[4]) is None


def test_la_place_se_libere_sur_les_videos_finies_importees_par_lien(env, monkeypatch):
    import dataclasses
    import shutil
    from collections import namedtuple

    from voilaclip import config, db, pipeline, storage
    from voilaclip.models import Account, Moment, Short, Source
    Usage = namedtuple("Usage", "total used free")
    libre = {"go": 20}
    monkeypatch.setattr(shutil, "disk_usage", lambda chemin: Usage(100 * 1024 ** 3, 0, libre["go"] * 1024 ** 3))
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, min_free_gb=15))
    retirees = []
    monkeypatch.setattr(storage, "remove_source_files", lambda acc, sid, keep_outputs=True: (retirees.append(sid), libre.update(go=libre["go"] + 4)))
    with db.session() as s:
        compte = Account(name="Place")
        s.add(compte)
        s.flush()
        ids = {}
        for cle, kind, etat in (("vieille", "youtube", "ready"), ("montage", "twitch_vod", "ready"),
                                ("envoyee", "upload", "ready"), ("en_cours", "youtube", "analyzing"), ("recente", "youtube", "ready")):
            src = Source(account_id=compte.id, kind=kind, title=cle, status=etat, duration=3600, file_path=f"comptes/x/{cle}/source.mp4")
            s.add(src)
            s.flush()
            ids[cle] = src.id
        moment = Moment(account_id=compte.id, source_id=ids["montage"], start=10, end=40, peak=30, labels=[], score=1.0,
                        auto_start=10, auto_end=40)
        s.add(moment)
        s.flush()
        s.add(Short(account_id=compte.id, source_id=ids["montage"], moment_id=moment.id, status="rendering",
                    title="en montage"))
    if storage.objet():
        # Rangement « objet » (VC_TESTS_STOCKAGE=objet) : rien n'est perdu ni à réimporter. La place se fait en
        # retirant du DISQUE (le cache) ce qui est sûrement rangé dans le stockage objet : aucune vidéo n'est dite
        # « allégée », aucun chemin n'est effacé en base (détail : tests/test_stockage.py).
        import os
        import time
        fichier = storage.source_dir(compte.id, ids["vieille"]) / "source.mp4"
        fichier.write_bytes(b"v" * 1000)
        vieux = time.time() - 3 * 3600
        os.utime(fichier, (vieux, vieux))
        storage.publier(fichier)
        os.utime(fichier, ns=(int(vieux * 1e9), fichier.stat().st_mtime_ns))     # dernier usage : il y a trois heures
        assert pipeline.liberer_place() == 1 and retirees == []
        assert not fichier.exists() and storage.existe(storage.rel(fichier))       # hors du cache, toujours rangé
        with db.session() as s:
            assert all(s.get(Source, i).purged_at is None and s.get(Source, i).file_path for i in ids.values())
        return
    assert pipeline.liberer_place() == 2                       # 20 Go libres pour un seuil de 25 : deux vidéos suffisent
    assert retirees == [ids["vieille"], ids["recente"]]        # ni le fichier envoyé, ni la vidéo en cours, ni celle en montage
    with db.session() as s:
        assert s.get(Source, ids["vieille"]).file_path == "" and s.get(Source, ids["vieille"]).purged_at is not None
        assert s.get(Source, ids["envoyee"]).file_path != "" and s.get(Source, ids["montage"]).purged_at is None
    assert pipeline.liberer_place() == 0                       # 28 Go libres : plus rien à retirer


def test_le_worker_des_taches_courtes_ne_prend_pas_les_longues(env):
    from voilaclip import db, jobs
    with db.session() as s:
        for kind in ("ingest", "analyze", "posts", "render"):
            jobs.enqueue(s, kind, {})
    assert jobs.LONGUES == ("ingest", "analyze")
    prises = [jobs.claim("court", sauf=list(jobs.LONGUES)).kind for _ in range(2)]
    assert prises == ["posts", "render"] and jobs.claim("court", sauf=list(jobs.LONGUES)) is None
    assert [jobs.claim("long", kinds=list(jobs.LONGUES)).kind for _ in range(2)] == ["ingest", "analyze"]
