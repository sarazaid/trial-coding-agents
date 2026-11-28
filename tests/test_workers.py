"""Plusieurs workers de montage (demande du 15/11 : « parallélisons ou accélérons le montage »).

Depuis que l'analyse est rapide, c'est le montage qui fait attendre : le conteneur lance plusieurs workers de
montage, et la fin d'un montage ne doit plus dépendre de l'ordre dans lequel deux workers finissent."""
import pytest


@pytest.mark.parametrize(("env", "attendu"), [
    ({}, [("--kinds", "ingest,analyze"), ("--kinds", "render"), ("--kinds", "render"),
          ("--sauf", "ingest,analyze,render")]),
    ({"WORKERS_MONTAGE": "3", "WORKERS_LONGS": "2"},
     [("--kinds", "ingest,analyze")] * 2 + [("--kinds", "render")] * 3 + [("--sauf", "ingest,analyze,render")]),
    # sans worker de montage dédié, celui du reste monte aussi : comme avant
    ({"WORKERS_MONTAGE": "0"}, [("--kinds", "ingest,analyze"), ("--sauf", "ingest,analyze")]),
    # valeurs illisibles ou démesurées : le défaut, puis le plafond
    ({"WORKERS_MONTAGE": "beaucoup", "WORKERS_LONGS": "-4"},
     [("--kinds", "render")] * 2 + [("--sauf", "ingest,analyze,render")]),
    ({"WORKERS_MONTAGE": "500", "WORKERS_LONGS": "0"}, [("--kinds", "render")] * 8 + [("--sauf", "ingest,analyze,render")]),
])
def test_le_conteneur_lance_ses_workers_par_famille(monkeypatch, env, attendu):
    from voilaclip import serve
    for nom in ("WORKERS_MONTAGE", "WORKERS_LONGS"):
        monkeypatch.delenv(nom, raising=False)
    for nom, valeur in env.items():
        monkeypatch.setenv(nom, valeur)
    assert serve.plan() == attendu


def test_toute_tache_a_un_worker_et_un_seul_genre_de_worker(monkeypatch):
    """Aucun type de tâche n'est oublié par le découpage en familles, ni pris par deux familles."""
    from voilaclip import pipeline, serve
    monkeypatch.delenv("WORKERS_MONTAGE", raising=False)
    monkeypatch.delenv("WORKERS_LONGS", raising=False)
    familles = {options for options in serve.plan()}
    for kind in pipeline.HANDLERS:
        prises = [o for o in familles if (o[0] == "--kinds" and kind in o[1].split(","))
                  or (o[0] == "--sauf" and kind not in o[1].split(","))]
        assert len(prises) == 1, (kind, prises)


def _video(s, etats):
    from voilaclip.models import Account, Moment, Short, Source
    compte = Account(name="Montage")
    s.add(compte)
    s.flush()
    src = Source(account_id=compte.id, kind="upload", title="Live", status="rendering", duration=600, progress=0.8)
    s.add(src)
    s.flush()
    for etat in etats:
        m = Moment(account_id=compte.id, source_id=src.id, start=10, end=40, peak=30, labels=[], score=1.0)
        s.add(m)
        s.flush()
        s.add(Short(account_id=compte.id, source_id=src.id, moment_id=m.id, status=etat, title=etat))
    return src.id


def test_une_video_restee_en_montage_sans_short_en_attente_est_dite_prete(env, monkeypatch):
    from voilaclip import db, pipeline, revenueos
    from voilaclip.models import Source
    monkeypatch.setattr(revenueos, "notify_shorts_ready", lambda s, src: None)
    with db.session() as s:
        finie = _video(s, ["ready", "ready", "rejected"])          # ses montages sont finis, elle est restée « en montage »
        en_cours = _video(s, ["ready", "rendering"])
        en_file = _video(s, ["queued"])
    assert pipeline.videos_finies() == 1
    with db.session() as s:
        assert (s.get(Source, finie).status, s.get(Source, finie).progress) == ("ready", 1.0)
        assert s.get(Source, en_cours).status == "rendering" and s.get(Source, en_file).status == "rendering"
    assert pipeline.videos_finies() == 0


