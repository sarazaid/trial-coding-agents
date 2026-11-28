"""Sorties du rédacteur, du lexique oral et du juge pour un espace en français (et en anglais), sans réseau.

Sert au test de non-régression du lot « langue du streamer » (tests/test_langue_streamer.py) : lancé une fois
sur le code d'AVANT le lot (c752b00), il a donné `tests/donnees/reference_postlang.json` ; le test relance les
mêmes appels sur le code d'aujourd'hui et exige des sorties identiques.

    python -m scripts.reference_postlang > tests/donnees/reference_postlang.json
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys

SAID = "Non non non, c'est pas possible ! Il me reste 1 PV et je tente quand même. Let's go, on a gagné !"
SAID_EN = "No no no, that is not possible! I have 1 HP left and I go for it anyway. Let's go, we won!"
LINKS = {n: f"Ma boutique : http://testserver/l/abc?s={n}" for n in ("youtube", "tiktok", "instagram", "facebook", "x")}
ANSWER = {
    "titles": [{"formula": "situation", "text": "1 PV contre le boss final 😱"},
               {"formula": "enjeu", "text": "Il me reste 1 PV et je tente quand même"},
               {"formula": "situation", "text": "Le duel le plus incroyable du monde"},
               {"formula": "reaction", "text": "Putain, je tente quand même"},
               {"formula": "situation", "text": "Le streamer tente le duel"},
               {"formula": "question", "text": "Tu l'aurais tenté avec 1 PV ?"}],
    "summary": "Il me reste 1 PV et je tente le duel quand même.",
    "captions": {"tiktok": "Et là, je tente quand même.", "instagram": "Il me reste 1 PV. Je tente quand même.",
                 "facebook": "1 PV, et je tente le duel.", "x": "Je tente quand même."},
    "keywords": ["Fortnite", "fortnite duel", "victoire fortnite"],
    "hashtags": ["#fortnite", "#victoire", "#horsujet"],
}
HOOKS_ANSWER = {"hooks": ["JE TENTE", "1 PV", "PUTAIN"], "titles": {"youtube": ["Je tente avec 1 PV"]},
                "hashtags": {"tiktok": ["#fortnite"]}, "description": "Je tente le duel."}
VERDICT = {"emotion": "rage", "intensite": 0.8, "drole": 0.2, "interet": 0.7, "description": "Il se fait éliminer.",
           "classe": "mort", "potentiel": 82, "accroche": 0.9, "chute": 0.7, "clarte": 0.6,
           "raison": "La situation est posée.", "produit": False}


class _Resp:
    def __init__(self, content):
        self._content = content
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": json.dumps(self._content, ensure_ascii=False)}}]}


def _gateway(answer, calls):
    def post(url, json=None, headers=None, timeout=None, **kw):
        calls.append(json)
        return _Resp(answer)
    return post


def sorties() -> dict:
    """Les sorties de référence. Modifie l'environnement et remplace `httpx.post` et `parallele.poster` : dans un
    test, enregistrer d'abord les originaux (monkeypatch) pour qu'ils soient rendus ensuite."""
    os.environ["OPENAI_BASE_URL"] = ""
    os.environ["OPENAI_API_KEY"] = ""
    os.environ.setdefault("LANGUAGE", "fr")
    from voilaclip import config, copywriter
    from voilaclip.media import expressions, parallele, scoring, thumbnail
    config.reload_settings()

    def brief(**kw):
        base = {"game_key": "fortnite", "labels": ["victory", "scream"], "transcript": SAID, "streamer": "Suko",
                "description": "le joueur gagne le duel avec presque plus de vie", "hooks": ["JE TENTE QUAND MÊME"],
                "links": LINKS, "seed": "short-1"}
        base.update(kw)
        return copywriter.Brief(**base)

    out: dict = {}
    for name, b in (("fr", brief()), ("fr_chaine", brief(channel="https://www.twitch.tv/suko", next_live="jeudi 21 h")),
                    ("fr_mort", brief(labels=["death"], transcript="Oh non je suis mort, il m'a tué derrière le mur")),
                    ("en", brief(lang="en", transcript=SAID_EN)),
                    ("en_chaine", brief(lang="en", transcript=SAID_EN, channel="twitch.tv/suko", next_live="Thu 9pm"))):
        out[f"posts_{name}"] = copywriter.write_posts(b, gateway=False)
        out[f"titres_{name}"] = copywriter.rule_titles(b)
        out[f"resume_{name}"] = copywriter.rule_summary(b)
    out["citation_fr"] = copywriter.best_quote(SAID, lang="fr")
    out["coupe_fr"] = [copywriter.shorten("« Il me reste vraiment 1 PV et je tente quand même le duel final »", n, "fr")
                       for n in (20, 40, 60)]
    # Avec la passerelle (simulée) : le corps envoyé et ce qui en reste.
    os.environ["OPENAI_BASE_URL"] = "http://passerelle.test/v1"
    os.environ["OPENAI_API_KEY"] = "cle-de-test"
    config.reload_settings()
    for name, b in (("fr", brief()), ("en", brief(lang="en", transcript=SAID_EN))):
        calls: list = []
        copywriter.httpx.post = _gateway(ANSWER, calls)
        out[f"modele_{name}"] = copywriter.write_posts(b)
        out[f"corps_{name}"] = calls
    calls = []
    copywriter.httpx.post = _gateway(HOOKS_ANSWER, calls)
    out["accroches_modele"] = copywriter.generate("fortnite", ["victory"], SAID, ["KEKW", "GG"], "Suko", seed="s1",
                                                  description="Il gagne le duel.")
    out["accroches_corps"] = calls
    calls = []
    parallele.poster = _gateway(VERDICT, calls)
    config.settings = dataclasses.replace(config.settings, semantic_judge=True)
    out["juge"] = expressions.juge("Fortnite", SAID, ["KEKW"], [], debut="Non non non", fin="on a gagné")
    out["juge_corps"] = calls
    os.environ["OPENAI_BASE_URL"] = ""
    os.environ["OPENAI_API_KEY"] = ""
    config.reload_settings()
    out["accroches"] = [copywriter.generate("fortnite", labels, SAID, [], "Suko", seed="s1")
                        for labels in (["victory"], ["death"], ["laugh"], ["compilation"], [])]
    out["mots_oraux"] = [scoring.keyword_score(t) for t in (SAID, "Oh mon dieu clippez ça", "rien de spécial",
                                                             "Scheiße, nein nein nein", "No puede ser, dios mío")]
    out["miniatures"] = thumbnail.thumb_texts(["JE TENTE QUAND MÊME"], SAID, "le joueur gagne", lang="fr")
    out["miniatures_vides"] = thumbnail.thumb_texts([], "", "", lang="fr")
    return json.loads(json.dumps(out, ensure_ascii=False, default=str))


def main() -> int:
    json.dump(sorties(), sys.stdout, ensure_ascii=False, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
