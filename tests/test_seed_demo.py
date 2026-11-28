"""Filet de sécurité de la recette visuelle : avec les données de démonstration (scripts/seed_demo.py),
toutes les pages se rendent — site public sans session, application avec la connexion de développement.

Une page nouvelle s'ajoute dans scripts/captures.py (PAGES_PUBLIQUES ou PAGES_APPLICATION) : elle est alors
testée ici et capturée par `--toutes`. Sans ffmpeg, seul le test des fichiers fabriqués est sauté.
"""
import dataclasses
import html
import shutil
import time
from datetime import timedelta

import pytest
from conftest import login
from interdits import trouves

from scripts import captures, seed_demo

# Jamais cités sur le site : fournisseurs et modèles (tests/interdits.py, motifs précis en mots entiers) ;
# « suko » en début de mot : la chaîne de démonstration est fictive.
SUKO = {"suko": r"(?<![a-z0-9])suko"}


def _semer(medias: bool | None = False) -> dict:
    from voilaclip import db

    with db.session() as s:
        return seed_demo.seed(s, medias=medias)


def _inventaire() -> dict:
    """Nombre de lignes de chaque table : ce qu'une relance ne doit pas changer.

    Les journaux de mesure (événements, consommations, pages vues) grossissent par nature à chaque
    changement d'état : ils ne font pas partie de l'inventaire."""
    from sqlalchemy import func, select

    from voilaclip import db

    journaux = {"events", "usages", "page_hits"}
    with db.session() as s:
        return {table.name: s.scalar(select(func.count()).select_from(table))
                for table in db.Base.metadata.sorted_tables if table.name not in journaux}


def test_toutes_les_pages_se_rendent_avec_les_donnees_de_demonstration(client):
    from voilaclip import db
    from voilaclip.models import Account, Short, Source

    rapport = _semer()

    # Site public, sans session ; l'application renvoie à la connexion.
    for chemin in captures.PAGES_PUBLIQUES:
        assert client.get(captures.resoudre(chemin), follow_redirects=False).status_code == 200, chemin
    for chemin in captures.PAGES_INTROUVABLES:
        assert client.get(chemin).status_code == 404, chemin
    for chemin in captures.PAGES_APPLICATION:
        reponse = client.get(captures.resoudre(chemin), follow_redirects=False)
        assert reponse.status_code == 303 and reponse.headers["location"].startswith("/connexion"), chemin
    index = client.get("/blog").text
    for adresse, article in zip(rapport["articles"], seed_demo.ARTICLES, strict=True):
        page = html.unescape(client.get(f"/blog/{adresse}").text)
        assert f'href="/blog/{adresse}"' in index and seed_demo.fr(article["titre"]) in page
        assert trouves(page, "fr", SUKO) == [], adresse

    # La connexion de développement « Démo » arrive sur le compte rempli, sans en créer un autre.
    assert login(client, seed_demo.NOM_DEMO).headers["location"] == "/app"
    with db.session() as s:
        assert s.query(Account).count() == 2
        sources = {x.id: x.title for x in s.query(Source).filter(Source.account_id == rapport["compte"])}
        shorts = {x.id: x.title for x in s.query(Short).filter(Short.account_id == rapport["compte"])}
    assert len(sources) == 3 and len(shorts) == 11
    for chemin in captures.PAGES_APPLICATION:
        reponse = client.get(captures.resoudre(chemin), follow_redirects=False)
        assert reponse.status_code == 200, chemin
        assert trouves(reponse.text, "fr", SUKO) == [], chemin   # l'application non plus ne cite personne
    assert client.get("/connexion", follow_redirects=False).headers["location"] == "/app"
    # Chaque vidéo et chaque short, dans tous leurs états, avec leurs données à l'écran.
    accueil = html.unescape(client.get("/app").text)
    for identifiant, titre in sources.items():
        page = client.get(f"/app/sources/{identifiant}")
        assert page.status_code == 200 and titre in html.unescape(page.text) and titre in accueil, titre
    for identifiant, titre in shorts.items():
        page = client.get(f"/app/shorts/{identifiant}")
        assert page.status_code == 200 and titre in html.unescape(page.text), identifiant

    # Le compte vide : les mêmes écrans sans donnée ; les objets du compte rempli ne sont pas à lui.
    client.post("/auth/deconnexion")
    assert login(client, seed_demo.NOM_VIDE).headers["location"] == "/app"
    for chemin in captures.PAGES_APPLICATION:
        attendu = 404 if "{" in chemin else 200
        assert client.get(captures.resoudre(chemin), follow_redirects=False).status_code == attendu, chemin
    with db.session() as s:
        assert s.query(Account).count() == 2


