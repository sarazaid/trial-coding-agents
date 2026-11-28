"""Migration vers le stockage objet par tâches de fond (voilaclip/migration.py), sans réseau : le faux bucket en
mémoire (tests/faux_s3.py) tient lieu de stockage.

L'orchestrateur n'a pas de terminal dans les conteneurs : il lance les opérations par l'API d'administration et les
suit au journal et par `GET /api/admin/stockage`. Éprouvé ici :
- la migration par passes bornées dans le temps, les plus petits fichiers d'abord, rien supprimé du disque ;
- la reprise après un arrêt du worker au milieu d'un envoi (rien n'est renvoyé deux fois sauf le fichier en cours) ;
- un fichier changé depuis est renvoyé, les autres ne sont pas relus au stockage ;
- stockage en panne : la tâche attend dix minutes, sans boucle serrée ;
- une seule opération à la fois, arrêt demandé, routes protégées, aucune route ne lit le stockage ;
- en rangement « local » pendant la migration, l'application ne lit jamais le stockage ;
- à blanc, orphelins, retour arrière ; worker dédié à la demande ; ligne de la page « Santé ».
"""
from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from conftest import login
from faux_s3 import FauxS3
from test_stockage import _compte, _fichier, _source

JETON = "jeton-d-administration-de-test-0123456789"
CLE = {"Authorization": f"Bearer {JETON}"}


@pytest.fixture()
def bucket(env, monkeypatch):
    """Comme avant la bascule : rangement « local », mais le stockage objet configuré (faux bucket, pages de 3)."""
    from voilaclip import config, migration, storage
    for nom, valeur in (("STOCKAGE", "local"), ("S3_ENDPOINT", "https://stockage.test"), ("S3_REGION", "fr-par"),
                        ("S3_BUCKET", "faux-bucket"), ("S3_ACCESS_KEY", "faux"), ("S3_SECRET_KEY", "faux"),
                        ("ADMIN_API_TOKEN", JETON), ("MIN_FREE_GB", "0")):
        monkeypatch.setenv(nom, valeur)
    monkeypatch.delenv("S3_PREFIXE", raising=False)
    monkeypatch.delenv("WORKERS_MIGRATION", raising=False)
    assert config.reload_settings().stockage == "local"
    faux = FauxS3(page=3)
    storage.installer_client(faux, "faux-bucket")
    monkeypatch.setattr("voilaclip.objets.PAUSES", (0.0, 0.0))      # nouveaux essais sans attendre
    monkeypatch.setattr(migration, "APRES_PASSE", timedelta(0))       # la passe suivante tout de suite
    # Les fichiers des tests sont écrits à l'instant : pas de délai de calme ici (éprouvé à part, voir plus bas).
    monkeypatch.setattr(migration, "CALME_SECONDES", 0, raising=False)
    yield faux
    monkeypatch.undo()
    config.reload_settings()


def _fichiers(n=4, base=1000, nom="Migration") -> tuple[str, str, list[str]]:
    """Un espace, une vidéo, `n` shorts de tailles croissantes (dans le désordre des noms)."""
    acc = _compte(nom)
    src = _source(acc)
    rels = [_fichier(acc, src, f"shorts/{'abcdefgh'[n - 1 - i]}.mp4", base * (i + 1)) for i in range(n)]
    return acc, src, rels


def _tourner(maxi: int = 100) -> int:
    """Le worker du stockage, jusqu'à ce que la file soit vide (les passes se remettent en file sans délai)."""
    from voilaclip import migration, worker
    tours = 0
    while tours < maxi and worker.run_one("w-stockage", list(migration.KINDS)):
        tours += 1
    return tours


def _tache():
    from sqlalchemy import select

    from voilaclip import db, migration
    from voilaclip.models import Job
    with db.session() as s:
        job = s.scalar(select(Job).where(Job.kind.in_(migration.KINDS)).order_by(Job.created_at.desc()).limit(1))
        if job is not None:
            s.expunge(job)
        return job


def _espionner(faux, monkeypatch) -> dict[str, list[str]]:
    """Note les clés de chaque envoi et de chaque lecture d'objet."""
    vus = {"envois": [], "tetes": []}
    envoyer, tete = faux.upload_file, faux.head_object

    def upload_file(Filename, Bucket, Key, **kw):
        vus["envois"].append(Key)
        return envoyer(Filename, Bucket, Key, **kw)

    def head_object(Bucket, Key):
        vus["tetes"].append(Key)
        return tete(Bucket, Key)
    monkeypatch.setattr(faux, "upload_file", upload_file)
    monkeypatch.setattr(faux, "head_object", head_object)
    return vus


def test_migration_par_passes_bornees_les_plus_petits_d_abord(bucket, client, monkeypatch):
    from voilaclip import migration, storage
    monkeypatch.setattr(migration, "PASSE_SECONDES", 0.0)     # un fichier par passe : chaque passe est bornée
    vus = _espionner(bucket, monkeypatch)
    acc, src, rels = _fichiers(4)
    laisses = [_fichier(acc, src, "w/analyse/audio.pcm"), _fichier(acc, src, "shorts/t.mp4.partiel"),
               _fichier(acc, _source(acc, kind="upload", status="uploading"), "source.mp4")]
    r = client.post("/api/admin/stockage/operations", json={"operation": "migrer", "debit": 50}, headers=CLE)
    assert r.status_code == 202 and r.json()["operation"] == "migrer" and r.json()["debit_mo_s"] == 50
    assert _tourner(1) == 1                                         # une passe : un fichier, puis remise en file
    job = _tache()
    assert (job.status, job.attempts) == ("queued", 0) and "passe 1 finie" in job.error
    assert vus["envois"] == [rels[0]]
    appels = len(bucket.appels)
    etat = client.get("/api/admin/stockage", headers=CLE).json()
    assert len(bucket.appels) == appels                             # la route ne lit pas le stockage
    assert etat["rangement"] == "local" and etat["stockage_configure"] and etat["acces"]["ok"] is True
    assert etat["operation"]["operation"] == "migrer" and etat["operation"]["etat"] == "en file"
    mig = etat["migration"]
    assert (mig["etat"], mig["passes"], mig["fichiers_total"], mig["fichiers_ranges"], mig["fichiers_restants"]) == \
        ("en cours", 1, 4, 1, 3)
    assert mig["debit_demande_mo_s"] == 50 and mig["temps_restant_s"] is not None and etat["disque"]["libre_go"] > 0
    assert _tourner() == 3       # passes 2 et 3 : un fichier chacune ; la 4e range le dernier et constate la fin
    assert vus["envois"] == rels                                    # les plus petits d'abord, chacun une fois
    assert sorted(bucket.objets) == sorted(rels)
    for rel in rels:                                                # même date que le fichier : storage.sur le verra
        chemin = storage.abs_path(rel)
        assert bucket.objets[rel]["meta"]["mtime-ns"] == str(chemin.stat().st_mtime_ns) and chemin.is_file()
    assert all(storage.abs_path(rel).is_file() for rel in laisses)  # rien d'autre, et rien supprimé du disque
    job = _tache()
    assert job.status == "done"
    etat = client.get("/api/admin/stockage", headers=CLE).json()
    assert etat["operation"] is None and etat["migration"]["etat"] == "finie"
    assert etat["migration"]["fichiers_restants"] == 0 and etat["migration"]["passes"] == 4
    bilan = etat["bilans"]["migrer"]
    assert bilan["code"] == 0 and "migration finie : 4 fichier(s)" in bilan["resume"] and bilan["tache"]["statut"] == "done"
    # L'état est écrit d'un coup : JSON entier, aucun fichier voisin laissé.
    dossier = migration.dossier()
    assert set(json.loads((dossier / "ranges.json").read_text(encoding="utf-8"))) == set(rels)
    assert not list(dossier.glob("*.tmp")) and not (dossier / "journal.jsonl").exists()
    assert "faux" not in json.dumps(etat)                           # ni clé ni bucket dans l'état rendu


