"""Bornes des shorts : voix simulée (bruit modulé), silences, jeu en fond, mots synthétiques."""
from itertools import pairwise

import numpy as np

from voilaclip.media import audio, bornes, subtitles, transcribe

SR = 16000
NBSP = "\N{NO-BREAK SPACE}"


def _band_noise(rng, n: int, lo: float, hi: float) -> np.ndarray:
    spec = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spec[(freqs < lo) | (freqs > hi)] = 0
    x = np.fft.irfft(spec, n)
    return x / (np.abs(x).max() + 1e-9)


def synth(duration: float, speech, *, hiss=(), game: float = 0.0, steady: float = 0.0, cover=(),
          seed: int = 0) -> np.ndarray:
    """« Parole » : bruit de 300 à 3000 Hz modulé à 5 Hz (les syllabes) sur les plages `speech` ;
    `hiss` : sifflantes (4 à 7 kHz) ; `game` : fond de jeu grave et fort, plus une nappe faible dans la
    bande de la voix ; `steady` : son continu dans la bande de la voix (aucun silence nulle part) ;
    `cover` : son du jeu dans la bande de la voix sur des plages (il couvre un silence)."""
    rng = np.random.default_rng(seed)
    n = int(duration * SR)
    t = np.arange(n) / SR
    x = 0.002 * rng.standard_normal(n)
    env = np.zeros(n)
    for a, b in speech:
        i, j = int(a * SR), int(b * SR)
        ramp = min(int(0.02 * SR), (j - i) // 2)
        env[i:j] = 1.0
        env[i:i + ramp] = np.linspace(0, 1, ramp)
        env[j - ramp:j] = np.linspace(1, 0, ramp)
    x += 0.3 * _band_noise(rng, n, 300, 3000) * (0.65 + 0.35 * np.sin(2 * np.pi * 5 * t)) * env
    x += 0.02 * _band_noise(rng, n, 3600, 7000) * env        # une voix porte aussi un peu d'aigu
    for a, b in hiss:
        i, j = int(a * SR), int(b * SR)
        x[i:j] += 0.08 * _band_noise(rng, j - i, 4000, 7000)
    if game:
        x += game * _band_noise(rng, n, 40, 200) + 0.1 * game * _band_noise(rng, n, 300, 3000)
    if steady:
        x += steady * _band_noise(rng, n, 300, 3000)
    for a, b in cover:
        i, j = int(a * SR), int(b * SR)
        x[i:j] += 0.04 * _band_noise(rng, j - i, 300, 3000)
    return (np.clip(x, -1, 1) * 32767).astype(np.int16)


def said(text: str, a: float, b: float) -> list[dict]:
    """Mots d'une phrase répartis sur [a, b], comme une transcription les rendrait."""
    return transcribe.mark_sentences(transcribe.spread_words(text, a, b))


def silent(pcm: np.ndarray, t: float) -> bool:
    voice = bornes.voice_activity(pcm)
    return not voice.active[round(t / bornes.HOP)]


def word_at(words: list[dict], t: float) -> dict:
    return next(w for w in words if w["s"] <= t < w["e"])


# ---------------------------------------------------------------- la voix

def test_voice_islands_follow_speech_not_the_game():
    speech = [(1.0, 2.5), (3.2, 5.0), (5.3, 6.0)]
    voice = bornes.voice_activity(synth(8.0, speech, game=0.3))
    assert len(voice.islands) == 3
    for (a, b), (x, y) in zip(voice.islands, speech):
        assert abs(a - x) < 0.05 and abs(b - y) < 0.05
    assert [round(p.length, 1) for p in voice.pauses() if not (p.open_left or p.open_right)] == [0.7, 0.3]


def test_a_sibilant_or_a_short_dip_does_not_split_a_word():
    # « pu-ri-s-te » : 200 ms sans voyelle, mais le « s » s'entend plus haut ; puis un creux de 100 ms.
    pcm = synth(4.0, [(1.0, 1.4), (1.6, 2.0), (2.1, 2.6)], hiss=[(1.38, 1.62)])
    assert [(round(a, 1), round(b, 1)) for a, b in bornes.voice_activity(pcm).islands] == [(1.0, 2.6)]
    # Sans le « s », 200 ms de silence séparent bien deux prises de voix.
    assert len(bornes.voice_activity(synth(4.0, [(1.0, 1.4), (1.6, 2.6)])).islands) == 2


def test_no_contrast_means_no_silence_and_shifted_origin():
    # Son continu sans aucun contraste : on ne sait pas, donc aucun creux où couper à l'aveugle.
    voice = bornes.voice_activity(synth(6.0, [], steady=0.2))
    assert voice.islands == [(0.0, 6.0)] and voice.pauses() == []
    assert bornes.voice_activity(np.zeros(0, dtype=np.int16)).pauses() == []
    # Longue parole continue (8 s sans un silence) : pas de faux creux au milieu des phrases.
    assert len(bornes.voice_activity(synth(30.0, [(4.0, 26.0)])).islands) == 1
    voice = bornes.voice_activity(synth(4.0, [(1.0, 2.0)]), origin=100.0)
    assert abs(voice.islands[0][0] - 101.0) < 0.05 and voice.level_at(100.5) < -20 and voice.level_at(5.0) is None


# ---------------------------------------------------------------- les mots sur la voix

def test_words_are_put_back_on_the_voice():
    voice = bornes.Voice(0.0, np.zeros(1000), np.zeros(1000, dtype=bool), [(1.0, 2.0), (3.0, 4.0)])
    words = [{"w": "Je", "s": 0.4, "e": 1.1},        # étiré sur le silence d'avant
             {"w": "vais", "s": 1.1, "e": 1.12},
             {"w": "bien,", "s": 1.12, "e": 2.3},    # étiré sur le silence d'après
             {"w": "hein.", "s": 2.3, "e": 2.45},    # posé en plein silence : dit avec ce qui précède
             {"w": "Et", "s": 2.8, "e": 2.98, "p": 1},   # touche la reprise : dit avec ce qui suit
             {"w": "ah", "s": 3.5, "e": 3.5},        # durée nulle
             {"w": "Merci", "s": 7.0, "e": 7.3},     # en plein silence, loin de toute voix : inventé, écarté
             {"w": "ailleurs", "s": 12.0, "e": 12.4}]    # hors du passage écouté : on n'en sait rien, gardé
    out = bornes.snap_words(words, voice)
    assert [w["w"] for w in out] == ["Je", "vais", "bien,", "hein.", "Et", "ah", "ailleurs"] and out[4]["p"] == 1
    homes = [next((k for k, (a, b) in enumerate(voice.islands) if a - 1e-6 <= w["s"] and w["e"] <= b + 1e-6), None)
             for w in out]
    assert homes == [0, 0, 0, 0, 1, 1, None]
    assert (out[-1]["s"], out[-1]["e"]) == (12.0, 12.4)
    for prev, w in pairwise(out):
        assert prev["e"] <= w["s"] + 1e-9                       # dans l'ordre, sans recouvrement
    assert all(w["e"] - w["s"] >= 0.02 for w in out)            # aucun mot éclair
    assert out[0]["s"] == 1.0 and out[3]["e"] == 2.0            # le premier mot commence avec la voix
    assert bornes.snap_words(words, bornes.Voice(0.0, np.zeros(10), np.zeros(10, dtype=bool))) == words


def test_clip_words_never_show_half_a_word():
    words = [{"w": "avant", "s": 9.0, "e": 9.9}, {"w": "coupé", "s": 9.8, "e": 10.4}, {"w": "premier", "s": 10.4, "e": 10.6},
             {"w": "nul", "s": 12.0, "e": 12.0}, {"w": "dernier", "s": 19.5, "e": 19.95}, {"w": "moitié", "s": 19.95, "e": 20.6}]
    inside = bornes.clip_words(words, 10.0, 20.0)
    assert [w["w"] for w in inside] == ["coupé", "premier", "nul", "dernier"]   # « coupé » : entendu aux 2/3
    assert all(10.0 <= w["s"] <= w["e"] <= 20.0 for w in inside)
    ass = subtitles.build_ass(words, 10.0, 20.0)
    shown = [line for line in ass.splitlines() if line.startswith("Dialogue: 1")]
    assert "AVANT" not in ass and "MOITIÉ" not in ass and shown[0].split(",")[1] == "0:00:00.00"
    # Le premier sous-titre est le premier mot entendu, au moment où il est dit (ici 0,40 s après la coupe).
    first = subtitles.build_ass(words[2:], 10.0, 20.0)
    assert next(line for line in first.splitlines() if line.startswith("Dialogue: 1")).split(",")[1] == "0:00:00.40"


# ---------------------------------------------------------------- les bornes

TALK = [(10.0, 12.0), (12.8, 18.0), (30.0, 38.0)]
WORDS = (said("C'était juste avant.", 10.0, 12.0) + said("Attends je regarde ce truc là bas maintenant", 12.8, 18.0)
         + said("et voilà c'est fini.", 30.0, 38.0))


def test_start_inside_a_word_goes_back_to_the_start_of_the_sentence():
    pcm = synth(60.0, TALK)
    assert not silent(pcm, 14.0)                                     # la borne visée est dans un mot
    fit, words = bornes.recaler_audio(pcm, 14.0, 40.0, 25.0, WORDS, duration=60.0)
    assert abs(fit.start - 12.6) < 0.06 and fit.debut == "phrase"    # 0,20 s avant « Attends »
    assert fit.end == 40.0 and fit.fin == "phrase"                   # déjà dans un silence : la fin y reste
    assert silent(pcm, fit.start) and fit.start_level < -15
    inside = bornes.clip_words(words, fit.start, fit.end)
    assert fit.first_word == inside[0]["w"] == "Attends" and fit.last_word == "fini."
    assert 0.15 <= inside[0]["s"] - fit.start <= 0.26                # petite marge avant le premier mot
    again, _ = bornes.recaler_audio(pcm, fit.start, fit.end, 25.0, words, duration=60.0)
    assert (again.start, again.end) == (fit.start, fit.end)          # recaler deux fois ne bouge plus rien


def test_start_goes_forward_when_the_sentence_began_too_long_ago():
    talk = [(5.0, 14.2), (15.0, 20.0), (30.0, 38.0)]
    words = (said("alors là on continue encore et encore sans jamais s'arrêter du tout voilà.", 5.0, 14.2)
             + said("Regarde bien ce qui arrive", 15.0, 20.0) + said("et voilà c'est fini.", 30.0, 38.0))
    fit, words = bornes.recaler_audio(synth(60.0, talk), 13.0, 40.0, 25.0, words, duration=60.0)
    assert abs(fit.start - 14.8) < 0.06 and fit.first_word == "Regarde"     # 8 s en arrière : trop loin


def test_without_any_pause_the_cut_goes_to_a_word_boundary():
    talk = [(5.0, 25.0), (30.0, 38.0)]
    words = said(" ".join(["mot"] * 50), 5.0, 25.0)
    target = word_at(words, 13.07)
    pcm = synth(60.0, talk)
    fit, _ = bornes.recaler_audio(pcm, 13.07, 40.0, 30.0, words, duration=60.0)
    assert fit.debut == "mot" and abs(fit.start - target["s"]) <= 0.16
    # Fin dans une phrase très longue : on laisse finir le mot, sans dépasser la tolérance.
    fit, _ = bornes.recaler_audio(pcm, 2.0, 18.03, 10.0, words, duration=60.0)
    assert fit.fin == "mot" and abs(fit.end - word_at(words, 18.03)["e"]) <= 0.16 and fit.start == 2.0


def test_sound_everywhere_trusts_the_words_only():
    words = said(" ".join(["mot"] * 100), 0.0, 60.0)
    pcm = synth(60.0, [], steady=0.2)                                # aucun silence nulle part
    fit, _ = bornes.recaler_audio(pcm, 13.07, 40.03, 25.0, words, duration=60.0)
    assert fit.debut == "mot" and abs(fit.start - word_at(words, 13.07)["s"]) <= 0.16
    assert fit.fin == "mot" and abs(fit.end - word_at(words, 40.03)["e"]) <= 0.16
    # Sans mots non plus : rien à quoi se fier, les bornes restent.
    fit, _ = bornes.recaler_audio(pcm, 13.07, 40.03, 25.0, [], duration=60.0)
    assert (fit.start, fit.end) == (13.07, 40.03)


def test_start_and_end_of_the_video_are_kept():
    talk = [(0.0, 6.0), (20.0, 30.0)]
    words = said("on commence tout de suite sans attendre", 0.0, 6.0) + said("et on finit en parlant encore", 20.0, 30.0)
    pcm = synth(30.0, talk)
    fit, _ = bornes.recaler_audio(pcm, 0.0, 30.0, 15.0, words, duration=30.0)
    assert (fit.start, fit.end, fit.debut, fit.fin) == (0.0, 30.0, "bord", "bord")
    fit, _ = bornes.recaler_audio(pcm, 0.8, 28.9, 15.0, words, duration=30.0)
    assert 0.0 <= fit.start <= 1.4 and fit.debut == "mot" and 28.0 <= fit.end <= 30.0


def test_a_moment_without_words_uses_the_dips_alone():
    pcm = synth(60.0, TALK)
    fit, words = bornes.recaler_audio(pcm, 14.0, 35.0, 25.0, [], duration=60.0)
    assert words == [] and abs(fit.start - 12.6) < 0.06 and fit.debut == "parole" and silent(pcm, fit.start)
    assert abs(fit.end - 38.3) < 0.06 and fit.fin == "parole" and silent(pcm, fit.end)
    # Trop loin pour finir le passage (plus de 4 s) : on se rabat sur le point le plus calme tout près.
    fit, _ = bornes.recaler_audio(pcm, 14.0, 33.0, 25.0, [], duration=60.0)
    assert fit.fin in ("énergie", "inchangé") and abs(fit.end - 33.0) <= 0.5


def test_end_lets_the_sentence_finish():
    talk = [(8.0, 20.0), (30.0, 36.5), (37.5, 45.0)]
    words = (said("on avance tranquille dans le niveau sans se presser.", 8.0, 20.0)
             + said(f"Mais on sait très bien que je vais crever dans tous les cas{NBSP}!", 30.0, 36.5)
             + said("On le sait très bien", 37.5, 45.0))
    pcm = synth(60.0, talk)
    assert not silent(pcm, 34.0)
    fit, words = bornes.recaler_audio(pcm, 7.0, 34.0, 28.0, words, duration=60.0)
    assert fit.start == 7.0                                          # déjà dans un silence
    assert abs(fit.end - 36.8) < 0.06 and fit.fin == "phrase" and silent(pcm, fit.end)
    assert fit.last_word == f"cas{NBSP}!"
    last = bornes.clip_words(words, fit.start, fit.end)[-1]
    assert 0.2 <= fit.end - last["e"] <= 0.36                        # petite marge après le dernier mot


def test_the_peak_and_what_follows_come_first():
    talk = [(8.0, 20.0), (26.0, 32.5), (32.9, 39.5)]
    words = (said("on avance tranquille dans le niveau,", 8.0, 20.0) + said("et là regarde bien ce qui se passe,", 26.0, 32.5)
             + said("non non non c'est pas possible il m'a eu", 32.9, 39.5))
    pcm = synth(60.0, talk)
    fit, _ = bornes.recaler_audio(pcm, 7.0, 34.0, 33.0, words, duration=60.0)
    # Le creux de 32,5 s est à portée, mais il couperait la réaction : la fin ne recule pas avant le pic.
    assert fit.end >= 34.0 - 1e-6 and fit.fin == "mot"
    # Avec un pic plus tôt, ce même creux est une bonne fin.
    fit, _ = bornes.recaler_audio(pcm, 7.0, 34.0, 29.0, words, duration=60.0)
    assert abs(fit.end - 32.7) < 0.06 and fit.fin == "creux" and silent(pcm, fit.end)


def test_min_and_max_length_are_kept():
    talk = [(12.0, 30.0), (60.0, 72.0), (76.0, 80.0)]
    words = said(" ".join(["mot"] * 40), 12.0, 30.0) + said(" ".join(["mot"] * 30), 60.0, 72.0)   # 0,4 s par mot
    fit, _ = bornes.recaler_audio(synth(100.0, talk), 9.8, 69.8, 40.0, words, duration=100.0)
    # Déjà 60 s : finir le passage (72,3 s) ou même le mot (70,0 s) dépasserait ; on revient au début du mot.
    assert fit.start == 9.8 and fit.end - fit.start <= 60.0 + 1e-6
    assert fit.fin == "mot" and abs(fit.end - 69.6) <= 0.16
    # Minimum : avancer le début jusqu'à la phrase suivante ferait un short de moins de 15 s.
    talk = [(10.0, 24.0), (24.6, 30.0), (40.0, 50.0)]
    words = said(" ".join(["mot"] * 30) + " fin.", 10.0, 24.0) + said("Et puis voilà la suite", 24.6, 30.0)
    pcm = synth(60.0, talk)
    fit, _ = bornes.recaler_audio(pcm, 22.0, 37.0, 30.0, words, duration=60.0)
    assert fit.end == 37.0 and fit.end - fit.start >= 15.0 - 1e-6 and fit.start < 24.0
    # Avec une fin plus tardive, le même début va bien à la phrase suivante.
    fit, _ = bornes.recaler_audio(pcm, 22.0, 39.5, 30.0, words, duration=60.0)
    assert abs(fit.start - 24.4) < 0.06 and fit.first_word == "Et"


def test_bounds_set_by_the_streamer_are_kept():
    pcm = synth(60.0, TALK)
    fit, _ = bornes.recaler_audio(pcm, 14.0, 35.0, 25.0, WORDS, duration=60.0, keep_start=True)
    assert fit.start == 14.0 and fit.debut == "manuel" and abs(fit.end - 38.3) < 0.06
    fit, _ = bornes.recaler_audio(pcm, 14.0, 35.0, 25.0, WORDS, duration=60.0, keep_end=True)
    assert fit.end == 35.0 and fit.fin == "manuel" and abs(fit.start - 12.6) < 0.06


def test_a_game_sound_between_two_sentences_does_not_hide_the_silence_of_the_voice():
    talk = [(10.0, 12.0), (12.4, 12.6), (13.0, 16.0), (30.0, 38.0)]   # 12,4–12,6 : un bruit du jeu, sans mot
    words = (said("on peut encore faire un coup,", 10.0, 12.0) + said("vous vous rendez compte on n'a rien", 13.0, 16.0)
             + said("et voilà c'est fini.", 30.0, 38.0))
    pcm = synth(60.0, talk)
    fit, words = bornes.recaler_audio(pcm, 13.5, 40.0, 25.0, words, duration=60.0)
    # La parole s'est tue une seconde : c'est une prise de parole, et on coupe dans le vrai creux.
    assert fit.debut == "parole" and abs(fit.start - 12.8) < 0.06 and silent(pcm, fit.start)
    assert fit.first_word == "vous"


def test_a_sentence_end_covered_by_the_game_is_still_a_place_to_cut():
    # Entre les deux phrases, le jeu fait du bruit dans la bande de la voix : pas de silence franc,
    # mais la transcription dit qu'une phrase finit là, et le son y est 12 dB plus bas que la voix.
    talk = [(8.0, 20.0), (30.0, 33.0), (33.8, 37.0), (45.0, 50.0)]
    words = (said("on avance tranquille dans le niveau", 8.0, 20.0) + said(f"je vais crever dans tous les cas{NBSP}!", 30.0, 33.0)
             + said("On le sait très bien", 33.8, 37.0))
    pcm = synth(60.0, talk, cover=[(32.9, 33.9)])
    assert [(round(a), round(b)) for a, b in bornes.voice_activity(pcm).islands][1] == (30, 37)   # une seule île
    fit, words = bornes.recaler_audio(pcm, 7.0, 32.0, 28.0, words, duration=60.0)
    assert fit.fin == "phrase" and 33.0 <= fit.end <= 33.62 and fit.last_word == f"cas{NBSP}!" and fit.end_level <= -12
    fit, _ = bornes.recaler_audio(pcm, 34.5, 52.0, 40.0, words, duration=60.0)
    assert fit.debut == "phrase" and 33.3 <= fit.start <= 33.8 and fit.first_word == "On"


def test_window_and_coverage():
    assert bornes.window(3.0, 20.0, 22.0) == (0.0, 22.0) and bornes.window(100.0, 130.0, 3600.0) == (94.0, 136.0)
    # La transcription connue suffit si elle explique toute la voix du passage écouté.
    voice = bornes.listen(synth(60.0, TALK), 6.0, 44.0)
    assert bornes.covers(WORDS, voice) and not bornes.covers([], voice)
    assert not bornes.covers([w for w in WORDS if w["s"] >= 30.0], voice)       # le début n'a pas été transcrit
    assert not bornes.covers([w for w in WORDS if w["s"] < 20.0], voice)        # la fin non plus
    assert bornes.covers([], bornes.Voice(0.0, np.zeros(100), np.zeros(100, dtype=bool)))   # aucune voix : rien à lire
    shifted = bornes.listen(synth(60.0, TALK), 106.0, 144.0, pcm_origin=100.0)  # PCM qui commence à 100 s
    assert [(round(a), round(b)) for a, b in shifted.islands] == [(110, 112), (113, 118), (130, 138)]


# ---------------------------------------------------------------- transcription, enveloppe

def test_word_timestamps_are_stitched_on_the_punctuated_text():
    # Forme réelle de la passerelle : mots coupés aux apostrophes, sans ponctuation, « mots » vides.
    payload = {"text": "Après j'avoue qu'on a cherché. OUI ! Je vais débloquer l'utérus, yes... C'est parti",
               "words": [{"word": "Après", "start": 2.54, "end": 3.14}, {"word": "j", "start": 3.14, "end": 3.36},
                         {"word": "avoue", "start": 3.36, "end": 3.36}, {"word": "qu", "start": 3.36, "end": 3.54},
                         {"word": "on", "start": 3.54, "end": 3.54}, {"word": "a", "start": 3.54, "end": 3.9},
                         {"word": "cherché", "start": 3.9, "end": 4.44}, {"word": "OUI", "start": 5.0, "end": 5.5},
                         {"word": "", "start": 5.5, "end": 6.2}, {"word": "Je", "start": 11.46, "end": 12.06},
                         {"word": "vais", "start": 12.06, "end": 12.08}, {"word": "débloquer", "start": 12.08, "end": 12.64},
                         {"word": "l", "start": 12.64, "end": 13.04}, {"word": "utérus", "start": 13.04, "end": 13.4},
                         {"word": "yes", "start": 13.48, "end": 14.58}, {"word": "C", "start": 15.0, "end": 15.1},
                         {"word": "est", "start": 15.1, "end": 15.1}, {"word": "parti", "start": 15.1, "end": 15.6}]}
    words = transcribe.clean_words(transcribe.words_from_response(payload), 20.0)
    assert [w["w"] for w in words] == ["Après", "j'avoue", "qu'on", "a", "cherché.", f"OUI{NBSP}!", "Je", "vais",
                                       "débloquer", "l'utérus,", "yes...", "C'est", "parti"]
    assert (words[1]["s"], words[1]["e"]) == (3.14, 3.36) and (words[9]["s"], words[9]["e"]) == (12.64, 13.4)
    # Phrases : après « . » ou « ! », ou à la majuscule (« yes... » seul ne ferme rien ; « OUI » est un cri).
    assert [w["w"] for w in words if w.get("p")] == [f"OUI{NBSP}!", "Je", "C'est"]
    # Un écart entre le texte et les mots ne casse rien : le mot sans horodatage se range contre son voisin.
    odd = transcribe.words_from_response({"text": "un nouveau deux.", "words": [
        {"word": "un", "start": 1.0, "end": 1.2}, {"word": "deux", "start": 2.0, "end": 2.4}]})
    assert [(w["w"], w["s"], w["e"]) for w in odd] == [("un", 1.0, 1.2), ("nouveau", 1.2, 1.2), ("deux.", 2.0, 2.4)]


def test_segments_fallback_marks_sentence_starts_and_offsets_keep_them():
    payload = {"segments": [{"text": " C'est la merde du coup", "start": 0.0, "end": 4.4},
                            {"text": " Et on va rigoler, bien s'amuser", "start": 4.4, "end": 7.2}]}
    words = transcribe.words_from_response(payload)
    assert [w["w"] for w in words if w.get("p")] == ["Et"]
    moved = transcribe.offset(transcribe.clean_words(words, 8.0), 100.0)
    assert [w["w"] for w in moved if w.get("p")] == ["Et"] and moved[0]["s"] == 100.0
    assert transcribe.ends_sentence("hein.") and transcribe.ends_sentence(f"ça{NBSP}!") and transcribe.ends_sentence("non ?")
    assert not any(transcribe.ends_sentence(w) for w in ("rigoler,", "B.O.D.", "du...", "euh…"))
    # La transcription marque souvent ses phrases par la seule majuscule.
    heard = ["Faut", "trouver", "quoi", "faire", "Attends,", "j'étais", "à", "Isaac", "sur", "Twitch", "Mais", "on",
             "sait", "OUI", "j'ai", "3", "HP", "I'm"]
    plain = transcribe.mark_sentences([{"w": w, "s": float(i), "e": i + 0.5} for i, w in enumerate(heard)])
    assert [w["w"] for w in plain if w.get("p")] == ["Attends,", "Mais"]


def test_envelope_does_not_drift_on_a_long_video():
    # Un clic à 620,05 s doit rester à 620,0 s dans l'enveloppe à 10 Hz : une trame de trop tous les
    # 100 s le décalait de 120 ms à cet endroit (0,7 s par heure), et les coupes tombaient dans les mots.
    pcm = (200 * np.random.default_rng(1).standard_normal(630 * SR)).astype(np.int16)
    pcm[int(620.05 * SR):int(620.09 * SR)] = 20000
    features = audio.analyze(pcm)
    assert int(np.argmax(features.db_10hz)) == 6200
