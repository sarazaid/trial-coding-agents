"""Direct OBS : segments écrits comme MediaMTX, short pendant le live, recollage à la fin (vidéo d'essai du dépôt).
Le détail (horloge avec trous, rangement, veilleur) : tests/test_direct.py, sans fichier externe."""
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import RECEPTEUR

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "live-test.mp4"


def _fake_mediamtx_segments(folder: Path, started) -> None:
    """Découpe la vidéo de test en segments de 10 s nommés comme ceux de MediaMTX."""
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "tmp"
    tmp.mkdir()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(SAMPLE), "-t", "120", "-c", "copy",
                    "-f", "segment", "-segment_time", "10", "-reset_timestamps", "1", str(tmp / "s%03d.mp4")],
                   check=True)
    import os
    import time
    for f in sorted(tmp.glob("*.mp4")):
        i = int(f.stem[1:])
        t = started + timedelta(seconds=10 * i)
        target = folder / (t.strftime("%Y-%m-%d_%H-%M-%S-") + f"{t.microsecond:06d}.mp4")
        f.rename(target)
        old = time.time() - 60
        os.utime(target, (old, old))
    tmp.rmdir()


@pytest.mark.skipif(not SAMPLE.exists(), reason="vidéo de test absente (scripts/make_sample.py)")
def test_live_from_obs_end_to_end(client):
    from voilaclip import db, live, services
    from voilaclip.models import Account, Job, Marker, Moment, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="l@example.com", name="Suko").account_id
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "heures_illimitees": True}
        path, key = live.new_stream_key(s, compte)
    # MediaMTX : la publication n'est permise qu'avec la bonne clé ; la lecture, jamais ; et seul le récepteur demande.
    def auth(password, action="publish", headers=RECEPTEUR):
        return client.post("/api/live/auth", json={"path": path, "password": password, "action": action},
                           headers=headers).status_code
    assert auth(key) == 200 and auth("faux") == 401 and auth(key, "read") == 401 and auth(key, headers={}) == 403
    assert client.post(f"/api/live/evenement?path={path}&etat=debut").status_code == 403
    r = client.post(f"/api/live/evenement?path={path}&etat=debut",
                    headers={"X-Live-Secret": "secret-du-recepteur-de-test-0123456789"})
    assert "commencé" in r.json()["etat"]
    with db.session() as s:
        src = s.scalar(__import__("sqlalchemy").select(Source).where(Source.kind == "obs_live"))
        source_id, started = src.id, live.jobs.utc(src.recorded_at)
        # Le streamer a tapé « !clip » 10 s après la mort (vers 57 s).
        s.add(Marker(account_id=acc, at=started + timedelta(seconds=66), origin="chat", label="mort"))
    _fake_mediamtx_segments(live.live_root() / path, started)
    live.live_tick({"source_id": source_id})
    with db.session() as s:
        moments = s.query(Moment).filter(Moment.source_id == source_id).all()
        assert moments and all(m.origin == "live" and m.clip_path for m in moments)
        assert any(abs(m.peak - 58) < 6 for m in moments)
        assert s.query(Short).filter(Short.source_id == source_id).count() == len(moments)
        assert s.query(Job).filter(Job.kind == "render").count() == len(moments)
        assert s.get(Source, source_id).duration >= 100
    client.post(f"/api/live/evenement?path={path}&etat=fin",
                headers={"X-Live-Secret": "secret-du-recepteur-de-test-0123456789"})
    live.live_tick({"source_id": source_id, "final": True})
    live.live_finish({"source_id": source_id})
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.file_path.endswith("source.mp4") and src.duration >= 110
        assert s.query(Job).filter(Job.kind == "analyze").count() == 1
