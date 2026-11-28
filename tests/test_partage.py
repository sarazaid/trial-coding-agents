"""Partage des shorts : avis et commentaires de l'équipe, liens secrets, page publique et ses fichiers,
déplacement d'une vidéo entre espaces, import d'un short déjà monté.

Le fil rouge est le cloisonnement : un membre d'un autre espace ne lit ni avis, ni commentaire, ni lien ; un
jeton ne donne que les fichiers des shorts de son lien.
"""
import dataclasses
import html
import os
import re
import shutil
import subprocess
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import login

ADMIN = "adm_" + "p" * 40
VIDEO = bytes(range(256)) * 400          # 102 400 octets reconnaissables (lecture partielle)
IMAGE = b"\xff\xd8\xff\xe0" + b"miniature" * 50


@pytest.fixture(autouse=True)
def _sans_limite_de_debit():
    """Ces tests enchaînent des dizaines de demandes refusées : la limitation de débit est levée, sauf dans
    le test qui la vérifie (`_limites_reelles`)."""
    from voilaclip.web import partage as web
    debits = (web.DEBIT_PAGES, web.DEBIT_FICHIERS, web.DEBIT_REFUS)
    reelles = [debit.limite for debit in debits]
    for debit in debits:
        debit.vider()
        debit.limite = 10 ** 9
    yield
    for debit, limite in zip(debits, reelles, strict=True):
        debit.limite = limite
        debit.vider()


def _limites_reelles() -> None:
    from voilaclip.web import partage as web
    web.DEBIT_PAGES.limite, web.DEBIT_FICHIERS.limite, web.DEBIT_REFUS.limite = 60, 600, 20


def _admin(monkeypatch) -> dict:
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=ADMIN))
    return {"Authorization": f"Bearer {ADMIN}"}


def _personne(name: str):
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        return s.scalar(select(User).where(User.name == name))


def _espace(client, name: str) -> str:
    """Connecte `name` (son espace est créé au besoin) et rend l'identifiant de son espace."""
    client.post("/auth/deconnexion")
    login(client, name)
    return _personne(name).account_id


def _membre(account_id: str, name: str, role: str = "membre") -> None:
    """Une personne de plus dans l'espace : la connexion de développement la retrouvera par son adresse."""
    from voilaclip import db, security
    from voilaclip.models import User
    with db.session() as s:
        s.add(User(account_id=account_id, name=name, role=role,
                   email=f"dev+{security.hash_token(name)[:8]}@example.com"))


def _short(account_id: str, title: str = "Un short", *, status: str = "ready", fichiers: bool = True,
           source_id: str | None = None) -> tuple[str, str]:
    """Une vidéo, son moment et son short monté (fichiers factices). Rend (source, short)."""
    from voilaclip import db, storage
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        if source_id is None:
            src = Source(account_id=account_id, kind="upload", title=f"Vidéo de {title}", status="ready",
                         duration=600.0)
            s.add(src)
            s.flush()
            source_id = src.id
        m = Moment(account_id=account_id, source_id=source_id, start=10.0, end=36.0, peak=20.0, score=1.2,
                   labels=["laugh"], auto_start=10.0, auto_end=36.0)
        s.add(m)
        s.flush()
        sh = Short(account_id=account_id, source_id=source_id, moment_id=m.id, status=status, title=title,
                   hook="REGARDE ÇA", description="Une description.", hashtags=["#jeu"], duration=26.0)
        s.add(sh)
        s.flush()
        dossier = storage.source_dir(account_id, source_id) / "shorts"
        dossier.mkdir(exist_ok=True)
        video, vertical, paysage = (dossier / f"{sh.id}.mp4", dossier / f"{sh.id}-miniature-0-v.jpg",
                                    dossier / f"{sh.id}-miniature-0.jpg")
        if fichiers:
            video.write_bytes(VIDEO)
            vertical.write_bytes(IMAGE + b"v")
            paysage.write_bytes(IMAGE + b"p")
        sh.video_path = storage.rel(video)
        sh.thumbs = [{"vertical": storage.rel(vertical), "landscape": storage.rel(paysage), "t": 20.0, "text": "X"}]
        return source_id, sh.id


def _creer_lien(client, shorts: list[str], **champs) -> str:
    """Crée un lien par le formulaire de l'application ; rend le jeton lu dans la page (montré une seule fois)."""
    r = client.post("/app/partages", data={"short": shorts, "echeance": "7", **champs}, follow_redirects=False)
    assert r.status_code == 200, (r.status_code, r.headers.get("location"))
    assert r.headers["cache-control"] == "no-store"
    trouve = re.search(r'value="http://testserver/p/([A-Za-z0-9_-]+)"', r.text)
    assert trouve, "l'adresse du lien n'est pas dans la page"
    return trouve.group(1)


def _visiteur(client) -> TestClient:
    """Un second navigateur, sans session, sur la même application."""
    return TestClient(client.app, base_url="http://testserver")


def _lien(jeton: str):
    from voilaclip import db, security
    from voilaclip.models_partage import ShareLink
    with db.session() as s:
        return s.scalar(select(ShareLink).where(ShareLink.token_hash == security.hash_token(jeton)))


def _modifier(modele, ident: str, **champs) -> None:
    from voilaclip import db
    with db.session() as s:
        objet = s.get(modele, ident)
        for cle, valeur in champs.items():
            setattr(objet, cle, valeur)


# ---------------------------------------------------------------- avis et commentaires