def test_la_liste_des_pages_suit_les_routes(client):
    listees = [captures.resoudre(c) for c in (*captures.PAGES_PUBLIQUES, *captures.PAGES_APPLICATION,
                                               *captures.PAGES_ADMIN)]
    assert not [c for c in listees if "{" in c], "repère inconnu de seed_demo.REPERES"
    oubliees = []
    for route in client.app.routes:
        chemin = getattr(route, "path", "")
        if "GET" not in (getattr(route, "methods", None) or ()) or chemin.startswith(captures.HORS_PAGES):
            continue
        if not any(route.path_regex.match(c) for c in listees):
            oubliees.append(chemin)
    assert not oubliees, (
        f"routes GET absentes de scripts/captures.py : {oubliees}. Ajoute chaque page à PAGES_PUBLIQUES ou à "
        "PAGES_APPLICATION (elle sera testée ici et capturée par --toutes), ou à HORS_PAGES si ce n'en est pas une.")


def test_le_contenu_de_demonstration_est_complet_et_fictif(env):
    from voilaclip import billing, db, models

    rapport = _semer()
    with db.session() as s:
        compte, vide = s.get(models.Account, rapport["compte"]), s.get(models.Account, rapport["compte_vide"])
        assert (compte.name, compte.plan, billing.plan_of(compte).key) == ("Chaîne démo", "pro", "pro")
        assert (vide.name, billing.plan_of(vide).key) == ("Nouveau compte", "essai")
        assert not s.query(models.Source).filter(models.Source.account_id == vide.id).count()
        assert s.get(models.User, rapport["utilisateur"]).email == seed_demo.courriel_dev("Démo")

        connexions = {c.provider: c for c in s.query(models.Connection)}
        assert {r: (c.meta or {}).get("via") for r, c in connexions.items()} == {
            "twitch": None, "youtube": None, "tiktok": "zernio", "instagram": "zernio"}
        assert all(c.access_token_enc == "" and c.refresh_token_enc == "" for c in connexions.values())

        sources = {x.status: x for x in s.query(models.Source)}
        assert set(sources) == {"ready", "analyzing", "failed"} and sources["failed"].error
        assert 6900 < sources["ready"].duration < 7500 and sources["analyzing"].progress == 0.6
        assert len(sources["ready"].analysis["curve"]) == 400 and sources["ready"].analysis["kept"] == 11

        moments = s.query(models.Moment).all()
        etiquettes = {e for moment in moments for e in moment.labels}
        assert {"death", "victory", "laugh", "scream", "chat", "marker", "compilation"} <= etiquettes
        assert {moment.status for moment in moments} == {"proposed", "kept", "rejected"}
        assert all(x.signals and x.transcript and x.transcript[0].keys() == {"w", "s", "e"} for x in moments)
        avis = [moment.avis for moment in moments if (moment.avis or {}).get("sens")]   # hors compilation
        assert all(a["sens"]["emotion"] and "relative" in a["voix"] for a in avis) and len(avis) == 10
        assert any(a["sens"].get("description") for a in avis) and any(a.get("visage") for a in avis)
        assert any(moment.segments for moment in moments)

        shorts = s.query(models.Short).all()
        assert {x.status for x in shorts} == {"ready", "approved", "scheduled", "published", "rejected", "failed"}
        montes = [x for x in shorts if x.video_path]
        assert len(shorts) == 11 and len(montes) == 10
        assert all(x.title and x.hook and x.description and x.hashtags and len(x.thumbs) == 3 for x in montes)
        assert all(len(x.variants["titles"]["youtube"]) == 3 and x.variants["titles"]["tiktok"] for x in montes)

        publications = s.query(models.Publication).all()
        assert {p.provider for p in publications} == {"youtube", "tiktok", "instagram", "x"}
        assert sorted(p.status for p in publications) == ["failed"] + ["published"] * 8 + ["scheduled"] * 5
        assert all(p.scheduled_at > models.now() for p in publications if p.status == "scheduled")
        assert all(p.published_at > models.now() - timedelta(days=30) for p in publications
                   if p.status == "published")
        assert any((p.options or {}).get("ab", {}).get("bascule_le") for p in publications)

        clics = s.query(models.LinkClick).all()
        assert s.query(models.TrackedLink).count() == 3 and len(clics) == rapport["clics"] > 300
        assert len({c.day for c in clics}) == 30 and len({c.network for c in clics}) >= 5
        assert len({r.day for r in s.query(models.StatSnapshot)}) == 30 and rapport["releves"] == 120
        invitations = s.query(models.Invitation).all()
        assert sorted(i.used_at is not None for i in invitations) == [False, True]
        assert s.query(models.Article).filter(models.Article.status == "published").count() == 3
        assert s.query(models.ContactRequest).count() == 3

        # Aucune tâche à exécuter (et aucun jeton, plus haut) : un worker lancé sur ces données ne publie rien.
        assert s.query(models.Job).filter(models.Job.status.in_(("queued", "running"))).count() == 0
        adresses = [u.email for u in s.query(models.User)] + [c.email for c in s.query(models.ContactRequest)]
        assert all(a.endswith(("@example.com", "@example.org")) for a in adresses)
        noms = " ".join([compte.name, vide.name, *(c.display_name for c in connexions.values()),
                         *(x.title for x in shorts), *(x.title for x in sources.values())]).lower()
        assert trouves(noms, "fr", SUKO) == []


