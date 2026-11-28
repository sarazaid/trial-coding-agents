"""Machine de calcul : les fichiers (relecture du 16/11/2026, les deux bloquants et les entrées des workers distants).

1. Un short remonté ailleurs (la machine de calcul, un autre disque) ne laisse JAMAIS le site montrer ni publier
   l'ancien : chaque montage écrit des fichiers neufs (`<short>-<version>…`), la base désigne la nouvelle version,
   l'ancienne est effacée (objet compris), et le site retire de son disque ce qu'aucune ligne ne désigne plus.
2. Le disque de la machine n'est qu'un cache jetable : rien n'y survit de ce que le site efface.
3. Un worker distant ne monte jamais un fichier d'entrée absent du stockage objet : la tâche est laissée au site,
   sans essai consommé ; l'extrait du direct est rangé AVANT que son montage soit visible dans la file.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import timedelta

import pytest
from faux_s3 import FauxS3

VIEUX = time.time() - 3 * 3600



@pytest.fixture(autouse=True)
def _jamais_distant_apres_le_test(monkeypatch):
    """`worker.main --distant` marque le processus « distant » : jamais au-delà du test."""
    from voilaclip import calcul
    monkeypatch.setattr(calcul, "_distant", False)

@pytest.fixture()
def objet(env, monkeypatch):
    from voilaclip import config, storage
    for cle, valeur in (("STOCKAGE", "objet"), ("S3_ENDPOINT", "https://stockage.test"), ("S3_BUCKET", "faux-bucket"),
                        ("S3_ACCESS_KEY", "faux"), ("S3_SECRET_KEY", "faux")):
        monkeypatch.setenv(cle, valeur)
    config.reload_settings()
    faux = FauxS3()
    storage.installer_client(faux, "faux-bucket")
    monkeypatch.setattr("voilaclip.objets.PAUSES", (0.0, 0.0))
    yield faux
    monkeypatch.undo()
    config.reload_settings()


def _sur_le_disque(monkeypatch, dossier):
    """Change de disque (site ↔ machine de calcul) : même base, même stockage objet, autre DATA_DIR."""
    from voilaclip import config, storage
    monkeypatch.setenv("DATA_DIR", str(dossier))
    config.reload_settings()
    storage._connus.clear()          # la mémoire de 5 minutes d'un autre processus


def _vieillir(chemin):
    os.utime(chemin, (VIEUX, VIEUX))


# ---------------------------------------------------------------- 1. un remontage ailleurs

@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_un_short_remonte_par_la_machine_n_est_jamais_l_ancien_sur_le_site(objet, env, monkeypatch):
    from test_bornes import said, synth
    from test_recalage import _seed

    from voilaclip import calcul, db, pipeline, storage
    from voilaclip.media import audio
    from voilaclip.models import Short
    site = storage.root()
    words = said("Attends je regarde ce truc là bas maintenant", 7.2, 12.4)
    pcm = synth(24.0, [(7.2, 12.4)])
    ids = _seed(pcm, start=7.0, end=13.0, peak=10.0, transcript=words, labels=["laugh"], short_status="queued")
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        sh.video_path = ""
        src = s.get(pipeline.Source, ids["source"])
        src.duration, src.width, src.height = 24.0, 640, 360
    dossier = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(pcm, 0, 24.0, dossier / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(dossier / "source.mp4")],
                   check=True)
    storage.publier(dossier / "source.mp4")

    # ---- 1er montage, sur le site : le site a sa vidéo, ses miniatures et sa première image en cache.
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        avant = calcul.fichiers_du_short(s.get(Short, ids["short"]))
    assert len(avant) == 8 and all(storage.abs_path(rel).is_file() for rel in avant)      # 1 + 6 + 1
    anciens_octets = {rel: storage.abs_path(rel).read_bytes() for rel in avant}

    # ---- le streamer ajuste la coupe ; la machine de calcul (un autre disque) remonte le short.
    with db.session() as s:
        s.get(Short, ids["short"]).status = "queued"
        m = s.get(pipeline.Moment, ids["moment"])
        m.start, m.end = 8.0, 14.0
    _sur_le_disque(monkeypatch, env / "machine")
    monkeypatch.setattr(calcul, "_distant", True)
    from voilaclip import posts

    def redaction_en_panne(*a, **kw):
        raise RuntimeError("passerelle en panne")
    monkeypatch.setattr(posts, "ensure", redaction_en_panne)        # même sans rédaction des posts…
    pipeline.render_short({"short_id": ids["short"]})
    monkeypatch.setattr(calcul, "_distant", False)
    with db.session() as s:                                         # … leurs couvertures suivent la nouvelle version
        couvertures = [p.cover for p in s.query(posts.Post).filter(posts.Post.short_id == ids["short"])]
    assert len(couvertures) == 3
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        apres, video = calcul.fichiers_du_short(sh), sh.video_path
        assert sh.status == "ready"
    assert len(apres) == 8 and not apres & avant                           # que des noms neufs
    assert all({c["vertical"], c["landscape"]} <= apres for c in couvertures)
    assert all(rel not in objet.objets for rel in avant)                  # l'ancienne version : plus rangée nulle part
    assert all(rel in objet.objets for rel in apres)

    # ---- de retour sur le site : ce qu'il sert et ce qu'il publierait, c'est le NOUVEAU (pipeline.publish lit
    # storage.local(sh.video_path), et les couvertures storage.local(miniature)).
    _sur_le_disque(monkeypatch, site)
    assert storage.local(video).read_bytes() == objet.objets[video]["corps"]
    for rel in apres:
        assert storage.local(rel, rapide=rel.endswith(".jpg")).read_bytes() == objet.objets[rel]["corps"]
    assert all(storage.abs_path(rel).read_bytes() == octets for rel, octets in anciens_octets.items())   # encore là…
    for rel in avant:
        _vieillir(storage.abs_path(rel))
    assert calcul.retirer_les_versions_remplacees() == 8                   # … retirées du disque du site par la veille
    assert not any(storage.abs_path(rel).exists() for rel in avant)
    assert all(storage.abs_path(rel).is_file() for rel in apres)           # la version désignée reste


def test_le_site_ne_retire_que_les_versions_que_rien_ne_designe(objet, env):
    from voilaclip import calcul, db, services, storage
    from voilaclip.models import Job, Moment, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="v@example.com", name="V").account_id
        src = Source(account_id=acc, kind="upload", status="ready", duration=60.0)
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=5, peak=3)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready")
        s.add(sh)
        s.flush()
        dossier = storage.source_dir(acc, src.id) / "shorts"
        dossier.mkdir()
        base = f"comptes/{acc}/{src.id}/shorts/{sh.id}"
        sh.video_path = f"{base}-bbbbbbbb.mp4"
        sh.thumbs = [{"landscape": f"{base}-bbbbbbbb-miniature-0.jpg", "vertical": f"{base}-bbbbbbbb-miniature-0-v.jpg"}]
        sh.variants = {"intro": {"image": f"{base}-bbbbbbbb-accroche.jpg"}}
        short_id, source_id = sh.id, src.id
    fichiers = {nom: dossier / nom for nom in (
        f"{short_id}.mp4", f"{short_id}-accroche.jpg", f"{short_id}-miniature-2-v.jpg",      # version d'avant le lot
        f"{short_id}-aaaaaaaa.mp4", f"{short_id}-bbbbbbbb.mp4", f"{short_id}-bbbbbbbb-miniature-0.jpg",
        f"{short_id}-bbbbbbbb-miniature-0-v.jpg", f"{short_id}-bbbbbbbb-accroche.jpg",
        f"{'0' * 32}-aaaaaaaa.mp4", "autre-fichier.mp4")}                                 # short inconnu, autre nom
    for chemin in fichiers.values():
        chemin.write_bytes(b"x")
        _vieillir(chemin)
    recent = fichiers[f"{short_id}-aaaaaaaa.mp4"]
    os.utime(recent, None)                                                 # utilisé à l'instant : reste
    assert calcul.retirer_les_versions_remplacees() == 3
    restants = sorted(p.name for p in dossier.iterdir())
    assert restants == sorted([f"{short_id}-aaaaaaaa.mp4", f"{short_id}-bbbbbbbb.mp4",
                               f"{short_id}-bbbbbbbb-miniature-0.jpg", f"{short_id}-bbbbbbbb-miniature-0-v.jpg",
                               f"{short_id}-bbbbbbbb-accroche.jpg", f"{'0' * 32}-aaaaaaaa.mp4", "autre-fichier.mp4"])
    _vieillir(recent)
    with db.session() as s:                                                # un montage de cette vidéo en cours
        s.add(Job(kind="render", status="running", payload={"source_id": source_id}))
    assert calcul.retirer_les_versions_remplacees() == 0


def test_rangement_local_le_site_ne_retire_rien(env):
    from voilaclip import calcul, storage
    assert not storage.objet() or pytest.skip("suite en rangement « objet »")
    assert calcul.retirer_les_versions_remplacees() == 0


# ---------------------------------------------------------------- 2. le cache de la machine

def test_le_cache_de_la_machine_ne_garde_que_ce_que_tient_une_tache_en_cours(objet, env, monkeypatch):
    from voilaclip import calcul, db, services, storage
    from voilaclip.models import Job, Source
    with db.session() as s:
        acc = services.login_user(s, email="c@example.com", name="C").account_id
        purgee = Source(account_id=acc, kind="upload", status="ready", duration=60.0)
        occupee = Source(account_id=acc, kind="upload", status="ready", duration=60.0)
        s.add_all([purgee, occupee])
        s.flush()
        s.add(Job(kind="analyze", status="running", payload={"source_id": occupee.id}, locked_by="calcul-x:1"))
        ids = purgee.id, occupee.id
    fichiers = {
        "purgee": storage.source_dir(acc, ids[0]) / "source.mp4",            # effacée par la purge du site à J+7
        "provisoire": storage.source_dir(acc, ids[0]) / "source.mp4.dl",     # rapatriement interrompu (arrêt brutal)
        "supprime": storage.root() / "comptes" / "espace-supprime" / "v" / "source.mp4",
        "occupee": storage.source_dir(acc, ids[1]) / "source.mp4",           # l'analyse en cours en a besoin
        "recent": storage.source_dir(acc, ids[0]) / "shorts" / "a.mp4",      # une tâche vient de commencer
    }
    for nom, chemin in fichiers.items():
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(b"octets")
        if nom != "recent":
            _vieillir(chemin)
    assert objet.objets == {}                                              # rien de tout cela n'est rangé : peu importe
    assert calcul.vider_le_cache() == 3
    assert {nom for nom, chemin in fichiers.items() if chemin.exists()} == {"occupee", "recent"}
    assert not (storage.root() / "comptes" / "espace-supprime").exists()   # dossiers vides partis aussi
    assert calcul.vider_le_cache(tout=True) == 2                           # démarrage de la machine : tout part
    assert not (storage.root() / "comptes").exists()


def test_en_rangement_local_le_menage_de_la_machine_ne_touche_a_rien(env, monkeypatch):
    """Garde-fou : `ROLE=calcul` posé par erreur sur le site (rangement « local ») n'efface jamais son disque."""
    from voilaclip import calcul, storage
    monkeypatch.setattr(storage, "objet", lambda: False)
    fichier = storage.root() / "comptes" / "a" / "b" / "source.mp4"
    fichier.parent.mkdir(parents=True)
    fichier.write_bytes(b"seule copie")
    _vieillir(fichier)
    assert calcul.vider_le_cache(tout=True) == 0 and calcul.vider_le_cache() == 0 and fichier.is_file()


