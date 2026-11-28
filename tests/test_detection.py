import numpy as np

from voilaclip.media import audio, chat, games, scoring, subtitles, transcribe


def test_ocr_match_tolerates_misreads_and_glued_words():
    fortnite = games.get("fortnite")
    kinds = {k for k, _, _ in games.match(fortnite, "EUMINE PAR SUKO")}
    assert "death" in kinds
    kinds = {k for k, _, _ in games.match(fortnite, "VICTOIREROYALE")}
    assert "victory" in kinds
    # Mot court seulement en entier : « KO » ne doit pas sortir de « KOALA ».
    assert games.match(games.get("generic"), "KOALA") == []
    # « MORT » ne doit pas sortir de « MORTIER ».
    assert all(k != "death" for k, _, _ in games.match(games.get("gta"), "MORTIER"))


def test_game_from_twitch_name():
    assert games.game_for_twitch("VALORANT") == "valorant"
    assert games.game_for_twitch("Grand Theft Auto V") == "gta"
    assert games.game_for_twitch("Minecraft") == "generic"


def test_chat_weights_and_offset():
    assert chat.message_weight("KEKW KEKW") >= 2
    assert chat.message_weight("clip it !!") >= 2
    assert chat.message_weight("salut tout le monde") == 0
    assert chat.message_weight("AHAHAHAH") > 0
    msgs = [(t, "salut") for t in range(0, 300, 7)] + [(206 + i * 0.2, "KEKW") for i in range(40)]
    sig = chat.signal(msgs, 300, offset=6)
    peak = int(np.argmax(sig["react"]))
    assert 198 <= peak <= 210  # avancé du décalage de 6 s


def test_chat_import_formats():
    twitchdl = b'{"comments": [{"content_offset_seconds": 12.5, "commenter": {"name": "bob"}, "message": {"body": "GG"}}]}'
    assert chat.parse_import(twitchdl) == [(12.5, "bob", "GG")]
    simple = b'[{"t": 3, "author": "a", "text": "KEKW"}]'
    assert chat.parse_import(simple) == [(3.0, "a", "KEKW")]
    csv = "01:02;alice;mdr\n5;bob;gg\nligne cassée".encode()
    assert chat.parse_import(csv) == [(62.0, "alice", "mdr"), (5.0, "bob", "gg")]


def test_robust_z_ignores_constant_loudness():
    base = np.full(600, -20.0)
    base[300] = -5
    z = audio.robust_z(base)
    assert z[300] > 5 and abs(z[100]) < 1


def test_pick_spreads_moments_and_respects_bounds():
    seconds = 600
    score = np.zeros(seconds)
    for p in (100, 110, 400):
        score[p] = 1.0
    curves = {"loud": score.copy()}
    cands = scoring.pick(score, curves, duration=600, db_10hz=np.full(6000, -30.0), count=5,
                         margins=scoring.DEFAULT_MARGINS, min_gap=45)
    peaks = [c.peak for c in cands]
    assert 400 in peaks and len([p for p in peaks if 90 <= p <= 120]) == 1
    for c in cands:
        assert 15 <= c.end - c.start <= 60 and c.start <= c.peak <= c.end


def test_events_rank_first_in_labels():
    seconds = 200
    score = np.zeros(seconds)
    score[100] = 2
    curves = {"loud": np.ones(seconds), "death": np.zeros(seconds)}
    curves["death"][100] = 1
    c = scoring.make_window(100, score, curves, duration=200, db_10hz=np.zeros(2000), margins=scoring.DEFAULT_MARGINS,
                            events=[{"t": 100, "kind": "death"}])
    assert c.labels[0] == "death"


def test_learning_moves_weights_both_ways():
    signals = {"laugh": 1.0, "loud": 0.5}
    w0 = scoring.weights_for({})
    kept = scoring.learn({}, signals, kept=True)
    assert kept["signals"]["laugh"] > w0["laugh"]
    refused = scoring.learn({}, signals, kept=False)
    assert refused["signals"]["laugh"] < w0["laugh"]
    assert refused["signals"]["chat"] == w0["chat"]  # signal absent : inchangé
    m = scoring.learn_margins({}, (80.0, 106.0, 100.0), (90.0, 106.0))
    assert m["margins"]["pre"] < scoring.DEFAULT_MARGINS["pre"]


def test_keyword_score():
    assert scoring.keyword_score("Non non non, c'est pas possible !") > 0.5
    assert scoring.keyword_score("on va faire une partie tranquille") == 0


def test_transcription_payload_and_spread():
    words = transcribe.words_from_response({"words": [{"word": " Salut", "start": 0.1, "end": 0.4}]})
    assert words == [{"w": "Salut", "s": 0.1, "e": 0.4}]
    spread = transcribe.words_from_response({"segments": [{"text": "un deux trois", "start": 1, "end": 4}]})
    assert [w["w"] for w in spread] == ["un", "deux", "trois"] and spread[-1]["e"] <= 4.0001


def test_ass_subtitles_highlight_each_word():
    words = transcribe.spread_words("non non non c'est pas possible", 10, 13)
    ass = subtitles.build_ass(words, 8, 20, hook="Il ne fallait pas")
    assert "Style: Sub" in ass and "IL NE FALLAIT PAS" in ass
    dialogues = [l for l in ass.splitlines() if l.startswith("Dialogue: 1")]
    assert len(dialogues) == len(words)
    assert all("\\pos(" in d for d in dialogues)
    # Accolades du texte neutralisées (pas d'injection de balises ASS).
    ass2 = subtitles.build_ass([{"w": "{\\b1}x", "s": 0, "e": 1}], 0, 2)
    assert "{\\b1}" not in ass2


def test_clean_words_drops_noise_tokens():
    words = [{"w": "Non,", "s": 0, "e": 1}, {"w": "...", "s": 5, "e": 8}, {"w": "fin", "s": 12, "e": 19}]
    out = transcribe.clean_words(words, 13.0)
    assert [w["w"] for w in out] == ["Non,", "fin"] and out[-1]["e"] == 13.0


def test_gateway_transcription_request_shape(env, monkeypatch, tmp_path):
    import dataclasses
    import wave
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, transcribe_backend="gateway",
                                                                llm_base_url="https://gw.example/v1", llm_api_key="k"))
    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)
    import httpx

    def handler(request):
        body = request.read()
        assert b'name="timestamp_granularities[]"' in body and b"word" in body and b'name="file"' in body
        return httpx.Response(200, json={"words": [{"word": "salut", "start": 0.1, "end": 0.4}]})
    real_post = httpx.post
    monkeypatch.setattr(transcribe.httpx, "post", lambda *a, **k: httpx.Client(transport=httpx.MockTransport(handler)).post(*a, **k))
    assert transcribe.transcribe(wav) == [{"w": "salut", "s": 0.1, "e": 0.4}]
    assert real_post
