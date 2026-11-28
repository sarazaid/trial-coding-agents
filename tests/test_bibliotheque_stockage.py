"""La bibliothèque du streamer (lot « créatif ») dans le stockage objet (lot « stockage ») : un média est rangé dès son
import, rapatrié quand un montage ou un aperçu en a besoin, et son objet part avec lui — par une tâche qui attend si
le stockage ne répond pas. Faux stockage en mémoire (tests/faux_s3.py) : aucun appel réseau."""
import io
import shutil
import subprocess

import pytest
from test_stockage import _compte, objet  # noqa: F401 — `objet` : le rangement « objet » sur le faux bucket


def _png(couleur=(255, 229, 0)) -> bytes:
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (64, 64), couleur).save(tampon, "PNG")
    return tampon.getvalue()


def _importer(acc: str, nom: str = "Logo") -> tuple[str, str]:
    from voilaclip import bibliotheque, db
    with db.session() as s:
        media = bibliotheque.importer(s, acc, "moi", nom, _png(), garantie=True)
        return media.id, media.path


def test_un_media_est_range_des_son_import_et_rapatrie_a_la_demande(objet):  # noqa: F811
    from voilaclip import bibliotheque, db, storage
    from voilaclip.models_creatif import MediaPerso
    acc = _compte("Biblio")
    media_id, rel = _importer(acc)
    assert rel.startswith(f"comptes/{acc}/bibliotheque/") and objet.cles(f"comptes/{acc}/bibliotheque/") == [rel]
    chemin = storage.abs_path(rel)
    octets = chemin.read_bytes()
    assert objet.objets[rel]["corps"] == octets and storage.sur(chemin)       # rangé tel quel : le cache peut le retirer
    # sorti du cache : un montage le retrouve (seulement celui que la recette pose), un aperçu aussi
    chemin.unlink()
    medias = bibliotheque.fichiers(acc, seulement={media_id})
    assert medias[media_id]["path"] == chemin and chemin.read_bytes() == octets
    chemin.unlink()
    assert bibliotheque.chemin_local(acc, rel, rapide=True).read_bytes() == octets
    # le streamer le supprime : la ligne, le fichier et l'objet partent ensemble
    with db.session() as s:
        assert bibliotheque.supprimer(s, acc, media_id)
    with db.session() as s:
        assert s.get(MediaPerso, media_id) is None
    assert not chemin.exists() and objet.cles(f"comptes/{acc}/") == []


def test_import_refuse_proprement_quand_le_stockage_ne_repond_pas(objet):  # noqa: F811
    from voilaclip import bibliotheque, db, i18n, storage
    from voilaclip.models_creatif import MediaPerso
    acc = _compte("Panne")
    objet.panne = True
    storage.installer_client(objet, "faux-bucket")
    with db.session() as s, pytest.raises(bibliotheque.Refus) as refus:
        bibliotheque.importer(s, acc, "moi", "Logo", _png(), garantie=True)
    assert refus.value.code == "stockage"
    with db.session() as s:
        assert s.query(MediaPerso).filter_by(account_id=acc).count() == 0      # rien en base…
    dossier = storage.root() / "comptes" / acc / "bibliotheque"
    assert not dossier.exists() or list(dossier.iterdir()) == []             # … ni sur le disque
    textes = {langue: i18n.t("app.bibliotheque.refus.stockage", langue) for langue in i18n.LANGS}
    assert len(set(textes.values())) == 6 and all(textes.values())            # dit dans les six langues
    # un aperçu, lui, répond 503 (et non une page qui attend deux minutes)
    objet.panne = False
    storage.installer_client(objet, "faux-bucket")
    _media, rel = _importer(acc)
    storage.abs_path(rel).unlink()
    objet.panne = True
    storage.installer_client(objet, "faux-bucket")
    with pytest.raises(bibliotheque.Indisponible):
        bibliotheque.chemin_local(acc, rel, rapide=True)


