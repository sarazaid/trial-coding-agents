"""Essai du recalage des bornes sur de vrais moments de production (son réel, mots réels).

    python -m scripts.essai_bornes                      # dossier /srv/cache/vc-recette
    python -m scripts.essai_bornes --dossier D --ecouter data/coupe/ecoute
    python -m scripts.essai_bornes --transcrire         # redemande les mots à la passerelle (clé d'ESSAI)

Le dossier contient `prod-dump.json` (sources → moments → transcript) et, par moment, un extrait
16 kHz mono `<8 premiers caractères de l'id>-debut<décalage>.wav`. Pour chaque moment, le script suit
le même chemin que `pipeline.recaler_moment` : il écoute la voix autour des bornes, prend la
transcription connue si elle suffit, sinon celle de la passerelle pour le passage élargi (réponse
gardée dans `<dossier>/passerelle/`, pour rejouer l'essai sans clé), remet les mots sur la voix et
recale. Il affiche l'ancienne et la nouvelle borne, les mots autour et le niveau de la voix à la coupe.

Sans le dossier, il ne fait rien (les données ne sont pas dans le dépôt).
"""
from __future__ import annotations

import argparse
import json
import wave
from pathlib import Path

import numpy as np

from voilaclip.media import audio, bornes, render, transcribe

DOSSIER = Path("/srv/cache/vc-recette")
SR = 16000


def charger(dossier: Path) -> list[dict]:
    """Moments du dossier, chacun avec son extrait de son (`pcm`), l'instant où il commence (`origine`)
    et la durée de sa source."""
    dump = json.loads((dossier / "prod-dump.json").read_text(encoding="utf-8"))
    out = []
    for source in dump["sources"]:
        for m in source["moments"]:
            found = sorted(dossier.glob(f"{m['id'][:8]}-debut*.wav"))
            if not found:
                continue
            with wave.open(str(found[0])) as w:
                pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            out.append({**m, "pcm": pcm, "origine": float(found[0].stem.split("-debut")[1]),
                        "duree_source": float(source["duree"]), "titre": source.get("titre", "")})
    return out


def mots_passerelle(dossier: Path, m: dict, a: float, b: float, transcrire: bool) -> list[dict] | None:
    """Mots de la passerelle pour [a, b] : réponse gardée, ou demandée si `transcrire`."""
    cache = dossier / "passerelle" / f"{m['id'][:8]}-{a:.2f}-{b:.2f}.json"
    if not cache.exists():
        if not transcrire:
            return None
        cache.parent.mkdir(parents=True, exist_ok=True)
        wav = audio.write_wav(m["pcm"], a - m["origine"], b - m["origine"], cache.with_suffix(".wav"))
        try:
            cache.write_text(json.dumps(transcribe.gateway_payload(wav), ensure_ascii=False), encoding="utf-8")
        finally:
            wav.unlink(missing_ok=True)
    payload = json.loads(cache.read_text(encoding="utf-8"))
    return transcribe.offset(transcribe.clean_words(transcribe.words_from_response(payload), b - a), a)


def recaler(m: dict, dossier: Path = DOSSIER, transcrire: bool = False) -> dict:
    """Un moment, comme `pipeline.recaler_moment` le traiterait. Rend le recalage, la voix et les mots."""
    a, b = bornes.window(m["start"], m["end"], m["duree_source"])
    a, b = max(a, m["origine"]), min(b, m["origine"] + len(m["pcm"]) / SR)
    voice = bornes.listen(m["pcm"], a, b, pcm_origin=m["origine"])
    words, origine_mots = list(m.get("transcript") or []), "connue"
    if not bornes.covers(words, voice):
        fresh = mots_passerelle(dossier, m, a, b, transcrire)
        if fresh is not None:
            words, origine_mots = fresh, "refaite"
        else:
            origine_mots = "connue, trop courte (pas de réponse de la passerelle en cache)"
    fit, words = bornes.recaler_voix(m["start"], m["end"], m["peak"], words, voice, duration=m["duree_source"])
    return {"fit": fit, "voice": voice, "words": words, "transcription": origine_mots}


def _autour(words: list[dict], t: float, avant: int = 4, apres: int = 5) -> str:
    before = [w["w"] for w in words if w["e"] <= t + 1e-6][-avant:]
    after = [w["w"] for w in words if w["s"] >= t - 1e-6][:apres]
    cut = [w["w"] for w in words if w["s"] + 1e-6 < t < w["e"] - 1e-6]
    middle = f" [{cut[0]}] " if cut else " | "
    return "… " + " ".join(before) + middle + " ".join(after) + " …"


