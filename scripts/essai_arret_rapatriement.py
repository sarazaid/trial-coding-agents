"""Essai réel (relecture de la fusion, 16/11) : rapatriement interrompu, rapatriement à deux, verrou périmé pendant
un long envoi — sur un VRAI bucket, sous un préfixe d'essai (machine de développement).

    set -a; . ~/.vc-s3.env; set +a
    python -m scripts.essai_arret_rapatriement essais/fusion [taille en Mo, défaut 512]

Base SQLite et dossier de données jetables sous `.cache/essai-arret-rapatriement/`. Trois épreuves :

1. Le worker reçoit l'arrêt (SIGTERM, un déploiement) PENDANT qu'une tâche rapatrie une vidéo du stockage : il sort
   en quelques secondes, la tâche est rendue sans essai compté, rien d'à moitié écrit ne reste sur le disque (ni le
   fichier, ni un nom provisoire), le verrou du fichier est rendu ; reprise : le fichier revient entier (MD5).
2. Deux processus (deux montages) demandent ensemble la même vidéo absente du disque : un seul la rapatrie.
3. Verrou périmé ramené à 8 s, signature de présence toutes les 2 s, envoi bridé à 8 Mo/s (~30 s) : aucun autre
   worker ne reprend la tâche en double ; contre-épreuve sans signature : la tâche serait reprise.

Ménage : tout le préfixe d'essai, envois inachevés compris. Ni clé ni adresse signée à l'écran.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAVAIL = ROOT / ".cache" / "essai-arret-rapatriement"
REL = "comptes/" + "a" * 32 + "/" + "b" * 32 + "/source.mp4"


def _preparer_environnement(base: str) -> str:
    if not all(os.environ.get(n) for n in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY")):
        raise SystemExit("variables S3_* absentes : charger ~/.vc-s3.env d'abord")
    base = base.strip().strip("/")
    if not base.startswith("essais/") or ".." in base.split("/"):
        raise SystemExit("le préfixe d'essai doit être sous « essais/ »")
    shutil.rmtree(TRAVAIL, ignore_errors=True)
    (TRAVAIL / "data").mkdir(parents=True)
    prefixe = f"{base}/rapatriement-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}/"
    os.environ.update(VOILACLIP_ENV="dev", DATA_DIR=str(TRAVAIL / "data"), STOCKAGE="objet", S3_PREFIXE=prefixe,
                      DATABASE_URL=f"sqlite:///{(TRAVAIL / 'essai.db').as_posix()}", MIN_FREE_GB="0")
    return prefixe


def _md5(chemin: Path) -> str:
    h = hashlib.md5(usedforsecurity=False)     # empreinte de comparaison
    with open(chemin, "rb") as fh:
        while bloc := fh.read(8 * 1024 ** 2):
            h.update(bloc)
    return h.hexdigest()


def _fils(rel: str) -> int:
    """Un « montage » dans son propre processus : demande la vidéo, dit s'il l'a rapatriée lui-même."""
    from voilaclip import objets, storage
    recus = []
    vraie = objets.Objets.recevoir

    def recevoir(self, cle, dest, **kw):
        recus.append(cle)
        return vraie(self, cle, dest, **kw)
    objets.Objets.recevoir = recevoir
    t0 = time.monotonic()
    chemin = storage.local(rel)
    print(json.dumps({"recu": len(recus), "taille": chemin.stat().st_size, "duree": round(time.monotonic() - t0, 2)}),
          flush=True)
    return 0


def _envois_ouverts(o) -> list[dict]:
    page = o.client.list_multipart_uploads(Bucket=o.bucket, Prefix=o.prefixe)
    return list(page.get("Uploads") or [])


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--fils":
        return _fils(argv[1])
    prefixe = _preparer_environnement(argv[0] if argv else "essais/fusion")
    taille_mo = int(argv[1]) if len(argv) > 1 else 512

    from voilaclip import db, jobs, objets, pipeline, storage, worker
    from voilaclip.models import Job
    db.init_db()
    print(f"rangement : {storage.mode()} ; préfixe d'essai : {prefixe}", flush=True)
    ok = True

    def constat(vrai: bool, texte: str) -> None:
        nonlocal ok
        ok = ok and vrai
        print(f"{'OK ' if vrai else 'NON'} {texte}", flush=True)

    chemin = storage.abs_path(REL)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with open(chemin, "wb") as fh:
        fh.writelines(os.urandom(1024 ** 2) for _ in range(taille_mo))
    empreinte, taille = _md5(chemin), chemin.stat().st_size
    t0 = time.monotonic()
    storage.publier(REL)
    print(f"préparation : {taille / 1024 ** 2:.0f} Mo rangés en {time.monotonic() - t0:.1f} s", flush=True)
    o = storage.objets()

    # ------------------------------------------------ 1. arrêt pendant un rapatriement
    chemin.unlink()
    pipeline.HANDLERS["essai_rapatriement"] = lambda payload: storage.local(payload["rel"])
    with db.session() as s:
        job_id = jobs.enqueue(s, "essai_rapatriement", {"rel": REL}).id
    sorties: list[int] = []
    vrai_exit = os._exit

    def sortie(code: int) -> None:
        sorties.append(code)
        raise SystemExit(code)
    os._exit = sortie   # type: ignore[assignment] — le vrai os._exit tuerait l'essai
    worker.ecouter_l_arret("essai-arret")
    envoye: list[float] = []
    debut = time.monotonic()

    def arreter() -> None:
        envoye.append(time.monotonic())
        os.kill(os.getpid(), signal.SIGTERM)
    minuterie = threading.Timer(1.0, arreter)
    minuterie.start()
    try:
        worker.run_one("essai-arret", ["essai_rapatriement"])
        sorti = False
    except SystemExit:
        sorti = True
    fin = time.monotonic()
    minuterie.cancel()
    os._exit = vrai_exit   # type: ignore[assignment]
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    traverse = fin - envoye[0] if envoye else float("nan")
    constat(sorti and sorties == [0] and traverse < 5.0,
            f"arrêt reçu {envoye[0] - debut if envoye else float('nan'):.1f} s après le début du rapatriement de "
            f"{taille / 1024 ** 2:.0f} Mo ; le worker est sorti {traverse:.2f} s plus tard (le lanceur laisse 5 s)")
    with db.session() as s:
        job = s.get(Job, job_id)
        etat = (job.status, job.attempts, job.locked_by)
    constat(etat == ("queued", 0, ""), f"tâche rendue à la file sans essai compté : {etat}")
    restes = sorted(p.name for p in chemin.parent.iterdir())
    constat(restes == [], f"rien d'à moitié écrit sur le disque (fichiers dans le dossier : {restes})")
    fil = threading.Thread(target=worker.run_one, args=("essai-reprise", ["essai_rapatriement"]), daemon=True)
    t0 = time.monotonic()
    fil.start()
    fil.join(300)
    duree = time.monotonic() - t0
    with db.session() as s:
        statut = s.get(Job, job_id).status
    constat(not fil.is_alive() and statut == "done" and chemin.is_file() and _md5(chemin) == empreinte
            and storage.sur(chemin),
            f"reprise (verrou du fichier rendu) : tâche « {statut} » en {duree:.1f} s, fichier entier, MD5 identique "
            f"({taille / 1024 ** 2 / max(duree, 1e-6):.0f} Mo/s)")

    # ------------------------------------------------ 2. deux montages rapatrient la même vidéo
    chemin.unlink()
    procs = [subprocess.Popen([sys.executable, "-m", "scripts.essai_arret_rapatriement", "--fils", REL],
                              cwd=ROOT, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    rendus = []
    for p in procs:
        sortie_fils, _ = p.communicate(timeout=300)
        lignes = [ligne for ligne in sortie_fils.splitlines() if ligne.startswith("{")]
        rendus.append((p.returncode, json.loads(lignes[-1]) if lignes else {}))
    recus = sum(r.get("recu", 0) for _, r in rendus)
    constat(all(code == 0 and r.get("taille") == taille for code, r in rendus) and recus == 1
            and _md5(chemin) == empreinte,
            f"deux processus ensemble : {recus} rapatriement(s), chacun a trouvé le fichier entier "
            f"({', '.join(str(r.get('duree')) + ' s' for _, r in rendus)}) ; MD5 identique")

    # ------------------------------------------------ 3. verrou périmé pendant un long envoi
    vrai_transfert = objets._transfert
    objets._transfert = lambda max_bandwidth=None: vrai_transfert(8 * 1024 ** 2)      # envoi bridé à 8 Mo/s
    jobs.STALE_AFTER = timedelta(seconds=8)
    pipeline.HANDLERS["essai_envoi"] = lambda payload: storage.publier(payload["rel"])

    def epreuve(rel: str, mo: int, facteur: float) -> tuple[list[str], int, str, float]:
        """Envoi de `mo` Mo, signature tous les 60 s × `facteur` ; un autre worker tente de réclamer chaque seconde."""
        c = storage.abs_path(rel)
        c.parent.mkdir(parents=True, exist_ok=True)
        with open(c, "wb") as fh:
            fh.writelines(os.urandom(1024 ** 2) for _ in range(mo))

        class Signature(threading.Event):
            def wait(self, timeout=None):
                return super().wait(None if timeout is None else timeout * facteur)
        worker.threading = types.SimpleNamespace(Event=Signature, Thread=threading.Thread)
        signatures: list[str] = []
        vraie_signature = jobs.heartbeat
        jobs.heartbeat = lambda i: (signatures.append(i), vraie_signature(i))
        with db.session() as s:
            jid = jobs.enqueue(s, "essai_envoi", {"rel": rel}).id
        pris: list[str] = []
        fini = threading.Event()

        def autre_worker() -> None:
            while not fini.wait(1.0):
                j = jobs.claim("autre-worker", ["essai_envoi"])
                if j is not None:
                    pris.append(j.id)
        threading.Thread(target=autre_worker, daemon=True).start()
        t = time.monotonic()
        worker.run_one("essai-long", ["essai_envoi"])
        d = time.monotonic() - t
        fini.set()
        jobs.heartbeat = vraie_signature
        worker.threading = threading
        with db.session() as s:
            st = s.get(Job, jid).status
        return pris, len(signatures), st, d

    pris, n, statut, duree = epreuve(REL.replace("source.mp4", "shorts/" + "c" * 32 + ".mp4"), 256, 1 / 30)
    constat(not pris and n >= 8 and statut == "done",
            f"envoi de 256 Mo en {duree:.0f} s (verrou périmé à 8 s) : {n} signature(s), reprise en double par un "
            f"autre worker : {len(pris)}, tâche « {statut} »")
    pris, n, statut, duree = epreuve(REL.replace("source.mp4", "shorts/" + "d" * 32 + ".mp4"), 128, 1000.0)
    constat(bool(pris) and n == 0,
            f"contre-épreuve sans signature : envoi de 128 Mo en {duree:.0f} s, la tâche a été reprise par un autre "
            f"worker ({len(pris)} fois) : l'épreuve voit bien le défaut")
    objets._transfert = vrai_transfert

    # ------------------------------------------------ ménage
    cles = [k for k, _ in o.lister("")]
    o.supprimer_cles(cles)
    for envoi in _envois_ouverts(o):
        o.client.abort_multipart_upload(Bucket=o.bucket, Key=envoi["Key"], UploadId=envoi["UploadId"])
    reste, ouverts = list(o.lister("")), _envois_ouverts(o)
    constat(not reste and not ouverts, f"ménage : {len(cles)} objet(s) d'essai effacé(s) ; restent {len(reste)} objet(s), "
            f"{len(ouverts)} envoi(s) ouvert(s)")
    shutil.rmtree(TRAVAIL, ignore_errors=True)
    print(f"FIN : {'tout est vérifié' if ok else 'AU MOINS UN CONSTAT EN ÉCHEC'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
