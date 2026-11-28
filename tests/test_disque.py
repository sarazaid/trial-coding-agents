"""Garde du disque : sous le seuil d'espace libre, aucune nouvelle vidéo n'est acceptée."""
import collections
import dataclasses

import pytest

from tests.conftest import login

Usage = collections.namedtuple("Usage", "total used free")


def _disque(monkeypatch, libres_go: float):
    import shutil
    monkeypatch.setattr(shutil, "disk_usage", lambda chemin: Usage(160 * 1024 ** 3, 0, int(libres_go * 1024 ** 3)))


def _compte():
    from sqlalchemy import select

    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        return s.scalar(select(User)).account_id


def test_envoi_et_import_refuses_sous_le_seuil(client, monkeypatch):
    from voilaclip import db, services

    login(client, "Streamer")
    compte = _compte()
    _disque(monkeypatch, 3)
    with db.session() as s:
        with pytest.raises(services.Refused) as refus:
            services.create_upload(s, compte, "live.mp4", 1024 * 1024)
        assert str(refus.value) == services.DISK_FULL and "disque" not in services.DISK_FULL.lower()
        with pytest.raises(services.Refused):
            services.import_url(s, compte, "https://www.twitch.tv/videos/123456789")
    r = client.post("/api/uploads", json={"filename": "live.mp4", "size": 1024 * 1024})
    assert r.status_code == 400 and r.json()["erreur"] == services.DISK_FULL


def test_envoi_accepte_avec_de_la_place_et_garde_reglable(client, monkeypatch):
    from voilaclip import config, db, services

    login(client, "Streamer")
    compte = _compte()
    _disque(monkeypatch, 80)
    with db.session() as s:
        assert services.create_upload(s, compte, "live.mp4", 1024 * 1024).id
    _disque(monkeypatch, 3)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, min_free_gb=0))   # garde coupée
    with db.session() as s:
        assert services.create_upload(s, compte, "live2.mp4", 1024 * 1024).id
