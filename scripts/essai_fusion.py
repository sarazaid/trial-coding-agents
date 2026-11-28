"""Essais réels de la fusion du lot « créatif » avec les workers de main (16/11), par de VRAIS processus worker.

    python -m scripts.essai_fusion deux      # deux shorts de la MÊME vidéo montés en même temps par deux workers
    python -m scripts.essai_fusion reprise   # un montage arrêté en plein milieu (SIGTERM d'un déploiement, puis
                                             # SIGKILL et verrou périmé), relancé par un autre worker : même short
    python -m scripts.essai_fusion retrait   # le média posé RETIRÉ par l'administration au milieu du montage (en
                                             # cours, puis montage arrêté et relancé) : short prêt sans lui

Base PostgreSQL jetable (`essai_fusion_creatif` sur 127.0.0.1, celle de la machine de développement), dossier de
données `data/essai-fusion/` (ignoré par git). Tout est fabriqué ici (scripts/essai_effets.py : mire, fausse webcam,
bips ; une image dessinée pour la bibliothèque) : aucun média de tiers. Chaque short a sa RÉFÉRENCE, montée seule et
dans ce processus avant l'essai ; il est jugé par l'empreinte de ses images et de son son décodés (framemd5). La
recette porte des effets (style dynamique), leurs effets sonores, un insert de la bibliothèque et la musique de fond
(espace en « automatique ») : tout ce que le lot ajoute au montage. Une planche (une image toutes les 0,5 s) de
chaque référence est écrite à côté. Aucun e-mail, aucun appel réseau.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

from scripts import essai_casse
from scripts import essai_effets as ee

SORTIE = ee.RACINE / "data" / "essai-fusion"
BASE = "essai_fusion_creatif"
PG = os.environ.get("ESSAI_PG", "postgresql://postgres:dev@127.0.0.1:5432")
ATTENTE_MAX = 900.0


def _env() -> dict:
    env = {**os.environ, "VOILACLIP_ENV": "test", "DATA_DIR": str(SORTIE / "donnees"),
           "DATABASE_URL": f"{PG}/{BASE}", "TRANSCRIBE_BACKEND": "none", "OPENAI_BASE_URL": "", "OPENAI_API_KEY": "",
           "REVENUEOS_API_KEY": "", "CONTACT_BACKEND_URL": "", "ZERNIO_API_KEY": "", "DEV_LOGIN": "1",
           "BASE_URL": "http://localhost", "INSERTS_PERSO": "1", "WORKER_POLL_SECONDS": "0.5",
           "PYTHONPATH": str(ee.RACINE)}
    os.environ.update(env)
    return env


def _base_neuve() -> None:
    import psycopg
    with psycopg.connect(f"{PG}/postgres", autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {BASE} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {BASE}")
    from voilaclip import config, db
    config.reload_settings()
    db.reset_engine()
    db.init_db()


def _preparer(n_shorts: int) -> dict:
    """Un espace, UNE vidéo, `n_shorts` moments et leurs shorts (une mort à 26 s, une victoire à 50 s), une image de
    la bibliothèque posée en incrustation dans le premier. Espace : style dynamique, musique « automatique »."""
    from voilaclip import db
    from voilaclip.media import effets
    from voilaclip.models import Account, Moment, Short, Source
    source = ee.fabriquer_source(SORTIE / "source.mp4")
    ids = ee.creer_short(source, "fusion", style="dynamique")
    medias = ee.medias_d_essai(ids["compte"])
    shorts = [ids["short"]]
    with db.session() as s:
        acc = s.get(Account, ids["compte"])
        acc.settings = {**(acc.settings or {}), "musique_fond": "auto", "effets_sonores": True}
        sh = s.get(Short, ids["short"])
        recette = effets.ajouter(effets.nouvelle(None), "insert", "apres_pic",
                                 {"media": medias["image"], "mode": "incrustation", "coin": "haut_droite",
                                  "duree": "2"})
        sh.variants = {**(sh.variants or {}), "montage": recette}
        if n_shorts > 1:
            m = Moment(account_id=ids["compte"], source_id=ids["source"], start=42.0, end=60.0, peak=ee.VICTOIRE,
                       auto_start=42.0, auto_end=60.0, labels=["victory"], signals={"loud": 0.7}, score=1.1,
                       transcript=[], avis={})
            s.add(m)
            s.flush()
            autre = Short(account_id=ids["compte"], source_id=ids["source"], moment_id=m.id, status="queued",
                          title="Essai fusion 2", variants={"hooks": ["LA VICTOIRE"]}, video_path="")
            s.add(autre)
            s.flush()
            shorts.append(autre.id)
        s.get(Source, ids["source"]).status = "rendering"
    return {**ids, "shorts": shorts}


def _etat_initial(shorts: list[str]) -> dict:
    from voilaclip import db
    from voilaclip.models import Moment, Short
    with db.session() as s:
        return {sid: {"variants": json.loads(json.dumps(s.get(Short, sid).variants or {})),
                      "transcript": json.loads(json.dumps(s.get(Moment, s.get(Short, sid).moment_id).transcript or []))}
                for sid in shorts}


def _remettre(etat: dict, source_id: str) -> None:
    """Chaque short comme avant sa référence : jamais monté, même recette ; la vidéo « en montage »."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        for sid, avant in etat.items():
            sh = s.get(Short, sid)
            sh.status, sh.error, sh.video_path, sh.thumbs, sh.variants = "queued", "", "", [], avant["variants"]
            sh.title, sh.description, sh.hashtags, sh.duration = sh.title, "", [], 0.0
            s.get(Moment, sh.moment_id).transcript = avant["transcript"]
        s.get(Source, source_id).status = "rendering"


