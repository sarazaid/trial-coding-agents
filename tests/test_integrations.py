"""Chemins Twitch et YouTube, réseau simulé (aucun appel réel)."""
import pytest
from conftest import post_valide

from voilaclip import db, jobs, pipeline, services
from voilaclip.integrations import google, twitch
from voilaclip.models import Account, Connection, Job, Moment, Publication, Short, Source


def _setup(s):
    acc = services.login_user(s, email="suko@example.com", name="Suko").account_id
    services.upsert_connection(s, acc, "twitch", "111", "Suko", {"access_token": "t", "expires_in": 3600,
                                                                 "refresh_token": "r"})
    return acc


def test_twitch_vod_import_checks_ownership(env, monkeypatch):
    videos = {"1": {"user_id": "999", "title": "pas à moi"},
              "2": {"user_id": "111", "title": "Mon live", "created_at": "2026-11-10T20:00:00Z",
                    "duration": "2h3m4s"}}
    monkeypatch.setattr(twitch, "get_video", lambda vid: videos.get(vid))
    with db.session() as s:
        acc = _setup(s)
        with pytest.raises(services.Refused, match="pas sur ta chaîne"):
            services.import_url(s, acc, "https://www.twitch.tv/videos/1")
        with pytest.raises(services.Refused, match="introuvable"):
            services.import_url(s, acc, "https://www.twitch.tv/videos/3")
        src = services.import_url(s, acc, "https://www.twitch.tv/videos/2", game="fortnite")
        assert src.kind == "twitch_vod" and src.channel_id == "111" and src.duration == 7384
        assert src.recorded_at.isoformat().startswith("2026-11-10T20:00")
        assert s.query(Job).filter(Job.kind == "ingest").count() == 1
        with pytest.raises(services.Refused, match="Relie d'abord ta chaîne YouTube"):
            services.import_url(s, acc, "https://youtu.be/dQw4w9WgXcQ")


def test_live_chat_is_aligned_on_the_vod(env):
    from datetime import datetime, timedelta, timezone
    from voilaclip.models import ChatMessage
    start = datetime(2026, 11, 10, 20, 0, tzinfo=timezone.utc)
    with db.session() as s:
        acc = _setup(s)
        src = Source(account_id=acc, kind="twitch_vod", channel_id="111", recorded_at=start, duration=600)
        s.add(src)
        for sec in (10, 300, 900):
            s.add(ChatMessage(account_id=acc, channel_id="111", sent_at=start + timedelta(seconds=sec), text="KEKW"))
        s.flush()
        assert [round(t) for t, _ in pipeline._chat_for(s, src)] == [10, 300]


def test_youtube_publication_flow(env, monkeypatch, tmp_path):
    uploaded = {}

    def fake_upload(token, video, meta):
        uploaded.update(token=token, meta=meta)
        return {"id": "abc123", "status": {"privacyStatus": meta["status"]["privacyStatus"]}}

    monkeypatch.setattr(google, "upload", fake_upload)
    monkeypatch.setattr(google, "set_thumbnail", lambda *a: "")
    with db.session() as s:
        acc = _setup(s)
        services.upsert_connection(s, acc, "youtube", "UC1", "Suko YT", {"access_token": "yt", "expires_in": 3600,
                                                                         "refresh_token": "r"})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        video = tmp_path / "data" / "v.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"mp4")
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="Titre",
                   video_path="v.mp4", hashtags=["#fortnite"])
        s.add(sh)
        s.flush()
        services.approve(s, acc, sh.id)
        post_valide(s, sh.id, "youtube")
        pub = services.request_publication(s, acc, sh.id, "youtube", None)
        pub_id, short_id = pub.id, sh.id
    job = jobs.claim("w")
    assert job.kind == "publish"
    pipeline.publish(job.payload)
    with db.session() as s:
        pub = s.get(Publication, pub_id)
        assert pub.status == "published" and pub.url.endswith("/abc123")
        assert s.get(Short, short_id).status == "published"
    assert uploaded["token"] == "yt" and uploaded["meta"]["status"]["privacyStatus"] == "public"


def test_publish_refuses_unvalidated_short(env):
    with db.session() as s:
        acc = _setup(s)
        conn = services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", video_path="v.mp4")
        s.add(sh)
        s.flush()
        pub = Publication(account_id=acc, short_id=sh.id, connection_id=conn.id, provider="youtube")
        s.add(pub)
        s.flush()
        pub_id = pub.id
    with pytest.raises(jobs.Permanent, match="rien ne part sans validation"):
        pipeline.publish({"publication_id": pub_id})


def test_autopublish_only_when_streamer_enabled_it(env):
    with db.session() as s:
        acc = _setup(s)
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", score=2.0)
        s.add(sh)
        s.flush()
        pipeline._maybe_autopublish(s, sh)
        assert sh.status == "ready" and s.query(Publication).count() == 0
        with pytest.raises(services.Refused):  # réservé aux formules Pro et Studio
            services.update_settings(s, acc, {"autopublish": {"enabled": True, "threshold": 1.5}})
        s.get(Account, acc).plan = "pro"
        services.update_settings(s, acc, {"autopublish": {"enabled": True, "threshold": 1.5}})
        pipeline._maybe_autopublish(s, sh)
        assert sh.status == "scheduled"
        pub = s.query(Publication).one()
        assert pub.automatic and pub.scheduled_at is not None
        assert s.get(Connection, pub.connection_id).provider == "youtube"
