"""Inventaire des textes visibles écrits EN DUR (hors dictionnaires de langue).

    python -m scripts.textes_en_dur                  # tout : détail par fichier, puis résumé
    python -m scripts.textes_en_dur --resume         # le nombre de textes par fichier seulement
    python -m scripts.textes_en_dur --declares       # les seuls fichiers déclarés « traduits » (ce que lance la suite)
    python -m scripts.textes_en_dur chemin [chemin…] # ces fichiers seulement (chemins relatifs à la racine)

Code de sortie 1 s'il reste du texte en dur dans un fichier déclaré « traduit » (liste `TRADUITS`, plus bas),
ou si un fichier déclaré n'existe plus. Léger : ne lit que des fichiers, n'importe ni l'application ni Jinja.

Ce qui est cherché :

- **Gabarits** (`voilaclip/web/templates/**/*.html`, hors administration, qui n'existe qu'en français) :
  les nœuds de texte, les attributs `placeholder`, `title`, `aria-label`, `alt`, `label`, la `value` d'un
  bouton, et les chaînes littérales des expressions Jinja qui s'affichent (`{{ "Enregistrer" }}`,
  `ui.entete("Mes liens")`, `{% set menu = [("liens", "/app/liens", "n-link", "Liens")] %}`…) — hors appels
  `t()`/`tn()` et hors commentaires Jinja.
- **Python** (`voilaclip/**/*.py`) : `flash(request, "…")` et les exceptions montrées à la personne
  (`Refused("…")`, `QuotaError("…")`, `LinkError("…")`) construites avec une chaîne littérale, y compris par
  une constante du module (`PAIEMENT_ECHEC = "…"`). Un refus traduisible s'écrit `refus("app.refus.x")`.
- **JavaScript** (`voilaclip/web/static/js/*.js`) : les chaînes littérales qui ressemblent à une phrase
  (une lettre accentuée ou deux mots), hors balisage et noms techniques.

Un texte identique dans toutes les langues (nom de marque ou de réseau, « OK », unité) n'est pas compté :
`UNIVERSELS`. Un texte volontairement laissé tel quel (commande à copier) se déclare dans `EXCEPTIONS`.
"""
from __future__ import annotations

import argparse
import ast
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GABARITS = "voilaclip/web/templates"
PYTHON = "voilaclip"
SCRIPTS_JS = "voilaclip/web/static/js"
# Ce qui n'existe qu'en français par décision (voilaclip/i18n.py) n'est pas inventorié : l'administration
# (espace de noms « admin »), les pages légales, le blog ; ni le script de mesure d'audience, écrit par un tiers.
HORS_INVENTAIRE = (
    "voilaclip/web/templates/admin/", "voilaclip/web/templates/comptes/conditions.html",
    "voilaclip/web/templates/public/mentions.html", "voilaclip/web/templates/public/confidentialite.html",
    "voilaclip/web/templates/public/article.html", "voilaclip/web/templates/public/blog.html",
    "voilaclip/web/static/js/op1.js",
)