def _copie_du_short(sid: str, nom: str) -> tuple[Path, dict]:
    from voilaclip import db, storage
    from voilaclip.models import Short
    with db.session() as s:
        sh = s.get(Short, sid)
        if sh.status != "ready":
            raise RuntimeError(f"short {sid[:8]} : {sh.status} {sh.error}")
        copie = SORTIE / f"{nom}.mp4"
        shutil.copyfile(storage.abs_path(sh.video_path), copie)
        montage = (sh.variants or {}).get("montage") or {}
        resume = {"duree": sh.duration, "style": montage.get("applique"),
                  "effets": [f"{e['nom']}@{e.get('ts')}" + (f"+{e['son']}" if e.get("son") else "")
                             + (f" ({e['ignore']})" if e.get("ignore") else "") for e in montage.get("effets") or []],
                  "musique": (montage.get("son") or {}).get("posee") or "", "raison": (montage.get("son") or {}).get("raison")}
        return copie, resume


def _reference(sid: str, nom: str) -> dict:
    from voilaclip import pipeline
    debut = time.monotonic()
    pipeline.render_short({"short_id": sid})
    secondes = time.monotonic() - debut
    copie, resume = _copie_du_short(sid, nom)
    empreinte = essai_casse._empreinte_video(copie)
    images = math.ceil(resume["duree"] / 0.5)
    for page, depart in enumerate(range(0, min(images, 84), 28)):
        ee.planche(copie, SORTIE / f"{nom}-{page + 1}.jpg", depart * 0.5, 0.5, min(28, images - depart), 7)
    print(f"[fusion] référence {nom} : {secondes:.1f} s, {resume}, empreinte {empreinte}", flush=True)
    return {"secondes": round(secondes, 1), "empreinte": empreinte, **resume}


def _worker(env: dict, nom: str) -> subprocess.Popen:
    journal = open(SORTIE / f"worker-{nom}.log", "w", encoding="utf-8")   # noqa: SIM115 — fermé avec le processus
    return subprocess.Popen([sys.executable, "-m", "voilaclip.worker", "--kinds", "render"], env=env, cwd=ee.RACINE,
                            stdout=journal, stderr=subprocess.STDOUT, start_new_session=True)


def _arreter(proc: subprocess.Popen, sig: int = signal.SIGTERM, groupe_apres: float = 3.0) -> None:
    """Le signal au worker ; puis, comme le conteneur qui s'éteint, tout son groupe (ses ffmpeg) disparaît."""
    try:
        proc.send_signal(sig)
        proc.wait(timeout=groupe_apres + 5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=10)