def test_un_avis_par_personne_modifiable_et_compte_dans_la_liste(client):
    from voilaclip import db
    from voilaclip.models_partage import ShortOpinion

    espace = _espace(client, "Jérémy")
    _membre(espace, "Benjamin")
    source, short = _short(espace, "Le clutch")

    def avis() -> dict:
        with db.session() as s:
            return {_personne_nom(s, o.user_id): o.value for o in s.scalars(select(ShortOpinion))}

    def _personne_nom(s, user_id):
        from voilaclip.models import User
        return s.get(User, user_id).name

    r = client.post(f"/app/shorts/{short}/avis", data={"valeur": "haut"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/app/shorts/{short}#equipe"
    assert avis() == {"Jérémy": 1}
    client.post(f"/app/shorts/{short}/avis", data={"valeur": "haut"})      # deux fois : toujours un seul avis
    client.post(f"/app/shorts/{short}/avis", data={"valeur": "bas"})       # modifiable
    assert avis() == {"Jérémy": -1}
    _espace(client, "Benjamin")
    client.post(f"/app/shorts/{short}/avis", data={"valeur": "haut"})
    assert avis() == {"Jérémy": -1, "Benjamin": 1}

    page = html.unescape(client.get(f"/app/shorts/{short}").text)
    assert "Avis de l'équipe" in page and "1 pour · 1 contre" in page
    assert "Pour : Benjamin" in page and "Contre : Jérémy" in page
    assert 'value="aucun" aria-pressed="true"' in page                      # son pouce haut est enfoncé
    liste = html.unescape(client.get(f"/app/sources/{source}").text)
    assert 'class="sc__av"' in liste and "1 pouce haut" in liste and "1 pouce bas" in liste

    client.post(f"/app/shorts/{short}/avis", data={"valeur": "aucun"})      # retiré
    assert avis() == {"Jérémy": -1}
    assert client.post("/app/shorts/inconnu/avis", data={"valeur": "haut"}).status_code == 404


def test_commentaires_texte_seul_borne_et_suppression(client):
    from voilaclip import db
    from voilaclip.models_partage import ShortComment

    espace = _espace(client, "Jérémy")            # propriétaire de l'espace
    _membre(espace, "Benjamin")
    _membre(espace, "Camille")
    source, short = _short(espace, "Le clutch")

    def corps() -> list[str]:
        with db.session() as s:
            return [c.body for c in s.scalars(select(ShortComment).order_by(ShortComment.created_at))]

    def ident(texte: str) -> str:
        with db.session() as s:
            return s.scalar(select(ShortComment.id).where(ShortComment.body == texte))

    _espace(client, "Benjamin")
    piege = '<script>alert("x")</script> & <b>gras</b>'
    r = client.post(f"/app/shorts/{short}/commentaires", data={"texte": piege}, follow_redirects=False)
    assert r.status_code == 303 and corps() == [piege]
    page = client.get(f"/app/shorts/{short}").text
    assert "&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt; &amp; &lt;b&gt;gras&lt;/b&gt;" in page
    assert "<script>alert" not in page and "<b>gras</b>" not in page
    # 1 000 caractères au plus, jamais vide ; les fins de ligne du navigateur comptent pour un caractère.
    trop_long = client.post(f"/app/shorts/{short}/commentaires", data={"texte": "x" * 1001})
    vide = client.post(f"/app/shorts/{short}/commentaires", data={"texte": "  \r\n "})
    assert corps() == [piege]   # le refus est dit sur la page du short, où le formulaire ramène
    assert "Commentaire trop long" in html.unescape(trop_long.text)
    assert "Écris quelque chose" in html.unescape(vide.text)
    long = "a\r\n" + "y" * 998
    client.post(f"/app/shorts/{short}/commentaires", data={"texte": long})
    assert corps() == [piege, "a\n" + "y" * 998]
    liste = html.unescape(client.get(f"/app/sources/{source}").text)
    assert "2 commentaires" in liste

    # Camille (membre) ne supprime pas le commentaire de Benjamin ; Benjamin (auteur) oui ; Jérémy (propriétaire) aussi.
    _espace(client, "Camille")
    page = client.get(f"/app/shorts/{short}").text
    assert "/supprimer" not in page
    refus = client.post(f"/app/shorts/{short}/commentaires/{ident(piege)}/supprimer")
    assert len(corps()) == 2 and "Seuls l'auteur du commentaire" in html.unescape(refus.text)
    _espace(client, "Benjamin")
    assert f"/commentaires/{ident(piege)}/supprimer" in client.get(f"/app/shorts/{short}").text
    client.post(f"/app/shorts/{short}/commentaires/{ident(piege)}/supprimer")
    assert corps() == ["a\n" + "y" * 998]
    _espace(client, "Jérémy")
    client.post(f"/app/shorts/{short}/commentaires/{ident(corps()[0])}/supprimer")
    assert corps() == []


def test_un_autre_espace_ne_lit_ni_avis_ni_commentaires_ni_liens(client):
    from voilaclip import db, partage
    from voilaclip.models_partage import ShareLink, ShortComment, ShortOpinion

    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Short de Jérémy")
    client.post(f"/app/shorts/{short}/avis", data={"valeur": "haut"})
    client.post(f"/app/shorts/{short}/commentaires", data={"texte": "Entre nous seulement."})
    jeton = _creer_lien(client, [short], nom="Lien de Jérémy")
    with db.session() as s:
        commentaire = s.scalar(select(ShortComment.id))
        lien = s.scalar(select(ShareLink.id))

    autre = _espace(client, "Intrus")
    _, short_intrus = _short(autre, "Short de l'intrus")
    assert client.get(f"/app/shorts/{short}").status_code == 404
    assert client.post(f"/app/shorts/{short}/avis", data={"valeur": "bas"}).status_code == 404
    assert client.post(f"/app/shorts/{short}/commentaires", data={"texte": "coucou"}).status_code == 404
    assert client.post(f"/app/shorts/{short}/commentaires/{commentaire}/supprimer").status_code == 404
    assert client.post(f"/app/shorts/{short_intrus}/commentaires/{commentaire}/supprimer").status_code == 404
    assert client.post(f"/app/partages/{lien}/revoquer").status_code == 404
    # Ni seul, ni glissé dans une sélection avec un de ses propres shorts : un short d'un autre espace n'existe pas.
    for selection in ([short], [short_intrus, short]):
        assert client.post("/app/partages", data={"short": selection}).status_code == 404
    assert client.get(f"/app/partages?source={_source_de(short)}").status_code == 404
    page = html.unescape(client.get("/app/partages").text)
    assert "Lien de Jérémy" not in page and "Short de Jérémy" not in page and "Aucun lien actif" in page
    with db.session() as s:
        intrus = _personne("Intrus")
        assert partage.counts(s, autre, [short]) == {}
        assert partage.opinions(s, intrus, short)["pour"] == 0
        assert partage.comments(s, autre, short) == [] and partage.active_links(s, autre) == []
        assert s.scalar(select(ShortOpinion.value)) == 1 and s.scalars(select(ShortComment)).one().body
        assert s.scalars(select(ShareLink)).one().revoked_at is None
    assert _visiteur(client).get(f"/p/{jeton}").status_code == 200       # le lien de Jérémy marche toujours


def _source_de(short_id: str) -> str:
    from voilaclip import db
    from voilaclip.models import Short
    with db.session() as s:
        return s.get(Short, short_id).source_id


# ---------------------------------------------------------------- lien, page publique, fichiers

def test_lien_secret_page_publique_non_indexee_et_apercu(client):
    from voilaclip import db, security
    from voilaclip.models import now
    from voilaclip.models_partage import ShareLink

    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Top 1 avec <un> point de vie")
    jeton = _creer_lien(client, [short], telechargement="1")
    assert len(jeton) >= 43
    with db.session() as s:
        lien = s.scalars(select(ShareLink)).one()
        # Seul le haché est gardé : le jeton n'est écrit dans aucune colonne.
        assert lien.token_hash == security.hash_token(jeton)
        assert jeton not in " ".join(str(getattr(lien, c.name)) for c in ShareLink.__table__.columns)
        assert timedelta(days=6, hours=23) < lien.expires_at - now() < timedelta(days=7, minutes=1)
        assert lien.allow_download and lien.views == 0

    visiteur = _visiteur(client)
    r = visiteur.get(f"/p/{jeton}")
    assert r.status_code == 200 and "set-cookie" not in r.headers            # ni session ni cookie pour le visiteur
    assert r.headers["x-robots-tag"] == "noindex, nofollow, noarchive"
    assert r.headers["cache-control"] == "private, no-store" and r.headers["referrer-policy"] == "strict-origin"
    regles = dict(regle.strip().split(" ", 1) for regle in r.headers["content-security-policy"].split(";"))
    # Rangement « objet » (VC_TESTS_STOCKAGE=objet) : la vidéo se lit aussi à l'adresse signée du stockage, son seul
    # hôte, en media-src seulement ; en rangement « local », rien que 'self'.
    from voilaclip import storage
    origine = storage.origine_objets()
    assert bool(origine) == storage.objet() and regles["media-src"] == ("'self'" + (f" {origine}" if origine else ""))
    assert regles["default-src"] == "'none'" and regles["script-src"] == "'self'"
    assert regles["img-src"] == "'self'" and regles["connect-src"] == "'none'" and "unsafe" not in str(regles)
    page = r.text
    assert '<meta name="robots" content="noindex' in page and 'rel="canonical"' not in page
    assert "Top 1 avec &lt;un&gt; point de vie" in page and "<un>" not in page
    assert f'<video class="player" src="/p/{jeton}/video"' in page and f'poster="/p/{jeton}/miniature"' in page
    assert f'href="/p/{jeton}/video?dl=1" download' in page and "controlslist" not in page
    assert "REGARDE ÇA" in page and "#jeu" in page and "Essayer VoilaClip" in page
    assert "/media/" not in page and espace not in page and short not in page   # ni chemin ni identifiant interne
    for balise, valeur in (("og:title", "Top 1 avec &lt;un&gt; point de vie"), ("og:type", "video.other"),
                           ("og:image", f"http://testserver/p/{jeton}/miniature?format=paysage"),
                           ("og:video", f"http://testserver/p/{jeton}/video"), ("og:video:type", "video/mp4"),
                           ("og:site_name", "VoilaClip")):
        assert f'<meta property="{balise}" content="{valeur}">' in page, balise
    assert '<meta name="twitter:card" content="summary_large_image">' in page
    assert f'<meta name="twitter:image" content="http://testserver/p/{jeton}/miniature?format=paysage">' in page
    for balise in re.findall(r"<script\b[^>]*>", page):
        assert 'src="/static/js/' in balise, balise
    assert "<style" not in page and not re.search(r"\son[a-z]+=", page) and " style=" not in page

    # Hors plan du site, hors fichier des robots ; la mesure d'audience n'est jamais chargée sur cette page.
    assert "/p/" not in client.get("/sitemap.xml").text and "/p/" not in client.get("/robots.txt").text
    from voilaclip import config
    avant = config.settings
    config.settings = dataclasses.replace(avant, openpanel_client_id="client-de-test", openpanel_api_url="https://mesure.example.org")
    try:
        assert 'id="cookie"' in visiteur.get("/").text
        mesuree = visiteur.get(f"/p/{jeton}")
        assert 'id="cookie"' not in mesuree.text and "mesure.example.org" not in mesuree.text
        assert "mesure.example.org" not in mesuree.headers["content-security-policy"]
    finally:
        config.settings = avant

    # Compteur de vues : un nombre et une date, rien du visiteur. Ni robot d'aperçu, ni membre de l'espace ; les
    # trois ouvertures du même visiteur ci-dessus font une vue (tests/test_partage_intrusion.py).
    assert _lien(jeton).views == 1
    visiteur.get(f"/p/{jeton}", headers={"User-Agent": "Mozilla/5.0 (compatible; Discordbot/2.0)"})
    visiteur.get(f"/p/{jeton}", headers={"User-Agent": "WhatsApp/2.23"})
    client.get(f"/p/{jeton}")                                               # Jérémy, connecté
    lien = _lien(jeton)
    assert lien.views == 1 and lien.last_viewed_at is not None
    colonnes = {c.name for c in ShareLink.__table__.columns}
    assert not {c for c in colonnes if "ip" in c.split("_") or "agent" in c or "cookie" in c or "visitor" in c}

    # La page dans la langue du visiteur (six langues), l'application en français et en anglais.
    assert "Geteilter Short" in visiteur.get(f"/p/{jeton}", headers={"Accept-Language": "de-DE,de;q=0.9"}).text
    assert "Short compartido" in visiteur.get(f"/p/{jeton}?l=es").text
    assert "Shared short" in visiteur.get(f"/p/{jeton}", headers={"Accept-Language": "en"}).text


def test_fichiers_du_lien_type_lecture_partielle_telechargement(client):
    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Été : le clutch !")
    jeton = _creer_lien(client, [short], telechargement="1")
    visiteur = _visiteur(client)

    r = visiteur.get(f"/p/{jeton}/video")
    assert r.status_code == 200 and r.content == VIDEO and r.headers["content-type"] == "video/mp4"
    assert r.headers["accept-ranges"] == "bytes" and r.headers["x-robots-tag"].startswith("noindex")
    assert r.headers["cache-control"] == "private, no-cache" and "content-disposition" not in r.headers
    # Lecture partielle : le lecteur du navigateur demande des morceaux.
    r = visiteur.get(f"/p/{jeton}/video", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.content == VIDEO[:100]
    assert r.headers["content-range"] == f"bytes 0-99/{len(VIDEO)}" and r.headers["content-length"] == "100"
    r = visiteur.get(f"/p/{jeton}/video", headers={"Range": "bytes=100000-"})
    assert r.status_code == 206 and r.content == VIDEO[100000:]
    assert r.headers["content-range"] == f"bytes 100000-{len(VIDEO) - 1}/{len(VIDEO)}"
    r = visiteur.get(f"/p/{jeton}/video", headers={"Range": "bytes=-256"})
    assert r.status_code == 206 and r.content == VIDEO[-256:]
    assert visiteur.get(f"/p/{jeton}/video", headers={"Range": f"bytes={len(VIDEO) + 5}-"}).status_code == 416
    # Avec l'identifiant du short aussi ; les miniatures dans leurs deux formats.
    assert visiteur.get(f"/p/{jeton}/video/{short}").content == VIDEO
    r = visiteur.get(f"/p/{jeton}/miniature")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content == IMAGE + b"v"
    assert visiteur.get(f"/p/{jeton}/miniature?format=paysage").content == IMAGE + b"p"
    assert visiteur.get(f"/p/{jeton}/miniature/{short}?format=paysage").content == IMAGE + b"p"
    # Téléchargement : en pièce jointe, sous un nom lisible.
    r = visiteur.get(f"/p/{jeton}/video?dl=1")
    assert r.status_code == 200 and r.content == VIDEO
    assert r.headers["content-disposition"] == f'attachment; filename="ete-le-clutch-{short[:6]}.mp4"'

    # Lien sans téléchargement : ni bouton, ni pièce jointe ; la lecture reste possible.
    sans = _creer_lien(client, [short])
    page = visiteur.get(f"/p/{sans}").text
    assert "?dl=1" not in page and 'controlslist="nodownload"' in page
    assert visiteur.get(f"/p/{sans}/video?dl=1").status_code == 403
    assert visiteur.get(f"/p/{sans}/video").status_code == 200


def test_jeton_inconnu_expire_revoque(client):
    from voilaclip.models import now
    from voilaclip.models_partage import ShareLink

    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Le clutch")
    visiteur = _visiteur(client)

    def partout(jeton: str) -> set[int]:
        return {visiteur.get(f"/p/{jeton}{suite}").status_code
                for suite in ("", "/video", f"/video/{short}", "/miniature", f"/miniature/{short}", "/video?dl=1")}

    inconnu = "A" * 43
    assert partout(inconnu) == {404}
    for mal_forme in ("court", "a" * 200, "%2e%2e", "..%2f..%2fetc%2fpasswd", "jeton avec espace" + "x" * 30):
        assert visiteur.get(f"/p/{mal_forme}").status_code == 404, mal_forme
    page = visiteur.get(f"/p/{inconnu}")
    assert "noindex" in page.text and short not in page.text

    expire = _creer_lien(client, [short], telechargement="1")
    assert partout(expire) == {200}
    _modifier(ShareLink, _lien(expire).id, expires_at=now() - timedelta(seconds=5))
    assert partout(expire) == {404}

    revoque = _creer_lien(client, [short], telechargement="1")
    sans_fin = _creer_lien(client, [short], echeance="sans", telechargement="1")
    assert _lien(sans_fin).expires_at is None and partout(revoque) == {200}
    liste = html.unescape(client.get("/app/partages").text)
    assert liste.count("/revoquer") == 2 and "sans échéance" in liste       # l'expiré n'est plus dans la liste
    r = client.post(f"/app/partages/{_lien(revoque).id}/revoquer", follow_redirects=False)
    assert r.status_code == 303 and _lien(revoque).revoked_at is not None
    assert partout(revoque) == {404} and partout(sans_fin) == {200}         # tout de suite, et lui seul
    assert client.get("/app/partages").text.count("/revoquer") == 1
    # Échéances : 7 jours par défaut, 30 jours, sans échéance ; une valeur inconnue retombe sur 7 jours.
    trente, defaut = _creer_lien(client, [short], echeance="30"), _creer_lien(client, [short], echeance="999")
    assert timedelta(days=29, hours=23) < _lien(trente).expires_at - now() < timedelta(days=30, minutes=1)
    assert timedelta(days=6, hours=23) < _lien(defaut).expires_at - now() < timedelta(days=7, minutes=1)


def test_un_jeton_ne_donne_que_les_shorts_de_son_lien(client):
    from voilaclip import storage
    from voilaclip.models import Short

    autre = _espace(client, "Voisin")
    _, short_voisin = _short(autre, "Short du voisin")
    espace = _espace(client, "Jérémy")
    source, a = _short(espace, "Short A")
    _, b = _short(espace, "Short B", source_id=source)
    _, hors_lien = _short(espace, "Short jamais partagé", source_id=source)
    origine = storage.source_dir(espace, source) / "source.mp4"
    origine.write_bytes(b"VIDEO D'ORIGINE")
    visiteur = _visiteur(client)

    seul = _creer_lien(client, [a])
    for etranger in (hors_lien, b, short_voisin, "inconnu"):
        assert visiteur.get(f"/p/{seul}/video/{etranger}").status_code == 404, etranger
        assert visiteur.get(f"/p/{seul}/miniature/{etranger}").status_code == 404, etranger
        assert visiteur.get(f"/p/{seul}?v={etranger}").status_code == 404, etranger
    assert visiteur.get(f"/p/{seul}/video/{a}").content == VIDEO

    # Sélection : une grille, chaque short par son identifiant, et seulement ceux de la sélection.
    selection = _creer_lien(client, [a, b, a], nom="Sélection du soir")
    page = html.unescape(visiteur.get(f"/p/{selection}").text)
    assert "Sélection du soir" in page and "Short A" in page and "Short B" in page and "<video" not in page
    assert f'href="/p/{selection}?v={a}"' in page and "Short jamais partagé" not in page
    assert f'content="http://testserver/p/{selection}/miniature/{a}?format=paysage"' in page
    ouvert = visiteur.get(f"/p/{selection}?v={b}").text
    assert f'<video class="player" src="/p/{selection}/video/{b}"' in ouvert and 'aria-current="true"' in ouvert
    assert visiteur.get(f"/p/{selection}/video").status_code == 404          # sans identifiant : ambigu, refusé
    assert visiteur.get(f"/p/{selection}/video/{a}").status_code == 200
    assert visiteur.get(f"/p/{selection}/video/{b}").status_code == 200
    assert visiteur.get(f"/p/{selection}/video/{hors_lien}").status_code == 404
    assert visiteur.get(f"/p/{selection}/video/{short_voisin}").status_code == 404

    # Chemins manipulés dans l'adresse : rien ne sort du lien.
    for chemin in (f"/p/{seul}/video/../../../{espace}/{source}/source.mp4", f"/p/{seul}/video/..%2Fsource.mp4",
                   f"/p/{seul}/video/%2e%2e%2f%2e%2e%2fsource.mp4", f"/p/{seul}/video/{a}/../{hors_lien}",
                   f"/p/{seul}/video/{a}%2f..%2f{hors_lien}", f"/p/{seul}/miniature/..%5c..%5csource.mp4",
                   f"/p/{seul}/video/{a}.mp4", f"/p/{seul}/video/{a}%00", f"/p/{seul}/fichier/source.mp4",
                   f"/p/{seul}/video/comptes%2F{espace}%2F{source}%2Fsource.mp4"):
        r = visiteur.get(chemin)
        assert r.status_code == 404 and b"ORIGINE" not in r.content, chemin

    # Même si la ligne en base désignait un autre fichier, il ne serait pas servi : ni un fichier d'un autre
    # espace, ni un autre fichier du compte, ni un autre short, ni un lien symbolique.
    from voilaclip import db
    with db.session() as s:
        bon = s.get(Short, a).video_path
        du_voisin = s.get(Short, short_voisin).video_path
        de_b = s.get(Short, b).video_path
    dossier = storage.source_dir(espace, source) / "shorts"
    (dossier / f"{a}-lien.mp4").symlink_to(origine)
    (dossier / f"{a}-copie.txt").write_bytes(b"AUTRE CHOSE")
    for faux in (du_voisin, storage.rel(origine), f"comptes/{espace}/{source}/shorts/../source.mp4", de_b,
                 f"comptes/{espace}/{source}/shorts/{a}-lien.mp4", f"comptes/{espace}/{source}/shorts/{a}-copie.txt",
                 "../../etc/passwd", "/etc/passwd", ""):
        _modifier(Short, a, video_path=faux)
        assert visiteur.get(f"/p/{seul}/video").status_code == 404, faux
        assert visiteur.get(f"/p/{seul}/video/{a}").status_code == 404, faux
    _modifier(Short, a, video_path=bon)
    assert visiteur.get(f"/p/{seul}/video").status_code == 200

    # Un short remonté n'est plus servi pendant le montage ; un short parti dans un autre espace ne l'est plus du tout.
    _modifier(Short, a, status="rendering")
    assert visiteur.get(f"/p/{seul}").status_code == 404 and visiteur.get(f"/p/{seul}/video").status_code == 404
    assert "Short A" not in html.unescape(visiteur.get(f"/p/{selection}").text)
    _modifier(Short, a, status="approved")
    assert visiteur.get(f"/p/{seul}/video").status_code == 200
    _modifier(Short, a, account_id=autre)
    assert visiteur.get(f"/p/{seul}").status_code == 404 and visiteur.get(f"/p/{seul}/video").status_code == 404
    assert visiteur.get(f"/p/{selection}/video/{a}").status_code == 404
    assert visiteur.get(f"/p/{selection}/video/{b}").status_code == 200


def test_selection_refusee_si_vide_trop_longue_ou_sans_video(client):
    from voilaclip import db, partage
    from voilaclip.models_partage import ShareLink

    espace = _espace(client, "Jérémy")
    source, pret = _short(espace, "Prêt")
    _, en_montage = _short(espace, "En montage", status="rendering", source_id=source)
    for selection in ([], [en_montage], [pret, en_montage]):
        r = client.post("/app/partages", data={"short": selection, "suite": "/app/partages#nouveau"},
                        follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/app/partages#nouveau", selection
    r = client.post("/app/partages", data={"short": [], "suite": "https://ailleurs.example/"}, follow_redirects=False)
    assert r.headers["location"] == "/app/partages"                         # jamais de redirection vers ailleurs
    with db.session() as s:
        assert s.scalar(select(ShareLink.id)) is None
        with pytest.raises(partage.ShareError):
            partage.create_link(s, _personne("Jérémy"), [pret] * 2 + [f"{i:032x}" for i in range(40)])
    page = html.unescape(client.get(f"/app/partages?source={source}&short={pret}").text)
    assert "Prêt" in page and "En montage" not in page and f'value="{pret}" checked' in page


def test_limitation_de_debit(client):
    _limites_reelles()
    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Le clutch")
    jeton = _creer_lien(client, [short])
    visiteur = _visiteur(client)
    assert {visiteur.get(f"/p/{'B' * 42}{i % 10}").status_code for i in range(20)} == {404}
    # Vingt jetons refusés en une minute : ce visiteur n'obtient plus rien, même avec un bon jeton.
    r = visiteur.get(f"/p/{jeton}")
    assert r.status_code == 429 and r.headers["retry-after"] == "60" and "noindex" in r.headers["x-robots-tag"]
    assert visiteur.get(f"/p/{jeton}/video").status_code == 429
    from voilaclip.web import partage as web
    web.DEBIT_REFUS.vider()
    assert visiteur.get(f"/p/{jeton}").status_code == 200
    # Pages : soixante par minute et par visiteur.
    web.DEBIT_PAGES.vider()
    codes = [visiteur.get(f"/p/{jeton}").status_code for _ in range(62)]
    assert codes[:60] == [200] * 60 and codes[60:] == [429, 429]
    assert visiteur.get(f"/p/{jeton}/video").status_code == 200             # les fichiers ont leur propre compteur
    # Rien de l'adresse du visiteur n'est gardé : la clé est une empreinte salée, propre au processus.
    assert all(re.fullmatch(r"[0-9a-f]{24}", cle) for cle in web.DEBIT_PAGES._passages)


# ---------------------------------------------------------------- administration

def _jeu_complet(client, espace: str) -> dict:
    """Une vidéo avec tout ce qui en dépend : moment, short, publication, marqueur, chat, avis, commentaire, lien."""
    from voilaclip import db, storage
    from voilaclip.models import ChatMessage, Connection, Marker, Publication

    source, short = _short(espace, "Short à déplacer")
    client.post(f"/app/shorts/{short}/avis", data={"valeur": "haut"})
    client.post(f"/app/shorts/{short}/commentaires", data={"texte": "Bien vu."})
    jeton = _creer_lien(client, [short])
    with db.session() as s:
        reseau = Connection(account_id=espace, provider="youtube", external_id="UC-test", display_name="Chaîne")
        s.add(reseau)
        s.flush()
        pub = Publication(account_id=espace, short_id=short, connection_id=reseau.id, provider="youtube",
                          status="published", title="Short à déplacer", url="https://youtube.com/shorts/x")
        s.add_all([pub, Marker(account_id=espace, source_id=source, t=12.0, origin="api"),
                   ChatMessage(account_id=espace, source_id=source, t=13.0, text="gg", author_hash="abc")])
        s.flush()
        publication = pub.id
    origine = storage.source_dir(espace, source) / "source.mp4"
    origine.write_bytes(b"ORIGINE")
    (storage.work_dir(espace, source, "analyse") / "audio.bin").write_bytes(b"travail")
    return {"source": source, "short": short, "jeton": jeton, "publication": publication}


def _comptes_des_lignes(source: str, short: str) -> dict:
    from voilaclip import db
    from voilaclip.models import ChatMessage, Marker, Moment, Publication, Short, Source
    from voilaclip.models_partage import ShortComment, ShortOpinion
    with db.session() as s:
        return {
            "source": s.get(Source, source).account_id, "short": s.get(Short, short).account_id,
            "moment": s.scalar(select(Moment.account_id).where(Moment.source_id == source)),
            "publication": s.scalar(select(Publication.account_id).where(Publication.short_id == short)),
            "marqueur": s.scalar(select(Marker.account_id).where(Marker.source_id == source)),
            "chat": s.scalar(select(ChatMessage.account_id).where(ChatMessage.source_id == source)),
            "avis": s.scalar(select(ShortOpinion.account_id).where(ShortOpinion.short_id == short)),
            "commentaire": s.scalar(select(ShortComment.account_id).where(ShortComment.short_id == short))}


def test_admin_deplacer_une_video_et_tout_ce_qui_en_depend(client, monkeypatch):
    from voilaclip import db, storage
    from voilaclip.models import Publication, Short, Source

    entetes = _admin(monkeypatch)
    arrivee = _espace(client, "Jérémy")
    depart = _espace(client, "Benjamin")
    jeu = _jeu_complet(client, depart)
    source, short = jeu["source"], jeu["short"]
    _, reste = _short(depart, "Short qui reste")
    ancien, nouveau = storage.root() / "comptes" / depart / source, storage.root() / "comptes" / arrivee / source
    adresse = f"/api/admin/sources/{source}/deplacer"
    visiteur = _visiteur(client)
    assert visiteur.get(f"/p/{jeu['jeton']}/video").status_code == 200

    # Protégée par le jeton d'administration, comme les autres routes /api/admin.
    assert visiteur.post(adresse, json={"compte": arrivee}).status_code == 401
    assert visiteur.post(adresse, json={"compte": arrivee}, headers={"Authorization": "Bearer faux"}).status_code == 403
    assert client.post(adresse, json={"compte": arrivee}).status_code == 401          # une session ne suffit pas
    assert visiteur.post(adresse, json={"compte": "inconnu"}, headers=entetes).status_code == 404
    assert visiteur.post("/api/admin/sources/inconnue/deplacer", json={"compte": arrivee},
                         headers=entetes).status_code == 404
    assert visiteur.post(adresse, json={"compte": depart}, headers=entetes).status_code == 409

    # Refusé tant qu'une publication est programmée, qu'un short se monte ou qu'une tâche attend : rien ne bouge.
    from voilaclip import jobs
    from voilaclip.models import Job
    with db.session() as s:
        tache = jobs.enqueue(s, "render", {"short_id": short}, account_id=depart, dedup_key=f"render:{short}").id
    _modifier(Job, tache, status="done")
    for modele, ident, bloque, libre in ((Publication, jeu["publication"], "scheduled", "published"),
                                         (Short, short, "rendering", "ready"), (Source, source, "analyzing", "ready"),
                                         (Job, tache, "queued", "done"), (Job, tache, "running", "done")):
        _modifier(modele, ident, status=bloque)
        r = visiteur.post(adresse, json={"compte": arrivee}, headers=entetes)
        assert r.status_code == 409 and r.json()["erreur"], (modele.__name__, bloque)
        _modifier(modele, ident, status=libre)
    assert set(_comptes_des_lignes(source, short).values()) == {depart} and ancien.is_dir() and not nouveau.exists()

    # Une panne pendant la copie des fichiers : la base n'a pas changé, l'original est intact, rien ne traîne.
    from voilaclip import partage

    def panne(*_args, **_kwargs):
        raise OSError("disque plein")

    fragile = TestClient(client.app, base_url="http://testserver", raise_server_exceptions=False)
    with monkeypatch.context() as m:
        m.setattr(partage.shutil, "copytree", panne)
        assert fragile.post(adresse, json={"compte": arrivee}, headers=entetes).status_code == 500
    assert set(_comptes_des_lignes(source, short).values()) == {depart}
    assert (ancien / "shorts" / f"{short}.mp4").read_bytes() == VIDEO
    assert not nouveau.exists() and not list(nouveau.parent.glob("*.deplacement"))
    # Le reste d'un déplacement interrompu (dossier en trop à l'arrivée) ne gêne pas la relance.
    (nouveau / "shorts").mkdir(parents=True)
    (nouveau / "shorts" / "reste.txt").write_bytes(b"vieux")

    r = visiteur.post(adresse, json={"compte": arrivee}, headers=entetes)
    assert r.status_code == 200, r.text
    rapport = r.json()
    assert rapport["de"] == depart and rapport["vers"] == arrivee and rapport["ancien_dossier"] == "supprimé"
    assert (rapport["moments"], rapport["shorts"], rapport["publications"]) == (1, 1, 1)
    assert rapport["markers"] == 1 and rapport["chat_messages"] == 1 and rapport["fichiers"] == 5
    assert rapport["short_opinions"] == 1 and rapport["short_comments"] == 1
    assert rapport["liens_de_partage_retires"] == 1
    assert set(_comptes_des_lignes(source, short).values()) == {arrivee}
    # Fichiers : tous à l'arrivée, plus rien au départ ; les chemins en base désignent les nouveaux.
    assert not ancien.exists() and not (nouveau / "shorts" / "reste.txt").exists()
    assert (nouveau / "source.mp4").read_bytes() == b"ORIGINE"
    assert (nouveau / "w" / "analyse" / "audio.bin").read_bytes() == b"travail"
    with db.session() as s:
        sh = s.get(Short, short)
        assert sh.video_path == f"comptes/{arrivee}/{source}/shorts/{short}.mp4"
        assert storage.abs_path(sh.video_path).read_bytes() == VIDEO
        assert all(storage.abs_path(chemin).is_file() and f"/{arrivee}/" in chemin
                   for miniature in sh.thumbs for chemin in (miniature["vertical"], miniature["landscape"]))
        pub = s.get(Publication, jeu["publication"])
        assert pub.connection_id is None and pub.url                       # l'historique suit, sans le réseau d'avant
        assert s.get(Short, reste).account_id == depart                    # le reste de l'espace n'a pas bougé
    # Le lien de partage de l'ancien espace ne donne plus ce short ; resté vide, il est révoqué.
    assert visiteur.get(f"/p/{jeu['jeton']}").status_code == 404
    assert visiteur.get(f"/p/{jeu['jeton']}/video").status_code == 404
    assert _lien(jeu["jeton"]).revoked_at is not None
    # L'ancien espace ne voit plus rien ; le nouveau voit le short, ses fichiers, les avis et les commentaires.
    assert client.get(f"/app/shorts/{short}").status_code == 404           # Benjamin (espace de départ)
    assert client.get(f"/media/comptes/{arrivee}/{source}/shorts/{short}.mp4").status_code == 404
    _espace(client, "Jérémy")
    page = html.unescape(client.get(f"/app/shorts/{short}").text)
    assert "Short à déplacer" in page and "Bien vu." in page and "1 pour · 0 contre" in page
    assert client.get(f"/media/comptes/{arrivee}/{source}/shorts/{short}.mp4").content == VIDEO
    assert visiteur.get(f"/p/{_creer_lien(client, [short])}/video").content == VIDEO
    assert visiteur.post(adresse, json={"compte": arrivee}, headers=entetes).status_code == 409   # déjà là


def _mp4(chemin, codec: str = "libx264", secondes: float = 2.0) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=180x320:r=25:d={secondes}",
                    "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono:d={secondes}", "-shortest", "-c:v", codec,
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
                    str(chemin)], check=True, timeout=120)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent : pas de vrai MP4 à importer")
def test_admin_importer_un_short_deja_monte(client, monkeypatch, tmp_path):
    from voilaclip import db, storage
    from voilaclip.media import ffmpeg
    from voilaclip.models import Job, Moment, Short, Source

    entetes = _admin(monkeypatch)
    espace = _espace(client, "Jérémy")
    visiteur = _visiteur(client)
    fichier = tmp_path / "mon short.mp4"
    _mp4(fichier)
    champs = {"compte": espace, "titre": "  Le clutch du siècle  ", "description": "Fait main, hors plateforme.",
              "hashtags": "#Fortnite, clutch #top1", "accroche": "ON L'A FAIT", "jeu": "fortnite"}

    def envoyer(donnees: dict, contenu: bytes, nom: str = "mon short.mp4", **options):
        return visiteur.post("/api/admin/shorts/importer", data=donnees, files={"fichier": (nom, contenu, "video/mp4")},
                             **options)

    assert envoyer(champs, fichier.read_bytes()).status_code == 401
    assert envoyer(champs, fichier.read_bytes(), headers={"Authorization": "Bearer faux"}).status_code == 403
    assert envoyer({**champs, "compte": "inconnu"}, fichier.read_bytes(), headers=entetes).status_code == 404
    assert envoyer({**champs, "titre": " "}, fichier.read_bytes(), headers=entetes).status_code == 422
    assert envoyer(champs, b"ceci n'est pas une video", headers=entetes).status_code == 422
    assert envoyer(champs, fichier.read_bytes(), nom="short.exe", headers=entetes).status_code == 422
    with db.session() as s:   # aucun refus n'a rien laissé : ni ligne, ni fichier, ni objet rangé
        assert s.scalar(select(Source.id)) is None and s.scalar(select(Short.id)) is None
    assert not list((storage.root() / "imports").glob("*")) and not (storage.root() / "comptes" / espace).exists()
    assert storage.lister(f"comptes/{espace}/") == []

    r = envoyer(champs, fichier.read_bytes(), headers=entetes)
    assert r.status_code == 200, r.text
    recu = r.json()
    assert recu["compte"] == espace and recu["etat"] == "ready" and recu["miniature"] is True
    assert recu["titre"] == "Le clutch du siècle" and recu["hashtags"] == ["#fortnite", "#clutch", "#top1"]
    with db.session() as s:
        src, sh = s.get(Source, recu["source"]), s.get(Short, recu["short"])
        m = s.get(Moment, recu["moment"])
        assert (src.kind, src.status, src.account_id, src.file_path, src.game) == ("import", "ready", espace, "",
                                                                                   "fortnite")
        assert 1.9 < src.duration < 2.2 and (src.width, src.height) == (180, 320)
        assert (m.start, m.origin, m.source_id, m.learned) == (0.0, "manual", src.id, True) and m.end == src.duration
        assert (sh.status, sh.moment_id, sh.source_id, sh.hook) == ("ready", m.id, src.id, "ON L'A FAIT")
        assert sh.description == "Fait main, hors plateforme." and sh.duration == src.duration
        assert sh.video_path == f"comptes/{espace}/{src.id}/shorts/{sh.id}.mp4"
        video = storage.abs_path(sh.video_path)
        assert video.read_bytes() == fichier.read_bytes() and ffmpeg.probe(video).video_codec == "h264"
        assert len(sh.thumbs) == 1 and all(storage.abs_path(sh.thumbs[0][f]).read_bytes()[:3] == b"\xff\xd8\xff"
                                           for f in ("vertical", "landscape"))
        # Rien à exécuter : un short importé ne se publie pas tout seul.
        assert s.scalar(select(Job.id)) is None
    assert not list((storage.root() / "imports").glob("*"))

    # Dans l'application : la vidéo « importée », son short prêt à valider, partageable tout de suite.
    assert "Le clutch du siècle" in html.unescape(client.get("/app").text)
    assert client.get(f"/app/sources/{recu['source']}").status_code == 200
    page = html.unescape(client.get(recu["page"]).text)
    # Ses posts partent de SON texte ; chaque réseau y applique ses limites (YouTube : 3 hashtags dont #shorts).
    assert "Le clutch du siècle" in page and "#shorts #fortnite #clutch" in page
    assert "#fortnite #clutch #top1" in html.unescape(client.get(recu["page"] + "?reseau=tiktok").text)
    jeton = _creer_lien(client, [recu["short"]])
    if storage.objet():
        # Rangement « objet » (VC_TESTS_STOCKAGE=objet) : le short importé et sa miniature sont rangés avant d'exister
        # en base ; la vidéo se lit à une adresse signée du stockage (plages d'octets comprises), comme le navigateur.
        faux = storage.objets().client
        attendus = [sh.video_path, *(sh.thumbs[0][f] for f in ("vertical", "landscape"))]
        assert all(storage.sur(storage.abs_path(rel)) for rel in attendus)
        r = client.get(f"/media/{sh.video_path}", follow_redirects=False)
        assert r.status_code == 302
        code, corps, entetes_lus = faux.lire_adresse(r.headers["location"])
        assert code == 200 and corps == fichier.read_bytes() and entetes_lus["Content-Type"] == "video/mp4"
        r = visiteur.get(f"/p/{jeton}/video", follow_redirects=False)
        assert r.status_code == 302
        code, corps, _ = faux.lire_adresse(r.headers["location"], (0, 31))
        assert code == 206 and corps == fichier.read_bytes()[:32]
    else:
        assert client.get(f"/media/{sh.video_path}").headers["content-type"] == "video/mp4"
        r = visiteur.get(f"/p/{jeton}/video", headers={"Range": "bytes=0-31"})
        assert r.status_code == 206 and r.content == fichier.read_bytes()[:32]
    assert visiteur.get(f"/p/{jeton}/miniature").headers["content-type"] == "image/jpeg"
    # Un autre espace ne le voit pas.
    _espace(client, "Voisin")
    assert client.get(recu["page"]).status_code == 404


def test_donnees_de_demonstration_du_partage(client):
    from scripts import seed_demo
    from voilaclip import db
    from voilaclip.models import User
    from voilaclip.models_partage import ShareLink, ShortComment, ShortOpinion

    with db.session() as s:
        rapport = seed_demo.seed(s, medias=False)
    assert rapport["partage"] == {"membres": 2, "avis": 8, "commentaires": 5, "liens": 2}
    with db.session() as s:
        assert seed_demo.seed(s, medias=False)["partage"] == rapport["partage"]      # relancé : rien en double
        membres = s.scalars(select(User).where(User.account_id == rapport["compte"])).all()
        assert sorted(u.role for u in membres) == ["membre", "owner"]
        assert (s.query(ShortOpinion).count(), s.query(ShortComment).count(), s.query(ShareLink).count()) == (8, 5, 2)
    login(client, seed_demo.NOM_DEMO)
    page = html.unescape(client.get(f"/app/shorts/{seed_demo.REPERES['short']}").text)
    assert "2 pour · 0 contre" in page and "Sam (démo)" in page and "Ça me va" in page
    liens = html.unescape(client.get("/app/partages").text)
    assert "Les meilleurs moments de la soirée" in liens and liens.count("/revoquer") == 2
    selection = html.unescape(_visiteur(client).get(f"/p/{seed_demo.REPERES['partage_selection']}").text)
    assert "Les meilleurs moments de la soirée" in selection and len(re.findall(r'<li class="sc[ "]', selection)) == 3


@pytest.mark.skipif(not os.environ.get("ESSAI_NAVIGATEUR"), reason="essai dans un vrai navigateur : "
                    "ESSAI_NAVIGATEUR=1 (machine de développement), ou `python -m scripts.essai_partage`")
def test_parcours_dans_un_vrai_navigateur():
    from scripts import essai_partage
    assert essai_partage.main([]) == 0
