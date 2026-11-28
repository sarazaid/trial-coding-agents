"""Banc des détecteurs de moments : chaque détecteur propose ses K meilleurs moments d'une même vidéo, et le MÊME
juge (le modèle de la passerelle, texte seul : transcription entière + chat, sans images) note chacun. On compare
ce que chaque détecteur apporte, ce qu'il coûte, et ce qu'il trouve que les autres ratent.

    python -m scripts.banc_detecteurs DOSSIER [--jeu Trackmania] [--k 15] [--detecteur son] [--detecteur yamnet] …

DOSSIER : `audio.wav` (16 kHz mono), `prod.json` (moments de la production, chat), `mots-gateway.json` (la
transcription entière, écrite par scripts/banc_detection.py) et, s'il existe, `banc-detection.json` (les moments
de parole). Détecteurs :
- `production`  : les moments que la production a proposés (signaux + juge) ;
- `son`         : nos signaux du son seuls (volume, cri, rire : voilaclip/media/audio.py) ;
- `yamnet`      : événements sonores de YAMNet (rires, cris, explosions ; Apache 2.0), modèle TFLite ;
- `voix_en`     : émotion de la voix, modèle de la production (wav2vec2 anglais joué, ONNX q4), fenêtre glissante ;
- `emotion2vec` : émotion de la voix, emotion2vec+ base (multilingue ; licence FunASR), fenêtre glissante ;
- `chat`        : afflux du chat ;
- `parole`      : moments de parole (transcription entière lue par le modèle).
Écrit `banc-detecteurs.json`. Aucune base n'est touchée.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

SR = 16000
MODELES = Path(os.environ.get("BANC_MODELES", "/srv/cache/modeles-banc"))
ECART_MIN = 45.0          # deux moments d'un même détecteur sont à 45 s l'un de l'autre au moins


def _pcm(wav: Path) -> np.ndarray:
    with wave.open(str(wav), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def pics(courbe: np.ndarray, k: int, ecart: float = ECART_MIN, pas: float = 1.0) -> list[tuple[float, float]]:
    """Les k plus hauts sommets d'une courbe (un point toutes les `pas` secondes), à `ecart` secondes l'un de
    l'autre au moins : [(instant, valeur)]."""
    ordre = np.argsort(-courbe)
    out: list[tuple[float, float]] = []
    for i in ordre:
        t = float(i) * pas
        if courbe[i] <= 0:
            break
        if all(abs(t - u) >= ecart for u, _ in out):
            out.append((t, float(courbe[i])))
        if len(out) >= k:
            break
    return out


def fenetre(pic: float, duree: float) -> tuple[float, float]:
    """Fenêtre d'un short de réaction autour d'un pic (celle du mode Shorts : ≈ 30 s avant, 15 s après)."""
    return max(0.0, pic - 30.0), min(duree, pic + 15.0)


# ---------------------------------------------------------------- détecteurs

def d_son(pcm, duree, k, **_):
    from voilaclip.media import audio, scoring
    af = audio.analyze(pcm)
    signaux = af.as_signals()
    poids = scoring.weights_for(None)
    score, _ = scoring.combine(signaux, [], int(np.ceil(duree)), poids)
    return [(t, v) for t, v in pics(scoring.smooth(score, 3), k)]


YAMNET_GROUPES = {
    "rire": ("Laughter", "Baby laughter", "Giggle", "Snicker", "Belly laugh", "Chuckle, chortle"),
    "cri": ("Screaming", "Shout", "Yell", "Battle cry", "Children shouting", "Whoop", "Bellow"),
    "choc": ("Explosion", "Gunshot, gunfire", "Boom", "Crash", "Smash, crash", "Burst, pop"),
    "acclamation": ("Cheering", "Applause", "Crowd"),
}


