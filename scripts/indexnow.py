"""Annonce des adresses du site à IndexNow (Bing, Yandex, Seznam, Naver).

    python -m scripts.indexnow              # annonce ce qui est nouveau, changé ou disparu depuis la dernière annonce
    python -m scripts.indexnow --tout       # annonce initiale : TOUTES les adresses du plan du site
    python -m scripts.indexnow --lister     # n'envoie rien : montre ce qui partirait

À lancer une fois, avec `--tout`, le jour où le site s'ouvre aux moteurs (`INDEXATION=1`, `INDEXNOW_KEY`
posée et servie à `/<clé>.txt`). Ensuite le worker s'en charge : à chaque article publié, et par un filet
quotidien. Les adresses sont celles du plan du site, calculées depuis les routes de l'application.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv: list[str] | None = None) -> int:
    from voilaclip import config, db, indexation
    from voilaclip.web.app import create_app
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tout", action="store_true", help="annoncer toutes les adresses, même déjà annoncées")
    ap.add_argument("--lister", action="store_true", help="ne rien envoyer : montrer ce qui partirait")
    args = ap.parse_args(argv)
    db.init_db()
    routes = create_app().routes
    with db.session() as s:
        changees, disparues = indexation.a_annoncer(s, args.tout, routes)
        if args.lister:
            for url in (*changees, *disparues):
                print(url)
            print(f"{len(changees)} adresse(s) à annoncer, {len(disparues)} disparue(s) — rien n'est parti")
            return 0
        if not indexation.ouvert():
            cfg = config.settings
            print("rien n'est parti :", "l'indexation est fermée (INDEXATION)" if not cfg.indexing
                  else "la clé manque (INDEXNOW_KEY)")
            return 1
        try:
            n = indexation.annoncer(s, args.tout, routes)
        except Exception as exc:  # noqa: BLE001 — le motif est rendu tel quel à la personne qui lance la commande
            print(f"annonce refusée : {exc}")
            return 1
        print(f"{n} adresse(s) annoncée(s) à IndexNow pour {config.settings.base_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