def _attendre(shorts: list[str], etats=("ready", "failed")) -> dict:
    from voilaclip import db
    from voilaclip.models import Short
    limite = time.monotonic() + ATTENTE_MAX
    while time.monotonic() < limite:
        with db.session() as s:
            vus = {sid: s.get(Short, sid).status for sid in shorts}
        if all(v in etats for v in vus.values()):
            return vus
        time.sleep(1.0)
    raise RuntimeError(f"délai dépassé : {vus}")


def _taches(shorts: list[str]) -> list[dict]:
    from sqlalchemy import select

    from voilaclip import db
    from voilaclip.models import Job
    with db.session() as s:
        return [{"short": j.payload.get("short_id", "")[:8], "etat": j.status, "par": j.locked_by,
                 "reclamee": j.locked_at.isoformat() if j.locked_at else "",
                 "finie": j.finished_at.isoformat() if j.finished_at else "", "essais": j.attempts, "note": j.error}
                for j in s.scalars(select(Job).where(Job.kind == "render").order_by(Job.created_at))]


def _mettre_en_file(shorts: list[str], compte: str) -> None:
    from voilaclip import db, jobs
    with db.session() as s:
        for sid in shorts:
            jobs.enqueue(s, "render", {"short_id": sid}, account_id=compte, dedup_key=f"render:{sid}:{time.time_ns()}")


def _restes(ids: dict) -> list[str]:
    from voilaclip import storage
    travail = storage.source_dir(ids["compte"], ids["source"]) / "w"
    return sorted(p.name for p in travail.glob("r-*")) + sorted(p.name for p in travail.rglob("*.partiel"))


def _demarres(noms: tuple[str, ...], attente: float = 180.0) -> None:
    """Attend que chaque worker ait écrit « démarré » dans son journal (machine partagée : son démarrage peut prendre
    plus d'une minute ; sinon un seul worker prend les deux tâches, l'une après l'autre, et l'essai ne prouve rien)."""
    limite = time.monotonic() + attente
    while time.monotonic() < limite:
        if all("démarré" in (SORTIE / f"worker-{nom}.log").read_text(encoding="utf-8", errors="replace")
               for nom in noms):
            return
        time.sleep(0.5)
    raise RuntimeError(f"workers non démarrés après {attente:.0f} s : {noms}")


def _commencees(noms: tuple[str, ...]) -> list[str]:
    """Les lignes « tâche render … commencée par <worker> » des journaux : qui a pris quoi, et quand."""
    lignes = []
    for nom in noms:
        for ligne in (SORTIE / f"worker-{nom}.log").read_text(encoding="utf-8", errors="replace").splitlines():
            if "commencée par" in ligne or "faite en" in ligne or "reportée" in ligne:
                lignes.append(f"worker-{nom} : {ligne[:160]}")
    return sorted(lignes, key=lambda x: x.split(" : ", 1)[1])


def deux(env: dict) -> dict:
    ids = _preparer(2)
    etat = _etat_initial(ids["shorts"])
    refs = {sid: _reference(sid, f"ref-{k + 1}") for k, sid in enumerate(ids["shorts"])}
    # Le son et les boucles sont faits : l'essai porte sur le montage, pas sur leur fabrication.
    _remettre(etat, ids["source"])
    w1, w2 = _worker(env, "1"), _worker(env, "2")
    _demarres(("1", "2"))   # les deux workers ont démarré (init_db), puis les deux tâches arrivent ensemble
    debut = time.monotonic()
    _mettre_en_file(ids["shorts"], ids["compte"])
    etats = _attendre(ids["shorts"])
    duree = time.monotonic() - debut
    for w in (w1, w2):
        _arreter(w)
    taches = _taches(ids["shorts"])
    from voilaclip import db
    from voilaclip.models import Source
    with db.session() as s:
        source = s.get(Source, ids["source"]).status
    bilan = {"etats": etats, "secondes": round(duree, 1), "taches": taches, "source": source, "restes": _restes(ids),
             "journaux": _commencees(("1", "2")), "shorts": {}}
    for k, sid in enumerate(ids["shorts"]):
        copie, resume = _copie_du_short(sid, f"deux-{k + 1}")
        empreinte = essai_casse._empreinte_video(copie)
        bilan["shorts"][sid[:8]] = {"empreinte": empreinte, "reference": refs[sid]["empreinte"],
                                    "identique": empreinte == refs[sid]["empreinte"],
                                    "recette_identique": resume["effets"] == refs[sid]["effets"], **resume}
    workers = {ligne.split(" : ", 1)[0] for ligne in bilan["journaux"] if "commencée par" in ligne}
    print(f"[fusion] deux montages en {duree:.1f} s par {len(workers)} worker(s) : {json.dumps(bilan, ensure_ascii=False)}",
          flush=True)
    return {"references": refs, "essai": bilan}