# Fichiers déclarés TRADUITS : plus aucun texte en dur n'y est toléré (tests/test_langues.py lance ce contrôle).
# Un fichier s'ajoute ici quand son dernier texte est passé dans les dictionnaires.
TRADUITS: tuple[str, ...] = (
    # Le faire soi-même, ou VoilaClip (lot « comparatif »).
    "voilaclip/web/templates/public/comparatif.html",
    "voilaclip/inscriptions.py",
    # Fin de l'essai : bandeau, rappels, page d'arrêt des rappels (lot « ventes-essai »).
    "voilaclip/essai.py",
    "voilaclip/web/essai.py",
    "voilaclip/web/templates/app/_essai.html",
    "voilaclip/web/templates/essai/arret.html",
    "voilaclip/web/templates/essai/_rappels_compte.html",
    # La coque de l'espace, le menu des langues, le bandeau du compte, les macros communes.
    "voilaclip/web/templates/app/_base.html",
    "voilaclip/web/templates/_langue_app.html",
    "voilaclip/web/templates/comptes/_bandeau.html",
    "voilaclip/web/templates/_macros.html",
    # Les pages de l'espace.
    "voilaclip/web/templates/app/calendrier.html",
    "voilaclip/web/templates/app/publications.html",
    "voilaclip/web/templates/app/liens.html",
    "voilaclip/web/templates/app/partages.html",
    "voilaclip/web/templates/app/_partage_options.html",
    "voilaclip/web/templates/app/reglages.html",
    "voilaclip/web/templates/app/_reglages_lives.html",
    "voilaclip/web/templates/app/_langues_streamer.html",      # lot « langue du streamer »
    "voilaclip/web/templates/app/connexions.html",
    "voilaclip/web/templates/app/abonnement.html",
    "voilaclip/web/templates/app/conseils.html",
    "voilaclip/web/templates/app/_conseil.html",
    "voilaclip/web/templates/app/_conseils_tableau.html",
    "voilaclip/web/templates/app/_acces.html",
    "voilaclip/web/templates/app/_pourquoi.html",
    # Seconde passe : le tableau de bord (page d'arrivée) et les scripts qui y parlent.
    "voilaclip/web/templates/app/dashboard.html",
    "voilaclip/web/static/js/upload.js",
    "voilaclip/web/static/js/app.js",
    "voilaclip/web/static/js/partage.js",
    # Troisième passe : Statistiques, Vidéos, la page d'une vidéo, la page d'un short, et leurs morceaux.
    "voilaclip/web/templates/app/tableau.html",
    "voilaclip/web/templates/app/videos.html",
    "voilaclip/web/templates/app/_mes_videos.html",
    "voilaclip/web/templates/app/_import_liste.html",
    "voilaclip/web/templates/app/_import_auto.html",
    "voilaclip/web/templates/app/_shorts_lot.html",
    "voilaclip/web/templates/app/_case_short.html",
    "voilaclip/web/templates/app/_date_ligne.html",
    "voilaclip/web/templates/app/source.html",
    "voilaclip/web/templates/app/short.html",
    "voilaclip/web/templates/app/_short_partage.html",
    "voilaclip/web/templates/app/_conseils_short.html",
    "voilaclip/web/templates/app/_fuseau.html",
    # Lot « créatif » : panneau « Montage », bibliothèque, réglages du montage et du son, « Signaler un contenu ».
    "voilaclip/web/templates/creatif/_montage.html",
    "voilaclip/web/templates/creatif/_reglages_montage.html",
    "voilaclip/web/templates/creatif/bibliotheque.html",
    "voilaclip/web/templates/creatif/signaler.html",
    "voilaclip/web/creatif.py",
    "voilaclip/web/signalements.py",
    # Le code qui leur parle : messages flash, refus, quotas, liens.
    "voilaclip/web/appui.py",
    "voilaclip/web/langues_streamer.py",
    "voilaclip/services.py",
    "voilaclip/billing.py",
    "voilaclip/links.py",
    # « Ton activité », en tête du tableau de bord (lot « activité », 18/11/2026).
    "voilaclip/activite.py",
    "voilaclip/web/templates/app/_activite.html",
    # Lot « réseaux » (21/11/2026) : Telegram par code, repli de Bluesky, choix après la liaison.
    "voilaclip/web/templates/app/reseau_choix.html",
    "voilaclip/web/templates/app/reseau_telegram.html",
    "voilaclip/web/templates/app/reseau_bluesky.html",
    "voilaclip/web/reseaux.py",
    "voilaclip/reseaux_sociaux.py",
    # Publication assistée de Snapchat et de Reddit (21/11/2026) : la vidéo de 60 s, le texte, « J'ai publié ».
    "voilaclip/assiste.py",
    "voilaclip/web/assiste.py",
    "voilaclip/web/templates/app/_assiste.html",
    # Onglet « Ambassadeur » (21/11/2026) : communautés, messages prêts à copier, suivi, pilotage.
    "voilaclip/ambassadeur.py",
    "voilaclip/web/ambassadeur.py",
    "voilaclip/web/templates/ambassadeur/index.html",
    "voilaclip/web/templates/ambassadeur/communaute.html",
    "voilaclip/web/templates/ambassadeur/pilotage.html",
    "voilaclip/web/templates/ambassadeur/_onglets.html",
)

