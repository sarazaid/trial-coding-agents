"""Essai réel : le worker reçoit l'arrêt (SIGTERM, un déploiement) PENDANT qu'il range un gros fichier dans un VRAI
bucket, sous un préfixe d'essai (machine de développement).

    set -a; . ~/.vc-s3.env; set +a
    python -m scripts.essai_arret_envoi essais/fusion [taille en Mo, défaut 768] [secondes avant l'arrêt, défaut 2]

Base SQLite et dossier de données jetables sous `.cache/essai-arret-envoi/`. Une tâche dont le travail est de ranger
le fichier (`storage.publier`, envoi en plusieurs parties) tourne dans `worker.run_one`, avec le gestionnaire d'arrêt
du worker ; le signal arrive pendant l'envoi. Constats : l'arrêt traverse l'envoi en quelques secondes (le lanceur
laisse 5 s aux workers), la tâche est rendue à la file sans essai compté, AUCUN objet n'existe à la clé (ni entier, ni
à moitié), aucun envoi en plusieurs parties ne reste ouvert ; puis la tâche reprise range le fichier entier. Ménage :
tout le préfixe d'essai. Ni clé ni adresse signée à l'écran.
"""
from __future__ import annotations

import os
import shutil
import signal
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAVAIL = ROOT / ".cache" / "essai-arret-envoi"


def _preparer_environnement(base: str) -> str:
    if not all(os.environ.get(n) for n in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY")):
        raise SystemExit("variables S3_* absentes : charger ~/.vc-s3.env d'abord")
    base = base.strip().strip("/")
    if not base.startswith("essais/") or ".." in base.split("/"):
        raise SystemExit("le préfixe d'essai doit être sous « essais/ »")
    shutil.rmtree(TRAVAIL, ignore_errors=True)
    (TRAVAIL / "data").mkdir(parents=True)
    prefixe = f"{base}/arret-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}/"
    os.environ.update(VOILACLIP_ENV="dev", DATA_DIR=str(TRAVAIL / "data"), STOCKAGE="objet", S3_PREFIXE=prefixe,
                      DATABASE_URL=f"sqlite:///{(TRAVAIL / 'essai.db').as_posix()}", MIN_FREE_GB="0")
    return prefixe


def _envois_ouverts(objets) -> list[dict]:
    """Envois en plusieurs parties commencés sous le préfixe d'essai et jamais finis (vus par le stockage)."""
    page = objets.client.list_multipart_uploads(Bucket=objets.bucket, Prefix=objets.prefixe)
    return list(page.get("Uploads") or [])


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    prefixe = _preparer_environnement(argv[0] if argv else "essais/fusion")
    taille_mo = int(argv[1]) if len(argv) > 1 else 768
    delai = float(argv[2]) if len(argv) > 2 else 2.0

    from voilaclip import db, jobs, pipeline, storage, worker
    from voilaclip.models import Job
    db.init_db()
    hote = storage.origine_objets().split("//", 1)[1].split(".", 1)[-1]
    print(f"rangement : {storage.mode()} ; hôte du stockage : {hote} ; préfixe d'essai : {prefixe}")
    ok = True

    def constat(vrai: bool, texte: str) -> None:
        nonlocal ok
        ok = ok and vrai
        print(f"{'OK ' if vrai else 'NON'} {texte}", flush=True)

    # Le fichier : un « short » de `taille_mo` Mo d'octets aléatoires (aucun contenu), sous un espace fictif.
    rel = "comptes/" + "a" * 32 + "/" + "b" * 32 + "/shorts/" + "c" * 32 + ".mp4"
    chemin = storage.abs_path(rel)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with open(chemin, "wb") as fh:
        fh.writelines(os.urandom(1024 ** 2) for _ in range(taille_mo))
    taille = chemin.stat().st_size
    objets = storage.objets()

    pipeline.HANDLERS["essai_envoi"] = lambda payload: storage.publier(payload["rel"])
    with db.session() as s:
        job_id = jobs.enqueue(s, "essai_envoi", {"rel": rel}).id

    # Le vrai `os._exit` du worker tuerait l'essai : il devient une sortie qu'on rattrape (rien d'autre ne change).
    sorties: list[int] = []

    def sortie(code: int) -> None:
        sorties.append(code)
        raise SystemExit(code)
    os._exit = sortie   # type: ignore[assignment]

    worker.ecouter_l_arret("essai-arret")
    signal_envoye: list[float] = []

    def arreter() -> None:
        signal_envoye.append(time.monotonic())
        os.kill(os.getpid(), signal.SIGTERM)
    threading.Timer(delai, arreter).start()
    t0 = time.monotonic()
    try:
        worker.run_one("essai-arret", ["essai_envoi"])
        sorti = False
    except SystemExit:
        sorti = True
    fin = time.monotonic()
    envoye = signal_envoye[0] - t0 if signal_envoye else float("nan")
    traverse = fin - signal_envoye[0] if signal_envoye else float("nan")
    constat(sorti and sorties == [0] and traverse < 5.0,
            f"arrêt reçu {envoye:.1f} s après le début de l'envoi de {taille / 1024 ** 2:.0f} Mo ; le worker est sorti "
            f"{traverse:.2f} s plus tard (le lanceur laisse 5 s)")
    with db.session() as s:
        job = s.get(Job, job_id)
        etat = (job.status, job.attempts, job.locked_by)
    constat(etat == ("queued", 0, ""), f"tâche rendue à la file sans essai compté : {etat}")
    constat(objets.tete(rel) is None, "aucun objet à la clé du fichier interrompu (ni entier, ni à moitié)")
    ouverts = _envois_ouverts(objets)
    constat(not ouverts, f"envois en plusieurs parties encore ouverts sous le préfixe : {len(ouverts)}")
    constat(chemin.is_file() and chemin.stat().st_size == taille and not storage.sur(chemin),
            "le fichier local reste entier, et n'est pas dit rangé (le cache ne le retirera pas)")

    # Reprise : la tâche repart sur un worker et range le fichier entier.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    t0 = time.monotonic()
    fait = worker.run_one("essai-reprise", ["essai_envoi"])
    duree = time.monotonic() - t0
    with db.session() as s:
        statut = s.get(Job, job_id).status
    tete = objets.tete(rel)
    constat(fait and statut == "done" and tete is not None and tete["taille"] == taille and storage.sur(chemin),
            f"reprise : tâche « {statut} » en {duree:.1f} s, objet entier rangé ({taille / 1024 ** 2:.0f} Mo, "
            f"{taille / 1024 ** 2 / max(duree, 1e-6):.0f} Mo/s)")

    # Ménage : tout le préfixe d'essai, envois ouverts compris, puis vérification.
    cles = [k for k, _ in objets.lister("")]
    objets.supprimer_cles(cles)
    for envoi in _envois_ouverts(objets):
        objets.client.abort_multipart_upload(Bucket=objets.bucket, Key=envoi["Key"], UploadId=envoi["UploadId"])
    reste, ouverts = list(objets.lister("")), _envois_ouverts(objets)
    constat(not reste and not ouverts, f"ménage : {len(cles)} objet(s) d'essai effacé(s) ; restent {len(reste)} objet(s), "
            f"{len(ouverts)} envoi(s) ouvert(s)")
    shutil.rmtree(TRAVAIL, ignore_errors=True)
    print(f"FIN : {'tout est vérifié' if ok else 'AU MOINS UN CONSTAT EN ÉCHEC'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
