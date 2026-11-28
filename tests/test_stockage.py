"""Rangement des fichiers dans le stockage objet (voilaclip/storage.py, voilaclip/objets.py), sans réseau : un faux
client S3 en mémoire (tests/faux_s3.py) tient lieu de bucket.

- la porte unique : publier, rapatrier, exister, lister, supprimer (par préfixe), adresse signée et plages ;
- le cache local : il ne retire que ce qui est SÛREMENT rangé, jamais ce qu'une tâche utilise, les plus anciens
  d'abord ; « liberer_place » et la garde de place ne perdent plus rien ;
- le service des médias : redirection signée pour une vidéo, relais pour une miniature, mêmes contrôles d'accès ;
- les suppressions (purge, espace supprimé, short remplacé) effacent aussi les objets ;
- une panne du stockage pendant un montage : le short finit « en échec » proprement, jamais « prêt » sans son
  fichier rangé, et repart au nouvel essai ;
- en rangement « local », rien ne change.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections import namedtuple
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import login
from faux_s3 import HOTE, FauxS3

VIEUX = time.time() - 3 * 3600      # un usage d'il y a trois heures : au-delà de la grâce du cache


@pytest.fixture()
def objet(env, monkeypatch):
    """Rangement « objet » sur le faux bucket (pages de 3 objets : la pagination est éprouvée)."""
    from voilaclip import config, storage
    monkeypatch.setenv("STOCKAGE", "objet")
    monkeypatch.setenv("S3_ENDPOINT", "https://stockage.test")
    monkeypatch.setenv("S3_BUCKET", "faux-bucket")
    monkeypatch.setenv("S3_ACCESS_KEY", "faux")
    monkeypatch.setenv("S3_SECRET_KEY", "faux")
    config.reload_settings()
    faux = FauxS3(page=3)
    storage.installer_client(faux, "faux-bucket")
    monkeypatch.setattr("voilaclip.objets.PAUSES", (0.0, 0.0))     # nouveaux essais sans attendre
    yield faux
    monkeypatch.undo()
    config.reload_settings()


def _compte(nom="Stockage"):
    from voilaclip import db, services
    with db.session() as s:
        return services.login_user(s, email=f"{nom.lower()}@example.com", name=nom).account_id


def _source(account_id, **valeurs):
    from voilaclip import db
    from voilaclip.models import Source
    with db.session() as s:
        src = Source(account_id=account_id, kind=valeurs.pop("kind", "twitch_vod"),
                     status=valeurs.pop("status", "ready"), duration=60.0, **valeurs)
        s.add(src)
        s.flush()
        return src.id


def _ranger(rel: str, usage: float) -> None:
    """Publie le fichier, puis date son dernier usage (l'envoi l'a lu : sa date d'accès est à l'instant)."""
    from voilaclip import storage
    storage.publier(rel)
    path = storage.abs_path(rel)
    os.utime(path, ns=(int(usage * 1e9), path.stat().st_mtime_ns))


def _fichier(account_id, source_id, nom, taille=1000, *, usage=None) -> str:
    from voilaclip import storage
    path = storage.source_dir(account_id, source_id) / nom
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(taille))
    if usage is not None:
        os.utime(path, (usage, usage))
    return storage.rel(path)


# ---------------------------------------------------------------- configuration

@pytest.fixture()
def local(env, monkeypatch):
    """Rangement « local », même quand la suite tourne en « objet » (VC_TESTS_STOCKAGE=objet)."""
    from voilaclip import config
    for nom in ("STOCKAGE", "S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.setenv(nom, "")
    config.reload_settings()
    yield
    monkeypatch.undo()
    config.reload_settings()


def test_le_rangement_se_choisit_par_la_configuration(local, monkeypatch):
    from voilaclip import config
    assert config.settings.stockage == "local"                                 # sans S3_BUCKET : le disque
    for nom, valeur in (("S3_ENDPOINT", "https://stockage.test"), ("S3_BUCKET", "b"), ("S3_ACCESS_KEY", "k"),
                        ("S3_SECRET_KEY", "secret-qui-ne-doit-pas-sortir")):
        monkeypatch.setenv(nom, valeur)
    monkeypatch.delenv("STOCKAGE")
    reglages = config.reload_settings()
    assert reglages.stockage == "objet"                                        # dès que S3_BUCKET est posé
    assert "secret-qui-ne-doit-pas-sortir" not in repr(reglages) and "'k'" not in repr(reglages)
    monkeypatch.setenv("STOCKAGE", "local")
    assert config.reload_settings().stockage == "local"                        # réglage explicite
    monkeypatch.setenv("STOCKAGE", "objet")
    monkeypatch.setenv("S3_SECRET_KEY", "")
    with pytest.raises(RuntimeError, match="S3_SECRET_KEY"):                   # on échoue fermé
        config.reload_settings()
    monkeypatch.setenv("STOCKAGE", "local")
    config.reload_settings()


def test_en_rangement_local_rien_ne_change(local):
    from voilaclip import storage
    acc = _compte()
    src = _source(acc)
    rel = _fichier(acc, src, "shorts/x.mp4")
    assert storage.mode() == "local" and storage.publier(rel) == rel
    assert storage.local(rel) == storage.abs_path(rel) and storage.existe(rel)
    absent = f"comptes/{acc}/{src}/shorts/absent.mp4"
    assert storage.local(absent) == storage.abs_path(absent) and not storage.existe(absent)   # comme abs_path
    assert storage.entretenir_cache()["retires"] == 0 and storage.origine_objets() == ""
    assert storage.lister(f"comptes/{acc}/") == [(rel, 1000)]
    storage.supprimer_prefixe(f"comptes/{acc}/{src}/shorts/x")
    assert not storage.abs_path(rel).exists()


# ---------------------------------------------------------------- la porte unique

def test_publier_rapatrier_lister_supprimer(objet):
    from voilaclip import storage
    acc = _compte()
    src = _source(acc)
    rel = _fichier(acc, src, "source.mp4", 5000)
    path = storage.abs_path(rel)
    contenu, mtime = path.read_bytes(), path.stat().st_mtime_ns
    assert storage.publier(rel) == rel
    obj = objet.objets[rel]
    assert obj["corps"] == contenu and obj["type"] == "video/mp4" and obj["meta"] == {"mtime-ns": str(mtime)}
    assert storage.sur(path)
    envois = objet.appels.count("upload_file")
    storage.publier(rel)                                       # déjà rangé tel quel : rien n'est renvoyé
    assert objet.appels.count("upload_file") == envois
    path.unlink()
    assert storage.existe(rel)                                 # plus sur le disque, mais rangé
    assert storage.local(rel) == path and path.read_bytes() == contenu   # rapatrié
    assert path.stat().st_mtime_ns == mtime and storage.sur(path)      # même date : reconnu comme rangé
    # Une version locale plus récente (remontage) n'est jamais prise pour rangée.
    path.write_bytes(b"autre")
    assert not storage.sur(path)
    for i in range(7):
        _fichier(acc, src, f"shorts/s{i}.jpg", 10 + i)
        storage.publier(f"comptes/{acc}/{src}/shorts/s{i}.jpg")
    assert len(storage.lister(f"comptes/{acc}/{src}/shorts/")) == 7     # trois pages de 3
    assert storage.supprimer_prefixe(f"comptes/{acc}/{src}/shorts/") == 7
    assert storage.lister(f"comptes/{acc}/{src}/shorts/") == []
    assert not (storage.source_dir(acc, src) / "shorts").exists()
    storage.supprimer(rel)
    assert rel not in objet.objets and not path.exists() and not storage.existe(rel)


def test_suppression_par_prefixe_bornee_a_un_espace(objet):
    from voilaclip import storage
    a, b = _compte("A"), _compte("B")
    for acc in (a, b):
        src = _source(acc)
        storage.publier(_fichier(acc, src, "source.mp4"))
        storage.publier(_fichier(acc, src, "shorts/x.mp4"))
    for refuse in ("", "comptes/", "comptes", "comptes/../", "essais/x/", "comptes/./x"):
        with pytest.raises(ValueError):
            storage.supprimer_prefixe(refuse)
    storage.supprimer_prefixe(f"comptes/{a}/")
    assert objet.cles(f"comptes/{a}/") == [] and len(objet.cles(f"comptes/{b}/")) == 2


def test_adresse_signee_et_plages(objet):
    from voilaclip import storage
    acc = _compte()
    src = _source(acc)
    rel = _fichier(acc, src, "shorts/v.mp4", 4096)
    storage.publier(rel)
    url = storage.adresse(rel, telecharger_sous="mon-short-été.mp4")
    assert url.startswith(HOTE + "/") and "X-Amz-Expires=3600" in url
    code, corps, entetes = objet.lire_adresse(url, (100, 199))
    assert code == 206 and corps == storage.abs_path(rel).read_bytes()[100:200]
    assert entetes["Content-Range"] == "bytes 100-199/4096"
    assert entetes["Content-Disposition"] == "attachment; filename*=utf-8''mon-short-%C3%A9t%C3%A9.mp4"
    assert storage.origine_objets() == HOTE
    assert storage.objets().lire_plage(rel, 0, 9) == storage.abs_path(rel).read_bytes()[:10]


def test_panne_du_stockage_bornee(objet):
    from voilaclip import storage
    acc = _compte()
    src = _source(acc)
    rel = _fichier(acc, src, "shorts/v.mp4")
    objet.panne = True
    with pytest.raises(storage.Indisponible) as exc:
        storage.publier(rel)
    assert objet.appels.count("head_object") <= 3                       # trois essais, pas une boucle sans fin
    assert "faux" not in str(exc.value)                                 # ni clé, ni bucket, ni adresse au message
    objet.panne = False
    storage.publier(rel)
    storage.abs_path(rel).unlink()
    objet.panne = True
    with pytest.raises(storage.Indisponible):
        storage.local(rel)
    assert not storage.abs_path(rel).exists() and not list(storage.abs_path(rel).parent.glob("*.dl"))


# ---------------------------------------------------------------- le cache local

def test_le_cache_ne_retire_que_ce_qui_est_surement_range(objet, monkeypatch):
    import dataclasses

    from voilaclip import config, db, jobs, storage
    from voilaclip.models import Moment, Short
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, cache_max_go=1e-9, min_free_gb=0))
    acc = _compte()
    finie, occupee, montee = _source(acc), _source(acc, status="analyzing"), _source(acc)
    range_vieux = _fichier(acc, finie, "source.mp4", 3 * 1024 ** 2, usage=VIEUX)
    _ranger(range_vieux, VIEUX)
    miniature = _fichier(acc, finie, "shorts/a-miniature-0.jpg", 1000, usage=VIEUX)
    _ranger(miniature, VIEUX)
    jamais_range = _fichier(acc, finie, "shorts/b.mp4", 3 * 1024 ** 2, usage=VIEUX)
    change = _fichier(acc, finie, "shorts/c.mp4", 3 * 1024 ** 2, usage=VIEUX)
    storage.publier(change)
    os.utime(storage.abs_path(change), (VIEUX, VIEUX - 60))       # modifié depuis : la version rangée est autre
    recent = _fichier(acc, finie, "shorts/d.mp4", 3 * 1024 ** 2)
    storage.publier(recent)                                         # utilisé à l'instant : reste
    travail = _fichier(acc, finie, "w/analyse/audio.pcm", 2 * 1024 ** 2, usage=VIEUX)   # se refait : peut partir
    provisoire = _fichier(acc, finie, "shorts/e.mp4.partiel", 1000, usage=VIEUX)
    en_analyse = _fichier(acc, occupee, "source.mp4", 3 * 1024 ** 2, usage=VIEUX)
    _ranger(en_analyse, VIEUX)
    en_montage = _fichier(acc, montee, "source.mp4", 3 * 1024 ** 2, usage=VIEUX)
    _ranger(en_montage, VIEUX)
    with db.session() as s:                                         # un montage tourne sur cette vidéo
        m = Moment(account_id=acc, source_id=montee, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=montee, moment_id=m.id, status="rendering")
        s.add(sh)
        s.flush()
        jobs.enqueue(s, "render", {"short_id": sh.id}, account_id=acc)
    assert jobs.claim("w", ["render"]) is not None

    rapport = storage.entretenir_cache()
    restent = {r for r in (range_vieux, miniature, jamais_range, change, recent, travail, provisoire, en_analyse,
                           en_montage) if storage.abs_path(r).exists()}
    assert restent == {jamais_range, change, recent, provisoire, en_analyse, en_montage}
    assert rapport["retires"] == 3
    # Rien n'est perdu : ce qui est parti du disque revient du stockage à la demande.
    assert storage.local(range_vieux).stat().st_size == 3 * 1024 ** 2
    assert storage.local(miniature).is_file()


def test_les_plus_anciens_partent_d_abord_et_les_miniatures_en_dernier(objet, monkeypatch):
    import dataclasses

    from voilaclip import config, storage
    acc = _compte()
    src = _source(acc)
    ages = {}
    for nom, age in (("shorts/vieux.mp4", 9), ("shorts/moyen.mp4", 6), ("shorts/neuf.mp4", 3),
                     ("shorts/x-miniature-0.jpg", 10)):
        taille = 1000 if nom.endswith(".jpg") else 3 * 1024 ** 2
        rel = _fichier(acc, src, nom, taille, usage=time.time() - age * 3600)
        _ranger(rel, time.time() - age * 3600)
        ages[nom] = rel
    total = storage.taille_cache()
    # Place pour un seul gros fichier de moins : le plus anciennement utilisé part, la miniature (plus vieille) reste.
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, cache_max_go=(total - 2 * 1024 ** 2) / 1024 ** 3, min_free_gb=0))
    assert storage.entretenir_cache()["retires"] == 1
    assert not storage.abs_path(ages["shorts/vieux.mp4"]).exists()
    assert all(storage.abs_path(ages[n]).exists() for n in ("shorts/moyen.mp4", "shorts/neuf.mp4",
                                                              "shorts/x-miniature-0.jpg"))


def test_liberer_place_et_garde_de_place_ne_perdent_plus_rien(objet, monkeypatch):
    import dataclasses

    from voilaclip import config, db, pipeline, services, storage
    from voilaclip.models import Source
    acc = _compte()
    src = _source(acc, kind="twitch_vod", status="ready")
    rel = _fichier(acc, src, "source.mp4", 3 * 1024 ** 2, usage=VIEUX)
    _ranger(rel, VIEUX)
    with db.session() as s:
        s.get(Source, src).file_path = rel
    Usage = namedtuple("Usage", "total used free")
    libre = {"go": 3.0}
    monkeypatch.setattr(shutil, "disk_usage", lambda chemin: Usage(160 * 1024 ** 3, 0, int(libre["go"] * 1024 ** 3)))
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, min_free_gb=12))

    def libere(**kw):   # le faux disque gagne la place du fichier retiré
        rapport = vrai(**kw)
        libre["go"] += 30 * rapport["retires"]
        return rapport
    vrai = storage.entretenir_cache
    monkeypatch.setattr(storage, "entretenir_cache", libere)
    services.disk_room()                                   # la garde fait de la place au lieu de refuser
    assert not storage.abs_path(rel).exists()
    with db.session() as s:
        row = s.get(Source, src)
        assert row.file_path == rel and row.purged_at is None    # rien à réimporter : la vidéo reste montable
    assert storage.local(rel).is_file()
    libre["go"] = 3.0
    os.utime(storage.abs_path(rel), ns=(int(VIEUX * 1e9), os.stat(storage.abs_path(rel)).st_mtime_ns))
    assert pipeline.liberer_place() == 1
    with db.session() as s:
        assert s.get(Source, src).purged_at is None


# ---------------------------------------------------------------- service des médias

def test_media_redirige_la_video_et_relaie_la_miniature(objet, client):
    from voilaclip import db, storage
    from voilaclip.models import Moment, Short, User
    login(client, "Media")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Media").one().account_id
    src = _source(acc)
    video = _fichier(acc, src, "shorts/v.mp4", 50_000)
    image = _fichier(acc, src, "shorts/v-miniature-0.jpg", 2000)
    for rel in (video, image):
        storage.publier(rel)
        storage.abs_path(rel).unlink()                     # retirés du cache : seulement dans le stockage
    with db.session() as s:
        m = Moment(account_id=acc, source_id=src, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        s.add(Short(account_id=acc, source_id=src, moment_id=m.id, status="ready", video_path=video,
                    thumbs=[{"landscape": image, "vertical": image}]))
    r = client.get(f"/media/{video}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith(HOTE + "/")
    assert r.headers["cache-control"] == "private, max-age=300"
    code, corps, _ = objet.lire_adresse(r.headers["location"], (0, 99))           # le navigateur lit par plages
    assert code == 206 and corps == objet.objets[video]["corps"][:100]
    assert f"media-src 'self' data: blob: {HOTE}" in r.headers["content-security-policy"]
    assert "img-src 'self' data: blob:;" in r.headers["content-security-policy"]   # rien d'autre d'ouvert
    r = client.get(f"/media/{image}")
    assert r.status_code == 200 and r.content == objet.objets[image]["corps"]      # relayée depuis le cache
    assert r.headers["cache-control"] == "private, max-age=3600"
    assert storage.abs_path(image).is_file()
    n = objet.appels.count("download_file")
    for _ in range(48):                                      # une page de 48 miniatures : lectures locales
        assert client.get(f"/media/{image}").status_code == 200
    assert objet.appels.count("download_file") == n
    # Mêmes contrôles d'accès qu'avant : un autre compte, un chemin hors du compte, un fichier absent.
    assert client.get(f"/media/comptes/{acc}/{src}/shorts/absent.mp4", follow_redirects=False).status_code == 404
    login(client, "Autre")
    assert client.get(f"/media/{video}", follow_redirects=False).status_code == 404
    login(client, "Media")
    storage.abs_path(image).unlink()
    storage.installer_client(objet, "faux-bucket")             # oublie ce qui était connu du stockage
    objet.panne = True
    assert client.get(f"/media/{image}").status_code == 503     # stockage injoignable : 503, pas une page cassée
    assert client.get(f"/media/{video}", follow_redirects=False).status_code == 503


def test_page_partagee_et_telechargement_par_adresse_signee(objet, client):
    from voilaclip import db, partage, storage
    from voilaclip.models import Moment, Short, User
    login(client, "Partage")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Partage").one().account_id
    src = _source(acc)
    with db.session() as s:
        m = Moment(account_id=acc, source_id=src, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src, moment_id=m.id, status="ready", title="Été fou")
        s.add(sh)
        s.flush()
        short_id = sh.id
    video = _fichier(acc, src, f"shorts/{short_id}.mp4", 20_000)
    image = _fichier(acc, src, f"shorts/{short_id}-miniature-0-v.jpg", 500)
    paysage = _fichier(acc, src, f"shorts/{short_id}-miniature-0.jpg", 500)
    for rel in (video, image, paysage):
        storage.publier(rel)
        storage.abs_path(rel).unlink()
    with db.session() as s:
        sh = s.get(Short, short_id)
        sh.video_path, sh.thumbs = video, [{"landscape": paysage, "vertical": image}]
        user = s.query(User).filter(User.name == "Partage").one()
        jeton = partage.create_link(s, user, [short_id], allow_download=True)[1]
    page = client.get(f"/p/{jeton}")
    assert page.status_code == 200 and f"media-src 'self' {HOTE}" in page.headers["content-security-policy"]
    r = client.get(f"/p/{jeton}/video", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith(HOTE)
    assert r.headers["cache-control"] == "private, no-cache"                    # révocation : toujours revérifié
    r = client.get(f"/p/{jeton}/video?dl=1", follow_redirects=False)
    _, _, entetes = objet.lire_adresse(r.headers["location"])
    assert entetes["Content-Disposition"].startswith("attachment;") and short_id[:6] in entetes["Content-Disposition"]
    r = client.get(f"/p/{jeton}/miniature")
    assert r.status_code == 200 and r.content == objet.objets[image]["corps"]


# ---------------------------------------------------------------- suppressions

def test_purge_efface_l_origine_et_garde_les_shorts(objet):
    from voilaclip import db, pipeline, storage
    from voilaclip.models import Source, now
    acc = _compte()
    src = _source(acc)
    origine = _fichier(acc, src, "source.mp4")
    short = _fichier(acc, src, "shorts/s.mp4")
    extrait = _fichier(acc, src, "moments/m.mp4")
    for rel in (origine, short, extrait):
        storage.publier(rel)
    _fichier(acc, src, "w/analyse/audio.pcm")
    with db.session() as s:
        row = s.get(Source, src)
        row.file_path, row.created_at = origine, now() - timedelta(days=30)
    pipeline.purge({})
    assert objet.cles(f"comptes/{acc}/{src}/") == [short]
    assert [p.name for p in storage.source_dir(acc, src).iterdir()] == ["shorts"]
    with db.session() as s:
        row = s.get(Source, src)
        assert row.purged_at is not None and row.file_path == ""


def test_purge_garde_la_video_si_le_stockage_ne_repond_pas(objet):
    from voilaclip import db, pipeline
    from voilaclip.models import Source, now
    acc = _compte()
    src = _source(acc)
    with db.session() as s:
        s.get(Source, src).created_at = now() - timedelta(days=30)
    objet.panne = True
    pipeline.purge({})                                       # le reste de la purge passe (chat, clics…)
    with db.session() as s:
        assert s.get(Source, src).purged_at is None          # repris au prochain passage


def test_suppression_d_un_espace_efface_tous_ses_objets(objet):
    from voilaclip import comptes, db, storage
    from voilaclip.models import Account
    acc, autre = _compte("Parti"), _compte("Reste")
    for compte in (acc, autre):
        src = _source(compte)
        for nom in ("source.mp4", "shorts/a.mp4", "shorts/a-miniature-0.jpg", "moments/m.mp4"):
            storage.publier(_fichier(compte, src, nom))
    with db.session() as s:
        s.delete(s.get(Account, acc))
    comptes.delete_account_files({"account_id": acc})
    assert objet.cles(f"comptes/{acc}/") == [] and storage.lister(f"comptes/{acc}/") == []
    assert not (storage.root() / "comptes" / acc).exists()
    assert len(objet.cles(f"comptes/{autre}/")) == 4         # l'autre espace n'est pas touché


def test_un_short_remplace_par_une_nouvelle_analyse_perd_ses_fichiers(objet):
    from voilaclip import db, services, storage
    from voilaclip.models import Moment, Short
    acc = _compte()
    src = _source(acc)
    with db.session() as s:
        m = Moment(account_id=acc, source_id=src, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src, moment_id=m.id, status="ready")
        s.add(sh)
        s.flush()
        short_id = sh.id
    gardes = [_fichier(acc, src, f"shorts/{short_id}{suffixe}") for suffixe in (".mp4", "-miniature-0.jpg",
                                                                                "-accroche.jpg")]
    voisin = _fichier(acc, src, "shorts/autre.mp4")
    for rel in [*gardes, voisin]:
        storage.publier(rel)
    with db.session() as s:
        services.clear_proposals(s, src)
        assert objet.cles(f"comptes/{acc}/{src}/shorts/{short_id}")     # rien avant la validation
    assert objet.cles(f"comptes/{acc}/{src}/shorts/") == [voisin]
    assert not any(storage.abs_path(r).exists() for r in gardes)


# ---------------------------------------------------------------- panne pendant un montage

@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_panne_pendant_le_montage_puis_nouvel_essai(objet, monkeypatch):
    """Le stockage ne répond plus quand le montage range son short : l'essai est reporté (sans compter de tentative),
    le short n'est jamais dit « prêt » ; si la panne dure au-delà de la patience (2 h), il finit « en échec » avec le
    message neutre après ses essais ; relancé, il se monte et se range."""
    from test_bornes import synth
    from test_recalage import _seed

    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.media import audio
    from voilaclip.models import Job, Short, now
    ids = _seed(synth(24.0, [(7.2, 12.4)]), start=7.0, end=13.0, peak=10.0, short_status="queued")
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(synth(24.0, [(7.2, 12.4)]), 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", "-shortest", str(folder / "source.mp4")], check=True)
    storage.publier(folder / "source.mp4")
    (folder / "source.mp4").unlink()                         # la vidéo d'origine n'est plus que dans le stockage
    with db.session() as s:
        jobs.enqueue(s, "render", {"short_id": ids["short"]}, account_id=ids["account"], max_attempts=2)
    real_publier = storage.publier

    def publier_en_panne(chemin):     # le stockage tombe au moment de ranger le short monté
        objet.panne = True
        try:
            return real_publier(chemin)
        finally:
            objet.panne = False
    monkeypatch.setattr(storage, "publier", publier_en_panne)
    for _ in range(2):                                       # panne courte : reporté, aucun essai consommé
        with db.session() as s:
            s.query(Job).update({Job.run_after: now() - timedelta(seconds=1)})
        assert worker.run_one("w", ["render"])
        with db.session() as s:
            assert s.get(Short, ids["short"]).status != "ready"
            job = s.query(Job).filter(Job.kind == "render").one()
            assert job.status == "queued" and job.attempts == 0
    with db.session() as s:                                  # panne longue : au-delà de la patience
        s.query(Job).update({Job.created_at: now() - timedelta(hours=3)})
    for _ in range(2):
        with db.session() as s:
            s.query(Job).update({Job.run_after: now() - timedelta(seconds=1)})
        assert worker.run_one("w", ["render"])
        with db.session() as s:
            assert s.get(Short, ids["short"]).status != "ready"
    monkeypatch.setattr(storage, "publier", real_publier)
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "failed" and sh.error == pipeline.FAILURE_MESSAGES["render"]
    assert not objet.cles(f"comptes/{ids['account']}/{ids['source']}/shorts/")
    assert (folder / "source.mp4").is_file()                 # rapatriée pour le montage
    # Nouvel essai, le stockage répond : le short est prêt ET rangé, miniatures et première image comprises.
    with db.session() as s:
        s.get(Short, ids["short"]).status = "queued"
        jobs.enqueue(s, "render", {"short_id": ids["short"]}, account_id=ids["account"])
    assert worker.run_one("w", ["render"])
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "ready"
        attendus = [sh.video_path, sh.variants["intro"]["image"],
                    *(t[forme] for t in sh.thumbs for forme in ("landscape", "vertical"))]
    assert all(storage.sur(storage.abs_path(r)) for r in attendus if r) and len([r for r in attendus if r]) >= 3


def test_deplacer_une_video_deplace_ses_objets(objet):
    from voilaclip import partage, storage
    a, b = _compte("De"), _compte("Vers")
    src = _source(a)
    for nom in ("source.mp4", "shorts/x.mp4", "shorts/x-miniature-0.jpg"):
        storage.publier(_fichier(a, src, nom))
    rapport = partage.move_source(src, b)
    assert objet.cles(f"comptes/{a}/") == [] and rapport["anciens_objets"] == "supprimés"
    assert {k.rsplit("/", 1)[1] for k in objet.cles(f"comptes/{b}/{src}/")} == {"source.mp4", "x-miniature-0.jpg",
                                                                              "x.mp4"}


# ---------------------------------------------------------------- migration de l'existant

def test_migration_a_blanc_puis_appliquee_puis_reprise(objet, monkeypatch, capsys):
    from scripts import vers_stockage
    from voilaclip import storage
    monkeypatch.setattr("voilaclip.objets.client_s3", lambda *a, **k: objet)
    acc = _compte()
    finie, en_envoi = _source(acc), _source(acc, kind="upload", status="uploading")
    durables = [_fichier(acc, finie, n) for n in ("source.mp4", "shorts/s.mp4", "shorts/s-miniature-0.jpg",
                                                   "moments/m.mp4")]
    laisses = [_fichier(acc, finie, "w/analyse/audio.pcm"), _fichier(acc, finie, "shorts/t.mp4.partiel"),
               _fichier(acc, en_envoi, "source.mp4")]
    assert vers_stockage.main([]) == 0                                     # à blanc : rien n'est envoyé
    sortie = capsys.readouterr().out
    assert objet.objets == {} and "ESSAI À BLANC : 4 fichier(s)" in sortie and sortie.count("\nà ranger ") == 4
    assert vers_stockage.main(["--appliquer", "--max", "3"]) == 1         # passage interrompu : il en reste
    assert len(objet.objets) == 3
    assert vers_stockage.main(["--appliquer"]) == 0                       # reprise : le reste seulement
    sortie = capsys.readouterr().out
    assert "FIN : 3 déjà rangé(s)" in sortie and "1 envoyé(s)" in sortie
    assert sorted(objet.objets) == sorted(durables)
    assert all(storage.sur(storage.abs_path(r)) for r in durables)       # le cache les reconnaît comme rangés
    assert all(storage.abs_path(r).exists() for r in durables + laisses)  # rien n'est supprimé du disque
    assert "faux" not in sortie                                            # ni clé ni bucket au journal
    # Retour arrière : ce que le cache a retiré revient sur le disque, à l'identique (la place vérifiée avant ne
    # dépend pas ici du disque de la machine de test : voir test_retour_arriere_verifie_la_place_avant_de_ramener).
    monkeypatch.setenv("MIN_FREE_GB", "0")
    from voilaclip import config
    config.reload_settings()
    for rel in durables[:2]:
        storage.abs_path(rel).unlink()
    assert vers_stockage.main(["--rapatrier"]) == 0 and not storage.abs_path(durables[0]).exists()   # à blanc
    assert "2 à ramener" in capsys.readouterr().out
    assert vers_stockage.main(["--rapatrier", "--appliquer"]) == 0
    assert all(storage.sur(storage.abs_path(r)) for r in durables)


def test_prefixe_d_essai_transparent(objet, monkeypatch):
    """S3_PREFIXE (essais sur un bucket partagé) : tout est rangé dessous, l'application n'en voit rien."""
    from voilaclip import config, storage
    monkeypatch.setenv("S3_PREFIXE", "/essais/lot/")
    assert config.reload_settings().s3_prefixe == "essais/lot/"
    storage.installer_client(objet, "faux-bucket")
    acc = _compte()
    src = _source(acc)
    rel = _fichier(acc, src, "shorts/x.mp4")
    storage.publier(rel)
    assert list(objet.objets) == [f"essais/lot/{rel}"]
    assert storage.lister(f"comptes/{acc}/") == [(rel, 1000)] and storage.sur(storage.abs_path(rel))
    assert f"/essais/lot/{rel}" in storage.adresse(rel)
    storage.supprimer_prefixe(f"comptes/{acc}/")
    assert objet.objets == {}
    monkeypatch.setenv("S3_PREFIXE", "essais/../comptes")
    with pytest.raises(RuntimeError):
        config.reload_settings()
    monkeypatch.delenv("S3_PREFIXE")
    config.reload_settings()


def test_short_importe_sans_objet_orphelin_si_le_stockage_lache(objet, monkeypatch):
    """Import d'un short par l'administration : stockage qui lâche après la vidéo, rien ne reste nulle part."""
    from voilaclip import db, partage, storage
    from voilaclip.media import ffmpeg
    Info = namedtuple("Info", "has_video video_codec duration width height fps")
    monkeypatch.setattr(ffmpeg, "probe", lambda _p: Info(True, "h264", 20.0, 1080, 1920, 30.0))

    def miniatures(video, out_dir, short_id, duration, hook):
        image = out_dir / f"{short_id}-miniature-0-v.jpg"
        image.write_bytes(b"jpg")
        return [{"vertical": storage.rel(image), "t": 1.0, "text": hook}]

    monkeypatch.setattr(partage, "_import_thumbs", miniatures)
    vrai_publier, appels = storage.publier, []

    def publier(chemin):
        appels.append(chemin)
        if len(appels) > 1:
            raise storage.Indisponible("stockage injoignable")
        return vrai_publier(chemin)

    monkeypatch.setattr(storage, "publier", publier)
    acc = _compte()
    envoi = storage.root() / "imports" / "x.part"
    envoi.parent.mkdir(parents=True, exist_ok=True)
    envoi.write_bytes(os.urandom(2000))
    with pytest.raises(partage.AdminError), db.session() as s:
        partage.import_short(s, acc, envoi, title="Short importé")
    assert len(appels) == 2 and objet.cles(f"comptes/{acc}/") == []     # la vidéo rangée a été effacée
    assert not any((storage.root() / "comptes" / acc).rglob("*.mp4"))


# ---------------------------------------------------------------- relecture : pannes, objets périmés, clé fausse

def test_panne_cote_site_coupe_circuit_et_delais_courts(objet, client):
    """Stockage injoignable : une page de miniatures ne bloque pas le site. La première demande échoue (503) avec
    le client « rapide » (un seul essai entier) ; les suivantes du même processus échouent tout de suite, sans
    requête au stockage, pendant PANNE_SECONDES ; puis le stockage est réessayé."""
    from voilaclip import db, objets, storage
    from voilaclip.models import User
    assert objets.RAPIDE_CONNEXION <= 3 and objets.RAPIDE_LECTURE <= 10 and objets.RAPIDE_TENTATIVES <= 2
    login(client, "Coupe")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Coupe").one().account_id
    src = _source(acc)
    images = [_fichier(acc, src, f"shorts/v-miniature-{k}.jpg", 1500) for k in range(48)]
    for rel in images:
        storage.publier(rel)
        storage.abs_path(rel).unlink()
    storage.installer_client(objet, "faux-bucket")
    objet.panne = True
    objet.appels.clear()
    codes = [client.get(f"/media/{rel}").status_code for rel in images]
    assert codes == [503] * 48
    assert len(objet.appels) == 1                       # une seule requête au stockage pour les 48 miniatures
    page = client.get(f"/media/{images[0]}")
    assert page.headers["retry-after"] == "30" and page.headers["cache-control"] == "no-store"
    objet.panne = False
    assert client.get(f"/media/{images[0]}").status_code == 503       # coupe-circuit encore ouvert
    storage._panne_jusqua = 0.0                                         # … puis refermé (30 s plus tard)
    assert all(client.get(f"/media/{rel}").status_code == 200 for rel in images)
    # Une tâche n'est pas concernée : elle garde le client patient (trois essais).
    objet.panne = True
    objet.appels.clear()
    with pytest.raises(storage.Indisponible):
        storage.publier(images[0])
    assert objet.appels.count("head_object") == 3


def test_page_partagee_quand_le_stockage_ne_repond_pas(objet, client):
    """Page publique d'un short alors que le stockage ne répond plus : la page s'affiche (200), la vidéo dit 503
    (jamais une erreur 500 ni une attente de plusieurs minutes). Lien révoqué ou expiré : 404, aucune adresse
    signée, que le stockage réponde ou non."""
    from voilaclip import db, partage, storage
    from voilaclip.models import Moment, Short, User, now
    from voilaclip.models_partage import ShareLink
    login(client, "Vitrine")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Vitrine").one().account_id
    src = _source(acc)
    with db.session() as s:
        m = Moment(account_id=acc, source_id=src, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src, moment_id=m.id, status="ready", title="Vitrine")
        s.add(sh)
        s.flush()
        short_id = sh.id
    video = _fichier(acc, src, f"shorts/{short_id}.mp4", 4000)
    storage.publier(video)
    storage.abs_path(video).unlink()
    with db.session() as s:
        s.get(Short, short_id).video_path = video
        user = s.query(User).filter(User.name == "Vitrine").one()
        link, jeton = partage.create_link(s, user, [short_id], allow_download=True)
        _, jeton_expire = partage.create_link(s, user, [short_id], allow_download=True)
        link_id = link.id
    assert client.get(f"/p/{jeton}/video", follow_redirects=False).status_code == 302
    storage.installer_client(objet, "faux-bucket")
    objet.panne = True
    assert client.get(f"/p/{jeton}").status_code == 200
    assert client.get(f"/p/{jeton}/video", follow_redirects=False).status_code == 503
    objet.panne = False
    storage._panne_jusqua = 0.0
    with db.session() as s:
        partage.revoke(s, acc, link_id)
        for row in s.query(ShareLink).filter(ShareLink.id != link_id):
            row.expires_at = now() - timedelta(minutes=1)
    for j in (jeton, jeton_expire):
        r = client.get(f"/p/{j}/video?dl=1", follow_redirects=False)
        assert r.status_code == 404 and "location" not in r.headers


def test_un_objet_perime_n_est_jamais_servi(objet, client):
    """Le fichier local est plus récent que l'objet rangé (remontage pas encore rangé, migration à refaire) : le
    site sert le fichier local, pas l'objet périmé ; une fois rangé, la redirection signée revient."""
    from voilaclip import db, storage
    from voilaclip.models import User
    login(client, "Perime")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Perime").one().account_id
    src = _source(acc)
    video = _fichier(acc, src, "shorts/v.mp4", 5000)
    storage.publier(video)
    assert client.get(f"/media/{video}", follow_redirects=False).status_code == 302
    nouveau = os.urandom(6000)
    storage.abs_path(video).write_bytes(nouveau)       # remonté : nouvelle version, pas encore rangée
    r = client.get(f"/media/{video}", follow_redirects=False)
    assert r.status_code == 200 and r.content == nouveau
    storage.publier(video)
    r = client.get(f"/media/{video}", follow_redirects=False)
    assert r.status_code == 302 and objet.objets[video]["corps"] == nouveau