# Mots qui s'écrivent de la même façon dans toutes les langues : un texte fait de ces seuls mots n'est pas compté.
UNIVERSELS = frozenset({
    "VoilaClip", "ASphere", "YouTube", "Shorts", "Short", "Twitch", "TikTok", "Instagram", "Reels", "Facebook", "X",
    "OBS", "OK", "A", "B", "h", "min", "s", "j", "px", "Go", "Mo", "URL", "CSV", "RTMP", "https", "http", "rtmp",
    "www", "com", "fr", "tv", "obs", "user", "pass", "x",
    "Threads", "Bluesky", "Pinterest", "LinkedIn", "Discord", "Telegram", "Snapchat", "Reddit",
})
# Textes laissés tels quels, par fichier (sous-chaîne du texte trouvé) : commandes et adresses à copier.
EXCEPTIONS: dict[str, tuple[str, ...]] = {
    "voilaclip/web/templates/app/reglages.html": ("curl -X POST", "/api/markers"),
    # Réponse d'une API lue par une machine (l'ERP), jamais montrée dans l'application.
    "voilaclip/links.py": ("depuis : date AAAA-MM-JJ attendue",),
    # Exemple d'identifiant Bluesky, le même dans toutes les langues.
    "voilaclip/web/templates/app/reseau_bluesky.html": ("pseudo.bsky.social",),
}

ATTRIBUTS_VISIBLES = frozenset({"placeholder", "title", "aria-label", "alt", "label", "aria-description",
                                "aria-valuetext", "aria-roledescription"})
# Arguments nommés (et clés de dictionnaire) qui portent un texte affiché.
NOMS_DE_TEXTE = ATTRIBUTS_VISIBLES | {"texte", "titre", "repere", "note", "aide", "libelle", "action", "chapo",
                                      "vide", "message", "legende", "sous_titre", "bouton"}
# Macros de `_macros.html` : positions (à partir de 0) des arguments qui portent un texte affiché.
MACROS = {
    "bouton": {0}, "carte": {0, 1, 2}, "badge": {0}, "vide": {0, 1, 2, 3}, "champ": {1, 5}, "liste": {1, 5},
    "case": {1}, "tableau": {0}, "chiffre": {1}, "tete": {0, 1, 2}, "entete": {0, 1}, "barres": {2},
    "icone": set(), "etat": set(), "etiquettes": set(), "carte_short": set(),
}
# Arguments faits de paires : position de l'argument → position du texte dans chaque paire.
PAIRES = {("liste", 2): 1, ("liste", "options"): 1, ("entete", 2): 0, ("entete", "fil"): 0}
# Fonctions, méthodes et filtres dont les chaînes sont techniques (clés, formats, séparateurs).
TECHNIQUES = frozenset({
    "t", "tn", "get", "startswith", "endswith", "split", "rsplit", "strip", "lstrip", "rstrip", "strftime",
    "replace", "join", "format", "default", "d", "update", "append", "pop", "setdefault", "count", "find",
    "page_url", "alternates", "url_for", "range", "attr", "selectattr", "rejectattr", "map", "sort", "groupby",
    "sum", "min", "max", "round", "date", "truncate", "xmlattr", "tojson", "items", "keys", "values", "removeprefix",
    "removesuffix", "acces_fiche", "partage_icone", "static", "getattr", "hasattr", "isinstance", "dict", "namespace",
})