def test_le_son_d_une_video_n_est_jamais_lu_a_moitie_ecrit_par_un_autre_montage(env, monkeypatch, tmp_path):
    """Deux montages de la même vidéo peuvent demander le son en même temps : il s'écrit à côté, puis d'un coup."""
    from voilaclip import pipeline, storage
    from voilaclip.media import ffmpeg
    vus = []

    def extraire(path, sortie):
        vus.append(sortie.name)
        assert not (sortie.parent / "audio.pcm").exists()        # rien de visible tant que ce n'est pas fini
        sortie.write_bytes(b"\x01\x00" * 8)
    monkeypatch.setattr(ffmpeg, "extract_pcm", extraire)
    pcm = pipeline._pcm_of("compte", "video", tmp_path / "source.mp4")
    dossier = storage.work_dir("compte", "video", "analyse")
    assert len(pcm) == 8 and vus[0].endswith(".partiel") and sorted(p.name for p in dossier.iterdir()) == ["audio.pcm"]
    pipeline._pcm_of("compte", "video", tmp_path / "source.mp4")
    assert len(vus) == 1                                           # déjà là : pas extrait deux fois


def test_la_video_la_plus_courte_de_l_espace_passe_d_abord(env, monkeypatch):
    """52 vidéos attendaient derrière deux lives de quatre heures : quand une place se libère, la plus courte passe."""
    from datetime import timedelta

    from voilaclip import db, jobs, pipeline, services
    from voilaclip.integrations import download
    from voilaclip.models import Account, Job, Source, now
    recuperees = []

    def fausse_recuperation(url, out, progress=None, **k):
        recuperees.append(url)
        raise download.DownloadError("arrêt du test après le choix de la vidéo")
    monkeypatch.setattr(download, "fetch", fausse_recuperation)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    with db.session() as s:
        compte = Account(name="File")
        s.add(compte)
        s.flush()
        ids = {}
        for nom, duree, quand in (("longue", 4 * 3600, 0), ("moyenne", 3600, 1), ("courte", 600, 2), ("voisine", 3.5 * 3600, 3)):
            src = Source(account_id=compte.id, kind="youtube", title=nom, status="queued", duration=duree,
                         original_url=f"https://www.youtube.com/watch?v={nom:_<11}"[:43], external_id=f"{nom:_<11}"[:11],
                         created_at=now() + timedelta(seconds=quand))
            s.add(src)
            s.flush()
            ids[nom] = src.id
            jobs.enqueue(s, "ingest", {"source_id": src.id}, account_id=compte.id, dedup_key=f"ingest:{src.id}",
                         run_after=now() + timedelta(minutes=5))
    # la longue arrive la première sur la place libre : elle cède à la plus courte, dont la tâche est avancée
    with pytest.raises(jobs.Later) as attente:
        pipeline.ingest({"source_id": ids["longue"]})
    assert attente.value.delay == timedelta(minutes=2) and "plus courte" in str(attente.value) and recuperees == []
    with db.session() as s:
        avancee = s.query(Job).filter_by(dedup_key=f"ingest:{ids['courte']}").one()
        assert jobs.utc(avancee.run_after) <= now() + timedelta(seconds=1)
        assert jobs.utc(s.query(Job).filter_by(dedup_key=f"ingest:{ids['moyenne']}").one().run_after) > now() + timedelta(minutes=4)
    # la moyenne cède aussi ; la courte, elle, part
    with pytest.raises(jobs.Later):
        pipeline.ingest({"source_id": ids["moyenne"]})
    with pytest.raises(download.DownloadError):
        pipeline.ingest({"source_id": ids["courte"]})
    assert len(recuperees) == 1 and "courte" in recuperees[0]
    # deux vidéos de durées voisines ne se cèdent pas le tour (la longue reste devant « voisine », 3 h 30 contre 4 h)
    with db.session() as s:
        for nom in ("courte", "moyenne"):
            s.get(Source, ids[nom]).status = "ready"
    with pytest.raises(download.DownloadError):
        pipeline.ingest({"source_id": ids["longue"]})
    # les vidéos d'un autre espace ne comptent pas
    assert pipeline._plus_courte_en_attente("autre-espace", ids["longue"]) == ""