def test_une_tache_attend_le_stockage_sans_epuiser_ses_essais(objet, monkeypatch):
    """Stockage injoignable pendant une tâche : elle est reportée de 5 minutes sans compter de tentative (une panne
    de 10 minutes ne fait échouer aucun montage) ; au-delà de 2 heures elle échoue comme avant ; la suppression
    des fichiers d'un espace supprimé (RGPD) attend aussi longtemps qu'il le faut."""
    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.models import Job, now

    def en_panne(_payload):
        raise storage.Indisponible("stockage objet : envoi en échec (EndpointConnectionError)")
    monkeypatch.setitem(pipeline.HANDLERS, "essai_panne", en_panne)
    monkeypatch.setitem(pipeline.HANDLERS, "delete_account_files", en_panne)
    with db.session() as s:
        job_id = jobs.enqueue(s, "essai_panne", {}).id
        rgpd_id = jobs.enqueue(s, "delete_account_files", {"account_id": "0" * 32}).id
    for _ in range(4):                                  # quatre passages pendant la panne : jamais « échouée »
        with db.session() as s:
            s.query(Job).update({Job.run_after: now() - timedelta(seconds=1)})
        assert worker.run_one("w", ["essai_panne"])
        with db.session() as s:
            job = s.get(Job, job_id)
            assert job.status == "queued" and job.attempts == 0
            assert jobs.utc(job.run_after) > now() + timedelta(minutes=4)
            assert "injoignable" in job.error
    with db.session() as s:                             # panne de plus de deux heures : échec ordinaire
        s.query(Job).update({Job.run_after: now() - timedelta(seconds=1),
                             Job.created_at: now() - timedelta(hours=3)})
    for _ in range(3):
        with db.session() as s:
            s.query(Job).filter(Job.id == job_id).update({Job.run_after: now() - timedelta(seconds=1)})
        worker.run_one("w", ["essai_panne"])
    with db.session() as s:
        assert s.get(Job, job_id).status == "failed"
    assert worker.run_one("w", ["delete_account_files"])
    with db.session() as s:
        rgpd = s.get(Job, rgpd_id)
        assert rgpd.status == "queued" and rgpd.attempts == 0