_LETTRE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŒœ]")
_MOT = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŒœ]+")
_ENTITE = re.compile(r"&#?[a-zA-Z0-9]+;")
_COMMENTAIRE = re.compile(r"\{#.*?#\}", re.DOTALL)
_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
_DECLARATION = re.compile(r"<![^>]*>")
_BALISE = re.compile(r"""<(?P<fin>/?)(?P<nom>[a-zA-Z][a-zA-Z0-9-]*)(?P<attrs>(?:[^<>"']|"[^"]*"|'[^']*')*)>""")
_ATTRIBUT = re.compile(r"""(?P<nom>[a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"(?P<d>[^"]*)"|'(?P<s>[^']*)')""")
_JETON = re.compile(r"""\s*(?:(?P<chaine>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?P<nom>[A-Za-z_][A-Za-z0-9_]*)"""
                    r"""|(?P<nombre>\d+(?:\.\d+)?)|(?P<op>==|!=|<=|>=|\*\*|//|[-+*/%~|.,:()\[\]{}<>=]))""")
_CHAINE_JS = re.compile(r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""")
_TECHNIQUE = re.compile(r"^[ a-z0-9_:.\-/#%+=]*$")
MASQUE = "\x01"      # à la place d'une expression {{ … }} : un « trou » dans le texte
COUPURE = "\x02"     # à la place d'une instruction {% … %} : elle sépare deux textes


@dataclass(frozen=True)
class Texte:
    """Un texte en dur : où il est, ce qu'il est."""

    fichier: str
    ligne: int
    sorte: str     # texte | attribut | jinja | flash | refus | constante | js
    valeur: str
    rang: int = 0  # position dans le fichier (ordre d'affichage)


# ---------------------------------------------------------------- ce qui compte comme un texte

def _mots(texte: str) -> list[str]:
    return _MOT.findall(_ENTITE.sub(" ", texte))


def visible(texte: str) -> bool:
    """Le texte porte au moins un mot à traduire (autre chose que des mots universels, des chiffres, des signes)."""
    return any(mot not in UNIVERSELS for mot in _mots(texte))


def phrase(texte: str) -> bool:
    """Une chaîne dont on ne connaît pas l'usage ressemble-t-elle à un texte affiché ? Une lettre accentuée,
    deux mots séparés par une espace, ou une majuscule suivie de minuscules — et pas un nom technique
    (classe CSS, chemin, identifiant, format)."""
    if not visible(texte):
        return False
    brut = texte.strip()
    if not brut or brut[0] in "/#%.{" or brut.startswith(("http://", "https://")):
        return False
    if _TECHNIQUE.match(texte) and (texte != brut or "--" in brut or "__" in brut or "-" in brut or "_" in brut
                                     or "/" in brut or "." in brut or "=" in brut or " " not in brut):
        return False
    if re.search(r"[À-ÖØ-öø-ÿŒœ]", brut):
        return True
    if re.search(r"[A-Za-z]{2,} +[A-Za-z]{2,}", brut):
        return True
    return bool(re.match(r"[A-Z][a-z]{2,}", brut))


# ---------------------------------------------------------------- gabarits

def _ligne(texte: str, position: int) -> int:
    return texte.count("\n", 0, position) + 1


def _blanchir(match: re.Match[str], par: str = " ") -> str:
    return "".join("\n" if car == "\n" else par for car in match.group(0))


@dataclass
class _Cadre:
    """Une parenthèse, un crochet ou une accolade ouverts dans une expression Jinja."""

    ouvre: str                    # ( [ {
    appel: str | None = None      # nom de la fonction, de la macro ou du filtre appelé ; None : simple groupe
    indice: bool = False          # crochet d'indice (x["cle"]), pas une liste
    apres_in: bool = False        # groupe qui suit « in » : valeurs comparées
    position: int = 0             # rang de l'argument (ou de l'élément) en cours
    nomme: str | None = None      # argument nommé en cours
    cle: str | None = None        # dictionnaire : dernière clé lue


def _chaines_jinja(code: str, sortie_directe: bool, attribut_visible: bool,
                   dans_balise: bool) -> list[tuple[int, str]]:
    """Chaînes littérales d'un bloc Jinja qui s'affichent, avec leur rang dans le bloc. `sortie_directe` : bloc
    `{{ … }}` ; `dans_balise` : le bloc est dans une balise HTML (hors attribut visible, ses chaînes sont des
    valeurs techniques)."""
    mot_cle = code.split(None, 1)[0] if code.split() else ""
    if not sortie_directe and mot_cle in ("extends", "include", "import", "from", "endif", "endfor", "else",
                                          "endblock", "endmacro", "endcall", "endset", "block", "raw", "endraw"):
        return []
    jetons: list[tuple[str, str]] = []
    position = 0
    while position < len(code):
        trouve = _JETON.match(code, position)
        if trouve is None:
            position += 1
            continue
        position = trouve.end()
        sorte = trouve.lastgroup or "op"
        jetons.append((sorte, trouve.group(sorte)))
    trouvees: list[tuple[int, str]] = []
    pile: list[_Cadre] = []
    for rang, (sorte, valeur) in enumerate(jetons):
        avant = jetons[rang - 1] if rang else ("", "")
        apres = jetons[rang + 1] if rang + 1 < len(jetons) else ("", "")
        if sorte == "op" and valeur in "([{":
            cadre = _Cadre(valeur)
            if valeur == "(" and avant[0] == "nom" and avant[1] not in ("in", "and", "or", "not", "if", "else", "is"):
                cadre.appel = avant[1]
            elif valeur == "(" and avant == ("nom", "in"):
                cadre.apres_in = True
            elif valeur == "[" and (avant[0] in ("nom", "chaine") or avant[1] in (")", "]")) \
                    and avant[1] not in ("in", "and", "or", "not", "if", "else", "set"):
                cadre.indice = True
            pile.append(cadre)
            continue
        if sorte == "op" and valeur in ")]}":
            if pile:
                pile.pop()
            continue
        if not pile and sorte == "op" and valeur == "=":      # {% set x = … %} : la suite est une valeur
            continue
        if pile:
            cadre = pile[-1]
            if sorte == "op" and valeur == ",":
                cadre.position += 1
                cadre.nomme = None
                continue
            if sorte == "nom" and apres == ("op", "=") and cadre.ouvre == "(":
                cadre.nomme = valeur
                continue
        if sorte != "chaine":
            continue
        texte = valeur[1:-1]
        if pile and pile[-1].ouvre == "{" and apres == ("op", ":"):
            pile[-1].cle = texte
            continue
        if _affichee(texte, pile, avant, apres, sortie_directe, attribut_visible, dans_balise):
            trouvees.append((rang, texte))
    return trouvees


def _affichee(texte: str, pile: list[_Cadre], avant: tuple[str, str], apres: tuple[str, str],
              sortie_directe: bool, attribut_visible: bool, dans_balise: bool) -> bool:
    if any(c.appel in ("t", "tn") for c in pile):
        return False
    if avant[1] in ("==", "!=", "in", "is") or apres[1] in ("==", "!=", "in", "."):
        return False
    if apres == ("op", "|"):                       # "%.1f" | format(…), "…" | safe : un format, pas un texte
        return False
    if any(c.indice or c.apres_in for c in pile[-1:]):
        return False
    if dans_balise and not attribut_visible:
        return False
    if pile and pile[-1].ouvre == "{":             # valeur d'un dictionnaire : selon sa clé
        cle = pile[-1].cle
        return visible(texte) if cle in NOMS_DE_TEXTE else False if cle else phrase(texte)
    # L'appel le plus proche, en remontant les groupes et les listes (dont on garde le rang intérieur).
    interieur: int | None = None
    for niveau in range(len(pile) - 1, -1, -1):
        cadre = pile[niveau]
        if cadre.appel is None:
            if interieur is None:
                interieur = cadre.position
            continue
        if cadre.appel in TECHNIQUES:
            return False
        argument: int | str = cadre.nomme if cadre.nomme is not None else cadre.position
        if cadre.appel in MACROS:
            if (cadre.appel, argument) in PAIRES:
                return interieur == PAIRES[(cadre.appel, argument)] and visible(texte)
            if isinstance(argument, str):
                return argument in NOMS_DE_TEXTE and visible(texte)
            return argument in MACROS[cadre.appel] and visible(texte)
        if isinstance(argument, str):
            return visible(texte) if argument in NOMS_DE_TEXTE else phrase(texte)
        return phrase(texte)
    if not pile and sortie_directe:                # {{ "a" if x else "b" }}, {{ n ~ " réseaux" }}
        return visible(texte) and not (texte != texte.strip() and _TECHNIQUE.match(texte) and "-" in texte)
    return phrase(texte)


def gabarit(source: str, fichier: str = "") -> list[Texte]:
    """Textes en dur d'un gabarit Jinja/HTML."""
    sans_commentaires = _DECLARATION.sub(_blanchir, _COMMENTAIRE.sub(_blanchir, source))
    blocs = [(m.start(), m.end(), m.group(0)) for m in _JINJA.finditer(sans_commentaires)]
    masque = _JINJA.sub(lambda m: _blanchir(m, MASQUE if m.group(0).startswith("{{") else COUPURE),
                        sans_commentaires)
    trouves: list[Texte] = []

    def note(position: int, sorte: str, valeur: str) -> None:
        propre = re.sub(r"\s+", " ", re.sub(f"[{MASQUE}{COUPURE}]+", "{…}", valeur)).strip()
        if any(exception in propre for exception in EXCEPTIONS.get(fichier, ())):
            return
        trouves.append(Texte(fichier, _ligne(source, position), sorte, propre, position))

    def textes(debut: int, fin: int) -> None:
        """Les textes d'un nœud : une instruction Jinja en sépare deux, une expression y fait un trou."""
        for morceau in re.finditer(f"[^{COUPURE}]+", masque[debut:fin]):
            brut = morceau.group(0)
            nu = brut.replace(MASQUE, " ").strip()
            if not visible(nu) or (_TECHNIQUE.match(nu) and " " not in nu and ("-" in nu or "_" in nu)):
                continue        # rien à traduire, ou un nom technique posé dans un bloc (classe CSS)
            note(debut + morceau.start() + len(brut) - len(brut.lstrip()), "texte", brut.strip().strip(MASQUE))

    # Où tombe chaque bloc Jinja : (début, fin) des attributs visibles, et des balises entières.
    visibles: list[tuple[int, int]] = []
    balises: list[tuple[int, int]] = []
    curseur, hors_texte = 0, ""
    for balise in _BALISE.finditer(masque):
        if not hors_texte:
            textes(curseur, balise.start())
        curseur = balise.end()
        nom = balise["nom"].lower()
        if hors_texte:
            if balise["fin"] and nom == hors_texte:
                hors_texte = ""
            continue
        if balise["fin"]:
            continue
        if nom in ("script", "style"):
            hors_texte = nom
        balises.append((balise.start(), balise.end()))
        attributs = {a["nom"].lower(): a for a in _ATTRIBUT.finditer(balise["attrs"])}
        sorte_de_champ = (attributs["type"]["d"] or attributs["type"]["s"] or "").lower() if "type" in attributs else ""
        for nom_attribut, attribut in attributs.items():
            valeur = attribut["d"] if attribut["d"] is not None else attribut["s"]
            groupe = "d" if attribut["d"] is not None else "s"
            debut = balise.start("attrs") + attribut.start(groupe)
            # La « value » ne se voit que sur un <input> bouton ; celle d'un <button> est une valeur de formulaire.
            est_visible = nom_attribut in ATTRIBUTS_VISIBLES or (
                nom_attribut == "value" and nom == "input" and sorte_de_champ in ("submit", "button", "reset"))
            nue = re.sub(f"[{MASQUE}{COUPURE}]", " ", valeur)
            if est_visible:
                visibles.append((debut, debut + len(valeur)))
                if visible(nue):
                    note(debut, "attribut", f'{nom_attribut}="{valeur}"')
            elif nom_attribut.startswith("data-") and phrase(nue):
                note(debut, "attribut", f'{nom_attribut}="{valeur}"')
    if not hors_texte:
        textes(curseur, len(masque))

    for debut, fin, bloc in blocs:
        dans_attribut = any(a <= debut < b for a, b in visibles)
        dans_balise = any(a <= debut < b for a, b in balises)
        for rang, chaine in _chaines_jinja(bloc[2:-2].strip("-+ \n\t"), bloc.startswith("{{"), dans_attribut,
                                           dans_balise):
            note(debut + min(rang, fin - debut - 1), "jinja", chaine)   # dans l'ordre du bloc
    return sorted(trouves, key=lambda x: x.rang)


# ---------------------------------------------------------------- Python

MONTREES = ("Refused", "QuotaError", "LinkError")   # exceptions dont le message est montré à la personne


def _litteral(noeud: ast.AST) -> str | None:
    """Le texte d'une chaîne littérale, d'une f-chaîne ou d'une concaténation de chaînes ; None sinon."""
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
        return noeud.value
    if isinstance(noeud, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{…}"
                       for v in noeud.values)
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Add):
        gauche, droite = _litteral(noeud.left), _litteral(noeud.right)
        if gauche is not None or droite is not None:
            return (gauche if gauche is not None else "{…}") + (droite if droite is not None else "{…}")
    if isinstance(noeud, ast.IfExp):
        choix = [x for x in (_litteral(noeud.body), _litteral(noeud.orelse)) if x is not None]
        if choix:
            return " / ".join(choix)
    return None


