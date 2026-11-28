"""Relecture du 16/11/2026 des correctifs livrés en production dans la nuit (3414dcc..5c6a111).

Chaque test reproduit un défaut trouvé à la relecture : il échoue sur 5c6a111 et passe avec le correctif.
Aucun appel réseau : yt-dlp, téléchargements et lectures de métadonnées sont remplacés."""
from __future__ import annotations

import contextlib
import logging
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

REFUS_ROBOT = ("téléchargement impossible : [youtube] 7TLoQj9p8YE: Downloading webpage | ERROR: [youtube] 7TLoQj9p8YE: "
               "Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies for the authentication.")
REFUS_DEBIT = ("ERROR: [youtube] 7TLoQj9p8YE: This content isn’t available, try again later. The current session has "
               "been rate-limited by YouTube for up to an hour.")
AGE = ("téléchargement impossible : ERROR: [youtube] 7TLoQj9p8YE: Sign in to confirm your age. This video may be "
       "inappropriate for some users. Use --cookies-from-browser or --cookies for the authentication.")
PRIVEE = "téléchargement impossible : ERROR: [youtube] 7TLoQj9p8YE: Private video. Sign in if you've been granted access"


def _compte(s, nom="Relecture", **reglages):
    from voilaclip.models import Account
    compte = Account(name=nom, settings=reglages or {})
    s.add(compte)
    s.flush()
    return compte


def _source(s, compte_id, kind="youtube", **champs):
    from voilaclip.models import Source
    ident = champs.pop("external_id", "aaaaaaaaa01" if kind == "youtube" else "2899904235")
    url = (f"https://www.youtube.com/watch?v={ident}" if kind == "youtube"
           else f"https://www.twitch.tv/videos/{ident.lstrip('v')}")
    src = Source(account_id=compte_id, kind=kind, external_id=ident, original_url=url,
                 **{"status": "queued", "duration": 3600.0, "title": ident, **champs})
    s.add(src)
    s.flush()
    return src


@pytest.fixture()
def sans_pause():
    """Chaque test part sans pause YouTube et la referme en sortant."""
    yield
    from voilaclip import reseau
    with contextlib.suppress(Exception):      # base déjà fermée
        reseau.fin_du_refus()


# ======================================================================= 1. arrêt propre et verrous

def test_un_worker_dont_le_verrou_a_perime_ne_dit_pas_faite_la_tache_qu_un_autre_a_reprise(env, monkeypatch):
    """Base injoignable plus de 4 min pendant une tâche : le verrou du worker A périme, B la reprend. Quand A finit,
    il ne doit ni la dire « faite » (B la fait encore), ni libérer sa clé de dédoublonnage (une troisième copie
    pourrait alors être mise en file)."""
    from voilaclip import db, jobs, pipeline, worker
    from voilaclip.models import Job
    with db.session() as s:
        job_id = jobs.enqueue(s, "longue", {}, dedup_key="longue:1").id
    pris = {}

    def longue(payload):
        with db.session() as s:
            s.get(Job, job_id).locked_at = jobs.now() - timedelta(minutes=5)
        pris["b"] = jobs.claim("B", ["longue"])
    monkeypatch.setitem(pipeline.HANDLERS, "longue", longue)
    assert worker.run_one("A", ["longue"])
    assert pris["b"] is not None and pris["b"].id == job_id
    with db.session() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.locked_by, job.dedup_key) == ("running", "B", "longue:1")