def test_cle_fausse_dite_clairement_sans_la_cle(objet, capsys):
    """S3_BUCKET posé mais clé fausse : l'application démarre, dit au journal et sur la page « Santé » ce qui ne va
    pas (le code d'erreur), sans jamais afficher la clé ; les tâches échouent proprement (Indisponible)."""
    from voilaclip import serve, storage
    objet.refus = "InvalidAccessKeyId"
    assert storage.verifier(cache_secondes=0) == {"ok": False, "raison": "ClientError InvalidAccessKeyId"}
    serve._verifier_stockage()
    sortie = capsys.readouterr().out
    assert "ACCÈS REFUSÉ OU INJOIGNABLE (ClientError InvalidAccessKeyId)" in sortie and "faux" not in sortie
    acc = _compte()
    rel = _fichier(acc, _source(acc), "shorts/v.mp4")
    with pytest.raises(storage.Indisponible) as exc:
        storage.publier(rel)
    assert "InvalidAccessKeyId" in str(exc.value) and "faux" not in str(exc.value)
    assert storage.etat()["acces"]["ok"] is False       # gardé une minute : la page « Santé » le dit
    objet.refus = ""
    assert storage.verifier(cache_secondes=0) == {"ok": True, "raison": ""}
    serve._verifier_stockage()
    assert "accès vérifié" in capsys.readouterr().out