@pytest.mark.parametrize("ligne_coupee", [False, True])
def test_reprise_apres_un_arret_du_worker_pendant_un_envoi(bucket, monkeypatch, ligne_coupee):
    """Le conteneur s'arrête (SIGTERM : un déploiement) au milieu du troisième envoi : le worker rend la tâche et sort
    sans rien dérouler. La reprise ne renvoie ni ne relit au stockage les deux fichiers déjà rangés ; seul le fichier
    en cours repart. Une ligne du journal coupée par un arrêt brutal est ignorée."""
    from voilaclip import migration, worker
    from voilaclip.models import Job
    _, _, rels = _fichiers(5)
    vus = _espionner(bucket, monkeypatch)
    envoi = bucket.upload_file
    coupe = []

    def envoi_interrompu(Filename, Bucket, Key, **kw):
        if Key == rels[2] and not coupe:
            coupe.append(Key)
            vus["envois"].append(Key)
            worker._sur_arret(15, None)     # le signal tombe pendant l'envoi : l'objet n'existe qu'une fois fini
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", envoi_interrompu)
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(worker, "_moi", "w-stockage")
    assert migration.demander("migrer")[0] == 202
    with pytest.raises(SystemExit):
        worker.run_one("w-stockage", list(migration.KINDS))
    from voilaclip import db
    with db.session() as s:
        job = s.get(Job, _tache().id)
        assert (job.status, job.attempts, job.locked_by) == ("queued", 0, "")
    assert sorted(bucket.objets) == sorted(rels[:2])
    journal = migration.dossier() / "journal.jsonl"
    assert [json.loads(ligne)["c"] for ligne in journal.read_text(encoding="utf-8").splitlines()] == rels[:2]
    if ligne_coupee:     # un arrêt brutal (SIGKILL) au milieu d'une ligne : elle est ignorée, le fichier relu
        with open(journal, "a", encoding="utf-8") as fh:
            fh.write('{"c": "' + rels[1][:20])
    vus["envois"].clear()
    vus["tetes"].clear()
    assert _tourner() == 1                                          # reprise : une passe finit tout
    assert sorted(bucket.objets) == sorted(rels) and _tache().status == "done"
    assert vus["envois"] == rels[2:]                                # le fichier en cours, puis les suivants
    assert not set(vus["tetes"]) & set(rels[:2])                    # les fichiers déjà rangés ne sont pas relus
    assert coupe == [rels[2]]


def test_un_fichier_change_depuis_est_renvoye_les_autres_ne_sont_pas_relus(bucket, monkeypatch):
    from voilaclip import migration, storage
    _, _, rels = _fichiers(4)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    vus = _espionner(bucket, monkeypatch)
    chemin = storage.abs_path(rels[1])
    chemin.write_bytes(os.urandom(1500))                            # remonté depuis : autre contenu, autre date
    os.utime(chemin, ns=(chemin.stat().st_atime_ns, chemin.stat().st_mtime_ns + 5_000_000_000))
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    assert vus["envois"] == [rels[1]] and set(vus["tetes"]) == {rels[1]}
    assert bucket.objets[rels[1]]["corps"] == chemin.read_bytes()
    assert bucket.objets[rels[1]]["meta"]["mtime-ns"] == str(chemin.stat().st_mtime_ns)


def test_stockage_injoignable_la_tache_attend_dix_minutes(bucket, monkeypatch):
    """Panne au début d'une passe, puis panne au milieu d'une passe : la tâche se remet en file dix minutes plus tard,
    sans compter d'essai ; un nouveau passage du worker tout de suite ne trouve rien à faire (pas de boucle serrée)."""
    from voilaclip import db, jobs, migration
    from voilaclip.models import Job, now
    _, _, rels = _fichiers(4)
    bucket.panne = True
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    job = _tache()
    assert (job.status, job.attempts) == ("queued", 0) and "stockage injoignable" in job.error
    assert jobs.utc(job.run_after) > now() + timedelta(minutes=9)
    assert len(bucket.appels) <= 3 and bucket.objets == {}
    etat = migration.etat_pour_api()
    assert etat["acces"]["ok"] is False and etat["acces"]["raison"] == "EndpointConnectionError"
    assert etat["migration"]["etat"] == "en attente du stockage" and etat["operation"]["etat"] == "en file"
    # Le stockage revient, puis repart en panne une fois le premier fichier de la passe rangé.
    bucket.panne = False
    tete = bucket.head_object

    def puis_panne(Bucket, Key):
        if Key == rels[1]:
            bucket.panne = True
        return tete(Bucket, Key)
    monkeypatch.setattr(bucket, "head_object", puis_panne)
    with db.session() as s:
        s.get(Job, job.id).run_after = now()
    assert _tourner() == 1
    job = _tache()
    assert job.status == "queued" and jobs.utc(job.run_after) > now() + timedelta(minutes=9)
    assert list(bucket.objets) == [rels[0]]
    assert json.loads((migration.dossier() / "ranges.json").read_text(encoding="utf-8")).keys() == {rels[0]}
    assert migration.lire_etat()["erreurs"] == {}           # une panne n'est jamais comptée contre un fichier
    bucket.panne = False
    monkeypatch.setattr(bucket, "head_object", tete)
    with db.session() as s:
        s.get(Job, job.id).run_after = now()
    assert _tourner() == 1 and sorted(bucket.objets) == sorted(rels) and _tache().status == "done"