def test_l_echec_du_worker_perime_ne_met_pas_en_echec_la_tache_reprise(env, monkeypatch):
    """Même course, mais A échoue (définitivement) : la vidéo ne doit pas être dite « en échec » au streamer
    pendant que B la traite."""
    from voilaclip import db, jobs, pipeline, worker
    from voilaclip.models import Job
    with db.session() as s:
        job_id = jobs.enqueue(s, "longue", {"source_id": "x"}, max_attempts=1).id
    annonces = []
    monkeypatch.setattr(pipeline, "on_failure", lambda kind, payload, message: annonces.append(message))

    def longue(payload):
        with db.session() as s:
            s.get(Job, job_id).locked_at = jobs.now() - timedelta(minutes=5)
        assert jobs.claim("B", ["longue"]) is not None
        raise jobs.Permanent("panne chez A")
    monkeypatch.setitem(pipeline.HANDLERS, "longue", longue)
    worker.run_one("A", ["longue"])
    assert annonces == []
    with db.session() as s:
        assert (s.get(Job, job_id).status, s.get(Job, job_id).locked_by) == ("running", "B")


def test_le_signe_de_vie_reprend_une_tache_perimee_que_personne_n_a_prise_et_dit_quand_elle_est_perdue(env):
    from voilaclip import db, jobs
    from voilaclip.models import Job
    with db.session() as s:
        job_id = jobs.enqueue(s, "longue", {}).id
    assert jobs.claim("A", ["longue"]).id == job_id
    with db.session() as s:
        s.get(Job, job_id).locked_at = jobs.now() - timedelta(minutes=5)
    assert jobs.claim("court", ["autre"]) is None           # n'importe quel worker remet les verrous périmés en file
    with db.session() as s:
        assert s.get(Job, job_id).status == "queued"
    # personne ne l'a reprise : A, toujours dessus, la reprend à son compte sans recommencer
    assert jobs.heartbeat(job_id, "A") is True
    with db.session() as s:
        assert (s.get(Job, job_id).status, s.get(Job, job_id).locked_by) == ("running", "A")
    # périmée de nouveau, et cette fois B la prend : A apprend qu'elle n'est plus à lui
    with db.session() as s:
        s.get(Job, job_id).locked_at = jobs.now() - timedelta(minutes=5)
    assert jobs.claim("B", ["longue"]).id == job_id
    assert jobs.heartbeat(job_id, "A") is False
    assert jobs.release(job_id, "A") is False               # et il ne rend pas la tâche d'un autre
    with db.session() as s:
        assert (s.get(Job, job_id).status, s.get(Job, job_id).locked_by) == ("running", "B")


def test_le_worker_s_arrete_quand_un_autre_a_repris_sa_tache(env, monkeypatch):
    """Deux exécutions de la même tâche écriraient les mêmes fichiers (deux montages dans le même p0.mp4) : le
    worker qui a perdu sa tâche s'arrête net."""
    from voilaclip import db, jobs, pipeline, worker
    from voilaclip.models import Job
    monkeypatch.setattr(worker, "BATTEMENT", 0.05)
    sorties = []
    monkeypatch.setattr(worker.os, "_exit", lambda code: sorties.append(code))
    monkeypatch.setattr(worker.logging, "shutdown", lambda: None)
    with db.session() as s:
        job_id = jobs.enqueue(s, "render", {"short_id": "x"}).id

    def montage(payload):
        with db.session() as s:
            s.get(Job, job_id).locked_at = jobs.now() - timedelta(minutes=5)
        assert jobs.claim("B", ["render"]) is not None
        limite = time.monotonic() + 3
        while not sorties and time.monotonic() < limite:
            time.sleep(0.02)
    monkeypatch.setitem(pipeline.HANDLERS, "render", montage)
    worker.run_one("A", ["render"])
    assert sorties[:1] == [1]
    with db.session() as s:
        assert s.get(Job, job_id).locked_by == "B"


