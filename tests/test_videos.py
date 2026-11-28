"""La vidéothèque de l'espace (/app/videos) et les deux chaînes du tableau de bord (Twitch ET YouTube).

Demandes du 15/11 : « le bouton vidéo n'envoie vers rien de plus que le dashboard » (le menu pointait sur une
ancre du tableau de bord) et « il manque le lien de la chaîne YouTube en plus de Twitch »."""
import dataclasses
import html
import re

from conftest import login


def _espace(client, nom="Vidéaste"):
    """Deux vidéos ; la première porte quatre shorts (prêt, validé, publié, refusé), la seconde aucun."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source, User
    login(client, nom)
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        live = Source(account_id=acc, kind="youtube", title="Soirée Isaac", status="ready", duration=3140,
                      file_path=f"comptes/{acc}/a/source.mp4", game="generic")
        vide = Source(account_id=acc, kind="upload", title="Live sans short", status="analyzing", duration=600,
                      game="fortnite", progress=0.4)
        s.add_all([live, vide])
        s.flush()
        ids = {"acc": acc, "live": live.id, "vide": vide.id}
        for etat in ("ready", "approved", "published", "rejected"):
            m = Moment(account_id=acc, source_id=live.id, start=10, end=40, peak=30, labels=["laugh"], score=1.0,
                       auto_start=10, auto_end=40)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=live.id, moment_id=m.id, status=etat, title=f"Short {etat}",
                       video_path=f"comptes/{acc}/a/shorts/{etat}.mp4", score=1.0, duration=31.0,
                       thumbs=[{"landscape": "l.jpg", "vertical": "v.jpg", "t": 30, "text": "REGARDE", "key": "A"}])
            s.add(sh)
            s.flush()
            ids[etat] = sh.id
    return ids


def _cartes(page: str) -> list[str]:
    return re.findall(r'<h3><a href="/app/shorts/[0-9a-f]+">([^<]+)</a></h3>', page)


def test_le_menu_videos_ouvre_une_vraie_page(client):
    ids = _espace(client)
    tableau = html.unescape(client.get("/app").text)
    assert 'href="/app/videos"' in tableau and 'href="/app#videos"' not in tableau          # plus une ancre du tableau
    r = client.get("/app/videos")
    page = html.unescape(r.text)
    assert r.status_code == 200 and "<h1>Vidéos</h1>" in page
    assert '<a href="/app/videos" aria-current="page"' in page                               # rubrique allumée
    # les deux vidéos, avec le compte de leurs shorts par état
    assert f'href="/app/sources/{ids["live"]}"' in page and "Soirée Isaac" in page and "vidéo YouTube" in page
    assert "Live sans short" in page and "fichier envoyé" in page
    assert "4 shorts" in page and "à valider 1 · validés 1 · publiés 1" in page
    assert 'href="/app#importer"' in page and 'id="importer"' in tableau                     # l'import reste au tableau
    # tous les shorts, puis par état
    assert sorted(_cartes(page)) == ["Short approved", "Short published", "Short ready", "Short rejected"]
    for filtre, attendus in (("a-valider", ["Short ready"]), ("valides", ["Short approved"]),
                             ("publies", ["Short published"]), ("refuses", ["Short rejected"]), ("en-cours", [])):
        filtree = html.unescape(client.get(f"/app/videos?etat={filtre}").text)
        assert _cartes(filtree) == attendus, filtre
        assert f'href="/app/videos?etat={filtre}#shorts" aria-current="true"' in filtree
    assert "Aucun short dans cet état" in html.unescape(client.get("/app/videos?etat=en-cours").text)
    # chaque carte renvoie à sa vidéo ; un filtre ou une page illisibles n'échouent pas
    assert page.count(f'<p class="sc__m"><a href="/app/sources/{ids["live"]}">Soirée Isaac</a></p>') == 4
    assert client.get("/app/videos?etat=inconnu&page=abc").status_code == 200
    assert _cartes(html.unescape(client.get("/app/videos?page=2").text)) == []


def test_la_videotheque_ne_montre_que_son_espace_et_se_dit_vide(client):
    _espace(client, "Premier")
    client.post("/auth/deconnexion")
    login(client, "Second")
    page = html.unescape(client.get("/app/videos").text)
    assert "Soirée Isaac" not in page and _cartes(page) == []
    assert "Aucune vidéo pour l'instant" in page and "Aucun short ici" in page
    client.post("/auth/deconnexion")
    assert client.get("/app/videos", follow_redirects=False).status_code in (303, 307)       # sans session : connexion


def test_les_deux_chaines_sur_le_tableau_de_bord(client, monkeypatch):
    from voilaclip import config, db, services
    from voilaclip.models import Account, User
    login(client, "Chaînes")
    tableau = html.unescape(client.get("/app").text)
    # rien n'est ouvert sur ce serveur : les deux chaînes sont nommées, sans lien qui mène à une impasse
    assert "Tes chaînes" in tableau and "Relier ma chaîne Twitch" in tableau and "Relier ma chaîne YouTube" in tableau
    assert tableau.count("bientôt disponible") == 2
    assert 'href="/auth/twitch"' not in tableau and 'href="/auth/google?but=youtube"' not in tableau
    assert tableau.count("Ce que cette liaison permettra, et ne permettra pas") == 2          # mais l'explication, oui
    assert "twitch.tv/videos/… ou https://www.youtube.com/watch?v=…" in tableau               # les deux formes de lien
    # les deux liaisons ouvertes : un bouton chacune
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, twitch_client_id="t", twitch_client_secret="t", google_client_id="g", google_client_secret="g"))
    tableau = html.unescape(client.get("/app").text)
    # … qui mène à la fiche de l'accès : on lit ce que la liaison permet avant de la faire
    assert 'href="/app/connexions#twitch">Relier ma chaîne Twitch</a>' in tableau
    assert 'href="/app/connexions#youtube">Relier ma chaîne YouTube</a>' in tableau and "bientôt disponible" not in tableau
    # chaînes déclarées pour l'espace (bêta) : chacune avec son lien, YouTube par son nom de chaîne
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Chaînes").one().account_id
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}),
                           "chaines": {"twitch": ["sukoplay"], "youtube": ["UCo6e1fUdYC2-8mBw381DUXg", "sukoplayy"]}}
    tableau = html.unescape(client.get("/app").text)
    assert 'href="https://www.twitch.tv/sukoplay" target="_blank" rel="noopener noreferrer"' in tableau
    assert 'href="https://www.youtube.com/@sukoplayy" target="_blank" rel="noopener noreferrer"' in tableau
    assert "youtube.com/@sukoplayy" in tableau and tableau.count("déclarée") == 2
    # chaîne YouTube reliée par le streamer : son nom, et le lien de la chaîne
    with db.session() as s:
        services.upsert_connection(s, acc, "youtube", "UCabcdefghijklmnopqrstuv", "SuKoPlay",
                                   {"access_token": "x", "expires_in": 3600})
    tableau = html.unescape(client.get("/app").text)
    assert 'href="https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv"' in tableau and ">SuKoPlay</a>" in tableau
    assert tableau.count("reliée") >= 1 and tableau.count("déclarée") == 1


def test_le_logo_revient_a_l_accueil_et_mon_espace_est_mis_en_avant(client):
    """Demande du 15/11 : « si on clique sur le logo ça doit revenir à la page par défaut, pas /app » et
    « mettre plus en avant le bouton mon espace »."""
    accueil = html.unescape(client.get("/").text)
    assert '<a class="brand" href="/"' in accueil and "Mon espace" not in accueil            # visiteur : l'essai
    assert 'data-offre="essai" data-emplacement="hero"' in accueil
    login(client, "Habituée")
    accueil = html.unescape(client.get("/").text)
    assert '<a class="brand" href="/"' in accueil and '<a class="brand" href="/app"' not in accueil
    assert '<a class="btn btn--pri btn--sm" href="/app">Mon espace</a>' in accueil            # en-tête : bouton plein
    assert accueil.count('<a class="btn btn--pri" href="/app">Mon espace') == 2               # haut et bas de page
    assert 'data-emplacement="hero"' not in accueil
    assert '<a class="btn btn--pri btn--sm" href="/app">My space</a>' in html.unescape(client.get("/en").text)
    application = html.unescape(client.get("/app").text)
    assert '<a class="brand" href="/" aria-label="VoilaClip, accueil">' in application        # le logo de l'application aussi
    assert '<a class="brandm" href="/" aria-label="VoilaClip, accueil">' in application
    assert '<a href="/app" aria-current="page"' in application                                # le tableau de bord garde son entrée


def _relance(client, ids, source, **donnees):
    from voilaclip import db
    from voilaclip.models import Job, Source
    r = client.post(f"/app/sources/{source}/analyser", data={"game": "generic", "shorts_wanted": 0, **donnees},
                    follow_redirects=False)
    assert r.status_code == 303
    page = html.unescape(client.get(f"/app/sources/{source}").text)
    with db.session() as s:
        src = s.get(Source, source)
        taches = sorted(j.kind for j in s.query(Job).filter(Job.kind.in_(("ingest", "analyze")), Job.status == "queued")
                        if j.payload.get("source_id") == source)
        return page, src.status, src.error, src.purged_at, taches


def test_relancer_une_video_refusee_pour_quota_reverifie_le_quota(client, monkeypatch):
    """« Relancer » lançait l'analyse d'une vidéo refusée pour quota : elle repasse maintenant par l'entrée, qui
    relit sa durée et revérifie les heures de la formule."""
    import pytest
    from voilaclip import db, jobs, pipeline, storage
    from voilaclip.integrations import download
    from voilaclip.media import ffmpeg
    from voilaclip.models import Job, Source
    ids = _espace(client)
    fichier = storage.source_dir(ids["acc"], ids["live"]) / "source.mp4"          # la vidéo a bien été récupérée
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_bytes(b"x")
    with db.session() as s:
        src = s.get(Source, ids["live"])
        src.status, src.duration, src.file_path = "failed", 3 * 3600, storage.rel(fichier)
        src.error = "Quota de la formule Essai atteint (5.0 h sur 5 h ce mois-ci)."
        s.add(Source(account_id=ids["acc"], kind="upload", title="Déjà traitée", status="ready", duration=4 * 3600))
    page, etat, erreur, _, taches = _relance(client, ids, ids["live"])
    assert taches == ["ingest"] and etat == "queued" and erreur == ""            # jamais l'analyse directement
    assert "La vidéo repart du début" in page
    # l'entrée refuse de nouveau (4 h déjà prises + 3 h pour une formule de 5 h), sans rien récupérer ni analyser
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("le fichier est déjà là"))
    monkeypatch.setattr(ffmpeg, "probe", lambda path: ffmpeg.ProbeInfo(
        duration=3 * 3600.0, width=1920, height=1080, fps=30.0, has_audio=True, has_video=True, video_codec="h264"))
    with pytest.raises(jobs.Permanent, match="Quota de la formule Essai atteint"):
        pipeline.ingest({"source_id": ids["live"]})
    with db.session() as s:
        assert s.query(Job).filter_by(kind="analyze").count() == 0


def test_relancer_une_video_prete_au_dela_du_quota_est_refuse(client):
    from voilaclip import db
    from voilaclip.models import Source
    ids = _espace(client)
    with db.session() as s:
        s.add(Source(account_id=ids["acc"], kind="upload", title="Longue", status="ready", duration=5 * 3600))
    page, etat, _, _, taches = _relance(client, ids, ids["live"])               # 5 h + 52 min pour une formule de 5 h
    assert taches == [] and etat == "ready" and "Quota de la formule" in page
    with db.session() as s:
        s.query(Source).filter_by(title="Longue").delete()
    page, etat, _, _, taches = _relance(client, ids, ids["live"], game="fortnite", shorts_wanted=4)
    assert taches == ["analyze"] and etat == "queued" and "Nouvelle analyse lancée" in page
    with db.session() as s:
        assert (s.get(Source, ids["live"]).game, s.get(Source, ids["live"]).shorts_wanted) == ("fortnite", 4)
    # déjà en cours : rien de plus
    page, etat, _, _, taches = _relance(client, ids, ids["live"])
    assert taches == ["analyze"] and "déjà en cours de traitement" in page


def test_relancer_recupere_de_nouveau_une_video_importee_par_lien(client):
    """Le fichier d'origine d'une vidéo finie peut avoir été retiré pour faire de la place : « Relancer » le récupère."""
    from voilaclip import db
    from voilaclip.models import Source, now
    ids = _espace(client)
    with db.session() as s:
        src = s.get(Source, ids["live"])
        src.file_path, src.purged_at = "", now()
        envoyee = Source(account_id=ids["acc"], kind="upload", title="Fichier envoyé puis retiré", status="ready",
                         duration=600, file_path="", purged_at=now())
        s.add(envoyee)
        s.flush()
        ids["envoyee"] = envoyee.id
    page = html.unescape(client.get(f"/app/sources/{ids['live']}").text)
    assert "« Relancer » le récupère de nouveau depuis ta chaîne" in page
    assert re.search(r'<button class="btn btn--sec" type="submit" >Relancer</button>', page)            # bouton actif
    page, etat, _, retiree, taches = _relance(client, ids, ids["live"])
    assert taches == ["ingest"] and etat == "queued" and retiree is None
    assert "récupérée de nouveau, puis analysée" in page
    # un fichier ENVOYÉ puis retiré ne se récupère pas : bouton éteint, demande refusée
    page = html.unescape(client.get(f"/app/sources/{ids['envoyee']}").text)
    assert re.search(r'<button class="btn btn--sec" type="submit" disabled>Relancer</button>', page)
    page, etat, _, _, taches = _relance(client, ids, ids["envoyee"])
    assert taches == [] and etat == "ready" and "La vidéo d'origine a été supprimée" in page
