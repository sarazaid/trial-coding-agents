"""Essai réel de la migration par tâches de fond (voilaclip/migration.py), sur la machine de développement.

Installation jetable : base PostgreSQL et DATA_DIR temporaires, quelques centaines de Mo de faux fichiers durables
(octets aléatoires, aucun contenu) ; le VRAI bucket de préprod sous un préfixe d'essai ; le vrai lanceur du conteneur
(`voilaclip.serve` : le site et ses workers, dont le worker dédié WORKERS_MIGRATION=1), le site n'écoutant que
127.0.0.1 ; les routes de l'API d'administration appelées en HTTP.

    set -a; . ~/.vc-s3.env; set +a
    python -m scripts.essai_migration essais/migration [Mo au total, défaut 560] [débit Mo/s, défaut 8] [passe en s, défaut 25]

Constats : à blanc ; migration par passes au débit demandé ; arrêt du conteneur (SIGTERM au lanceur, comme un
déploiement) pendant l'envoi d'un gros fichier, puis redémarrage : tâche rendue sans essai compté, reprise sans
renvoyer ce qui était déjà rangé (dates de dépôt des objets), envoi en plusieurs parties interrompu abandonné ; un
short « en cours de montage » (écrit en place pendant la migration) jamais rangé à moitié, rangé entier une fois
calme ; état lu pendant et après ; chaque fichier durable au bucket, entier, à sa date ; rien supprimé du disque ;
relance sans rien envoyer ; orphelins et retour arrière à blanc ; ménage du préfixe d'essai (vérifié vide) et de la
base. Ni clé ni adresse signée à l'écran ni au journal.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAVAIL = ROOT / ".cache" / "essai-migration"
PG = "postgresql://postgres:dev@127.0.0.1:5432"
MIO = 1024 ** 2


def lanceur() -> None:
    """Le lanceur du conteneur (`voilaclip.serve`, inchangé), le site n'écoutant que 127.0.0.1."""
    import uvicorn

    class Config(uvicorn.Config):
        def __init__(self, *args, **kwargs):
            kwargs["host"] = "127.0.0.1"
            super().__init__(*args, **kwargs)
    uvicorn.Config = Config
    from voilaclip import serve
    serve.main()


