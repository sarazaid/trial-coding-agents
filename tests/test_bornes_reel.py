"""Les moments réels de la recette (son et mots de production) : absents du dépôt, donc sautés partout
où le dossier manque. Le détail lisible : `python -m scripts.essai_bornes`."""
import pytest

from scripts import essai_bornes
from voilaclip.media import bornes

pytestmark = pytest.mark.skipif(not (essai_bornes.DOSSIER / "prod-dump.json").exists(),
                                reason="données réelles absentes (machine de développement seulement)")


def test_real_moments_start_and_end_in_a_silence_of_the_voice():
    moments = essai_bornes.charger(essai_bornes.DOSSIER)
    assert len(moments) >= 4
    for m in moments:
        result = essai_bornes.recaler(m)
        fit, voice, words = result["fit"], result["voice"], result["words"]
        for t, why in ((fit.start, fit.debut), (fit.end, fit.fin)):
            if why != "bord":       # la voix est au moins 20 dB sous son niveau habituel à la coupe
                assert voice.level_at(t) <= -20, (m["id"][:8], t, why, voice.level_at(t))
        assert not any(w["s"] + 0.03 < t < w["e"] - 0.03 for w in words for t in (fit.start, fit.end)), m["id"][:8]
        inside = bornes.clip_words(words, fit.start, fit.end)
        assert inside and inside[0]["s"] >= fit.start and inside[-1]["e"] <= fit.end
        assert fit.start <= m["peak"] - 2 and fit.end >= min(m["peak"] + 2, m["duree_source"])
        assert abs(fit.start - m["start"]) <= bornes.START_BACK and abs(fit.end - m["end"]) <= bornes.END_FORWARD


def test_the_reported_short_no_longer_starts_inside_a_word():
    moments = {m["id"][:8]: m for m in essai_bornes.charger(essai_bornes.DOSSIER)}
    if "aaa6397e" not in moments:
        pytest.skip("moment signalé absent du dossier")
    m = moments["aaa6397e"]
    result = essai_bornes.recaler(m)
    voice = result["voice"]
    # Avant : 3111,9 s, en pleine voix (le mot « puriste »). Après : dans le silence qui le précède.
    assert voice.active[round((m["start"] - voice.t0) / bornes.HOP)]
    assert 3111.0 < result["fit"].start < 3111.75
    assert not voice.active[round((result["fit"].start - voice.t0) / bornes.HOP)]