def test_sante_dit_l_acces_au_stockage(objet, client):
    from voilaclip import db, storage
    from voilaclip.models import User
    login(client, "Regie")
    with db.session() as s:
        s.query(User).filter(User.name == "Regie").one().is_admin = True
    objet.refus = "SignatureDoesNotMatch"
    storage.verifier(cache_secondes=0)
    import html
    page = html.unescape(client.get("/admin/sante").text)
    assert "Stockage objet" in page and "En échec" in page and "SignatureDoesNotMatch" in page
    assert "S3_SECRET_KEY" not in page


def test_migration_s_arrete_si_le_stockage_ne_repond_pas(objet, monkeypatch, capsys):
    from scripts import vers_stockage
    monkeypatch.setattr("voilaclip.objets.client_s3", lambda *a, **k: objet)
    acc = _compte()
    src = _source(acc)
    for k in range(8):
        _fichier(acc, src, f"shorts/s{k}.mp4")
    objet.panne = True
    assert vers_stockage.main(["--appliquer"]) == 1
    sortie = capsys.readouterr().out
    assert "ARRÊT : 5 erreurs de suite" in sortie and "3 fichier(s) non essayé(s)" in sortie
    assert "faux" not in sortie
    objet.panne = False
    assert vers_stockage.main(["--appliquer"]) == 0 and len(objet.objets) == 8      # relancée : tout est rangé
    assert vers_stockage.main(["--appliquer"]) == 0                                # relancée encore : rien
    assert "FIN : 8 déjà rangé(s)" in capsys.readouterr().out


def test_envois_inacheves_abandonnes_au_releve(objet):
    """Processus tué pendant un envoi en plusieurs parties : l'objet n'existe pas (rien n'est dit rangé, le cache
    garde le fichier), mais les parties envoyées restent facturées. Le relevé (toutes les 6 h) abandonne les envois
    de plus de 24 h sous « comptes/ », jamais un envoi récent ni ailleurs."""
    from datetime import UTC, datetime

    from voilaclip import storage
    acc = _compte()
    vieux = datetime.now(UTC) - timedelta(days=2)
    objet.envois_inacheves = [{"Key": f"comptes/{acc}/s{k}/source.mp4", "UploadId": f"u{k}", "Initiated": vieux}
                              for k in range(5)]
    objet.envois_inacheves += [
        {"Key": f"comptes/{acc}/s9/shorts/x.mp4", "UploadId": "recent", "Initiated": datetime.now(UTC)},
        {"Key": "essais/autre/x.bin", "UploadId": "ailleurs", "Initiated": vieux}]
    etat = storage.releve(force=True)
    assert etat["envois_abandonnes"] == 5
    assert sorted(e["UploadId"] for e in objet.envois_inacheves) == ["ailleurs", "recent"]
    objet.panne = True                                   # stockage injoignable : la purge rattrape cette erreur
    storage.installer_client(objet, "faux-bucket")
    with pytest.raises(storage.Indisponible):
        storage.releve(force=True)


def test_disque_plein_pendant_un_rapatriement(objet, monkeypatch):
    """Le disque se remplit pendant un rapatriement : aucun fichier à moitié écrit ne reste (ni sous son nom, ni en
    provisoire), l'objet rangé est intact, l'erreur est `Indisponible` (la tâche est reportée)."""
    from voilaclip import storage
    acc = _compte()
    rel = _fichier(acc, _source(acc), "source.mp4", 10_000)
    storage.publier(rel)
    storage.abs_path(rel).unlink()

    def plein(Bucket, Key, Filename, Config=None, **_kw):
        with open(Filename, "wb") as fh:
            fh.write(b"x" * 100)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(objet, "download_file", plein)
    with pytest.raises(storage.Indisponible):
        storage.local(rel)
    assert not storage.abs_path(rel).exists() and not list(storage.abs_path(rel).parent.glob("*.dl"))
    assert len(objet.objets[rel]["corps"]) == 10_000


def test_bucket_mal_nomme_jamais_pris_pour_un_bucket_vide(objet):
    """Un 404 sur la lecture d'un objet ne dit pas si le bucket existe : un bucket mal nommé (S3_BUCKET faux) ne doit
    jamais faire croire que les fichiers rangés n'existent plus (une vidéo échouerait pour de bon, « fichier
    introuvable ») : `Indisponible`, la tâche attend la correction."""
    from voilaclip import storage
    acc = _compte()
    rel = _fichier(acc, _source(acc), "source.mp4")
    storage.publier(rel)
    storage.abs_path(rel).unlink()
    objet.sans_bucket = True
    storage.installer_client(objet, "faux-bucket")
    with pytest.raises(storage.Indisponible) as exc:
        storage.local(rel)
    assert "NoSuchBucket" in str(exc.value)
    assert storage.verifier(cache_secondes=0) == {"ok": False, "raison": "ClientError NoSuchBucket"}
    objet.sans_bucket = False
    storage.installer_client(objet, "faux-bucket")
    assert storage.local(rel).is_file()
    assert storage.local(f"comptes/{acc}/absent/source.mp4").exists() is False      # vrai absent : chemin rendu


# ---------------------------------------------------------------- fusion avec main (lots « import », « arrêt propre »)

def _shorts_ranges(client, nom: str, n: int = 3) -> tuple[str, str, list[str], list[str]]:
    """L'espace de `nom` (connecté), une vidéo et `n` shorts prêts dont les fichiers sont rangés.
    Rend (espace, vidéo, [shorts], [chemins des fichiers])."""
    from voilaclip import db, storage
    from voilaclip.models import Moment, Short, User
    login(client, nom)
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
    src = _source(acc, title="Soirée")
    ids, rels = [], []
    with db.session() as s:
        for i in range(n):
            m = Moment(account_id=acc, source_id=src, start=i * 60, end=i * 60 + 30, peak=i * 60 + 10,
                       auto_start=i * 60, auto_end=i * 60 + 30)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src, moment_id=m.id, status="ready", title=f"Clutch {i}",
                       duration=30)
            s.add(sh)
            s.flush()
            rel = _fichier(acc, src, f"shorts/{sh.id}.mp4", 5000 + i)
            storage.publier(rel)
            sh.video_path = rel
            ids.append(sh.id)
            rels.append(rel)
    return acc, src, ids, rels


def test_archive_zip_d_un_short_sorti_du_cache(objet, client, monkeypatch):
    """Lot « import » × stockage : « Télécharger (.zip) » de shorts qui ne sont plus que dans le stockage objet. Ils
    sont rapatriés avant l'archive, dans des bornes de place et de temps ; ce qui n'a pas pu être ramené est dit
    (jamais confondu avec « pas encore monté »), et un stockage injoignable ne fait pas attendre short par short."""
    import html
    import io
    import zipfile

    from voilaclip import selection, storage
    _, _, ids, rels = _shorts_ranges(client, "Archive")
    for rel in rels[1:]:
        storage.abs_path(rel).unlink()                     # deux shorts sortis du cache : seulement dans le stockage
    avant = objet.appels.count("download_file")
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": ids, "retour": "/app/videos"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["x-shorts-laisses"] == "0"
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert archive.testzip() is None and len(archive.namelist()) == 3
    assert sorted(archive.read(n) for n in archive.namelist()) == sorted(objet.objets[rel]["corps"] for rel in rels)
    assert objet.appels.count("download_file") == avant + 2 and all(storage.abs_path(rel).is_file() for rel in rels)

    # Place : au-delà de RAPATRIEMENT_OCTETS ramenés pour une archive, les suivants attendent un autre téléchargement.
    for rel in rels[1:]:
        storage.abs_path(rel).unlink()
    monkeypatch.setattr(selection, "RAPATRIEMENT_OCTETS", 1)
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": ids, "retour": "/app/videos"})
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 2 and r.headers["x-shorts-laisses"] == "1"
    page = html.unescape(client.get("/app/videos").text)
    assert "1 short coché n'a pas pu être préparé à temps" in page and "n'est pas dans l'archive" not in page
    monkeypatch.setattr(selection, "RAPATRIEMENT_OCTETS", 4 * 1024 ** 3)

    # Temps : l'attente permise est passée, rien de plus n'est ramené (le short encore en cache, lui, part).
    monkeypatch.setattr(selection, "RAPATRIEMENT_SECONDES", -1)
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": [ids[0], ids[2]], "retour": "/app/videos"})
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 1 and r.headers["x-shorts-laisses"] == "1"
    monkeypatch.setattr(selection, "RAPATRIEMENT_SECONDES", 90)

    # Stockage injoignable : un seul essai, puis aucun pour les suivants ; rien à envoyer, et c'est dit.
    for rel in rels[1:]:
        storage.abs_path(rel).unlink(missing_ok=True)
    storage.installer_client(objet, "faux-bucket")         # oublie ce qui était connu du stockage
    objet.panne = True
    tetes = objet.appels.count("head_object")
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": ids[1:], "retour": "/app/videos"},
                    follow_redirects=False)
    assert r.status_code == 303 and objet.appels.count("head_object") - tetes == 1
    assert "2 shorts cochés n'ont pas pu être préparés à temps" in html.unescape(client.get("/app/videos").text)


