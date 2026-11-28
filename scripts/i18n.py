"""Contrôle des dictionnaires de langue (voilaclip/web/locales).

    python -m scripts.i18n verifier             # code de sortie 1 s'il manque quelque chose
    python -m scripts.i18n verifier --strict    # les avertissements comptent aussi
    python -m scripts.i18n verifier --langues fr,en   # seulement ces langues (traduction en cours)

Erreurs : clé utilisée dans un gabarit ou dans le code mais absente du français ; clé française
absente d'une langue où son espace de noms l'exige (les six langues pour commun, site et courriel ;
fr et en pour app ; fr pour admin) ; clé inconnue du français ; valeur vide ; paramètres `{x}` qui
diffèrent d'une langue à l'autre ; pluriel incomplet ; fichier ou texte mal formé.
Avertissements : clé jamais utilisée ; balise HTML dans une clé sans suffixe `_html` ; clé de
pluriel appelée par `t()`.

L'outil lit les appels `t("…")` et `tn("…")` des fichiers Python et des gabarits. Une clé calculée
(`t("app.statut." ~ statut)`, `t(f"app.statut.{statut}")`) vaut pour toutes les clés de son
préfixe. Pour un usage qu'il ne peut pas voir, écrire dans le fichier un commentaire
`# i18n: app.statut.*` (Python) ou `{# i18n: app.statut.* #}` (gabarit).
"""
from __future__ import annotations

import argparse
import ast
import io
import re
import sys
import tokenize
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from voilaclip import i18n

SOURCES = ("voilaclip", "scripts")
TEMPLATES = (".html", ".txt", ".xml", ".jinja", ".j2")
_KEY = re.compile(rf"^(?:{'|'.join(i18n.NAMESPACES)})(?:\.[a-z0-9_]+)+$")
_DOTTED = re.compile(r"^[a-z0-9_]+(?:\.[a-z0-9_]*)+$")
_CALL = re.compile(r"""(?<!\w)(tn?)\(\s*(["'])([^"'\n]*)\2\s*([~+]?)""")
_LITERAL = re.compile(r"""(["'])([a-z0-9_.]+)\1""")
_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
_MARK = re.compile(r"i18n\s*:\s*((?:[a-z0-9_]+\.)+)\*")
_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")


@dataclass
class Usage:
    """Ce que le code et les gabarits demandent aux dictionnaires."""

    exact: dict[str, list[str]] = field(default_factory=dict)      # clé → endroits (fichier:ligne)
    prefixes: dict[str, list[str]] = field(default_factory=dict)   # préfixe d'une clé calculée → endroits
    by_t: set[str] = field(default_factory=set)                    # clés appelées par t()
    mentioned: set[str] = field(default_factory=set)               # littéraux qui ont la forme d'une clé

    def call(self, function: str, literal: str, computed: bool, where: str) -> None:
        if not _DOTTED.match(literal):
            return
        if computed or literal.endswith("."):
            self.prefixes.setdefault(literal[:literal.rfind(".") + 1], []).append(where)
            return
        self.exact.setdefault(literal, []).append(where)
        if function == "t":
            self.by_t.add(literal)

    def mark(self, comments: str, where: str) -> None:
        """Commentaire `i18n: prefixe.*` : les clés de ce préfixe servent, même si l'outil ne voit pas où."""
        for match in _MARK.finditer(comments):
            self.prefixes.setdefault(match[1], []).append(where)

    def uses(self, key: str) -> bool:
        return key in self.exact or key in self.mentioned or any(key.startswith(p) for p in self.prefixes)


def _scan_python(text: str, usage: Usage, name: str) -> None:
    try:
        tree = ast.parse(text)
        comments = [token.string for token in tokenize.generate_tokens(io.StringIO(text).readline)
                    if token.type == tokenize.COMMENT]
    except (SyntaxError, tokenize.TokenError):
        return
    usage.mark(" ".join(comments), name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _KEY.match(node.value):
            usage.mentioned.add(node.value)
        if not isinstance(node, ast.Call):
            continue
        function = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if function not in ("t", "tn"):
            continue
        arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "key"), None)
        computed = False
        if isinstance(arg, ast.JoinedStr):       # f"app.statut.{x}" : le début fixe sert de préfixe
            arg, computed = (arg.values[0] if arg.values else None), True
        while isinstance(arg, ast.BinOp):        # "app.statut." + x
            arg, computed = arg.left, True
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            usage.call(function, arg.value, computed, f"{name}:{node.lineno}")


def _scan_template(text: str, usage: Usage, name: str) -> None:
    usage.mark(" ".join(_COMMENT.findall(text)), name)
    clean = _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    for match in _CALL.finditer(clean):
        line = clean.count("\n", 0, match.start()) + 1
        usage.call(match[1], match[3], bool(match[4]), f"{name}:{line}")
    usage.mentioned.update(m[2] for m in _LITERAL.finditer(clean) if _KEY.match(m[2]))