def python(source: str, fichier: str = "") -> list[Texte]:
    """Messages montrés à la personne et écrits en dur : `flash(request, "…")`, `Refused("…")`."""
    try:
        arbre = ast.parse(source)
    except SyntaxError:
        return []
    constantes: dict[str, tuple[int, str]] = {}
    for noeud in arbre.body:
        if isinstance(noeud, ast.Assign) and len(noeud.targets) == 1 and isinstance(noeud.targets[0], ast.Name):
            texte = _litteral(noeud.value)
            if texte is not None:
                constantes[noeud.targets[0].id] = (noeud.lineno, texte)
    trouves: list[Texte] = []
    vues: set[str] = set()
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Call):
            continue
        nom = getattr(noeud.func, "id", None) or getattr(noeud.func, "attr", None)
        if nom == "flash" and len(noeud.args) >= 2:
            argument, sorte = noeud.args[1], "flash"
        elif nom in MONTREES and noeud.args:
            argument, sorte = noeud.args[0], "refus"
        else:
            continue
        texte = _litteral(argument)
        if texte is not None and any(exception in texte for exception in EXCEPTIONS.get(fichier, ())):
            continue
        if texte is not None and visible(texte):
            trouves.append(Texte(fichier, noeud.lineno, sorte, re.sub(r"\s+", " ", texte).strip(), noeud.lineno))
        elif isinstance(argument, ast.Name) and argument.id in constantes and argument.id not in vues:
            vues.add(argument.id)
            ligne, texte = constantes[argument.id]
            if visible(texte):
                propre = re.sub(r"\s+", " ", texte).strip()
                trouves.append(Texte(fichier, ligne, "constante", f"{argument.id} = {propre}", ligne))
    return sorted(trouves, key=lambda x: (x.rang, x.valeur))


