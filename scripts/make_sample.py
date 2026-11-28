"""Fabrique une fausse vidéo de live pour tester la chaîne sans contenu de tiers.

    python -m scripts.make_sample sortie.mp4 [--duree 180]

Image : mire animée de ffmpeg (« jeu »), un écran qui passe au gris avec « ÉLIMINÉ »
(mort), « VICTOIRE » à la fin. Son : bruit de fond, phrases de synthèse vocale (voix
Windows si disponible), un cri, un rire (bruit modulé à 5 Hz). Chat : fichier JSON avec
un pic de « KEKW ». Rien n'est protégé : tout est généré.
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

LINES = [
    (20, "Bon, on lance la partie, on va voir ce que ça donne."),
    (55, "Non non non, c'est pas possible, il m'a tué !"),
    (98, "Mdr j'en peux plus, c'est trop drôle."),
    (138, "Let's go, on a gagné, victoire !"),
]


def tts(text: str, out: Path) -> bool:
    if sys.platform != "win32":
        return False
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "try { $s.SelectVoice('Microsoft Hortense Desktop') } catch {};"
        f"$s.SetOutputToWaveFile('{out}');"
        f"$s.Speak('{text.replace(chr(39), chr(39) * 2)}');$s.Dispose()"
    )
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True)
    return proc.returncode == 0 and out.exists()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--duree", type=float, default=180)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    dur = args.duree
    death, victory = 57.0, 140.0
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        inputs = ["-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={dur}",
                  "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.015:duration={dur}:sample_rate=48000"]
        mix = ["[1:a]volume=1[bg]"]
        labels = ["[bg]"]
        idx = 2
        for t, text in LINES:
            if t >= dur:
                continue
            wav = tmpd / f"l{idx}.wav"
            if tts(text, wav):
                inputs += ["-i", str(wav)]
                mix.append(f"[{idx}:a]aresample=48000,volume=2.5,adelay={int(t * 1000)}|{int(t * 1000)}[s{idx}]")
                labels.append(f"[s{idx}]")
                idx += 1
        # Cri à la mort : bruit fort et brillant pendant 1,5 s.
        inputs += ["-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.6:duration=1.5:sample_rate=48000"]
        mix.append(f"[{idx}:a]highpass=f=900,adelay={int((death + 0.3) * 1000)}|{int((death + 0.3) * 1000)}[c{idx}]")
        labels.append(f"[c{idx}]")
        idx += 1
        # Rire : bruit modulé à 5 Hz pendant 3 s.
        inputs += ["-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.5:duration=3:sample_rate=48000"]
        mix.append(f"[{idx}:a]bandpass=f=1200:width_type=h:w=1500,tremolo=f=5:d=0.95,adelay=101000|101000[r{idx}]")
        labels.append(f"[r{idx}]")
        idx += 1
        mix.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first[a]")
        grey = f"between(t,{death},{death + 4})"
        video = (f"[0:v]hue=s='if({grey},0,1)',"
                 f"drawtext=fontfile=Anton-Regular.ttf:text='ÉLIMINÉ PAR SUKO':fontsize=64:fontcolor=white:borderw=4:x=(w-tw)/2:y=h*0.62:"
                 f"enable='{grey}',"
                 f"drawtext=fontfile=Anton-Regular.ttf:text='VICTOIRE ROYALE':fontsize=90:fontcolor=yellow:borderw=5:x=(w-tw)/2:y=h*0.25:"
                 f"enable='between(t,{victory},{victory + 4})'[v]")
        graph = ";".join([video, *mix])
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", graph,
               "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-g", "60", "-crf", "26",
               "-c:a", "aac", "-b:a", "128k", "-t", str(dur), str(out)]
        fonts = Path(__file__).resolve().parent.parent / "voilaclip" / "assets" / "fonts"
        subprocess.run(cmd, check=True, cwd=fonts)

    # Chat : quelques messages de fond, un pic de rires après le rire, des GG à la victoire.
    rnd = random.Random(7)
    chat = []
    for _ in range(int(dur / 4)):
        chat.append({"t": round(rnd.uniform(0, dur), 2), "author": f"viewer{rnd.randint(1, 40)}",
                     "text": rnd.choice(["salut", "gg", "tu joues à quoi ?", "hello", "ça va ?", "pog"])})
    for _ in range(40):
        chat.append({"t": round(rnd.uniform(103, 112), 2), "author": f"viewer{rnd.randint(1, 40)}",
                     "text": rnd.choice(["KEKW", "KEKW KEKW", "mdr", "PTDR", "OMEGALUL", "clip it"])})
    for _ in range(20):
        chat.append({"t": round(rnd.uniform(victory + 4, victory + 10), 2), "author": f"viewer{rnd.randint(1, 40)}",
                     "text": rnd.choice(["GG", "GGWP", "Pog", "let's go", "W"])})
    chat.sort(key=lambda m: m["t"])
    out.with_suffix(".chat.json").write_text(json.dumps(chat, ensure_ascii=False, indent=0), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
