"""Télécharge les modèles d'expression (trop lourds pour le dépôt) et vérifie leur empreinte.

    python -m scripts.telecharger_modeles

Appelé aussi par le Dockerfile. Un fichier dont l'empreinte ne correspond pas est supprimé.
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

DEST = Path(__file__).resolve().parent.parent / "voilaclip" / "assets" / "models"
MODELES = {
    "emotion-ferplus-8.onnx": (
        "https://github.com/onnx/models/raw/main/validated/vision/body_analysis/emotion_ferplus/model/"
        "emotion-ferplus-8.onnx",
        "a2a2ba6a335a3b29c21acb6272f962bd3d47f84952aaffa03b60986e04efa61c"),
    # L'émotion de la voix (voice-emotion-wav2vec2-q4.onnx, 90 Mo) n'est plus téléchargée depuis le 21/11/2026 :
    # voilaclip/assets/models/LICENCES.md dit pourquoi.
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    errors = 0
    for name, (url, digest) in MODELES.items():
        target = DEST / name
        if target.exists() and sha256(target) == digest:
            print(f"{name} : déjà là")
            continue
        print(f"{name} : téléchargement…", flush=True)
        tmp = target.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        if sha256(tmp) != digest:
            tmp.unlink(missing_ok=True)
            print(f"{name} : empreinte inattendue, fichier supprimé", file=sys.stderr)
            errors += 1
            continue
        tmp.replace(target)
        print(f"{name} : ok")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
