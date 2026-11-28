"""Lot « créatif » : la recette d'effets d'un short, son dosage, son rendu, la bibliothèque du streamer.

Le premier test fige le graphe de filtres d'AVANT le lot : un short sans recette se remonte exactement
comme avant (empreintes relevées sur main 4e06752, avant toute modification de media/render.py)."""
from __future__ import annotations

import hashlib

from voilaclip.media import montage, render, subtitles

MOTS = [{"w": "Non", "s": 10.2, "e": 10.5}, {"w": "non", "s": 10.6, "e": 10.9}, {"w": "c'est", "s": 11.4, "e": 11.6},
        {"w": "pas", "s": 11.6, "e": 11.8}, {"w": "possible", "s": 11.8, "e": 12.4}, {"w": "!", "s": 12.4, "e": 12.4}]


def _empreinte(texte: str) -> str:
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()[:16]


def graphes_d_avant() -> dict[str, str]:
    """Les graphes et dessins que le montage d'avant le lot produisait, dans ses cas réels."""
    stack = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3], action_x=0.42)
    blur = render.choose_layout(1920, 1080, None, action_x=0.6)
    fit = render.choose_layout(1080, 1920, None)
    out = {
        "stack_clip": render.filter_graph(stack, 1920, 1080, action_x=0.42, peak_rel=16.0, ass_name="p0.ass",
                                          duration=30.0, zoom=0.10),
        "blur_clip": render.filter_graph(blur, 1920, 1080, action_x=0.6, peak_rel=12.5, ass_name="p0.ass",
                                         duration=24.0, zoom=0.10),
        "fit_sans_son": render.filter_graph(fit, 1080, 1920, peak_rel=8.0, ass_name="p0.ass", has_audio=False,
                                            duration=20.0),
        "ralenti_rejoue": render.filter_graph(stack, 1920, 1080, action_x=0.42, peak_rel=2.8, ass_name="p1.ass",
                                              duration=4.8, speed=0.5, sfx=[(1, 0.0, 0.6)], zoom=0.18),
        "mort_acceleree": render.filter_graph(stack, 1920, 1080, action_x=0.42, peak_rel=2.0, ass_name="p0.ass",
                                              duration=4.0 / 1.3, speed=1.3, sfx=[(1, 1.95, 0.9)], zoom=0.14),
        "pic_au_bord": render.filter_graph(blur, 1920, 1080, peak_rel=0.3, ass_name=None, duration=18.0),
        "ass_clip": subtitles.build_ass(MOTS, 8.0, 38.0, hook="Il ne fallait pas", subtitle_y=stack.subtitle_y),
        "ass_bandeau": montage.overlay_ass("RALENTI", 4.8, top=True),
        "ass_carton": montage.card_ass(montage.CARTONS[0], montage.CARD_SECONDS),
        "plan_compilation": repr(montage.plan_compilation([
            {"role": "mort", "start": 10.0, "end": 14.0, "peak": 12.6},
            {"role": "mort", "start": 40.0, "end": 44.0, "peak": 42.6},
            {"role": "mort", "start": 70.0, "end": 74.0, "peak": 72.6},
            {"role": "reussite", "start": 91.0, "end": 105.0, "peak": 100.0}])),
        "ralenti_piece": repr(montage.replay_piece(57.0, 180.0)),
    }
    return {nom: _empreinte(texte) for nom, texte in out.items()}


AVANT = {
    "stack_clip": "81c83e512611d916", "blur_clip": "5d86cde5c6320c13", "fit_sans_son": "76e11f07a73ffe2c",
    "ralenti_rejoue": "27a9bf88b28ccf83", "mort_acceleree": "963e959811567a4b", "pic_au_bord": "a255d313e7abe34a",
    "ass_clip": "87a6a157c2b40287", "ass_bandeau": "8e29c4d7e19eaea4", "ass_carton": "6b65d3d8fbb3ed3b",
    "plan_compilation": "5457afdf478e87ca", "ralenti_piece": "fe6b3f1b853f0ac6",
}


def test_un_short_sans_recette_se_monte_exactement_comme_avant():
    assert graphes_d_avant() == AVANT