def test_a_l_arret_du_conteneur_la_tache_en_cours_est_rendue_tout_de_suite(env, monkeypatch, caplog):
    """Un déploiement laissait la tâche en cours verrouillée dix minutes : le worker la rend à la réception du
    signal, sans dérouler le calcul en cours (une analyse attend des groupes de fils : essai réel du 16/11)."""
    import logging
    import os

    from voilaclip import db, jobs, pipeline, worker
    from voilaclip.models import Job
    sorties = []
    monkeypatch.setattr(os, "_exit", lambda code: (sorties.append(code), (_ for _ in ()).throw(SystemExit(code)))[1])
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)       # aucun gestionnaire posé pendant les tests
    monkeypatch.setattr(worker, "_moi", "w")

    def interrompue(payload):
        worker._sur_arret(15, None)                    # le signal tombe au milieu de la tâche
    monkeypatch.setitem(pipeline.HANDLERS, "longue", interrompue)
    with db.session() as s:
        job_id = jobs.enqueue(s, "longue", {}).id
        autre = jobs.enqueue(s, "longue", {})
        autre.status, autre.locked_by, autre.locked_at = "running", "un-autre-worker", jobs.now()
        autre_id = autre.id
    with caplog.at_level(logging.INFO, logger="voilaclip.worker"), pytest.raises(SystemExit):
        worker.run_one("w", ["longue"])
    assert sorties == [0] and "1 tâche(s) rendue(s) à la file" in caplog.text
    with db.session() as s:
        job, voisine = s.get(Job, job_id), s.get(Job, autre_id)
        assert (job.status, job.attempts, job.locked_by) == ("queued", 0, "") and jobs.utc(job.run_after) <= jobs.now()
        assert (voisine.status, voisine.locked_by) == ("running", "un-autre-worker")      # jamais la tâche d'un autre
    # elle repart aussitôt, sur le worker suivant
    monkeypatch.setitem(pipeline.HANDLERS, "longue", lambda payload: None)
    assert worker.run_one("w2", ["longue"])
    with db.session() as s:
        assert s.get(Job, job_id).status == "done"
    assert jobs.release(job_id) is False              # une tâche finie ne se rend pas
    assert jobs.STALE_AFTER.total_seconds() <= 300    # et un worker tué net ne bloque pas sa tâche plus de cinq minutes


def test_l_arret_sort_meme_si_la_base_ne_repond_plus(env, monkeypatch, caplog):
    """La remise est bornée dans le temps et ne lève jamais : le worker sort, le verrou périmé prendra le relais."""
    import logging
    import os

    from voilaclip import jobs, worker
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(worker, "_moi", "w")
    monkeypatch.setattr(jobs, "release_all", lambda worker_id: (_ for _ in ()).throw(RuntimeError("base partie")))
    with caplog.at_level(logging.INFO, logger="voilaclip.worker"), pytest.raises(SystemExit):
        worker._sur_arret(15, None)
    assert "tâche non rendue (RuntimeError)" in caplog.text


def test_le_site_transmet_l_arret_a_ses_workers(monkeypatch):
    """Docker ne prévient que le premier processus du conteneur : le site relaie aux workers, et n'en relance plus."""
    from voilaclip import serve

    class Faux:
        def __init__(self):
            self.signaux, self.attendu = 0, 0

        pid = 4242

        def terminate(self):
            self.signaux += 1

        def wait(self, timeout=None):
            self.attendu += 1
            return 0
    a, b = Faux(), Faux()
    monkeypatch.setattr(serve, "_workers", [a, b])
    serve._arret.clear()
    try:
        # dès le signal, sans attendre la fermeture du site : les workers rendent leurs tâches pendant ce temps
        assert serve.prevenir_les_workers() == [a, b]
        assert (a.signaux, b.signaux, a.attendu, b.attendu) == (1, 1, 0, 0) and serve._arret.is_set()
        # puis le site leur laisse quelques secondes pour sortir : aucun n'est resté en vie
        assert serve.arreter_les_workers(attente=0.2) == 0
        assert (a.attendu, b.attendu) == (1, 1)
    finally:
        serve._arret.clear()


def test_le_site_previent_ses_workers_des_le_signal(monkeypatch):
    """Le serveur web relaie l'arrêt AVANT de se fermer lui-même (jusqu'à 3 s), pas après."""
    import uvicorn

    from voilaclip import serve
    ordre = []
    monkeypatch.setattr(serve, "prevenir_les_workers", lambda: ordre.append("workers prévenus") or [])
    monkeypatch.setattr(uvicorn.Server, "handle_exit", lambda self, sig, frame: ordre.append("site arrêté"))
    site = serve._Site(uvicorn.Config("voilaclip.web.app:app"))
    site.handle_exit(15, None)
    assert ordre == ["workers prévenus", "site arrêté"]


