from datetime import timedelta

import pytest
from petite_video import petite_video

from voilaclip import copywriter, jobs, security, services
from voilaclip.integrations import google, twitch
from voilaclip.media import render


def test_token_encryption_roundtrip(env):
    blob = security.encrypt("jeton-secret")
    assert blob.startswith("v1:") and "jeton-secret" not in blob
    assert security.decrypt(blob) == "jeton-secret"
    assert security.encrypt("") == ""


def test_author_hash_is_salted_and_stable():
    a = security.author_hash("sel1", "Bob")
    assert a == security.author_hash("sel1", "bob ") and a != security.author_hash("sel2", "bob")
    assert len(a) == 16


def test_queue_claim_retry_and_dedup(env):
    from voilaclip import db
    with db.session() as s:
        j1 = jobs.enqueue(s, "analyze", {"x": 1}, dedup_key="k")
        j2 = jobs.enqueue(s, "analyze", {"x": 2}, dedup_key="k")
        assert j1.id == j2.id
    job = jobs.claim("w1")
    assert job is not None and job.attempts == 1
    assert jobs.claim("w2") is None  # déjà pris
    assert jobs.fail(job.id, RuntimeError("panne")) is False  # nouvel essai prévu, plus tard
    assert jobs.claim("w1") is None
    assert jobs.fail(job.id, jobs.Permanent("illisible")) is True


def test_layouts():
    stack = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3])
    assert stack.kind == "stack" and stack.cam_out_h + stack.game_out_h == 1920
    gx, gy, gw, gh = stack.game
    assert gx + gw <= 1920 and gh <= 1080
    assert render.choose_layout(1920, 1080, None).kind == "blur"
    assert render.choose_layout(1080, 1920, [0.1, 0.1, 0.2, 0.2]).kind == "fit"
    graph = render.filter_graph(stack, 1920, 1080, peak_rel=10, ass_name="clip.ass", duration=30)
    assert "zoompan" in graph and "subtitles=clip.ass" in graph and "loudnorm" in graph


def test_copywriter_fallback_without_gateway():
    out = copywriter.generate("fortnite", ["mort", "death"], "il m'a tué", [], "suko")
    assert out["generated_by"] == "gabarit"
    assert len(out["titles"]["youtube"]) == 3 and "#fortnite" in out["hashtags"]["youtube"]
    assert "#suko" in out["hashtags"]["tiktok"]


def test_copywriter_merge_cleans_llm_output():
    base = copywriter.fallback("generic", [], "", "")
    merged = copywriter.merge(base, {"hooks": ["OH NON"], "titles": {"youtube": ['"Titre"']},
                                     "hashtags": {"youtube": ["Fortnite FR", "#gg"]}}, "generic")
    assert merged["titles"]["youtube"] == ["Titre"]
    assert merged["hashtags"]["youtube"][:2] == ["#fortnitefr", "#gg"]
    assert merged["titles"]["tiktok"] == base["titles"]["tiktok"]


def test_youtube_metadata_schedule_forces_private():
    from voilaclip.models import now
    when = now() + timedelta(days=1)
    meta = google.build_metadata("Titre", "Desc", ["#fortnite", "gg"], "public", when)
    assert meta["status"]["privacyStatus"] == "private" and meta["status"]["publishAt"].endswith("Z")
    assert "#Shorts" in meta["snippet"]["description"] and meta["snippet"]["tags"] == ["fortnite", "gg"]
    assert meta["snippet"]["categoryId"] == "20"


def test_url_parsing():
    assert twitch.vod_id_from_url("https://www.twitch.tv/videos/2283746581") == "2283746581"
    assert twitch.vod_id_from_url("https://twitch.tv/sukoplay") is None
    assert google.video_id_from_url("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert google.video_id_from_url("https://www.youtube.com/shorts/abcdefghijk") == "abcdefghijk"
    assert twitch.parse_duration("3h2m10s") == 3 * 3600 + 130


def test_eventsub_signature():
    import hashlib
    import hmac
    from datetime import datetime, timezone
    body = b'{"a":1}'
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    sig = "sha256=" + hmac.new(b"s3cr3t", ("id1" + ts).encode() + body, hashlib.sha256).hexdigest()
    headers = {"twitch-eventsub-message-id": "id1", "twitch-eventsub-message-timestamp": ts,
               "twitch-eventsub-message-signature": sig}
    assert twitch.verify_signature(headers, body, "s3cr3t")
    assert not twitch.verify_signature(headers, body + b" ", "s3cr3t")
    assert not twitch.verify_signature({**headers, "twitch-eventsub-message-timestamp": "2020-01-01T00:00:00Z"},
                                       body, "s3cr3t")


def _account(s, name):
    return services.login_user(s, email=f"{name}@example.com", name=name).account_id


def test_upload_chunks_and_isolation(env):
    from voilaclip import db
    with db.session() as s:
        a, b = _account(s, "a"), _account(s, "b")
        video = petite_video()      # une vraie vidéo : la fin de l'envoi contrôle son format réel
        src = services.create_upload(s, a, "live.mp4", len(video))
        services.append_chunk(s, a, src.id, 0, video[:5])
        with pytest.raises(services.Refused):
            services.append_chunk(s, a, src.id, 0, video[:5])  # mauvais décalage
        with pytest.raises(services.NotFound):
            services.append_chunk(s, b, src.id, 5, video[5:])  # pas son envoi
        with pytest.raises(services.Refused):
            services.complete_upload(s, a, src.id)  # incomplet
        services.append_chunk(s, a, src.id, 5, video[5:])
        services.complete_upload(s, a, src.id)
        with pytest.raises(services.Refused):
            services.create_upload(s, a, "virus.exe", 10)


def test_approve_reject_learn_and_publication_gate(env):
    from voilaclip import db
    from voilaclip.models import Account, Moment, Short, Source
    with db.session() as s:
        acc = _account(s, "c")
        src = Source(account_id=acc, kind="upload", status="ready", duration=600, file_path="x")
        s.add(src)
        s.flush()
        shorts = []
        for _ in range(2):
            m = Moment(account_id=acc, source_id=src.id, start=10, end=40, peak=30, signals={"laugh": 1.0},
                       auto_start=10, auto_end=40)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="t",
                       thumbs=[{"landscape": "a"}, {"landscape": "b"}])
            s.add(sh)
            s.flush()
            shorts.append(sh)
        with pytest.raises(services.Refused):
            services.request_publication(s, acc, shorts[0].id, "youtube", None)  # pas validé
        services.approve(s, acc, shorts[0].id, title="Mon titre", hashtags=["Fortnite", "#GG!"], thumb_choice=5)
        assert shorts[0].hashtags == ["#fortnite", "#gg"] and shorts[0].thumb_choice == 1
        w_after_keep = s.get(Account, acc).weights["signals"]["laugh"]
        services.reject(s, acc, shorts[1].id)
        assert s.get(Account, acc).weights["signals"]["laugh"] < w_after_keep
        with pytest.raises(services.Refused):
            services.request_publication(s, acc, shorts[0].id, "youtube", None)  # YouTube non relié
        sh = services.correct_moment(s, acc, shorts[0].id, 15, 45)
        assert sh.status == "queued"
        with pytest.raises(services.Refused):
            services.correct_moment(s, acc, shorts[0].id, 15, 16)


def test_fallback_titles_vary_between_shorts():
    firsts = {copywriter.fallback("fortnite", ["death"], seed=f"short-{i}")["titles"]["youtube"][0] for i in range(12)}
    assert len(firsts) >= 2