def test_un_site_qui_ne_demarre_pas_n_abandonne_pas_un_worker_en_cours_de_lancement(monkeypatch):
    """Essai réel du 16/11 : port déjà pris, le site sortait (code 3) avant que ses workers, encore en cours de
    lancement, ne soient dans la liste à prévenir — quatre workers orphelins."""
    import threading

    from voilaclip import serve

    class Faux:
        pid = 4343

        def __init__(self):
            self.fin = threading.Event()

        def terminate(self):
            self.fin.set()

        def wait(self, timeout=None):
            if not self.fin.wait(timeout):
                raise serve.subprocess.TimeoutExpired("worker", timeout)
            return 0
    lances = []

    def lancement(cmd, **kw):
        time.sleep(0.3)                     # fork, import… : le worker n'existe pas encore
        lances.append(Faux())
        return lances[-1]
    monkeypatch.setattr(serve.subprocess, "Popen", lancement)
    monkeypatch.setattr(serve, "_workers", [])
    monkeypatch.setattr(serve, "_prevenus", set())
    monkeypatch.setattr(serve, "_fils", [])
    serve._arret.clear()
    try:
        fil = threading.Thread(target=serve._worker_loop, args=("--kinds", "render"), daemon=True)
        serve._fils.append(fil)
        fil.start()
        time.sleep(0.05)
        assert serve.arreter_les_workers(attente=2.0) == 0
        assert len(lances) == 1 and lances[0].fin.is_set() and not fil.is_alive()
    finally:
        serve._arret.clear()


def test_un_montage_rejoue_ne_touche_pas_a_un_short_deja_programme(env, monkeypatch):
    """Arrêt ou verrou périmé juste après « prêt » (et la publication automatique) : la tâche de montage repart.
    Elle remettait le short « en montage » et réécrivait sa vidéo pendant qu'une publication l'envoyait."""
    from voilaclip import db, pipeline
    from voilaclip.media import render
    from voilaclip.models import Moment, Short
    montes = []
    monkeypatch.setattr(render, "render", lambda *a, **k: montes.append(a))
    monkeypatch.setattr(render, "concat", lambda *a, **k: montes.append(a))
    with db.session() as s:
        compte = _compte(s)
        src = _source(s, compte.id, status="ready", file_path="")
        m = Moment(account_id=compte.id, source_id=src.id, start=1, end=20, peak=10, labels=[], score=1.0)
        s.add(m)
        s.flush()
        sh = Short(account_id=compte.id, source_id=src.id, moment_id=m.id, status="scheduled", video_path="x.mp4")
        s.add(sh)
        s.flush()
        short_id = sh.id
    with contextlib.suppress(Exception):      # sur 5c6a111, le montage repart puis échoue faute de fichier
        pipeline.render_short({"short_id": short_id})
    with db.session() as s:
        assert s.get(Short, short_id).status == "scheduled"
    assert montes == []


# ======================================================================= 5. fichier partiel

def test_un_fichier_laisse_par_une_recuperation_interrompue_n_est_pas_pris_pour_la_video(env, monkeypatch, sans_pause):
    """yt-dlp écrit directement dans source.mp4 (--no-part) : un worker arrêté au milieu (déploiement) laissait un
    morceau du live, que l'essai suivant prenait pour la vidéo entière (et analysait, sans erreur)."""
    from voilaclip import db, jeu, pipeline, services, storage
    from voilaclip.integrations import download
    monkeypatch.setattr(services, "disk_room", lambda: None)
    monkeypatch.setattr(jeu, "garder_chapitres", lambda source_id: None)
    with db.session() as s:
        compte = _compte(s)
        src = _source(s, compte.id, kind="twitch_vod", file_path="")
        ids = (compte.id, src.id)
    dossier = storage.source_dir(*ids)
    (dossier / "source.mp4").write_bytes(b"le debut du live seulement")
    (dossier / "source.mp4.ytdl").write_bytes(b"{}")
    vus = []

    def recuperation(url, out, progress=None, **k):
        vus.append(sorted(p.name for p in dossier.iterdir() if p.is_file()))
        raise download.DownloadError("arrêt du test : la récupération est relancée")
    monkeypatch.setattr(download, "fetch", recuperation)
    with pytest.raises(download.DownloadError, match="arrêt du test"):
        pipeline.ingest({"source_id": ids[1]})
    assert vus == [[]]                       # récupérée de nouveau, sans rien des restes de l'essai interrompu


# ======================================================================= 5. refus de YouTube

