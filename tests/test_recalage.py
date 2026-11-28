"""Recalage des moments déjà en base : tâche du worker, point d'entrée d'administration, montage."""
import dataclasses
import shutil
import subprocess
from itertools import pairwise

import numpy as np
import pytest
from test_bornes import SR, TALK, WORDS, said, synth

TOKEN = "a" * 32


def _probe(monkeypatch, duration: float = 60.0) -> None:
    """Pas de vrai fichier vidéo dans ces tests : ffprobe est simulé (le son vient du PCM déjà extrait)."""
    from voilaclip.media import ffmpeg
    monkeypatch.setattr(ffmpeg, "probe", lambda path: ffmpeg.ProbeInfo(duration, 1280, 720, 30.0, True, True, "h264"))


def _seed(pcm: np.ndarray, *, email: str = "r@example.com", start: float = 14.0, end: float = 35.0, peak: float = 25.0,
          short_status: str = "ready", file_path: str | None = None, clip_offset: float | None = None,
          **moment) -> dict:
    from voilaclip import db, services, storage
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email=email, name="R").account_id
        src = Source(account_id=acc, kind="upload", status="ready", duration=60.0, width=1280, height=720)
        s.add(src)
        s.flush()
        src.file_path = f"comptes/{acc}/{src.id}/source.mp4" if file_path is None else file_path
        values = {"auto_start": start, "auto_end": end, **moment}
        m = Moment(account_id=acc, source_id=src.id, start=start, end=end, peak=peak, **values)
        s.add(m)
        s.flush()
        if clip_offset is None:
            pcm.tofile(storage.work_dir(acc, src.id, "analyse") / "audio.pcm")
        else:   # moment du direct : son de son extrait, en temps de l'extrait
            m.clip_path, m.clip_offset = f"comptes/{acc}/{src.id}/moments/{m.id}.mp4", clip_offset
            pcm.tofile(storage.work_dir(acc, src.id, "live") / f"{m.id[:12]}.pcm")
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status=short_status, title="Mon titre",
                   layout="blur", hashtags=["#isaac"], variants={"hooks": ["ACCROCHE"]}, video_path="v.mp4")
        s.add(sh)
        s.flush()
        return {"account": acc, "source": src.id, "moment": m.id, "short": sh.id}


def _moment(ids: dict):
    from voilaclip import db
    from voilaclip.models import Moment
    with db.session() as s:
        m = s.get(Moment, ids["moment"])
        return m.start, m.end, m.auto_start, m.auto_end, list(m.transcript or [])


def test_recaler_moves_the_bounds_and_remounts_the_same_short(env, monkeypatch):
    from voilaclip import db, pipeline
    from voilaclip.models import Job, Short, Source
    _probe(monkeypatch)
    ids = _seed(synth(60.0, TALK))                       # 14,0 s : en plein mot ; 35,0 s : en pleine phrase
    pipeline.recaler({"source_id": ids["source"]})
    start, end, auto_start, auto_end, _ = _moment(ids)
    assert abs(start - 12.6) < 0.06 and abs(end - 38.3) < 0.06 and (auto_start, auto_end) == (start, end)
    with db.session() as s:
        sh = s.get(Short, ids["short"])                  # même short : identifiant, titre et réglages gardés
        assert (sh.status, sh.title, sh.layout, sh.hashtags, sh.variants) == ("queued", "Mon titre", "blur", ["#isaac"],
                                                                              {"hooks": ["ACCROCHE"]})
        jobs_ = s.query(Job).filter(Job.kind == "render").all()
        assert [j.payload for j in jobs_] == [{"short_id": ids["short"]}]
        src = s.get(Source, ids["source"])
        report = src.analysis["recalage"]["moments"]
        assert src.status == "ready"                     # pas de nouvel e-mail « shorts prêts »
    assert report[0]["etat"] == "recalé" and report[0]["avant"] == [14.0, 35.0] and report[0]["apres"] == [start, end]
    assert report[0]["debut"] == "parole" and report[0]["shorts"] == [ids["short"]] and report[0]["niveau_debut"] < -15
    pipeline.recaler({"moment_id": ids["moment"]})       # une seconde fois : plus rien ne bouge
    assert _moment(ids)[:2] == (start, end)
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "render").count() == 1