def test_un_fichier_qui_echoue_toujours_est_ecarte_sans_boucle(bucket, monkeypatch):
    """Le stockage répond mais refuse un fichier : il est retenté UNE fois par passe, les passes espacées de dix
    minutes (jamais deux essais dans la même seconde), puis écarté après trois échecs ; la migration finit avec le
    code 1 et le nomme."""
    from voilaclip import db, jobs, migration
    from voilaclip.models import Job, now
    from voilaclip.objets import Indisponible
    _, _, rels = _fichiers(3)
    envoi = bucket.upload_file
    essais = []

    def refuse(Filename, Bucket, Key, **kw):
        if Key == rels[1]:
            essais.append(Key)
            raise Indisponible("stockage objet : envoi en échec (AccessDenied)")
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", refuse)
    assert migration.demander("migrer")[0] == 202
    par_passe = []
    for _ in range(4):
        avant = len(essais)
        assert _tourner() == 1
        par_passe.append(len(essais) - avant)
        job = _tache()
        if job.status == "done":
            break
        assert "nouvel essai dans 10 min" in job.error and jobs.utc(job.run_after) > now() + timedelta(minutes=9)
        with db.session() as s:
            s.get(Job, job.id).run_after = now()
    assert par_passe == [1, 1, 1, 0]                                # un essai par passe, puis écarté
    assert _tache().status == "done" and sorted(bucket.objets) == sorted([rels[0], rels[2]])
    bilan = migration.lire_etat()["bilans"]["migrer"]
    assert bilan["code"] == 1 and bilan["en_echec"] == [rels[1]] and "écarté" in bilan["resume"]


def test_une_seule_operation_a_la_fois_et_arret_demande(bucket, client, monkeypatch):
    from voilaclip import migration
    _, _, rels = _fichiers(4)
    r = client.post("/api/admin/stockage/operations", json={"operation": "migrer"}, headers=CLE)
    assert r.status_code == 202
    for corps in ({"operation": "a_blanc"}, {"operation": "migrer"}, {"operation": "rapatrier", "appliquer": True}):
        refus = client.post("/api/admin/stockage/operations", json=corps, headers=CLE)
        assert refus.status_code == 409 and "déjà en file" in refus.json()["erreur"]
        assert refus.json()["operation"]["operation"] == "migrer"
    # Arrêt d'une migration en attente de sa passe : elle finit dès sa reprise, sans rien envoyer.
    r = client.post("/api/admin/stockage/arreter", headers=CLE)
    assert r.status_code == 200 and r.json()["operation"]["arret_demande"] is True
    assert _tourner() == 1 and _tache().status == "done" and bucket.objets == {}
    bilan = client.get("/api/admin/stockage", headers=CLE).json()["bilans"]["migrer"]
    assert bilan["code"] == 1 and "arrêtée à la demande" in bilan["resume"]
    assert client.post("/api/admin/stockage/arreter", headers=CLE).status_code == 409   # plus rien en cours
    # Arrêt pendant une passe : le fichier en cours finit, la tâche ne se remet pas en file.
    monkeypatch.setattr(migration, "CONTROLE_SECONDES", 0.0)
    envoi = bucket.upload_file

    def puis_arret(Filename, Bucket, Key, **kw):
        r = envoi(Filename, Bucket, Key, **kw)
        if Key == rels[1]:
            assert migration.arreter()[0] == 200
        return r
    monkeypatch.setattr(bucket, "upload_file", puis_arret)
    assert client.post("/api/admin/stockage/operations", json={"operation": "migrer"}, headers=CLE).status_code == 202
    assert _tourner() == 1 and _tache().status == "done"
    assert sorted(bucket.objets) == sorted(rels[:2])
    etat = client.get("/api/admin/stockage", headers=CLE).json()
    assert etat["migration"]["etat"] == "arrêtée" and etat["migration"]["fichiers_restants"] == 2
    assert client.post("/api/admin/stockage/operations", json={"operation": "a_blanc"}, headers=CLE).status_code == 202


def test_routes_protegees_et_corps_verifie(bucket, client):
    for methode, chemin, corps in (("post", "/api/admin/stockage/operations", {"operation": "migrer"}),
                                   ("post", "/api/admin/stockage/arreter", None), ("get", "/api/admin/stockage", None)):
        kw = {"json": corps} if corps else {}
        assert getattr(client, methode)(chemin, **kw).status_code == 401
        assert getattr(client, methode)(chemin, headers={"Authorization": "Bearer faux"}, **kw).status_code == 403
    for corps in ({"operation": "tout"}, {"operation": "migrer", "appliquer": False}, {"appliquer": True},
                  {"operation": "orphelins", "appliquer": "oui"}, {"operation": "migrer", "debit": "vite"}, ["migrer"],
                  {"operation": "migrer", "relire": "oui"}, {"operation": "a_blanc", "relire": True}):
        assert client.post("/api/admin/stockage/operations", json=corps, headers=CLE).status_code == 422, corps
    assert client.post("/api/admin/stockage/operations", content=b"{", headers=CLE).status_code == 422
    assert _tache() is None                                         # rien n'a été mis en file


def test_stockage_non_configure_refus_clair(bucket, client, monkeypatch):
    from voilaclip import config
    monkeypatch.setenv("S3_BUCKET", "")
    config.reload_settings()
    r = client.post("/api/admin/stockage/operations", json={"operation": "a_blanc"}, headers=CLE)
    assert r.status_code == 409 and "S3_BUCKET" in r.json()["erreur"]
    etat = client.get("/api/admin/stockage", headers=CLE).json()
    assert etat["stockage_configure"] is False and etat["manquants"] == ["S3_BUCKET"]


def test_en_rangement_local_l_application_ne_lit_jamais_le_stockage(bucket, client):
    """Pendant la migration (et après), l'application tourne en « local » : elle sert le disque, n'appelle jamais le
    stockage, même pour un fichier rangé et retiré du disque depuis."""
    from sqlalchemy import select

    from voilaclip import db, migration, storage
    from voilaclip.models import User
    login(client, "Local")
    with db.session() as s:
        acc = s.scalar(select(User.account_id).where(User.name == "Local"))
    src = _source(acc)
    rels = [_fichier(acc, src, f"shorts/{n}.mp4", 2000) for n in ("a", "b")]
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1 and sorted(bucket.objets) == sorted(rels)
    appels = len(bucket.appels)
    assert storage.mode() == "local" and not storage.dans_objet(rels[0]) and not storage.sur(storage.abs_path(rels[0]))
    r = client.get(f"/media/{rels[0]}")
    assert r.status_code == 200 and r.content == storage.abs_path(rels[0]).read_bytes()
    storage.abs_path(rels[1]).unlink()
    assert client.get(f"/media/{rels[1]}").status_code == 404     # jamais lu au stockage en « local »
    assert client.get("/app/videos").status_code == 200
    assert len(bucket.appels) == appels