def test_retirer_une_video_quand_le_stockage_ne_repond_pas(objet, client):
    """Lot « import » × stockage : « Retirer » une vidéo efface ses objets, puis son dossier. Stockage injoignable :
    rien n'est retiré (ni la ligne, ni un objet, ni un fichier du disque) et c'est dit ; le stockage revenu, la vidéo
    part avec TOUS ses objets (vidéo d'origine, shorts)."""
    import html

    from voilaclip import db, storage
    from voilaclip.models import Short, Source
    acc, src, ids, rels = _shorts_ranges(client, "Retrait")
    origine = _fichier(acc, src, "source.mp4")
    storage.publier(origine)
    ranges = sorted([*rels, origine])
    storage.installer_client(objet, "faux-bucket")
    objet.panne = True
    r = client.post(f"/app/sources/{src}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    assert r.status_code == 303
    assert "n'ont pas pu être effacés pour l'instant" in html.unescape(client.get("/app/videos").text)
    with db.session() as s:
        assert s.get(Source, src) is not None and all(s.get(Short, i) is not None for i in ids)
    assert objet.cles(f"comptes/{acc}/{src}/") == ranges and all(storage.abs_path(rel).is_file() for rel in ranges)
    objet.panne = False
    storage.installer_client(objet, "faux-bucket")
    client.post(f"/app/sources/{src}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    assert "Vidéo retirée, avec ses fichiers." in html.unescape(client.get("/app/videos").text)
    with db.session() as s:
        assert s.get(Source, src) is None
    assert objet.cles(f"comptes/{acc}/{src}/") == [] and not (storage.root() / "comptes" / acc / src).exists()


def test_relancer_une_video_dont_le_fichier_n_est_qu_au_stockage(objet, client, monkeypatch):
    """Lot « import » × stockage : « Relancer » une vidéo importée par lien dont le fichier d'origine a quitté le cache
    local. Elle repasse par l'entrée, qui la RAPATRIE du stockage objet : jamais retéléchargée depuis le réseau, ni
    renvoyée au stockage, et jamais dite « sans fichier » sur la foi du seul disque."""
    import html
    from collections import namedtuple

    from voilaclip import db, doublons, pipeline, services, storage
    from voilaclip.integrations import download
    from voilaclip.media import ffmpeg
    from voilaclip.models import Job, Source, User
    login(client, "Relance")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Relance").one().account_id
    src = _source(acc, kind="youtube", status="failed", title="Live du soir", external_id="aaaaaaaaa01",
                  original_url="https://www.youtube.com/watch?v=aaaaaaaaa01",
                  error="L'analyse de la vidéo n'a pas abouti : relance-la dans quelques minutes.")
    rel = _fichier(acc, src, "source.mp4", 20_000)
    storage.publier(rel)
    with db.session() as s:
        s.get(Source, src).file_path = rel
    storage.abs_path(rel).unlink()                         # sortie du cache : seulement dans le stockage
    r = client.post(f"/app/sources/{src}/analyser", data={"game": "generic", "shorts_wanted": 0, "retour": "videos"},
                    follow_redirects=False)
    assert r.status_code == 303
    page = html.unescape(client.get("/app/videos").text)
    assert "La vidéo repart du début" in page and "récupérée de nouveau" not in page
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "ingest").count() == 1
    recuperations = []

    def interdite(*a, **k):
        recuperations.append(a)
        raise AssertionError("vidéo retéléchargée alors qu'elle est rangée")
    monkeypatch.setattr(download, "fetch", interdite)
    monkeypatch.setattr(doublons, "reprendre_chapitres", lambda source_id: False)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    Info = namedtuple("Info", "has_video has_audio duration width height fps")
    monkeypatch.setattr(ffmpeg, "probe", lambda path: Info(True, True, 600.0, 1280, 720, 30.0))
    envois = objet.appels.count("upload_file")
    pipeline.ingest({"source_id": src})
    assert recuperations == [] and storage.abs_path(rel).read_bytes() == objet.objets[rel]["corps"]
    assert objet.appels.count("upload_file") == envois     # déjà rangée telle quelle : rien de renvoyé
    with db.session() as s:
        row = s.get(Source, src)
        assert (row.file_path, row.status, row.duration) == (rel, "queued", 600.0)
        assert s.query(Job).filter(Job.kind == "analyze").count() == 1


def test_un_doublon_ecarte_ne_laisse_aucun_objet(objet):
    """Lot « import » × stockage : le doublon d'un même live est RETIRÉ à l'entrée avec ses fichiers, objets compris.
    Stockage injoignable : la ligne et ses objets restent (rien de perdu, rien d'orphelin), la tâche est reportée sans
    essai consommé, et l'écart se fait au passage suivant. Les anciennes lignes « même live » en échec (reprise de
    données du démarrage) attendent de même le démarrage suivant, sans l'arrêter."""
    from datetime import UTC, datetime

    from voilaclip import db, doublons, jobs, models_import, storage, worker
    from voilaclip.models import Job, Source, now
    acc = _compte()
    with db.session() as s:
        gardee = Source(account_id=acc, kind="youtube", title="Je SPAM tout", status="ready", duration=15025.0,
                        recorded_at=datetime(2026, 10, 13, 19, 16, 34, tzinfo=UTC), recorded_kind="live",
                        external_id="aaaaaaaaa01", original_url="https://www.youtube.com/watch?v=aaaaaaaaa01")
        double = Source(account_id=acc, kind="twitch_vod", title="Je SPAM tout", status="queued", duration=15674.0,
                        recorded_at=datetime(2026, 10, 13, 19, 5, 50, tzinfo=UTC), recorded_kind="live",
                        import_mode=doublons.LOT, external_id="2899904235",
                        original_url="https://www.twitch.tv/videos/2899904235")
        ancienne = Source(account_id=acc, kind="youtube", title="Ancien", status="failed", duration=600.0,
                          error=f"{doublons.MOTIF_ANCIEN} Je SPAM tout », déjà dans ton espace : laissé de côté",
                          external_id="aaaaaaaaa02", original_url="https://www.youtube.com/watch?v=aaaaaaaaa02")
        s.add_all([gardee, double, ancienne])
        s.flush()
        ids = {"gardee": gardee.id, "double": double.id, "ancienne": ancienne.id}
        gardee.file_path = f"comptes/{acc}/{gardee.id}/source.mp4"
        job_id = jobs.enqueue(s, "ingest", {"source_id": double.id}, account_id=acc,
                              dedup_key=f"ingest:{double.id}").id
    a_garder = [_fichier(acc, ids["gardee"], n) for n in ("source.mp4", "shorts/s.mp4")]
    restes = {cle: _fichier(acc, ids[cle], "moments/reste.mp4") for cle in ("double", "ancienne")}
    for rel in [*a_garder, *restes.values()]:
        storage.publier(rel)

    objet.panne = True
    storage.installer_client(objet, "faux-bucket")
    assert worker.run_one("w", ["ingest"])
    with db.session() as s:
        assert s.get(Source, ids["double"]) is not None
        job = s.get(Job, job_id)
        assert job.status == "queued" and job.attempts == 0 and "injoignable" in job.error
        assert models_import.retirer_les_doublons_en_echec(s) == 0          # le démarrage n'est pas arrêté
    with db.session() as s:
        assert s.get(Source, ids["ancienne"]) is not None
    assert objet.cles(f"comptes/{acc}/{ids['double']}/") == [restes["double"]]

    objet.panne = False
    storage.installer_client(objet, "faux-bucket")
    with db.session() as s:
        s.query(Job).update({Job.run_after: now() - timedelta(seconds=1)})
    assert worker.run_one("w", ["ingest"])
    with db.session() as s:
        assert s.get(Source, ids["double"]) is None and s.get(Job, job_id).status == "done"
        assert models_import.retirer_les_doublons_en_echec(s) == 1
    with db.session() as s:
        assert s.get(Source, ids["ancienne"]) is None
    for cle in ("double", "ancienne"):
        assert objet.cles(f"comptes/{acc}/{ids[cle]}/") == [] and not (storage.root() / "comptes" / acc / ids[cle]).exists()
    assert objet.cles(f"comptes/{acc}/{ids['gardee']}/") == sorted(a_garder)       # la jumelle n'est pas touchée


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_arret_du_worker_pendant_un_envoi_au_stockage(objet, monkeypatch):
    """Arrêt propre × stockage : le conteneur s'arrête (SIGTERM) pendant que le montage range son short. La tâche est
    rendue à la file dans le gestionnaire du signal, sans essai compté, puis le processus sort ; aucun objet à moitié
    écrit n'existe, le short n'est jamais dit « prêt » ; reprise, la tâche finit et range tout."""
    from test_bornes import synth
    from test_recalage import _seed

    from voilaclip import db, jobs, storage, worker
    from voilaclip.media import audio
    from voilaclip.models import Job, Short
    ids = _seed(synth(24.0, [(7.2, 12.4)]), start=7.0, end=13.0, peak=10.0, short_status="queued")
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(synth(24.0, [(7.2, 12.4)]), 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", "-shortest", str(folder / "source.mp4")], check=True)
    storage.publier(folder / "source.mp4")
    with db.session() as s:
        job_id = jobs.enqueue(s, "render", {"short_id": ids["short"]}, account_id=ids["account"]).id
    vrai_envoi = objet.upload_file

    def envoi_interrompu(Filename, Bucket, Key, **kw):
        if "/shorts/" in Key:
            worker._sur_arret(15, None)   # le signal tombe pendant l'envoi : l'objet n'existe qu'une fois l'envoi fini
        return vrai_envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(objet, "upload_file", envoi_interrompu)
    sorties = []
    monkeypatch.setattr(os, "_exit", lambda code: (sorties.append(code), (_ for _ in ()).throw(SystemExit(code)))[1])
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)      # aucun gestionnaire posé pendant le test
    monkeypatch.setattr(worker, "_moi", "w")
    with pytest.raises(SystemExit):
        worker.run_one("w", ["render"])
    assert sorties == [0]
    with db.session() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.attempts, job.locked_by) == ("queued", 0, "")
        assert s.get(Short, ids["short"]).status != "ready"
    assert objet.cles(f"comptes/{ids['account']}/{ids['source']}/shorts/") == []
    monkeypatch.setattr(objet, "upload_file", vrai_envoi)
    assert worker.run_one("w2", ["render"])                 # reprise sur un autre worker : elle finit et range tout
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "ready" and s.get(Job, job_id).status == "done"
        assert storage.sur(storage.abs_path(sh.video_path))


def test_arret_pendant_le_report_d_une_tache_la_rend_a_la_file(objet, monkeypatch, caplog):
    """Arrêt propre × report « le stockage ne répond pas » : le signal tombe pendant que le worker reporte la tâche
    (son écriture en base n'a pas eu lieu). Le gestionnaire du signal rend à la file tout ce que le worker tenait
    encore : la tâche repart tout de suite, sans essai compté."""
    import logging
    import sys

    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.models import Job

    def en_panne(_payload):
        raise storage.Indisponible("stockage objet : envoi en échec (EndpointConnectionError)")
    monkeypatch.setitem(pipeline.HANDLERS, "essai_report", en_panne)
    vrai_fail = jobs.fail

    def fail_interrompu(job_id, exc):
        if isinstance(exc, jobs.Later):
            worker._sur_arret(15, None)   # SIGTERM juste avant l'écriture du report
        return vrai_fail(job_id, exc)
    monkeypatch.setattr(jobs, "fail", fail_interrompu)
    monkeypatch.setattr(worker, "ecouter_l_arret", lambda worker_id: setattr(worker, "_moi", worker_id))
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(sys, "argv", ["voilaclip.worker", "--once", "--kinds", "essai_report"])
    with db.session() as s:
        job_id = jobs.enqueue(s, "essai_report", {}).id
    with caplog.at_level(logging.INFO, logger="voilaclip.worker"), pytest.raises(SystemExit):
        worker.main()                                      # le gestionnaire rend la tâche, puis le worker sort
    assert "1 tâche(s) rendue(s) à la file" in caplog.text
    with db.session() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.attempts, job.locked_by) == ("queued", 0, "") and jobs.utc(job.run_after) <= jobs.now()