def test_un_media_retire_pendant_une_panne_ne_reste_pas_dans_le_stockage(objet):  # noqa: F811
    """Retrait par l'administration (signalement) pendant que le stockage ne répond pas : le média est retiré tout de
    suite (ligne, fichier du disque), et une tâche efface son objet dès que le stockage répond — elle attend aussi
    longtemps qu'il le faut, sans compter d'essai."""
    from voilaclip import bibliotheque, db, jobs, storage, worker
    from voilaclip.models import Job
    from voilaclip.models_creatif import MediaPerso
    acc = _compte("Retrait")
    media_id, rel = _importer(acc)
    assert objet.cles(f"comptes/{acc}/bibliotheque/") == [rel]
    objet.panne = True
    storage.installer_client(objet, "faux-bucket")
    with db.session() as s:
        bibliotheque.retirer(s, acc, media_id, par="admin", raison="signalement")
    with db.session() as s:
        media = s.get(MediaPerso, media_id)
        assert media.retire_at is not None and not storage.abs_path(rel).exists()
        tache = s.query(Job).filter_by(kind="bibliotheque_effacer").one()
        assert (tache.status, tache.payload) == ("queued", {"account_id": acc, "path": rel})
        tache_id = tache.id
    assert bibliotheque.fichiers(acc, seulement={media_id}) == {}             # plus jamais posé dans un montage
    # stockage toujours en panne : la tâche attend (ni échec, ni essai compté), même très ancienne
    assert "bibliotheque_effacer" in worker.ATTEND_TOUJOURS
    assert worker.run_one("w", ["bibliotheque_effacer"])
    with db.session() as s:
        tache = s.get(Job, tache_id)
        assert (tache.status, tache.attempts) == ("queued", 0) and jobs.utc(tache.run_after) > jobs.now()
        tache.run_after = jobs.now()
    assert objet.objets.get(rel) is not None
    # le stockage revient : l'objet est effacé
    objet.panne = False
    storage.installer_client(objet, "faux-bucket")
    assert worker.run_one("w", ["bibliotheque_effacer"])
    with db.session() as s:
        assert s.get(Job, tache_id).status == "done"
    assert objet.cles(f"comptes/{acc}/") == []


def test_les_objets_d_un_media_supprime_ou_retire_sont_des_orphelins(objet):  # noqa: F811
    """`vers_stockage --orphelins` : un objet de bibliothèque sans média utilisable est effacé ; un média en service
    n'est JAMAIS touché ; sans la liste des médias, aucun objet de bibliothèque n'est touché."""
    from scripts import vers_stockage
    acc, autre = "a" * 32, "b" * 32
    vivant, parti = f"comptes/{acc}/bibliotheque/x.png", f"comptes/{acc}/bibliotheque/y.png"
    comptes = {acc}
    raison = vers_stockage.raison_d_orphelin
    assert raison(vivant, comptes, {}, set(), {vivant}) == ""
    assert raison(parti, comptes, {}, set(), {vivant}) == "média supprimé ou retiré de la bibliothèque"
    assert raison(parti, comptes, {}, set(), None) == "" and raison(parti, comptes, {}, set()) == ""
    assert raison(f"comptes/{acc}/bibliotheque/sous/dossier.png", comptes, {}, set(), set()) == ""     # forme inconnue : gardé
    assert raison(f"comptes/{autre}/bibliotheque/z.png", comptes, {}, set(), set()) == "espace supprimé"


def test_rangement_local_la_bibliotheque_ne_touche_pas_au_stockage(env, monkeypatch):
    from voilaclip import bibliotheque, config, db, storage
    for nom in ("STOCKAGE", "S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.setenv(nom, "")
    config.reload_settings()
    try:
        monkeypatch.setattr(storage, "objets", lambda **k: (_ for _ in ()).throw(AssertionError("appel au stockage")))
        acc = _compte("Local")
        media_id, rel = _importer(acc)
        assert bibliotheque.chemin_local(acc, rel).is_file() and bibliotheque.fichiers(acc, seulement={media_id})
        with db.session() as s:
            assert bibliotheque.supprimer(s, acc, media_id)
        assert not storage.abs_path(rel).exists()
    finally:
        monkeypatch.undo()
        config.reload_settings()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_un_montage_attend_le_stockage_au_lieu_de_perdre_sa_recette(objet, monkeypatch):  # noqa: F811
    """Un média de la recette ne peut pas être rapatrié (stockage injoignable un instant) : le montage est reporté,
    sans essai compté ; il n'est pas monté « sans recette » (ce que faisait le filet « le montage d'origine plutôt
    qu'un short perdu »)."""
    from test_bornes import synth
    from test_recalage import _seed

    from voilaclip import bibliotheque, db, jobs, storage, worker
    from voilaclip.media import audio
    from voilaclip.models import Job, Short
    ids = _seed(synth(24.0, [(7.2, 12.4)]), start=7.0, end=13.0, peak=10.0, short_status="queued")
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(synth(24.0, [(7.2, 12.4)]), 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", "-shortest", str(folder / "source.mp4")], check=True)
    storage.publier(folder / "source.mp4")
    with db.session() as s:
        s.get(Short, ids["short"]).video_path = ""          # jamais monté : il reçoit une recette d'effets
        job_id = jobs.enqueue(s, "render", {"short_id": ids["short"]}, account_id=ids["account"]).id

    def injoignable(account_id, seulement=None):
        raise storage.Indisponible("stockage objet : réception en échec (EndpointConnectionError)")
    monkeypatch.setattr(bibliotheque, "fichiers", injoignable)
    assert worker.run_one("w", ["render"])
    with db.session() as s:
        job, sh = s.get(Job, job_id), s.get(Short, ids["short"])
        assert (job.status, job.attempts) == ("queued", 0) and "injoignable" in job.error
        assert sh.status != "ready" and not sh.video_path and "montage" not in (sh.variants or {})