def test_a_blanc_orphelins_et_retour_arriere_en_taches_de_fond(bucket, client, monkeypatch):
    from voilaclip import db, migration, storage
    from voilaclip.models import Source
    acc, _src, rels = _fichiers(3, base=1024 ** 2)
    autre = _source(acc)
    rel_autre = _fichier(acc, autre, "source.mp4", 4096)
    # À blanc : ce qui partirait, sans rien envoyer.
    assert client.post("/api/admin/stockage/operations", json={"operation": "a_blanc", "debit": 1},
                       headers=CLE).status_code == 202
    assert _tourner() == 1 and bucket.objets == {}
    bilan = client.get("/api/admin/stockage", headers=CLE).json()["bilans"]["a_blanc"]
    assert (bilan["code"], bilan["fichiers"], bilan["a_ranger"], bilan["deja_ranges"]) == (0, 4, 4, 0)
    assert bilan["duree_estimee_s"] == 6 and any(ligne.startswith("ACCÈS AU STOCKAGE : vérifié") for ligne in bilan["lignes"])
    assert client.post("/api/admin/stockage/operations", json={"operation": "migrer"}, headers=CLE).status_code == 202
    assert _tourner() == 1 and len(bucket.objets) == 4
    assert client.post("/api/admin/stockage/operations", json={"operation": "a_blanc"}, headers=CLE).status_code == 202
    assert _tourner() == 1
    bilan = migration.lire_etat()["bilans"]["a_blanc"]
    assert (bilan["a_ranger"], bilan["deja_ranges"]) == (0, 4)
    # Orphelins : la vidéo « autre » est retirée en « local » (le disque seul) ; son objet est effacé, à blanc d'abord.
    with db.session() as s:
        s.delete(s.get(Source, autre))
    for cle in bucket.objets:
        bucket.objets[cle]["le"] = datetime.now(UTC) - timedelta(hours=2)
    assert client.post("/api/admin/stockage/operations", json={"operation": "orphelins"}, headers=CLE).status_code == 202
    assert _tourner() == 1 and rel_autre in bucket.objets
    bilan = migration.lire_etat()["bilans"]["orphelins"]
    assert bilan["code"] == 0 and bilan["appliquer"] is False and any("1 orphelin(s)" in r for r in bilan["resumes"])
    assert client.post("/api/admin/stockage/operations", json={"operation": "orphelins", "appliquer": True},
                       headers=CLE).status_code == 202
    assert _tourner() == 1 and rel_autre not in bucket.objets and len(bucket.objets) == 3
    # Retour arrière : les fichiers retirés du disque reviennent, par passes (une par fichier ici).
    monkeypatch.setattr(migration, "PASSE_SECONDES", 0.0)
    for rel in rels:
        storage.abs_path(rel).unlink()
    assert client.post("/api/admin/stockage/operations", json={"operation": "rapatrier"}, headers=CLE).status_code == 202
    assert _tourner() == 1 and not any(storage.abs_path(rel).exists() for rel in rels)
    assert any("3 à ramener" in r for r in migration.lire_etat()["bilans"]["rapatrier"]["resumes"])
    assert client.post("/api/admin/stockage/operations", json={"operation": "rapatrier", "appliquer": True},
                       headers=CLE).status_code == 202
    assert _tourner() == 3                                          # trois passes : une par fichier
    assert all(storage.abs_path(rel).read_bytes() == bucket.objets[rel]["corps"] for rel in rels)
    bilan = client.get("/api/admin/stockage", headers=CLE).json()["bilans"]["rapatrier"]
    assert bilan["code"] == 0 and bilan["passes"] == 3 and bilan["tache"]["statut"] == "done"


@pytest.mark.parametrize(("valeur", "dedie"), [(None, 0), ("0", 0), ("1", 1), ("4", 1), ("beaucoup", 0)])
def test_worker_dedie_a_la_demande(monkeypatch, valeur, dedie):
    from voilaclip import migration, pipeline, serve
    for nom in ("WORKERS_MONTAGE", "WORKERS_LONGS", "WORKERS_MIGRATION"):
        monkeypatch.delenv(nom, raising=False)
    if valeur is not None:
        monkeypatch.setenv("WORKERS_MIGRATION", valeur)
    plan = serve.plan()
    assert serve.STOCKAGE.split(",") == list(migration.KINDS)
    assert plan.count(("--kinds", serve.STOCKAGE)) == dedie
    reste = [o for o in plan if o[0] == "--sauf"]
    assert len(reste) == 1 and (("stockage_migrer" in reste[0][1].split(",")) == bool(dedie))
    for kind in pipeline.HANDLERS:                                  # chaque tâche a une famille, une seule
        prises = [o for o in plan if (o[0] == "--kinds" and kind in o[1].split(","))
                  or (o[0] == "--sauf" and kind not in o[1].split(","))]
        assert len(set(prises)) == 1, (kind, prises)


@pytest.mark.parametrize("dedie", [False, True])
def test_la_migration_cede_la_place_aux_taches_courtes(bucket, monkeypatch, dedie):
    """Sans worker dédié, la migration tourne dans le worker des tâches courtes : dès qu'une autre tâche attend (un
    post, une publication), la passe s'arrête après son fichier et la tâche courte passe d'abord."""
    from voilaclip import db, jobs, migration, pipeline, worker
    if dedie:
        monkeypatch.setenv("WORKERS_MIGRATION", "1")
    monkeypatch.setattr(migration, "CONTROLE_SECONDES", 0.0)
    ordre = []
    monkeypatch.setitem(pipeline.HANDLERS, "essai_court", lambda payload: ordre.append("court"))
    _, _, rels = _fichiers(4)
    envoi = bucket.upload_file

    def puis_un_post(Filename, Bucket, Key, **kw):
        ordre.append(Key)
        if Key == rels[0]:
            with db.session() as s:
                jobs.enqueue(s, "essai_court", {})
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", puis_un_post)
    assert migration.demander("migrer")[0] == 202
    reste = ["ingest", "analyze", "render", *(migration.KINDS if dedie else ())]
    while worker.run_one("w-reste", None, reste) or worker.run_one("w-stockage", list(migration.KINDS)):
        pass
    if dedie:
        assert ordre[:4] == rels                     # worker dédié : la migration ne cède rien
    else:
        assert ordre[:2] == [rels[0], "court"] and ordre[2:] == rels[1:]
        assert migration.lire_etat()["migration"]["passes"] == 2
    assert sorted(bucket.objets) == sorted(rels)