def test_rangement_local_aucun_appel_au_stockage_meme_avec_les_variables_s3(env, monkeypatch, capsys):
    """La bascule : les applications ont DÉJÀ S3_ENDPOINT, S3_REGION, S3_BUCKET, S3_ACCESS_KEY et S3_SECRET_KEY.
    Avec STOCKAGE=local, aucun appel au stockage objet : ni au démarrage (vérification, reprises de données), ni dans
    une tâche (purge, entretien, suppression d'un espace, doublon écarté), ni dans une page (médias, partage, archive,
    vidéothèque, santé) ; la politique de sécurité du contenu ne nomme aucun hôte de stockage."""
    import io
    import zipfile

    from fastapi.testclient import TestClient

    from voilaclip import (
        comptes,
        config,
        db,
        doublons,
        objets,
        partage,
        pipeline,
        serve,
        storage,
    )
    from voilaclip.models import Account, Source, User, now
    from voilaclip.web.app import create_app
    for nom, valeur in (("S3_ENDPOINT", "https://stockage.test"), ("S3_REGION", "fr-par"), ("S3_BUCKET", "bucket"),
                        ("S3_ACCESS_KEY", "cle"), ("S3_SECRET_KEY", "secret"), ("STOCKAGE", "local")):
        monkeypatch.setenv(nom, valeur)
    assert config.reload_settings().stockage == "local"
    appels = []

    def interdit(*a, **k):
        appels.append(a)
        raise AssertionError("appel au stockage objet en rangement « local »")
    monkeypatch.setattr(objets, "client_s3", interdit)
    monkeypatch.setattr(storage, "objets", interdit)
    monkeypatch.setattr(storage, "_client", None)
    monkeypatch.setattr(storage, "_client_rapide", None)

    # Démarrage : vérification du stockage (fil du lanceur), reprises de données (une ancienne ligne « même live »).
    acc = _compte("Demarrage")
    with db.session() as s:
        ancienne = Source(account_id=acc, kind="youtube", status="failed", duration=600.0,
                          error=f"{doublons.MOTIF_ANCIEN} X », déjà dans ton espace : laissé de côté")
        s.add(ancienne)
        s.flush()
        ancienne_id = ancienne.id
    _fichier(acc, ancienne_id, "w/reste.txt")
    serve._verifier_stockage()
    assert capsys.readouterr().out == ""
    with TestClient(create_app(), base_url="http://testserver") as client:     # create_app : init_db, reprises
        client.headers.update({"Origin": "http://testserver"})
        with db.session() as s:
            assert s.get(Source, ancienne_id) is None
        assert not (storage.root() / "comptes" / acc / ancienne_id).exists()
        # Pages : médias, archive, partage, vidéothèque, santé.
        _, src, ids, rels = _shorts_ranges(client, "Local")
        assert all(storage.abs_path(rel).is_file() for rel in rels)
        r = client.get(f"/media/{rels[0]}")
        assert r.status_code == 200 and r.content == storage.abs_path(rels[0]).read_bytes()
        regles = dict(regle.strip().split(" ", 1) for regle in r.headers["content-security-policy"].split(";"))
        assert regles["media-src"] == "'self' data: blob:" and "stockage.test" not in r.headers["content-security-policy"]
        r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": ids, "retour": "/app/videos"})
        assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 3
        with db.session() as s:
            user = s.query(User).filter(User.name == "Local").one()
            jeton = partage.create_link(s, user, [ids[0]], allow_download=True)[1]
            user.is_admin = True
        visiteur = client.get(f"/p/{jeton}")
        assert visiteur.status_code == 200 and "stockage.test" not in visiteur.headers["content-security-policy"]
        assert client.get(f"/p/{jeton}/video").content == storage.abs_path(rels[0]).read_bytes()
        assert client.get("/app/videos").status_code == 200
        sante = client.get("/admin/sante")
        assert sante.status_code == 200 and "Disque" in sante.text
        r = client.post(f"/app/sources/{src}/retirer", data={"confirmer": "1"}, follow_redirects=False)
        assert r.status_code == 303 and not any(storage.abs_path(rel).exists() for rel in rels)
        with db.session() as s:
            assert s.get(Source, src) is None
    # Tâches : purge (vieille vidéo, entretien, relevé), entretien du cache, doublon écarté, espace supprimé.
    with db.session() as s:
        vieille = Source(account_id=acc, kind="twitch_vod", status="ready", duration=60.0,
                         created_at=now() - timedelta(days=60))
        s.add(vieille)
        s.flush()
        vieille_id = vieille.id
        vieille.file_path = _fichier(acc, vieille_id, "source.mp4")
    pipeline.purge({})
    with db.session() as s:
        assert s.get(Source, vieille_id).purged_at is not None
    assert storage.entretenir_cache()["retires"] == 0 and storage.releve() is None
    assert storage.etat()["acces"] is None and storage.verifier() == {"ok": True, "raison": ""}
    with db.session() as s:
        s.delete(s.get(Account, acc))
    comptes.delete_account_files({"account_id": acc})
    assert not (storage.root() / "comptes" / acc).exists()
    assert appels == []


def test_bascule_les_suppressions_faites_en_local_n_y_laissent_aucun_objet(objet, monkeypatch, capsys):
    """Entre la migration et la bascule, l'application tourne en « local » : ses suppressions (purge RGPD, vidéo
    retirée, espace supprimé, short remplacé) n'effacent que le disque. `vers_stockage --orphelins` efface ensuite
    du bucket ce que la BASE dit supprimé — jamais ce qu'elle garde, jamais un objet de moins d'une heure, jamais
    une clé qu'il ne sait pas lire — à blanc d'abord."""
    from datetime import UTC, datetime

    from scripts import vers_stockage
    from voilaclip import db, storage
    from voilaclip.models import Account, Moment, Short, Source, now
    monkeypatch.setattr("voilaclip.objets.client_s3", lambda *a, **k: objet)
    acc, parti = _compte("Reste"), _compte("Parti")
    garde, purgee, retiree = _source(acc), _source(acc), _source(acc)
    with db.session() as s:
        m = Moment(account_id=acc, source_id=garde, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=garde, moment_id=m.id, status="ready")
        s.add(sh)
        s.flush()
        short_id = sh.id
    supprime = "f" * 32
    gardes = [_fichier(acc, garde, n) for n in ("source.mp4", "moments/m.mp4", f"shorts/{short_id}.mp4",
                                                 f"shorts/{short_id}-miniature-0.jpg", "shorts/autre-nom.mp4")]
    gardes += [_fichier(acc, purgee, f"shorts/{short_id}.mp4")]
    orphelins = [_fichier(acc, garde, f"shorts/{supprime}.mp4"), _fichier(acc, garde, f"shorts/{supprime}-accroche.jpg"),
                 _fichier(acc, purgee, "source.mp4"), _fichier(acc, purgee, "moments/m.mp4"),
                 _fichier(acc, retiree, "source.mp4"), _fichier(acc, retiree, f"shorts/{short_id}.mp4"),
                 _fichier(parti, _source(parti), "source.mp4")]
    for rel in gardes + orphelins:
        storage.publier(rel)
        objet.objets[rel]["le"] = datetime.now(UTC) - timedelta(hours=2)
    recent = _fichier(acc, retiree, "shorts/x.mp4")
    storage.publier(recent)                                                           # écrit à l'instant
    # Ce que l'application a fait en « local » après la migration : rien de tout cela n'a touché au bucket.
    with db.session() as s:
        s.get(Source, purgee).purged_at = now()
        s.delete(s.get(Source, retiree))
        s.delete(s.get(Account, parti))
    avant = sorted(objet.objets)
    assert vers_stockage.main(["--orphelins"]) == 0                                   # à blanc : rien n'est effacé
    sortie = capsys.readouterr().out
    assert sorted(objet.objets) == avant and f"{len(orphelins)} orphelin(s)" in sortie and "1 récent(s)" in sortie
    assert all(f"orphelin {rel} " in sortie for rel in orphelins) and not any(f" {rel} " in sortie for rel in gardes)
    assert vers_stockage.main(["--orphelins", "--appliquer"]) == 0
    assert sorted(objet.objets) == sorted([*gardes, recent])
    assert vers_stockage.main(["--orphelins", "--appliquer"]) == 0 and "0 orphelin(s)" in capsys.readouterr().out
    objet.panne = True                                                                # stockage injoignable : arrêt net
    assert vers_stockage.main(["--orphelins", "--appliquer"]) == 1 and "rien n'a été effacé" in capsys.readouterr().out


# ---------------------------------------------------------------- relecture de la fusion (16/11)

def test_arret_du_worker_pendant_un_rapatriement(objet, monkeypatch):
    """Arrêt propre × rapatriement : le signal tombe pendant qu'une tâche ramène du stockage la vidéo dont elle a
    besoin. Le fichier final n'existe jamais à moitié écrit ; le processus sort sans rien dérouler, son morceau
    provisoire reste donc sur le disque : il ne gêne pas la reprise (le fichier revient entier, la tâche repart sans
    essai compté, le verrou du fichier tombe avec le processus) et le ménage de la purge l'efface (`retirer_les_restes`)."""
    import threading

    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.models import Job
    acc = _compte("Rapatriement")
    src = _source(acc)
    rel = _fichier(acc, src, "source.mp4", 50_000)
    storage.publier(rel)
    corps = objet.objets[rel]["corps"]
    storage.abs_path(rel).unlink()                          # sortie du cache : seulement dans le stockage
    monkeypatch.setitem(pipeline.HANDLERS, "essai_rapatriement", lambda p: storage.local(p["rel"]))
    with db.session() as s:
        job_id = jobs.enqueue(s, "essai_rapatriement", {"rel": rel}, account_id=acc).id
    vraie_reception = objet.download_file

    restes = []

    def reception_interrompue(Bucket, Key, Filename, **kw):
        with open(Filename, "wb") as fh:
            fh.write(corps[:20_000])                        # à moitié écrit quand le signal arrive
        restes.append(Filename)
        worker._sur_arret(15, None)
    monkeypatch.setattr(objet, "download_file", reception_interrompue)
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(worker, "_moi", "w")
    with pytest.raises(SystemExit):
        worker.run_one("w", ["essai_rapatriement"])
    dossier = storage.abs_path(rel).parent
    assert not storage.abs_path(rel).exists()               # jamais le fichier final à moitié écrit
    # En vrai le processus sort sans rien dérouler : le morceau provisoire reste. On le remet pour le prouver.
    Path(restes[0]).write_bytes(corps[:20_000])
    assert [p.name for p in dossier.iterdir()] == [Path(restes[0]).name] and restes[0].endswith(".dl")
    with db.session() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.attempts, job.locked_by) == ("queued", 0, "")
    monkeypatch.setattr(objet, "download_file", vraie_reception)
    fil = threading.Thread(target=worker.run_one, args=("w2", ["essai_rapatriement"]), daemon=True)
    fil.start()
    fil.join(10)
    assert not fil.is_alive()                               # le verrou du fichier a bien été rendu
    with db.session() as s:
        assert s.get(Job, job_id).status == "done"
    assert storage.abs_path(rel).read_bytes() == corps and storage.sur(storage.abs_path(rel))
    # le morceau oublié ne gêne pas la reprise ; le ménage l'efface une fois vieux de six heures, pas avant
    assert Path(restes[0]).exists() and storage.retirer_les_restes() == 0
    vieux = time.time() - storage.RESTES_APRES - 60
    os.utime(restes[0], (vieux, vieux))
    assert storage.retirer_les_restes() == 1 and not Path(restes[0]).exists()
    assert storage.abs_path(rel).read_bytes() == corps      # le vrai fichier n'est jamais touché par le ménage