def test_les_videos_en_attente_importees_avant_le_lot_reprennent_le_mode_lot(env):
    """Le même live attendait deux fois dans la file (YouTube et Twitch) : sans mode d'import, jamais écarté."""
    from datetime import UTC, datetime, timedelta

    from voilaclip import db, models_import
    from voilaclip.models import Account, Moment, Short, Source
    avant = datetime(2026, 11, 15, 15, 0, tzinfo=UTC)
    with db.session() as s:
        compte = Account(name="Anciens")
        s.add(compte)
        s.flush()
        ids = {}
        for nom, champs in (("attente", {}), ("choisie", {"import_mode": "choix"}), ("recuperee", {"file_path": "comptes/x/y/source.mp4"}),
                            ("prete", {"status": "ready"}), ("envoyee", {"kind": "upload"}),
                            ("recente", {"created_at": datetime(2026, 11, 17, tzinfo=UTC)}), ("avec_short", {})):
            src = Source(**{"account_id": compte.id, "kind": "youtube", "title": nom, "status": "queued", "duration": 600,
                            "created_at": avant + timedelta(seconds=len(ids)), **champs})
            s.add(src)
            s.flush()
            ids[nom] = src.id
        m = Moment(account_id=compte.id, source_id=ids["avec_short"], start=1, end=20, peak=10, labels=[], score=1.0)
        s.add(m)
        s.flush()
        s.add(Short(account_id=compte.id, source_id=ids["avec_short"], moment_id=m.id, status="ready", title="gardé"))
    with db.session() as s:
        assert models_import.les_anciens_imports_en_attente_sont_des_lots(s) == 1
    with db.session() as s:
        modes = {nom: s.get(Source, i).import_mode for nom, i in ids.items()}
    assert modes == {"attente": "lot", "choisie": "choix", "recuperee": None, "prete": None, "envoyee": None,
                     "recente": None, "avec_short": None}
    with db.session() as s:
        assert models_import.les_anciens_imports_en_attente_sont_des_lots(s) == 0          # rejouée : plus rien


REFUS_YOUTUBE = ("téléchargement impossible : [youtube] 7TLoQj9p8YE: Downloading webpage | WARNING: [youtube] No title found "
                 "in player responses | ERROR: [youtube] 7TLoQj9p8YE: Sign in to confirm you’re not a bot. This helps "
                 "protect our community. Use --cookies-from-browser or --cookies for the authentication.")


def test_un_refus_de_youtube_met_ses_videos_en_pause_sans_les_mettre_en_echec(env, monkeypatch):
    """16/11, en production : après des récupérations rapprochées, YouTube a répondu « Sign in to confirm you're not a
    bot » à toutes les suivantes ; chaque refus brûlait un essai et les vidéos finissaient « en échec »."""
    from datetime import timedelta

    from voilaclip import db, jobs, pipeline, services
    from voilaclip.integrations import download
    from voilaclip.models import Account, Source, now
    from voilaclip.web import deps
    assert download.refus_du_reseau(REFUS_YOUTUBE) and download.refus_du_reseau("ERROR: HTTP Error 429: Too Many Requests")
    assert not download.refus_du_reseau("téléchargement impossible : ERROR: Video unavailable. This video is private")
    demandees = []

    def recuperation(url, out, progress=None, **k):
        demandees.append(url)
        if "youtube" in url:
            raise download.DownloadError(REFUS_YOUTUBE)
        raise download.DownloadError("arrêt du test : la VOD Twitch est bien partie")
    monkeypatch.setattr(download, "fetch", recuperation)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    from voilaclip import reseau
    with db.session() as s:
        compte = Account(name="Refus")
        s.add(compte)
        s.flush()
        ids = {}
        for nom, kind, duree in (("yt-courte", "youtube", 600), ("yt-longue", "youtube", 7200), ("vod", "twitch_vod", 9000)):
            adresse = (f"https://www.youtube.com/watch?v={nom:_<11}"[:43] if kind == "youtube"
                       else "https://www.twitch.tv/videos/2900000001")
            src = Source(account_id=compte.id, kind=kind, title=nom, status="queued", duration=duree, original_url=adresse,
                         external_id=nom, created_at=now() + timedelta(seconds=len(ids)))
            s.add(src)
            s.flush()
            ids[nom] = src.id
            jobs.enqueue(s, "ingest", {"source_id": src.id}, account_id=compte.id, dedup_key=f"ingest:{src.id}")
    assert pipeline.pause_youtube() == 0
    # 1. la première vidéo YouTube essuie le refus : ce n'est pas un échec, elle attend (aucun essai compté)
    with pytest.raises(jobs.Later) as attente:
        pipeline.ingest({"source_id": ids["yt-courte"]})
    assert attente.value.delay == pipeline.PAUSE_YOUTUBE and len(demandees) == 1
    assert 0 < pipeline.pause_youtube() <= pipeline.PAUSE_YOUTUBE.total_seconds()
    with db.session() as s:
        src = s.get(Source, ids["yt-courte"])
        assert (src.status, src.error, src.file_path) == ("queued", pipeline.EN_ATTENTE_DU_RESEAU, "")
    # 2. les autres vidéos YouTube n'essaient même pas pendant la pause
    with pytest.raises(jobs.Later) as attente:
        pipeline.ingest({"source_id": ids["yt-longue"]})
    assert len(demandees) == 1 and timedelta(minutes=40) < attente.value.delay <= pipeline.PAUSE_YOUTUBE + timedelta(seconds=20)
    # 3. une VOD Twitch part, sans céder le tour à la vidéo YouTube plus courte qui attend la fin de la pause
    with pytest.raises(download.DownloadError, match="VOD Twitch"):
        pipeline.ingest({"source_id": ids["vod"]})
    assert len(demandees) == 2 and "twitch.tv" in demandees[1]
    # 4. la pause finie, YouTube est retenté (la pause est tenue en base : voilaclip/reseau.py)
    reseau.fin_du_refus()
    with db.session() as s:
        s.get(Source, ids["vod"]).status = "failed"
    with pytest.raises(jobs.Later):
        pipeline.ingest({"source_id": ids["yt-courte"]})
    assert len(demandees) == 3
    reseau.fin_du_refus()
    # 5. le message gardé se lit dans les six langues
    lus = {langue: deps.erreur(pipeline.EN_ATTENTE_DU_RESEAU, langue) for langue in ("fr", "en", "es", "de", "it", "pt")}
    assert lus["fr"] == pipeline.EN_ATTENTE_DU_RESEAU and len(set(lus.values())) == 6 and all("YouTube" in t for t in lus.values())