def test_le_worker_distant_fait_le_menage_apres_chaque_tache(env, monkeypatch):
    import sys

    from voilaclip import calcul, db, pipeline, worker
    from voilaclip.models import Job
    monkeypatch.setattr(worker, "ecouter_l_arret", lambda worker_id: None)
    monkeypatch.setattr(calcul, "configuration_distante", lambda: "")
    menages = []
    monkeypatch.setattr(calcul, "vider_le_cache", lambda **kw: menages.append(kw) or 0)
    calcul.publier_l_empreinte()
    monkeypatch.setitem(pipeline.HANDLERS, "render", lambda payload: None)
    with db.session() as s:
        s.add_all([Job(kind="render", payload={}) for _ in range(2)])
    monkeypatch.setattr(sys, "argv", ["worker", "--distant", "--once", "--kinds", "render"])
    worker.main()
    assert len(menages) == 3                                              # au départ, puis après chacune des 2 tâches
    with db.session() as s:
        from voilaclip.models_calcul import CalculEtat
        assert s.get(CalculEtat, "travail").valeur["tache"] == "render"  # témoin d'une tâche finie par la machine


# ---------------------------------------------------------------- 3. les entrées d'un worker distant

def _short_du_direct(env):
    from voilaclip import db, services
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="d@example.com", name="D").account_id
        src = Source(account_id=acc, kind="live", status="live", duration=60.0, width=640, height=360)
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=10, end=20, peak=15,
                   clip_path=f"comptes/{acc}/{src.id}/moments/x.mp4", clip_offset=7.0)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="queued")
        s.add(sh)
        s.flush()
        return sh.id