def test_la_page_sante_dit_la_migration(bucket, client):
    from sqlalchemy import select

    from voilaclip import db, migration
    from voilaclip.models import User
    login(client, "Admin")
    with db.session() as s:
        s.scalar(select(User).where(User.name == "Admin")).is_admin = True
    assert "Migration vers le stockage" not in client.get("/admin/sante").text
    _fichiers(2)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    page = client.get("/admin/sante")
    assert page.status_code == 200 and "Migration vers le stockage" in page.text and "Finie" in page.text
    assert "2 / 2 fichiers" in page.text


# ---------------------------------------------------------------- relecture (16/11) : chercher à casser

def _vieillir(*rels: str, secondes: float = 600) -> None:
    """Le fichier n'a plus bougé depuis `secondes` (un fichier ancien du disque, ou un écrivain qui a fini)."""
    from voilaclip import storage
    quand = time.time() - secondes
    for rel in rels:
        os.utime(storage.abs_path(rel), (quand, quand))


def _relancer_tout_de_suite() -> None:
    from voilaclip import db
    from voilaclip.models import Job, now
    with db.session() as s:
        s.get(Job, _tache().id).run_after = now()


def test_un_fichier_en_cours_d_ecriture_n_est_jamais_range_a_moitie(bucket, monkeypatch):
    """Un short se monte EN PLACE (ffmpeg écrit `shorts/<id>.mp4` jusqu'au bout, puis ses miniatures) : un fichier
    modifié depuis moins de CALME_SECONDES n'est pas envoyé, et la migration ne se dit pas finie tant qu'il change
    (sinon le bucket gardait la moitié d'un short, migration « finie »). Une fois calme, il part entier."""
    from voilaclip import jobs, migration, storage
    from voilaclip.models import now
    monkeypatch.setattr(migration, "CALME_SECONDES", 60)
    _, _, rels = _fichiers(3)
    _vieillir(*rels[:2])
    en_montage = storage.abs_path(rels[2])                          # écrit à l'instant : ffmpeg n'a pas fini
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    job = _tache()
    assert job.status == "queued" and job.attempts == 0 and "en cours d'écriture" in job.error, job.error
    assert 50 < (jobs.utc(job.run_after) - now()).total_seconds() <= 70
    assert sorted(bucket.objets) == sorted(rels[:2])
    assert migration.lire_etat()["migration"]["etat"] == "en cours"
    with open(en_montage, "ab") as fh:                              # ffmpeg reprend, puis finit
        fh.write(os.urandom(700))
    _vieillir(rels[2])
    _relancer_tout_de_suite()
    assert _tourner() == 1 and _tache().status == "done"
    assert bucket.objets[rels[2]]["corps"] == en_montage.read_bytes()
    assert bucket.objets[rels[2]]["meta"]["mtime-ns"] == str(en_montage.stat().st_mtime_ns)


def test_un_fichier_modifie_pendant_son_envoi_n_est_pas_note_range(bucket, monkeypatch):
    """L'écrivain reprend pendant l'envoi (taille ou date changées entre avant et après) : l'objet n'est pas ce
    fichier, il n'est ni noté rangé ni renvoyé tout de suite ; il repart entier une fois calme."""
    from voilaclip import migration, storage
    monkeypatch.setattr(migration, "CALME_SECONDES", 60)
    _, _, rels = _fichiers(2)
    _vieillir(*rels)
    chemin = storage.abs_path(rels[1])
    envoi = bucket.upload_file
    envois = []

    def envoi_puis_ecriture(Filename, Bucket, Key, **kw):
        envois.append(Key)
        r = envoi(Filename, Bucket, Key, **kw)
        if Key == rels[1] and envois.count(Key) == 1:
            with open(chemin, "ab") as fh:
                fh.write(b"x" * 300)
        return r
    monkeypatch.setattr(bucket, "upload_file", envoi_puis_ecriture)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    job = _tache()
    assert job.status == "queued" and "en cours d'écriture" in job.error, job.error
    assert envois == rels                                           # pas renvoyé dans la même passe
    r = migration.Ranges.ouvrir()
    r.fermer()
    assert set(r.cles) == {rels[0]}
    _vieillir(rels[1])
    _relancer_tout_de_suite()
    assert _tourner() == 1 and _tache().status == "done"
    assert bucket.objets[rels[1]]["corps"] == chemin.read_bytes() and envois == [*rels, rels[1]]


def test_un_fichier_supprime_pendant_la_liste_ne_fait_pas_echouer_la_passe(bucket, monkeypatch):
    """Purge ou short retiré entre `is_file()` et `stat()` de la liste : le fichier est oublié, la passe continue
    (aucune tentative comptée, aucune trace d'échec)."""
    from pathlib import Path

    from voilaclip import migration, storage
    _, _, rels = _fichiers(3)
    cible = storage.abs_path(rels[1])
    vrai_stat = Path.stat
    vus = []

    def stat(self, *a, **k):
        if self == cible and k.get("follow_symlinks", True):     # is_symlink() passe aussi par ici (lstat)
            vus.append(1)
            if len(vus) == 2:            # juste après is_file() : supprimé à cet instant
                os.unlink(self)
        return vrai_stat(self, *a, **k)
    monkeypatch.setattr(Path, "stat", stat)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    job = _tache()
    assert (job.status, job.attempts) == ("done", 1) and "FileNotFoundError" not in (job.error or ""), job.error
    assert sorted(bucket.objets) == sorted([rels[0], rels[2]])


def test_la_cible_du_stockage_change_tout_est_relu(bucket, monkeypatch):
    """L'état dit « rangé » pour UN bucket (adresse, bucket, préfixe) : si la cible change, il ne vaut plus rien —
    sans quoi la migration vers le nouveau bucket se disait finie sans rien envoyer. Et « relire » relit tout à la
    demande (objets effacés derrière notre dos), sans renvoyer ce qui y est."""
    from voilaclip import config, migration, storage
    _, _, rels = _fichiers(3)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1 and len(bucket.objets) == 3
    monkeypatch.setenv("S3_BUCKET", "autre-bucket")
    config.reload_settings()
    autre = FauxS3(page=3)
    storage.installer_client(autre, "autre-bucket")
    assert migration.demander("a_blanc")[0] == 202 and _tourner() == 1
    assert migration.lire_etat()["bilans"]["a_blanc"]["a_ranger"] == 3
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1 and _tache().status == "done"
    assert sorted(autre.objets) == sorted(rels)
    del autre.objets[rels[0]]                                       # effacé derrière notre dos
    vus = _espionner(autre, monkeypatch)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1 and vus["envois"] == []
    assert migration.demander("migrer", relire=True)[0] == 202 and _tourner() == 1 and _tache().status == "done"
    assert vus["envois"] == [rels[0]] and set(vus["tetes"]) >= set(rels)
    assert sorted(autre.objets) == sorted(rels)