def _reprise(env: dict, ids: dict, etat: dict, ref: dict, sig: int, nom: str) -> dict:
    from sqlalchemy import select

    from voilaclip import db, jobs, storage
    from voilaclip.models import Job, Short
    sid = ids["shorts"][0]
    _remettre(etat, ids["source"])
    w1 = _worker(env, f"{nom}-1")
    time.sleep(3.0)
    _mettre_en_file([sid], ids["compte"])
    # « En plein milieu » : à 45 % du temps de la référence après le début du montage.
    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        with db.session() as s:
            if s.get(Short, sid).status == "rendering":
                break
        time.sleep(0.2)
    time.sleep(ref["secondes"] * 0.45)
    travail = storage.work_dir(ids["compte"], ids["source"], f"r-{sid[:12]}")
    present = sorted(p.name for p in travail.iterdir()) if travail.exists() else []
    _arreter(w1, sig)
    with db.session() as s:
        job = s.scalars(select(Job).where(Job.kind == "render").order_by(Job.created_at.desc())).first()
        apres_arret = {"tache": job.status, "note": job.error, "short": s.get(Short, sid).status}
        if sig == signal.SIGKILL:      # aucun relais : le verrou périme (on avance l'horloge du verrou)
            job.locked_at = job.locked_at - jobs.STALE_AFTER - timedelta(minutes=1)
    w2 = _worker(env, f"{nom}-2")
    debut = time.monotonic()
    etats = _attendre([sid])
    duree = time.monotonic() - debut
    _arreter(w2)
    copie, resume = _copie_du_short(sid, f"reprise-{nom}")
    empreinte = essai_casse._empreinte_video(copie)
    bilan = {"signal": nom, "travail_au_moment_de_l_arret": present, "apres_arret": apres_arret, "etat": etats[sid],
             "relance_s": round(duree, 1), "empreinte": empreinte, "reference": ref["empreinte"],
             "identique": empreinte == ref["empreinte"], "recette_identique": resume["effets"] == ref["effets"],
             "restes": _restes(ids), "taches": _taches([sid])}
    print(f"[fusion] reprise après {nom} : {json.dumps(bilan, ensure_ascii=False)}", flush=True)
    return bilan


def reprise(env: dict) -> dict:
    ids = _preparer(1)
    etat = _etat_initial(ids["shorts"])
    ref = _reference(ids["shorts"][0], "ref-reprise")
    return {"reference": ref, "sigterm": _reprise(env, ids, etat, ref, signal.SIGTERM, "sigterm"),
            "sigkill": _reprise(env, ids, etat, ref, signal.SIGKILL, "sigkill")}


def _poser_un_media_neuf(ids: dict, etat: dict) -> str:
    """Un média neuf de la bibliothèque, posé à la place de l'ancien dans la recette d'origine du short (`etat`)."""
    from voilaclip.media import effets
    sid = ids["shorts"][0]
    media = ee.medias_d_essai(ids["compte"])["image"]
    recette = effets.ajouter(effets.nouvelle(None), "insert", "apres_pic",
                             {"media": media, "mode": "incrustation", "coin": "haut_droite", "duree": "2"})
    etat[sid]["variants"] = {**etat[sid]["variants"], "montage": recette}
    return media


