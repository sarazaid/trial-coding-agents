"""Mots jamais cités en public : fournisseurs, outils et modèles (voilaclip-dev/LISEZMOI.md §5).

Des motifs précis, cherchés en MOTS ENTIERS, valables dans les six langues du site : la liste d'origine
cherchait des sous-chaînes, et « luna » (la lune, en espagnol et en italien) ou les trois lettres « gpt »
au milieu d'un identifiant auraient fait échouer une page traduite sans qu'aucun fournisseur n'y soit cité.

    from interdits import trouves
    assert trouves(html, "es") == []
"""
from __future__ import annotations

import re
import unicodedata


def _mot(motif: str) -> str:
    """Le motif en mot entier : ni lettre ni chiffre collés avant ou après."""
    return rf"(?<![a-z0-9])(?:{motif})(?![a-z0-9])"


# Noms propres : interdits dans toutes les langues.
PARTOUT: dict[str, str] = {
    "openai": _mot(r"open[\s-]?ai"),
    # GPT, GPT-5, gpt4, ChatGPT, gpt-5.6-luna ; pas les trois lettres au milieu d'un identifiant.
    "gpt": r"(?<![a-z0-9])(?:chat[\s-]?)?gpt(?![a-z])",
    # Whisper, whisper-large-v3 ; pas le verbe anglais conjugué (« whispers », « whispered »).
    "whisper": r"(?<![a-z0-9])whisper(?![a-z])",
    "litellm": _mot("litellm"),
    "rapidocr": _mot("rapidocr"),
    "yunet": _mot("yunet"),
    "opencv": _mot("opencv"),
    "ffmpeg": _mot("ffmpeg"),
    "zernio": _mot("zernio"),
    "onnx": _mot("onnx"),
    "anthropic": _mot("anthropic"),
    "hugging face": _mot(r"hugging[\s-]?face"),
    "yt-dlp": _mot("yt-dlp"),
    # Le modèle « luna », reconnaissable dans toute langue : suivi d'une version, accolé à « gpt », ou nommé
    # comme un modèle (« modèle Luna », « modelo Luna », « Modell Luna », « model Luna »).
    "luna (modèle)": (r"(?<![a-z0-9])luna[\s-]?\d|gpt[\w.\s-]{0,12}luna(?![a-z])"
                      r"|(?<![a-z])model(?:e|o|l|lo)?\s+luna(?![a-z0-9])"),
}
# « luna » seul est un mot courant en espagnol et en italien ; partout ailleurs, c'est le nom du modèle.
LUNE = ("es", "it")
HORS_LUNE: dict[str, str] = {"luna": _mot("luna")}


def _normal(texte: str) -> str:
    """Minuscules sans accents : les bornes de mot se lisent sur [a-z0-9]."""
    return "".join(c for c in unicodedata.normalize("NFKD", texte.lower()) if not unicodedata.combining(c))


def trouves(texte: str, lang: str = "fr", en_plus: dict[str, str] | None = None) -> list[str]:
    """Noms interdits présents dans `texte` (HTML complet ou phrase), écrit dans la langue `lang`.
    `en_plus` : motifs supplémentaires `{nom: expression régulière}` propres à un test."""
    motifs = {**PARTOUT, **({} if lang in LUNE else HORS_LUNE), **(en_plus or {})}
    normal = _normal(texte)
    return [nom for nom, motif in motifs.items() if re.search(motif, normal)]
