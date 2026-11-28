"""Un fichier servi ne tient aucune connexion à la base (incident du 18/11/2026 : une page de miniatures froides
a pris les 15 connexions du réservoir ; le site entier attendait 30 s, puis répondait 500)."""
import os

import pytest
from conftest import login
from starlette.responses import Response


def _temoin(monkeypatch, *modules):
    """Remplace chaque façon de servir un fichier par un témoin qui note les connexions sorties du réservoir."""
    from voilaclip import db
    pool = db.engine().pool
    if not hasattr(pool, "checkedout"):
        pytest.skip("réservoir sans compteur de connexions")
    pris = []

    def temoin(*_a, **_k):
        pris.append(pool.checkedout())
        return Response(status_code=200)

    from voilaclip.web import medias
    monkeypatch.setattr(medias, "servir", temoin)
    for module in modules:
        monkeypatch.setattr(module, "FileResponse", temoin)
    return pris


def test_media_rend_sa_connexion_avant_de_servir(client, monkeypatch):
    from voilaclip import db, storage
    from voilaclip.models import User
    from voilaclip.web import api
    login(client, "Miniatures")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Miniatures").one().account_id
    path = storage.account_dir(acc, "essai") / "miniature.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(64))
    pris = _temoin(monkeypatch, api)
    assert client.get(f"/media/{storage.rel(path)}").status_code == 200
    assert pris == [0]


def test_page_partagee_rend_sa_connexion_avant_de_servir(client, monkeypatch):
    from voilaclip import db, partage, storage
    from voilaclip.models import Moment, Short, Source, User
    from voilaclip.web import partage as page_partage
    login(client, "Partage")
    with db.session() as s:
        user = s.query(User).filter(User.name == "Partage").one()
        src = Source(account_id=user.account_id, kind="twitch_vod", status="ready", duration=60.0)
        s.add(src)
        s.flush()
        m = Moment(account_id=user.account_id, source_id=src.id, start=0, end=10, peak=5, auto_start=0, auto_end=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=user.account_id, source_id=src.id, moment_id=m.id, status="ready", title="Été fou")
        s.add(sh)
        s.flush()
        video = storage.source_dir(user.account_id, src.id) / "shorts" / f"{sh.id}.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(os.urandom(2000))
        sh.video_path = storage.rel(video)
        jeton = partage.create_link(s, user, [sh.id], allow_download=True)[1]
    pris = _temoin(monkeypatch, page_partage)
    assert client.get(f"/p/{jeton}/video", follow_redirects=False).status_code == 200
    assert client.get(f"/p/{jeton}/video?dl=1", follow_redirects=False).status_code == 200
    assert pris == [0, 0]


def test_le_reservoir_se_regle(monkeypatch):
    import dataclasses

    from voilaclip import config
    monkeypatch.setenv("DB_POOL_SIZE", "12")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "30")
    reglages = config.load_settings()
    assert (reglages.db_pool_size, reglages.db_max_overflow) == (12, 30)
    monkeypatch.setenv("DB_POOL_SIZE", "0")
    assert config.load_settings().db_pool_size == 1
    assert dataclasses.fields(config.Settings)       # la classe reste constructible avec ses défauts
