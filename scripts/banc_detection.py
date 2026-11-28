"""Banc d'essai de la détection : les moments trouvés par la production (signaux du son, de l'image et du chat,
puis juge) comparés aux « moments de parole » (transcription entière lue par le modèle : voilaclip/media/parole.py).

    python -m scripts.banc_detection DOSSIER [--jeu Trackmania] [--langue fr] [--n 15]

DOSSIER contient `audio.wav` (le son de la vidéo, 16 kHz mono) et `prod.json` (moments de la production et chat,
exportés de la base). Écrit `mots-<moteur>.json` (transcription entière, gardée pour les passages suivants) et
`banc-detection.json` (les deux listes, leurs correspondances, durées et coûts). Aucune base n'est touchée.
Moteur de transcription : TRANSCRIBE_BACKEND (et WHISPER_LOCAL_MODEL pour un moteur local).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

PRIX_MINUTE_USD = 0.006    # transcription par la passerelle (tarif public du modèle de transcription)
PRIX_JETONS_USD = {"prompt_tokens": 0.25e-6, "completion_tokens": 2.0e-6}   # ordre de grandeur, à recaler


def _pcm(wav: Path) -> tuple[np.ndarray, float]:
    with wave.open(str(wav), "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, "WAV 16 kHz mono attendu"
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return data, len(data) / 16000


def correspond(m: dict, autres: list[dict]) -> int | None:
    """Indice du moment de `autres` qui couvre le même passage (30 % du plus court, ou pics à moins de 15 s)."""
    for i, o in enumerate(autres):
        inter = min(m["end"], o["end"]) - max(m["start"], o["start"])
        if inter > 0.3 * min(m["end"] - m["start"], o["end"] - o["start"]) or abs(m["peak"] - o["peak"]) < 15:
            return i
    return None


def _h(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("dossier", type=Path)
    p.add_argument("--jeu", default="Autre jeu")
    p.add_argument("--langue", default="fr")
    p.add_argument("--n", type=int, default=15)
    a = p.parse_args()
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="banc-"))
    from voilaclip import config
    config.reload_settings()
    from voilaclip.media import parole, transcribe
    transcribe._noter_minutes = lambda *_a, **_k: None
    jetons: list[dict] = []
    parole._noter_jetons = lambda _appel, payload, _modele: jetons.append(dict(payload.get("usage") or {}))

    prod = json.loads((a.dossier / "prod.json").read_text(encoding="utf-8"))
    chat = [(float(c["t"]), c["texte"]) for c in (prod.get("chat") or [])]
    prod_moments = prod.get("moments") or []
    pcm, duree = _pcm(a.dossier / "audio.wav")
    moteur = config.settings.transcribe_backend + (
        f"_{config.settings.whisper_local_model}" if config.settings.transcribe_backend != "gateway" else "")

    cache = a.dossier / f"mots-{moteur}.json"
    t0 = time.perf_counter()
    if cache.exists():
        mots, t_transcription = json.loads(cache.read_text(encoding="utf-8")), None
    else:
        with tempfile.TemporaryDirectory() as d:
            mots = parole.transcrire_tout(pcm, duree, a.langue, Path(d))
        t_transcription = round(time.perf_counter() - t0, 1)
        cache.write_text(json.dumps(mots, ensure_ascii=False), encoding="utf-8")
    t1 = time.perf_counter()
    moments = parole.proposer(a.jeu, mots, chat, duree, langue=a.langue, n=a.n)
    t_modele = round(time.perf_counter() - t1, 1)

    for m in moments:
        m["prod"] = correspond(m, prod_moments)
    for m in prod_moments:
        m["parole"] = correspond(m, moments)
    cout_transcription = duree / 60 * PRIX_MINUTE_USD if config.settings.transcribe_backend == "gateway" else 0.0
    cout_modele = sum(u.get(k, 0) * prix for u in jetons for k, prix in PRIX_JETONS_USD.items())
    bilan = {"duree_video_s": round(duree), "mots": len(mots), "moteur": moteur,
             "transcription_s": t_transcription, "modele_s": t_modele, "appels_modele": len(jetons),
             "jetons": {k: sum(u.get(k, 0) for u in jetons) for k in ("prompt_tokens", "completion_tokens")},
             "cout_usd": {"transcription": round(cout_transcription, 3), "modele": round(cout_modele, 4)},
             "parole": moments, "production": prod_moments,
             "communs": sum(1 for m in moments if m["prod"] is not None),
             "parole_seuls": sum(1 for m in moments if m["prod"] is None),
             "production_seuls": sum(1 for m in prod_moments if m["parole"] is None)}
    (a.dossier / "banc-detection.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"vidéo {_h(duree)} | {len(mots)} mots ({moteur}) | transcription {t_transcription} s | modèle {t_modele} s "
          f"({len(jetons)} appels, {bilan['jetons']}) | coût ≈ {bilan['cout_usd']} $")
    print(f"communs {bilan['communs']} | parole seulement {bilan['parole_seuls']} | "
          f"production seulement {bilan['production_seuls']}")
    print("\n--- moments de parole")
    for m in moments:
        avec = f"= prod #{m['prod']}" if m["prod"] is not None else "NOUVEAU"
        print(f"{_h(m['start'])}-{_h(m['end'])} | {m['potentiel']} | {m['classe']:<10} | {avec:<10} | {m['titre']}"
              f"\n      « {m['citation']} » — {m['raison']}")
    print("\n--- moments de la production")
    for i, m in enumerate(prod_moments):
        avec = f"= parole #{m['parole']}" if m["parole"] is not None else "-"
        print(f"#{i} {_h(m['start'])}-{_h(m['end'])} | {m['potentiel']} | {m['classe'] or '':<10} | {avec:<11} | "
              f"{m['titre']} — {m['description']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