def test_recaler_retranscribes_only_when_the_known_words_are_too_narrow(env, monkeypatch):
    from voilaclip import config, pipeline
    from voilaclip.media import bornes, transcribe
    _probe(monkeypatch)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, transcribe_backend="gateway"))
    calls = []

    def fake(wav, language=None):                        # la fenêtre transcrite commence 6 s avant le début
        calls.append(transcribe._wav_duration(wav))
        return transcribe.offset(WORDS, -8.0)
    monkeypatch.setattr(transcribe, "transcribe", fake)
    narrow = [w for w in WORDS if 13.0 <= w["s"] <= 36.0]          # comme avant : la seule fenêtre du short
    ids = _seed(synth(60.0, TALK), transcript=narrow)
    report = pipeline.recaler_moment(ids["moment"])
    assert calls == [33.0] and report["transcription"] == "refaite"         # de 8 s à 41 s
    assert report["debut"] == "phrase" and report["premier_mot"] == "Attends" and report["dernier_mot"] == "fini."
    start, end, _, _, words = _moment(ids)
    assert [w["w"] for w in bornes.clip_words(words, start, end)][:2] == ["Attends", "je"]
    assert words[0]["w"] == "C'était" and all(a["e"] <= b["s"] + 1e-6 for a, b in pairwise(words))
    report = pipeline.recaler_moment(ids["moment"])                         # cette fois la transcription suffit
    assert calls == [33.0] and report["transcription"] == "connue" and report["apres"] == [start, end]

    def broken(wav, language=None):
        raise transcribe.TranscriptionUnavailable("passerelle en panne")
    monkeypatch.setattr(transcribe, "transcribe", broken)
    other = _seed(synth(60.0, TALK), email="s@example.com", transcript=narrow)
    report = pipeline.recaler_moment(other["moment"])                       # sans transcription : les creux seuls
    assert report["etat"] == "recalé" and report["transcription"].startswith("indisponible")
    assert abs(report["apres"][0] - 12.6) < 0.06


def test_recaler_leaves_what_the_streamer_decided(env, monkeypatch):
    from voilaclip import db, pipeline
    from voilaclip.models import Job
    _probe(monkeypatch)
    pcm = synth(60.0, TALK)
    # Début corrigé à la main (il diffère du début proposé) : respecté tel quel ; la fin, elle, se recale.
    ids = _seed(pcm, auto_start=16.0)
    report = pipeline.recaler_moment(ids["moment"])
    start, end, auto_start, auto_end, _ = _moment(ids)
    assert (start, auto_start, report["debut"]) == (14.0, 16.0, "manuel") and abs(end - 38.3) < 0.06 and auto_end == end
    cases = {"bornes corrigées à la main": {"auto_start": 16.0, "auto_end": 30.0},
             "moment posé à la main": {"origin": "manual"},
             "moment déjà validé ou refusé": {"status": "kept"},
             "short validé, programmé ou publié": {"short_status": "approved"},
             "vidéo d'origine supprimée": {"file_path": ""},
             "compilation": {"segments": [{"role": "mort", "start": 1.0, "end": 5.0, "peak": 3.6}]}}
    for n, (reason, values) in enumerate(cases.items()):
        ids = _seed(pcm, email=f"c{n}@example.com", **values)
        report = pipeline.recaler_moment(ids["moment"])
        assert (report["etat"], report["raison"]) == ("inchangé", reason), reason
        assert _moment(ids)[:2] == (14.0, 35.0)
    assert pipeline.recaler_moment("inconnu")["etat"] == "introuvable"
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "render").count() == 1     # seulement le premier cas


def test_recaler_a_live_moment_inside_its_clip(env, monkeypatch):
    from voilaclip import pipeline
    _probe(monkeypatch)
    ids = _seed(synth(60.0, TALK), start=1014.0, end=1035.0, peak=1025.0, clip_offset=1000.0, origin="live")
    report = pipeline.recaler_moment(ids["moment"])
    start, end, _, _, _ = _moment(ids)
    assert report["etat"] == "recalé" and abs(start - 1012.6) < 0.06 and abs(end - 1038.3) < 0.06