@pytest.mark.parametrize("abime", ["absent", "illisible", "mauvaise_forme"])
def test_etat_abime_ou_absent_la_migration_repart_en_relisant_le_stockage(bucket, client, monkeypatch, abime):
    from sqlalchemy import select

    from voilaclip import db, migration
    from voilaclip.models import User
    _, _, rels = _fichiers(3)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    d = migration.dossier()
    for nom, mauvais in (("etat.json", {"migration": "x", "bilans": [], "acces": 3, "erreurs": {"k": 1}}),
                         ("ranges.json", {"k": 3, rels[0]: [1], rels[1]: "x"})):
        if abime == "absent":
            (d / nom).unlink()
        elif abime == "illisible":
            (d / nom).write_text('{"migr', encoding="utf-8")
        else:
            (d / nom).write_text(json.dumps(mauvais), encoding="utf-8")
    assert client.get("/api/admin/stockage", headers=CLE).status_code == 200
    login(client, "Admin")
    with db.session() as s:
        s.scalar(select(User).where(User.name == "Admin")).is_admin = True
    assert client.get("/admin/sante").status_code == 200
    vus = _espionner(bucket, monkeypatch)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1 and _tache().status == "done"
    assert vus["envois"] == [] and set(vus["tetes"]) >= set(rels[:2])     # relus au stockage, rien renvoyé
    mig = client.get("/api/admin/stockage", headers=CLE).json()["migration"]
    assert mig["etat"] == "finie" and mig["fichiers_ranges"] == 3


def test_l_envoi_interrompu_par_un_arret_est_abandonne_a_la_reprise(bucket, monkeypatch):
    """L'arrêt tombe pendant l'envoi en plusieurs parties d'un gros fichier : ses parties, facturées sans être
    visibles, sont abandonnées dès la reprise en rangement « local » (personne d'autre n'envoie cette clé) — pas
    seulement à la fin de la migration, et seulement si elles ont plus de 6 h. Un autre envoi n'est pas touché."""
    from voilaclip import migration, worker
    monkeypatch.setattr(migration, "GROS", 1000)          # chaque fichier est « gros » : noté en cours avant l'envoi
    _, _, rels = _fichiers(3)
    autre = {"Key": "comptes/" + "a" * 32 + "/" + "b" * 32 + "/source.mp4", "UploadId": "autre",
             "Initiated": datetime.now(UTC) - timedelta(minutes=5)}
    bucket.envois_inacheves.append(dict(autre))
    envoi = bucket.upload_file
    coupe = []

    def envoi_interrompu(Filename, Bucket, Key, **kw):
        if Key == rels[1] and not coupe:
            coupe.append(Key)
            bucket.envois_inacheves.append({"Key": Key, "UploadId": "coupe", "Initiated": datetime.now(UTC)})
            worker._sur_arret(15, None)
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", envoi_interrompu)
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(worker, "_moi", "w-stockage")
    assert migration.demander("migrer")[0] == 202
    with pytest.raises(SystemExit):
        worker.run_one("w-stockage", list(migration.KINDS))
    assert migration.lire_etat()["migration"]["en_cours"]["cle"] == rels[1]
    assert _tourner() == 1 and _tache().status == "done" and sorted(bucket.objets) == sorted(rels)
    assert [e["UploadId"] for e in bucket.envois_inacheves] == ["autre"]


@pytest.mark.parametrize("fichier", ["etat.json", "ranges.json"])
def test_arret_pendant_l_ecriture_du_fichier_d_etat(bucket, monkeypatch, fichier):
    """SIGTERM pendant l'écriture d'un fichier d'état (avant le renommage) : le fichier voisin reste, l'ancien état
    est entier ; la reprise efface le voisin et ne renvoie rien de ce que le journal a noté."""
    from voilaclip import migration, worker
    _, _, rels = _fichiers(3)
    vrai_replace = os.replace
    coupe = []

    def replace(a, b, *args, **kw):
        if str(b).endswith(fichier) and not coupe and (fichier == "etat.json" or bucket.objets):
            coupe.append(b)
            worker._sur_arret(15, None)
        return vrai_replace(a, b, *args, **kw)
    monkeypatch.setattr(migration.os, "replace", replace)
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(worker, "_moi", "w-stockage")
    assert migration.demander("migrer")[0] == 202
    with pytest.raises(SystemExit):
        worker.run_one("w-stockage", list(migration.KINDS))
    monkeypatch.setattr(migration.os, "replace", vrai_replace)
    d = migration.dossier()
    assert coupe and list(d.glob("*.tmp"))
    deja = sorted(bucket.objets)
    vus = _espionner(bucket, monkeypatch)
    assert _tourner() == 1 and _tache().status == "done" and sorted(bucket.objets) == sorted(rels)
    assert not set(vus["envois"]) & set(deja) and not list(d.glob("*.tmp"))


def test_processus_tue_net_pendant_un_envoi(bucket, monkeypatch):
    """SIGKILL (mémoire, machine) pendant un envoi : rien ne s'exécute plus, la tâche reste « running » ; une fois
    son verrou périmé, elle repart (essai compté : borné par TENTATIVES), sans renvoyer ce qui était rangé."""
    from voilaclip import db, migration, worker
    from voilaclip.models import Job, now
    _, _, rels = _fichiers(4)

    class Tue(BaseException):
        pass
    envoi = bucket.upload_file

    def envoi_tue(Filename, Bucket, Key, **kw):
        if Key == rels[2]:
            raise Tue()
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", envoi_tue)
    assert migration.demander("migrer")[0] == 202
    with pytest.raises(Tue):
        worker.run_one("w-tue", list(migration.KINDS))
    with db.session() as s:
        job = s.get(Job, _tache().id)
        assert job.status == "running"
        job.locked_at = now() - timedelta(minutes=5)                 # verrou périmé (STALE_AFTER : 4 min)
    monkeypatch.setattr(bucket, "upload_file", envoi)
    vus = _espionner(bucket, monkeypatch)
    assert _tourner() == 1 and _tache().status == "done" and sorted(bucket.objets) == sorted(rels)
    assert vus["envois"] == rels[2:] and not set(vus["tetes"]) & set(rels[:2])
    assert _tache().attempts <= 2