def test_un_extrait_pas_encore_range_est_laisse_au_site_sans_essai_consomme(env, monkeypatch):
    from voilaclip import calcul, db, jobs, pipeline, storage, worker
    from voilaclip.models import Job, Short
    monkeypatch.setattr(storage, "verifier", lambda **kw: {"ok": True, "raison": ""})
    short_id = _short_du_direct(env)
    monkeypatch.setattr(pipeline, "on_failure", lambda *a: pytest.fail("aucun échec annoncé au streamer"))
    with db.session() as s:
        job = jobs.enqueue(s, "render", {"short_id": short_id})
        job_id = job.id
    monkeypatch.setattr(calcul, "_distant", True)
    assert worker.run_one("calcul-machine:7", ["render"]) is True
    with db.session() as s:
        job, sh = s.get(Job, job_id), s.get(Short, short_id)
        assert job.status == "queued" and job.attempts == 0 and "laissé au site" in job.error
        assert jobs.utc(job.run_after) > calcul.now() + timedelta(seconds=100)
        assert sh.status == "rendering"
    monkeypatch.setattr(calcul, "_distant", False)              # sur le site : le fichier absent est constaté
    with pytest.raises(Exception) as erreur:                     # comme avant (le site, lui, a son disque)
        pipeline.render_short({"short_id": short_id})
    assert not isinstance(erreur.value, jobs.Later)