def test_relancer_le_seed_ne_duplique_rien(env):
    from voilaclip import db
    from voilaclip.models import Account, LinkClick, Publication, Source

    def releve() -> dict:
        with db.session() as s:
            return {"vues": {p.id: {k: v for k, v in p.stats.items() if k != "updated"} for p in s.query(Publication)},
                    "clics": sorted((c.link_id, c.network, c.short_id or "") for c in s.query(LinkClick)),
                    "courbe": s.get(Source, seed_demo.SOURCE_PRETE).analysis["curve"],
                    "poids": s.get(Account, premier["compte"]).weights}

    premier = _semer()
    lignes, valeurs = _inventaire(), releve()
    assert valeurs["poids"]["seen"] == 8   # sept shorts validés, un refusé : le compte a appris huit fois
    assert _semer() == premier and _inventaire() == lignes and releve() == valeurs


@pytest.mark.parametrize("reglage", [{"env": "prod"}, {"dev_login": False}])
def test_le_seed_est_refuse_en_production(env, monkeypatch, reglage):
    from voilaclip import config, db
    from voilaclip.models import Account, Article

    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **reglage))
    with pytest.raises(RuntimeError, match="production"), db.session() as s:
        seed_demo.seed(s)
    with db.session() as s:
        assert s.query(Account).count() == 0 and s.query(Article).count() == 0


def test_noms_des_captures():
    assert captures.slug("/") == "accueil" and captures.slug("/connexion?suite=/app") == "connexion-suite-app"
    assert captures.slug("/app/shorts/{short}") == "app-shorts-short"
    assert captures.slug(f"/app/sources/{seed_demo.SOURCE_PRETE}") == f"app-sources-{seed_demo.SOURCE_PRETE[:8]}"
    assert captures.resoudre("/app/sources/{source}") == f"/app/sources/{seed_demo.SOURCE_PRETE}"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent : les médias ne sont pas fabriqués")
def test_les_medias_de_demonstration_sont_de_vrais_fichiers(client):
    from voilaclip import db, storage
    from voilaclip.media import ffmpeg
    from voilaclip.models import Short

    debut = time.monotonic()
    rapport = _semer(medias=True)
    assert rapport["medias"] is True and time.monotonic() - debut < 20
    with db.session() as s:
        montes = [x for x in s.query(Short) if x.video_path]
        sans_fichier = [x for x in s.query(Short) if not x.video_path]
    assert len(montes) == 10 and [x.status for x in sans_fichier] == ["failed"] and not sans_fichier[0].thumbs
    for short in montes:
        video = storage.abs_path(short.video_path)
        assert video.parent == storage.source_dir(short.account_id, short.source_id) / "shorts"
        info = ffmpeg.probe(video)
        assert (info.width, info.height, info.has_audio) == (360, 640, True) and 2.8 < info.duration < 3.3
        for miniature in short.thumbs:
            assert storage.abs_path(miniature["vertical"]).read_bytes()[:3] == b"\xff\xd8\xff"
            assert storage.abs_path(miniature["landscape"]).read_bytes()[:3] == b"\xff\xd8\xff"
    # Servis par l'application à leur propriétaire seulement.
    assert client.get(f"/media/{montes[0].video_path}", follow_redirects=False).status_code == 303
    login(client, seed_demo.NOM_DEMO)
    assert client.get(f"/media/{montes[0].video_path}").headers["content-type"].startswith("video/")
    assert client.get(f"/media/{montes[0].thumbs[2]['landscape']}").headers["content-type"] == "image/jpeg"
    # Relancer ne refabrique pas des fichiers déjà en place.
    date = video.stat().st_mtime_ns
    assert _semer(medias=None)["medias"] is True and video.stat().st_mtime_ns == date
