"""Recette sur une vraie vidéo, sans passer par l'interface ni par OAuth.

    python -m scripts.recette --url https://www.twitch.tv/videos/<id> --debut 600 --duree 3600 --compte sukoplay
    python -m scripts.recette --fichier live.mp4 --jeu lol --compte sukoplay --chat chat.json

Réservé aux vidéos de streamers qui ont donné leur accord (le produit, lui, n'accepte que
les vidéos de la chaîne connectée). Les phases d'analyse tournent sans transcription ;
`--transcription-au-rendu` transcrit seulement les shorts retenus (moteur de TRANSCRIBE_BACKEND).
Le résumé est écrit dans data/recette-<source>.json.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def download(url: str, out: Path, start: float | None, duration: float | None, height: int) -> Path:
    if out.exists() and out.stat().st_size > 0:
        return out
    from voilaclip.integrations.download import js_runtime_args
    cmd = [sys.executable, "-m", "yt_dlp", *js_runtime_args(), "--no-playlist", "--newline", "--no-part",
           "-f", f"bv*[height<={height}]+ba/b[height<={height}]/b", "--merge-output-format", "mp4", "-o", str(out)]
    if start is not None and duration is not None:
        a, b = start, start + duration
        cmd += ["--download-sections", f"*{int(a // 3600)}:{int(a % 3600 // 60):02d}:{int(a % 60):02d}-"
                                       f"{int(b // 3600)}:{int(b % 3600 // 60):02d}:{int(b % 60):02d}"]
    print("téléchargement :", " ".join(cmd[3:]), flush=True)
    subprocess.run(cmd + [url], check=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--fichier")
    ap.add_argument("--debut", type=float)
    ap.add_argument("--duree", type=float)
    ap.add_argument("--hauteur", type=int, default=1080)
    ap.add_argument("--jeu", default="generic")
    ap.add_argument("--compte", default="recette")
    ap.add_argument("--chat")
    ap.add_argument("--shorts", type=int, default=0)
    ap.add_argument("--transcription-au-rendu", action="store_true")
    # Lot « modes » (voilaclip/modes.py) : ce que le streamer veut ; --sans-rendu s'arrête après l'analyse.
    ap.add_argument("--sans-shorts", action="store_true")
    ap.add_argument("--compilations", action="store_true")
    ap.add_argument("--memes", default="non", choices=("non", "auto", "main"))
    ap.add_argument("--sans-rendu", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    wanted_backend = os.environ.get("TRANSCRIBE_BACKEND", "none")
    os.environ["TRANSCRIBE_BACKEND"] = "none"
    sys.path.insert(0, str(ROOT))
    from voilaclip import config, db, services, worker
    from voilaclip.models import Moment, Short, Source

    db.init_db()
    if args.url:
        name = args.url.rstrip("/").split("/")[-1]
        suffix = f"-{int(args.debut)}-{int(args.duree)}" if args.debut is not None and args.duree else ""
        path = download(args.url, ROOT / "samples" / f"{name}{suffix}.mp4", args.debut, args.duree, args.hauteur)
    else:
        path = Path(args.fichier).resolve()
    t0 = time.time()
    with db.session() as s:
        user = services.login_user(s, email=f"recette+{args.compte}@example.com", name=args.compte)
        services.update_settings(s, user.account_id, {"streamer_name": args.compte, "game": args.jeu})
        src = services.create_local_source(s, user.account_id, path, game=args.jeu, title=path.stem, link=True)
        src.shorts_wanted = args.shorts
        src.modes = {"shorts": not args.sans_shorts, "compilations": args.compilations, "memes": args.memes}
        if args.chat:
            n = services.import_chat(s, user.account_id, src.id, Path(args.chat).read_bytes(), args.chat)
            print(f"chat : {n} messages", flush=True)
        source_id = src.id
    print("source", source_id, flush=True)

    def drain(kinds: list[str]) -> None:
        while worker.run_one("recette", kinds):
            pass

    drain(["ingest", "analyze"])
    t_analyse = time.time() - t0
    print(f"analyse terminée en {t_analyse:.0f} s", flush=True)
    if args.transcription_au_rendu:
        os.environ["TRANSCRIBE_BACKEND"] = wanted_backend
        config.reload_settings()
    if not args.sans_rendu:
        drain(["render"])

    with db.session() as s:
        src = s.get(Source, source_id)
        summary = {"source": source_id, "fichier": str(path), "statut": src.status, "erreur": src.error,
                   "duree_video_s": src.duration, "analyse_s": round(t_analyse), "total_s": round(time.time() - t0),
                   "analyse": {k: v for k, v in (src.analysis or {}).items() if k != "curve"}, "shorts": []}
        for sh in s.query(Short).filter(Short.source_id == source_id).order_by(Short.score.desc()):
            m = s.get(Moment, sh.moment_id)
            summary["shorts"].append({"id": sh.id, "statut": sh.status, "score": sh.score, "debut": m.start,
                                      "fin": m.end, "pic": m.peak, "etiquettes": m.labels, "signaux": m.signals,
                                      "titre": sh.title, "accroche": sh.hook, "video": sh.video_path,
                                      "erreur": sh.error})
    out = config.settings.data_dir / f"recette-{source_id}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print("FIN", out, flush=True)


if __name__ == "__main__":
    main()
