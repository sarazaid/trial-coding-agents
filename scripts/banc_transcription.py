"""Banc d'essai de la transcription : la même vidéo passée par plusieurs moteurs, avec le code de production
(`voilaclip.media.transcribe`, mêmes réglages, même nettoyage des mots).

    python -m scripts.banc_transcription VIDEO [--debut S] [--fin S] [--langue fr]
        [--moteur gateway] [--moteur faster_whisper:small] [--moteur faster_whisper:large-v3-turbo] [--sortie DOSSIER]
        [--vocabulaire "Live de SuKoPlay sur Trackmania. Mots : Kacky, bump, stab."]

Pour chaque moteur : durée de calcul, nombre de mots, texte, et les mots horodatés dans `DOSSIER/<moteur>.json`.
La passerelle se règle par OPENAI_BASE_URL / OPENAI_API_KEY / TRANSCRIBE_MODEL (jamais la clé de production pour
un essai) ; `faster_whisper` demande le paquet facultatif du même nom. Rien n'est écrit dans une base : la mesure
de l'usage (`mesure.record_usage`) est coupée pour le banc.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def _wav(video: Path, debut: float, fin: float | None, dossier: Path) -> Path:
    wav = dossier / "banc.wav"
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(debut)]
    if fin is not None:
        cmd += ["-to", str(fin)]
    cmd += ["-i", str(video), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)]
    subprocess.run(cmd, check=True)
    return wav


def lancer(moteur: str, wav: Path, langue: str, vocabulaire: str = "") -> dict:
    nom, _, modele = moteur.partition(":")
    os.environ["TRANSCRIBE_BACKEND"] = nom
    if modele:
        os.environ["WHISPER_LOCAL_MODEL"] = modele
    os.environ["WHISPER_REPLI_PASSERELLE"] = "0"   # un moteur local en panne est noté en panne, pas remplacé
    from voilaclip import config
    config.reload_settings()
    from voilaclip.media import transcribe
    transcribe._fw.clear()               # un modèle local par moteur essayé, sans la panne d'un autre
    transcribe._fw_panne.clear()
    transcribe._noter_minutes = lambda *_a, **_k: None
    t0 = time.perf_counter()
    try:
        with transcribe.contexte(vocabulaire):
            mots = transcribe.transcribe(wav, langue)
        erreur = ""
    except Exception as exc:   # un moteur en panne n'arrête pas le banc
        mots, erreur = [], f"{type(exc).__name__}: {exc}"[:300]
    return {"moteur": moteur, "secondes": round(time.perf_counter() - t0, 2), "mots": mots, "erreur": erreur,
            "texte": transcribe.text_of(mots)}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("video", type=Path)
    p.add_argument("--debut", type=float, default=0.0)
    p.add_argument("--fin", type=float)
    p.add_argument("--langue", default="fr")
    p.add_argument("--moteur", action="append", dest="moteurs")
    p.add_argument("--sortie", type=Path)
    p.add_argument("--vocabulaire", default="", help="contexte donné au moteur (nom du streamer, jeu, mots)")
    a = p.parse_args()
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="banc-"))
    with tempfile.TemporaryDirectory() as d:
        wav = _wav(a.video, a.debut, a.fin, Path(d))
        resultats = [lancer(m, wav, a.langue, a.vocabulaire) for m in (a.moteurs or ["gateway"])]
    for r in resultats:
        print(f"\n=== {r['moteur']} : {r['secondes']} s de calcul, {len(r['mots'])} mots"
              + (f" | ERREUR {r['erreur']}" if r["erreur"] else ""))
        print(r["texte"])
        if a.sortie:
            a.sortie.mkdir(parents=True, exist_ok=True)
            (a.sortie / f"{r['moteur'].replace(':', '_')}{'-vocab' if a.vocabulaire else ''}.json").write_text(
                json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if all(not r["erreur"] for r in resultats) else 1


if __name__ == "__main__":
    sys.exit(main())