def test_une_video_limitee_par_l_age_ou_privee_n_est_pas_un_refus_du_reseau(env, monkeypatch, sans_pause):
    """« Sign in to confirm your age » était pris pour le contrôle anti-robot : la vidéo attendait pour toujours, et
    chacun de ses essais remettait TOUTES les vidéos YouTube en pause 45 min. Elle échoue maintenant tout de suite,
    avec un message vrai, sans pause."""
    from voilaclip import db, jobs, pipeline, services
    from voilaclip.integrations import download
    from voilaclip.models import Source
    assert download.refus_du_reseau(REFUS_ROBOT)                # apostrophe droite
    assert download.refus_du_reseau(REFUS_DEBIT)                # « This content isn’t available, try again later »
    assert not download.refus_du_reseau(AGE) and not download.refus_du_reseau(PRIVEE)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    for message in (AGE, PRIVEE):
        with db.session() as s:
            src_id = _source(s, _compte(s).id, file_path="").id

        def recuperation(url, out, progress=None, message=message, **k):
            raise download.DownloadError(message)
        monkeypatch.setattr(download, "fetch", recuperation)
        with pytest.raises(jobs.Permanent) as refus:
            pipeline.ingest({"source_id": src_id})
        assert str(refus.value) == pipeline.VIDEO_NON_PUBLIQUE and pipeline.pause_youtube() == 0
        pipeline.on_failure("ingest", {"source_id": src_id}, pipeline.public_message("ingest", refus.value))
        with db.session() as s:
            assert s.get(Source, src_id).error == pipeline.VIDEO_NON_PUBLIQUE
    from voilaclip.web import deps
    lus = {langue: deps.erreur(pipeline.VIDEO_NON_PUBLIQUE, langue) for langue in ("fr", "en", "es", "de", "it", "pt")}
    assert len(set(lus.values())) == 6 and all("YouTube" in t for t in lus.values())


def _yt_dlp_refuse(monkeypatch, module, lancees, message=REFUS_ROBOT):
    def run(cmd, **k):
        lancees.append(cmd[-1])
        return SimpleNamespace(returncode=1, stdout=b"", stderr=message.encode())
    monkeypatch.setattr(module.subprocess, "run", run)


def test_la_pause_youtube_vaut_pour_tous_les_lecteurs_et_tous_les_processus(env, monkeypatch, sans_pause):
    """La pause vivait dans la mémoire du worker des récupérations : le worker des tâches courtes (dates, listes,
    import automatique) et le site continuaient d'interroger YouTube pendant le refus. Un refus vu par une lecture
    de métadonnées met aussi les récupérations en pause ; pendant la pause, plus aucune lecture YouTube."""
    from voilaclip import beta, chaines, pipeline, reseau, services
    lancees = []
    _yt_dlp_refuse(monkeypatch, beta, lancees)
    _yt_dlp_refuse(monkeypatch, chaines, lancees)
    with pytest.raises(services.Refused):
        beta.video_channel("https://www.youtube.com/watch?v=aaaaaaaaa01")
    assert len(lancees) == 1 and pipeline.pause_youtube() > 0       # vue par la récupération : la base fait foi
    with pytest.raises(reseau.EnPause):
        beta.video_channel("https://www.youtube.com/watch?v=aaaaaaaaa02")
    with pytest.raises(reseau.EnPause):
        chaines.lire_liste("https://www.youtube.com/channel/UCo6e1fUdYC2-8mBw381DUXg/streams")
    assert len(lancees) == 1
    with pytest.raises(services.Refused):                           # Twitch continue
        beta.video_channel("https://www.twitch.tv/videos/2899904235")
    assert len(lancees) == 2 and "twitch" in lancees[-1]
    assert reseau.EnPause.maintenant().message("en").startswith("YouTube")