def test_les_videos_mises_en_echec_par_le_refus_de_youtube_repartent(env, monkeypatch):
    from datetime import datetime, timedelta

    from voilaclip import db, jobs, models_import, pipeline
    from voilaclip.models import Account, Job, Source
    limite = datetime.fromisoformat(models_import.REFUS_YOUTUBE_JUSQU_AU)
    monkeypatch.setattr(jobs, "now", lambda: limite - timedelta(hours=2))
    with db.session() as s:
        compte = Account(name="Reprise")
        s.add(compte)
        s.flush()
        ids = {}
        for nom, champs in (("refusee", {}), ("twitch", {"kind": "twitch_vod"}), ("avec_fichier", {"file_path": "comptes/x/y/source.mp4"}),
                            ("autre_motif", {"error": "vidéo trop longue (12 h maximum)"}), ("prete", {"status": "ready", "error": ""})):
            src = Source(**{"account_id": compte.id, "kind": "youtube", "title": nom, "status": "failed", "duration": 600,
                            "error": pipeline.FAILURE_MESSAGES["ingest"], **champs})
            s.add(src)
            s.flush()
            ids[nom] = src.id
            # la tâche de chaque vidéo a échoué cette nuit sur le refus de YouTube (seules celles-là repartent)
            s.add(Job(kind="ingest", payload={"source_id": src.id}, status="failed", attempts=3,
                      error="DownloadError: " + REFUS_YOUTUBE, finished_at=limite - timedelta(hours=7),
                      run_after=limite - timedelta(hours=7)))
    with db.session() as s:
        assert models_import.les_videos_refusees_par_youtube_repartent(s) == 1
    with db.session() as s:
        src = s.get(Source, ids["refusee"])
        assert (src.status, src.error) == ("queued", "")
        assert s.query(Job).filter_by(kind="ingest", status="queued").count() == 1
        assert {s.get(Source, ids[n]).status for n in ("twitch", "avec_fichier", "autre_motif")} == {"failed"}
        assert models_import.les_videos_refusees_par_youtube_repartent(s) == 0           # rejouée : plus rien
    # passé la date, la reprise ne fait plus rien (une vidéo qui échoue pour une vraie raison ne repart pas en boucle)
    monkeypatch.setattr(jobs, "now", lambda: limite + timedelta(minutes=1))
    with db.session() as s:
        s.get(Source, ids["refusee"]).status, s.get(Source, ids["refusee"]).error = "failed", pipeline.FAILURE_MESSAGES["ingest"]
    with db.session() as s:
        assert models_import.les_videos_refusees_par_youtube_repartent(s) == 0