def _retrait(env: dict, ids: dict, etat: dict, ref: dict, nom: str, *, arret: bool) -> dict:
    """Le média que pose le short, RETIRÉ par l'administration au milieu de son montage : montage en cours
    (`arret=False`), ou montage arrêté par SIGTERM (déploiement) puis relancé (`arret=True`). Attendu : le short finit
    « prêt » SANS le média (même empreinte que la référence montée sans lui), rien « à remonter », la trace gardée."""
    from voilaclip import bibliotheque, db
    from voilaclip.models import Short
    sid = ids["shorts"][0]
    media = _poser_un_media_neuf(ids, etat)
    _remettre(etat, ids["source"])
    w1 = _worker(env, f"{nom}-1")
    time.sleep(3.0)
    _mettre_en_file([sid], ids["compte"])
    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        with db.session() as s:
            if s.get(Short, sid).status == "rendering":
                break
        time.sleep(0.2)
    time.sleep(ref["secondes"] * 0.45)
    w2 = None
    if arret:
        _arreter(w1, signal.SIGTERM)
    with db.session() as s:
        bilan_retrait = bibliotheque.retirer(s, ids["compte"], media, par="essai", raison="signalement")
        statut_au_retrait = s.get(Short, sid).status
    if arret:
        w2 = _worker(env, f"{nom}-2")
    debut = time.monotonic()
    etats = _attendre([sid])
    duree = time.monotonic() - debut
    for w in (w1, w2):
        if w is not None:
            _arreter(w)
    copie, resume = _copie_du_short(sid, f"retrait-{nom}")
    empreinte = essai_casse._empreinte_video(copie)
    apres_effets = resume["effets"]
    with db.session() as s:
        sh = s.get(Short, sid)
        montage = (sh.variants or {}).get("montage") or {}
        apres = {"a_remonter": bibliotheque.a_remonter(sh), "poses": sorted(bibliotheque.inserts_poses(montage)),
                 "retraits": [{k: r.get(k) for k in ("media", "a_remonter")} for r in montage.get("retraits") or []]}
    bilan = {"cas": nom, "statut_au_retrait": statut_au_retrait, "bilan_retrait": bilan_retrait, "etat": etats[sid],
             "fin_s": round(duree, 1), "empreinte": empreinte, "reference_sans_media": ref["empreinte"],
             "identique": empreinte == ref["empreinte"], "recette_identique": apres_effets == ref["effets"],
             "media_retire": media[:8], **apres,
             "restes": _restes(ids), "taches": _taches([sid])}
    print(f"[fusion] retrait pendant le montage ({nom}) : {json.dumps(bilan, ensure_ascii=False)}", flush=True)
    return bilan


def retrait(env: dict) -> dict:
    ids = _preparer(1)
    etat = _etat_initial(ids["shorts"])
    sid = ids["shorts"][0]
    # La référence : le même short monté SANS le média (ce qu'un retrait doit donner).
    sans = {**etat[sid]["variants"], "montage": {**etat[sid]["variants"]["montage"], "effets": []}}
    _remettre({sid: {**etat[sid], "variants": sans}}, ids["source"])
    ref = _reference(sid, "ref-retrait")
    return {"reference_sans_media": ref, "en_cours": _retrait(env, ids, etat, ref, "en-cours", arret=False),
            "arrete": _retrait(env, ids, etat, ref, "arrete", arret=True)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("quoi", choices=("deux", "reprise", "retrait"))
    args = ap.parse_args(argv)
    shutil.rmtree(SORTIE / "donnees", ignore_errors=True)
    SORTIE.mkdir(parents=True, exist_ok=True)
    prefixes = {"deux": ("ref-1", "ref-2", "deux-"), "reprise": ("ref-reprise", "reprise-"),
                "retrait": ("ref-retrait", "retrait-")}[args.quoi]
    for ancienne in SORTIE.iterdir():
        if ancienne.is_file() and ancienne.name.startswith(prefixes):
            ancienne.unlink()
    ee.SORTIE = SORTIE
    env = _env()
    _base_neuve()
    bilan = {"deux": deux, "reprise": reprise, "retrait": retrait}[args.quoi](env)
    (SORTIE / f"{args.quoi}.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