def test_une_lecture_en_pause_n_est_jamais_comptee_contre_la_video(env, monkeypatch, sans_pause):
    """Trois lectures en panne rendaient la date d'une vidéo « inconnue » pour toujours (la règle « même live » ne
    la voyait plus), et deux lectures en panne rangeaient un nouveau live parmi les « connues » de l'import
    automatique : il n'était JAMAIS importé. Un refus de YouTube n'est pas une panne de la vidéo."""
    from voilaclip import beta, chaines, dates, db, import_auto
    from voilaclip.models import Account, Source, now
    lancees = []
    _yt_dlp_refuse(monkeypatch, beta, lancees)
    _yt_dlp_refuse(monkeypatch, chaines, lancees)
    monkeypatch.setattr(dates, "lire_metadonnees", lambda url: beta.video_channel(url, timeout=1))
    with db.session() as s:
        compte = _compte(s, chaines={"youtube": ["UCo6e1fUdYC2-8mBw381DUXg"]},
                         import_auto={"actif": True, "depuis": (now() - timedelta(days=1)).isoformat(), "connues": []},
                         chaines_videos={"chaines": [{"reseau": "youtube", "nom": "YouTube", "videos": [
                             {"id": "bbbbbbbbb01", "titre": "Nouveau live", "duree": 3600.0, "le": ""}]}]})
        src_id = _source(s, compte.id, status="ready", recorded_kind=None).id
        compte_id = compte.id
    for _ in range(4):
        dates.rattraper({})
        import_auto.passer(compte_id)
    with db.session() as s:
        assert s.get(Source, src_id).recorded_kind is None              # ni « essai:n », ni « inconnu »
        garde = s.get(Account, compte_id).settings["import_auto"]
        assert "bbbbbbbbb01" not in (garde.get("connues") or []) and not garde.get("essais")
        assert s.get(Account, compte_id).settings["chaines_videos"]["chaines"][0]["videos"]   # liste gardée
    assert len(lancees) == 1                                             # une seule lecture : le premier refus


def test_au_bout_d_une_journee_de_refus_la_video_echoue_avec_la_verite(env, monkeypatch, sans_pause):
    """L'attente n'avait pas de fin : « Nouvel essai automatique dans l'heure » pour toujours."""
    from voilaclip import db, jobs, pipeline, reseau, services
    from voilaclip.integrations import download
    from voilaclip.models import Job
    monkeypatch.setattr(services, "disk_room", lambda: None)
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("aucune récupération pendant la pause"))
    with db.session() as s:
        src_id = _source(s, _compte(s).id, file_path="").id
    reseau.noter_refus("essai")
    with pytest.raises(jobs.Later):                                 # une pause : la vidéo attend
        pipeline.ingest({"source_id": src_id})
    with db.session() as s:
        tache = s.query(Job).filter_by(kind=reseau.SENTINELLE).one()
        tache.payload = {**tache.payload, "depuis": (jobs.now() - timedelta(hours=25)).isoformat()}
    with pytest.raises(jobs.Permanent) as refus:                     # plus d'une journée : la vérité
        pipeline.ingest({"source_id": src_id})
    assert str(refus.value) == pipeline.BLOQUE_PAR_YOUTUBE
    from voilaclip.web import deps
    assert len({deps.erreur(pipeline.BLOQUE_PAR_YOUTUBE, langue) for langue in ("fr", "en", "es", "de", "it", "pt")}) == 6
    # une récupération réussie clôt l'épisode
    reseau.fin_du_refus()
    assert pipeline.pause_youtube() == 0 and reseau.episode() == {}


# ======================================================================= 2. reprises de données