def test_admin_endpoint_queues_the_work_and_reports(client, monkeypatch):
    from voilaclip import config, db, worker
    from voilaclip.models import Job
    _probe(monkeypatch)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=TOKEN))
    ids = _seed(synth(60.0, TALK))
    url, auth = f"/api/admin/sources/{ids['source']}/recaler", {"Authorization": f"Bearer {TOKEN}"}
    assert client.post(url).status_code == 401 and client.get(url).status_code == 401
    assert client.post(url, headers={"Authorization": "Bearer faux"}).status_code == 403
    assert client.post("/api/admin/sources/inconnue/recaler", headers=auth).status_code == 404
    first = client.post(url, headers=auth).json()
    assert first["moments"] == 1 and first["etat"] == "queued" and first["suivi"] == url
    assert client.post(url, headers=auth).json()["tache"] == first["tache"]        # pas de doublon
    state = client.get(url, headers=auth).json()
    assert state["tache"] == "queued" and state["recalage"] is None
    with db.session() as s:
        assert [j.payload for j in s.query(Job).filter(Job.kind == "recaler")] == [{"source_id": ids["source"]}]
    assert worker.run_one("essai", ["recaler"]) and not worker.run_one("essai", ["recaler"])
    state = client.get(url, headers=auth).json()
    assert state["tache"] is None and state["recalage"]["moments"][0]["etat"] == "recalé"
    assert state["shorts"] == [{"id": ids["short"], "etat": "queued", "duree": 0.0, "erreur": ""}]
    assert abs(_moment(ids)[0] - 12.6) < 0.06


