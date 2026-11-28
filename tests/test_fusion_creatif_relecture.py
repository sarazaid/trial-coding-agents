"""Relecture de la fusion du lot « créatif » dans main (16/11) : ce qui cassait, et qui ne casse plus.

- un retrait par l'administration pendant la fin d'un montage (rédaction des posts, ou entre le contrôle des médias
  et l'écriture du short) laissait un short « prêt » avec le média retiré dedans, sans marque « à remonter » ;
- un retrait pendant un montage (en cours, ou rendu à la file par l'arrêt d'un worker) ne marquait pas le short ;
- une publication déjà en file d'un short marqué « à remonter » partait quand même ;
- le montage demandait le fichier de TOUS les médias de la bibliothèque (avec le stockage objet : tout rapatrié) ;
- une rafale de robots (gardés avec leur motif) poussait un vrai signalement hors de la page d'administration ;
- la FAQ du site répondait « Non » à « Ajoutez-vous de la musique ? » alors que le lot « son » en ajoute (la nôtre).
Chaque test échoue sur le code d'avant. Aucun appel réseau, aucun e-mail."""
from __future__ import annotations

import io
import shutil
import subprocess

import pytest
from conftest import login

LANGUES = ("fr", "en", "es", "de", "it", "pt")
FFMPEG = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


def _png(couleur=(255, 229, 0)) -> bytes:
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (64, 64), couleur).save(tampon, "PNG")
    return tampon.getvalue()


def _short_a_insert() -> tuple[dict, list[str]]:
    """Une vraie vidéo (mire de 24 s, voix calculée), trois médias dans la bibliothèque, un short jamais monté dont la
    recette pose le premier en incrustation au pic. Rien d'autre : ni musique, ni première image, ni ralenti."""
    from test_bornes import said, synth
    from test_recalage import _seed

    from voilaclip import bibliotheque, db, storage
    from voilaclip.media import audio, effets
    from voilaclip.models import Account, Short, Source
    words = said("Attends je regarde ce truc là bas maintenant", 7.2, 9.4)
    pcm = synth(24.0, [(7.2, 9.4)])
    ids = _seed(pcm, start=7.0, end=15.0, peak=10.0, transcript=words, labels=["death"])
    with db.session() as s:
        src = s.get(Source, ids["source"])
        src.duration, src.width, src.height = 24.0, 640, 360
        acc = s.get(Account, ids["account"])
        acc.settings = {**(acc.settings or {}), "musique_fond": "jamais", "premiere_image": False, "ralenti": False}
        medias = [bibliotheque.importer(s, ids["account"], "", f"logo {k}", _png((40 * k, 200, 90)), garantie=True).id
                  for k in range(3)]
        recette = effets.ajouter(effets.nouvelle("sobre"), "insert", "pic",
                                 {"media": medias[0], "mode": "incrustation", "coin": "haut_droite", "duree": "2"})
        sh = s.get(Short, ids["short"])
        sh.video_path, sh.status, sh.variants = "", "queued", {"hooks": ["ACCROCHE"], "montage": recette}
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(pcm, 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(folder / "source.mp4")],
                   check=True)
    return ids, medias