def scan(racine: Path) -> Usage:
    """Lit les fichiers Python et les gabarits de `voilaclip/` et de `scripts/`."""
    usage = Usage()
    for source in SOURCES:
        for path in sorted((racine / source).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix not in (".py", *TEMPLATES):
                continue
            name = path.relative_to(racine).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".py":
                _scan_python(text, usage, name)
            else:
                _scan_template(text, usage, name)
    return usage


def _texts(value: object) -> list[str]:
    return list(value.values()) if isinstance(value, dict) else [str(value)]


def _params(value: object) -> set[str] | None:
    """Paramètres d'un texte (ou de toutes les formes d'un pluriel) ; None s'il est mal formé."""
    names: set[str] = set()
    for text in _texts(value):
        found = i18n.placeholders(text)
        if found is None:
            return None
        names |= found
    return names


def _show(names: set[str]) -> str:
    return "{" + ", ".join(sorted(names)) + "}"


def check(racine: Path = ROOT, langues: tuple[str, ...] | None = None) -> tuple[list[str], list[str], str]:
    """Rend (erreurs, avertissements, résumé). `langues` borne le contrôle à ces langues (les autres
    sont en cours de traduction : leurs clés manquantes ne comptent pas) ; par défaut, les six."""
    voulues = tuple(lang for lang in i18n.LANGS if langues is None or lang in langues)
    catalogs, errors = i18n.read_catalogs(racine / "voilaclip" / "web" / "locales")
    warnings: list[str] = []
    fr = catalogs[i18n.DEFAULT_LANG]
    usage = scan(racine)

    for key, places in sorted(usage.exact.items()):
        if key not in fr:
            more = f" et {len(places) - 1} autre(s)" if len(places) > 1 else ""
            errors.append(f"clé utilisée mais absente du français : {key} ({places[0]}{more})")
    for prefix, places in sorted(usage.prefixes.items()):
        if not any(key.startswith(prefix) for key in fr):
            errors.append(f"aucune clé française sous le préfixe utilisé « {prefix}* » ({places[0]})")

    for key in sorted(fr):
        for lang in i18n.NAMESPACES.get(key.split(".", 1)[0], i18n.LANGS):
            if lang in voulues and key not in catalogs[lang]:
                errors.append(f"clé absente en « {lang} » : {key}")
    for lang in voulues:
        for key, value in sorted(catalogs[lang].items()):
            if lang != i18n.DEFAULT_LANG and key not in fr:
                errors.append(f"clé de « {lang} » inconnue du français : {key}")
            if any(not text.strip() for text in _texts(value)):
                errors.append(f"valeur vide en « {lang} » : {key}")
            if isinstance(value, dict) and not ("un" in value and "autres" in value):
                errors.append(f"pluriel incomplet en « {lang} » : {key} (formes « un » et « autres » attendues)")
            names = _params(value)
            if names is None:
                errors.append(f"texte mal formé en « {lang} » : {key} (accolades : des paramètres {{nom}} simples "
                              "seulement, « {{ » pour une accolade)")
                continue
            reserved = names & set(i18n.RESERVED_PARAMS)
            if reserved:
                errors.append(f"paramètre réservé en « {lang} » : {key} {_show(reserved)}")
            if key in fr and lang != i18n.DEFAULT_LANG:
                if isinstance(value, dict) != isinstance(fr[key], dict):
                    errors.append(f"« {key} » est un pluriel dans une langue et un texte dans l'autre (fr, {lang})")
                expected = _params(fr[key])
                if expected is not None and expected != names:
                    errors.append(f"paramètres différents pour « {key} » : fr {_show(expected)} ≠ {lang} {_show(names)}")
            if not key.endswith("_html") and any(_TAG.search(text) for text in _texts(value)):
                warnings.append(f"balise HTML en « {lang} » dans « {key} » : elle sera échappée (suffixe _html ?)")

    for key in sorted(fr):
        if not usage.uses(key):
            warnings.append(f"clé jamais utilisée : {key}")
        elif isinstance(fr[key], dict) and key in usage.by_t:
            warnings.append(f"clé de pluriel appelée par t() : {key} (utiliser tn)")

    used = sum(1 for key in fr if usage.uses(key))
    summary = (f"i18n : {len(fr)} clé(s) en français, {len(voulues)} langues, {used} clé(s) utilisée(s) — "
               f"{len(errors)} erreur(s), {len(warnings)} avertissement(s)")
    return errors, warnings, summary


def verifier(racine: Path = ROOT, strict: bool = False, out: Callable[[str], None] = print,
             langues: tuple[str, ...] | None = None) -> int:
    errors, warnings, summary = check(racine, langues)
    for line in errors:
        out(f"ERREUR  {line}")
    for line in warnings:
        out(f"AVERT.  {line}")
    out(summary)
    return 1 if errors or (strict and warnings) else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Contrôle des dictionnaires de langue.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verifier", help="clés manquantes, vides, mal formées, jamais utilisées")
    v.add_argument("--racine", type=Path, default=ROOT, help="racine du dépôt à contrôler")
    v.add_argument("--strict", action="store_true", help="un avertissement fait aussi échouer")
    v.add_argument("--langues", default="", help="ne contrôler que ces langues, séparées par des virgules "
                   "(défaut : les six ; « ecrites » : celles de i18n.LANGUES_ECRITES)")
    args = ap.parse_args(argv)
    if args.langues.strip() == "ecrites":
        langues: tuple[str, ...] | None = i18n.LANGUES_ECRITES
    else:
        langues = tuple(code.strip() for code in args.langues.split(",") if code.strip()) or None
    return verifier(args.racine, args.strict, langues=langues)


if __name__ == "__main__":
    raise SystemExit(main())
