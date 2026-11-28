"""Essais réels du lot « son » (effets sonores et musique de fond) : écoute par la mesure, puis mixage mesuré.

    python -m scripts.essai_son ecoute    # chaque effet sonore et chaque boucle : enveloppe + spectre (PNG) et chiffres
                                          # (durée, crête, sonie, centre de gravité du spectre, aigus), raccord des boucles
    python -m scripts.essai_son mesure    # trois shorts de démonstration (voix seule ; voix + jeu fort ; sans voix) et
                                          # un live qui a déjà de la musique : sonie intégrée (LUFS) et crêtes avant /
                                          # après, écart voix / musique pendant la parole, écrêtage, coût du rendu

Tout est fabriqué ici : la « voix » est une voix de synthèse par formants (aucun enregistrement), le « jeu » est
un bruit d'explosions, de tirs et de moteur calculé, la « musique déjà là » est une suite d'accords calculée, l'image
est la mire de ffmpeg. Aucun média de tiers. Sorties dans data/essai-son/ (ignoré par git) ; les images se rapatrient
par `bash voilaclip-dev/notes/rapatrier-son.sh`. Le montage passe par le vrai `pipeline.render_short`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "data" / "essai-son"
SR = 48000
DUREE = 64.0
MORT = 26.0
START, END, PEAK = 10.0, 40.0, MORT


# ---------------------------------------------------------------- images (PIL seul)

def _couleur(v: np.ndarray) -> np.ndarray:
    """0..1 → noir, violet, orange, jaune pâle (lisible, monotone en clarté)."""
    points = np.array([[0, 0, 0], [60, 15, 110], [190, 55, 80], [250, 150, 40], [252, 250, 190]], dtype=float)
    pos = np.clip(v, 0, 1) * (len(points) - 1)
    i = np.minimum(pos.astype(int), len(points) - 2)
    f = (pos - i)[..., None]
    return (points[i] * (1 - f) + points[i + 1] * f).astype(np.uint8)


def image_son(x: np.ndarray, titre: str, lignes: list[str], out: Path, *, repere: float | None = None) -> Path:
    """Enveloppe (RMS par 10 ms, -60 → 0 dBFS) en haut, spectre (40 Hz → 20 kHz, échelle logarithmique,
    -90 → -10 dB) en bas, chiffres à droite. `repere` : un trait vertical (le raccord d'une boucle)."""
    from PIL import Image, ImageDraw
    mono = x.mean(axis=1) if x.ndim == 2 else x
    largeur, haut_env, haut_spec, marge, texte = 900, 140, 300, 40, 340
    img = Image.new("RGB", (marge + largeur + texte, 40 + haut_env + 20 + haut_spec + 30), (250, 250, 247))
    d = ImageDraw.Draw(img)
    try:
        from PIL import ImageFont
        d.font = ImageFont.truetype("DejaVuSans.ttf", 13)
    except OSError:
        pass
    d.text((marge, 10), titre, fill=(20, 20, 20))
    duree = len(mono) / SR
    # enveloppe
    pas = max(1, int(0.01 * SR))
    k = len(mono) // pas
    rms = np.sqrt(np.mean(mono[: k * pas].reshape(k, pas) ** 2, axis=1) + 1e-12)
    db = np.clip(20 * np.log10(rms), -60, 0)
    y0 = 40
    d.rectangle([marge, y0, marge + largeur, y0 + haut_env], outline=(160, 160, 160))
    for niveau in (-12, -24, -36, -48):
        yy = y0 + int(-niveau / 60 * haut_env)
        d.line([marge, yy, marge + largeur, yy], fill=(225, 225, 225))
        d.text((4, yy - 6), f"{niveau}", fill=(120, 120, 120))
    pts = [(marge + int(i / max(1, k - 1) * largeur), y0 + int(-v / 60 * haut_env)) for i, v in enumerate(db)]
    if len(pts) > 1:
        d.line(pts, fill=(40, 70, 160), width=2)
    # spectre
    n_fft = 2048
    fen = np.hanning(n_fft)
    tampon = np.pad(mono, (n_fft // 2, n_fft // 2))
    colonnes = []
    for c in range(largeur):
        a = min(len(tampon) - n_fft, int(c / largeur * len(mono)))
        colonnes.append(np.abs(np.fft.rfft(tampon[a:a + n_fft] * fen)) ** 2)
    spec = 10 * np.log10(np.array(colonnes).T + 1e-14) - 10 * np.log10((fen ** 2).sum() * n_fft / 4)
    freqs = np.fft.rfftfreq(n_fft, 1 / SR)
    lignes_f = np.exp(np.linspace(np.log(20000), np.log(40), haut_spec))
    idx = np.clip(np.searchsorted(freqs, lignes_f), 0, len(freqs) - 1)
    valeurs = (np.clip(spec[idx], -90, -10) + 90) / 80
    y1 = y0 + haut_env + 20
    img.paste(Image.fromarray(_couleur(valeurs)), (marge, y1))
    for f, nom in ((100, "100"), (1000, "1k"), (5000, "5k"), (10000, "10k")):
        yy = y1 + int((np.log(20000) - np.log(f)) / (np.log(20000) - np.log(40)) * haut_spec)
        d.line([marge - 6, yy, marge, yy], fill=(60, 60, 60))
        d.text((4, yy - 6), nom, fill=(60, 60, 60))
    d.text((marge, y1 + haut_spec + 8), f"0 s  ->  {duree:.2f} s", fill=(60, 60, 60))
    if repere is not None:
        xx = marge + int(repere / duree * largeur)
        d.line([xx, y0, xx, y1 + haut_spec], fill=(0, 170, 90), width=1)
    for i, ligne in enumerate(lignes):
        d.text((marge + largeur + 16, y0 + i * 18), ligne, fill=(20, 20, 20))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def chiffres(x: np.ndarray) -> dict:
    """Durée, crête, sonie approchée, centre de gravité du spectre, part de l'énergie par bande."""
    from voilaclip.media import synthe
    mono = x.mean(axis=1) if x.ndim == 2 else x
    spectre = np.abs(np.fft.rfft(mono)) ** 2
    freqs = np.fft.rfftfreq(len(mono), 1 / SR)
    total = float(spectre.sum()) or 1.0

    def part(a: float, b: float) -> float:
        return round(100 * float(spectre[(freqs >= a) & (freqs < b)].sum()) / total, 1)

    return {"duree_s": round(len(mono) / SR, 2), "crete_dbfs": round(20 * np.log10(np.abs(x).max() + 1e-12), 1),
            "lufs": round(synthe.sonie(x), 1), "centre_hz": int(float((spectre * freqs).sum()) / total),
            "graves_pct": part(0, 150), "presence_2_5k_pct": part(2000, 5000), "aigus_6k_pct": part(6000, SR / 2)}


def ecoute() -> None:
    from voilaclip.media import musique, sfx, synthe
    dossier = SORTIE / "ecoute"
    shutil.rmtree(dossier, ignore_errors=True)
    bilan: dict = {"sons": {}, "boucles": {}}
    print("[ecoute] son        durée  crête  LUFS  dans le mix  centre   <150Hz  2-5kHz  >6kHz")
    for nom in sfx.SOUNDS:
        x = synthe.lire_wav(sfx.path(nom))
        c = chiffres(x)
        volume = sfx.VOLUMES.get(nom, 0.6)
        c["volume"] = volume
        c["lufs_dans_le_mix"] = round(c["lufs"] + 20 * np.log10(volume), 1)
        bilan["sons"][nom] = c
        print(f"[ecoute] {nom:<10} {c['duree_s']:5.2f} {c['crete_dbfs']:6.1f} {c['lufs']:6.1f} {c['lufs_dans_le_mix']:8.1f}"
              f"     {c['centre_hz']:6d}  {c['graves_pct']:6.1f}  {c['presence_2_5k_pct']:6.1f}  {c['aigus_6k_pct']:5.1f}",
              flush=True)
        image_son(x, f"Effet sonore « {nom} » (fichier tel que mêlé, avant le volume {volume})",
                  [f"durée {c['duree_s']} s", f"crête {c['crete_dbfs']} dBFS", f"sonie {c['lufs']} LUFS",
                   f"dans le mix ~{c['lufs_dans_le_mix']} LUFS", f"centre {c['centre_hz']} Hz",
                   f"< 150 Hz {c['graves_pct']} %", f"2-5 kHz {c['presence_2_5k_pct']} %",
                   f"> 6 kHz {c['aigus_6k_pct']} %"], dossier / f"son-{nom}.png")
    print("[ecoute] boucle     durée  crête  LUFS  centre  calcul  saut au raccord / saut typique  sonie fin→début")
    for nom in musique.AMBIANCES:
        debut = time.monotonic()
        x = musique.composer(nom)
        calcul = time.monotonic() - debut
        c = chiffres(x)
        saut = float(np.abs(x[0] - x[-1]).max())
        typique = float(np.percentile(np.abs(np.diff(x, axis=0)), 99.9))
        n = int(0.4 * SR)
        fin_db = 20 * np.log10(np.sqrt(np.mean(x[-n:] ** 2)) + 1e-12)
        debut_db = 20 * np.log10(np.sqrt(np.mean(x[:n] ** 2)) + 1e-12)
        c.update({"calcul_s": round(calcul, 1), "saut_raccord": round(saut, 4), "saut_typique_999": round(typique, 4),
                  "sonie_fin_db": round(fin_db, 1), "sonie_debut_db": round(debut_db, 1),
                  "tempo": musique.TEMPOS[nom]})
        bilan["boucles"][nom] = c
        print(f"[ecoute] {nom:<10} {c['duree_s']:5.1f} {c['crete_dbfs']:6.1f} {c['lufs']:6.1f} {c['centre_hz']:6d} "
              f"{calcul:6.1f} s   {saut:.4f} / {typique:.4f}           {fin_db:.1f} → {debut_db:.1f} dB", flush=True)
        image_son(x, f"Boucle « {nom} », {musique.TEMPOS[nom]} bpm (entière)",
                  [f"durée {c['duree_s']} s", f"crête {c['crete_dbfs']} dBFS", f"sonie {c['lufs']} LUFS",
                   f"centre {c['centre_hz']} Hz", f"< 150 Hz {c['graves_pct']} %", f"2-5 kHz {c['presence_2_5k_pct']} %",
                   f"> 6 kHz {c['aigus_6k_pct']} %", f"calcul {c['calcul_s']} s"], dossier / f"boucle-{nom}.png")
        tour = np.concatenate([x[-3 * SR:], x[: 3 * SR]])
        image_son(tour, f"Raccord de la boucle « {nom} » : 3 s de la fin puis 3 s du début (trait vert)",
                  [f"saut au raccord {saut:.4f}", f"saut typique (99,9 %) {typique:.4f}",
                   f"sonie 0,4 s fin {fin_db:.1f} dB", f"sonie 0,4 s début {debut_db:.1f} dB"],
                  dossier / f"raccord-{nom}.png", repere=3.0)
        synthe.ecrire_wav(dossier / f"boucle-{nom}.wav", x)
    (dossier / "ecoute.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[ecoute] {len(list(dossier.glob('*.png')))} image(s) dans {dossier}")


# ---------------------------------------------------------------- sources fabriquées (mesure)

MOTS = ("bon", "alors", "on", "va", "voir", "ce", "que", "ça", "donne", "regarde", "il", "arrive", "non", "attends",
        "quoi", "c'est", "pas", "possible", "allez", "encore", "une", "fois", "vas-y", "trop", "fort")
PHRASES = [(10.4, 6), (13.6, 7), (17.2, 5), (20.4, 8), (24.4, 4), (27.2, 7), (30.6, 6), (33.8, 8), (37.4, 5)]
VOYELLES = ((730, 1090, 2440), (530, 1840, 2480), (270, 2290, 3010), (570, 840, 2410), (300, 870, 2240),
            (440, 1020, 2240))


def paroles() -> list[dict]:
    """Les mots dits (instants) : neuf phrases de 4 à 8 mots, 0,22 à 0,34 s par mot."""
    rng = np.random.default_rng(5)
    out, k = [], 0
    for debut, nombre in PHRASES:
        t = debut
        for _ in range(nombre):
            d = float(rng.uniform(0.22, 0.34))
            out.append({"w": MOTS[k % len(MOTS)], "s": round(t, 3), "e": round(t + d, 3)})
            t += d + float(rng.uniform(0.04, 0.09))
            k += 1
    return out


def voix_de_synthese(n: int, mots: list[dict]) -> np.ndarray:
    """Une voix calculée : source glottale (harmoniques en 1/k, hauteur 115-165 Hz qui ondule et descend en fin
    de phrase), filtrée par trois formants d'une voyelle par syllabe, consonnes en souffle bref. Aucun enregistrement."""
    from voilaclip.media import synthe
    rng = np.random.default_rng(9)
    x = np.zeros(n)
    for i, w in enumerate(mots):
        a, b = int(w["s"] * SR), min(n, int(w["e"] * SR))
        syllabes = 1 + (len(w["w"]) > 4)
        bornes = np.linspace(a, b, syllabes + 1).astype(int)
        for s in range(syllabes):
            m = bornes[s + 1] - bornes[s]
            t = np.arange(m) / SR
            f0 = 140 + 22 * np.sin(2 * np.pi * (0.7 * w["s"] + i * 0.37)) - 18 * t / max(t[-1], 1e-3) * (s == syllabes - 1)
            source = synthe.onde(synthe.scie(90, 1.0), f0 + 4 * np.sin(2 * np.pi * 5 * t), m)
            f1, f2, f3 = VOYELLES[int(rng.integers(len(VOYELLES)))]

            def formants(f, f1=f1, f2=f2, f3=f3):
                g = 0.02 + sum(amp / (1 + ((f - fc) / bw) ** 2) for fc, bw, amp in ((f1, 70, 1.0), (f2, 90, 0.6),
                                                                                   (f3, 130, 0.25)))
                return g * (1 / (1 + (f / 4500) ** 4))

            syl = synthe.filtre_spectral(source, formants)
            env = np.minimum(1, t / 0.025) * np.minimum(1, (t[-1] - t) / 0.04 + 1e-3)
            syl *= env
            if rng.random() < 0.6:                      # une consonne soufflée au début
                c = min(m, int(0.045 * SR))
                syl[:c] += synthe.bande(synthe.bruit(c, int(rng.integers(1 << 30))), 2500, 7000)[:c] * 0.25 * \
                    np.exp(-np.arange(c) / SR / 0.015)
            x[bornes[s]:bornes[s + 1]] += syl
    return x / (np.abs(x).max() or 1.0) * 0.5


def jeu_fort(n: int) -> np.ndarray:
    """Le bruit d'un jeu d'action : grondement de moteur continu, rafales de tirs, explosions ; aucune note."""
    from voilaclip.media import synthe
    rng = np.random.default_rng(13)
    x = synthe.bande(synthe.bruit(n, 1), 40, 260) * 0.05
    t_exp = np.arange(int(0.9 * SR)) / SR
    for debut in list(np.arange(11.0, 40.0, 2.7)) + [MORT]:
        a = int(debut * SR)
        coup = (synthe.bande(synthe.bruit(len(t_exp), int(debut * 10)), 60, 2500) * np.exp(-t_exp / 0.25)
                + np.sin(2 * np.pi * (45 + 60 * np.exp(-t_exp / 0.05)) * t_exp) * np.exp(-t_exp / 0.3))
        x[a:a + len(coup)] += coup[: n - a] * (0.9 if debut == MORT else 0.5)
    for debut in np.arange(12.3, 40.0, 4.1):
        for k in range(8):
            a = int((debut + 0.09 * k) * SR)
            c = int(0.03 * SR)
            x[a:a + c] += synthe.bande(synthe.bruit(c, int(rng.integers(1 << 30))), 900, 8000)[: n - a] * 0.35 * \
                np.exp(-np.arange(c) / SR / 0.008)[: n - a]
    return x / (np.abs(x).max() or 1.0) * 0.6


def musique_deja(n: int) -> np.ndarray:
    """La musique d'un jeu sous la voix : accords tenus (do, la mineur, fa, sol), une note par temps à la basse."""
    from voilaclip.media import synthe
    x = np.zeros(n)
    accords = ((48, 52, 55, 60), (45, 48, 52, 57), (41, 45, 48, 53), (43, 47, 50, 55))
    mesure = 2.0
    for k in range(int(n / SR / mesure) + 1):
        a, m = int(k * mesure * SR), int(mesure * SR)
        t = np.arange(m) / SR
        for note in accords[k % 4]:
            f = 440 * 2 ** ((note + 12 - 69) / 12)
            ton = synthe.onde(synthe.scie(6, 1.6), f, m) * np.minimum(1, t / 0.05) * np.minimum(1, (mesure - t) / 0.1)
            x[a:a + m] += ton[: max(0, n - a)] * 0.25
    return x / (np.abs(x).max() or 1.0) * 0.12


def fabriquer(nom: str, voix: bool, jeu: bool, deja: bool) -> Path:
    from voilaclip.media import synthe
    out = SORTIE / f"source-{nom}.mp4"
    if out.exists():
        return out
    n = int(DUREE * SR)
    x = synthe.bande(synthe.bruit(n, 2), 100, 8000) * 10 ** (-62 / 20)        # la pièce : un souffle très bas
    if voix:
        x += voix_de_synthese(n, paroles())
    if jeu:
        x += jeu_fort(n)
    if deja:
        x += musique_deja(n)
    x = x / max(1.0, float(np.abs(x).max()) / 0.95)
    wav = synthe.ecrire_wav(SORTIE / f"source-{nom}.wav", x)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size=1280x720:rate=30:duration={DUREE},hue=s='if(between(t,{MORT},{MORT + 1.8}),0,1)'",
                    "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", str(out)], check=True)
    return out


def creer_short(source: Path, nom: str, reglages: dict, mots: list[dict]) -> dict:
    from voilaclip import db, services, storage
    from voilaclip.models import Account, Moment, Short, Source
    with db.session() as s:
        compte = services.login_user(s, email=f"son+{nom}@example.com", name=f"Son {nom}").account_id
        acc = s.get(Account, compte)
        acc.settings = {**(acc.settings or {}), "streamer_name": "essai", "expressions": False,
                        "montage_style": "dynamique", **reglages}
        src = Source(account_id=compte, kind="upload", status="ready", duration=DUREE, width=1280, height=720,
                     fps=30.0, game="generic", title="Vidéo d'essai du son",
                     analysis={"events": [{"t": MORT, "kind": "death", "conf": 0.9, "word": "", "how": "ocr"}]})
        s.add(src)
        s.flush()
        cible = storage.source_dir(compte, src.id) / "source.mp4"
        if not cible.exists():
            try:
                os.link(source, cible)
            except OSError:
                shutil.copyfile(source, cible)
        src.file_path = storage.rel(cible)
        m = Moment(account_id=compte, source_id=src.id, start=START, end=END, peak=PEAK, auto_start=START,
                   auto_end=END, labels=["death"], signals={"scream": 0.7, "loud": 0.6}, score=1.2,
                   transcript=mots, avis={})
        s.add(m)
        s.flush()
        sh = Short(account_id=compte, source_id=src.id, moment_id=m.id, status="queued", title=f"Son {nom}",
                   variants={"hooks": ["IL NE FALLAIT PAS"]})
        s.add(sh)
        s.flush()
        return {"short": sh.id}


def monter(ids: dict) -> tuple[float, dict, Path]:
    from voilaclip import db, pipeline, storage
    from voilaclip.models import Short
    debut = time.monotonic()
    pipeline.render_short({"short_id": ids["short"]})
    secondes = time.monotonic() - debut
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        if sh.status != "ready":
            raise RuntimeError(f"montage en échec : {sh.status} {sh.error}")
        return secondes, dict((sh.variants or {}).get("montage") or {}), storage.abs_path(sh.video_path)


def ebur128(video: Path) -> dict:
    """Sonie intégrée (LUFS) et crête vraie (dBTP) mesurées par ffmpeg (EBU R128), crête d'échantillon et
    nombre d'échantillons écrêtés (|x| ≥ 0,999) sur le PCM décodé."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-map", "0:a", "-af",
                        "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    resume = r[r.rfind("Summary:"):]
    lufs = float(re.search(r"I:\s+(-?[\d.]+) LUFS", resume).group(1))
    crete = float(re.search(r"Peak:\s+(-?[\d.inf]+) dBFS", resume).group(1))
    pcm = pcm_de(video)
    return {"lufs": lufs, "crete_vraie_dbtp": crete, "crete_echantillon_dbfs": round(20 * np.log10(np.abs(pcm).max()
                                                                                                    + 1e-12), 2),
            "ecretes": int(np.sum(np.abs(pcm) >= 0.999))}


def pcm_de(fichier: Path) -> np.ndarray:
    brut = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(fichier), "-map", "0:a", "-f",
                           "s16le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True, check=True).stdout
    return np.frombuffer(brut, dtype="<i2").astype(float).reshape(-1, 2) / 32768.0


def momentane(x: np.ndarray, fenetre: float = 0.4) -> np.ndarray:
    """Sonie approchée (pondération K) par fenêtres de `fenetre` s tous les 100 ms, en dB (400 ms : la sonie
    momentanée de l'UER ; 100 ms : syllabe par syllabe)."""
    from voilaclip.media import synthe
    mono = x.mean(axis=1)
    k = synthe.filtre_spectral(mono, synthe._ponderation_k)
    fen, pas = int(fenetre * SR), int(0.1 * SR)
    n = max(0, (len(k) - fen) // pas + 1)
    return np.array([-0.691 + 10 * np.log10(np.mean(k[i * pas:i * pas + fen] ** 2) + 1e-12) for i in range(n)])


def mesure(tours: int = 1) -> None:
    from voilaclip.media import musique
    mots = paroles()
    cas = {"voix-seule": (True, False, False), "voix-et-jeu-fort": (True, True, False),
           "sans-voix": (False, True, False), "musique-deja-la": (True, False, True)}
    bilan: dict = {}
    masque_parole = masque_syllabes = None
    for nom, (voix, jeu, deja) in cas.items():
        source = fabriquer(nom, voix, jeu, deja)
        mots_du_cas = mots if voix else []
        temps_sans, temps_avec = [], []
        for tour in range(tours):          # la machine est partagée : on garde le meilleur temps de chaque montage
            sans = creer_short(source, f"{nom}-sans-{tour}", {"musique_fond": "jamais", "effets_sonores": False},
                               mots_du_cas)
            t_sans, _, video_sans = monter(sans)
            avec = creer_short(source, f"{nom}-avec-{tour}", {"musique_fond": "auto"}, mots_du_cas)
            t_avec, recette_avec, video_avec = monter(avec)
            temps_sans.append(round(t_sans, 1))
            temps_avec.append(round(t_avec, 1))
        t_sans, t_avec = min(temps_sans), min(temps_avec)
        copie_sans = SORTIE / f"short-{nom}-sans-son.mp4"
        shutil.copyfile(video_sans, copie_sans)
        copie_avec = SORTIE / f"short-{nom}-avec-son.mp4"
        shutil.copyfile(video_avec, copie_avec)
        son = recette_avec.get("son") or {}
        ligne = {"rendu_sans_s": t_sans, "rendu_avec_s": t_avec, "tours_sans": temps_sans, "tours_avec": temps_avec,
                 "rendu_musique_s": son.get("rendu_s"), "avant": ebur128(copie_sans), "apres": ebur128(copie_avec),
                 "son": {k: son.get(k) for k in ("trouvee", "posee", "raison", "volume", "fond")},
                 "effets_sonores": [(e["nom"], e.get("son"), e.get("ts")) for e in recette_avec.get("effets") or []
                                    if e.get("son")]}
        # Écart voix / musique pendant la parole : la musique baissée seule (seconde sortie du même graphe que le
        # montage), comparée au son du short sans musique, trame par trame (400 ms), là où l'on parle.
        ambiance = son.get("posee") or son.get("trouvee") or "epique"
        gels = [(float(e["ts"]), float(e["ts"]) + float((e.get("reglages") or {}).get("duree", 0.7)))
                for e in recette_avec.get("effets") or [] if e["nom"] == "gel" and e.get("ts") is not None]
        travail = SORTIE / f"travail-{nom}"
        travail.mkdir(exist_ok=True)
        duree = len(pcm_de(copie_sans)) / SR
        ecoute_wav = travail / "musique-baissee.wav"
        musique.poser(copie_sans, travail / "mix.mp4", musique.piste(musique.chemin(ambiance), duree, "moyen", gels),
                      travail, ecoute=ecoute_wav)
        son_court, son_mus = pcm_de(copie_sans), pcm_de(ecoute_wav)
        court, mus = momentane(son_court), momentane(son_mus)
        court_s, mus_s = momentane(son_court, 0.1), momentane(son_mus, 0.1)
        n = min(len(court), len(mus))
        court, mus = court[:n], mus[:n]
        n_s = min(len(court_s), len(mus_s))
        court_s, mus_s = court_s[:n_s], mus_s[:n_s]
        if nom == "voix-seule":
            masque_parole = court > -40            # la voix seule : là où l'on parle (souffle de la pièce à -62)
            masque_syllabes = court_s > -30        # 100 ms où la voix sonne vraiment (fin de mot exclue)
        if masque_parole is not None and voix:
            m = masque_parole[:n]
            ecart = court[m] - mus[m]
            ms = masque_syllabes[:n_s]
            ecart_s = court_s[ms] - mus_s[ms]
            ligne["ecart_parole_db"] = {"fenetres_400ms": int(m.sum()), "mediane": round(float(np.median(ecart)), 1),
                                        "pire_5pct": round(float(np.percentile(ecart, 5)), 1),
                                        "fenetres_100ms": int(ms.sum()),
                                        "mediane_100ms": round(float(np.median(ecart_s)), 1),
                                        "pire_5pct_100ms": round(float(np.percentile(ecart_s, 5)), 1),
                                        "minimum_100ms": round(float(ecart_s.min()), 1),
                                        "musique_pendant_parole_lufs_m": round(float(np.median(mus[m])), 1)}
        hors = (~masque_parole[:n]) if (masque_parole is not None and voix) else np.ones(n, dtype=bool)
        hors &= mus > -70
        if hors.any():
            ligne["musique_hors_parole_lufs_m"] = round(float(np.median(mus[hors])), 1)
        bilan[nom] = ligne
        print(f"[mesure] {nom}: {json.dumps(ligne, ensure_ascii=False)}", flush=True)
    (SORTIE / "mesure.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[mesure] --- résumé ---")
    for nom, l in bilan.items():
        e = l.get("ecart_parole_db") or {}
        print(f"[mesure] {nom:<17} avant {l['avant']['lufs']:6.1f} LUFS {l['avant']['crete_vraie_dbtp']:5.1f} dBTP | "
              f"après {l['apres']['lufs']:6.1f} LUFS {l['apres']['crete_vraie_dbtp']:5.1f} dBTP "
              f"écrêtés {l['apres']['ecretes']} | musique {l['son']['posee'] or '—'} ({l['son']['raison']}) | "
              f"écart parole (400 ms) médiane {e.get('mediane', '—')} dB, pire 5 % {e.get('pire_5pct', '—')} dB ; "
              f"(100 ms) médiane {e.get('mediane_100ms', '—')}, pire 5 % {e.get('pire_5pct_100ms', '—')}, "
              f"min {e.get('minimum_100ms', '—')} dB | "
              f"rendu {l['rendu_sans_s']} → {l['rendu_avec_s']} s (musique {l['rendu_musique_s']} s)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("quoi", choices=("ecoute", "mesure"))
    ap.add_argument("--tours", type=int, default=1, help="mesure : montages répétés (on garde le meilleur temps)")
    args = ap.parse_args(argv)
    SORTIE.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(SORTIE / "donnees", ignore_errors=True)
    (SORTIE / "essai.db").unlink(missing_ok=True)
    os.environ.update(VOILACLIP_ENV="test", DATA_DIR=str(SORTIE / "donnees"),
                      DATABASE_URL=f"sqlite:///{(SORTIE / 'essai.db').as_posix()}", TRANSCRIBE_BACKEND="none",
                      OPENAI_BASE_URL="", OPENAI_API_KEY="", DEV_LOGIN="1", BASE_URL="http://localhost")
    from voilaclip import config, db
    config.reload_settings()
    db.reset_engine()
    db.init_db()
    if args.quoi == "ecoute":
        ecoute()
    else:
        mesure(max(1, args.tours))
    return 0


if __name__ == "__main__":
    sys.exit(main())