def yamnet_courbes(pcm: np.ndarray) -> dict[str, np.ndarray]:
    """Score de chaque groupe, seconde par seconde (fenêtres de 0,975 s toutes les 0,5 s, max par seconde)."""
    from ai_edge_litert.interpreter import Interpreter
    with open(MODELES / "yamnet_class_map.csv", encoding="utf-8") as f:
        noms = [r["display_name"] for r in csv.DictReader(f)]
    idx = {g: [noms.index(n) for n in ns if n in noms] for g, ns in YAMNET_GROUPES.items()}
    it = Interpreter(str(MODELES / "yamnet.tflite"), num_threads=4)
    it.allocate_tensors()
    entree, sortie = it.get_input_details()[0]["index"], it.get_output_details()[0]["index"]
    x = pcm.astype(np.float32) / 32768.0
    n = int(np.ceil(len(x) / SR))
    out = {g: np.zeros(n) for g in idx}
    for debut in range(0, max(1, len(x) - 15600), SR // 2):
        seg = x[debut:debut + 15600]
        if len(seg) < 15600:
            break
        it.set_tensor(entree, seg)
        it.invoke()
        p = it.get_tensor(sortie)[0]
        s = min(n - 1, int((debut + 7800) / SR))
        for g, ii in idx.items():
            out[g][s] = max(out[g][s], float(p[ii].max()) if ii else 0.0)
    return out


def d_yamnet(pcm, duree, k, cache: dict, **_):
    c = yamnet_courbes(pcm)
    cache["yamnet"] = {g: v.round(3).tolist() for g, v in c.items()}
    from voilaclip.media import scoring
    score = np.maximum.reduce([c["rire"], c["cri"], 0.6 * c["choc"], 0.6 * c["acclamation"]])
    return pics(scoring.smooth(score, 3), k)


def _glissant(pcm, duree, fn, pas=5.0, larg=6.0) -> np.ndarray:
    n = int(duree // pas)
    out = np.zeros(n)
    for i in range(n):
        a = i * pas
        seg = pcm[int(a * SR):int(min(duree, a + larg) * SR)]
        if len(seg) < SR:
            continue
        f = seg.astype(np.float32) / 32768.0
        if float(np.sqrt(np.mean(f ** 2))) < 0.003:
            continue
        out[i] = fn(f)
    return out


def d_voix_en(pcm, duree, k, **_):
    from voilaclip.media import expressions
    if (MODELES / "voice-emotion-wav2vec2-q4.onnx").exists():   # copie du banc, hors du dépôt
        expressions.MODEL_DIR = MODELES
    sess = expressions._session("voice-emotion-wav2vec2-q4.onnx")
    if sess is None:
        raise RuntimeError("modèle d'émotion de la voix absent (scripts/telecharger_modeles.py)")
    nom = sess.get_inputs()[0].name

    def un(f):
        f = (f - f.mean()) / (f.std() + 1e-7)
        p = expressions._softmax(sess.run(None, {nom: f[None, :]})[0][0])
        return float(1.0 - p[1] - 0.5 * p[5])
    courbe = _glissant(pcm, duree, un)
    return [(t, v) for t, v in pics(courbe, k, pas=5.0)]


def d_emotion2vec(pcm, duree, k, cache: dict, **_):
    from funasr import AutoModel
    modele = AutoModel(model="iic/emotion2vec_plus_base", hub="hf", disable_update=True, disable_pbar=True)
    calmes = ("neutral", "other", "unknown", "<unk>")

    def un(f):
        r = modele.generate(f, granularity="utterance", extract_embedding=False, disable_pbar=True)[0]
        scores = dict(zip([str(x).split("/")[-1].lower() for x in r["labels"]], r["scores"], strict=False))
        return float(1.0 - sum(v for c, v in scores.items() if c in calmes) - 0.5 * scores.get("sad", 0.0))
    courbe = _glissant(pcm, duree, un)
    cache["emotion2vec"] = courbe.round(3).tolist()
    return [(t, v) for t, v in pics(courbe, k, pas=5.0)]


def d_chat(pcm, duree, k, chat, **_):
    from voilaclip.media import chat as c
    if not chat:
        return []
    sig = c.signal(chat, int(np.ceil(duree)), offset=6.0)
    courbe = np.maximum.reduce(list(sig.values()))
    return pics(courbe, k)


DETECTEURS = {"son": d_son, "yamnet": d_yamnet, "voix_en": d_voix_en, "emotion2vec": d_emotion2vec, "chat": d_chat}


# ---------------------------------------------------------------- le juge

def juger(jeu: str, mots: list[dict], chat: list[tuple[float, str]], m: dict) -> dict:
    from voilaclip.media import bornes, expressions, transcribe
    pic, a, b = m["peak"], m["start"], m["end"]
    proches = [txt for t, txt in chat if pic - 4 <= t - 6 <= pic + 10][:20]
    return expressions.juge(jeu, transcribe.text_of(mots, pic - 10, pic + 5), proches, [],
                            debut=transcribe.text_of(bornes.clip_words(mots, a, a + 3)),
                            fin=transcribe.text_of(bornes.clip_words(mots, b - 4, b)), langue="fr")


def _recouvre(m: dict, o: dict) -> bool:
    inter = min(m["end"], o["end"]) - max(m["start"], o["start"])
    return inter > 0.3 * min(m["end"] - m["start"], o["end"] - o["start"]) or abs(m["peak"] - o["peak"]) < 15


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("dossier", type=Path)
    p.add_argument("--jeu", default="Autre jeu")
    p.add_argument("--k", type=int, default=15)
    p.add_argument("--detecteur", action="append", dest="detecteurs")
    a = p.parse_args()
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="banc-"))
    from voilaclip import config
    config.reload_settings()
    from voilaclip.media import expressions
    expressions._noter_jetons = lambda *_a, **_k: None

    d = a.dossier
    prod = json.loads((d / "prod.json").read_text(encoding="utf-8"))
    chat = [(float(c["t"]), c["texte"]) for c in (prod.get("chat") or [])]
    mots = json.loads((d / "mots-gateway.json").read_text(encoding="utf-8"))
    pcm = _pcm(d / "audio.wav")
    duree = len(pcm) / SR
    cache: dict = {}
    listes: dict[str, list[dict]] = {}
    temps: dict[str, float] = {}
    listes["production"] = [{"peak": m["peak"], "start": m["start"], "end": m["end"]} for m in prod["moments"]][:a.k]
    if (d / "banc-detection.json").exists():
        parole = json.loads((d / "banc-detection.json").read_text(encoding="utf-8"))
        listes["parole"] = [{"peak": m["peak"], "start": m["start"], "end": m["end"], "titre": m["titre"]}
                            for m in parole["parole"]][:a.k]
        temps["parole"] = parole.get("modele_s") or 0.0
    for nom in a.detecteurs or list(DETECTEURS):
        t0 = time.perf_counter()
        try:
            trouves = DETECTEURS[nom](pcm, duree, a.k, cache=cache, chat=chat)
        except Exception as exc:   # un détecteur en panne n'arrête pas le banc
            print(f"{nom} : en panne ({type(exc).__name__}: {exc})"[:300])
            continue
        temps[nom] = round(time.perf_counter() - t0, 1)
        listes[nom] = [{"peak": round(t, 1), "start": fenetre(t, duree)[0], "end": fenetre(t, duree)[1],
                        "valeur": round(v, 3)} for t, v in trouves]
        print(f"{nom} : {len(listes[nom])} moments en {temps[nom]} s", flush=True)

    # Le même juge pour tous ; un moment proposé par plusieurs détecteurs n'est jugé qu'une fois.
    from concurrent.futures import ThreadPoolExecutor
    uniques: list[dict] = []
    for nom, ms in listes.items():
        for m in ms:
            deja = next((u for u in uniques if _recouvre(m, u)), None)
            if deja is None:
                deja = {**m, "par": []}
                uniques.append(deja)
            deja["par"].append(nom)
            m["u"] = uniques.index(deja)
    with ThreadPoolExecutor(6) as pool:
        avis = list(pool.map(lambda u: juger(a.jeu, mots, chat, u), uniques))
    for u, v in zip(uniques, avis, strict=True):
        u["potentiel"] = v.get("potentiel")
        u["description"] = v.get("description", "")
        u["classe"] = v.get("classe")

    bilan = {}
    for nom, ms in listes.items():
        notes = [uniques[m["u"]]["potentiel"] for m in ms if uniques[m["u"]]["potentiel"] is not None]
        seuls = [m for m in ms if uniques[m["u"]]["par"] == [nom]]
        notes_seuls = [uniques[m["u"]]["potentiel"] for m in seuls if uniques[m["u"]]["potentiel"] is not None]
        bilan[nom] = {"moments": len(ms), "temps_s": temps.get(nom),
                      "potentiel_moyen": round(statistics.mean(notes), 1) if notes else None,
                      "potentiel_median": statistics.median(notes) if notes else None,
                      "part_60_et_plus": round(sum(n >= 60 for n in notes) / len(notes), 2) if notes else None,
                      "top5_moyen": round(statistics.mean(sorted(notes, reverse=True)[:5]), 1) if notes else None,
                      "trouves_seul": len(seuls),
                      "potentiel_moyen_trouves_seul": round(statistics.mean(notes_seuls), 1) if notes_seuls else None}
    (d / "banc-detecteurs.json").write_text(json.dumps({"bilan": bilan, "moments": uniques, "courbes": cache},
                                                       ensure_ascii=False, indent=1), encoding="utf-8")
    print("\ndétecteur      | moments | temps s | potentiel moyen | médian | ≥60 | top 5 | seul (moyen)")
    for nom, b in sorted(bilan.items(), key=lambda x: -(x[1]["potentiel_moyen"] or 0)):
        print(f"{nom:<14} | {b['moments']:>7} | {b['temps_s'] or '-':>7} | {b['potentiel_moyen']:>15} | "
              f"{b['potentiel_median']:>6} | {b['part_60_et_plus']:>4} | {b['top5_moyen']:>5} | "
              f"{b['trouves_seul']} ({b['potentiel_moyen_trouves_seul']})")
    print("\nmeilleurs moments, tous détecteurs :")
    for u in sorted(uniques, key=lambda u: -(u["potentiel"] or 0))[:15]:
        t = int(u["peak"])
        print(f"  {t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d} | {u['potentiel']} | {','.join(u['par']):<28} | "
              f"{u['description']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