def test_deux_montages_rapatrient_la_meme_video_une_seule_fois(objet, monkeypatch):
    """Deux montages de la même vidéo démarrent ensemble alors qu'elle n'est plus qu'au stockage : un seul la
    rapatrie (verrou par fichier), l'autre attend puis la trouve entière ; aucun ne lit un fichier à moitié écrit."""
    import threading

    from voilaclip import storage
    acc = _compte("Deux")
    src = _source(acc)
    rel = _fichier(acc, src, "source.mp4", 80_000)
    storage.publier(rel)
    corps = objet.objets[rel]["corps"]
    storage.abs_path(rel).unlink()
    vraie_reception = objet.download_file
    receptions = []

    def reception_lente(Bucket, Key, Filename, **kw):
        receptions.append(Key)
        time.sleep(0.5)
        return vraie_reception(Bucket, Key, Filename, **kw)
    monkeypatch.setattr(objet, "download_file", reception_lente)
    lus, erreurs = [], []

    def montage():
        try:
            lus.append(storage.local(rel).read_bytes())
        except Exception as exc:  # noqa: BLE001 — rapporté par l'assertion
            erreurs.append(exc)
    fils = [threading.Thread(target=montage) for _ in range(2)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join(10)
    assert erreurs == [] and receptions == [rel] and lus == [corps, corps]


def test_une_tache_signe_sa_presence_pendant_un_long_envoi(objet, monkeypatch):
    """Verrou périmé (jobs.STALE_AFTER) pendant un gros envoi au stockage : la tâche signe sa présence (fil du
    worker, `jobs.heartbeat`) tant que l'envoi dure ; aucun autre worker ne la reprend en double. Échelle réduite :
    verrou périmé à 1 s, signature toutes les 0,2 s, envoi de 3 s."""
    import threading
    import types

    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.models import Job

    class SignatureRapide(threading.Event):
        def wait(self, timeout=None):
            return super().wait(None if timeout is None else timeout / 300)      # 60 s → 0,2 s
    monkeypatch.setattr(worker, "threading", types.SimpleNamespace(Event=SignatureRapide, Thread=threading.Thread))
    monkeypatch.setattr(jobs, "STALE_AFTER", timedelta(seconds=1))
    acc = _compte("Long")
    rel = _fichier(acc, _source(acc), "shorts/long.mp4", 10_000)
    monkeypatch.setitem(pipeline.HANDLERS, "essai_envoi", lambda p: storage.publier(p["rel"]))
    with db.session() as s:
        job_id = jobs.enqueue(s, "essai_envoi", {"rel": rel}, account_id=acc).id
    vrai_envoi = objet.upload_file
    etats, signatures = [], []
    vraie_signature = jobs.heartbeat
    monkeypatch.setattr(jobs, "heartbeat", lambda i, w=None: (signatures.append(i), vraie_signature(i, w))[1])

    def envoi_long(Filename, Bucket, Key, **kw):
        for _ in range(15):                                  # 3 s, cinq fois le délai du verrou périmé
            time.sleep(0.2)
            with db.session() as s:
                jobs._requeue_stale(s)                       # ce que fait tout autre worker avant de réclamer
            with db.session() as s:
                etats.append(s.get(Job, job_id).status)
        return vrai_envoi(Filename, Bucket, Key, **kw)
    monkeypatch.setattr(objet, "upload_file", envoi_long)
    assert worker.run_one("w", ["essai_envoi"])
    assert set(etats) == {"running"} and len(signatures) >= 5
    with db.session() as s:
        assert s.get(Job, job_id).status == "done"
    assert storage.sur(storage.abs_path(rel))


def test_panne_du_stockage_le_disque_sert_ce_qu_il_a(objet, client):
    """Stockage injoignable : une vidéo encore dans le cache local se lit quand même (servie par l'application,
    lecture et téléchargement d'un lien partagé), « Mes vidéos » s'affiche ; seule une vidéo qui n'est plus qu'au
    stockage dit 503. Le stockage revenu, la redirection signée revient."""
    from voilaclip import db, partage, storage
    from voilaclip.models import User
    _, _, ids, rels = _shorts_ranges(client, "Panne")
    storage.abs_path(rels[2]).unlink()                      # celle-ci n'est plus qu'au stockage
    with db.session() as s:
        user = s.query(User).filter(User.name == "Panne").one()
        jeton = partage.create_link(s, user, [ids[0]], allow_download=True)[1]
    assert client.get(f"/media/{rels[0]}", follow_redirects=False).status_code == 302
    storage.installer_client(objet, "faux-bucket")
    objet.panne = True
    r = client.get(f"/media/{rels[0]}", follow_redirects=False)
    assert r.status_code == 200 and r.content == storage.abs_path(rels[0]).read_bytes()
    r = client.get(f"/media/{rels[1]}", follow_redirects=False)     # coupe-circuit ouvert : le disque répond
    assert r.status_code == 200 and r.content == storage.abs_path(rels[1]).read_bytes()
    assert client.get(f"/media/{rels[2]}", follow_redirects=False).status_code == 503
    r = client.get(f"/p/{jeton}/video?dl=1", follow_redirects=False)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert r.content == storage.abs_path(rels[0]).read_bytes()
    assert client.get("/app/videos").status_code == 200
    objet.panne = False
    storage._panne_jusqua = 0.0
    assert client.get(f"/media/{rels[0]}", follow_redirects=False).status_code == 302


def test_retirer_n_attend_pas_le_client_patient(objet, client):
    """« Retirer » une vidéo quand le stockage ne répond pas : une seule requête (client rapide du site, un essai),
    puis plus aucune pendant le coupe-circuit — jamais les trois essais du client des tâches (~2 minutes avec une
    ligne de la base verrouillée)."""
    from voilaclip import db, storage
    from voilaclip.models import Source
    _, src, _, _ = _shorts_ranges(client, "Vite")
    storage.installer_client(objet, "faux-bucket")
    objet.panne = True
    objet.appels.clear()
    client.post(f"/app/sources/{src}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    assert objet.appels == ["list_objects_v2"]
    client.post(f"/app/sources/{src}/retirer", data={"confirmer": "1"}, follow_redirects=False)
    assert objet.appels == ["list_objects_v2"]              # coupe-circuit : rien de plus pendant 30 s
    with db.session() as s:
        assert s.get(Source, src) is not None


def test_recuperation_interrompue_jamais_prise_pour_la_video_entiere(objet, monkeypatch):
    """yt-dlp écrit sans fichier provisoire : un arrêt (déploiement) pendant la récupération laissait un
    `source.mp4` tronqué, que le nouvel essai prenait pour la vidéo entière — analysée tronquée et, en rangement
    « objet », rangée pour de bon. La récupération se fait maintenant dans un dossier de travail neuf, mise en place
    d'un coup ; les restes d'un essai interrompu (ancienne version comprise) sont effacés avant le nouvel essai."""
    from collections import namedtuple

    from voilaclip import db, doublons, pipeline, services, storage
    from voilaclip.integrations import download
    from voilaclip.media import ffmpeg
    from voilaclip.models import Source
    acc = _compte("Coupure")
    src = _source(acc, kind="youtube", status="queued", external_id="aaaaaaaaa09",
                  original_url="https://www.youtube.com/watch?v=aaaaaaaaa09")
    dossier = storage.source_dir(acc, src)
    out = dossier / "source.mp4"
    monkeypatch.setattr(doublons, "reprendre_chapitres", lambda source_id: False)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    Info = namedtuple("Info", "has_video has_audio duration width height fps")
    monkeypatch.setattr(ffmpeg, "probe", lambda path: Info(True, True, 600.0, 1280, 720, 30.0))
    entiere = os.urandom(30_000)
    appels = []

    def coupee(url, cible, progress=None, **k):
        appels.append(sorted(p.name for p in cible.parent.iterdir()))
        cible.write_bytes(entiere[:10_000])                 # récupérée à moitié…
        (cible.parent / "source.f137.mp4").write_bytes(b"morceau")
        raise download.DownloadError("coupure du réseau")   # …puis coupée
    monkeypatch.setattr(download, "fetch", coupee)
    with pytest.raises(download.DownloadError):
        pipeline.ingest({"source_id": src})
    assert not out.exists() and not (dossier / "w" / "recuperation").exists() and objet.cles("comptes/") == []
    # Un processus tué n'a pas le temps de faire le ménage : restes dans le dossier de travail, et (ancienne version)
    # un source.mp4 tronqué à sa place, sans chemin en base.
    reste = storage.work_dir(acc, src, "recuperation")
    (reste / "source.mp4").write_bytes(entiere[:5_000])
    (reste / "source.f137.mp4").write_bytes(b"morceau")
    out.write_bytes(entiere[:10_000])

    def entiere_cette_fois(url, cible, progress=None, **k):
        appels.append(sorted(p.name for p in cible.parent.iterdir()))
        assert not out.exists()                             # le reste tronqué n'a pas été pris pour la vidéo
        cible.write_bytes(entiere)
        return cible
    monkeypatch.setattr(download, "fetch", entiere_cette_fois)
    pipeline.ingest({"source_id": src})
    assert appels == [[], []]                               # chaque essai part d'un dossier de travail vide
    assert out.read_bytes() == entiere and objet.objets[storage.rel(out)]["corps"] == entiere
    assert not (dossier / "w" / "recuperation").exists()
    with db.session() as s:
        row = s.get(Source, src)
        assert (row.file_path, row.status) == (storage.rel(out), "queued")
    # La vidéo récupérée (chemin en base) n'est jamais refaite : un nouvel essai la reprend telle quelle.
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("vidéo récupérée de nouveau"))
    pipeline.ingest({"source_id": src})
    assert out.read_bytes() == entiere


def test_video_refusee_pour_quota_est_rangee_et_quitte_le_disque(objet, monkeypatch):
    """Une VOD récupérée puis refusée pour quota (formule d'essai) restait sur le disque sans être rangée : le cache
    ne retire jamais un fichier non rangé, elle y restait jusqu'à la purge (19/11/2026 : 18 Go en production). Elle
    est maintenant rangée avant le contrôle des heures : le refus reste dit, le cache peut la retirer, et « Relancer »
    la reprend du stockage sans la récupérer de nouveau."""
    import dataclasses

    from voilaclip import billing, config, db, jeu, jobs, pipeline, services, storage
    from voilaclip.integrations import download
    from voilaclip.media import ffmpeg
    from voilaclip.models import Job, Source
    acc = _compte("Quota")
    src = _source(acc, kind="twitch_vod", status="queued", external_id="2926983062",
                  original_url="https://www.twitch.tv/videos/2926983062")
    out = storage.source_dir(acc, src) / "source.mp4"
    corps = os.urandom(40_000)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    monkeypatch.setattr(jeu, "garder_chapitres", lambda source_id: None)
    Info = namedtuple("Info", "has_video has_audio duration width height fps")
    monkeypatch.setattr(ffmpeg, "probe", lambda path: Info(True, True, 600.0, 1280, 720, 30.0))

    def recuperee(url, cible, progress=None, **k):
        cible.write_bytes(corps)
        os.utime(cible, (VIEUX, VIEUX))         # récupérée il y a des heures (au-delà de la grâce du cache)
        return cible
    monkeypatch.setattr(download, "fetch", recuperee)

    def quota(*a, **k):
        raise billing.QuotaError("Quota de la formule Essai atteint (4,7 h sur 5 h ce mois-ci).")
    monkeypatch.setattr(billing, "check_hours", quota)
    with pytest.raises(jobs.Permanent, match="Quota de la formule Essai atteint"):
        pipeline.ingest({"source_id": src})
    rel = storage.rel(out)
    assert objet.objets[rel]["corps"] == corps and storage.sur(out)          # rangée malgré le refus
    with db.session() as s:
        assert s.get(Source, src).file_path == rel
        assert s.query(Job).filter_by(kind="analyze").count() == 0          # aucune analyse au-delà du quota
    # Refusée (« failed »), elle n'occupe plus rien : le cache la retire du disque, sans rien perdre.
    with db.session() as s:
        s.get(Source, src).status = "failed"
    os.utime(out, ns=(int(VIEUX * 1e9), out.stat().st_mtime_ns))      # dernier usage ancien, même date de fichier
    reglages = config.settings
    monkeypatch.setattr(config, "settings", dataclasses.replace(reglages, cache_max_go=0.0))
    assert storage.entretenir_cache()["retires"] == 1 and not out.exists()
    monkeypatch.setattr(config, "settings", reglages)
    # « Relancer » après un changement de formule : reprise du stockage, jamais récupérée de nouveau.
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("vidéo récupérée de nouveau"))
    monkeypatch.setattr(billing, "check_hours", lambda *a, **k: None)
    with db.session() as s:
        s.get(Source, src).status = "queued"
    pipeline.ingest({"source_id": src})
    assert out.read_bytes() == corps
    with db.session() as s:
        assert s.query(Job).filter_by(kind="analyze").count() == 1


