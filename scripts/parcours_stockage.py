"""Parcours complet en rangement « objet » sur un VRAI bucket, sous un préfixe d'essai (machine de développement).

    set -a; . ~/.vc-s3.env; set +a
    python -m scripts.parcours_stockage                    # préfixe essais/stockage/parcours-<horodatage>/
    python -m scripts.parcours_stockage essais/fusion      # préfixe essais/fusion/parcours-<horodatage>/

Base SQLite et dossier de données jetables sous `.cache/parcours-stockage/`, aucune clé externe (ni passerelle, ni
réseau social) : envoi d'une vidéo de démonstration fabriquée (scripts/make_sample.py) par morceaux comme le
navigateur, récupération et rangement, analyse, montage des shorts (rangés avant d'être dits prêts), cache vidé,
archive .zip des shorts prêts (rapatriés du stockage, contenu comparé aux objets rangés), lecture du short par
l'adresse signée (plage d'octets), miniatures relayées (48 demandes chronométrées), remontage
d'un short alors que la vidéo d'origine n'est plus que dans le stockage, suppression de l'espace (RGPD) : plus rien
sous le préfixe. Les clés ne sortent jamais ; seul l'hôte du stockage est nommé.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAVAIL = ROOT / ".cache" / "parcours-stockage"


def _preparer_environnement(base: str = "essais/stockage") -> str:
    """Avant tout import de voilaclip : base et données jetables, rangement « objet » sous un préfixe d'essai
    (toujours sous « essais/ » : jamais dans les données d'un environnement)."""
    if not all(os.environ.get(n) for n in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY")):
        raise SystemExit("variables S3_* absentes : charger ~/.vc-s3.env d'abord")
    base = base.strip().strip("/")
    if not base.startswith("essais/") or ".." in base.split("/"):
        raise SystemExit("le préfixe d'essai doit être sous « essais/ »")
    shutil.rmtree(TRAVAIL, ignore_errors=True)
    (TRAVAIL / "data").mkdir(parents=True)
    prefixe = f"{base}/parcours-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}/"
    os.environ.update(VOILACLIP_ENV="dev", DATA_DIR=str(TRAVAIL / "data"), STOCKAGE="objet", S3_PREFIXE=prefixe,
                      DATABASE_URL=f"sqlite:///{(TRAVAIL / 'parcours.db').as_posix()}", BASE_URL="http://testserver",
                      DEV_LOGIN="1", TRANSCRIBE_BACKEND="none", OPENAI_BASE_URL="", OPENAI_API_KEY="",
                      SEMANTIC_JUDGE="0", FACE_EMOTION="0", VOICE_EMOTION="0", OCR_ENABLED="0", MIN_FREE_GB="0",
                      ZERNIO_API_KEY="", REVENUEOS_API_KEY="", CONTACT_BACKEND_URL="", OPENPANEL_CLIENT_ID="")
    return prefixe


def _vider_la_file(kinds=None, limite_s: float = 900) -> list[str]:
    from voilaclip import worker
    faites, debut = [], time.monotonic()
    while time.monotonic() - debut < limite_s:
        from voilaclip import db
        from voilaclip.models import Job, now
        with db.session() as s:
            q = s.query(Job).filter(Job.status == "queued")
            if kinds:
                q = q.filter(Job.kind.in_(kinds))
            prochaine = q.order_by(Job.created_at).first()
            if prochaine is None:
                return faites
            faites.append(prochaine.kind)
            prochaine.run_after = now()      # sans attendre les reports (tour, nouvel essai)
        worker.run_one("parcours", kinds)
    return faites


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    prefixe = _preparer_environnement(*argv[:1])
    import httpx
    from fastapi.testclient import TestClient

    from voilaclip import comptes, config, db, services, storage
    from voilaclip.models import Short, Source, User
    from voilaclip.web.app import create_app
    db.init_db()
    hote = storage.origine_objets().split("//", 1)[1].split(".", 1)[-1]
    print(f"rangement : {storage.mode()} ; hôte du stockage : {hote} ; préfixe d'essai : {prefixe}")
    t_debut = time.monotonic()
    ok = True

    def constat(vrai: bool, texte: str) -> None:
        nonlocal ok
        ok = ok and vrai
        print(f"{'OK ' if vrai else 'NON'} {texte}", flush=True)

    # 1. La vidéo de démonstration (fabriquée : aucun contenu de tiers), envoyée par morceaux de 8 Mo.
    echantillon = TRAVAIL / "demo.mp4"
    subprocess.run([sys.executable, "-m", "scripts.make_sample", str(echantillon), "--duree", "150"], check=True,
                   cwd=ROOT, stdout=subprocess.DEVNULL)
    taille = echantillon.stat().st_size
    client = TestClient(create_app(), base_url="http://testserver")
    client.headers.update({"Origin": "http://testserver"})
    client.post("/auth/dev", data={"name": "Parcours stockage"}, follow_redirects=False)
    with db.session() as s:
        user = s.query(User).filter(User.name == "Parcours stockage").one()
        account_id = user.account_id
        src = services.create_upload(s, account_id, "demo.mp4", taille)
        source_id = src.id
    with open(echantillon, "rb") as fh:
        offset = 0
        while bloc := fh.read(8 * 1024 ** 2):
            with db.session() as s:
                services.append_chunk(s, account_id, source_id, offset, bloc)
            offset += len(bloc)
    with db.session() as s:
        services.complete_upload(s, account_id, source_id)
    print(f"1. envoi par morceaux : {taille / 1024 ** 2:.1f} Mo reçus par l'application")

    # 2. Récupération, analyse, montages : tout passe par le worker, comme en service.
    t0 = time.monotonic()
    faites = _vider_la_file()
    with db.session() as s:
        src = s.get(Source, source_id)
        shorts = s.query(Short).filter(Short.source_id == source_id).all()
        etat = (src.status, src.error, src.file_path)
        prets = [(sh.id, sh.video_path, list(sh.thumbs or []), (sh.variants or {}).get("intro", {}).get("image"))
                 for sh in shorts if sh.status == "ready"]
    print(f"2. traitement : {len(faites)} tâche(s) ({', '.join(sorted(set(faites)))}) en {time.monotonic() - t0:.0f} s ; "
          f"vidéo « {etat[0]} » {etat[1] or ''}; {len(prets)} short(s) prêt(s) sur {len(shorts)}")
    constat(storage.sur(storage.abs_path(etat[2])), "vidéo d'origine rangée (taille et date relues)")
    constat(bool(prets), "au moins un short prêt")
    tous = [r for _, video, thumbs, intro in prets
            for r in [video, intro, *(t.get(f) for t in thumbs for f in ("landscape", "vertical"))] if r]
    constat(all(storage.sur(storage.abs_path(r)) for r in tous),
            f"chaque short prêt est rangé, miniatures et première image comprises ({len(tous)} fichiers)")

    # 3. Cache vidé : plus rien sur le disque de ce qui est rangé.
    storage.GRACE_SECONDES = 0
    config.settings = __import__("dataclasses").replace(config.settings, cache_max_go=1e-9)
    rapport = storage.entretenir_cache(occupees=set())
    restent = [r for r in tous + [etat[2]] if storage.abs_path(r).exists()]
    constat(not restent, f"cache vidé : {rapport['retires']} fichier(s) retiré(s), {len(restent)} fichier rangé resté")

    # 3 b. Archive .zip des shorts prêts alors qu'ils ne sont plus que dans le stockage (lot « import ») : chacun est
    # rapatrié avant l'archive ; chaque fichier de l'archive est comparé à l'objet rangé (empreinte MD5 de l'objet,
    # son ETag, pour un envoi en une partie ; sinon sa taille).
    import hashlib
    import io
    import zipfile
    t0 = time.monotonic()
    r = client.post("/app/shorts/lot", data={"action": "zip", "shorts": [sid for sid, *_ in prets],
                                             "retour": "/app/videos"})
    duree = time.monotonic() - t0
    archive = zipfile.ZipFile(io.BytesIO(r.content)) if r.status_code == 200 else None
    lus = [archive.read(n) for n in archive.namelist()] if archive else []
    tetes = [storage.objets().tete(video) for _, video, _, _ in prets]
    if all(t and "-" not in t["etag"] for t in tetes):
        egaux = sorted(hashlib.md5(b).hexdigest() for b in lus) == sorted(t["etag"] for t in tetes)
        preuve = "empreintes MD5 des fichiers archivés = ETag des objets"
    else:
        egaux = sorted(len(b) for b in lus) == sorted(t["taille"] for t in tetes if t)
        preuve = "tailles des fichiers archivés = tailles des objets"
    constat(r.status_code == 200 and r.headers.get("x-shorts-laisses") == "0" and len(lus) == len(prets) and egaux,
            f"archive .zip après vidage du cache : {len(lus)} short(s) rapatrié(s) puis archivé(s) en {duree:.1f} s "
            f"({len(r.content) / 1024 ** 2:.1f} Mo) ; {preuve}")

    # 4. Lecture du short par l'adresse signée, avec une plage d'octets, comme le navigateur.
    short_id, video, thumbs, _ = prets[0]
    r = client.get(f"/media/{video}", follow_redirects=False)
    constat(r.status_code == 302 and r.headers["location"].startswith("https://"),
            f"/media du short : {r.status_code}, redirection vers le stockage, Cache-Control {r.headers.get('cache-control')}")
    constat(hote in r.headers.get("content-security-policy", "").split("media-src", 1)[1].split(";", 1)[0],
            "CSP : l'hôte du stockage en media-src, et seulement là")
    t0 = time.monotonic()
    plage = httpx.get(r.headers["location"], headers={"Range": "bytes=1000-200999"}, timeout=60)
    constat(plage.status_code == 206 and len(plage.content) == 200_000,
            f"lecture signée avec plage : HTTP {plage.status_code}, {plage.headers.get('content-range')}, "
            f"{plage.headers.get('content-type')}, {(time.monotonic() - t0) * 1000:.0f} ms")
    autre = TestClient(create_app(), base_url="http://testserver")
    autre.headers.update({"Origin": "http://testserver"})
    autre.post("/auth/dev", data={"name": "Intrus"}, follow_redirects=False)
    constat(autre.get(f"/media/{video}", follow_redirects=False).status_code == 404, "un autre compte : 404")

    # 5. Miniatures relayées : la première rapatriée, puis 48 demandes (une page de 48 shorts).
    miniature = thumbs[0]["vertical"]
    t0 = time.monotonic()
    r = client.get(f"/media/{miniature}")
    premiere = time.monotonic() - t0
    t0 = time.monotonic()
    codes = {client.get(f"/media/{miniature}").status_code for _ in range(48)}
    duree = time.monotonic() - t0
    constat(r.status_code == 200 and codes == {200},
            f"miniature relayée : 1re demande {premiere * 1000:.0f} ms (rapatriée), puis 48 demandes en "
            f"{duree * 1000:.0f} ms ({duree / 48 * 1000:.1f} ms chacune, depuis le cache)")
    t0 = time.monotonic()
    for _ in range(48):
        storage.adresse(miniature)
    signer = (time.monotonic() - t0) / 48
    t0 = time.monotonic()
    with httpx.Client(timeout=30) as http:
        for _ in range(12):
            http.get(storage.adresse(miniature))
    direct = (time.monotonic() - t0) / 12
    print(f"   en comparaison : signer une adresse {signer * 1000:.2f} ms, lire une miniature au stockage "
          f"{direct * 1000:.0f} ms par demande (connexion gardée)")

    # 6. Remontage alors que la vidéo d'origine n'est plus que dans le stockage.
    with db.session() as s:
        sh = s.get(Short, short_id)
        sh.status = "queued"
        from voilaclip import jobs
        jobs.enqueue(s, "render", {"short_id": short_id}, account_id=account_id, dedup_key=f"render:{short_id}")
    t0 = time.monotonic()
    _vider_la_file(["render"])
    with db.session() as s:
        sh = s.get(Short, short_id)
        constat(sh.status == "ready" and storage.sur(storage.abs_path(sh.video_path)),
                f"remontage depuis la vidéo rapatriée : « {sh.status} » en {time.monotonic() - t0:.0f} s, short rangé")

    # 7. Suppression de l'espace (RGPD) : plus rien sous son préfixe, ni sur le disque.
    with db.session() as s:
        comptes.delete_user(s, s.get(User, user.id))
    _vider_la_file(["delete_account_files"])
    reste = storage.lister(f"comptes/{account_id}/")
    constat(not reste and not (storage.root() / "comptes" / account_id).exists(),
            f"espace supprimé : {len(reste)} objet(s) restant(s) sous comptes/<espace>/")

    # Ménage : tout le préfixe d'essai (l'intrus compris), puis vérification.
    objets = storage.objets()
    cles = [k for k, _ in objets.lister("")]
    objets.supprimer_cles(cles)
    constat(not list(objets.lister("")), f"ménage : {len(cles)} objet(s) d'essai effacé(s), préfixe vide")
    shutil.rmtree(TRAVAIL, ignore_errors=True)
    print(f"FIN : {'tout est vérifié' if ok else 'AU MOINS UN CONSTAT EN ÉCHEC'} en {time.monotonic() - t_debut:.0f} s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