def test_l_extrait_du_direct_est_range_avant_que_son_montage_soit_dans_la_file(env, monkeypatch):
    from voilaclip import db, live, services, storage
    from voilaclip.media import scoring
    from voilaclip.models import Job, Source

    def couper(segs, a, b, out):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"extrait")
        return out, a
    monkeypatch.setattr(live, "concat_window", couper)
    vus = []

    def ranger(chemin, **kw):
        with db.session() as s:
            vus.append(s.query(Job).filter(Job.kind == "render").count())
        return storage.rel(chemin)
    monkeypatch.setattr(storage, "publier", ranger)
    with db.session() as s:
        acc = services.login_user(s, email="l@example.com", name="L").account_id
        src = Source(account_id=acc, kind="live", status="live", duration=60.0)
        s.add(src)
        s.flush()
        source_id = src.id
    candidat = scoring.Candidate(start=10.0, end=20.0, peak=15.0, score=1.0, labels=[], signals={})
    live._make_live_short(acc, source_id, candidat, 0.0, [])
    assert vus == [0]                                           # rangé quand aucun montage n'était encore visible
    with db.session() as s:
        job = s.query(Job).filter(Job.kind == "render").one()
        assert jobs_utc(job.run_after) <= live.now()

    def en_panne(chemin, **kw):
        raise storage.Indisponible("panne")
    monkeypatch.setattr(storage, "publier", en_panne)
    live._make_live_short(acc, source_id, candidat, 0.0, [])
    with db.session() as s:                                     # envoi manqué : montage dans deux minutes
        dernier = s.query(Job).filter(Job.kind == "render").order_by(Job.created_at.desc()).first()
        assert jobs_utc(dernier.run_after) >= live.now() + timedelta(seconds=110)


def jobs_utc(quand):
    from voilaclip import jobs
    return jobs.utc(quand)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_un_montage_qui_echoue_au_dernier_moment_ne_laisse_aucun_fichier_neuf(env, monkeypatch):
    """Relecture du 17/11 : un échec APRÈS la mise en place de la vidéo neuve (couvertures des posts, validation en
    base) ne laisse ni ses images ni sa vidéo — la base désigne toujours l'ancienne version, rien ne retirerait ces
    fichiers-là en rangement « local »."""
    from test_bornes import said, synth
    from test_recalage import _seed

    from voilaclip import db, pipeline, posts, storage
    from voilaclip.media import audio
    from voilaclip.models import Short
    words = said("Attends je regarde ce truc là bas maintenant", 7.2, 12.4)
    pcm = synth(24.0, [(7.2, 12.4)])
    ids = _seed(pcm, start=7.0, end=13.0, peak=10.0, transcript=words, labels=["laugh"], short_status="queued")
    with db.session() as s:
        s.get(Short, ids["short"]).video_path = ""
        src = s.get(pipeline.Source, ids["source"])
        src.duration, src.width, src.height = 24.0, 640, 360
    dossier = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(pcm, 0, 24.0, dossier / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(dossier / "source.mp4")],
                   check=True)

    def en_panne(s, sh):
        raise RuntimeError("base partie au moment de valider")
    monkeypatch.setattr(posts, "relire_les_couvertures", en_panne)
    with pytest.raises(RuntimeError):
        pipeline.render_short({"short_id": ids["short"]})
    restes = sorted(p.name for p in (dossier / "shorts").iterdir()) if (dossier / "shorts").is_dir() else []
    assert restes == []
    with db.session() as s:
        assert s.get(Short, ids["short"]).video_path == ""