def test_un_lien_colle_apres_la_mise_en_ligne_du_lot_n_est_jamais_range_parmi_les_lots(env):
    """La borne « avant le lot » tombait 11 h après sa mise en ligne : à chaque démarrage d'ici là, une vidéo dont le
    streamer venait de coller le lien (sans mode : son choix) devenait un « lot », que l'entrée pouvait retirer."""
    from voilaclip import db, models_import
    from voilaclip.models import Source
    en_ligne = datetime(2026, 11, 15, 23, 0, tzinfo=UTC)
    with db.session() as s:
        compte = _compte(s)
        ancienne = _source(s, compte.id, external_id="aaaaaaaaa01", created_at=en_ligne - timedelta(hours=2)).id
        _source(s, compte.id, external_id="aaaaaaaaa02", import_mode="lot", created_at=en_ligne)
        collee = _source(s, compte.id, external_id="aaaaaaaaa03", created_at=en_ligne + timedelta(hours=2)).id
    with db.session() as s:
        assert models_import.les_anciens_imports_en_attente_sont_des_lots(s) == 1
    with db.session() as s:
        assert (s.get(Source, ancienne).import_mode, s.get(Source, collee).import_mode) == ("lot", None)


def test_seules_les_videos_refusees_par_youtube_cette_nuit_repartent(env, monkeypatch):
    """La reprise relançait, à chaque démarrage, TOUTE vidéo YouTube en échec de récupération, de toute l'histoire
    de la base : privées, supprimées, limitées par l'âge — autant de lectures de plus chez YouTube, en plein refus."""
    from voilaclip import db, jobs, models_import, pipeline
    from voilaclip.models import Job, Source
    nuit = datetime(2026, 11, 16, 0, 10, tzinfo=UTC)
    monkeypatch.setattr(jobs, "now", lambda: nuit + timedelta(hours=1))
    ids = {}
    with db.session() as s:
        compte = _compte(s)
        for nom, texte, quand in (("refusee", REFUS_ROBOT, nuit), ("debit", REFUS_DEBIT, nuit), ("privee", PRIVEE, nuit),
                                  ("age", AGE, nuit), ("ancienne", REFUS_ROBOT, datetime(2026, 11, 1, tzinfo=UTC)),
                                  ("sans_tache", "", None)):
            src = _source(s, compte.id, external_id=f"{nom:_<11}"[:11], status="failed",
                          error=pipeline.FAILURE_MESSAGES["ingest"], file_path="")
            ids[nom] = src.id
            if quand is not None:
                s.add(Job(kind="ingest", payload={"source_id": src.id}, status="failed", attempts=3,
                          error=f"DownloadError: {texte}", finished_at=quand, run_after=quand))
    with db.session() as s:
        assert models_import.les_videos_refusees_par_youtube_repartent(s) == 2
    with db.session() as s:
        etats = {nom: s.get(Source, i).status for nom, i in ids.items()}
    assert etats == {"refusee": "queued", "debit": "queued", "privee": "failed", "age": "failed", "ancienne": "failed",
                     "sans_tache": "failed"}


# ======================================================================= 4. doublons

def _paire(s, debut=datetime(2026, 10, 13, 19, 5, 50, tzinfo=UTC)):
    """La même soirée sur YouTube et sur Twitch, toutes deux arrivées par lot et en attente."""
    compte = _compte(s)
    yt = _source(s, compte.id, external_id="aaaaaaaaa01", title="Rediffusion YouTube", duration=15025.0,
                 recorded_at=debut + timedelta(minutes=10), recorded_kind="live", import_mode="lot", file_path="")
    tw = _source(s, compte.id, kind="twitch_vod", external_id="v2899904235", title="VOD Twitch", duration=15674.0,
                 recorded_at=debut, recorded_kind="live", import_mode="lot", file_path="")
    return compte.id, yt.id, tw.id


def test_une_copie_dont_la_recuperation_vient_de_commencer_n_est_jamais_retiree(env, monkeypatch):
    """Deux workers tranchent en même temps : l'entrée de la VOD Twitch lit la rediffusion YouTube « en attente »,
    puis la récupération de la rediffusion commence (un autre worker) avant la suppression. La suppression se
    faisait sur la lecture d'avant : 4 h de vidéo récupérées pour une ligne disparue, fichiers orphelins."""
    from voilaclip import db, doublons
    from voilaclip.models import Source
    with db.session() as s:
        _compte_id, yt, tw = _paire(s)
    vrai_libre = doublons._libre

    def libre_puis_commence(s, src):
        resultat = vrai_libre(s, src)
        if src.id == yt:
            with db.session() as autre:          # l'autre worker : « downloading », validé
                autre.get(Source, yt).status = "downloading"
        return resultat
    monkeypatch.setattr(doublons, "_libre", libre_puis_commence)
    doublons.ecarter(tw)
    with db.session() as s:
        restante = s.get(Source, yt)
        assert restante is not None and restante.status == "downloading"