def test_verrou_perime_pendant_un_tres_gros_fichier_aucune_reprise_en_double(bucket, monkeypatch):
    """Envoi plus long que le verrou périmé : la tâche signe sa présence (fil du worker) et aucun autre worker ne la
    prend ; et même reprise ailleurs, la migration ne tournerait pas deux fois sur la machine (verrou de fichier)."""
    import threading
    import types

    from voilaclip import db, jobs, migration, worker
    from voilaclip.models import Job

    class SignatureRapide(threading.Event):
        def wait(self, timeout=None):
            return super().wait(None if timeout is None else timeout / 300)      # 60 s → 0,2 s
    monkeypatch.setattr(worker, "threading", types.SimpleNamespace(Event=SignatureRapide, Thread=threading.Thread))
    monkeypatch.setattr(jobs, "STALE_AFTER", timedelta(seconds=1))
    _, _, rels = _fichiers(2)
    envoi = bucket.upload_file
    repris, doubles = [], []

    def envoi_long(Filename, Bucket, Key, **kw):
        if Key == rels[0] and not repris:
            for _ in range(12):                                      # 2,4 s : plus de deux fois le verrou périmé
                time.sleep(0.2)
                repris.append(jobs.claim("w-autre", list(migration.KINDS)) is not None)
            with db.session() as s:
                payload = dict(s.get(Job, _tache().id).payload)
            try:                                                     # la même opération lancée en même temps ici
                migration.migrer(payload)
            except jobs.Later as exc:
                doubles.append(str(exc))
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", envoi_long)
    assert migration.demander("migrer")[0] == 202
    assert worker.run_one("w-stockage", list(migration.KINDS))
    assert repris and not any(repris)
    assert doubles == ["une autre opération du stockage tient encore cette machine"]
    assert _tache().status == "done" and sorted(bucket.objets) == sorted(rels)


def test_cle_fausse_sans_essai_brule_et_les_routes_repondent_tout_de_suite(bucket, client):
    from voilaclip import jobs, migration
    from voilaclip.models import now
    _fichiers(2)
    bucket.refus = "InvalidAccessKeyId"
    assert client.post("/api/admin/stockage/operations", json={"operation": "a_blanc"}, headers=CLE).status_code == 202
    assert _tourner() == 1
    bilan = migration.lire_etat()["bilans"]["a_blanc"]
    assert bilan["code"] == 1 and any("ACCÈS AU STOCKAGE EN ÉCHEC : ClientError InvalidAccessKeyId" in ligne
                                      for ligne in bilan["lignes"])
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    job = _tache()
    assert (job.status, job.attempts) == ("queued", 0) and "InvalidAccessKeyId" in job.error
    assert jobs.utc(job.run_after) > now() + timedelta(minutes=9) and migration.lire_etat()["erreurs"] == {}
    for panne in (False, True):
        bucket.panne = panne
        appels, t0 = len(bucket.appels), time.monotonic()
        etat = client.get("/api/admin/stockage", headers=CLE)
        assert etat.status_code == 200 and len(bucket.appels) == appels and time.monotonic() - t0 < 2
        assert etat.json()["migration"]["etat"] == "en attente du stockage"
        assert etat.json()["acces"]["raison"] == "ClientError InvalidAccessKeyId"
    assert client.post("/api/admin/stockage/arreter", headers=CLE).status_code == 200
    assert _tourner() == 1 and _tache().status == "done"
    assert migration.lire_etat()["migration"]["etat"] == "arrêtée"


def test_rien_de_secret_ni_au_journal_ni_dans_l_etat(bucket, client, monkeypatch, caplog):
    import logging

    from voilaclip import config, migration, storage
    from voilaclip.objets import Indisponible
    monkeypatch.setenv("S3_ACCESS_KEY", "CLE-ACCES-A-TAIRE-7Q2")
    monkeypatch.setenv("S3_SECRET_KEY", "SECRET-A-TAIRE-9X4")
    config.reload_settings()
    storage.installer_client(bucket, "faux-bucket")
    caplog.set_level(logging.INFO)
    _, _, rels = _fichiers(3)
    envoi = bucket.upload_file

    def refuse(Filename, Bucket, Key, **kw):
        if Key == rels[1]:
            raise Indisponible("stockage objet : envoi en échec (AccessDenied)")
        return envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(bucket, "upload_file", refuse)
    for operation in ("a_blanc", "migrer", "orphelins", "rapatrier"):
        assert migration.demander(operation)[0] == 202 and _tourner() >= 1
        for _ in range(6):                      # la migration revient pour le fichier refusé, jusqu'à l'écarter
            if _tache().status != "queued":
                break
            _relancer_tout_de_suite()
            _tourner()
        assert _tache().status == "done"
    bucket.panne = True
    assert migration.demander("a_blanc")[0] == 202 and _tourner() == 1
    textes = [caplog.text, client.get("/api/admin/stockage", headers=CLE).text,
              *(p.read_text(encoding="utf-8") for p in migration.dossier().iterdir() if p.is_file())]
    for secret in ("CLE-ACCES-A-TAIRE-7Q2", "SECRET-A-TAIRE-9X4", JETON, "X-Amz-Signature"):
        assert not any(secret in t for t in textes), secret


def test_retour_arriere_sans_place_rien_n_est_ramene(bucket, monkeypatch):
    import shutil
    from collections import namedtuple

    from voilaclip import migration, storage
    _, _, rels = _fichiers(2)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    for rel in rels:
        storage.abs_path(rel).unlink()
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(100, 99, 1))
    assert migration.demander("rapatrier", appliquer=True)[0] == 202 and _tourner() == 1
    bilan = migration.lire_etat()["bilans"]["rapatrier"]
    assert bilan["code"] == 1 and any("PLACE INSUFFISANTE" in r for r in bilan["resumes"])
    assert "download_file" not in bucket.appels and _tache().status == "done"
    assert not any(storage.abs_path(rel).exists() for rel in rels)


def test_retour_arriere_n_ecrase_jamais_un_fichier_plus_recent_du_disque(bucket):
    """Le bucket garde une version plus ancienne (short remonté depuis, ou rangé pendant qu'il s'écrivait) : le retour
    arrière ne l'écrase JAMAIS sur le disque (avant : toute autre taille était « à ramener ») ; il ramène ce qui manque
    et ce dont l'objet est plus récent."""
    from voilaclip import migration, storage
    _, _, rels = _fichiers(3)
    _vieillir(*rels)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    remonte = storage.abs_path(rels[1])
    remonte.write_bytes(os.urandom(5000))                           # remonté après la migration : plus récent
    nouveau = remonte.read_bytes()
    storage.abs_path(rels[2]).unlink()
    tronque = storage.abs_path(rels[0])                              # plus ancien que l'objet : ramené
    tronque.write_bytes(b"x" * 10)
    _vieillir(rels[0], secondes=7200)
    assert migration.demander("rapatrier", appliquer=True)[0] == 202 and _tourner() == 1
    assert remonte.read_bytes() == nouveau
    for rel in (rels[0], rels[2]):
        assert storage.abs_path(rel).read_bytes() == bucket.objets[rel]["corps"]
    bilan = migration.lire_etat()["bilans"]["rapatrier"]
    assert bilan["code"] == 0 and any("2 à ramener" in r and "1 gardé(s)" in r for r in bilan["resumes"]), bilan


