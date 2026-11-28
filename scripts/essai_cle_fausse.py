"""Essai réel : S3_BUCKET posé mais clé fausse, bucket inconnu, ou stockage injoignable (machine de développement).

    set -a; . ~/.vc-s3.env; set +a; python -m scripts.essai_cle_fausse

Chaque cas tourne dans un processus à part, avec la configuration altérée (jamais affichée) : ce que dit le démarrage
(`serve._verifier_stockage`), ce que dit une tâche (`storage.publier` → `Indisponible`), combien de temps attend une
requête du site (`storage.dans_objet`, client rapide) puis la suivante (coupe-circuit). Rien n'est écrit dans le
bucket : la clé est fausse ou le stockage injoignable. N'affiche ni clé, ni adresse signée, ni nom de bucket.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CAS = {
    "clé secrète fausse": {"S3_SECRET_KEY": "0" * 36},
    "identifiant de clé inconnu": {"S3_ACCESS_KEY": "SCW" + "0" * 17},
    "bucket inconnu": {"S3_BUCKET": "vc-essai-bucket-inexistant-0000"},
    "stockage injoignable": {"S3_ENDPOINT": "https://10.255.255.1"},
}


def _un_cas() -> None:
    from voilaclip import serve, storage
    t0 = time.monotonic()
    serve._verifier_stockage()
    print(f"   vérification : {time.monotonic() - t0:.1f} s")
    racine = Path(os.environ["DATA_DIR"])
    fichier = racine / "comptes" / ("0" * 32) / ("1" * 32) / "shorts" / "essai.jpg"
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_bytes(b"x" * 1000)
    t0 = time.monotonic()
    try:
        storage.dans_objet(fichier)
        print("   requête du site : réponse ?!")
    except storage.Indisponible as exc:
        print(f"   requête du site : Indisponible en {time.monotonic() - t0:.1f} s ({exc})")
    t0 = time.monotonic()
    try:
        storage.dans_objet(fichier)
    except storage.Indisponible:
        print(f"   requête suivante : Indisponible en {(time.monotonic() - t0) * 1000:.0f} ms (coupe-circuit)")
    if os.environ.get("VC_ESSAI_TACHE") == "1":
        t0 = time.monotonic()
        try:
            storage.publier(fichier)
            print("   tâche : rangé ?!")
        except storage.Indisponible as exc:
            print(f"   tâche : Indisponible en {time.monotonic() - t0:.1f} s ({exc})")


def main() -> int:
    if os.environ.get("VC_ESSAI_CAS"):
        _un_cas()
        return 0
    if not all(os.environ.get(n) for n in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY")):
        print("variables S3_* absentes : charger ~/.vc-s3.env d'abord")
        return 2
    for nom, alteration in CAS.items():
        print(f"{nom} :", flush=True)
        with tempfile.TemporaryDirectory() as dossier:
            env = {**os.environ, **alteration, "VC_ESSAI_CAS": "1", "STOCKAGE": "objet", "DATA_DIR": dossier,
                   "S3_PREFIXE": "essais/stockage/", "DATABASE_URL": f"sqlite:///{dossier}/x.db",
                   "VC_ESSAI_TACHE": "1" if nom != "stockage injoignable" else "0"}
            sortie = subprocess.run([sys.executable, "-m", "scripts.essai_cle_fausse"], env=env, capture_output=True, check=False,
                                    text=True, timeout=600)
            texte = sortie.stdout + sortie.stderr
            secrets = [os.environ[n] for n in ("S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_BUCKET")]
            fuite = any(s and s in texte for s in secrets) or any(v in texte for v in alteration.values())
            print("\n".join(ligne for ligne in texte.splitlines() if ligne.startswith(("   ", "stockage objet"))))
            print(f"   clé, bucket ou valeur altérée dans la sortie : {'OUI' if fuite else 'non'}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
