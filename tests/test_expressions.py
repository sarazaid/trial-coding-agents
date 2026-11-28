import numpy as np

from voilaclip import copywriter
from voilaclip.media import expressions, montage


def test_lexique_reads_emotion_and_intensity():
    rage = expressions.lexique("Putain c'est pas possible !!! nooooon")
    assert rage["emotion"] == "rage" and rage["intensite"] > 0.5
    drole = expressions.lexique("mdr ptdr KEKW")
    assert drole["emotion"] == "drole"
    assert expressions.lexique("on continue la partie tranquillement")["emotion"] == "neutre"


def test_sens_score_prefers_model_verdict():
    model = {"source": "modele", "interet": 1.0, "intensite": 1.0, "drole": 0.0}
    assert expressions.sens_score(model) == 0.8
    assert expressions.sens_score({"source": "lexique", "intensite": 0.5}) == 0.3


def test_juge_falls_back_to_lexicon_without_gateway(env):
    verdict = expressions.juge("Fortnite", "mdr j'en peux plus", ["KEKW"], [np.zeros((36, 64, 3), np.uint8)])
    assert verdict["source"] == "lexique" and verdict["emotion"] == "drole"


def test_voice_window_is_empty_on_silence(env):
    assert expressions.voice_window(np.zeros(16000 * 5, dtype=np.int16), 0, 5) in ({}, {"intensite": 0.0,
                                                                                         "emotion": "calme", "t": 0})


def test_find_compilations_deaths_then_win():
    events = [{"t": t, "kind": "death", "conf": 1.0} for t in (100, 108, 200, 300, 420)]
    events.append({"t": 500, "kind": "victory", "conf": 1.0})
    comps = montage.find_compilations(events, 1000)
    assert len(comps) == 1
    seg = comps[0]["segments"]
    # 100 et 108 sont deux lectures du même écran : une seule mort.
    assert [s["role"] for s in seg] == ["mort"] * 4 + ["reussite"]
    plan = montage.plan_compilation(seg)
    assert [p.role for p in plan] == ["mort"] * 4 + ["carton", "reussite"]
    assert plan[0].text == "MORT N°1" and plan[0].speed > 1 and plan[0].sfx[0][0] == "boom"


def test_rage_compilation_without_win():
    events = [{"t": 60 * i, "kind": "death", "conf": 1.0} for i in range(1, 7)]
    comps = montage.find_compilations(events, 2000)
    assert comps and "rage" in comps[0]["labels"]
    assert montage.plan_compilation(comps[0]["segments"])[-1].text == "Toujours pas…"


def test_overlay_and_card_ass():
    ass = montage.overlay_ass("Mort n°2", 3.0, top=False, hook="Encore une")
    assert "MORT N°2" in ass and "ENCORE UNE" in ass and "Style: Hook" in ass
    assert "Quelques instants plus tard" in montage.card_ass("Quelques instants plus tard…", 1.8)


def test_sfx_are_generated_locally(env):
    from voilaclip.media import sfx
    import wave
    for name in sfx.SOUNDS:
        with wave.open(str(sfx.path(name))) as w:
            assert w.getframerate() == 48000 and w.getnchannels() == 2 and w.getnframes() > 1000


def test_emotion_labels_pick_templates():
    out = copywriter.fallback("generic", ["drole"], seed="x")
    assert out["hooks"][0] in ("J'EN PEUX PLUS", "FOU RIRE", "MORT DE RIRE")