@pytest.mark.parametrize("quoi", ["tache_courte", "arret"])
def test_le_retour_arriere_cede_la_place_et_s_arrete_entre_deux_fichiers(bucket, monkeypatch, quoi):
    """Sans worker dédié (WORKERS_MIGRATION=0, l'état après la bascule de la prod), le retour arrière tourne dans le
    worker des tâches courtes : il lui cède la place dès qu'un post attend, et s'arrête sur demande, entre deux
    fichiers (avant : une passe de 240 s entière, posts en attente)."""
    from voilaclip import db, jobs, migration, pipeline, storage, worker
    monkeypatch.setattr(migration, "CONTROLE_SECONDES", 0.0)
    _, _, rels = _fichiers(3)
    assert migration.demander("migrer")[0] == 202 and _tourner() == 1
    for rel in rels:
        storage.abs_path(rel).unlink()
    ordre = []
    monkeypatch.setitem(pipeline.HANDLERS, "essai_court", lambda payload: ordre.append("court"))
    recevoir = bucket.download_file

    def puis_un_post(Bucket, Key, Filename, **kw):
        ordre.append(Key)
        if len(ordre) == 1:
            if quoi == "arret":
                assert migration.arreter()[0] == 200
            else:
                with db.session() as s:
                    jobs.enqueue(s, "essai_court", {})
        return recevoir(Bucket, Key, Filename, **kw)
    monkeypatch.setattr(bucket, "download_file", puis_un_post)
    assert migration.demander("rapatrier", appliquer=True)[0] == 202
    while worker.run_one("w-reste", None, ["ingest", "analyze", "render"]):
        pass
    bilan = migration.lire_etat()["bilans"]["rapatrier"]
    if quoi == "arret":
        assert len(ordre) == 1 and "arrêté à la demande" in bilan["resume"]
        assert sum(storage.abs_path(rel).exists() for rel in rels) == 1
    else:
        assert ordre[1] == "court" and len(ordre) == 4 and bilan["code"] == 0
        assert all(storage.abs_path(rel).exists() for rel in rels)
    assert _tache().status == "done"


def test_l_etat_dit_le_releve_du_stockage_en_rangement_objet(bucket, client, monkeypatch):
    """Après la bascule, l'orchestrateur n'a pas la page Santé (session d'administrateur) : la route d'état donne le
    dernier relevé du stockage, lu dans son fichier (aucun appel au stockage)."""
    from voilaclip import config, storage
    assert client.get("/api/admin/stockage", headers=CLE).json()["releve"] is None
    monkeypatch.setenv("STOCKAGE", "objet")
    config.reload_settings()
    storage.installer_client(bucket, "faux-bucket")
    _fichiers(2)
    for chemin in storage.root().joinpath("comptes").rglob("*.mp4"):
        storage.publier(storage.rel(chemin))
    storage.releve(force=True)
    appels = len(bucket.appels)
    releve = client.get("/api/admin/stockage", headers=CLE).json()["releve"]
    assert len(bucket.appels) == appels
    assert releve["objets"] == 2 and releve["complet"] is True and releve["le"]


def test_apres_la_bascule_les_originaux_ranges_des_videos_purgees_sont_retrouves(bucket, monkeypatch):
    """16/11, en production : sous pression de place, le rangement « local » retirait du disque le fichier d'origine
    des vidéos finies (« purgées », réimportables) alors que la migration venait de le copier dans le stockage. Après
    la bascule, la migration de rattrapage le leur rend : elles sont de nouveau remontables, sans retéléchargement."""
    from voilaclip import config, db, migration, storage
    from voilaclip.models import Source, now
    acc = _compte("Retrouve")
    ids = {}
    for nom, champs in (("rangee", {}), ("jamais_rangee", {}), ("trop_vieille", {"created_at": now() - timedelta(days=30)}),
                        ("envoyee", {"kind": "upload"}), ("encore_la", {})):
        ids[nom] = _source(acc, kind=champs.pop("kind", "twitch_vod"), **champs)
    for nom in ("rangee", "trop_vieille", "envoyee", "encore_la"):
        _fichier(acc, ids[nom], "source.mp4", 5000)
    # avant la bascule (« local ») : la migration copie tout, puis la garde de place purge trois vidéos du disque
    assert migration.demander("migrer")[0] == 202 and _tourner() >= 1
    with db.session() as s:
        for nom in ("rangee", "jamais_rangee", "trop_vieille", "envoyee"):
            src = s.get(Source, ids[nom])
            src.purged_at, src.file_path = now(), ""
            storage.abs_path(f"comptes/{acc}/{src.id}/source.mp4").unlink(missing_ok=True)
        s.get(Source, ids["encore_la"]).file_path = f"comptes/{acc}/{ids['encore_la']}/source.mp4"
    # « local » : rien n'est retrouvé (l'application ne lit pas le stockage)
    assert migration.demander("migrer")[0] == 202 and _tourner() >= 1
    with db.session() as s:
        assert s.get(Source, ids["rangee"]).file_path == ""
    # la bascule, puis la migration de rattrapage
    monkeypatch.setenv("STOCKAGE", "objet")
    config.reload_settings()
    storage.installer_client(bucket, "faux-bucket")
    assert migration.demander("migrer")[0] == 202 and _tourner() >= 1
    with db.session() as s:
        etats = {nom: (s.get(Source, i).file_path, s.get(Source, i).purged_at is None) for nom, i in ids.items()}
    assert etats["rangee"] == (f"comptes/{acc}/{ids['rangee']}/source.mp4", True)       # retrouvée : de nouveau remontable
    assert etats["jamais_rangee"] == ("", False)                 # rien dans le stockage : elle reste à réimporter
    assert etats["trop_vieille"] == ("", False)                  # passé la durée de garde : sa purge est voulue
    assert etats["envoyee"] == ("", False)                       # fichier envoyé par le streamer : jamais par ce chemin
    assert etats["encore_la"][1] is True
    assert storage.local(etats["rangee"][0]).stat().st_size == 5000                       # rapatriée à la demande
    assert "1 vidéo(s) d'origine retrouvée(s)" in (migration.lire_etat().get("bilans") or {}).get("migrer", {}).get("resume", "")