# ---------------------------------------------------------------- JavaScript

def javascript(source: str, fichier: str = "") -> list[Texte]:
    """Chaînes littérales d'un script qui ressemblent à une phrase (hors commentaires de ligne)."""
    trouves = []
    sans_commentaires = re.sub(r"/\*.*?\*/", _blanchir, source, flags=re.DOTALL)
    for numero, ligne in enumerate(sans_commentaires.split("\n"), 1):
        code = re.sub(r"(?<![:\"'`])//.*$", "", ligne) if not ligne.lstrip().startswith("//") else ""
        for chaine in _CHAINE_JS.findall(code):
            texte = chaine[1:-1]
            if texte == "use strict" or re.search(r"[<>=\[\]{}]", texte) or not phrase(texte):
                continue
            if re.search(r"[À-ÖØ-öø-ÿŒœ]", texte) or re.search(r"[A-Za-z]{2,} +[A-Za-z]{2,}", texte):
                trouves.append(Texte(fichier, numero, "js", texte.strip(), numero))
    return trouves


# ---------------------------------------------------------------- inventaire

def fichiers(racine: Path = ROOT) -> list[str]:
    """Tous les fichiers inventoriés, en chemins relatifs à la racine."""
    chemins = [p for p in (racine / GABARITS).rglob("*.html")]
    chemins += [p for p in (racine / PYTHON).rglob("*.py") if "__pycache__" not in p.parts]
    chemins += list((racine / SCRIPTS_JS).glob("*.js"))
    noms = sorted(p.relative_to(racine).as_posix() for p in chemins)
    return [nom for nom in noms if not nom.startswith(HORS_INVENTAIRE) and not nom.endswith(".min.js")]


