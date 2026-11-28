"""Essai RÉEL du rédacteur dans les langues du streamer (lot « langue du streamer »), sur la machine de dev.

    set -a; . ~/.vc-essai.env; set +a          # clé D'ESSAI de la passerelle, jamais celle de la production
    python -m scripts.essai_postlang            # 4 moments inventés (es, de, it, pt) : posts, accroches, juge
    python -m scripts.essai_postlang --langues es de --sans-juge

Un moment type par langue (transcription inventée, réaliste) : UN appel pour les posts de tous les réseaux, UN
pour les accroches incrustées, et, sauf `--sans-juge`, UN avis du juge (es et de). Au plus `--plafond` appels
(12 par défaut) : au-delà, le script s'arrête. Jamais de paramètre `temperature`. Les textes rendus s'écrivent
dans le terminal et dans `data/essai-postlang/rapport.json` (ignoré par git).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from voilaclip import config, copywriter

SORTIE = Path("data/essai-postlang")
MOMENTS = {
    "es": {"game_key": "valorant", "labels": ["kill", "scream"], "live_title": "RANKED hasta Inmortal | !discord",
           "transcript": ("Vale, vale, me quedo yo solo contra tres. Tengo la Spike plantada en B. Uno abajo. ¡Dos! "
                          "Madre mía, madre mía, queda uno y tengo 20 de vida. ¡No me lo creo!"),
           "chat": ["CLUTCH", "QUE BESTIA", "jajajaja", "noooo", "clipea eso"],
           "seen": "el jugador defiende la Spike solo contra tres rivales"},
    "de": {"game_key": "fortnite", "labels": ["victory", "scream"], "live_title": "Arena bis Champion – Tag 3",
           "transcript": ("Okay, letzter Kreis, nur noch zwei Teams. Ich hab noch 30 Leben und keine Heilung mehr. "
                          "Der Sturm kommt. Nein nein nein! Ich bau hoch, ich bau hoch! Wie hat der mich nicht "
                          "getroffen?"),
           "chat": ["GG", "W", "wie krass", "Sieg!!", "clippt das"],
           "seen": "Der Spieler baut im letzten Kreis nach oben, während der Sturm näher kommt."},
    "it": {"game_key": "lol", "labels": ["kill", "laugh"], "live_title": "Rankate in solo queue fino a Diamante",
           "transcript": ("Ragazzi il Barone è a metà, loro sono tutti lì. Vado, vado col flash. Smite! L'ho rubato! "
                          "L'ho rubato, ma state scherzando? Ahahah, non ci credo."),
           "chat": ["BARON STEAL", "ahahah", "pazzo", "clippatela"],
           "seen": "Il giocatore ruba il Barone agli avversari con lo Smite."},
    "pt": {"game_key": "gta", "labels": ["laugh", "chat"], "live_title": "GTA RP – dia de trabalho na cidade",
           "transcript": ("Ó pá, a polícia está mesmo atrás de mim. Vou entrar pela rotunda. Não, não, não, a "
                          "rotunda está fechada! Ai meu Deus, bati no poste. Estou morto a rir."),
           "chat": ["kkkkk", "o poste ahaha", "clip!", "rotunda maldita"],
           "seen": "O jogador foge da polícia e bate num poste numa rotunda."},
}

# Seconde série (relecture du lot) : autres jeux, autres situations, espagnol d'Amérique latine.
MOMENTS_RELECTURE = {
    "es": {"game_key": "clash_royale", "labels": ["victory", "scream"],
           "live_title": "Subiendo a Leyenda con montapuercos | !discord",
           "transcript": ("Vamos, vamos. ¿Neta me va a tirar el tronco? Me queda una torre con 300 de vida. Doble "
                          "elixir, meto el montapuercos por la izquierda. ¡Sí, sí, sí! ¡No manches, con un segundo!"),
           "chat": ["GG", "QUE CLUTCH", "jajaja", "no manches"],
           "seen": "el jugador destruye la torre en el último segundo"},
    "de": {"game_key": "valorant", "labels": ["kill", "scream"],
           "live_title": "Ranked bis Immortal – heute mit Operator-Challenge",
           "transcript": ("Leute, ich bin allein gegen vier. Die Spike ist gelegt, ich hab den Operator. Einer. Zwei! "
                          "Drei! Wo ist der Letzte? Der entschärft, der entschärft! Alter, wie krass ist das denn!"),
           "chat": ["ACE?", "wie krass", "clippt das", "W"],
           "seen": "Der Spieler hält die Spike allein gegen vier Gegner mit dem Operator."},
    "it": {"game_key": "gta", "labels": ["laugh", "chat"], "live_title": "GTA RP – il ladro più gentile della città",
           "transcript": ("Raga, il poliziotto mi ha fermato e io gli ho detto che la macchina è di mia nonna. Ma che "
                          "dici, mi ha creduto! Aspetta, aspetta, sta ripartendo. Non ci credo, ahahah."),
           "chat": ["AHAHAH", "la nonna", "clippatela", "KEKW"],
           "seen": "Il giocatore convince un poliziotto che l'auto rubata è di sua nonna."},
    "pt": {"game_key": "fortnite", "labels": ["death", "laugh"], "live_title": "Fortnite – só vitórias hoje (ou não)",
           "transcript": ("Malta, estou no top dois. Só tenho a caçadeira e quinze de vida. Vou construir, vou "
                          "construir. Não! Caí do prédio sozinho. Que vergonha, pá."),
           "chat": ["F", "kkkk", "caiu sozinho", "LOL"],
           "seen": "O jogador cai do prédio sozinho no top 2."},
}


class Plafond(RuntimeError):
    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--langues", nargs="*", default=list(MOMENTS))
    parser.add_argument("--plafond", type=int, default=12)
    parser.add_argument("--sans-juge", action="store_true")
    parser.add_argument("--relecture", action="store_true", help="seconde série de moments (MOMENTS_RELECTURE)")
    args = parser.parse_args(argv)
    moments = MOMENTS_RELECTURE if args.relecture else MOMENTS
    config.reload_settings()
    s = config.settings
    if not s.llm_base_url or not s.llm_api_key:
        print("Passerelle non réglée : `set -a; . ~/.vc-essai.env; set +a` d'abord.", file=sys.stderr)
        return 2
    appels: list[dict] = []
    vrai_post = httpx.post

    def compte(url, *a, **kw):
        if len(appels) >= args.plafond:
            raise Plafond(f"plafond de {args.plafond} appels atteint")
        body = kw.get("json") or {}
        assert "temperature" not in body, "jamais de temperature"
        appels.append({"url": url.rsplit("/", 1)[-1], "modele": body.get("model")})
        return vrai_post(url, *a, **kw)
    httpx.post = compte
    rapport: dict = {}
    from voilaclip.media import expressions
    for lang in args.langues:
        m = moments[lang]
        brief = copywriter.Brief(game_key=m["game_key"], labels=m["labels"], transcript=m["transcript"],
                                 description="", streamer="Suko", lang=lang, live_title=m["live_title"],
                                 hooks=[], chat_lines=m["chat"], seed=f"essai-{lang}")
        juge = {}
        if not args.sans_juge and lang in ("es", "de"):
            config.settings = __import__("dataclasses").replace(config.settings, semantic_judge=True)
            juge = expressions.juge(brief.game or m["game_key"], m["transcript"], m["chat"], [], langue=lang)
            brief.description = juge.get("description") or m["seen"]
        else:
            brief.description = m["seen"]
        accroches = copywriter.generate(m["game_key"], m["labels"], m["transcript"], m["chat"], "Suko",
                                        seed=f"essai-{lang}", description=brief.description, lang=lang)
        brief.hooks = list(accroches.get("hooks") or [])[:3]
        data = copywriter._ask_posts(brief)
        mat = copywriter.material(brief, data)
        posts = {n: copywriter.conform(n, copywriter._network_fields(n, mat, brief), lang=lang, generated=True)[0]
                 for n in copywriter.POST_NETWORKS}
        rapport[lang] = {"juge": juge, "accroches": accroches, "modele": data, "ecartes": mat["rejected"],
                         "posts": posts,
                         "textes": {n: copywriter.compose_text(n, f, lang=lang) for n, f in posts.items()},
                         "ecarts": {n: copywriter.check_fields(n, f, lang=lang) for n, f in posts.items()}}
        _montrer(lang, rapport[lang])
    rapport["appels"] = appels
    SORTIE.mkdir(parents=True, exist_ok=True)
    (SORTIE / ("rapport-relecture.json" if args.relecture else "rapport.json")).write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{len(appels)} appel(s) à la passerelle : {appels}")
    return 0


def _montrer(lang: str, r: dict) -> None:
    print(f"\n==================== {lang} ====================")
    if r["juge"]:
        print(f"[juge] source={r['juge'].get('source')} description={r['juge'].get('description')!r} "
              f"raison={r['juge'].get('raison')!r}")
    a = r["accroches"]
    print(f"[accroches] {a.get('generated_by')} hooks={a.get('hooks')}")
    print(f"[accroches] titres youtube={a.get('titles', {}).get('youtube')}")
    print(f"[accroches] description={a.get('description')!r}")
    print(f"[modèle] titres proposés : {[t.get('text') if isinstance(t, dict) else t for t in (r['modele'] or {}).get('titles', [])]}")
    print(f"[écartés] {r['ecartes']}")
    for n, f in r["posts"].items():
        variantes = [(v["key"], v["formula"], v["text"]) for v in f["variants"]["titles"]]
        print(f"--- {n} (source {f['source']}) écarts={r['ecarts'][n]}")
        print(f"    variantes : {variantes}")
        print("    texte publié :\n      " + r["textes"][n].replace("\n", "\n      "))
        if f.get("keywords"):
            print(f"    mots-clés : {f['keywords']}")


if __name__ == "__main__":
    raise SystemExit(main())