def test_short_audio_fades_at_both_ends():
    from voilaclip.media import render
    graph = render.filter_graph(render.choose_layout(1920, 1080, None), 1920, 1080, duration=20.0)
    assert "afade=t=in:d=0.050" in graph and "afade=t=out:st=19.850:d=0.150" in graph
    short = render.filter_graph(render.choose_layout(1920, 1080, None), 1920, 1080, duration=0.4)
    assert "afade=t=in:d=0.050" in short and "afade=t=out:st=0.300:d=0.100" in short


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_extracted_sound_keeps_the_time_of_the_file(tmp_path):
    """Un son qui commence une demi-seconde après l'image : le PCM extrait garde le temps du fichier
    (celui du montage), sinon une coupe choisie dans un silence tomberait une demi-seconde plus loin."""
    from voilaclip.media import audio, ffmpeg
    pcm = np.zeros(2 * SR, dtype=np.int16)
    pcm[SR:SR + 320] = (20000 * np.sin(2 * np.pi * 1000 * np.arange(320) / SR)).astype(np.int16)    # bip à 1,0 s
    wav = audio.write_wav(pcm, 0, 2.0, tmp_path / "son.wav")
    video = tmp_path / "decale.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=30:duration=3", "-itsoffset", "0.5", "-i", str(wav), "-map", "0:v",
                    "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(video)], check=True)
    out = np.fromfile(ffmpeg.extract_pcm(video, tmp_path / "son.pcm"), dtype=np.int16)
    assert abs(int(np.argmax(np.abs(out))) / SR - 1.5) < 0.03


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_analysis_proposes_moments_cut_in_a_silence(env, monkeypatch, tmp_path):
    """L'analyse entière sur une vraie vidéo : fenêtre transcrite élargie, puis bornes recalées."""
    from voilaclip import config, db, services, worker
    from voilaclip.media import audio, bornes, transcribe
    from voilaclip.models import Moment, Source
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, transcribe_backend="gateway", ocr_enabled=False, face_emotion=False, voice_emotion=False))
    talk = [(3.0, 9.0), (9.8, 16.0), (16.9, 24.0), (25.0, 31.0), (32.2, 38.0), (39.0, 44.0)]
    texts = ["Bon on commence la partie tranquille.", "Alors là regarde bien ce coffre dans le coin,",
             "je crois que c'est le bon moment pour y aller.", "Non non non c'est pas possible il m'a eu.",
             "Attends je recommence tout de suite", "et cette fois ça passe tranquille."]
    words = [w for text, (a, b) in zip(texts, talk) for w in said(text, a, b)]
    pcm = synth(48.0, talk)
    wav = audio.write_wav(pcm, 0, 48.0, tmp_path / "son.wav")
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=48", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(video)], check=True)
    window = {}
    real_write = audio.write_wav

    def write(samples, a, b, out, sr=SR):          # la fenêtre que l'analyse donne à transcrire
        window.update(a=max(0.0, a), b=b)
        return real_write(samples, a, b, out, sr)

    def fake(path, language=None):
        heard = [w for w in words if w["s"] >= window["a"] and w["e"] <= window["b"]]
        return transcribe.offset(heard, -window["a"])
    monkeypatch.setattr(audio, "write_wav", write)
    monkeypatch.setattr(transcribe, "transcribe", fake)
    with db.session() as s:
        acc = services.login_user(s, email="a@example.com", name="A").account_id
        source_id = services.create_local_source(s, acc, video).id
        for t in (13.0, 35.0):                      # deux marqueurs du streamer : deux moments à coup sûr
            services.add_marker(s, acc, source_id=source_id, t=t)
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    voice = bornes.voice_activity(pcm)
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.error == "" and src.analysis["transcription"] == "ok"
        moments = s.query(Moment).filter(Moment.source_id == source_id).all()
        assert len(moments) >= 2 and len(src.analysis["coupes"]) == len(moments)
        for m in moments:
            assert (m.auto_start, m.auto_end) == (m.start, m.end)
            for t in (m.start, m.end):
                assert t in (0.0, src.duration) or not voice.active[round(t / bornes.HOP)], (m.start, m.end, m.peak)
            assert not any(w["s"] + 0.03 < t < w["e"] - 0.03 for w in m.transcript for t in (m.start, m.end))
            inside = bornes.clip_words(m.transcript, m.start, m.end)
            assert inside and inside[0]["s"] >= m.start and inside[-1]["e"] <= m.end
            assert m.transcript[0]["s"] < m.start - 1 or m.start < 4          # la phrase d'avant a été transcrite


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_repair_then_render_with_real_ffmpeg(env, monkeypatch):
    """De bout en bout : la vidéo, le recalage sur son vrai son, puis le montage et ses sous-titres."""
    from voilaclip import db, pipeline, storage, worker
    from voilaclip.media import audio, ffmpeg, subtitles
    from voilaclip.models import Short, Source
    talk = [(4.0, 6.0), (6.8, 12.0), (16.0, 22.0)]
    words = (said("C'était juste avant.", 4.0, 6.0) + said("Attends je regarde ce truc là bas maintenant", 6.8, 12.0)
             + said("et voilà c'est fini.", 16.0, 22.0))
    pcm = synth(30.0, talk)
    ids = _seed(pcm, start=8.0, end=20.0, peak=13.0, transcript=words, labels=["laugh"])   # deux bornes dans un mot
    with db.session() as s:     # la vraie source : une mire et le son de synthèse ; pas de PCM déjà extrait
        src = s.get(Source, ids["source"])
        src.duration, src.width, src.height = 30.0, 640, 360
    folder = storage.source_dir(ids["account"], ids["source"])
    (folder / "w" / "analyse" / "audio.pcm").unlink()
    wav = audio.write_wav(pcm, 0, 30.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=30", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(folder / "source.mp4")],
                   check=True)
    seen = {}
    real = subtitles.build_ass

    def spy(words, clip_start, clip_end, **kwargs):
        seen["ass"] = real(words, clip_start, clip_end, **kwargs)
        return seen["ass"]
    monkeypatch.setattr(subtitles, "build_ass", spy)
    report = pipeline.recaler_moment(ids["moment"])
    start, end = report["apres"]
    assert abs(start - 6.6) < 0.08 and abs(end - 22.3) < 0.08 and report["transcription"] == "connue"
    assert worker.run_one("essai", ["render"])
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        # Le short s'ouvre sur sa première image (0,6 s), puis vient le clip, de ses bornes exactes.
        intro = sh.variants["intro"]["seconds"]
        assert (sh.status, sh.error, sh.title) == ("ready", "", "Mon titre") and intro == 0.6
        assert abs(sh.duration - intro - (end - start)) < 0.2
        video = storage.abs_path(sh.video_path)
    lines = [line for line in seen["ass"].splitlines() if line.startswith("Dialogue: 1")]
    assert "ATTENDS" in lines[0] and 0.15 <= float(lines[0].split(",")[1].split(":")[-1]) <= 0.30
    assert "AVANT." not in seen["ass"] and "FINI." in lines[-1]
    out = np.fromfile(ffmpeg.extract_pcm(video, folder / "short.pcm"), dtype=np.int16).astype(np.float64)

    def rms(a: float, b: float) -> float:
        return float(np.sqrt(np.mean(out[int(a * SR):int(b * SR)] ** 2)))
    total = len(out) / SR
    assert rms(0.0, 0.12) < 0.2 * rms(0.4, 1.4)          # le short commence dans le silence, sans clic
    assert rms(total - 0.2, total) < 0.2 * rms(total - 3.0, total - 1.0)     # et finit après le dernier mot