@FFMPEG
def test_un_retrait_pendant_la_redaction_des_posts_ne_laisse_pas_un_short_pret_avec_le_media(env, monkeypatch):
    from voilaclip import bibliotheque, db, jobs, pipeline
    from voilaclip.models import Short
    from voilaclip.models_creatif import MediaPerso
    ids, medias = _short_a_insert()
    with db.session() as s:
        chemins = {m: s.get(MediaPerso, m).path for m in medias}
    lus: list[str] = []
    vrai_chemin = bibliotheque.chemin_local

    def chemin_local(account_id, relpath):
        lus.append(relpath)
        return vrai_chemin(account_id, relpath)

    monkeypatch.setattr(bibliotheque, "chemin_local", chemin_local)
    vrai = pipeline.prepare_posts
    montage_lus: list[str] = []

    def pendant(short_id):
        # Le short est écrit (fichier, recette montée) mais pas encore « prêt » : l'administrateur retire le média.
        montage_lus.extend(lus)
        with db.session() as s:
            assert bibliotheque.inserts_poses(s.get(Short, short_id).variants["montage"]) == {medias[0]}
            bibliotheque.retirer(s, ids["account"], medias[0], par="moderation", raison="signalement")
        return vrai(short_id)

    monkeypatch.setattr(pipeline, "prepare_posts", pendant)
    with pytest.raises(jobs.Later):
        pipeline.render_short({"short_id": ids["short"]})
    # Le montage n'a demandé que le fichier du média qu'il pose (le stockage objet ne rapatrie que celui-là).
    assert set(montage_lus) == {chemins[medias[0]]}
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "rendering"                       # jamais « prêt » avec le média retiré dedans
        assert bibliotheque.a_remonter(sh)
        assert medias[0] not in bibliotheque.inserts_voulus(sh.variants["montage"])
    # La tâche reprise (jobs.Later) remonte le short sans lui.
    monkeypatch.setattr(pipeline, "prepare_posts", vrai)
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "ready" and not bibliotheque.a_remonter(sh)
        assert not bibliotheque.inserts_poses(sh.variants["montage"])
        assert sh.variants["montage"]["retraits"][0]["media"] == medias[0]


@FFMPEG
def test_un_retrait_entre_le_controle_des_medias_et_l_ecriture_du_short_le_fait_remonter(env, monkeypatch):
    from voilaclip import bibliotheque, db, jobs, pipeline
    from voilaclip.media import effets
    from voilaclip.models import Short
    ids, medias = _short_a_insert()
    vrai = effets.dater

    def dater(*a, **kw):        # appelé après le montage, juste avant l'écriture du short
        with db.session() as s:
            bibliotheque.retirer(s, ids["account"], medias[0], par="moderation", raison="signalement")
        return vrai(*a, **kw)

    monkeypatch.setattr(effets, "dater", dater)
    with pytest.raises(jobs.Later):
        pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "rendering" and sh.video_path == ""      # le short monté avec le média n'est pas posé
        recette = sh.variants["montage"]
        assert recette["retraits"][0]["media"] == medias[0]           # la trace du retrait n'est pas écrasée
        assert medias[0] not in bibliotheque.inserts_voulus(recette)
    monkeypatch.setattr(effets, "dater", vrai)
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "ready" and sh.video_path and not bibliotheque.a_remonter(sh)
        assert not bibliotheque.inserts_poses(sh.variants["montage"])


def test_un_retrait_pendant_un_montage_marque_le_short_et_garde_une_tache(client):
    from test_creatif_garde_fous import _espace, _short_avec_insert

    from voilaclip import bibliotheque, db, jobs
    from voilaclip.models import Job, Short
    ids = _espace(client, "EnMontage")
    with db.session() as s:
        media_id = bibliotheque.importer(s, ids["acc"], ids["uid"], "Logo", _png(), garantie=True).id
    rendu = _short_avec_insert(ids, media_id, "rendering")         # tâche rendue à la file par l'arrêt d'un worker
    perdu = _short_avec_insert(ids, media_id, "rendering")         # montage tué, plus aucune tâche
    with db.session() as s:
        jobs.enqueue(s, "render", {"short_id": rendu}, account_id=ids["acc"], dedup_key=f"render:{rendu}")
    with db.session() as s:
        bilan = bibliotheque.retirer(s, ids["acc"], media_id, par="moderation", raison="signalement")
    assert bilan["remontes"] == 2
    with db.session() as s:
        for sid in (rendu, perdu):
            sh = s.get(Short, sid)
            assert sh.status == "rendering" and bibliotheque.a_remonter(sh), sid
            assert s.query(Job).filter(Job.kind == "render", Job.status == "queued",
                                       Job.dedup_key == f"render:{sid}").count() == 1, sid
    # Rejoué (double clic) : refusé, rien ne bouge.
    with db.session() as s, pytest.raises(ValueError, match="deja"):
        bibliotheque.retirer(s, ids["acc"], media_id, par="moderation", raison="signalement")


