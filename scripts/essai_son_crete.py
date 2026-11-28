"""Contrôle rapide de la crête après le mélange de la musique, sur les shorts « sans son » déjà fabriqués par
`python -m scripts.essai_son mesure` (data/essai-son/). Aucun nouveau montage : seulement `musique.poser`.

    python -m scripts.essai_son_crete
"""
from __future__ import annotations

import os
import sys

from scripts import essai_son


def main() -> int:
    os.environ.update(DATA_DIR=str(essai_son.SORTIE / "donnees"), VOILACLIP_ENV="test")
    from voilaclip import config
    from voilaclip.media import musique
    config.reload_settings()
    for nom in ("voix-seule", "voix-et-jeu-fort", "sans-voix"):
        court = essai_son.SORTIE / f"short-{nom}-sans-son.mp4"
        travail = essai_son.SORTIE / f"crete-{nom}"
        travail.mkdir(exist_ok=True)
        duree = len(essai_son.pcm_de(court)) / essai_son.SR
        out = travail / "mix.mp4"
        musique.poser(court, out, musique.piste(musique.chemin("echec"), duree, "haut"), travail)
        print(f"[crete] {nom:<17} volume haut, limiteur {musique.LIMITE} : {essai_son.ebur128(out)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
