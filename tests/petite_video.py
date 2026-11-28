"""Une vraie petite vidéo (MP4 H.264 + AAC, 2 s, 64×64), fabriquée une fois par ffmpeg : les envois de vidéo
contrôlent désormais le VRAI format du fichier à la fin de l'envoi (voilaclip/services.py, `complete_upload`)."""
from __future__ import annotations

import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def petite_video() -> bytes:
    from voilaclip import config
    with tempfile.TemporaryDirectory(prefix="vc-petite-video-") as dossier:
        sortie = Path(dossier) / "petite.mp4"
        subprocess.run([config.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc=s=64x64:d=2:r=10", "-f", "lavfi", "-i", "sine=d=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sortie)],
                       check=True, capture_output=True, timeout=60)
        return sortie.read_bytes()