class Essai:
    def __init__(self, base: str, total_mo: int, debit: float, passe: int):
        if not all(os.environ.get(n) for n in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY")):
            raise SystemExit("variables S3_* absentes : charger ~/.vc-s3.env d'abord")
        base = base.strip().strip("/")
        if not base.startswith("essais/") or ".." in base.split("/"):
            raise SystemExit("le préfixe d'essai doit être sous « essais/ »")
        horo = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        self.base, self.prefixe = base + "/", f"{base}/{horo}/"
        self.total_mo, self.debit, self.passe = total_mo, debit, passe
        self.nom_base = f"vc_essai_migration_{horo.lower()}"
        self.jeton = secrets.token_urlsafe(32)
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            self.port = so.getsockname()[1]
        self.secrets_a_taire = [os.environ["S3_ACCESS_KEY"], os.environ["S3_SECRET_KEY"], self.jeton]
        self.ok = True
        self.proc: subprocess.Popen | None = None
        self.n_lanceur = 0

    # ------------------------------------------------------------ outils

    def constat(self, vrai: bool, texte: str) -> None:
        self.ok = self.ok and vrai
        print(f"{'OK ' if vrai else 'NON'} {texte}", flush=True)

    def http(self, methode: str, chemin: str, corps=None) -> tuple[int, object]:
        donnees = json.dumps(corps).encode() if corps is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{chemin}", data=donnees, method=methode,
                                     headers={"Authorization": f"Bearer {self.jeton}",
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"null")

    def etat(self) -> dict:
        code, corps = self.http("GET", "/api/admin/stockage")
        if code != 200:
            raise RuntimeError(f"GET /api/admin/stockage : {code}")
        return corps

    def preparer(self) -> None:
        import psycopg
        shutil.rmtree(TRAVAIL, ignore_errors=True)
        (TRAVAIL / "data").mkdir(parents=True)
        with psycopg.connect(f"{PG}/postgres", autocommit=True) as cx:
            cx.execute(f'CREATE DATABASE "{self.nom_base}"')
        self.env = {**os.environ, "VOILACLIP_ENV": "dev", "DEV_LOGIN": "0", "DATA_DIR": str(TRAVAIL / "data"),
                    "DATABASE_URL": f"postgresql+psycopg://postgres:dev@127.0.0.1:5432/{self.nom_base}",
                    "STOCKAGE": "local", "S3_PREFIXE": self.prefixe, "ADMIN_API_TOKEN": self.jeton,
                    "WORKERS_MIGRATION": "1", "WORKERS_LONGS": "0", "WORKERS_MONTAGE": "0", "WORKER_IN_WEB": "1",
                    "PORT": str(self.port), "BASE_URL": f"http://127.0.0.1:{self.port}", "MIN_FREE_GB": "0",
                    "MIGRATION_PASSE_SECONDES": str(self.passe), "TRANSCRIBE_BACKEND": "none",
                    "OPENAI_BASE_URL": "", "OPENAI_API_KEY": "", "PYTHONUNBUFFERED": "1"}
        os.environ.update(self.env)
        from voilaclip import config, db
        config.reload_settings()
        db.reset_engine()
        db.init_db()

    def remplir(self) -> None:
        """2 espaces × 2 vidéos : la vidéo d'origine (15 % du total chacune), 4 shorts (2,3 %), 3 images par short ;
        et ce qui ne part jamais : un fichier de travail, un fichier provisoire."""
        from voilaclip import db, storage
        from voilaclip.models import Account, Moment, Short, Source
        unite = self.total_mo / 100
        self.durables: dict[str, int] = {}
        self.laisses: list[str] = []

        def ecrire(chemin: Path, octets: int) -> str:
            chemin.parent.mkdir(parents=True, exist_ok=True)
            with open(chemin, "wb") as fh:
                reste = octets
                while reste > 0:
                    fh.write(os.urandom(min(MIO, reste)))
                    reste -= MIO
            return storage.rel(chemin)
        with db.session() as s:
            for n in range(2):
                acc = Account(name=f"Essai migration {n + 1}")
                s.add(acc)
                s.flush()
                for _ in range(2):
                    src = Source(account_id=acc.id, kind="upload", status="ready", title="Essai", duration=600.0)
                    s.add(src)
                    s.flush()
                    dossier = storage.source_dir(acc.id, src.id)
                    rel = ecrire(dossier / "source.mp4", int(15 * unite * MIO))
                    src.file_path = rel
                    self.durables[rel] = int(15 * unite * MIO)
                    for k in range(4):
                        m = Moment(account_id=acc.id, source_id=src.id, start=k * 60, end=k * 60 + 30, peak=k * 60 + 15,
                                   auto_start=k * 60, auto_end=k * 60 + 30)
                        s.add(m)
                        s.flush()
                        sh = Short(account_id=acc.id, source_id=src.id, moment_id=m.id, status="ready")
                        s.add(sh)
                        s.flush()
                        taille = int((2.0 + 0.2 * k) * unite * MIO)
                        sh.video_path = ecrire(dossier / "shorts" / f"{sh.id}.mp4", taille)
                        self.durables[sh.video_path] = taille
                        for nom in ("miniature-0.jpg", "miniature-1.jpg", "intro.jpg"):
                            rel = ecrire(dossier / "shorts" / f"{sh.id}-{nom}", 40 * 1024)
                            self.durables[rel] = 40 * 1024
                    self.laisses.append(ecrire(dossier / "w" / "analyse" / "audio.pcm", MIO))
                    self.laisses.append(ecrire(dossier / "shorts" / "x.mp4.partiel", MIO))
            # Les fichiers d'une vraie installation sont là depuis longtemps (pas « en cours d'écriture »).
            vieux = time.time() - 3600
            for rel in [*self.durables, *self.laisses]:
                os.utime(storage.abs_path(rel), (vieux, vieux))
            # Un short que ffmpeg écrit EN PLACE pendant la migration (voir `ecrivain`) : jamais rangé à moitié.
            m = Moment(account_id=acc.id, source_id=src.id, start=300, end=330, peak=315, auto_start=300, auto_end=330)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc.id, source_id=src.id, moment_id=m.id, status="rendering")
            s.add(sh)
            s.flush()
            self.en_montage = ecrire(dossier / "shorts" / f"{sh.id}.mp4", MIO)
        total = sum(self.durables.values())
        print(f"installation jetable : {len(self.durables)} fichiers durables ({total / 1024 ** 3:.2f} Go), "
              f"{len(self.laisses)} fichiers de travail ou provisoires ; préfixe d'essai : {self.prefixe}", flush=True)

    def demarrer(self) -> float:
        self.n_lanceur += 1
        journal = open(TRAVAIL / f"lanceur-{self.n_lanceur}.log", "w")   # noqa: SIM115 — fermé avec le processus
        self.proc = subprocess.Popen([sys.executable, "-m", "scripts.essai_migration", "--lanceur"], cwd=ROOT,
                                     env=self.env, stdout=journal, stderr=subprocess.STDOUT, start_new_session=True)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 60:
            try:
                self.etat()
                return time.monotonic() - t0
            except (OSError, RuntimeError):
                time.sleep(0.3)
        raise RuntimeError("le site ne répond pas")

    def arreter(self) -> tuple[float, int | None]:
        """SIGTERM au lanceur (comme Docker au premier processus d'un conteneur) ; rend (secondes, code de sortie)."""
        t0 = time.monotonic()
        self.proc.send_signal(signal.SIGTERM)
        try:
            code = self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = None
        return time.monotonic() - t0, code

    def journal(self, n: int) -> str:
        return (TRAVAIL / f"lanceur-{n}.log").read_text(encoding="utf-8", errors="replace")

    def attendre(self, condition, delai: float, *, toutes: float = 1.0, afficher: bool = False) -> dict:
        t0, dernier = time.monotonic(), 0.0
        while True:
            e = self.etat()
            if afficher and time.monotonic() - dernier >= 4:
                dernier = time.monotonic()
                self.afficher(e)
            if condition(e):
                return e
            if time.monotonic() - t0 > delai:
                raise RuntimeError("délai dépassé")
            time.sleep(toutes)

    @staticmethod
    def afficher(e: dict) -> None:
        m, op = e.get("migration") or {}, e.get("operation") or {}
        en_cours = m.get("en_cours") or {}
        print(f"    état : opération {op.get('operation', '—')} ({op.get('etat', '—')}) ; migration {m.get('etat')}, "
              f"passe {m.get('passes')}, {m.get('fichiers_ranges')}/{m.get('fichiers_total')} fichiers, "
              f"{m.get('go_ranges')}/{m.get('go_total')} Go, débit moyen {m.get('debit_moyen_mo_s')} Mo/s, "
              f"reste {m.get('temps_restant')}"
              + (f", en cours : {en_cours.get('taille', 0) / MIO:.0f} Mo" if en_cours else "")
              + (f", {m['en_ecriture']} en cours d'écriture" if m.get("en_ecriture") else ""), flush=True)

    def ecrivain(self, arret) -> None:
        """Comme ffmpeg qui monte un short en place : 256 Ko de plus chaque seconde, jusqu'à `arret`."""
        from voilaclip import storage
        chemin = storage.abs_path(self.en_montage)
        while not arret.wait(1.0):
            with open(chemin, "ab") as fh:
                fh.write(os.urandom(256 * 1024))

    def ranges_sur_le_disque(self) -> set[str]:
        from voilaclip import migration
        r = migration.Ranges.ouvrir()
        r.fermer()
        return set(r.cles)

    # ------------------------------------------------------------ l'essai

    def derouler(self) -> None:
        from sqlalchemy import select

        from voilaclip import db, migration, storage
        from voilaclip.models import Job
        objets = storage.objets()
        print(f"rangement : {storage.mode()} ; préfixe d'essai {self.prefixe} ; débit {self.debit:g} Mo/s ; passes "
              f"de {self.passe} s", flush=True)
        duree = self.demarrer()
        self.constat(True, f"lanceur 1 démarré en {duree:.1f} s (site sur 127.0.0.1, worker dédié au stockage)")

        # 1. À blanc.
        code, corps = self.http("POST", "/api/admin/stockage/operations", {"operation": "a_blanc", "debit": self.debit})
        self.constat(code == 202, f"POST a_blanc : {code}")
        e = self.attendre(lambda e: e["operation"] is None and (e["bilans"].get("a_blanc") or {}).get("code") is not None,
                          60)
        b = e["bilans"]["a_blanc"]
        for ligne in b.get("lignes") or []:
            print(f"    {ligne[:160]}", flush=True)
        self.constat(b["code"] == 0 and b["a_ranger"] == len(self.durables) + 1 and e["acces"]["ok"] is True
                     and b["tache"]["statut"] == "done",
                     f"à blanc : {b['a_ranger']} fichiers à ranger ({b['go_a_ranger']} Go), environ "
                     f"{migration.duree_texte(b['duree_estimee_s'])} ; accès au stockage vérifié ; rien d'envoyé "
                     f"({len(list(objets.lister('')))} objet sous le préfixe)")

        # 2. Migration ; arrêt du conteneur pendant l'envoi d'un gros fichier, à la deuxième passe au moins. Pendant
        # ce temps, un short s'écrit en place (montage).
        import threading
        fin_montage = threading.Event()
        fil = threading.Thread(target=self.ecrivain, args=(fin_montage,), daemon=True)
        fil.start()
        code, corps = self.http("POST", "/api/admin/stockage/operations", {"operation": "migrer", "debit": self.debit})
        self.constat(code == 202, f"POST migrer : {code} ({corps.get('etat') if isinstance(corps, dict) else corps})")
        code, corps = self.http("POST", "/api/admin/stockage/operations", {"operation": "a_blanc"})
        self.constat(code == 409, f"une seule opération à la fois : POST a_blanc pendant la migration → {code}")
        etat_local = migration.dossier() / "etat.json"
        t0, dernier, en_cours = time.monotonic(), 0.0, None
        while time.monotonic() - t0 < 240:
            try:
                mig = json.loads(etat_local.read_text(encoding="utf-8")).get("migration") or {}
            except (OSError, ValueError):
                mig = {}
            if time.monotonic() - dernier >= 4:
                dernier = time.monotonic()
                self.afficher(self.etat())
            en_cours = mig.get("en_cours")
            if (mig.get("passes") or 0) >= 2 and en_cours and en_cours["taille"] >= 64 * MIO and \
                    (datetime.now(UTC) - datetime.fromisoformat(en_cours["depuis"])).total_seconds() >= 2:
                break
            if mig.get("etat") == "finie":
                break
            time.sleep(0.25)
        self.constat(bool(en_cours) and mig.get("etat") == "en cours",
                     f"gros fichier en cours d'envoi à la passe {mig.get('passes')} : "
                     f"{(en_cours or {}).get('taille', 0) / MIO:.0f} Mo")
        avant = self.ranges_sur_le_disque()
        fin_montage.set()                                   # le montage finit au moment du déploiement
        fil.join(5)
        chemin_montage = storage.abs_path(self.en_montage)
        self.durables[self.en_montage] = chemin_montage.stat().st_size
        self.constat(objets.tete(self.en_montage) is None and self.en_montage not in avant,
                     f"short en cours de montage ({chemin_montage.stat().st_size / MIO:.1f} Mo, écrit chaque seconde "
                     "pendant la migration) : jamais envoyé ni noté rangé tant qu'il s'écrivait")
        secondes, code = self.arreter()
        journal1 = self.journal(1)
        self.constat(code == 0 and secondes < 10 and "1 tâche(s) rendue(s) à la file" in journal1,
                     f"SIGTERM au lanceur : sorti en {secondes:.1f} s (code {code}) ; « "
                     f"{next((ligne.split(' INFO ')[-1] for ligne in journal1.splitlines() if '1 tâche(s) rendue(s)' in ligne), '?')} » ; "
                     f"{len(avant)} fichier(s) noté(s) rangé(s) avant l'arrêt")
        with db.session() as s:
            job = s.scalar(select(Job).where(Job.kind == "stockage_migrer").order_by(Job.created_at.desc()).limit(1))
            vu = (job.status, job.attempts, job.locked_by, job.error)
        self.constat(vu[:3] == ("queued", 0, ""), f"tâche rendue à la file sans essai compté : {vu}")
        cle_en_cours = (en_cours or {}).get("cle", "")
        self.constat(bool(cle_en_cours) and objets.tete(cle_en_cours) is None and cle_en_cours not in avant,
                     "aucun objet à la clé du fichier interrompu (ni entier, ni à moitié), et il n'est pas noté rangé")
        envois_ouverts = objets.client.list_multipart_uploads(Bucket=objets.bucket, Prefix=objets.prefixe)
        print(f"    envois en plusieurs parties laissés ouverts par l'arrêt : {len(envois_ouverts.get('Uploads') or [])}",
              flush=True)

        # 3. Redémarrage (le déploiement suivant) : la migration reprend où elle en était. Les dates de dépôt des objets
        # séparent ce qui a été envoyé avant l'arrêt de ce qui l'a été après (3 s d'écart : horloges du stockage).
        time.sleep(3)
        t_reprise = datetime.now(UTC)
        duree = self.demarrer()
        self.constat(True, f"lanceur 2 démarré en {duree:.1f} s")
        e = self.attendre(lambda e: (e["migration"] or {}).get("etat") == "finie" and e["operation"] is None, 600,
                          afficher=True)
        self.afficher(e)
        m, b = e["migration"], e["bilans"]["migrer"]
        print(f"    bilan : {b['resume']}", flush=True)
        self.constat(b["code"] == 0 and m["fichiers_ranges"] == len(self.durables) and m["fichiers_restants"] == 0
                     and b["tache"]["statut"] == "done" and m["passes"] >= 3,
                     f"migration finie en {m['passes']} passes : {m['fichiers_ranges']} fichiers ({m['go_ranges']} Go)")
        self.constat(m["debit_moyen_mo_s"] is not None and m["debit_moyen_mo_s"] <= self.debit * 1.15,
                     f"débit moyen mesuré {m['debit_moyen_mo_s']} Mo/s pour {self.debit:g} demandés")
        restes = objets.client.list_multipart_uploads(Bucket=objets.bucket, Prefix=objets.prefixe).get("Uploads") or []
        abandon = [ligne.split(" INFO ")[-1] for ligne in self.journal(2).splitlines() if "envoi interrompu" in ligne]
        self.constat(not restes and bool(abandon),
                     f"envoi en plusieurs parties laissé par l'arrêt : abandonné à la reprise ({len(restes)} encore "
                     f"ouvert) ; « {(abandon or ['?'])[0][:140]} »")
        # Le bucket : chaque fichier durable, entier, à sa date ; rien d'autre ; rien n'a quitté le disque.
        vus = dict(objets.lister(""))
        self.constat(set(vus) == set(self.durables) and all(vus[k] == t for k, t in self.durables.items()),
                     f"bucket : exactement les {len(self.durables)} fichiers durables, à la bonne taille (ni fichier de "
                     "travail, ni provisoire)")
        tetes = {k: objets.tete(k) for k in self.durables}
        dates_ok = all((t["meta"] or {}).get("mtime-ns") == str(storage.abs_path(k).stat().st_mtime_ns)
                       for k, t in tetes.items())
        self.constat(dates_ok, "chaque objet porte la date de modification de son fichier (storage.sur le reconnaîtra)")
        renvoyes = sorted(k for k in avant if tetes[k]["modifie"] >= t_reprise)
        apres = [k for k in self.durables if tetes[k]["modifie"] >= t_reprise]
        self.constat(not renvoyes and len(apres) == len(self.durables) - len(avant) and cle_en_cours in apres,
                     f"reprise : {len(avant)} fichier(s) rangé(s) avant l'arrêt, aucun renvoyé (date de dépôt avant "
                     f"le redémarrage) ; {len(apres)} envoyé(s) après, dont le fichier interrompu ; "
                     f"{m['deja_ranges_reconnus']} reconnu(s) au stockage")
        self.constat(all(storage.abs_path(k).is_file() for k in [*self.durables, *self.laisses]),
                     "rien n'a été supprimé du disque")
        journal2 = self.journal(2)
        passes = [ligne.split("stockage migrer : ", 1)[1] for ligne in journal1.splitlines() + journal2.splitlines()
                  if "stockage migrer : passe" in ligne or "stockage migrer : migration" in ligne]
        for ligne in passes:
            print(f"    journal : {ligne[:170]}", flush=True)
        tout = journal1 + journal2
        self.constat(not any(x in tout for x in self.secrets_a_taire) and "X-Amz-Signature" not in tout,
                     "journal sans clé ni adresse signée")

        # 4. Relance (delta) : rien à envoyer, rien relu.
        code, _ = self.http("POST", "/api/admin/stockage/operations", {"operation": "migrer"})
        e = self.attendre(lambda e: e["operation"] is None and (e["migration"] or {}).get("etat") == "finie"
                          and (e["migration"] or {}).get("passes") == 1, 60)
        m = e["migration"]
        self.constat(code == 202 and m["envoyes"] == 0 and m["deja_ranges_reconnus"] == 0,
                     f"relance : {m['fichiers_ranges']} fichiers déjà rangés d'après l'état, {m['envoyes']} envoyé, "
                     f"{m['deja_ranges_reconnus']} relu au stockage, passe de {m['derniere_passe']['duree_s']} s")

        # 5. Orphelins et retour arrière, à blanc.
        for operation, attendu in (("orphelins", "0 orphelin(s)"), ("rapatrier", "0 à ramener")):
            code, _ = self.http("POST", "/api/admin/stockage/operations", {"operation": operation})
            e = self.attendre(lambda e, o=operation: e["operation"] is None
                              and (e["bilans"].get(o) or {}).get("code") is not None, 60)
            b = e["bilans"][operation]
            self.constat(code == 202 and b["code"] == 0 and any(attendu in r for r in b.get("resumes") or []),
                         f"{operation} à blanc : {' / '.join(b.get('resumes') or [])[:200]}")
        e = self.etat()
        self.constat(e["cache"]["go"] is not None and e["disque"]["libre_go"] is not None and e["rangement"] == "local",
                     f"état : rangement {e['rangement']}, cache {e['cache']['go']} Go, disque libre "
                     f"{e['disque']['libre_go']} Go, accès vérifié le {e['acces']['verifie_le']}")

    def menage(self) -> None:
        from voilaclip import db, storage
        from voilaclip.objets import Objets
        if self.proc is not None and self.proc.poll() is None:
            self.arreter()
        objets = storage.objets()
        cles = [k for k, _ in objets.lister("")]
        if cles:
            objets.supprimer_cles(cles)
        tout = Objets(objets.client, objets.bucket, self.base)       # tout le préfixe d'essai du lot
        restes = [k for k, _ in tout.lister("")]
        if restes:
            tout.supprimer_cles(restes)
        ouverts = tout.client.list_multipart_uploads(Bucket=tout.bucket, Prefix=self.base).get("Uploads") or []
        for envoi in ouverts:
            tout.client.abort_multipart_upload(Bucket=tout.bucket, Key=envoi["Key"], UploadId=envoi["UploadId"])
        reste = list(tout.lister(""))
        encore = tout.client.list_multipart_uploads(Bucket=tout.bucket, Prefix=self.base).get("Uploads") or []
        self.constat(not reste and not encore,
                     f"ménage : {len(cles) + len(restes)} objet(s) et {len(ouverts)} envoi(s) inachevé(s) effacés sous "
                     f"{self.base} ; restent {len(reste)} objet(s), {len(encore)} envoi(s)")
        db.reset_engine()
        import psycopg
        with psycopg.connect(f"{PG}/postgres", autocommit=True) as cx:
            cx.execute(f'DROP DATABASE IF EXISTS "{self.nom_base}" WITH (FORCE)')
        shutil.rmtree(TRAVAIL, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--lanceur"]:
        lanceur()
        return 0
    essai = Essai(argv[0] if argv else "essais/migration", int(argv[1]) if len(argv) > 1 else 560,
                  float(argv[2]) if len(argv) > 2 else 8.0, int(argv[3]) if len(argv) > 3 else 25)
    essai.preparer()
    try:
        essai.remplir()
        essai.derouler()
    except Exception as exc:  # noqa: BLE001 — l'essai dit ce qui a manqué, puis fait le ménage quand même
        essai.constat(False, f"essai interrompu : {type(exc).__name__} : {str(exc)[:300]}")
        for n in range(1, essai.n_lanceur + 1):
            print(f"--- fin du journal du lanceur {n} ---\n" + "\n".join(essai.journal(n).splitlines()[-25:]))
    finally:
        essai.menage()
    print(f"FIN : {'tout est vérifié' if essai.ok else 'AU MOINS UN CONSTAT EN ÉCHEC'}", flush=True)
    return 0 if essai.ok else 1


if __name__ == "__main__":
    sys.exit(main())