def _etat(voice: bornes.Voice, t: float) -> str:
    level = voice.level_at(t)
    if level is None:
        return "hors de l'extrait"
    i = min(max(0, round((t - voice.t0) / bornes.HOP)), len(voice.active) - 1)
    return f"{'silence' if not voice.active[i] else 'creux' if level <= -20 else 'DANS LA VOIX'} ({level:+.0f} dB)"


def ecouter(m: dict, fit: bornes.Recalage, dossier: Path) -> None:
    """Quatre extraits de 3 s à écouter : le début et la fin, avant et après le recalage (avec les
    fondus du montage)."""
    dossier.mkdir(parents=True, exist_ok=True)

    def ecrire(nom: str, a: float, b: float) -> None:
        i, j = int((a - m["origine"]) * SR), int((b - m["origine"]) * SR)
        x = m["pcm"][max(0, i):max(0, j)].astype(np.float32)
        n_in, n_out = int(render.FADE_IN * SR), int(render.FADE_OUT * SR)
        if len(x) > n_in + n_out:
            x[:n_in] *= np.linspace(0, 1, n_in)
            x[-n_out:] *= np.linspace(1, 0, n_out)
        with wave.open(str(dossier / f"{m['id'][:8]}-{nom}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(x.astype(np.int16).tobytes())
    ecrire("debut-avant", m["start"], m["start"] + 3)
    ecrire("debut-apres", fit.start, fit.start + 3)
    ecrire("fin-avant", m["end"] - 3, m["end"])
    ecrire("fin-apres", fit.end - 3, fit.end)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dossier", type=Path, default=DOSSIER)
    ap.add_argument("--transcrire", action="store_true", help="demander à la passerelle les mots qui manquent")
    ap.add_argument("--ecouter", type=Path, help="dossier où écrire les extraits à écouter (avant et après)")
    args = ap.parse_args()
    if not (args.dossier / "prod-dump.json").exists():
        print(f"Dossier {args.dossier} absent : essai sauté (les données réelles ne sont pas dans le dépôt).")
        return 0
    lignes = []
    for m in charger(args.dossier):
        r = recaler(m, args.dossier, args.transcrire)
        fit, voice, words = r["fit"], r["voice"], r["words"]
        inside = bornes.clip_words(words, fit.start, fit.end)
        print("=" * 118)
        print(f"moment {m['id'][:8]}  « {m['titre']} »  pic {m['peak']:.1f} s  transcription : {r['transcription']}")
        print(f"  DÉBUT {m['start']:9.2f} → {fit.start:9.2f} ({fit.start - m['start']:+.2f} s, {fit.debut})")
        print(f"        avant : {_etat(voice, m['start'])}   {_autour(words, m['start'])}")
        print(f"        après : {_etat(voice, fit.start)}   {_autour(words, fit.start)}")
        print(f"  FIN   {m['end']:9.2f} → {fit.end:9.2f} ({fit.end - m['end']:+.2f} s, {fit.fin})")
        print(f"        avant : {_etat(voice, m['end'])}   {_autour(words, m['end'])}")
        print(f"        après : {_etat(voice, fit.end)}   {_autour(words, fit.end)}")
        if inside:
            print(f"  sous-titres : premier mot « {inside[0]['w']} » à {inside[0]['s'] - fit.start:.2f} s du début ; "
                  f"dernier mot « {inside[-1]['w']} » fini {fit.end - inside[-1]['e']:.2f} s avant la fin ; "
                  f"durée {fit.end - fit.start:.2f} s (avant {m['end'] - m['start']:.2f} s)")
        lignes.append(f"| {m['id'][:8]} | {m['start']:.2f} → {fit.start:.2f} ({fit.debut}) | {_etat(voice, m['start'])} → "
                      f"{_etat(voice, fit.start)} | {m['end']:.2f} → {fit.end:.2f} ({fit.fin}) | {_etat(voice, m['end'])} → "
                      f"{_etat(voice, fit.end)} | « {fit.first_word} » … « {fit.last_word} » |")
        if args.ecouter:
            ecouter(m, fit, args.ecouter)
    print("=" * 118)
    print("| moment | début (s) | voix au début : avant → après | fin (s) | voix à la fin : avant → après | premier … dernier mot |")
    print("| --- | --- | --- | --- | --- | --- |")
    print("\n".join(lignes))
    print("(niveau de la voix à la coupe, en dB par rapport à son niveau habituel dans l'extrait)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