def test_une_publication_deja_en_file_ne_part_pas_avec_un_media_retire(client, monkeypatch):
    from test_durci_reseaux import (
        _compte_de,
        _connexion,
        _demander,
        _publier,
        _short_valide,
    )

    from voilaclip import bibliotheque, db, i18n, jobs, pipeline
    from voilaclip.media import effets
    from voilaclip.models import Publication, Short, Source
    login(client, "Publieuse")
    acc = _compte_de("Publieuse")
    _connexion(acc, "tiktok", "z-publieuse")
    sid = _short_valide(acc)
    with db.session() as s:
        media_id = bibliotheque.importer(s, acc, "", "Logo", _png(), garantie=True).id
        sh = s.get(Short, sid)
        sh.variants = {**(sh.variants or {}), "montage": effets.ajouter(effets.nouvelle("sobre"), "insert", "pic",
                                                                        {"media": media_id, "mode": "plein"})}
    pub_id = _demander(acc, sid, "tiktok")
    with db.session() as s:
        s.get(Source, s.get(Short, sid).source_id).file_path = ""      # vidéo d'origine purgée : plus de remontage
        bilan = bibliotheque.retirer(s, acc, media_id, par="moderation", raison="signalement")
    assert bilan["publications_annulees"] == 1 and bilan["marques"] == 1
    envois: list = []
    monkeypatch.setattr(pipeline, "_publish_zernio", lambda *a, **kw: envois.append(a))
    exc = _publier(pub_id)          # la tâche de publication, encore en file (ou rejouée) après le retrait
    assert isinstance(exc, jobs.Permanent) and not envois
    with db.session() as s:
        pub = s.get(Publication, pub_id)
        assert pub.status == "failed" and pub.error == i18n.t("app.espace.erreur.annulee_media_retire")
        assert s.get(Short, sid).status == "approved"


def test_une_rafale_de_robots_ne_cache_pas_un_vrai_signalement_et_rien_de_saisi_n_est_du_html(client):
    from html import unescape

    from test_creatif_garde_fous import _admin

    from voilaclip import bibliotheque, db
    from voilaclip.web import signalements
    piege = "<script>alert(1)</script> <a href='https://leurre.example'>clic</a> Notre film, à 0:12, sans accord."
    with db.session() as s:
        bibliotheque.signaler(s, lang="fr", qualite="titulaire", name="Studio <b>Vrai</b>", email="v@example.com",
                              adresse="javascript:alert(1)", oeuvre="", message=piege, bonne_foi=True)
    with db.session() as s:     # puis une rafale (champ piège rempli), plus nombreuse que la page
        for k in range(signalements.LISTE_MAX + 5):
            bibliotheque.signaler(s, lang="fr", qualite="autre", name=f"robot {k}", email="", adresse="", oeuvre="",
                                  message="", bonne_foi=False, motif="piege")
    _admin(client)
    brut = client.get("/admin/signalements").text
    assert "Notre film, à 0:12, sans accord." in unescape(brut)          # le vrai signalement est là, en tête
    assert brut.index("Studio &lt;b&gt;Vrai&lt;/b&gt;") < brut.index("robot ")
    assert "<script>alert(1)" not in brut and "href='https://leurre.example'" not in brut
    assert 'href="javascript:' not in brut


def test_la_faq_du_site_ne_dit_plus_que_voilaclip_n_ajoute_pas_de_musique(env):
    from voilaclip import i18n
    for lang in LANGUES:
        for cle in ("site.montage.faq.q2.r_html", "site.tiktok.faq.q2.r_html"):
            texte = i18n.catalogs()[lang].get(cle)
            assert texte, (lang, cle)
            assert texte.split()[0].strip(".") not in ("Non", "No", "Nein", "Não"), (lang, cle, texte)