def inventorier(racine: Path = ROOT, chemins: list[str] | None = None) -> dict[str, list[Texte]]:
    """{fichier: textes en dur} pour les fichiers donnés (défaut : tous). Un fichier absent rend None."""
    resultat: dict[str, list[Texte]] = {}
    for nom in chemins if chemins is not None else fichiers(racine):
        chemin = racine / nom
        if not chemin.is_file():
            resultat[nom] = None   # type: ignore[assignment]
            continue
        source = chemin.read_text(encoding="utf-8", errors="replace")
        if nom.endswith(".py"):
            resultat[nom] = python(source, nom)
        elif nom.endswith(".js"):
            resultat[nom] = javascript(source, nom)
        else:
            resultat[nom] = gabarit(source, nom)
    return resultat


def controler(racine: Path = ROOT) -> list[str]:
    """Fautes des fichiers déclarés traduits : une ligne par texte en dur (ou par fichier disparu)."""
    fautes = []
    for nom, textes in inventorier(racine, list(TRADUITS)).items():
        if textes is None:
            fautes.append(f"{nom} : déclaré traduit, mais le fichier n'existe pas")
            continue
        fautes += [f"{nom}:{x.ligne} [{x.sorte}] « {x.valeur} »" for x in textes]
    return fautes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inventaire des textes visibles écrits en dur.")
    ap.add_argument("chemins", nargs="*", help="fichiers à inventorier (défaut : tous)")
    ap.add_argument("--racine", type=Path, default=ROOT, help="racine du dépôt")
    ap.add_argument("--resume", action="store_true", help="le nombre de textes par fichier seulement")
    ap.add_argument("--declares", action="store_true", help="les seuls fichiers déclarés traduits")
    args = ap.parse_args(argv)
    chemins = [c.replace("\\", "/") for c in args.chemins] or (list(TRADUITS) if args.declares else None)
    resultat = inventorier(args.racine, chemins)
    if not args.resume:
        for nom, textes in resultat.items():
            if not textes:
                continue
            print(f"{nom} — {len(textes)} texte(s) en dur")
            for x in textes:
                print(f"  {x.ligne:>4}  {x.sorte:<9} « {x.valeur} »")
        print()
    print("Textes en dur par fichier")
    total = 0
    for nom, textes in resultat.items():
        if textes is None:
            print(f"  {'absent':>6}  {nom}")
        elif textes or nom in TRADUITS:
            print(f"  {len(textes):>6}  {nom}{'   (déclaré traduit)' if nom in TRADUITS else ''}")
            total += len(textes)
    en_faute = [nom for nom in TRADUITS if nom in resultat and (resultat[nom] is None or resultat[nom])]
    pleins = sum(1 for textes in resultat.values() if textes)
    print(f"Total : {total} texte(s) en dur dans {pleins} fichier(s) sur {len(resultat)} lus ; "
          f"{len(TRADUITS)} fichier(s) déclaré(s) traduit(s), dont {len(en_faute)} en faute")
    for nom in en_faute:
        print(f"FAUTE  {nom} est déclaré traduit et contient encore du texte en dur")
    return 1 if en_faute else 0


if __name__ == "__main__":
    raise SystemExit(main())
