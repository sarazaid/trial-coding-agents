"""Essai réel du stockage objet (bucket de PRÉPROD, depuis la machine de développement), sous `essais/stockage/`.

    set -a; . ~/.vc-s3.env; set +a; python -m scripts.essai_stockage [--mo 200]

1. écrit un fichier aléatoire de 200 Mo (dans .cache/, ignoré par git) ;
2. l'envoie en plusieurs parties (le client de l'application : 64 Mo par partie) ; débit mesuré ;
3. relit l'objet : taille, nombre de parties (ETag « …-N ») ;
4. le lit par une ADRESSE SIGNÉE avec une plage d'octets (comme un navigateur) : 206, octets comparés au fichier ;
5. le rapatrie en entier (débit mesuré), le compare ;
6. liste le préfixe, supprime tout, vérifie qu'il ne reste rien ;
7. envoi en plusieurs parties laissé inachevé (processus tué) : retrouvé et abandonné par `abandonner_envois`.

N'écrit jamais ailleurs que sous `essais/stockage/<horodatage>/`. N'affiche ni clé, ni adresse signée, ni nom de bucket.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIXE = "essais/stockage/"


def _debit(octets: int, secondes: float) -> str:
    return f"{octets / 1024 ** 2 / max(secondes, 1e-6):.1f} Mo/s"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="essai réel du stockage objet (préfixe essais/stockage/)")
    ap.add_argument("--mo", type=int, default=200, help="taille du fichier d'essai, en Mo (défaut 200)")
    args = ap.parse_args(argv)

    import httpx

    from voilaclip import config
    from voilaclip.objets import TAILLE_PARTIE, Objets
    s = config.settings
    if not (s.s3_endpoint and s.s3_bucket and s.s3_access_key and s.s3_secret_key):
        print("variables S3_* absentes : charger ~/.vc-s3.env d'abord")
        return 2
    objets = Objets.depuis_reglages(s)
    horodatage = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    prefixe = f"{PREFIXE}{horodatage}/"
    cle = prefixe + "gros.bin"
    dossier = ROOT / ".cache" / "essai-stockage"
    dossier.mkdir(parents=True, exist_ok=True)
    local, retour = dossier / "gros.bin", dossier / "retour.bin"
    taille = args.mo * 1024 ** 2

    print(f"hôte du stockage : {objets.origine().split('//', 1)[1].split('.', 1)[-1]} ; préfixe : {prefixe}")
    t0 = time.monotonic()
    empreinte = hashlib.sha256()
    with open(local, "wb") as fh:
        for _ in range(args.mo):
            bloc = os.urandom(1024 ** 2)
            empreinte.update(bloc)
            fh.write(bloc)
    print(f"1. fichier d'essai : {args.mo} Mo écrits en {time.monotonic() - t0:.1f} s")

    try:
        t0 = time.monotonic()
        envoye = objets.envoyer(local, cle, meta={"essai": "stockage"}, type_contenu="application/octet-stream")
        duree = time.monotonic() - t0
        print(f"2. envoi : {envoye} octets en {duree:.1f} s ({_debit(envoye, duree)}), "
              f"{-(-taille // TAILLE_PARTIE)} parties de {TAILLE_PARTIE // 1024 ** 2} Mo attendues")

        tete = objets.tete(cle)
        parties = tete["etag"].rsplit("-", 1)[1] if "-" in tete["etag"] else "1 (envoi simple)"
        print(f"3. relu : taille {tete['taille']} ({'identique' if tete['taille'] == taille else 'DIFFÉRENTE'}), "
              f"parties selon l'ETag : {parties}, métadonnée relue : {tete['meta'].get('essai') == 'stockage'}")

        url = objets.adresse_signee(cle, 300, type_contenu="video/mp4")
        a, b = 100 * 1024 ** 2, 100 * 1024 ** 2 + 999_999
        t0 = time.monotonic()
        r = httpx.get(url, headers={"Range": f"bytes={a}-{b}"}, timeout=60)
        duree = time.monotonic() - t0
        with open(local, "rb") as fh:
            fh.seek(a)
            attendu = fh.read(b - a + 1)
        print(f"4. adresse signée + plage {a}-{b} : HTTP {r.status_code}, Content-Range {r.headers.get('content-range')}, "
              f"Content-Type {r.headers.get('content-type')}, {len(r.content)} octets "
              f"{'identiques' if r.content == attendu else 'DIFFÉRENTS'} en {duree * 1000:.0f} ms")
        r = httpx.get(url.replace("X-Amz-Signature=", "X-Amz-Signature=0"), headers={"Range": "bytes=0-9"}, timeout=30)
        print(f"   adresse altérée : HTTP {r.status_code} (refus attendu)")
        r = httpx.get(f"{objets.origine()}/{cle}", headers={"Range": "bytes=0-9"}, timeout=30)
        print(f"   sans signature : HTTP {r.status_code} (bucket privé : refus attendu)")

        t0 = time.monotonic()
        objets.recevoir(cle, retour, attendu=taille)
        duree = time.monotonic() - t0
        relu = hashlib.sha256()
        with open(retour, "rb") as fh:
            while bloc := fh.read(1024 ** 2):
                relu.update(bloc)
        print(f"5. rapatriement : {taille} octets en {duree:.1f} s ({_debit(taille, duree)}), "
              f"empreinte {'identique' if relu.digest() == empreinte.digest() else 'DIFFÉRENTE'}")

        petit = dossier / "petit.jpg"
        petit.write_bytes(os.urandom(50_000))
        objets.envoyer(petit, prefixe + "petit.jpg")
        latences = []
        for _ in range(10):
            t0 = time.monotonic()
            objets.tete(prefixe + "petit.jpg")
            latences.append(time.monotonic() - t0)
        latences.sort()
        print(f"   lecture des métadonnées d'un objet : médiane {latences[5] * 1000:.0f} ms, "
              f"max {latences[-1] * 1000:.0f} ms (10 lectures)")
    finally:
        liste = list(objets.lister(prefixe))
        print(f"6. liste du préfixe : {len(liste)} objet(s) ({', '.join(k.rsplit('/', 1)[1] for k, _ in liste)})")
        n = objets.supprimer_cles([k for k, _ in liste]) if liste else 0
        reste = list(objets.lister(PREFIXE))
        print(f"   supprimés : {n} ; reste sous {PREFIXE} : {len(reste)} objet(s)")
        try:
            from datetime import timedelta
            inacheve = objets.client.create_multipart_upload(Bucket=s.s3_bucket, Key=prefixe + "inacheve.bin")
            objets.client.upload_part(Bucket=s.s3_bucket, Key=prefixe + "inacheve.bin", PartNumber=1,
                                      UploadId=inacheve["UploadId"], Body=os.urandom(5 * 1024 ** 2))
            n = objets.abandonner_envois(prefixe, timedelta(0))
            restants = objets.client.list_multipart_uploads(Bucket=s.s3_bucket, Prefix=PREFIXE).get("Uploads") or []
            print(f"7. envoi inachevé (1 partie de 5 Mo) : {n} abandonné(s) ; envois inachevés restant sous "
                  f"{PREFIXE} : {len(restants)}")
        except Exception as exc:  # noqa: BLE001 — l'essai dit ce qui ne passe pas, sans adresse ni clé
            from voilaclip.objets import resume
            print(f"7. envoi inachevé : ÉCHEC ({resume(exc)})")
        for chemin in (local, retour, dossier / "petit.jpg"):
            chemin.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
