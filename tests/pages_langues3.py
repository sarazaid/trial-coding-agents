"""Les pages de la troisième passe des langues (Statistiques, Vidéos, une vidéo, un short), rendues sur les données
de démonstration (scripts/seed_demo.py) : leur texte visible, ligne par ligne.

Sert à tests/test_langues3.py, et a servi à écrire tests/donnees/reference_langues3.json : le texte français de ces
pages AVANT la passe (commit c243c22), qu'un test compare à celui d'aujourd'hui. Il a été écrit par `ecrire_reference`,
appelée par un test jetable dans une copie du dépôt à c243c22 où ce fichier avait été copié."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

# Repères de scripts/captures.py : toutes les variantes de la page d'une vidéo et d'un short que le seed pose.
PAGES = (
    "/app/tableau-de-bord", "/app/videos",
    "/app/sources/{source}", "/app/sources/{source_analyse}", "/app/sources/{source_echec}",
    "/app/shorts/{short}", "/app/shorts/{short_valide}", "/app/shorts/{short_programme}", "/app/shorts/{short_publie}",
    "/app/shorts/{short_compilation}", "/app/shorts/{short_refuse}", "/app/shorts/{short_echec}",
    "/app/shorts/{short_echec_publication}",
)
REFERENCE = Path(__file__).resolve().parent / "donnees" / "reference_langues3.json"
_ATTRIBUTS = re.compile(r'\b(title|aria-label|placeholder|alt)="([^"]*)"')


def visible(page: str) -> list[str]:
    """Le texte visible d'une page, une ligne par nœud de texte (espaces resserrés), puis ses attributs lus
    (title, aria-label, placeholder, alt) ; ni scripts, ni styles, ni balises."""
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.DOTALL)
    attributs = [html.unescape(m[2]) for m in _ATTRIBUTS.finditer(page)]
    lignes = [re.sub(r"\s+", " ", html.unescape(x)).strip() for x in re.split(r"<[^>]+>", page)]
    return [x for x in lignes if x] + [f"@{x.strip()}" for x in attributs if x.strip()]


def textes(client, langue: str) -> dict[str, list[str]]:
    """{page: lignes visibles} des pages de la passe, dans cette langue, compte « Démo » rempli par le seed."""
    from conftest import login

    from scripts import captures, seed_demo
    from voilaclip import db

    with db.session() as s:
        seed_demo.seed(s, medias=False)
    login(client, seed_demo.NOM_DEMO)
    client.post("/langue", data={"langue": langue})
    sortie = {}
    for chemin in PAGES:
        reponse = client.get(captures.resoudre(chemin))
        assert reponse.status_code == 200, (chemin, reponse.status_code)
        sortie[chemin] = visible(reponse.text)
    return sortie


# Ce qui change d'un jour à l'autre dans les données de démonstration (dates, heures, jours de la semaine) et ce
# que la passe a le droit de changer en français (nombres à virgule : « 1865.0 » devient « 1865,0 ») : effacé
# avant de comparer.
_JOURS = re.compile(r"\b(?:lun|mar|mer|jeu|ven|sam|dim)\.")
_NOMBRES = re.compile(r"\d+(?:[.,]\d+)*")
_IDENTIFIANTS = re.compile(r"[0-9a-f]{32}")     # l'espace de démonstration a un identifiant tiré au hasard


def normaliser(ligne: str) -> str:
    return _NOMBRES.sub("9", _JOURS.sub("J.", _IDENTIFIANTS.sub("ID", ligne)))


def ecrire_reference(client, chemin: Path = REFERENCE) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    pages = {page: [normaliser(x) for x in lignes] for page, lignes in textes(client, "fr").items()}
    chemin.write_text(json.dumps(pages, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
