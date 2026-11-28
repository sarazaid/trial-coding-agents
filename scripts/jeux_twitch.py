"""Refait `voilaclip/assets/jeux_twitch.json`, le relevé des jeux les plus regardés sur Twitch.

    python -m scripts.jeux_twitch                        # l'API Helix « Get Top Games » : les 400 premières catégories
    python -m scripts.jeux_twitch --nombre 200
    python -m scripts.jeux_twitch --lister               # n'écrit rien : montre ce qui serait gardé
    python -m scripts.jeux_twitch --depuis brut.json --date 2026-11-18   # un relevé brut déjà fait, sans réseau

Lancé à la main seulement (aucun test, aucune tâche ne le lance), avec le jeton d'application Twitch
(TWITCH_CLIENT_ID, TWITCH_CLIENT_SECRET). Le fichier garde l'ordre de Twitch, sans les catégories qui ne sont pas
des jeux (`voilaclip.jeu.est_un_jeu`, liste `NON_JEUX_NOMS`) ni les doublons. Relire le résultat (`git diff`) avant
de le commiter : une catégorie nouvelle qui n'est pas un jeu va dans `jeu.NON_JEUX_NOMS`, un nom qui est aussi un
mot de tous les jours dans `jeux_connus.MOTS_COURANTS`.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SOURCE = "API Twitch Helix « Get Top Games » (GET https://api.twitch.tv/helix/games/top), jeton d'application"
PAR_PAGE = 100          # le plus que Helix rende par page


def relever(nombre: int) -> list[dict]:
    """Les `nombre` premières catégories de Twitch, dans l'ordre de Twitch ({"id", "nom", "igdb"})."""
    from voilaclip.integrations import twitch
    if not twitch.configured():
        raise SystemExit("TWITCH_CLIENT_ID et TWITCH_CLIENT_SECRET manquent : rien n'est relevé")
    entrees: list[dict] = []
    curseur = ""
    while len(entrees) < nombre:
        params = {"first": min(PAR_PAGE, nombre - len(entrees))}
        if curseur:
            params["after"] = curseur
        page = twitch.helix("/games/top", params=params)
        donnees = page.get("data") or []
        entrees += [{"id": str(d.get("id") or ""), "nom": str(d.get("name") or ""), "igdb": str(d.get("igdb_id") or "")}
                    for d in donnees]
        curseur = (page.get("pagination") or {}).get("cursor") or ""
        if not donnees or not curseur:
            break
    return entrees[:nombre]


def construire(brut: list[dict], jour: str, source: str = SOURCE) -> dict:
    """Le relevé tel que le dépôt le garde : la date, la source, puis les jeux dans l'ordre de Twitch (noms aux
    espaces resserrées), sans les catégories qui ne sont pas des jeux ni les doublons (même identifiant)."""
    from voilaclip import jeu
    vus: set[str] = set()
    jeux: list[dict] = []
    for entree in brut:
        if not isinstance(entree, dict):
            continue
        ident = str(entree.get("id") or "").strip()
        nom = " ".join(str(entree.get("nom") or entree.get("name") or "").split())
        igdb = str(entree.get("igdb") or entree.get("igdb_id") or "").strip()
        if not ident or not nom or ident in vus or not jeu.est_un_jeu(nom):
            continue
        vus.add(ident)
        jeux.append({"id": ident, "nom": nom, "igdb": igdb})
    return {"date_du_releve": jour, "source": source, "jeux": jeux}


def ecrire(releve: dict, chemin: Path) -> None:
    """Un jeu par ligne : un nouveau relevé se relit ligne à ligne dans `git diff`."""
    lignes = ",\n".join("    " + json.dumps(j, ensure_ascii=False) for j in releve["jeux"])
    entete = {k: v for k, v in releve.items() if k != "jeux"}
    texte = "{\n" + "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in entete.items())
    texte += '  "jeux": [\n' + lignes + "\n  ]\n}\n"
    json.loads(texte)                                   # jamais un fichier illisible
    chemin.write_text(texte, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    from voilaclip import jeux_connus
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--nombre", type=int, default=400, help="catégories à relever (400 par défaut)")
    ap.add_argument("--depuis", type=Path, help="relevé brut déjà fait (JSON : liste de {id, nom|name, igdb|igdb_id})")
    ap.add_argument("--date", default=date.today().isoformat(), help="date du relevé (AAAA-MM-JJ)")
    ap.add_argument("--lister", action="store_true", help="ne rien écrire : montrer ce qui serait gardé")
    args = ap.parse_args(argv)
    brut = json.loads(args.depuis.read_text(encoding="utf-8")) if args.depuis else relever(args.nombre)
    releve = construire(brut if isinstance(brut, list) else [], args.date)
    nouveaux = jeux_connus.jeux_du_releve(releve["jeux"])
    if args.lister:
        for j in releve["jeux"]:
            print(j["nom"])
    else:
        ecrire(releve, jeux_connus.RELEVE)
    print(f"{len(releve['jeux'])} jeux sur {len(brut)} catégories ({len(brut) - len(releve['jeux'])} écartées : "
          f"pas des jeux ou doublons), dont {len(nouveaux)} que la liste écrite ne couvre pas"
          + (" — rien n'est écrit" if args.lister else f" : {jeux_connus.RELEVE}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