def test_une_video_retiree_pendant_son_entree_n_est_pas_recuperee(env, monkeypatch, sans_pause):
    """La rediffusion YouTube est retirée (la VOD Twitch prend sa place) pendant que sa propre entrée attend la
    place sur le disque : l'entrée continuait et récupérait la vidéo pour une ligne disparue."""
    from voilaclip import db, pipeline, services
    from voilaclip.integrations import download
    from voilaclip.models import Source
    with db.session() as s:          # seule à son entrée : rien à écarter ; la VOD Twitch arrive pendant l'attente
        yt = _source(s, _compte(s).id, import_mode="lot", file_path="").id

    def place():
        with db.session() as s:
            s.delete(s.get(Source, yt))
    monkeypatch.setattr(services, "disk_room", place)
    recuperees = []
    monkeypatch.setattr(download, "fetch", lambda url, out, **k: recuperees.append(url))
    pipeline.ingest({"source_id": yt})
    assert recuperees == []


def test_la_rediffusion_ecartee_redevient_nouvelle_si_la_vod_twitch_echoue(env):
    """La VOD Twitch est gardée et la rediffusion YouTube retirée ; puis la VOD échoue (expirée, réservée aux
    abonnés). La rediffusion restait « doublon » d'une vidéo en échec : le live était perdu pour l'import."""
    from voilaclip import chaines, db, doublons
    from voilaclip.models import Source
    with db.session() as s:
        compte, yt, tw = _paire(s)
        ligne = doublons.de_la_source(s.get(Source, yt))
        ligne = {"id": "aaaaaaaaa01", "titre": "Rediffusion YouTube", "duree": ligne["duree"], "le": ligne["le"],
                 "genre": "live", "url": "https://www.youtube.com/watch?v=aaaaaaaaa01"}
        s.delete(s.get(Source, yt))
        s.get(Source, tw).status, s.get(Source, tw).error = "failed", "La vidéo n'a pas pu être récupérée."
    with db.session() as s:
        sources = chaines._sources_de(s, compte)
        lignes = chaines.classer([{"reseau": "youtube", "videos": [dict(ligne)]}], sources)
        assert lignes[0]["etat"] == chaines.NOUVELLE
        assert chaines.jumelle_dans_l_espace(s, compte, ligne) is None
    # une VOD qui a échoué APRÈS sa récupération (analyse) tient toujours sa place
    with db.session() as s:
        s.get(Source, tw).file_path = "comptes/x/y/source.mp4"
    with db.session() as s:
        lignes = chaines.classer([{"reseau": "youtube", "videos": [dict(ligne)]}], chaines._sources_de(s, compte))
        assert lignes[0]["etat"] == chaines.DOUBLON


def test_le_journal_ne_dit_pas_ecartee_une_copie_qui_reste(env, monkeypatch, caplog):
    """Le journal suit l'écriture : une copie que la suppression conditionnelle a gardée n'y est pas « écartée »."""
    from voilaclip import db, doublons
    from voilaclip.models import Source
    with db.session() as s:
        _compte_id, yt, tw = _paire(s)
    vrai_libre = doublons._libre

    def libre_puis_commence(s, src):
        resultat = vrai_libre(s, src)
        if src.id == yt:
            with db.session() as autre:
                autre.get(Source, yt).status = "downloading"
        return resultat
    monkeypatch.setattr(doublons, "_libre", libre_puis_commence)
    with caplog.at_level(logging.INFO, logger="voilaclip.doublons"):
        assert doublons.ecarter(tw) == ""
    assert "écartée" not in caplog.text