def test_bascule_avec_des_fichiers_pas_encore_migres(objet, client, monkeypatch):
    """STOCKAGE=objet posé alors que des fichiers n'ont pas encore été migrés (écrits en « local » après le dernier
    passage de vers_stockage) : rien n'est dit introuvable ni récupéré de nouveau tant que le fichier est sur le
    disque. Lecture, miniature, lien partagé, archive : servis depuis le disque ; le cache ne les retire jamais ;
    « Relancer » une vidéo les reprend tels quels (et les range enfin)."""
    import dataclasses
    import io
    import zipfile
    from collections import namedtuple

    from voilaclip import config, db, doublons, partage, pipeline, services, storage
    from voilaclip.integrations import download
    from voilaclip.media import ffmpeg
    from voilaclip.models import Moment, Short, Source, User
    login(client, "Bascule")
    with db.session() as s:
        user = s.query(User).filter(User.name == "Bascule").one()
        acc = user.account_id
    src = _source(acc, kind="youtube", status="failed", external_id="aaaaaaaaa07",
                  original_url="https://www.youtube.com/watch?v=aaaaaaaaa07")
    origine = _fichier(acc, src, "source.mp4", 20_000, usage=VIEUX)
    with db.session() as s:
        m = Moment(account_id=acc, source_id=src, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src, moment_id=m.id, status="ready", title="Pas migré", duration=10)
        s.add(sh)
        s.flush()
        short_id = sh.id
    video = _fichier(acc, src, f"shorts/{short_id}.mp4", 6000, usage=VIEUX)
    image = _fichier(acc, src, f"shorts/{short_id}-miniature-0.jpg", 800, usage=VIEUX)
    with db.session() as s:
        s.get(Source, src).file_path = origine
        s.get(Short, short_id).video_path = video
        jeton = partage.create_link(s, s.get(User, user.id), [short_id], allow_download=True)[1]
    assert objet.objets == {}                               # rien de migré
    assert all(storage.existe(rel) for rel in (origine, video, image))
    r = client.get(f"/media/{video}", follow_redirects=False)
    assert r.status_code == 200 and r.content == storage.abs_path(video).read_bytes()
    assert client.get(f"/media/{image}").status_code == 200
    assert client.get(f"/p/{jeton}/video", follow_redirects=False).status_code == 200
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": [short_id], "retour": "/app/videos"})
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 1 and r.headers["x-shorts-laisses"] == "0"
    for rel in (origine, video, image):
        os.utime(storage.abs_path(rel), (VIEUX, VIEUX))   # usages anciens : seul « pas rangé » les garde
    reglages = config.settings
    monkeypatch.setattr(config, "settings", dataclasses.replace(reglages, cache_max_go=0.0))
    assert storage.entretenir_cache(occupees=set())["retires"] == 0                     # jamais un fichier non rangé
    monkeypatch.setattr(config, "settings", reglages)
    assert all(storage.abs_path(rel).is_file() for rel in (origine, video, image))
    # « Relancer » : l'entrée reprend la vidéo du disque, sans la récupérer de nouveau, et la range.
    client.post(f"/app/sources/{src}/analyser", data={"game": "generic", "shorts_wanted": 0}, follow_redirects=False)
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("vidéo récupérée de nouveau"))
    monkeypatch.setattr(doublons, "reprendre_chapitres", lambda source_id: False)
    monkeypatch.setattr(services, "disk_room", lambda: None)
    Info = namedtuple("Info", "has_video has_audio duration width height fps")
    monkeypatch.setattr(ffmpeg, "probe", lambda path: Info(True, True, 600.0, 1280, 720, 30.0))
    pipeline.ingest({"source_id": src})
    assert objet.objets[origine]["corps"] == storage.abs_path(origine).read_bytes() and storage.sur(storage.abs_path(origine))


def test_archive_zip_pendant_que_le_cache_se_vide(objet, client):
    """L'archive se lit pendant son envoi : un short retiré du cache entre la préparation et sa lecture est
    rapatrié de nouveau (archive entière) ; s'il n'est plus nulle part, il est sauté et l'archive reste lisible."""
    import io
    import zipfile

    from voilaclip import db, fuseau, selection, storage
    from voilaclip.models import Account
    acc, _, ids, rels = _shorts_ranges(client, "Vidage")
    with db.session() as s:
        liste, laisses = selection.fichiers(s, acc, ids, fuseau.de(s.get(Account, acc)))
    assert len(liste) == 3 and laisses == 0
    storage.abs_path(rels[1]).unlink()                      # l'entretien du cache passe pendant l'envoi
    objet.objets.pop(rels[2])                               # celui-ci n'est plus nulle part (effacé entre-temps)
    storage.abs_path(rels[2]).unlink()
    archive = zipfile.ZipFile(io.BytesIO(b"".join(selection.flux_zip(liste))))
    assert archive.testzip() is None and len(archive.namelist()) == 2
    assert sorted(archive.read(n) for n in archive.namelist()) == sorted(objet.objets[r]["corps"] for r in rels[:2])
    assert storage.abs_path(rels[1]).is_file()             # rapatrié pour l'archive


def test_un_montage_n_est_pas_refait_pour_rien_pendant_une_panne(objet, monkeypatch):
    """Stockage injoignable AVANT un montage : le short ne pourrait pas être rangé. La tâche est reportée sans essai
    consommé et SANS monter (avant : montage complet toutes les 5 minutes pendant toute la panne, pour échouer au
    rangement) ; le short ne passe pas « en montage ». Le stockage revenu, le montage se fait."""
    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.models import Job, Moment, Short
    acc = _compte("Attente")
    src = _source(acc)
    with db.session() as s:
        m = Moment(account_id=acc, source_id=src, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src, moment_id=m.id, status="queued")
        s.add(sh)
        s.flush()
        short_id = sh.id
        job_id = jobs.enqueue(s, "render", {"short_id": short_id}, account_id=acc).id
    montages = []
    monkeypatch.setattr(pipeline.ffmpeg, "probe", lambda path: montages.append(path) or pytest.fail("monté"))
    storage.installer_client(objet, "faux-bucket")            # oublie aussi la dernière vérification
    objet.panne = True
    assert worker.run_one("w", ["render"])
    with db.session() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.attempts) == ("queued", 0) and "injoignable" in job.error
        assert s.get(Short, short_id).status == "queued" and montages == []
    objet.panne = False
    monkeypatch.setattr(storage, "_verifie", None)
    with pytest.raises(pytest.fail.Exception):
        pipeline.render_short({"short_id": short_id})       # stockage revenu : le montage commence (sonde)
    assert len(montages) == 1


def test_retour_arriere_verifie_la_place_avant_de_ramener(objet, monkeypatch, capsys):
    """`vers_stockage --rapatrier` : rien n'est ramené si le disque ne peut pas tout GARDER — place libre sous
    MIN_FREE_GB (+ la marge du cache en « objet »), ou cache plus grand que CACHE_MAX_GO alors que le rangement
    « objet » est encore en service (l'entretien horaire retirerait aussitôt ce qui est ramené). Sinon le fichier
    revient avec sa date de modification d'origine et un usage récent (le cache ne le prend pas pour un vieux)."""
    import shutil as sh

    from scripts import vers_stockage
    from voilaclip import storage
    monkeypatch.setattr("voilaclip.objets.client_s3", lambda *a, **k: objet)
    acc = _compte("Retour")
    rel = _fichier(acc, _source(acc), "shorts/r.mp4", 4000, usage=VIEUX)
    storage.publier(rel)
    mtime = storage.abs_path(rel).stat().st_mtime_ns
    storage.abs_path(rel).unlink()
    vrai = sh.disk_usage
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(sh, "disk_usage", lambda p: Usage(100 * 1024 ** 3, 95 * 1024 ** 3, 5 * 1024 ** 3))
    for args in (["--rapatrier"], ["--rapatrier", "--appliquer"]):
        assert vers_stockage.main(args) == 1
        sortie = capsys.readouterr().out
        assert "PLACE INSUFFISANTE" in sortie and "Rien n'est ramené" in sortie
    assert not storage.abs_path(rel).exists() and "download_file" not in objet.appels
    monkeypatch.setattr(sh, "disk_usage", vrai)
    monkeypatch.setattr(storage, "taille_cache", lambda: 40 * 1024 ** 3)       # cache déjà à sa borne
    assert vers_stockage.main(["--rapatrier", "--appliquer"]) == 1
    assert "poser d'abord CACHE_MAX_GO=41" in capsys.readouterr().out and not storage.abs_path(rel).exists()
    monkeypatch.setattr(storage, "taille_cache", lambda: 0)
    monkeypatch.setenv("MIN_FREE_GB", "0")
    from voilaclip import config
    config.reload_settings()
    storage.installer_client(objet, "faux-bucket")
    assert vers_stockage.main(["--rapatrier", "--appliquer"]) == 0
    st = storage.abs_path(rel).stat()
    assert st.st_mtime_ns == mtime and time.time() - st.st_atime < 60 and storage.sur(storage.abs_path(rel))


def test_une_demande_d_import_en_cours_ne_retient_pas_le_cache_de_son_espace(objet, monkeypatch):
    """Essai réel sur la préprod (16/11) : sous pression de place, la garde appelée PENDANT une demande d'import
    (tâche `chaines_import`, qui porte l'espace) ne retirait aucun fichier de cet espace — toute tâche « d'un
    espace » le retenait entier — et refusait la vidéo « disque plein » devant un cache plein de fichiers sûrement
    rangés. Les tâches qui ne touchent à aucun fichier ne retiennent plus rien ; la suppression d'un espace, si."""
    import dataclasses

    from voilaclip import config, db, jobs, storage
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, cache_max_go=1e-9, min_free_gb=0))
    acc, autre = _compte("Importe"), _compte("Supprime")
    range_a = _fichier(acc, _source(acc), "source.mp4", 3 * 1024 ** 2, usage=VIEUX)
    range_b = _fichier(autre, _source(autre), "source.mp4", 3 * 1024 ** 2, usage=VIEUX)
    _ranger(range_a, VIEUX)
    _ranger(range_b, VIEUX)
    with db.session() as s:
        jobs.enqueue(s, "chaines_import", {"account_id": acc, "videos": []}, account_id=acc)
        jobs.enqueue(s, "delete_account_files", {"account_id": autre}, account_id=autre)
    assert jobs.claim("w1", ["chaines_import"]) is not None and jobs.claim("w2", ["delete_account_files"]) is not None
    assert storage.sources_occupees() == {f"comptes/{autre}/"}
    rapport = storage.entretenir_cache()
    assert rapport["retires"] == 1
    assert not storage.abs_path(range_a).exists() and storage.abs_path(range_b).exists()
    assert storage.local(range_a).stat().st_size == 3 * 1024 ** 2          # rien n'est perdu : il revient à la demande
    assert {"chaines", "chaines_import", "chaines_dates", "chaines_auto"} <= storage.SANS_FICHIER


def test_la_garde_de_place_d_une_page_ne_vide_pas_le_cache_pendant_des_minutes(objet, monkeypatch):
    """La garde de place est aussi appelée par une page (envoi d'un fichier, lien collé) : vider un cache de milliers
    de fichiers coûte une lecture du stockage par fichier. Elle s'arrête au bout de son temps ; la purge et les tâches
    finissent le travail, sans borne."""
    import dataclasses

    from voilaclip import config, services, storage
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, cache_max_go=1e-9, min_free_gb=0))
    acc = _compte("Garde")
    src = _source(acc)
    rels = [_fichier(acc, src, f"shorts/{i}.mp4", 3 * 1024 ** 2, usage=VIEUX) for i in range(6)]
    for rel in rels:
        _ranger(rel, VIEUX)
    vraie = storage.sur
    horloge = {"t": 0.0}
    monkeypatch.setattr(storage.time, "monotonic", lambda: horloge["t"])

    def sur_lente(chemin):
        horloge["t"] += 5.0              # chaque lecture du stockage « dure » cinq secondes
        return vraie(chemin)
    monkeypatch.setattr(storage, "sur", sur_lente)
    rapport = storage.entretenir_cache(budget=services.GARDE_SECONDES)
    assert 1 <= rapport["retires"] <= 3 and sum(storage.abs_path(r).exists() for r in rels) == 6 - rapport["retires"]
    reste = storage.entretenir_cache()                       # la purge horaire, elle, va au bout
    assert rapport["retires"] + reste["retires"] == 6
