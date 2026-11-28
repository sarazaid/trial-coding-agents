"""Sorties françaises et anglaises du rédacteur sur toutes les phrases des tests et du jeu de démonstration
(relecture du lot « langue du streamer », docs/POSTS.md § 1 b) : posts sans modèle, citation, classement,
voix, troncature, résumé, miniatures, accroches, lexique oral.

    git archive c752b00 | tar -x -C /tmp/avant
    (cd /tmp/avant && PYTHONPATH=/tmp/avant python <dépôt>/scripts/comparer_postlang.py <dépôt> > /tmp/avant.json)
    PYTHONPATH=<dépôt> python scripts/comparer_postlang.py <dépôt> > /tmp/apres.json

Les deux sorties doivent être identiques (16/11/2026 : 632 phrases, aucune différence). Les phrases sont lues
dans `<dépôt>` pour que les deux versions du code reçoivent les mêmes.
"""
import ast
import json
import os
import sys
from pathlib import Path

os.environ["OPENAI_BASE_URL"] = ""
os.environ["OPENAI_API_KEY"] = ""
os.environ["LANGUAGE"] = "fr"

from voilaclip import config, copywriter
from voilaclip.media import scoring, thumbnail

config.reload_settings()
racine = Path(sys.argv[1])
textes: list[str] = []
for nom in ("tests/test_accroches.py", "tests/test_posts.py", "tests/test_posts_regles.py", "scripts/seed_demo.py",
            "tests/test_miniatures.py", "tests/test_classement.py"):
    chemin = racine / nom
    if not chemin.exists():
        continue
    for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str) and 12 <= len(noeud.value) <= 400:
            textes.append(noeud.value)
textes = sorted(set(textes))
LABELS = (["victory"], ["death"], ["laugh", "chat"], ["kill"], ["scream"], ["compilation"], [], ["marker"],
          ["record"], ["voix", "joie"])
out: dict = {"n": len(textes)}
for i, t in enumerate(textes):
    labels = LABELS[i % len(LABELS)]
    r: dict = {}
    for lang in ("fr", "en"):
        b = copywriter.Brief(game_key=("fortnite", "lol", "generic")[i % 3], labels=labels, transcript=t,
                             description=textes[(i + 7) % len(textes)][:120], streamer="Suko", lang=lang,
                             hooks=[t[:30].upper()], seed=f"s{i}", channel="https://www.twitch.tv/suko" if i % 2 else "",
                             next_live="jeudi 21 h" if i % 4 == 0 else "")
        try:
            r[f"posts_{lang}"] = copywriter.write_posts(b, gateway=False)
        except Exception as exc:  # noqa: BLE001
            r[f"posts_{lang}"] = f"ERREUR {type(exc).__name__}"
        r[f"citation_{lang}"] = copywriter.best_quote(t, lang=lang)
        r[f"score_{lang}"] = copywriter.title_score(t[:60], b)
        r[f"voix_{lang}"] = [copywriter.voice(t, b), copywriter.about_streamer(t, b), copywriter.dishonest(t, b),
                             copywriter.profane(t, lang), copywriter.spoils(t, lang)]
        r[f"coupe_{lang}"] = [copywriter.shorten(t, n, lang) for n in (20, 45, 95)]
        r[f"resume_{lang}"] = copywriter.rule_summary(b)
        r[f"mini_{lang}"] = thumbnail.thumb_texts([t[:40]], t, textes[(i + 3) % len(textes)][:80], lang=lang)
    r["oral"] = scoring.keyword_score(t)
    r["accroches"] = copywriter.generate("fortnite", labels, t, [], "Suko", seed=f"s{i}")
    out[str(i)] = r
json.dump(out, sys.stdout, ensure_ascii=False, sort_keys=True, default=str)
