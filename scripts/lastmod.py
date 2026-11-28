"""Dates de dernier changement de CONTENU des pages publiques : voilaclip/web/lastmod.json.

    python -m scripts.lastmod              # met le manifeste à jour ; à lancer avant de commiter une page changée
    python -m scripts.lastmod --verifier   # n'écrit rien ; code 1 si une page a changé sans être redatée
    python -m scripts.lastmod --tout       # redate toutes les pages depuis l'historique git

Le plan du site (`/sitemap.xml`) ne publie un `lastmod` que s'il est vrai : la date du commit qui a donné à
la page son contenu d'aujourd'hui (son gabarit, les partiels qu'il inclut, ses textes dans la langue), jamais
l'heure du déploiement. L'image de production n'a pas git : les dates sont donc calculées ici, depuis
l'historique, et commitées. Chaque ligne garde l'empreinte du contenu daté : si une page change sans que ce
script repasse, son empreinte ne correspond plus, le site ne publie plus de date pour elle (une page sans
date connue n'en publie pas) et `tests/test_referencement.py` échoue.

Une page changée mais pas encore commitée prend la date du jour : c'est bien le jour de son changement.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

NOTE = "Produit par « python -m scripts.lastmod » depuis l'historique git. Ne pas modifier à la main."


def git(*args: str) -> str | None:
    """Sortie d'une commande git lancée à la racine du dépôt ; None si elle échoue (fichier absent du commit)."""
    from voilaclip.web import site
    done = subprocess.run(["git", "-C", str(site.RACINE), *args], capture_output=True, check=False)
    return done.stdout.decode("utf-8") if done.returncode == 0 else None


@lru_cache(maxsize=None)
def _a(commit: str, chemin: str) -> str | None:
    texte = git("show", f"{commit}:{chemin}")
    return None if texte is None else texte.replace("\r\n", "\n")


def pages() -> list[tuple[str, str]]:
    """Les pages datées : chaque fiche du site, dans chaque langue où elle existe."""
    from voilaclip import i18n
    from voilaclip.web import site
    return [(fiche.name, lang) for fiche in site.FICHES for lang in i18n.page_langs(fiche.name)]


def date_git(name: str, lang: str, aujourd_hui: date) -> date:
    """Date du commit qui a donné à la page son contenu actuel."""
    from voilaclip.web import site
    courante, fichiers = site.empreinte(name, lang)
    if site.empreinte(name, lang, lambda chemin: _a("HEAD", chemin))[0] != courante:
        return aujourd_hui                      # changée dans l'arbre de travail, pas encore commitée
    jour = None
    for ligne in (git("log", "--format=%H %cI", "--", *fichiers) or "").splitlines():
        commit, iso = ligne.split()
        if site.empreinte(name, lang, lambda chemin, commit=commit: _a(commit, chemin))[0] != courante:
            break                               # ce commit-là portait un autre contenu : le suivant l'a changé
        jour = datetime.fromisoformat(iso).astimezone(timezone.utc).date()
    if jour is None:
        raise SystemExit(f"lastmod : aucun commit ne porte le contenu de « {name} » en « {lang} » (dépôt sans historique ?)")
    return jour


def ecarts() -> list[str]:
    """Pages dont le contenu n'est plus celui que le manifeste a daté (ou qui n'y sont pas)."""
    from voilaclip.web import site
    connu = json.loads(site.MANIFESTE.read_text(encoding="utf-8"))["pages"] if site.MANIFESTE.exists() else {}
    return [f"{name} ({lang})" for name, lang in pages()
            if connu.get(name, {}).get(lang, {}).get("empreinte") != site.empreinte(name, lang)[0]]


def calculer(tout: bool = False, aujourd_hui: date | None = None) -> tuple[dict, list[str]]:
    """Le manifeste à jour, et les pages redatées. Une page dont l'empreinte n'a pas bougé garde sa date."""
    from voilaclip.web import site
    aujourd_hui = aujourd_hui or datetime.now(timezone.utc).date()
    connu = json.loads(site.MANIFESTE.read_text(encoding="utf-8"))["pages"] if site.MANIFESTE.exists() else {}
    manifeste: dict[str, dict[str, dict[str, str]]] = {}
    redatees = []
    for name, lang in pages():
        courante = site.empreinte(name, lang)[0]
        ligne = connu.get(name, {}).get(lang)
        if tout or not ligne or ligne.get("empreinte") != courante:
            ligne = {"date": date_git(name, lang, aujourd_hui).isoformat(), "empreinte": courante}
            redatees.append(f"{name} ({lang}) : {ligne['date']}")
        manifeste.setdefault(name, {})[lang] = {"date": ligne["date"], "empreinte": ligne["empreinte"]}
    return {"note": NOTE, "pages": manifeste}, redatees


def main() -> int:
    from voilaclip.web import site
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--verifier", action="store_true", help="ne rien écrire ; code 1 si le manifeste est en retard")
    ap.add_argument("--tout", action="store_true", help="redater toutes les pages depuis l'historique")
    args = ap.parse_args()
    if args.verifier:
        retard = ecarts()
        for ligne in retard:
            print("à redater :", ligne)
        print(f"{len(pages())} page(s), {len(retard)} en retard" + (" — lancer « python -m scripts.lastmod »" if retard else ""))
        return 1 if retard else 0
    manifeste, redatees = calculer(args.tout)
    site.MANIFESTE.write_text(json.dumps(manifeste, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                              encoding="utf-8", newline="\n")
    for ligne in redatees:
        print("datée :", ligne)
    print(f"{len(pages())} page(s), {len(redatees)} datée(s) — {site.MANIFESTE.relative_to(site.RACINE).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
